use hbb_common::log;
use std::{
    sync::{
        atomic::{AtomicUsize, Ordering},
        mpsc::{self, Receiver, RecvTimeoutError, SyncSender},
        Once,
    },
    time::{Duration, Instant},
};

static INTERACTIONS: AtomicUsize = AtomicUsize::new(0);

pub(in crate::server) fn note_interaction() {
    INTERACTIONS.fetch_add(1, Ordering::Relaxed);
}

static GENERATION: AtomicUsize = AtomicUsize::new(0);

// A rapid disconnect/reconnect can leave the same display ID and geometry
// between two polls, but invalidate the old stream.
extern "C" fn reconfigured(_: u32, flags: u32, _: *mut std::ffi::c_void) {
    // CGDisplayConfiguration.h: mode, add/remove, enable/disable.
    if flags & 0x338 != 0 {
        GENERATION.fetch_add(1, Ordering::Relaxed);
    }
}

fn generation() -> usize {
    static REGISTER: Once = Once::new();
    REGISTER.call_once(|| {
        extern "C" {
            fn CGDisplayRegisterReconfigurationCallback(
                callback: extern "C" fn(u32, u32, *mut std::ffi::c_void),
                context: *mut std::ffi::c_void,
            ) -> i32;
        }
        let status =
            unsafe { CGDisplayRegisterReconfigurationCallback(reconfigured, std::ptr::null_mut()) };
        if status != 0 {
            log::warn!("Display notification registration failed: {status}, using polling");
        }
    });
    GENERATION.load(Ordering::Relaxed)
}

const FIRST_PACKET: Duration = Duration::from_secs(6);
const STALL: Duration = Duration::from_secs(30);

pub(super) struct Monitor {
    generation: usize,
    interactions: usize,
    waiting: Option<Instant>,
    started: Instant,
    pulse: Option<SyncSender<()>>,
    last_pulse: Instant,
}

impl Monitor {
    pub(super) fn new() -> Self {
        // Created before capture and dropped after teardown. A blocked native
        // call cannot be recovered by a timer on the video thread itself.
        let pulse = if crate::is_server()
            && std::env::var("XPC_SERVICE_NAME").as_deref() == Ok("com.carriez.RustDesk_server")
        {
            let (tx, rx) = mpsc::sync_channel(1);
            match std::thread::Builder::new()
                .name("capture-watch".into())
                .spawn(move || supervise(rx, STALL))
            {
                Ok(_) => Some(tx),
                Err(e) => {
                    log::warn!("Cannot start capture watchdog: {e}");
                    None
                }
            }
        } else {
            None
        };
        Self {
            generation: generation(),
            interactions: INTERACTIONS.load(Ordering::Relaxed),
            waiting: None,
            started: Instant::now(),
            pulse,
            last_pulse: Instant::now(),
        }
    }

    pub(super) fn on_frame(&mut self) {
        self.interactions = INTERACTIONS.load(Ordering::Relaxed);
        self.waiting = None;
    }

    pub(super) fn needs_restart(&mut self, warmed_up: bool, single_display: bool) -> bool {
        if self.last_pulse.elapsed() >= Duration::from_secs(1) {
            self.last_pulse = Instant::now();
            if let Some(tx) = &self.pulse {
                // Full means an earlier heartbeat is still pending.
                let _ = tx.try_send(());
            }
        }
        // A live polling loop can still be reading a silent stream. Ignore
        // passive viewing and cursor motion (the cursor travels separately).
        if single_display
            && INTERACTIONS.load(Ordering::Relaxed) != self.interactions
            && self.waiting.get_or_insert_with(Instant::now).elapsed() >= Duration::from_secs(8)
        {
            return true;
        }
        restart(
            self.generation,
            generation(),
            self.started.elapsed(),
            warmed_up,
        )
    }
}

fn restart(initial: usize, current: usize, elapsed: Duration, warmed_up: bool) -> bool {
    // Quartz suppresses duplicate frames indefinitely on an idle desktop.
    initial != current || (!warmed_up && elapsed >= FIRST_PACKET)
}

fn supervise(rx: Receiver<()>, timeout: Duration) {
    if stalled(rx, timeout) {
        // launchd KeepAlive.SuccessfulExit=false restarts only the server.
        // Avoid exit handlers that can need a lock held by the hung thread.
        log::error!("macOS video worker stalled, restarting managed server");
        unsafe { hbb_common::libc::_exit(1) }
    }
}

