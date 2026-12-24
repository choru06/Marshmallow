// SPDX-License-Identifier: GPL-3.0-or-later
//! What the screen magnifier looks at while the keyboard leads.
//!
//! The magnified view is built around one point (`zoom.rs`). That point is
//! the pointer, and it stays the pointer for as long as the pointer is used.
//! Someone who works from the keyboard would lose sight of it, though: a
//! window that takes the keyboard focus, or the text being typed, can lie
//! outside the part of the screen that is magnified.
//!
//! [`Follow`] decides when such a place takes the pointer's role and when the
//! pointer gets it back. It is pure: rectangles are plain numbers in global
//! logical pixels, and `zoom.rs` supplies them.
//!
//! The rules, in short:
//! - A key press hands the lead to the keyboard; moving or clicking the
//!   pointer takes it back at once and the view returns to the pointer.
//!   A touch or pen contact ends the keyboard's lead without moving the view.
//! - While the keyboard leads, a newly focused window moves the view only
//!   when the view shows neither that window's middle nor only that window.
//! - While the keyboard leads, the text caret moves the view when it leaves
//!   the view, and from then on the view stays with the caret.

/// `(x, y, width, height)` in global logical pixels.
pub type Rect = (f64, f64, f64, f64);

#[derive(Debug, Clone, Copy, PartialEq)]
enum Source {
    Window,
    Caret,
}

#[derive(Debug, Default)]
pub struct Follow {
    /// True from a key press until the pointer, a finger or a pen is used.
    keyboard_led: bool,
    /// The place that stands in for the pointer, and what put it there.
    focus: Option<((f64, f64), Source)>,
}

fn usable(rect: Rect) -> bool {
    [rect.0, rect.1, rect.2, rect.3].into_iter().all(f64::is_finite) && rect.2 > 0.0 && rect.3 > 0.0
}

fn middle(rect: Rect) -> (f64, f64) {
    (rect.0 + rect.2 / 2.0, rect.1 + rect.3 / 2.0)
}

fn holds_point(rect: Rect, point: (f64, f64)) -> bool {
    point.0 >= rect.0 && point.0 <= rect.0 + rect.2 && point.1 >= rect.1 && point.1 <= rect.1 + rect.3
}

/// True when all of `inner` lies in `outer`.
fn holds_rect(outer: Rect, inner: Rect) -> bool {
    inner.0 >= outer.0 && inner.1 >= outer.1
        && inner.0 + inner.2 <= outer.0 + outer.2 && inner.1 + inner.3 <= outer.1 + outer.3
}

/// Where the view should look for a window that took the keyboard focus, or
/// `None` when the view is fine as it is: it already shows the window's
/// middle, or it lies wholly inside the window.
pub fn window_target(view: Rect, window: Rect) -> Option<(f64, f64)> {
    if !usable(view) || !usable(window) || holds_rect(window, view) {
        return None;
    }
    let target = middle(window);
    (!holds_point(view, target)).then_some(target)
}

impl Follow {
    /// The place that stands in for the pointer, if any.
    pub fn focus(&self) -> Option<(f64, f64)> {
        self.focus.map(|(at, _)| at)
    }

    /// A key went down.
    pub fn key_pressed(&mut self) {
        self.keyboard_led = true;
    }

    /// True from a key press until the pointer, a finger or a pen is used.
    pub fn keyboard_leads(&self) -> bool {
        self.keyboard_led
    }

    /// The pointer was moved or clicked. `true`: the view changes.
    pub fn pointer_used(&mut self) -> bool {
        self.keyboard_led = false;
        self.focus.take().is_some()
    }

    /// A finger or a pen touched the screen. The view stays where it is, so
    /// that what is under the finger does not move away.
    pub fn touched(&mut self) {
        self.keyboard_led = false;
    }

    /// Forgets the place, for a magnifier that was switched off. `true`: there was one.
    pub fn clear(&mut self) -> bool {
        self.focus.take().is_some()
    }

