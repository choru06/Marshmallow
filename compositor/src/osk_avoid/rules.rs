// SPDX-License-Identifier: GPL-3.0-or-later
//! Rules for moving a floating window out from under an on-screen keyboard.
//!
//! Plain integers in, plain integers out, so the arithmetic and the
//! per-window memory can be tested without a Wayland display. The Smithay
//! glue is in the parent module.

/// Layer-shell namespaces that identify an on-screen keyboard: the Marshmallow
/// shell keyboard, squeekboard (`osk`) and wvkbd. Other panels and docks
/// reserve space through their exclusive zone and never move a window.
const KEYBOARD_NAMESPACES: [&str; 3] = ["marshmallow-touch-keyboard", "osk", "wvkbd"];

pub(crate) fn is_keyboard_namespace(namespace: &str) -> bool {
    KEYBOARD_NAMESPACES.contains(&namespace)
}

/// Rectangle in logical pixels, in the global coordinate space.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(crate) struct Rect {
    pub x: i32,
    pub y: i32,
    pub w: i32,
    pub h: i32,
}

impl Rect {
    // Widened edges: a client chooses its own size and margins.
    fn right(self) -> i64 {
        i64::from(self.x) + i64::from(self.w)
    }

    fn bottom(self) -> i64 {
        i64::from(self.y) + i64::from(self.h)
    }

    /// The shared part of two rectangles. Rectangles that only touch, or
    /// that have no area, share nothing.
    pub(crate) fn intersection(self, other: Rect) -> Option<Rect> {
        let x = self.x.max(other.x);
        let y = self.y.max(other.y);
        let w = self.right().min(other.right()) - i64::from(x);
        let h = self.bottom().min(other.bottom()) - i64::from(y);
        if w <= 0 || h <= 0 {
            return None;
        }
        Some(Rect { x, y, w: i32::try_from(w).ok()?, h: i32::try_from(h).ok()? })
    }

    fn contains(self, other: Rect) -> bool {
        self.x <= other.x && self.y <= other.y && self.right() >= other.right() && self.bottom() >= other.bottom()
    }
}

/// Where the top of `window` goes so that `keyboard` no longer hides it: up
/// by the hidden height, but never above `area_top`. `None` when the keyboard
/// hides none of the window, or the window cannot go any higher.
pub(crate) fn lifted_y(window: Rect, area_top: i32, keyboard: Rect) -> Option<i32> {
    window.intersection(keyboard)?;
    let hidden = window.bottom() - i64::from(keyboard.y);
    let wanted = (i64::from(window.y) - hidden).max(i64::from(area_top));
    let y = i32::try_from(wanted).ok()?;
    (y < window.y).then_some(y)
}

/// A keyboard appeared, or now covers something it did not cover before.
/// A keyboard that only redraws, shrinks or leaves gives no reason to move a
/// window the user may have placed on purpose.
pub(crate) fn keyboard_grew(previous: Option<Rect>, current: Option<Rect>) -> bool {
    match (previous, current) {
        (_, None) => false,
        (None, Some(_)) => true,
        (Some(previous), Some(current)) => !previous.contains(current),
    }
}

/// Location and size of a window, as `((x, y), (w, h))`.
pub(crate) type Placement = ((i32, i32), (i32, i32));

/// One window the compositor moved out of the keyboard's way.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(crate) struct Lift {
    /// Where the window was before the keyboard pushed it.
    pub original: (i32, i32),
    /// Where the compositor put it.
    pub moved: (i32, i32),
    /// Its size at that moment.
    pub size: (i32, i32),
}

impl Lift {
    /// The window is exactly where the compositor left it, at the same size.
    /// `None` stands for a window that is hidden or no longer floating.
    /// Anything else means the user took over and the memory is void.
    pub(crate) fn untouched(&self, placement: Option<Placement>) -> bool {
        placement == Some((self.moved, self.size))
    }

    /// The window's rectangle before the compositor moved it.
    pub(crate) fn original_rect(&self) -> Rect {
        Rect { x: self.original.0, y: self.original.1, w: self.size.0, h: self.size.1 }
    }
}

/// What to do with a remembered window.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(crate) enum Step {
    /// Leave the window and its memory alone.
    Keep,
    /// Move the window's top to this y and keep remembering it.
    MoveTo(i32),
    /// Put the window back where it was and forget it.
    Restore,
    /// The window is no longer the compositor's to move: only forget it.
    Forget,
}

