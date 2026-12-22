use std::{ops, ptr, slice};

use super::ffi::*;

pub struct Frame {
    surface: IOSurfaceRef,
    inner: &'static [u8],
    bgra: Vec<u8>,
    bgra_stride: usize,
}

impl Frame {
    pub unsafe fn new(surface: IOSurfaceRef) -> Option<Frame> {
        if surface.is_null() {
            return None;
        }
        CFRetain(surface);
        IOSurfaceIncrementUseCount(surface);

        if IOSurfaceLock(surface, SURFACE_LOCK_READ_ONLY, ptr::null_mut()) != 0 {
            IOSurfaceDecrementUseCount(surface);
            CFRelease(surface);
            return None;
        }

        let base = IOSurfaceGetBaseAddress(surface);
        let len = IOSurfaceGetAllocSize(surface);
        if base.is_null() || len == 0 || len > isize::MAX as usize {
            IOSurfaceUnlock(surface, SURFACE_LOCK_READ_ONLY, ptr::null_mut());
            IOSurfaceDecrementUseCount(surface);
            CFRelease(surface);
            return None;
        }

        Some(Frame {
            surface,
            inner: slice::from_raw_parts(base.cast(), len),
            bgra: Vec::new(),
            bgra_stride: 0,
        })
    }

    #[inline]
    pub fn inner(&self) -> &[u8] {
        self.inner
    }

    pub fn stride(&self) -> usize {
        self.bgra_stride
    }

    pub fn surface_to_bgra(&mut self, width: usize, height: usize) -> std::io::Result<()> {
        if unsafe {
            (
                IOSurfaceGetWidth(self.surface),
                IOSurfaceGetHeight(self.surface),
            )
        } != (width, height)
        {
            return Err(std::io::ErrorKind::InvalidData.into());
        }
        let plane = unsafe { IOSurfaceGetBaseAddressOfPlane(self.surface, 0) };
        let stride = unsafe { IOSurfaceGetBytesPerRowOfPlane(self.surface, 0) };
        let data = bgra_rows(self.inner, plane as usize, stride, width, height)
            .ok_or(std::io::ErrorKind::InvalidData)?;
        self.bgra_stride = stride;
        self.bgra.clear();
        self.bgra.extend_from_slice(data);
        Ok(())
    }
}

fn bgra_rows(
    data: &[u8],
    plane: usize,
    stride: usize,
    width: usize,
    height: usize,
) -> Option<&[u8]> {
    if stride < width.checked_mul(4)? {
        return None;
    }
    let offset = plane.checked_sub(data.as_ptr() as usize)?;
    data.get(offset..)?.get(..stride.checked_mul(height)?)
}

impl ops::Deref for Frame {
    type Target = [u8];
    fn deref<'a>(&'a self) -> &'a [u8] {
        &self.bgra
    }
}

impl Drop for Frame {
    fn drop(&mut self) {
        unsafe {
            IOSurfaceUnlock(self.surface, SURFACE_LOCK_READ_ONLY, ptr::null_mut());

            IOSurfaceDecrementUseCount(self.surface);
            CFRelease(self.surface);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn reject_previous_display_size_when_surface_shrinks() {
        let bytes = [0; 32];
        let plane = bytes.as_ptr() as usize;
        assert!(bgra_rows(&bytes, plane, 16, 4, 4).is_none());
        assert!(bgra_rows(&bytes, plane, 8, 4, 2).is_none());
        assert_eq!(bgra_rows(&bytes, plane, 16, 4, 2), Some(&bytes[..]));
    }
}
