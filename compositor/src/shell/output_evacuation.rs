// SPDX-License-Identifier: GPL-3.0-or-later
//! An output leaving the layout and coming back.
//!
//! When an output is unplugged, turned off or covered by a closed laptop lid,
//! the remaining outputs take over what it showed: its windows (also those
//! hidden on other workspaces or minimized), the layer surfaces that named no
//! output, the pointer, and, for the primary output, the primary role. Each
//! window remembers where it was, and goes back when that output returns
//! while the window is still on the output it was moved to.
use smithay::{
    output::Output,
    reexports::wayland_protocols::xdg::shell::server::xdg_toplevel,
    utils::{Logical, Point, Rectangle, Size},
};
use tracing::info;

use super::{
    has_state, ssd_client_rect, with_extra, Window,
    multi_output::{center_of, clamp_into, distance_sq, overlap_area},
};
use crate::state::State;

/// Where a window was before its output left the layout.
#[derive(Debug, Clone)]
pub(super) struct OutputHome {
    /// Name of the output the window was moved off.
    output: String,
    /// Offset of the window origin from that output's origin.
    offset: Point<i32, Logical>,
    /// Floating size before it was shrunk to fit, if it was.
    size: Option<Size<i32, Logical>>,
    /// Name of the output the window was moved to. It only goes home from
    /// there, so a window the user moved on elsewhere stays.
    moved_to: String,
}

/// Logical size of an output from its mode, transform and scale. Used for an
/// output that is not in the layout, whose geometry the space no longer has.
fn logical_size(output: &Output) -> Size<i32, Logical> {
    let Some(mode) = output.current_mode() else { return Size::from((1, 1)) };
    let size: Size<i32, Logical> = output
        .current_transform()
        .transform_size(mode.size)
        .to_f64()
        .to_logical(output.current_scale().fractional_scale())
        .to_i32_round();
    Size::from((size.w.max(1), size.h.max(1)))
}

/// Last global geometry of an output, also while it is not in the layout.
pub(crate) fn last_output_rect(output: &Output) -> Rectangle<i32, Logical> {
    Rectangle::new(output.current_location(), logical_size(output))
}

/// Map `point` from one rectangle into the same relative spot of another.
fn map_relative(point: Point<i32, Logical>, from: Rectangle<i32, Logical>, to: Rectangle<i32, Logical>) -> Point<i32, Logical> {
    let axis = |value: i32, from_loc: i32, from_len: i32, to_loc: i32, to_len: i32| {
        let fraction = (f64::from(value) - f64::from(from_loc)) / f64::from(from_len.max(1));
        let fraction = if fraction.is_finite() { fraction.clamp(0.0, 1.0) } else { 0.5 };
        (f64::from(to_loc) + fraction * f64::from(to_len)).round() as i32
    };
    Point::from((
        axis(point.x, from.loc.x, from.size.w, to.loc.x, to.size.w),
        axis(point.y, from.loc.y, from.size.h, to.loc.y, to.size.h),
    ))
}

impl State {
    /// The output that holds the primary role in the layout: the primary
    /// output while it is in the layout, otherwise the remaining output
    /// nearest to where it was (earlier outputs win ties). Workspace
    /// arrangements, the scrolling layout, Overview, the window switcher,
    /// on-screen messages and anything that names no output use it.
    pub(crate) fn layout_primary(&self) -> Output {
        if self.is_mapped_output(&self.output) {
            return self.output.clone();
        }
        self.nearest_output_in_layout(last_output_rect(&self.output))
            .unwrap_or_else(|| self.output.clone())
    }

    /// The output in the layout nearest to `rect`'s centre; earlier outputs
    /// win ties.
    fn nearest_output_in_layout(&self, rect: Rectangle<i32, Logical>) -> Option<Output> {
        let center = center_of(rect);
        let mut best: Option<(Output, i64)> = None;
        for output in self.outputs() {
            let Some(geometry) = self.space.output_geometry(output) else { continue };
            let distance = distance_sq(&geometry, center);
            if best.as_ref().map_or(true, |(_, best)| distance < *best) {
                best = Some((output.clone(), distance));
            }
        }
        best.map(|(output, _)| output)
    }

    /// Whether an output other than `output` is in the layout.
    pub(crate) fn other_output_in_layout(&self, output: &Output) -> bool {
        self.outputs().any(|other| other != output && self.is_mapped_output(other))
    }

