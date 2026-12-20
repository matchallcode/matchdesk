use std::time::{Duration, Instant};

// Keep small scheduling delays from accumulating on every Quartz poll.
// Never repay a long stall with a burst of closely spaced captures.
#[derive(Default)]
pub(super) struct FrameClock {
    deadline: Option<(Instant, Duration)>,
}

impl FrameClock {
    pub(super) fn schedule(&mut self, start: Instant, period: Duration) -> Instant {
        let base = match self.deadline {
            Some((last, old_period))
                if old_period == period && start >= last && start - last <= period / 4 =>
            {
                last
            }
            _ => start,
        };
        let next = base + period;
        self.deadline = Some((next, period));
        next
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn small_wake_delays_do_not_accumulate() {
        let mut clock = FrameClock::default();
        let origin = Instant::now();
        let period = Duration::from_secs_f32(1. / 60.);
        let mut start = origin;
        for n in 1..=600 {
            let due = clock.schedule(start, period);
            assert_eq!(due, origin + period * n);
            start = due + Duration::from_millis(2);
        }
    }

    #[test]
    fn long_stalls_and_new_rates_start_fresh() {
        let mut clock = FrameClock::default();
        let period = Duration::from_millis(16);
        let due = clock.schedule(Instant::now(), period);
        let late = due + Duration::from_millis(5);
        assert_eq!(clock.schedule(late, period), late + period);
        let stalled = late + Duration::from_secs(3);
        assert_eq!(clock.schedule(stalled, period), stalled + period);
        let changed = stalled + period + Duration::from_millis(1);
        assert_eq!(clock.schedule(changed, period * 2), changed + period * 2);
        // A skipped iteration should not advance the phase twice.
        assert_eq!(clock.schedule(changed, period * 2), changed + period * 2);
    }
}

// One summary per five seconds, no per-frame logging or frame contents.
pub(super) struct SendStats {
    start: Instant,
    polls: u64,
    queued: u64,
    capture: Duration,
    processing: Duration,
    wait: Duration,
    late: Duration,
}

impl SendStats {
    pub(super) fn new() -> Self {
        Self {
            start: Instant::now(),
            polls: 0,
            queued: 0,
            capture: Duration::ZERO,
            processing: Duration::ZERO,
            wait: Duration::ZERO,
            late: Duration::ZERO,
        }
    }

    pub(super) fn record(
        &mut self,
        display: usize,
        period: Duration,
        capture: Duration,
        processing: Duration,
        wait: Duration,
        late: Duration,
        queued: bool,
    ) {
        self.polls += 1;
        self.queued += u64::from(queued);
        self.capture += capture;
        self.processing += processing;
        self.wait += wait;
        self.late += late;
        let elapsed = self.start.elapsed();
        if elapsed >= Duration::from_secs(5) {
            let avg = |d: Duration| d.as_micros() / self.polls as u128;
            hbb_common::log::debug!(
                "SendStats display={} window_ms={} target_us={} polls={} queued={} capture_us={} process_us={} wait_us={} late_us={}",
                display, elapsed.as_millis(), period.as_micros(), self.polls, self.queued,
                avg(self.capture), avg(self.processing), avg(self.wait), avg(self.late),
            );
            *self = Self::new();
        }
    }
}
