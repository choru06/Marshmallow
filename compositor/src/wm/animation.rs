// SPDX-License-Identifier: GPL-3.0-or-later
//! Bounded, time-based horizontal page transitions. No renderer or client state.
use std::time::{Duration, Instant};

/// Sample only intervals known to have been free of a coordinate-owning
/// grab. A release dispatch can arrive long after the last paused sample;
/// its elapsed time still belongs to the pause, not the animation.
#[derive(Debug, Clone, Copy)]
pub(crate) struct AnimationClock {
    tick: Instant,
    paused: bool,
}

impl AnimationClock {
    pub(crate) fn new(now: Instant) -> Self { Self { tick: now, paused: false } }

    pub(crate) fn sample(&mut self, now: Instant, paused: bool) -> Duration {
        let delta = now.saturating_duration_since(self.tick);
        self.tick = now;
        let was_paused = std::mem::replace(&mut self.paused, paused);
        if paused || was_paused { Duration::ZERO } else { delta }
    }
}

pub const DEFAULT_VIEWPORT_ANIMATION_MS: u16 = 180;
pub const MAX_VIEWPORT_ANIMATION_MS: u16 = 500;
pub const DEFAULT_WINDOW_ANIMATION_MS: u16 = 160;
pub const MAX_WINDOW_ANIMATION_MS: u16 = 500;
pub const DEFAULT_WORKSPACE_ANIMATION_MS: u64 = 220;
pub const MAX_WORKSPACE_ANIMATION_MS: u64 = 600;

#[derive(Debug, Clone, Copy)]
pub struct ViewportSlide {
    start: i32,
    elapsed: Duration,
    duration: Duration,
}

impl ViewportSlide {
    pub fn new(start: i32, duration_ms: u16) -> Option<Self> {
        if start == 0 || duration_ms == 0 || duration_ms > MAX_VIEWPORT_ANIMATION_MS {
            return None;
        }
        Some(Self { start, elapsed: Duration::ZERO, duration: Duration::from_millis(u64::from(duration_ms)) })
    }

    /// Cubic ease-out; use elapsed monotonic time rather than frame count.
    pub fn offset(&self) -> i32 {
        let remaining = 1.0 - (self.elapsed.as_secs_f64() / self.duration.as_secs_f64()).min(1.0);
        (f64::from(self.start) * remaining.powi(3)).round() as i32
    }

    pub fn advance(&mut self, delta: Duration) {
        self.elapsed = self.elapsed.saturating_add(delta).min(self.duration);
    }

    pub fn finished(&self) -> bool { self.elapsed >= self.duration }
}

/// A retargetable visual translation, separate from committed layout.
/// Starting a new target preserves the current interpolated position.
#[derive(Debug, Clone, Copy, Default)]
pub struct ReorderMotion {
    target: i32,
    slide: Option<ViewportSlide>,
}

impl ReorderMotion {
    pub fn offset(&self) -> i32 {
        self.target.saturating_add(self.slide.as_ref().map_or(0, ViewportSlide::offset))
    }

    pub fn retarget(&mut self, target: i32, duration_ms: u16) {
        if self.target == target { return; }
        let current = self.offset();
        self.target = target;
        self.slide = current.checked_sub(target).and_then(|delta| ViewportSlide::new(delta, duration_ms));
    }

    pub fn advance(&mut self, elapsed: Duration) -> bool {
        let Some(slide) = self.slide.as_mut() else { return false; };
        slide.advance(elapsed);
        if slide.finished() { self.slide = None; }
        true
    }
}

/// Opacity-only lifecycle transition. A caller can reverse the direction
/// from the last displayed sample without changing client geometry.
#[derive(Debug, Clone, Copy)]
pub struct OpacityTransition {
    start: f32,
    target: f32,
    elapsed: Duration,
    duration: Duration,
}

impl OpacityTransition {
    pub fn new(start: f32, target: f32, duration_ms: u16) -> Option<Self> {
        if !(0.0..=1.0).contains(&start) || !(0.0..=1.0).contains(&target)
            || start == target || duration_ms == 0 || duration_ms > MAX_WINDOW_ANIMATION_MS {
            return None;
        }
        Some(Self { start, target, elapsed: Duration::ZERO, duration: Duration::from_millis(u64::from(duration_ms)) })
    }

