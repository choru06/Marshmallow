// SPDX-License-Identifier: GPL-3.0-or-later
//! Per-output frame timing for the `stats` IPC request.
//!
//! Every output keeps a bounded window of its newest samples, so a long
//! session never grows memory. Times are CLOCK_MONOTONIC durations from the
//! compositor clock and KMS page-flip events. Three series are recorded:
//!
//! * render time: from the start of the backend render call until it
//!   returned (composition plus submission, measured on the CPU);
//! * presentation latency: from the start of the render call until the frame
//!   was presented (page-flip completion on KMS, submission elsewhere);
//! * frame interval: between two consecutive presented frames. A gap longer
//!   than [`IDLE_GAP`] means the output had nothing to draw and is counted
//!   as idle instead of as a slow frame.
//!
//! On KMS a page flip completes at the first vblank after submission, so a
//! completion more than a quarter period late counts the vblanks it missed.

use std::collections::HashMap;
use std::time::Duration;

use crate::ipc::json_escape;

/// Newest samples kept per series: about 136 s at 60 Hz, 57 s at 144 Hz.
pub(crate) const WINDOW: usize = 8192;
/// A longer pause between presented frames is idle time, not a slow frame.
pub(crate) const IDLE_GAP: Duration = Duration::from_millis(250);
/// Outputs tracked at once. Unplugged outputs are dropped when removed.
const MAX_OUTPUTS: usize = 32;

#[derive(Debug, Clone)]
struct Series {
    values: Vec<u32>,
    next: usize,
    total: u64,
}

impl Series {
    fn new() -> Self {
        Self { values: Vec::new(), next: 0, total: 0 }
    }

    fn push(&mut self, value: Duration) {
        let micros = u32::try_from(value.as_micros()).unwrap_or(u32::MAX);
        if self.values.len() < WINDOW {
            self.values.push(micros);
        } else {
            self.values[self.next] = micros;
            self.next = (self.next + 1) % WINDOW;
        }
        self.total = self.total.saturating_add(1);
    }

    fn summary(&self) -> Summary {
        let mut sorted = self.values.clone();
        sorted.sort_unstable();
        Summary {
            count: sorted.len(),
            total: self.total,
            p50: percentile(&sorted, 50),
            p95: percentile(&sorted, 95),
            p99: percentile(&sorted, 99),
            max: sorted.last().copied(),
        }
    }
}

/// Nearest-rank percentile of an ascending slice, in microseconds.
pub(crate) fn percentile(sorted: &[u32], percent: usize) -> Option<u32> {
    if sorted.is_empty() || percent == 0 || percent > 100 {
        return None;
    }
    let rank = (percent * sorted.len()).div_ceil(100);
    sorted.get(rank.max(1) - 1).copied()
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(crate) struct Summary {
    /// Samples in the window.
    pub count: usize,
    /// Samples recorded since the last reset, including those that left the window.
    pub total: u64,
    pub p50: Option<u32>,
    pub p95: Option<u32>,
    pub p99: Option<u32>,
    pub max: Option<u32>,
}

impl Summary {
    fn to_json(self) -> String {
        let ms = |value: Option<u32>| value.map_or_else(|| "null".to_owned(), |micros| format!("{}.{:03}", micros / 1000, micros % 1000));
        format!(
            "{{\"count\":{},\"total\":{},\"p50\":{},\"p95\":{},\"p99\":{},\"max\":{}}}",
            self.count, self.total, ms(self.p50), ms(self.p95), ms(self.p99), ms(self.max),
        )
    }
}

#[derive(Debug, Clone)]
struct OutputTimes {
    render: Series,
    latency: Series,
    interval: Series,
    last_presented: Option<Duration>,
    frames: u64,
    missed_vblanks: u64,
    render_errors: u64,
    idle_gaps: u64,
    hardware_timestamps: bool,
}

impl OutputTimes {
    fn new() -> Self {
        Self {
            render: Series::new(),
            latency: Series::new(),
            interval: Series::new(),
            last_presented: None,
            frames: 0,
            missed_vblanks: 0,
            render_errors: 0,
            idle_gaps: 0,
            hardware_timestamps: false,
        }
    }
}

/// When one frame started rendering and when it was handed to the display.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(crate) struct FrameMark {
    pub started: Duration,
    pub submitted: Duration,
}

