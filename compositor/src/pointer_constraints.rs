// SPDX-License-Identifier: GPL-3.0-or-later
//! Focus-scoped pointer locking and confinement. Protocol state is owned by
//! Smithay; this module owns compositor policy and the active interaction.

use smithay::{
    backend::renderer::utils::with_renderer_surface_state,
    delegate_pointer_constraints,
    input::pointer::{ClickGrab, CursorImageStatus, MotionEvent, PointerHandle},
    reexports::wayland_server::{protocol::wl_surface::WlSurface, Resource},
    utils::{Logical, Point, Rectangle, SERIAL_COUNTER},
    wayland::{
        compositor::{with_states, RegionAttributes, SurfaceAttributes},
        pointer_constraints::{
            with_pointer_constraint, PointerConstraint, PointerConstraintsHandler,
        },
        seat::WaylandFocus,
    },
};

use crate::{backend::Backend, shell::Hit, state::State};

mod region;

// A client-controlled region must not make each input event clone and sort an
// unbounded number of rectangles. Unsupported regions simply do not capture.
const MAX_REGION_OPERATIONS: usize = 1024;

#[derive(Default)]
pub(crate) struct ConstraintState {
    active: Option<Active>,
    /// An escape or host focus loss requires leaving the surface or a new
    /// deliberate click before a persistent request can capture the pointer.
    inhibited: Option<WlSurface>,
    pub(crate) last_host_position: Option<Point<f64, Logical>>,
}

struct Active {
    surface: WlSurface,
    locked: bool,
    hint: Option<Point<f64, Logical>>,
}

struct Target {
    surface: WlSurface,
    origin: Point<f64, Logical>,
    bounds: Rectangle<i32, Logical>,
    input: Option<RegionAttributes>,
}

impl Target {
    fn supported_region(&self, region: Option<&RegionAttributes>) -> bool {
        self.input
            .as_ref()
            .map_or(0, |region| region.rects.len())
            .saturating_add(region.map_or(0, |region| region.rects.len()))
            <= MAX_REGION_OPERATIONS
    }

    fn contains(&self, global: Point<f64, Logical>, region: Option<&RegionAttributes>) -> bool {
        let local = global - self.origin;
        self.supported_region(region)
            && region::contains(local, self.bounds, self.input.as_ref(), region)
            // Smithay 0.7's surface hit test rounds input-region coordinates.
            // Keep its focus decision consistent with continuous confinement.
            && self.input.as_ref().map_or(true, |input| {
                region::contains_region(local.to_i32_round::<i32>().to_f64(), input)
            })
    }
}

impl State {
    /// Cursor requested by the client, with compositor interaction policy applied.
    pub fn effective_cursor_status(&self) -> CursorImageStatus {
        if !self.lock.is_locked() {
            if let Some(icon) = self.compositor_cursor_override {
                return CursorImageStatus::Named(icon);
            }
            if !self.pointer_locked() && self.overview.is_none() {
                if let Some(icon) = self.ssd_hover_cursor { return CursorImageStatus::Named(icon); }
            }
        }
        self.cursor_status.clone()
    }

    /// This may run inside a Smithay grab callback: never query the pointer here.
    pub(crate) fn set_compositor_cursor_override(&mut self, icon: Option<smithay::input::pointer::CursorIcon>) {
        if self.compositor_cursor_override != icon {
            self.compositor_cursor_override = icon;
            self.update_pointer_cursor();
            self.needs_redraw = true;
        }
    }

    pub(crate) fn software_named_cursor(&self) -> bool {
        self.pointer_constrained() || self.backend.is_native_output()
            || (self.config.cursor.theme.is_some() || self.inherited_cursor_theme.is_some())
            || (matches!(self.backend, Backend::Headless(_))
                && (self.compositor_cursor_override.is_some() || self.ssd_hover_cursor.is_some()))
    }

    pub(crate) fn pointer_locked(&self) -> bool {
        self.pointer_constraint_state
            .active
            .as_ref()
            .is_some_and(|active| active.locked)
    }

    pub(crate) fn pointer_constrained(&self) -> bool {
        self.pointer_constraint_state.active.is_some()
    }

    /// The guest cursor is hidden while locked and drawn at the constrained
    /// guest position while confined. No pointer-handle query is allowed here:
    /// cursor_image can be called while Smithay holds its internal pointer lock.
    pub(crate) fn update_pointer_cursor(&mut self) {
        let status = if self.pointer_constrained() || (self.config.cursor.theme.is_some() || self.inherited_cursor_theme.is_some()) {
            CursorImageStatus::Hidden
        } else {
            self.effective_cursor_status()
        };
        self.backend.update_cursor(&status);
    }