    /// Linear time progress in `0.0..=1.0`.
    pub fn progress(&self) -> f32 {
        (self.elapsed.as_secs_f64() / self.duration.as_secs_f64()).min(1.0) as f32
    }

    pub fn alpha(&self) -> f32 {
        let t = (self.elapsed.as_secs_f64() / self.duration.as_secs_f64()).min(1.0);
        let eased = (t * t * (3.0 - 2.0 * t)) as f32;
        (self.start + (self.target - self.start) * eased).clamp(0.0, 1.0)
    }

    pub fn advance(&mut self, delta: Duration) {
        self.elapsed = self.elapsed.saturating_add(delta).min(self.duration);
    }

    pub fn finished(&self) -> bool { self.elapsed >= self.duration }
}

/// Cubic ease-out `1 - (1 - t)^3` with exact endpoints; non-finite input is 0.
pub fn ease_out_cubic(t: f32) -> f32 {
    if !t.is_finite() { return 0.0; }
    let t = t.clamp(0.0, 1.0);
    1.0 - (1.0 - t).powi(3)
}

pub const OPEN_SCALE_START: f32 = 0.94;
pub const CLOSE_SCALE_END: f32 = 0.95;

/// Window scale while opening, `0.94 -> 1.0` over linear progress `t`.
pub fn open_scale(t: f32) -> f32 { OPEN_SCALE_START + (1.0 - OPEN_SCALE_START) * ease_out_cubic(t) }

/// Window scale while closing, `1.0 -> 0.95` over linear progress `t`.
pub fn close_scale(t: f32) -> f32 { 1.0 - (1.0 - CLOSE_SCALE_END) * ease_out_cubic(t) }

/// `(scale, alpha)` of a window opening at linear progress `t`. A zero
/// duration (reduced motion) is always the settled pose.
#[cfg(test)]
pub fn open_pose(t: f32, duration_ms: u16) -> (f32, f32) {
    if duration_ms == 0 { return (1.0, 1.0); }
    (open_scale(t), ease_out_cubic(t))
}

/// `(scale, alpha)` of a window closing at linear progress `t`. A zero
/// duration means the window is already gone: nothing is drawn.
#[cfg(test)]
pub fn close_pose(t: f32, duration_ms: u16) -> (f32, f32) {
    if duration_ms == 0 { return (1.0, 0.0); }
    (close_scale(t), 1.0 - ease_out_cubic(t))
}

/// Visual-only glide between two workspaces. The incoming windows enter from
/// `direction * slide_px` while the outgoing ghosts leave the other way.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct WorkspaceSlide {
    direction: i8,
    elapsed: Duration,
    duration: Duration,
    /// Visual state the outgoing windows had when this slide began, so an
    /// interrupted slide continues from where the eye last saw it.
    carry_offset: i32,
    carry_alpha: f32,
}

impl WorkspaceSlide {
    /// `+1` when moving to a higher workspace index, `-1` for lower, else 0.
    pub fn direction_between(from: u8, to: u8) -> i8 {
        match to.cmp(&from) {
            std::cmp::Ordering::Greater => 1,
            std::cmp::Ordering::Less => -1,
            std::cmp::Ordering::Equal => 0,
        }
    }

    /// `None` when reduced motion is requested or nothing changes. A running
    /// `previous` slide hands over its currently displayed incoming pose.
    pub fn new(from: u8, to: u8, duration_ms: u64, previous: Option<&Self>, slide_px: i32) -> Option<Self> {
        let direction = Self::direction_between(from, to);
        if direction == 0 || duration_ms == 0 { return None; }
        let duration = Duration::from_millis(duration_ms.min(MAX_WORKSPACE_ANIMATION_MS));
        let (carry_offset, carry_alpha) = previous
            .filter(|slide| !slide.finished())
            .map_or((0, 1.0), |slide| (slide.incoming_offset(slide_px), slide.incoming_alpha()));
        Some(Self { direction, elapsed: Duration::ZERO, duration, carry_offset, carry_alpha })
    }

    #[cfg(test)]
    pub fn direction(&self) -> i8 { self.direction }