    /// `window` took the keyboard focus while the magnifier shows `view`.
    /// `true`: the view changes.
    pub fn window_focused(&mut self, view: Rect, window: Rect) -> bool {
        if !self.keyboard_led {
            return false;
        }
        let Some(target) = window_target(view, window) else {
            return false;
        };
        self.focus = Some((target, Source::Window));
        true
    }

    /// The text caret is at `caret` while the magnifier shows `view`.
    /// `true`: the view changes.
    pub fn caret_moved(&mut self, view: Rect, caret: Rect) -> bool {
        if !self.keyboard_led || !usable(view) || !usable(caret) {
            return false;
        }
        let target = middle(caret);
        let with_caret = matches!(self.focus, Some((_, Source::Caret)));
        if !with_caret && holds_rect(view, caret) {
            return false;
        }
        if self.focus == Some((target, Source::Caret)) {
            return false;
        }
        self.focus = Some((target, Source::Caret));
        true
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A quarter of an 800x600 screen, at its top-left corner.
    const VIEW: Rect = (0.0, 0.0, 200.0, 150.0);

    fn keyboard() -> Follow {
        let mut follow = Follow::default();
        follow.key_pressed();
        follow
    }

    #[test]
    fn a_window_out_of_view_is_looked_at_in_its_middle() {
        assert_eq!(window_target(VIEW, (400.0, 300.0, 300.0, 200.0)), Some((550.0, 400.0)));
        // Partly in view, but its middle is not.
        assert_eq!(window_target(VIEW, (150.0, 100.0, 300.0, 200.0)), Some((300.0, 200.0)));
    }

    #[test]
    fn a_window_whose_middle_is_in_view_leaves_the_view_alone() {
        assert_eq!(window_target(VIEW, (50.0, 50.0, 100.0, 60.0)), None);
        assert_eq!(window_target(VIEW, (0.0, 0.0, 400.0, 300.0)), None, "the middle sits on the view's corner");
    }

    #[test]
    fn a_view_inside_the_window_stays() {
        // A maximized window: wherever the view is, it shows that window.
        assert_eq!(window_target((500.0, 400.0, 200.0, 150.0), (0.0, 0.0, 800.0, 600.0)), None);
        // One pixel out is no longer inside, and the middle is far away.
        assert_eq!(window_target((601.0, 400.0, 200.0, 150.0), (0.0, 0.0, 800.0, 600.0)), Some((400.0, 300.0)));
    }

    #[test]
    fn rectangles_that_make_no_sense_move_nothing() {
        for bad in [(0.0, 0.0, 0.0, 10.0), (0.0, 0.0, 10.0, -1.0), (f64::NAN, 0.0, 10.0, 10.0),
            (0.0, 0.0, f64::INFINITY, 10.0)] {
            assert_eq!(window_target(VIEW, bad), None, "{bad:?}");
            assert_eq!(window_target(bad, (400.0, 300.0, 300.0, 200.0)), None, "{bad:?}");
            let mut follow = keyboard();
            assert!(!follow.caret_moved(VIEW, bad), "{bad:?}");
            assert!(!follow.caret_moved(bad, (500.0, 300.0, 2.0, 18.0)), "{bad:?}");
            assert_eq!(follow.focus(), None);
        }
    }

    #[test]
    fn nothing_is_followed_until_a_key_is_pressed() {
        let mut follow = Follow::default();
        assert!(!follow.keyboard_leads());
        assert!(!follow.window_focused(VIEW, (400.0, 300.0, 300.0, 200.0)));
        assert!(!follow.caret_moved(VIEW, (500.0, 300.0, 2.0, 18.0)));
        assert_eq!(follow.focus(), None);
        follow.key_pressed();
        assert!(follow.keyboard_leads());
        assert!(follow.window_focused(VIEW, (400.0, 300.0, 300.0, 200.0)));
        assert_eq!(follow.focus(), Some((550.0, 400.0)));
        follow.touched();
        assert!(!follow.keyboard_leads());
        follow.key_pressed();
        follow.pointer_used();
        assert!(!follow.keyboard_leads());
    }

    #[test]
    fn the_pointer_takes_the_view_back() {
        let mut follow = keyboard();
        assert!(follow.window_focused(VIEW, (400.0, 300.0, 300.0, 200.0)));
        assert!(follow.pointer_used(), "the view changes");
        assert_eq!(follow.focus(), None);
        assert!(!follow.pointer_used(), "nothing more to give back");
        // A click that focuses a window is the pointer's doing: no jump.
        assert!(!follow.window_focused(VIEW, (400.0, 300.0, 300.0, 200.0)));
        assert_eq!(follow.focus(), None);
    }

    #[test]
    fn a_touch_ends_the_lead_without_moving_the_view() {
        let mut follow = keyboard();
        assert!(follow.window_focused(VIEW, (400.0, 300.0, 300.0, 200.0)));
        follow.touched();
        assert_eq!(follow.focus(), Some((550.0, 400.0)), "what is under the finger stays there");
        // The window the tap focuses does not pull the view away.
        assert!(!follow.window_focused((450.0, 325.0, 200.0, 150.0), (0.0, 0.0, 100.0, 100.0)));
        assert_eq!(follow.focus(), Some((550.0, 400.0)));
        follow.key_pressed();
        assert!(follow.window_focused((450.0, 325.0, 200.0, 150.0), (0.0, 0.0, 100.0, 100.0)));
    }

    #[test]
    fn a_focused_window_already_in_view_keeps_what_was_followed() {
        let mut follow = keyboard();
        assert!(follow.window_focused(VIEW, (400.0, 300.0, 300.0, 200.0)));
        // The view is now around (550, 400); a window in it changes nothing.
        assert!(!follow.window_focused((450.0, 325.0, 200.0, 150.0), (500.0, 350.0, 120.0, 90.0)));
        assert_eq!(follow.focus(), Some((550.0, 400.0)));
    }

    #[test]
    fn a_caret_in_view_is_left_alone_and_one_out_of_view_is_followed() {
        let mut follow = keyboard();
        assert!(!follow.caret_moved(VIEW, (100.0, 60.0, 2.0, 18.0)));
        assert_eq!(follow.focus(), None, "the pointer still leads the view");
        // Half out of the view counts as out.
        assert!(follow.caret_moved(VIEW, (199.0, 60.0, 2.0, 18.0)));
        assert_eq!(follow.focus(), Some((200.0, 69.0)));
    }

    #[test]
    fn once_followed_the_view_stays_with_the_caret() {
        let mut follow = keyboard();
        assert!(follow.caret_moved(VIEW, (500.0, 300.0, 2.0, 18.0)));
        assert_eq!(follow.focus(), Some((501.0, 309.0)));
        // Typing on: the caret is well inside the new view and still followed.
        let view = (375.0, 231.0, 200.0, 150.0);
        assert!(follow.caret_moved(view, (509.0, 300.0, 2.0, 18.0)));
        assert_eq!(follow.focus(), Some((510.0, 309.0)));
        assert!(!follow.caret_moved(view, (509.0, 300.0, 2.0, 18.0)), "the same place again changes nothing");
        // A window that takes the focus elsewhere wins over the caret.
        assert!(follow.window_focused(view, (0.0, 0.0, 100.0, 100.0)));
        assert_eq!(follow.focus(), Some((50.0, 50.0)));
        // And a caret inside that view does not pull it back.
        assert!(!follow.caret_moved((0.0, 0.0, 200.0, 150.0), (20.0, 20.0, 2.0, 18.0)));
        assert_eq!(follow.focus(), Some((50.0, 50.0)));
    }

    #[test]
    fn clearing_forgets_the_place_but_not_who_leads() {
        let mut follow = keyboard();
        assert!(!follow.clear());
        assert!(follow.window_focused(VIEW, (400.0, 300.0, 300.0, 200.0)));
        assert!(follow.clear());
        assert_eq!(follow.focus(), None);
        // The keyboard still leads: the next focus change is followed.
        assert!(follow.window_focused(VIEW, (400.0, 300.0, 300.0, 200.0)));
    }
}