    /// Only the visible, keyboard-focused application may capture input.
    /// Compositor UI, session locks, popup grabs, and interactive move/resize
    /// always take precedence. Click grabs remain usable inside applications.
    fn constraint_target(&self, pointer: &PointerHandle<Self>) -> Option<Target> {
        if self.lock.is_locked()
            || self.overview.is_some()
            || self.assist_pointer.active()
            || self.assist_touch.active()
            || self.touch_window_grab_active()
            || self.dnd_icon.is_some()
            || self
                .popup_grab
                .as_ref()
                .is_some_and(|grab| !grab.has_ended())
        {
            return None;
        }
        if pointer.is_grabbed()
            && !pointer
                .with_grab(|_, grab| grab.is::<ClickGrab<Self>>())
                .unwrap_or(false)
        {
            return None;
        }
        let keyboard = self.seat.get_keyboard()?;
        if keyboard.is_grabbed() {
            return None;
        }
        let keyboard_focus = keyboard.current_focus()?;
        let focus = pointer.current_focus()?;
        let location = pointer.current_location();
        let output = self.space.output_geometry(self.output_at(location)?)?;
        if self.assist_card_at(location).is_some() {
            return None;
        }
        let (Hit::Window(window), surface, origin) = self.hit_test(location)? else {
            return None;
        };
        let root = window.wl_surface()?;
        if surface != focus
            || !surface.is_alive()
            || !self.surface_belongs_to_root(&keyboard_focus, &root)
        {
            return None;
        }
        let size = with_renderer_surface_state(&surface, |state| state.surface_size()).flatten()?;
        let input = with_states(&surface, |states| {
            let mut cached = states.cached_state.get::<SurfaceAttributes>();
            let current = cached.current();
            if current
                .input_region
                .as_ref()
                .is_some_and(|input| input.rects.len() > MAX_REGION_OPERATIONS)
            {
                return None;
            }
            Some(current.input_region.clone())
        })?;
        // Clip in surface space so a large diagonal motion reaches the first
        // true boundary without component-wise output clamping changing its ray.
        // Widen before adding client/output coordinates to avoid i32 overflow.
        let left = (f64::from(output.loc.x) - origin.x).max(0.0).ceil();
        let top = (f64::from(output.loc.y) - origin.y).max(0.0).ceil();
        let right = (f64::from(output.loc.x) + f64::from(output.size.w) - origin.x)
            .min(f64::from(size.w))
            .floor();
        let bottom = (f64::from(output.loc.y) + f64::from(output.size.h) - origin.y)
            .min(f64::from(size.h))
            .floor();
        if right <= left || bottom <= top {
            return None;
        }
        let bounds = Rectangle::new(
            (left as i32, top as i32).into(),
            ((right - left) as i32, (bottom - top) as i32).into(),
        );
        Some(Target {
            surface,
            origin,
            bounds,
            input,
        })
    }

    /// Reconcile after scene/focus/region changes, including client destruction
    /// of a lock (Smithay 0.7 has no constraint-destroyed callback).
    pub(crate) fn refresh_pointer_constraints(&mut self) {
        let Some(pointer) = self.seat.get_pointer() else {
            return;
        };
        let focus = pointer.current_focus();
        if self
            .pointer_constraint_state
            .inhibited
            .as_ref()
            .is_some_and(|surface| !surface.is_alive() || focus.as_ref() != Some(surface))
        {
            self.pointer_constraint_state.inhibited = None;
        }
        let target = self.constraint_target(&pointer);
        if let Some(mut active) = self.pointer_constraint_state.active.take() {
            let mut exists = false;
            let retained = with_pointer_constraint(&active.surface, &pointer, |constraint| {
                let Some(constraint) = constraint else {
                    return false;
                };
                exists = true;
                let eligible = target.as_ref().is_some_and(|target| {
                    target.surface == active.surface
                        && target.contains(pointer.current_location(), constraint.region())
                });
                if constraint.is_active() && eligible {
                    if let PointerConstraint::Locked(locked) = &*constraint {
                        active.hint = locked.cursor_position_hint();
                    }
                    return true;
                }
                if constraint.is_active() {
                    constraint.deactivate();
                }
                false
            });
            if retained {
                self.pointer_constraint_state.active = Some(active);
                return;
            }
            // A committed hint is advisory and is used only for an explicit
            // client unlock while the same app still owns both focus streams.
            // Focus loss, session lock, or region invalidation never warps.
            // Nested winit cannot warp the host pointer through Smithay 0.7's
            // backend. A guest-only warp would disagree with the visible host
            // cursor, so that backend declines this optional protocol hint.
            if !exists && active.locked && !matches!(self.backend, Backend::Winit(_)) {
                if let (Some(hint), Some(target)) = (active.hint, target.as_ref()) {
                    let location = target.origin + hint;
                    if target.surface == active.surface
                        && target.contains(location, None)
                        && self
                            .hit_test(location)
                            .is_some_and(|(_, surface, _)| surface == target.surface)
                    {
                        let time = std::time::Duration::from(self.clock.now()).as_millis() as u32;
                        pointer.motion(
                            self,
                            Some((target.surface.clone(), target.origin)),
                            &MotionEvent {
                                location,
                                serial: SERIAL_COUNTER.next_serial(),
                                time,
                            },
                        );
                        pointer.frame(self);
                    }
                }
            }
            self.update_pointer_cursor();
            self.needs_redraw = true;
        }

        let Some(target) = self.constraint_target(&pointer) else {
            return;
        };
        if self.pointer_constraint_state.inhibited.as_ref() == Some(&target.surface) {
            return;
        }
        let active = with_pointer_constraint(&target.surface, &pointer, |constraint| {
            let constraint = constraint?;
            if !target.contains(pointer.current_location(), constraint.region()) {
                return None;
            }
            if !constraint.is_active() {
                constraint.activate();
            }
            let (locked, hint) = match &*constraint {
                PointerConstraint::Locked(lock) => (true, lock.cursor_position_hint()),
                PointerConstraint::Confined(_) => (false, None),
            };
            Some(Active {
                surface: target.surface.clone(),
                locked,
                hint,
            })
        });
        self.pointer_constraint_state.active = active;
        if self.pointer_constrained() {
            self.update_pointer_cursor();
            self.needs_redraw = true;
        }
    }