    /// Take `output` out of the layout and move what it showed to the
    /// remaining outputs. The caller still runs `output_layout_changed`.
    pub(crate) fn take_output_out_of_layout(&mut self, output: &Output) {
        let Some(last) = self.space.output_geometry(output) else { return };
        self.space.unmap_output(output);
        self.evacuate_output(output, last);
    }

    /// Put `output` back into the layout at its last position, or right of
    /// the other outputs when that spot is taken now, and bring back what was
    /// moved off it. The caller still runs `output_layout_changed`.
    // Only native sessions turn displays back on outside tests.
    #[cfg_attr(not(feature = "native-session"), allow(dead_code))]
    pub(crate) fn return_output_to_layout(&mut self, output: &Output) {
        if self.is_mapped_output(output) { return; }
        let mut location = output.current_location();
        let size = logical_size(output);
        let taken = self.outputs().filter(|other| *other != output)
            .filter_map(|other| self.space.output_geometry(other))
            .any(|other| other.overlaps(Rectangle::new(location, size)));
        if taken {
            let right = self.outputs().filter(|other| *other != output)
                .filter_map(|other| self.space.output_geometry(other))
                .map(|other| other.loc.x.saturating_add(other.size.w))
                .max()
                .unwrap_or(0);
            location = Point::from((right, 0));
            output.change_current_state(None, None, None, Some(location));
        }
        self.space.map_output(output, location);
        self.return_to_output(output);
        info!(output = %output.name(), "output is back in the layout");
    }

    /// `output` has just left the layout; `last` is where it was. Its windows,
    /// the layer surfaces that named no output and the pointer move to the
    /// remaining output nearest to it, keeping their relative position.
    pub(crate) fn evacuate_output(&mut self, output: &Output, last: Rectangle<i32, Logical>) {
        let Some(target) = self.nearest_output_in_layout(last) else { return };
        let target_rect = self.output_rect(&target);
        let windows: Vec<Window> = self.stack.all().cloned().collect();
        let mut moved = 0usize;
        for window in &windows {
            if self.evacuate_window(window, output, last, &target) {
                moved += 1;
            }
        }
        if moved > 0 {
            self.sync_space();
        }
        self.move_layer_surfaces(output, &target);
        if let Some(pointer) = self.seat.get_pointer() {
            let location = pointer.current_location();
            let on_screen = self.output_at(location).is_some();
            if !on_screen {
                let point = map_relative(location.to_i32_round(), last, target_rect);
                let point = Point::<f64, Logical>::from((
                    f64::from(point.x.clamp(target_rect.loc.x, target_rect.loc.x + target_rect.size.w - 1)),
                    f64::from(point.y.clamp(target_rect.loc.y, target_rect.loc.y + target_rect.size.h - 1)),
                ));
                let time = std::time::Duration::from(self.clock.now()).as_millis() as u32;
                // A warp is not the user reaching for the hot corner.
                self.hot_corner.disarm();
                self.on_pointer_motion(point, time);
            }
        }
        self.update_focus();
        self.refresh_workspace_pointer();
        self.needs_redraw = true;
        info!(from = %output.name(), to = %target.name(), windows = moved, "output left the layout; moved its contents");
    }

    /// Geometry of a window on screen, or where it was hidden or minimized.
    fn window_rect_anywhere(&self, window: &Window) -> Option<Rectangle<i32, Logical>> {
        self.space.element_geometry(window).or_else(|| {
            with_extra(window, |extra| extra.minimized_at)
                .map(|location| Rectangle::new(location, window.geometry().size))
        })
    }

    fn is_floating(&self, window: &Window) -> bool {
        !self.is_snapped(window)
            && !has_state(window, xdg_toplevel::State::Maximized)
            && !has_state(window, xdg_toplevel::State::Fullscreen)
    }