/// Decide the next step for a remembered window. `placement` is its current
/// location and size while it is still an ordinary floating window on screen.
/// `wanted` is false once keyboard focus moved to another window. `keyboard`
/// is the keyboard on the window's output and `area_top` the highest y its
/// top may take there. The target always derives from the original position,
/// so a keyboard that changes height never ratchets the window upwards.
pub(crate) fn next_step(
    lift: &Lift,
    placement: Option<Placement>,
    wanted: bool,
    area_top: i32,
    keyboard: Option<Rect>,
) -> Step {
    if !lift.untouched(placement) {
        return Step::Forget;
    }
    let target = keyboard
        .filter(|_| wanted)
        .and_then(|keyboard| lifted_y(lift.original_rect(), area_top, keyboard));
    match target {
        None => Step::Restore,
        Some(y) if y == lift.moved.1 => Step::Keep,
        Some(y) => Step::MoveTo(y),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const OUTPUT: Rect = Rect { x: 0, y: 0, w: 800, h: 600 };
    const KEYBOARD: Rect = Rect { x: 0, y: 360, w: 800, h: 240 };

    fn window(x: i32, y: i32, w: i32, h: i32) -> Rect {
        Rect { x, y, w, h }
    }

    fn lift() -> Lift {
        Lift { original: (100, 300), moved: (100, 160), size: (300, 200) }
    }

    #[test]
    fn only_keyboard_namespaces_are_recognised() {
        for namespace in ["marshmallow-touch-keyboard", "osk", "wvkbd"] {
            assert!(is_keyboard_namespace(namespace), "{namespace}");
        }
        for namespace in ["", "panel", "dock", "marshmallow-dock", "osk-helper", "OSK", "keyboard"] {
            assert!(!is_keyboard_namespace(namespace), "{namespace}");
        }
    }

    #[test]
    fn intersection_ignores_touching_empty_and_off_screen_rectangles() {
        assert_eq!(KEYBOARD.intersection(OUTPUT), Some(KEYBOARD));
        assert_eq!(window(700, 500, 200, 200).intersection(OUTPUT), Some(window(700, 500, 100, 100)));
        // A keyboard that slid below its output hides nothing.
        assert_eq!(window(0, 600, 800, 240).intersection(OUTPUT), None);
        assert_eq!(window(0, 360, 800, 0).intersection(OUTPUT), None);
        assert_eq!(window(0, 360, -5, 240).intersection(OUTPUT), None);
        assert_eq!(window(800, 0, 100, 100).intersection(OUTPUT), None);
        let far = window(i32::MAX - 10, i32::MAX - 10, i32::MAX, i32::MAX);
        assert_eq!(far.intersection(far), Some(far));
        assert_eq!(far.intersection(OUTPUT), None);
    }

    #[test]
    fn a_hidden_window_rises_by_exactly_the_hidden_height() {
        // Bottom edge at 500, keyboard top at 360: 140 px are hidden.
        assert_eq!(lifted_y(window(100, 300, 300, 200), 0, KEYBOARD), Some(160));
        assert_eq!(lifted_y(window(100, 161, 300, 200), 0, KEYBOARD), Some(160));
        // Entirely beneath the keyboard: its bottom edge lands on the keyboard's top.
        assert_eq!(lifted_y(window(100, 400, 300, 100), 0, KEYBOARD), Some(260));
    }

    #[test]
    fn a_window_the_keyboard_does_not_hide_stays() {
        assert_eq!(lifted_y(window(100, 160, 300, 200), 0, KEYBOARD), None);
        assert_eq!(lifted_y(window(100, 20, 300, 200), 0, KEYBOARD), None);
        // A narrow keyboard beside the window hides nothing of it.
        let narrow = Rect { x: 500, y: 360, w: 300, h: 240 };
        assert_eq!(lifted_y(window(100, 300, 300, 200), 0, narrow), None);
        assert_eq!(lifted_y(window(100, 300, 401, 200), 0, narrow), Some(160));
        // Below a keyboard that does not reach it (another output underneath).
        assert_eq!(lifted_y(window(100, 700, 300, 200), 600, KEYBOARD), None);
    }

    #[test]
    fn the_top_edge_never_leaves_the_usable_area() {
        // 400 px tall with only 360 px above the keyboard.
        assert_eq!(lifted_y(window(100, 150, 300, 400), 0, KEYBOARD), Some(0));
        assert_eq!(lifted_y(window(100, 150, 300, 400), 30, KEYBOARD), Some(30));
        // Already as high as it may go: never pushed down or left in place as a "move".
        assert_eq!(lifted_y(window(100, 30, 300, 400), 30, KEYBOARD), None);
        assert_eq!(lifted_y(window(100, 10, 300, 400), 30, KEYBOARD), None);
    }

    #[test]
    fn extreme_coordinates_do_not_overflow() {
        let huge = window(i32::MIN, i32::MIN, i32::MAX, i32::MAX);
        assert_eq!(lifted_y(huge, i32::MIN, KEYBOARD), None);
        let tall = window(0, 0, 800, i32::MAX);
        assert_eq!(lifted_y(tall, -50, KEYBOARD), Some(-50));
        assert_eq!(lifted_y(tall, i32::MIN, KEYBOARD), Some(i32::MIN + 361));
        // The hidden height alone exceeds i32; the clamp still decides.
        let deep = Rect { x: 0, y: i32::MIN, w: 800, h: i32::MAX };
        assert_eq!(lifted_y(window(0, -10, 800, 20), i32::MIN, deep), Some(i32::MIN));
        assert_eq!(lifted_y(window(0, -10, 800, 20), -40, deep), Some(-40));
    }

    #[test]
    fn only_an_appearing_or_growing_keyboard_counts_as_grown() {
        assert!(keyboard_grew(None, Some(KEYBOARD)));
        assert!(!keyboard_grew(Some(KEYBOARD), Some(KEYBOARD)));
        assert!(!keyboard_grew(Some(KEYBOARD), None));
        assert!(!keyboard_grew(None, None));
        // Taller, wider or moved somewhere else: it covers new ground.
        assert!(keyboard_grew(Some(KEYBOARD), Some(Rect { y: 300, h: 300, ..KEYBOARD })));
        assert!(keyboard_grew(Some(Rect { x: 100, w: 600, ..KEYBOARD }), Some(KEYBOARD)));
        assert!(keyboard_grew(Some(KEYBOARD), Some(Rect { x: 800, ..KEYBOARD })));
        // Shorter: nothing new is hidden.
        assert!(!keyboard_grew(Some(KEYBOARD), Some(Rect { y: 500, h: 100, ..KEYBOARD })));
    }

    #[test]
    fn a_window_is_untouched_only_at_the_exact_place_and_size() {
        let lift = lift();
        assert!(lift.untouched(Some(((100, 160), (300, 200)))));
        assert!(!lift.untouched(Some(((100, 161), (300, 200)))));
        assert!(!lift.untouched(Some(((101, 160), (300, 200)))));
        assert!(!lift.untouched(Some(((100, 160), (300, 201)))));
        // Back at the original position is the user's doing as well.
        assert!(!lift.untouched(Some(((100, 300), (300, 200)))));
        assert!(!lift.untouched(None));
    }

    #[test]
    fn a_remembered_window_stays_while_the_same_keyboard_hides_its_origin() {
        let placement = Some(((100, 160), (300, 200)));
        assert_eq!(next_step(&lift(), placement, true, 0, Some(KEYBOARD)), Step::Keep);
    }

    #[test]
    fn a_remembered_window_returns_when_nothing_hides_its_origin_any_more() {
        let placement = Some(((100, 160), (300, 200)));
        // The keyboard left.
        assert_eq!(next_step(&lift(), placement, true, 0, None), Step::Restore);
        // It shrank below the window's original bottom edge.
        let small = Rect { y: 500, h: 100, ..KEYBOARD };
        assert_eq!(next_step(&lift(), placement, true, 0, Some(small)), Step::Restore);
        // Keyboard focus moved to another window.
        assert_eq!(next_step(&lift(), placement, false, 0, Some(KEYBOARD)), Step::Restore);
        // A new top panel leaves no room above the original position.
        assert_eq!(next_step(&lift(), placement, true, 300, Some(KEYBOARD)), Step::Restore);
    }

    #[test]
    fn a_remembered_window_follows_a_keyboard_that_changes_height() {
        let placement = Some(((100, 160), (300, 200)));
        let taller = Rect { y: 300, h: 300, ..KEYBOARD };
        assert_eq!(next_step(&lift(), placement, true, 0, Some(taller)), Step::MoveTo(100));
        let shorter = Rect { y: 450, h: 150, ..KEYBOARD };
        assert_eq!(next_step(&lift(), placement, true, 0, Some(shorter)), Step::MoveTo(250));
        // Measured from the original position, so the clamp applies afresh.
        assert_eq!(next_step(&lift(), placement, true, 120, Some(taller)), Step::MoveTo(120));
    }

    #[test]
    fn a_window_the_user_took_over_is_only_forgotten() {
        for placement in [
            None,
            Some(((100, 300), (300, 200))),
            Some(((40, 20), (300, 200))),
            Some(((100, 160), (320, 200))),
        ] {
            assert_eq!(next_step(&lift(), placement, true, 0, Some(KEYBOARD)), Step::Forget, "{placement:?}");
            assert_eq!(next_step(&lift(), placement, false, 0, None), Step::Forget, "{placement:?}");
        }
    }
}