fn stalled(rx: Receiver<()>, timeout: Duration) -> bool {
    let mut pending_since = None;
    loop {
        match rx.recv_timeout(timeout) {
            Ok(()) => {
                if backlog(
                    &mut pending_since,
                    scrap::Capturer::pending_stops(),
                    Instant::now(),
                ) {
                    return true;
                }
            }
            Err(RecvTimeoutError::Disconnected) => {
                // A failed stream can be replaced faster than the grace period.
                while scrap::Capturer::pending_stops() >= 4 {
                    if backlog(
                        &mut pending_since,
                        scrap::Capturer::pending_stops(),
                        Instant::now(),
                    ) {
                        return true;
                    }
                    std::thread::sleep(Duration::from_secs(1));
                }
                return false;
            }
            Err(RecvTimeoutError::Timeout) => return true,
        }
    }
}

// Allow a burst of asynchronous stops during a mode switch to drain.
fn backlog(since: &mut Option<Instant>, pending: usize, now: Instant) -> bool {
    if pending < 4 {
        *since = None;
        return false;
    }
    now.duration_since(*since.get_or_insert(now)) >= Duration::from_secs(5)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn callback_backlog_requires_sustained_pressure() {
        let now = Instant::now();
        let mut since = None;
        assert!(!backlog(&mut since, 5, now));
        assert!(!backlog(&mut since, 2, now + Duration::from_secs(4)));
        assert!(!backlog(&mut since, 4, now + Duration::from_secs(5)));
        assert!(backlog(&mut since, 4, now + Duration::from_secs(10)));
    }

    #[test]
    #[ignore = "requires a logged-in macOS desktop and screen recording permission"]
    fn live_stream_reopens_after_reconfiguration() {
        use scrap::{Capturer, Display, TraitCapturer};
        use std::{io::ErrorKind, thread};
        let initial = Capturer::pending_stops();
        for _ in 0..12 {
            let mut watch = Monitor::new();
            let mut cap = Capturer::new(Display::primary().unwrap()).unwrap();
            let start = Instant::now();
            loop {
                match cap.frame(Duration::from_millis(16)) {
                    Ok(frame) if frame.valid() => break,
                    Err(e) if e.kind() != ErrorKind::WouldBlock => panic!("{e}"),
                    _ => assert!(start.elapsed() < FIRST_PACKET),
                }
                thread::sleep(Duration::from_millis(16));
            }
            reconfigured(0, 1 << 5, std::ptr::null_mut());
            assert!(watch.needs_restart(true, true));
            drop(cap);
        }
        let start = Instant::now();
        while Capturer::pending_stops() > initial {
            assert!(start.elapsed() < Duration::from_secs(5));
            thread::sleep(Duration::from_millis(20));
        }
    }

    #[test]
    fn hotplug_even_with_unchanged_geometry() {
        assert!(restart(3, 5, Duration::ZERO, true));
        assert!(restart(3, 4, Duration::ZERO, false));
    }

    #[test]
    fn missing_first_packet_but_not_static_desktop() {
        assert!(!restart(
            3,
            3,
            FIRST_PACKET - Duration::from_millis(1),
            false
        ));
        assert!(restart(3, 3, FIRST_PACKET, false));
        assert!(!restart(3, 3, Duration::from_secs(86400), true));
    }

    #[test]
    fn silent_stream_recovers_after_input_and_disarms_on_frame() {
        let mut monitor = Monitor::new();
        monitor.interactions = monitor.interactions.wrapping_add(1);
        monitor.waiting = Some(Instant::now() - Duration::from_secs(9));
        assert!(!monitor.needs_restart(true, false));
        assert!(monitor.needs_restart(true, true));
        monitor.on_frame();
        assert!(monitor.waiting.is_none());
        assert_eq!(monitor.interactions, INTERACTIONS.load(Ordering::Relaxed));
    }

    #[test]
    fn watchdog_disarms_on_normal_return() {
        let (tx, rx) = mpsc::sync_channel(1);
        tx.send(()).unwrap();
        drop(tx);
        assert!(!stalled(rx, Duration::from_millis(20)));
    }

    #[test]
    fn watchdog_detects_blocked_teardown() {
        const CHILD: &str = "MATCHDESK_TEST_BLOCKED_CAPTURE";
        if std::env::var_os(CHILD).is_some() {
            let (_tx, rx) = mpsc::sync_channel(1);
            supervise(rx, Duration::from_millis(20));
            panic!("watchdog missed a blocked worker");
        }
        let result = std::process::Command::new(std::env::current_exe().unwrap())
            .arg("mac_recovery::tests::watchdog_detects_blocked_teardown")
            .env(CHILD, "1")
            .output()
            .unwrap();
        assert_eq!(result.status.code(), Some(1));
    }
}
