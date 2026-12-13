// SPDX-License-Identifier: GPL-3.0-or-later
//! Accessibility screen magnifier policy. Pure math: the renderer scales the
//! finished scene around the pointer, so the pointer hotspot never moves on
//! screen and the viewport can never leave the output (no black bars).
//!
//! [`OutputZoom`] is the one description of that transform. The renderer takes
//! its factor and pivot, and absolute input (touch, pen) maps what the user
//! touched on screen back to the scene drawn there with the exact inverse.

use smithay::{output::Output, utils::{Logical, Physical, Point, Size}};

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

/// Magnification of one output in output-local physical pixels, as drawn:
/// `screen = pivot + (scene - pivot) * factor`.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Magnifier {
    pub factor: f64,
    pub pivot: (i32, i32),
}

impl Magnifier {
    /// `None` when `factor` does not magnify. `pointer` is output-local
    /// physical and `size` the output's physical size in render orientation;
    /// the pivot is the pointer clamped into the output.
    pub fn new(factor: f64, pointer: (f64, f64), size: (i32, i32)) -> Option<Self> {
        is_zoomed(factor).then(|| Self { factor: clamp(factor), pivot: pivot(pointer, size) })
    }

    /// Where a scene point is drawn on screen.
    #[cfg(test)]
    pub fn to_screen(self, scene: (f64, f64)) -> (f64, f64) {
        let (px, py) = (f64::from(self.pivot.0), f64::from(self.pivot.1));
        (px + (scene.0 - px) * self.factor, py + (scene.1 - py) * self.factor)
    }

    /// The scene point drawn at a screen point: the exact inverse of
    /// `Magnifier::to_screen`. Because the pivot lies inside the output,
    /// every screen point of the output maps inside the output.
    pub fn to_scene(self, screen: (f64, f64)) -> (f64, f64) {
        let (px, py) = (f64::from(self.pivot.0), f64::from(self.pivot.1));
        (px + (screen.0 - px) / self.factor, py + (screen.1 - py) / self.factor)
    }
}

/// An output's [`Magnifier`] together with the output's layout origin and
/// scale, so it maps global logical positions. Built the same way for the
/// renderer and for input.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct OutputZoom {
    pub magnifier: Magnifier,
    origin: (f64, f64),
    scale: f64,
}

impl OutputZoom {
    /// `pointer` is global logical, `origin` the output's layout position,
    /// `scale` its fractional scale and `size` its physical size in render
    /// orientation. `None` when `factor` does not magnify.
    pub fn new(factor: f64, pointer: Point<f64, Logical>, origin: Point<i32, Logical>, scale: f64,
        size: Size<i32, Physical>) -> Option<Self> {
        let origin = (f64::from(origin.x), f64::from(origin.y));
        let local = ((pointer.x - origin.0) * scale, (pointer.y - origin.1) * scale);
        Magnifier::new(factor, local, (size.w, size.h)).map(|magnifier| Self { magnifier, origin, scale })
    }

    /// [`OutputZoom::new`] with `output`'s current mode and transform.
    pub fn for_output(output: &Output, factor: f64, pointer: Point<f64, Logical>, origin: Point<i32, Logical>,
        scale: f64) -> Option<Self> {
        let size = output.current_transform().transform_size(output.current_mode()?.size);
        Self::new(factor, pointer, origin, scale, size)
    }

    /// Global logical position drawn at `screen`, a global logical position
    /// on this output as the user sees it.
    pub fn to_scene(self, screen: Point<f64, Logical>) -> Point<f64, Logical> {
        self.global(self.magnifier.to_scene(self.local(screen)))
    }

    /// Where the scene position `scene` appears on screen.
    #[cfg(test)]
    pub fn to_screen(self, scene: Point<f64, Logical>) -> Point<f64, Logical> {
        self.global(self.magnifier.to_screen(self.local(scene)))
    }

    /// Output-local physical pixels of a global logical position.
    fn local(self, global: Point<f64, Logical>) -> (f64, f64) {
        ((global.x - self.origin.0) * self.scale, (global.y - self.origin.1) * self.scale)
    }

    /// Global logical position of output-local physical pixels.
    fn global(self, local: (f64, f64)) -> Point<f64, Logical> {
        (self.origin.0 + local.0 / self.scale, self.origin.1 + local.1 / self.scale).into()
    }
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