    /// Returns the constrained position and its exact surface-local origin.
    /// Locked motion is handled by the caller without wl_pointer.motion.
    pub(crate) fn constrain_pointer_motion(
        &mut self,
        location: Point<f64, Logical>,
    ) -> Option<(Point<f64, Logical>, WlSurface, Point<f64, Logical>)> {
        self.refresh_pointer_constraints();
        let pointer = self.seat.get_pointer()?;
        let active = self.pointer_constraint_state.active.as_ref()?;
        let target = self.constraint_target(&pointer)?;
        let current = pointer.current_location();
        let constrained = with_pointer_constraint(&active.surface, &pointer, |constraint| {
            let constraint = constraint?;
            if !constraint.is_active() {
                return None;
            }
            if active.locked {
                return Some(current);
            }
            let local = region::confine_motion(
                current - target.origin,
                location - target.origin,
                target.bounds,
                target.input.as_ref(),
                constraint.region(),
            )?;
            let desired = local + target.origin;
            if target.contains(desired, constraint.region()) {
                return Some(desired);
            }
            // A next-down local boundary can round back onto an excluded edge
            // when translated to output space. Input-region rounding can also
            // exclude the final half pixel. Back off on the original segment,
            // checking the actual translated position instead of a fixed epsilon.
            let mut result = current;
            let (mut low, mut high) = (0.0, 1.0);
            for _ in 0..64 {
                let fraction = low + (high - low) / 2.0;
                if fraction == low || fraction == high {
                    break;
                }
                let candidate = Point::from((
                    current.x + (desired.x - current.x) * fraction,
                    current.y + (desired.y - current.y) * fraction,
                ));
                if target.contains(candidate, constraint.region()) {
                    result = candidate;
                    low = fraction;
                } else {
                    high = fraction;
                }
            }
            Some(result)
        })?;
        Some((constrained, target.surface, target.origin))
    }

    pub(crate) fn release_pointer_constraint(&mut self) {
        let Some(pointer) = self.seat.get_pointer() else {
            return;
        };
        self.pointer_constraint_state.last_host_position = None;
        self.pointer_constraint_state.inhibited = pointer.current_focus();
        let Some(active) = self.pointer_constraint_state.active.take() else {
            return;
        };
        with_pointer_constraint(&active.surface, &pointer, |constraint| {
            if let Some(constraint) = constraint.filter(|constraint| constraint.is_active()) {
                constraint.deactivate();
            }
        });
        self.update_pointer_cursor();
        self.needs_redraw = true;
    }

    pub(crate) fn rearm_pointer_constraint(&mut self) {
        self.pointer_constraint_state.inhibited = None;
        self.refresh_pointer_constraints();
    }
}

impl PointerConstraintsHandler for State {
    fn new_constraint(&mut self, _surface: &WlSurface, _pointer: &PointerHandle<Self>) {
        self.refresh_pointer_constraints();
    }

    fn cursor_position_hint(
        &mut self,
        surface: &WlSurface,
        pointer: &PointerHandle<Self>,
        location: Point<f64, Logical>,
    ) {
        if self.seat.get_pointer().as_ref() != Some(pointer) {
            return;
        }
        if let Some(active) = self
            .pointer_constraint_state
            .active
            .as_mut()
            .filter(|active| active.locked && &active.surface == surface)
        {
            active.hint = Some(location);
        }
    }
}

delegate_pointer_constraints!(State);
