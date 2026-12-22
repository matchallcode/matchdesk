use std::{
    ptr,
    sync::{
        atomic::{AtomicUsize, Ordering},
        Arc, Mutex,
    },
    time::{Duration, Instant},
};

use block::{Block, ConcreteBlock};
use hbb_common::libc::c_void;

use super::config::Config;
use super::display::Display;
use super::ffi::*;
use super::frame::Frame;

static PENDING_STOPS: AtomicUsize = AtomicUsize::new(0);

enum StreamState {
    Running,
    Blank(Instant),
    Stopping(CGDisplayStreamRef),
    Stopped,
}

impl StreamState {
    fn needs_restart(&self, now: Instant) -> bool {
        match self {
            Self::Running => false,
            Self::Blank(since) => now.duration_since(*since) >= Duration::from_secs(2),
            Self::Stopping(_) | Self::Stopped => true,
        }
    }

    fn on_frame(&mut self, complete: bool, now: Instant) {
        match (&*self, complete) {
            (Self::Running, false) => *self = Self::Blank(now),
            (Self::Blank(_), true) => *self = Self::Running,
            _ => {}
        }
    }

    fn retire(&mut self, stream: CGDisplayStreamRef) -> bool {
        if matches!(self, Self::Stopped) {
            return false;
        }
        PENDING_STOPS.fetch_add(1, Ordering::Relaxed);
        *self = Self::Stopping(stream);
        true
    }

    fn stopped(&mut self) -> Option<CGDisplayStreamRef> {
        if let Self::Stopping(stream) = std::mem::replace(self, Self::Stopped) {
            PENDING_STOPS.fetch_sub(1, Ordering::Relaxed);
            Some(stream)
        } else {
            None
        }
    }
}

pub struct Capturer {
    stream: CGDisplayStreamRef,
    queue: DispatchQueue,
    width: usize,
    height: usize,
    format: PixelFormat,
    display: Display,
    state: Arc<Mutex<StreamState>>,
}

impl Capturer {
    pub fn new<F: Fn(Frame) + 'static>(
        display: Display,
        width: usize,
        height: usize,
        format: PixelFormat,
        config: Config,
        handler: F,
    ) -> Result<Capturer, CGError> {
        let queue = unsafe {
            dispatch_queue_create(
                b"quadrupleslap.scrap\0".as_ptr() as *const i8,
                ptr::null_mut(),
            )
        };

        if queue.is_null() {
            return Err(CGError::CannotComplete);
        }

        let state = Arc::new(Mutex::new(StreamState::Running));
        let callback_state = Arc::clone(&state);
        let handler: FrameAvailableHandler = ConcreteBlock::new(move |status, _, surface, _| {
            use self::CGDisplayStreamFrameStatus::*;
            match status {
                Stopped => {
                    let retired = callback_state.lock().unwrap().stopped();
                    if let Some(stream) = retired {
                        unsafe { release_after_callback(queue, stream) };
                    }
                }
                FrameBlank | FrameComplete => {
                    let frame = if status == FrameComplete {
                        unsafe { Frame::new(surface) }
                    } else {
                        None
                    };
                    callback_state
                        .lock()
                        .unwrap()
                        .on_frame(frame.is_some(), Instant::now());
                    if let Some(frame) = frame {
                        handler(frame);
                    }
                }
                _ => {}
            }
        })
        .copy();

        let stream = unsafe {
            let config = config.build();
            let stream = CGDisplayStreamCreateWithDispatchQueue(
                display.id(),
                width,
                height,
                format,
                config,
                queue,
                &*handler as *const Block<_, _> as *const c_void,
            );
            CFRelease(config);
            stream
        };

        if stream.is_null() {
            unsafe { dispatch_release(queue) };
            return Err(CGError::CannotComplete);
        }
        match unsafe { CGDisplayStreamStart(stream) } {
            CGError::Success => Ok(Capturer {
                stream,
                queue,
                width,
                height,
                format,
                display,
                state,
            }),
            err => unsafe {
                CFRelease(stream);
                dispatch_release(queue);
                Err(err)
            },
        }
    }

    pub fn pending_stops() -> usize {
        PENDING_STOPS.load(Ordering::Relaxed)
    }

    pub fn needs_restart(&self) -> bool {
        self.state.lock().unwrap().needs_restart(Instant::now())
    }

    pub fn width(&self) -> usize {
        self.width
    }
    pub fn height(&self) -> usize {
        self.height
    }
    pub fn format(&self) -> PixelFormat {
        self.format
    }
    pub fn display(&self) -> Display {
        self.display
    }
}

extern "C" fn release_stream(stream: *mut c_void) {
    unsafe { CFRelease(stream) };
}

// CoreGraphics requires the final release after Stopped. Enqueue it behind
// the callback on the same serial queue, regardless of which side finished last.
unsafe fn release_after_callback(queue: DispatchQueue, stream: CGDisplayStreamRef) {
    dispatch_async_f(queue, stream, release_stream);
    dispatch_release(queue);
}

impl Drop for Capturer {
    fn drop(&mut self) {
        unsafe {
            // A detached display may never send Stopped. Never wait for it
            // on the video service thread, which must start the next stream.
            if !matches!(*self.state.lock().unwrap(), StreamState::Stopped) {
                let result = CGDisplayStreamStop(self.stream);
                if result != CGError::Success {
                    hbb_common::throttled_log!(
                        Duration::from_secs(30),
                        warn,
                        "CGDisplayStreamStop: {result:?}"
                    );
                }
            }
            if !self.state.lock().unwrap().retire(self.stream) {
                release_after_callback(self.queue, self.stream);
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn persistent_blank_requires_restart_but_resumed_display_does_not() {
        let mut state = StreamState::Running;
        let now = Instant::now();
        state.on_frame(false, now);
        state.on_frame(false, now + Duration::from_secs(1));
        assert!(!state.needs_restart(now + Duration::from_secs(1)));
        assert!(state.needs_restart(now + Duration::from_secs(2)));
        state.on_frame(true, now + Duration::from_secs(2));
        assert!(!state.needs_restart(now + Duration::from_secs(3)));
    }

    #[test]
    fn late_or_early_stop_returns_ownership_once() {
        let stream = ptr::null_mut();
        let mut late = StreamState::Running;
        assert!(late.retire(stream));
        assert_eq!(late.stopped(), Some(stream));
        assert_eq!(late.stopped(), None);
        let mut early = StreamState::Running;
        assert!(early.stopped().is_none());
        assert!(early.needs_restart(Instant::now()));
        assert!(!early.retire(stream));
    }
}