/// How a frame reached the screen.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(crate) enum Presented {
    /// A page flip completed at a vblank; the time comes from the flip event.
    Vblank { at: Duration, period: Option<Duration> },
    /// No display timing (nested, headless): presented when submitted.
    Submitted,
}

/// Vblanks a page flip missed: it should complete within one period of
/// submission. A quarter period of slack absorbs scheduling jitter.
pub(crate) fn missed_vblanks(flip_latency: Duration, period: Duration) -> u64 {
    if period.is_zero() || flip_latency <= period + period / 4 {
        return 0;
    }
    let periods = flip_latency.as_nanos() as f64 / period.as_nanos() as f64;
    ((periods.round() as u64).saturating_sub(1)).max(1)
}

/// Frame timing of every live output, plus when the window was last reset.
#[derive(Debug)]
pub(crate) struct FrameStats {
    outputs: HashMap<String, OutputTimes>,
    since: Duration,
}

impl FrameStats {
    pub(crate) fn new(now: Duration) -> Self {
        Self { outputs: HashMap::new(), since: now }
    }

    fn output(&mut self, name: &str) -> Option<&mut OutputTimes> {
        if !self.outputs.contains_key(name) {
            if self.outputs.len() >= MAX_OUTPUTS {
                return None;
            }
            self.outputs.insert(name.to_owned(), OutputTimes::new());
        }
        self.outputs.get_mut(name)
    }

    /// A frame was rendered and submitted. Returns the mark to keep until
    /// it is presented.
    pub(crate) fn rendered(&mut self, name: &str, started: Duration, submitted: Duration) -> FrameMark {
        if let Some(times) = self.output(name) {
            times.render.push(submitted.saturating_sub(started));
        }
        FrameMark { started, submitted }
    }

    pub(crate) fn render_failed(&mut self, name: &str) {
        if let Some(times) = self.output(name) {
            times.render_errors = times.render_errors.saturating_add(1);
        }
    }

    pub(crate) fn presented(&mut self, name: &str, mark: FrameMark, how: Presented) {
        let since = self.since;
        let Some(times) = self.output(name) else { return };
        // A frame submitted before a reset belongs to the previous window.
        if mark.started < since {
            times.last_presented = None;
            return;
        }
        let at = match how {
            Presented::Vblank { at, period } => {
                times.hardware_timestamps = true;
                if let Some(period) = period {
                    let missed = missed_vblanks(at.saturating_sub(mark.submitted), period);
                    times.missed_vblanks = times.missed_vblanks.saturating_add(missed);
                }
                at.max(mark.submitted)
            }
            Presented::Submitted => {
                times.hardware_timestamps = false;
                mark.submitted
            }
        };
        times.frames = times.frames.saturating_add(1);
        times.latency.push(at.saturating_sub(mark.started));
        if let Some(last) = times.last_presented {
            let gap = at.saturating_sub(last);
            if gap > IDLE_GAP {
                times.idle_gaps = times.idle_gaps.saturating_add(1);
            } else if !gap.is_zero() {
                times.interval.push(gap);
            }
        }
        times.last_presented = Some(at);
    }

    /// The output went away; its numbers would describe a display that no longer exists.
    pub(crate) fn remove(&mut self, name: &str) {
        self.outputs.remove(name);
    }

    /// Start a new measurement window for every output.
    pub(crate) fn reset(&mut self, now: Duration) {
        self.outputs.clear();
        self.since = now;
    }