    /// Linear time progress in `0.0..=1.0`.
    pub fn progress(&self) -> f32 {
        (self.elapsed.as_secs_f64() / self.duration.as_secs_f64()).min(1.0) as f32
    }

    fn eased(&self) -> f32 { ease_out_cubic(self.progress()) }

    /// Horizontal offset of the incoming windows: `direction * (1 - e) * px`.
    pub fn incoming_offset(&self, slide_px: i32) -> i32 {
        (f64::from(self.direction) * f64::from(1.0 - self.eased()) * f64::from(slide_px)).round() as i32
    }

    /// Horizontal offset of the outgoing ghosts: `-direction * e * px`,
    /// added to whatever offset an interrupted slide had reached.
    pub fn outgoing_offset(&self, slide_px: i32) -> i32 {
        let travel = -f64::from(self.direction) * f64::from(self.eased()) * f64::from(slide_px);
        self.carry_offset.saturating_add(travel.round() as i32)
    }

    pub fn incoming_alpha(&self) -> f32 { self.eased() }

    pub fn outgoing_alpha(&self) -> f32 { self.carry_alpha * (1.0 - self.eased()) }

    pub fn advance(&mut self, delta: Duration) {
        self.elapsed = self.elapsed.saturating_add(delta).min(self.duration);
    }

    pub fn finished(&self) -> bool { self.elapsed >= self.duration }
}