    /// Absolute input (touch, pen) on `output`: the scene position drawn
    /// where the user touched. `screen` is the global logical position the
    /// device maps to at 100%; on a magnified output it is taken through the
    /// renderer's exact inverse, so a tap hits what is visible under the
    /// finger. Unzoomed outputs return it unchanged. The focal point stays
    /// the pointer: touch and pen never move the magnified view.
    pub(crate) fn screen_to_scene(&self, output: &Output, screen: Point<f64, Logical>) -> Point<f64, Logical> {
        let Some((factor, pointer)) = self.zoom_scene_on(output) else { return screen; };
        let Some(origin) = self.space.output_geometry(output).map(|geometry| geometry.loc) else { return screen; };
        OutputZoom::for_output(output, factor, pointer, origin, output.current_scale().fractional_scale())
            .map_or(screen, |zoom| zoom.to_scene(screen))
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

    fn close(a: (f64, f64), b: (f64, f64)) -> bool {
        (a.0 - b.0).abs() < 1e-9 && (a.1 - b.1).abs() < 1e-9
    }

    #[test]
    fn inverse_mapping_round_trips_and_keeps_the_pivot_fixed() {
        let size = (1280, 720);
        for factor in [1.25, 1.5, 2.0, 3.75, 4.0] {
            for pointer in [(0.0, 0.0), (640.0, 360.0), (1279.0, 719.0), (17.3, 702.9)] {
                let magnifier = Magnifier::new(factor, pointer, size).expect("magnifies");
                let fixed = (f64::from(magnifier.pivot.0), f64::from(magnifier.pivot.1));
                assert!(close(magnifier.to_scene(fixed), fixed), "{factor} {pointer:?}");
                for point in [(0.0, 0.0), (1280.0, 720.0), (311.5, 42.25), (1000.0, 700.0), (-20.0, 900.0)] {
                    assert!(close(magnifier.to_scene(magnifier.to_screen(point)), point), "{factor} {pointer:?} {point:?}");
                    assert!(close(magnifier.to_screen(magnifier.to_scene(point)), point), "{factor} {pointer:?} {point:?}");
                }
                // The screen's corners land on the viewport the renderer shows.
                let (x, y, w, h) = viewport(factor, magnifier.pivot, size);
                assert!(close(magnifier.to_scene((0.0, 0.0)), (x, y)), "{factor} {pointer:?}");
                assert!(close(magnifier.to_scene((1280.0, 720.0)), (x + w, y + h)), "{factor} {pointer:?}");
            }
        }
    }

    #[test]
    fn inverse_mapping_clamps_the_pivot_so_every_screen_point_stays_on_the_output() {
        let size = (1280, 720);
        for factor in [1.25, 2.0, 4.0] {
            // Pointers on or past the edges clamp like the renderer's pivot.
            for pointer in [(-50.0, 9000.0), (1280.0, 720.0), (f64::NAN, f64::INFINITY), (5000.0, -1.0)] {
                let magnifier = Magnifier::new(factor, pointer, size).expect("magnifies");
                assert_eq!(magnifier.pivot, pivot(pointer, size));
                for screen in [(0.0, 0.0), (1280.0, 0.0), (0.0, 720.0), (1280.0, 720.0), (640.0, 1.0)] {
                    let (x, y) = magnifier.to_scene(screen);
                    assert!((-1e-9..=1280.0 + 1e-9).contains(&x) && (-1e-9..=720.0 + 1e-9).contains(&y),
                        "{factor} {pointer:?} {screen:?} -> ({x}, {y})");
                }
            }
        }
        let corner = Magnifier::new(2.0, (0.0, 0.0), size).unwrap();
        assert!(close(corner.to_scene((0.0, 0.0)), (0.0, 0.0)), "a corner pivot pins that corner");
        assert!(close(corner.to_scene((1280.0, 720.0)), (640.0, 360.0)));
        // 100% and unusable factors are not magnifiers, so input passes through.
        assert!(Magnifier::new(1.0, (10.0, 10.0), size).is_none());
        assert!(Magnifier::new(f64::NAN, (10.0, 10.0), size).is_none());
        // Factors snap exactly as the renderer snaps them.
        assert_eq!(Magnifier::new(1.6, (10.0, 10.0), size).unwrap().factor, 1.5);
        assert_eq!(Magnifier::new(9.0, (10.0, 10.0), size).unwrap().factor, 4.0);
    }

    #[test]
    fn output_zoom_maps_global_logical_positions_through_origin_and_scale() {
        // A 1920x1080 mode at scale 1.5 is 1280x720 logical, placed at (800, -100).
        let origin: Point<i32, Logical> = (800, -100).into();
        let pointer: Point<f64, Logical> = (1300.0, 200.0).into();
        let zoom = OutputZoom::new(2.0, pointer, origin, 1.5, (1920, 1080).into()).expect("magnifies");
        assert_eq!(zoom.magnifier, Magnifier { factor: 2.0, pivot: (750, 450) });
        let at = |p: Point<f64, Logical>| (p.x, p.y);
        assert!(close(at(zoom.to_scene(pointer)), at(pointer)), "the pointer sees what is under it");
        for point in [(800.0, -100.0), (2080.0, 620.0), (1000.5, 333.25), (1999.0, -99.0)] {
            let point: Point<f64, Logical> = point.into();
            assert!(close(at(zoom.to_scene(zoom.to_screen(point))), at(point)), "{point:?}");
            assert!(close(at(zoom.to_screen(zoom.to_scene(point))), at(point)), "{point:?}");
        }
        // The output's top-left screen corner shows the viewport's corner:
        // 1300 - 500 / 2 = 1050 and 200 - 300 / 2 = 50.
        assert!(close(at(zoom.to_scene((800.0, -100.0).into())), (1050.0, 50.0)));
        assert!(close(at(zoom.to_scene((2080.0, 620.0).into())), (1690.0, 410.0)));
        assert!(OutputZoom::new(1.0, pointer, origin, 1.5, (1920, 1080).into()).is_none());
    }
}