    /// Serialize the outputs in the given order. Outputs without a frame
    /// yet are still listed so a missing display is visible.
    pub(crate) fn to_json(&self, outputs: &[(String, i32)], now: Duration) -> String {
        let empty = OutputTimes::new();
        let window = now.saturating_sub(self.since);
        let mut json = format!(
            "{{\"ok\":true,\"window_ms\":{},\"window_limit\":{},\"idle_gap_ms\":{},\"outputs\":[",
            window.as_millis(), WINDOW, IDLE_GAP.as_millis(),
        );
        for (index, (name, refresh_mhz)) in outputs.iter().enumerate() {
            let times = self.outputs.get(name).unwrap_or(&empty);
            if index != 0 {
                json.push(',');
            }
            json.push_str(&format!(
                concat!(
                    "{{\"name\":{},\"refresh_mhz\":{},\"frames\":{},\"render_errors\":{},",
                    "\"missed_vblanks\":{},\"idle_gaps\":{},\"hardware_timestamps\":{},",
                    "\"render_ms\":{},\"present_latency_ms\":{},\"frame_interval_ms\":{}}}"
                ),
                json_escape(name),
                refresh_mhz,
                times.frames,
                times.render_errors,
                times.missed_vblanks,
                times.idle_gaps,
                times.hardware_timestamps,
                times.render.summary().to_json(),
                times.latency.summary().to_json(),
                times.interval.summary().to_json(),
            ));
        }
        json.push_str("]}");
        json
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn ms(value: u64) -> Duration {
        Duration::from_millis(value)
    }

    #[test]
    fn nearest_rank_percentiles() {
        let sorted: Vec<u32> = (1..=100).collect();
        assert_eq!(percentile(&sorted, 50), Some(50));
        assert_eq!(percentile(&sorted, 95), Some(95));
        assert_eq!(percentile(&sorted, 99), Some(99));
        assert_eq!(percentile(&sorted, 100), Some(100));
        assert_eq!(percentile(&[7], 99), Some(7));
        assert_eq!(percentile(&[1, 2], 50), Some(1));
        assert_eq!(percentile(&[], 95), None);
        assert_eq!(percentile(&sorted, 0), None);
    }

    #[test]
    fn missed_vblanks_allow_jitter_and_count_whole_periods() {
        let period = Duration::from_micros(16_667);
        assert_eq!(missed_vblanks(ms(2), period), 0);
        assert_eq!(missed_vblanks(period, period), 0);
        assert_eq!(missed_vblanks(Duration::from_micros(20_000), period), 0);
        assert_eq!(missed_vblanks(Duration::from_micros(22_000), period), 1);
        assert_eq!(missed_vblanks(Duration::from_micros(33_000), period), 1);
        assert_eq!(missed_vblanks(Duration::from_micros(50_000), period), 2);
        assert_eq!(missed_vblanks(ms(5), Duration::ZERO), 0);
    }

    #[test]
    fn records_render_latency_and_paced_intervals() {
        let mut stats = FrameStats::new(Duration::ZERO);
        let period = Some(Duration::from_micros(16_667));
        for frame in 0..10u64 {
            let start = ms(1 + frame * 16);
            let mark = stats.rendered("DP-1", start, start + ms(3));
            stats.presented("DP-1", mark, Presented::Vblank { at: start + ms(10), period });
        }
        let json = stats.to_json(&[("DP-1".into(), 60_000)], ms(200));
        assert!(json.contains("\"window_ms\":200"), "{json}");
        assert!(json.contains("\"name\":\"DP-1\",\"refresh_mhz\":60000,\"frames\":10"), "{json}");
        assert!(json.contains("\"missed_vblanks\":0,\"idle_gaps\":0,\"hardware_timestamps\":true"), "{json}");
        assert!(json.contains("\"render_ms\":{\"count\":10,\"total\":10,\"p50\":3.000,\"p95\":3.000"), "{json}");
        assert!(json.contains("\"present_latency_ms\":{\"count\":10,\"total\":10,\"p50\":10.000"), "{json}");
        assert!(json.contains("\"frame_interval_ms\":{\"count\":9,\"total\":9,\"p50\":16.000,\"p95\":16.000"), "{json}");
    }

    #[test]
    fn late_flip_counts_missed_vblanks_and_idle_gap_is_not_a_slow_frame() {
        let mut stats = FrameStats::new(Duration::ZERO);
        let period = Some(Duration::from_micros(16_667));
        let mark = stats.rendered("eDP-1", ms(0), ms(2));
        stats.presented("eDP-1", mark, Presented::Vblank { at: ms(36), period });
        // A second of nothing to draw.
        let mark = stats.rendered("eDP-1", ms(1036), ms(1038));
        stats.presented("eDP-1", mark, Presented::Vblank { at: ms(1050), period });
        let mark = stats.rendered("eDP-1", ms(1051), ms(1053));
        stats.presented("eDP-1", mark, Presented::Vblank { at: ms(1083), period });
        let json = stats.to_json(&[("eDP-1".into(), 60_000)], ms(1100));
        assert!(json.contains("\"frames\":3,\"render_errors\":0,\"missed_vblanks\":2,\"idle_gaps\":1"), "{json}");
        assert!(json.contains("\"frame_interval_ms\":{\"count\":1,\"total\":1,\"p50\":33.000"), "{json}");
    }

    #[test]
    fn submitted_frames_use_submission_time_and_errors_are_counted() {
        let mut stats = FrameStats::new(Duration::ZERO);
        let mark = stats.rendered("HEADLESS-1", ms(5), ms(9));
        stats.presented("HEADLESS-1", mark, Presented::Submitted);
        stats.render_failed("HEADLESS-1");
        let json = stats.to_json(&[("HEADLESS-1".into(), 60_000), ("VIRTUAL-1".into(), 30_000)], ms(20));
        assert!(json.contains("\"frames\":1,\"render_errors\":1,\"missed_vblanks\":0,\"idle_gaps\":0,\"hardware_timestamps\":false"), "{json}");
        assert!(json.contains("\"present_latency_ms\":{\"count\":1,\"total\":1,\"p50\":4.000"), "{json}");
        // An output without frames is listed with empty series.
        assert!(json.contains("\"name\":\"VIRTUAL-1\",\"refresh_mhz\":30000,\"frames\":0"), "{json}");
        assert!(json.contains("\"frame_interval_ms\":{\"count\":0,\"total\":0,\"p50\":null,\"p95\":null,\"p99\":null,\"max\":null}"), "{json}");
    }

    #[test]
    fn reset_starts_a_new_window_and_drops_frames_in_flight() {
        let mut stats = FrameStats::new(Duration::ZERO);
        let before = stats.rendered("DP-1", ms(1), ms(2));
        stats.reset(ms(5));
        stats.presented("DP-1", before, Presented::Vblank { at: ms(16), period: None });
        let json = stats.to_json(&[("DP-1".into(), 60_000)], ms(25));
        assert!(json.contains("\"window_ms\":20"), "{json}");
        assert!(json.contains("\"frames\":0"), "{json}");
        let mark = stats.rendered("DP-1", ms(20), ms(21));
        stats.presented("DP-1", mark, Presented::Vblank { at: ms(32), period: None });
        assert!(stats.to_json(&[("DP-1".into(), 60_000)], ms(40)).contains("\"frames\":1"));
    }

    #[test]
    fn window_is_bounded_but_totals_keep_counting() {
        let mut stats = FrameStats::new(Duration::ZERO);
        for frame in 0..(WINDOW as u64 + 10) {
            let start = Duration::from_micros(frame * 1000);
            let mark = stats.rendered("DP-1", start, start + Duration::from_micros(500 + (frame % 3) * 100));
            stats.presented("DP-1", mark, Presented::Submitted);
        }
        let times = &stats.outputs["DP-1"];
        assert_eq!(times.render.values.len(), WINDOW);
        assert_eq!(times.render.total, WINDOW as u64 + 10);
        let json = stats.to_json(&[("DP-1".into(), 60_000)], ms(1));
        assert!(json.contains(&format!("\"render_ms\":{{\"count\":{WINDOW},\"total\":{}", WINDOW + 10)), "{json}");
    }

    #[test]
    fn output_count_is_bounded_and_removal_forgets_an_output() {
        let mut stats = FrameStats::new(Duration::ZERO);
        for index in 0..(MAX_OUTPUTS + 4) {
            stats.render_failed(&format!("OUT-{index}"));
        }
        assert_eq!(stats.outputs.len(), MAX_OUTPUTS);
        stats.remove("OUT-0");
        assert!(!stats.outputs.contains_key("OUT-0"));
        stats.render_failed("NEW-1");
        assert!(stats.outputs.contains_key("NEW-1"));
    }

    #[test]
    fn names_are_json_escaped() {
        let stats = FrameStats::new(Duration::ZERO);
        let json = stats.to_json(&[("A\"B".into(), 0)], Duration::ZERO);
        assert!(json.contains("\"name\":\"A\\\"B\""), "{json}");
    }
}
