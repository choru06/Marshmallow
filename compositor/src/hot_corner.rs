// SPDX-License-Identifier: GPL-3.0-or-later
//! Top-left hot corner. Entering the corner from outside toggles the
//! overview once; the trigger re-arms only after the pointer has clearly
//! left, and a cooldown absorbs bounces. Pure policy, no compositor state.

use std::time::{Duration, Instant};

/// Inclusive trigger zone, in logical pixels from the output's top-left.
pub const ZONE: f64 = 4.0;
/// The pointer must travel past this on either axis before the corner re-arms.
pub const REARM_DISTANCE: f64 = 24.0;
pub const COOLDOWN: Duration = Duration::from_millis(600);

#[derive(Debug, Default)]
pub struct HotCorner {
    armed: bool,
    last_trigger: Option<Instant>,
}

impl HotCorner {
    /// Feed the pointer position relative to its output. Returns true exactly
    /// when the corner fires. Entering the zone always consumes the arm, so a
    /// pointer parked in the corner or bounced during the cooldown never
    /// fires late.
    pub fn update(&mut self, local: (f64, f64), now: Instant, enabled: bool) -> bool {
        if !enabled || !local.0.is_finite() || !local.1.is_finite() {
            self.armed = false;
            return false;
        }
        if local.0 > REARM_DISTANCE || local.1 > REARM_DISTANCE {
            self.armed = true;
            return false;
        }
        let inside = local.0 <= ZONE && local.1 <= ZONE;
        if !inside || !self.armed { return false; }
        self.armed = false;
        if self.last_trigger.is_some_and(|last| now.saturating_duration_since(last) < COOLDOWN) {
            return false;
        }
        self.last_trigger = Some(now);
        true
    }

    /// Forget any pending entry (lock, grab, fullscreen, switcher...).
    pub fn disarm(&mut self) { self.armed = false; }
}

impl crate::state::State {
    /// Run the hot corner for the pointer's new `location` and toggle the
    /// overview when it fires. Anything that already owns the pointer, or a
    /// surface the user must not be pulled out of, suppresses and disarms it.
    pub(crate) fn update_hot_corner(&mut self, location: smithay::utils::Point<f64, smithay::utils::Logical>) {
        let Some(geometry) = self.space.outputs()
            .filter_map(|output| self.space.output_geometry(output))
            .find(|geometry| geometry.to_f64().contains(location)) else {
            self.hot_corner.disarm();
            return;
        };
        let local = (location.x - f64::from(geometry.loc.x), location.y - f64::from(geometry.loc.y));
        let pointer_busy = self.seat.get_pointer()
            .map_or(true, |pointer| pointer.is_grabbed()) || !self.buttons_down.is_empty();
        let fullscreen_here = self.stack.visible_bottom_to_top().any(|window|
            crate::shell::window_is_fullscreen(window)
                && self.space.element_geometry(window).is_some_and(|rect| rect.overlaps(geometry)));
        let enabled = self.config.hot_corner_overview
            && !self.lock.is_locked()
            && !pointer_busy
            && !fullscreen_here
            && self.switcher.is_none()
            && self.drop_preview_scene().is_none();
        if self.hot_corner.update(local, std::time::Instant::now(), enabled) {
            self.toggle_overview();
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn fires_once_on_entry_from_outside() {
        let mut corner = HotCorner::default();
        let t0 = Instant::now();
        assert!(!corner.update((0.0, 0.0), t0, true), "starting in the corner never fires");
        assert!(!corner.update((100.0, 100.0), t0, true));
        assert!(corner.update((0.0, 0.0), t0, true));
        assert!(!corner.update((1.0, 1.0), t0, true), "sitting in the corner does not repeat");
    }

    #[test]
    fn cooldown_blocks_and_distance_rearms() {
        let mut corner = HotCorner::default();
        let t0 = Instant::now();
        corner.update((200.0, 200.0), t0, true);
        assert!(corner.update((0.0, 0.0), t0, true));
        // Leaving only to 10px does not re-arm.
        corner.update((10.0, 10.0), t0, true);
        assert!(!corner.update((0.0, 0.0), t0 + Duration::from_secs(5), true));
        // Past 24px re-arms, but the cooldown still swallows an immediate entry.
        corner.update((30.0, 2.0), t0 + Duration::from_millis(100), true);
        assert!(!corner.update((0.0, 0.0), t0 + Duration::from_millis(200), true));
        // Entry consumed the arm; a fresh excursion after the cooldown fires.
        corner.update((2.0, 40.0), t0 + Duration::from_millis(700), true);
        assert!(corner.update((4.0, 4.0), t0 + Duration::from_millis(800), true));
        assert!(!corner.update((5.0, 0.0), t0 + Duration::from_secs(9), true), "5px is outside the zone");
    }

    #[test]
    fn disabled_or_disarmed_never_fires() {
        let mut corner = HotCorner::default();
        let t0 = Instant::now();
        corner.update((100.0, 100.0), t0, true);
        assert!(!corner.update((0.0, 0.0), t0, false));
        corner.update((100.0, 100.0), t0, true);
        corner.disarm();
        assert!(!corner.update((0.0, 0.0), t0, true));
        assert!(!corner.update((f64::NAN, 0.0), t0, true));
    }
}
