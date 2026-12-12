// SPDX-License-Identifier: GPL-3.0-or-later
//! Accessibility screen magnifier policy. Pure math: the renderer scales the
//! finished scene around the pointer, so the pointer hotspot never moves on
//! screen and the viewport can never leave the output (no black bars).

pub const MIN_ZOOM: f64 = 1.0;
pub const MAX_ZOOM: f64 = 4.0;
pub const ZOOM_STEP: f64 = 0.25;

/// True when `factor` actually magnifies (rejects NaN and `1.0`).
pub fn is_zoomed(factor: f64) -> bool {
    factor.is_finite() && factor > MIN_ZOOM
}

/// Clamp to `1.0..=4.0` and snap to the quarter steps the bindings use.
pub fn clamp(factor: f64) -> f64 {
    if !factor.is_finite() { return MIN_ZOOM; }
    ((factor.clamp(MIN_ZOOM, MAX_ZOOM) / ZOOM_STEP).round() * ZOOM_STEP).clamp(MIN_ZOOM, MAX_ZOOM)
}

/// One keyboard step: `+1` in, `-1` out.
pub fn step(current: f64, direction: i32) -> f64 {
    clamp(clamp(current) + ZOOM_STEP * f64::from(direction.signum()))
}

/// Whole-percent label value, e.g. `1.5` -> `150`.
pub fn percent(factor: f64) -> u16 {
    (clamp(factor) * 100.0).round() as u16
}

/// Fixed point of the magnification, in output-local physical pixels: the
/// pointer, clamped into the output. Scaling about it keeps the hotspot in
/// place and maps the output edges at or beyond the screen edges.
pub fn pivot(pointer: (f64, f64), size: (i32, i32)) -> (i32, i32) {
    let axis = |value: f64, extent: i32| {
        let value = if value.is_finite() { value } else { 0.0 };
        value.round().clamp(0.0, f64::from(extent.max(1) - 1)) as i32
    };
    (axis(pointer.0, size.0), axis(pointer.1, size.1))
}

#[cfg(test)]
/// Region of the unzoomed output that fills the screen, as `(x, y, w, h)`.
pub fn viewport(factor: f64, pivot: (i32, i32), size: (i32, i32)) -> (f64, f64, f64, f64) {
    let factor = clamp(factor);
    let (w, h) = (f64::from(size.0), f64::from(size.1));
    (f64::from(pivot.0) * (1.0 - 1.0 / factor), f64::from(pivot.1) * (1.0 - 1.0 / factor),
     w / factor, h / factor)
}

impl crate::state::State {
    pub(crate) fn step_zoom(&mut self, direction: i32) {
        self.set_zoom(step(self.zoom_factor, direction));
    }

    pub(crate) fn reset_zoom(&mut self) {
        self.set_zoom(MIN_ZOOM);
    }

    /// Zoom keys do nothing under the session lock: the lock screen is
    /// always drawn at 100% and nothing may change magnification behind it.
    fn set_zoom(&mut self, factor: f64) {
        if self.lock.is_locked() { return; }
        let factor = clamp(factor);
        self.zoom_factor = factor;
        self.show_osd(crate::osd::OsdKind::Zoom(percent(factor)));
        self.needs_redraw = true;
    }

    /// Magnification and the global pointer position for `output`'s scene.
    /// There is one zoom level, and it belongs to the output under the
    /// pointer: moving the pointer to another display carries the
    /// magnification there and the display it left returns to 100%. `None`
    /// while locked, at 100%, or when the pointer is not on `output`.
    pub(crate) fn zoom_scene_on(&self, output: &smithay::output::Output)
        -> Option<(f64, smithay::utils::Point<f64, smithay::utils::Logical>)> {
        if self.lock.is_locked() || !is_zoomed(self.zoom_factor) { return None; }
        let pointer = self.seat.get_pointer()?.current_location();
        self.space.output_geometry(output)?.to_f64().contains(pointer).then_some((clamp(self.zoom_factor), pointer))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn steps_clamp_to_the_documented_range() {
        assert_eq!(step(1.0, 1), 1.25);
        assert_eq!(step(1.0, -1), 1.0);
        assert_eq!(step(4.0, 1), 4.0);
        assert_eq!(step(3.75, 1), 4.0);
        assert_eq!(step(1.25, -1), 1.0);
        assert_eq!(clamp(f64::NAN), 1.0);
        assert_eq!(clamp(9.0), 4.0);
        assert_eq!(clamp(-3.0), 1.0);
        assert_eq!(clamp(1.6), 1.5);
        assert!(!is_zoomed(1.0) && !is_zoomed(f64::NAN) && is_zoomed(1.25));
        assert_eq!((percent(1.5), percent(1.0), percent(4.0), percent(8.0)), (150, 100, 400, 400));
    }

    #[test]
    fn viewport_never_leaves_the_output() {
        let size = (1280, 720);
        for factor in [1.25, 1.5, 2.0, 4.0] {
            for pointer in [(0.0, 0.0), (1279.0, 719.0), (640.0, 360.0), (-50.0, 9000.0), (0.0, 719.0)] {
                let p = pivot(pointer, size);
                let (x, y, w, h) = viewport(factor, p, size);
                assert!(x >= -1e-9 && y >= -1e-9, "{factor} {pointer:?}");
                assert!(x + w <= 1280.0 + 1e-9 && y + h <= 720.0 + 1e-9, "{factor} {pointer:?}");
                // The hotspot keeps its screen position.
                let screen_x = (f64::from(p.0) - x) * factor;
                assert!((screen_x - f64::from(p.0)).abs() < 1e-6);
            }
        }
        assert_eq!(pivot((f64::NAN, 5.0), size), (0, 5));
    }
}