/// Restrained glide distance: a quarter of the output, at most 320 px.
pub fn workspace_slide_px(output_width: i32) -> i32 { (output_width / 4).clamp(0, 320) }

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn paused_intervals_never_leak_into_the_first_ungrabbed_frame() {
        let t = Instant::now();
        for gap in [1, 16, 250, 500, 30_000] {
            let mut clock = AnimationClock::new(t);
            let mut slide = ViewportSlide::new(1000, 200).unwrap();
            slide.advance(clock.sample(t + Duration::from_millis(20), false));
            let frozen = slide.offset();
            slide.advance(clock.sample(t + Duration::from_millis(21), true));
            slide.advance(clock.sample(t + Duration::from_millis(21 + gap), true));
            slide.advance(clock.sample(t + Duration::from_millis(21 + 2 * gap), false));
            assert_eq!(slide.offset(), frozen, "gap={gap}");
            slide.advance(clock.sample(t + Duration::from_millis(41 + 2 * gap), false));
            assert!(slide.offset() < frozen);
            slide.advance(clock.sample(t + Duration::from_millis(241 + 2 * gap), false));
            assert!(slide.finished());
        }
    }

    #[test]
    fn lifecycle_fades_are_monotonic_bounded_and_reversible() {
        for (start, end) in [(0.15, 1.0), (1.0, 0.0), (0.2, 0.8)] {
            let mut fade = OpacityTransition::new(start, end, 160).unwrap();
            assert_eq!(fade.alpha(), start);
            let mut previous = start;
            for _ in 0..10 {
                fade.advance(Duration::from_millis(16));
                let alpha = fade.alpha();
                assert!((0.0..=1.0).contains(&alpha));
                if start < end { assert!(alpha >= previous); }
                else { assert!(alpha <= previous); }
                previous = alpha;
            }
            assert!(fade.finished());
            assert!((fade.alpha() - end).abs() < 1e-6);
        }
        let mut fade = OpacityTransition::new(1.0, 0.0, 160).unwrap();
        fade.advance(Duration::from_millis(80));
        assert_eq!(fade.alpha(), 0.5);
        let mut reverse = OpacityTransition::new(fade.alpha(), 1.0, 160).unwrap();
        assert_eq!(reverse.alpha(), fade.alpha());
        reverse.advance(Duration::MAX);
        assert!(reverse.finished());
        assert_eq!(reverse.alpha(), 1.0);
    }

    #[test]
    fn lifecycle_fades_reject_invalid_duration_and_opacity() {
        for (start, end, duration) in [(0.0, 1.0, 0), (0.0, 1.0, 501),
            (f32::NAN, 1.0, 160), (0.0, f32::INFINITY, 160),
            (-0.1, 1.0, 160), (0.0, 1.1, 160), (0.5, 0.5, 160)] {
            assert!(OpacityTransition::new(start, end, duration).is_none());
        }
    }

    #[test]
    fn independent_settle_slides_share_wall_clock_and_finish_together() {
        let starts = [-1100, -3, 0, 17, 540];
        let mut slides = starts.map(|start| ViewportSlide::new(start, 180));
        for (start, slide) in starts.into_iter().zip(&slides) {
            assert_eq!(slide.as_ref().map_or(0, ViewportSlide::offset), start);
        }
        for slide in slides.iter_mut().flatten() {
            slide.advance(Duration::from_millis(90));
        }
        let middle = slides.map(|slide| slide.map_or(0, |slide| slide.offset()));
        assert_eq!(middle, [-138, 0, 0, 2, 68]);
        // No advancement during a grab; wall-clock time during the pause
        // is not accumulated into the next advancement.
        let frozen = slides;
        assert_eq!(frozen.map(|slide| slide.map_or(0, |slide| slide.offset())), middle);
        for slide in slides.iter_mut().flatten() {
            slide.advance(Duration::from_millis(90));
            assert!(slide.finished());
            assert_eq!(slide.offset(), 0);
        }
        assert!(starts.into_iter().all(|start| ViewportSlide::new(start, 0).is_none()));
    }

    #[test]
    fn reorder_motion_retargets_continuously_and_respects_reduced_motion() {
        let mut motion = ReorderMotion::default();
        motion.retarget(-500, 180);
        assert_eq!(motion.offset(), 0);
        assert!(motion.advance(Duration::from_millis(90)));
        let before = motion.offset();
        assert!((-500..0).contains(&before));
        motion.retarget(500, 180);
        assert_eq!(motion.offset(), before);
        assert!(motion.advance(Duration::from_millis(180)));
        assert_eq!(motion.offset(), 500);
        assert!(!motion.advance(Duration::from_millis(10)));
        motion.retarget(0, 0);
        assert_eq!(motion.offset(), 0);
    }

    #[test]
    fn slide_is_monotonic_bidirectional_and_ends_exactly_at_zero() {
        for start in [-1280, 1280] {
            let mut slide = ViewportSlide::new(start, 180).unwrap();
            assert_eq!(slide.offset(), start);
            let mut previous = start.abs();
            for _ in 0..180 {
                slide.advance(Duration::from_millis(1));
                assert!(slide.offset().abs() <= previous);
                previous = slide.offset().abs();
            }
            assert!(slide.finished());
            assert_eq!(slide.offset(), 0);
        }
    }

    #[test]
    fn time_not_frame_count_controls_progress_and_bounds() {
        let mut a = ViewportSlide::new(1000, 200).unwrap();
        let mut b = a;
        a.advance(Duration::from_millis(100));
        for _ in 0..4 { b.advance(Duration::from_millis(25)); }
        assert_eq!(a.offset(), 125);
        assert_eq!(a.offset(), b.offset());
        a.advance(Duration::MAX);
        assert!(a.finished());
        assert_eq!(a.offset(), 0);
        assert!(ViewportSlide::new(100, 0).is_none());
        assert!(ViewportSlide::new(0, 180).is_none());
        assert!(ViewportSlide::new(100, 501).is_none());
    }

    #[test]
    fn open_and_close_curves_hit_exact_endpoints_and_are_monotonic() {
        assert_eq!(open_scale(0.0), 0.94);
        assert_eq!(open_scale(1.0), 1.0);
        assert_eq!(close_scale(0.0), 1.0);
        assert!((close_scale(1.0) - 0.95).abs() < 1e-6);
        assert!((open_scale(0.5) - (0.94 + 0.06 * 0.875)).abs() < 1e-6);
        assert!((close_scale(0.5) - (1.0 - 0.05 * 0.875)).abs() < 1e-6);
        let (mut open, mut close, mut alpha) = (0.0_f32, 2.0_f32, -1.0_f32);
        for step in 0..=100 {
            let t = step as f32 / 100.0;
            let (os, oa) = open_pose(t, 160);
            let (cs, ca) = close_pose(t, 160);
            assert!(os >= open.max(0.94) - 1e-6 && cs <= close.min(1.0) + 1e-6);
            assert!(oa >= alpha - 1e-6 && (0.0..=1.0).contains(&oa) && (0.0..=1.0).contains(&ca));
            (open, close, alpha) = (os, cs, oa);
        }
        assert_eq!(open_pose(0.0, 160), (0.94, 0.0));
        assert_eq!(open_pose(1.0, 160), (1.0, 1.0));
        assert_eq!(close_pose(0.0, 160), (1.0, 1.0));
        assert_eq!(ease_out_cubic(f32::NAN), 0.0);
        assert_eq!(ease_out_cubic(2.0), 1.0);
        assert_eq!(ease_out_cubic(-1.0), 0.0);
    }

    #[test]
    fn zero_duration_open_is_instant_and_close_is_gone() {
        for t in [0.0, 0.3, 1.0] {
            assert_eq!(open_pose(t, 0), (1.0, 1.0));
            assert_eq!(close_pose(t, 0).1, 0.0);
        }
    }

    #[test]
    fn workspace_slide_direction_and_disabled_paths() {
        assert_eq!(WorkspaceSlide::direction_between(1, 2), 1);
        assert_eq!(WorkspaceSlide::direction_between(3, 1), -1);
        assert_eq!(WorkspaceSlide::direction_between(2, 2), 0);
        assert!(WorkspaceSlide::new(1, 2, 0, None, 300).is_none());
        assert!(WorkspaceSlide::new(2, 2, 220, None, 300).is_none());
        assert_eq!(WorkspaceSlide::new(1, 2, 220, None, 300).unwrap().direction(), 1);
        assert_eq!(WorkspaceSlide::new(3, 1, 220, None, 300).unwrap().direction(), -1);
        // Oversized durations are bounded rather than rejected.
        let mut slide = WorkspaceSlide::new(1, 2, 100_000, None, 300).unwrap();
        slide.advance(Duration::from_millis(600));
        assert!(slide.finished());
        assert_eq!((workspace_slide_px(1920), workspace_slide_px(800), workspace_slide_px(0)), (320, 200, 0));
    }

    #[test]
    fn workspace_slide_offsets_interpolate_and_expire() {
        for (from, to, sign) in [(1, 2, 1), (3, 1, -1)] {
            let mut slide = WorkspaceSlide::new(from, to, 200, None, 320).unwrap();
            assert_eq!(slide.incoming_offset(320), sign * 320);
            assert_eq!(slide.outgoing_offset(320), 0);
            assert_eq!((slide.incoming_alpha(), slide.outgoing_alpha()), (0.0, 1.0));
            slide.advance(Duration::from_millis(100));
            // Midpoint of ease-out cubic is 0.875 of the way there.
            assert_eq!(slide.incoming_offset(320), sign * 40);
            assert_eq!(slide.outgoing_offset(320), -sign * 280);
            assert!((slide.incoming_alpha() - 0.875).abs() < 1e-6);
            assert!((slide.outgoing_alpha() - 0.125).abs() < 1e-6);
            assert!(!slide.finished());
            slide.advance(Duration::from_millis(100));
            assert!(slide.finished());
            assert_eq!(slide.incoming_offset(320), 0);
            assert_eq!(slide.outgoing_offset(320), -sign * 320);
            assert_eq!((slide.incoming_alpha(), slide.outgoing_alpha()), (1.0, 0.0));
        }
    }

    #[test]
    fn workspace_slide_interruption_continues_from_displayed_pose() {
        let mut first = WorkspaceSlide::new(1, 2, 200, None, 320).unwrap();
        first.advance(Duration::from_millis(50));
        let (offset, alpha) = (first.incoming_offset(320), first.incoming_alpha());
        assert!(offset > 0 && alpha > 0.0 && alpha < 1.0);
        let second = WorkspaceSlide::new(2, 1, 200, Some(&first), 320).unwrap();
        // No jump: ghosts begin exactly where the incoming windows were drawn.
        assert_eq!(second.outgoing_offset(320), offset);
        assert_eq!(second.outgoing_alpha(), alpha);
        assert_eq!(second.direction(), -1);
        // A finished predecessor leaves nothing to carry.
        first.advance(Duration::from_secs(1));
        let third = WorkspaceSlide::new(2, 3, 200, Some(&first), 320).unwrap();
        assert_eq!((third.outgoing_offset(320), third.outgoing_alpha()), (0, 1.0));
    }
}