    /// Move one window off `output` when that output showed most of it.
    fn evacuate_window(&mut self, window: &Window, output: &Output, last: Rectangle<i32, Logical>, target: &Output) -> bool {
        with_extra(window, |extra| {
            if extra.placement_output.as_ref() == Some(output) {
                extra.placement_output = None;
            }
        });
        let Some(rect) = self.window_rect_anywhere(window) else { return false };
        let on_gone = overlap_area(last, rect);
        let elsewhere = self.space.outputs()
            .filter_map(|other| self.space.output_geometry(other))
            .map(|other| overlap_area(other, rect))
            .max()
            .unwrap_or(0);
        let belongs = if on_gone == 0 && elsewhere == 0 {
            last.contains(center_of(rect))
        } else {
            on_gone > elsewhere
        };
        if !belongs { return false; }
        let floating = self.is_floating(window);
        let area = ssd_client_rect(window, self.usable_area_of(target), false);
        let size = if floating {
            Size::from((rect.size.w.min(area.size.w).max(1), rect.size.h.min(area.size.h).max(1)))
        } else {
            rect.size
        };
        let center = map_relative(center_of(rect), last, area);
        let origin = clamp_into(center - Point::from((size.w / 2, size.h / 2)), size, area);
        let shrunk = (size != rect.size).then_some(rect.size);
        let resize = (size != rect.size).then_some(size);
        let target_name = target.name();
        with_extra(window, |extra| {
            match &mut extra.output_home {
                // Moved again before getting home: remember the latest output
                // it was moved to, keep where its home is.
                Some(home) => home.moved_to = target_name,
                None => {
                    extra.output_home = Some(OutputHome {
                        output: output.name(),
                        offset: rect.loc - last.loc,
                        size: shrunk,
                        moved_to: target_name,
                    });
                }
            }
            if extra.snap_output.as_ref() == Some(output) {
                extra.snap_output = Some(target.clone());
            }
        });
        self.place_window(window, rect, origin, resize);
        true
    }

    /// `output` joined the layout again: windows that were moved off it and
    /// are still on the output they were moved to go back to where they were.
    pub(crate) fn return_to_output(&mut self, output: &Output) {
        let Some(geometry) = self.space.output_geometry(output) else { return };
        let name = output.name();
        let windows: Vec<Window> = self.stack.all().cloned().collect();
        let mut moved = 0usize;
        for window in &windows {
            let Some(home) = with_extra(window, |extra| {
                extra.output_home.as_ref().filter(|home| home.output == name).cloned()
            }) else { continue };
            with_extra(window, |extra| extra.output_home = None);
            let Some(rect) = self.window_rect_anywhere(window) else { continue };
            if self.window_output(window).name() != home.moved_to { continue; }
            let floating = self.is_floating(window);
            let area = ssd_client_rect(window, self.usable_area_of(output), false);
            let size = match (floating, home.size) {
                (true, Some(size)) => size,
                _ => rect.size,
            };
            let size = if floating {
                Size::from((size.w.min(area.size.w).max(1), size.h.min(area.size.h).max(1)))
            } else {
                size
            };
            let origin = clamp_into(geometry.loc + home.offset, size, area);
            // A shrunk window gets its size back even if the client has not
            // taken the smaller size yet.
            let resize = (floating && (home.size.is_some() || size != rect.size)).then_some(size);
            with_extra(window, |extra| {
                if extra.snap_output.as_ref().is_some_and(|snap| snap.name() == home.moved_to) {
                    extra.snap_output = (*output != self.output).then(|| output.clone());
                }
            });
            self.place_window(window, rect, origin, resize);
            moved += 1;
        }
        if moved > 0 {
            self.sync_space();
            self.refresh_workspace_pointer();
            self.needs_redraw = true;
        }
        self.return_layer_surfaces(output);
        self.update_focus();
        info!(output = %name, windows = moved, "moved windows back to their output");
    }

    /// Move a window, on screen or hidden, so its geometry starts at
    /// `origin`, and ask a floating window for `resize` when given.
    fn place_window(
        &mut self, window: &Window, rect: Rectangle<i32, Logical>, origin: Point<i32, Logical>,
        resize: Option<Size<i32, Logical>>,
    ) {
        let delta = origin - rect.loc;
        if let (Some(size), Some(toplevel)) = (resize, window.toplevel()) {
            let pending = toplevel.with_pending_state(|state| state.size);
            if size != rect.size || pending != Some(size) {
                toplevel.with_pending_state(|state| state.size = Some(size));
                toplevel.send_pending_configure();
            }
        }
        crate::grabs::clear_resize_tracking(window);
        self.clear_drag_snap_for(window);
        if let Some(location) = self.space.element_location(window) {
            self.space.map_element(window.clone(), location + delta, false);
        } else {
            with_extra(window, |extra| {
                if let Some(at) = &mut extra.minimized_at {
                    *at += delta;
                }
            });
        }
        with_extra(window, |extra| extra.placement.shift_original(delta));
    }
}
