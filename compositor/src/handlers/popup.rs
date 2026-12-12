// SPDX-License-Identifier: GPL-3.0-or-later
//! Popup placement and input ownership shared by xdg and layer-shell roots.

use std::{sync::atomic::{AtomicBool, Ordering}, time::Duration};

use smithay::{
    backend::renderer::utils::with_renderer_surface_state,
    desktop::{
        find_popup_root_surface, get_popup_toplevel_coords, layer_map_for_output,
        PopupKeyboardGrab, PopupKind, PopupManager, PopupPointerGrab, PopupUngrabStrategy,
        WindowSurfaceType,
    },
    input::{pointer::ClickGrab, touch::TouchDownGrab, Seat},
    reexports::wayland_server::Resource,
    utils::{Serial, SERIAL_COUNTER},
    wayland::{
        compositor::with_states,
        seat::WaylandFocus,
        shell::{wlr_layer::KeyboardInteractivity, xdg::{PopupSurface, XdgPopupSurfaceData}},
    },
};
use tracing::warn;

use crate::{state::State, wm::focus::FocusTarget};

#[derive(Default)]
struct PopupLifecycle {
    mapped: AtomicBool,
    dismissed: AtomicBool,
}

#[cfg(test)]
mod multi_output_tests {
    use crate::{backend::headless, test_support::TestServer};
    use wayland_protocols::xdg::shell::client::xdg_positioner::{Anchor, ConstraintAdjustment, Gravity};
    use wayland_protocols_wlr::layer_shell::v1::client::{
        zwlr_layer_shell_v1::Layer, zwlr_layer_surface_v1::KeyboardInteractivity,
    };

    #[test]
    fn popup_on_secondary_output_is_constrained_to_that_output() {
        let mut server = TestServer::new();
        let outputs = headless::virtual_outputs(&server.state.output, &[((640, 480), 60_000)])
            .expect("second output");
        server.state.add_extra_outputs(outputs);
        let mut client = server.connect();
        let window = server.window(&mut client, 200, 100);
        server.state.space.map_element(window.window.clone(), (1200, 100), false);
        let qh = client.queue.handle();
        let wm = client.data.wm_base.as_ref().unwrap();
        let positioner = wm.create_positioner(&qh, ());
        positioner.set_size(120, 80);
        positioner.set_anchor_rect(190, 0, 10, 10);
        positioner.set_anchor(Anchor::BottomRight);
        positioner.set_gravity(Gravity::BottomRight);
        positioner.set_constraint_adjustment(ConstraintAdjustment::SlideX);
        positioner.set_reactive();
        let surface = client.data.compositor.as_ref().unwrap().create_surface(&qh, ());
        let xdg = wm.get_xdg_surface(&surface, &qh, ());
        let popup = xdg.get_popup(Some(&window.xdg), &positioner, &qh, ());
        surface.commit();
        server.roundtrip(&mut client);
        let geometry = client.data.popup_configures.iter().rev()
            .find(|(role, _)| role == &popup).unwrap().1;
        assert_eq!(geometry, (120, 10, 120, 80));
        xdg.ack_configure(client.latest_configure(&xdg));
        let buffer = server.buffer(&client, 120, 80);
        surface.attach(Some(&buffer), 0, 0);
        surface.commit();
        server.roundtrip(&mut client);
        server.state.space.map_element(window.window.clone(), (900, 100), false);
        server.roundtrip(&mut client);
        let geometry = client.data.popup_configures.iter().rev()
            .find(|(role, _)| role == &popup).unwrap().1;
        assert_eq!(geometry, (200, 10, 120, 80));
    }

    #[test]
    fn secondary_exclusive_layer_blocks_other_clients_popup_grab() {
        let mut server = TestServer::new();
        let outputs = headless::virtual_outputs(&server.state.output, &[((640, 480), 60_000)])
            .expect("second output");
        server.state.add_extra_outputs(outputs);
        let mut app = server.connect();
        let window = server.window(&mut app, 200, 100);
        let mut shell = server.connect();
        let qh = shell.queue.handle();
        let root = shell.data.compositor.as_ref().unwrap().create_surface(&qh, ());
        let layer = shell.data.layer_shell.as_ref().unwrap().get_layer_surface(
            &root, shell.data.output.as_ref(), Layer::Overlay, "exclusive".into(), &qh, (),
        );
        layer.set_size(100, 100);
        layer.set_keyboard_interactivity(KeyboardInteractivity::Exclusive);
        root.commit();
        server.roundtrip(&mut shell);
        let (_, serial, width, height) = shell.data.layer_configures.last().unwrap();
        layer.ack_configure(*serial);
        let buffer = server.buffer(&shell, *width as i32, *height as i32);
        root.attach(Some(&buffer), 0, 0);
        root.commit();
        server.roundtrip(&mut shell);
        assert_eq!(shell.data.keyboard_focus.as_ref(), Some(&root));
        let server_root = server.surface(&shell, &root);
        assert!(smithay::desktop::layer_map_for_output(&server.state.extra_outputs[0].output)
            .layer_for_surface(&server_root, smithay::desktop::WindowSurfaceType::TOPLEVEL).is_some());

        let serial = server.pointer_press(&window.server_surface, 0x110);
        let qh = app.queue.handle();
        let wm = app.data.wm_base.as_ref().unwrap();
        let positioner = wm.create_positioner(&qh, ());
        positioner.set_size(80, 60);
        positioner.set_anchor_rect(0, 0, 10, 10);
        let surface = app.data.compositor.as_ref().unwrap().create_surface(&qh, ());
        let xdg = wm.get_xdg_surface(&surface, &qh, ());
        let popup = xdg.get_popup(Some(&window.xdg), &positioner, &qh, ());
        popup.grab(app.data.seat.as_ref().unwrap(), serial.into());
        surface.commit();
        server.roundtrip(&mut app);
        assert!(app.data.dismissed_popups.contains(&popup));
        assert!(!server.state.seat.get_keyboard().unwrap().is_grabbed());
    }
}

impl State {
    /// The same wl_surface/xdg_surface can receive a fresh popup role after its
    /// old role is destroyed. Surface user data survives that role transition.
    pub(super) fn initialize_popup_lifecycle(&self, popup: &PopupSurface) {
        with_states(popup.wl_surface(), |states| {
            states.data_map.insert_if_missing_threadsafe(PopupLifecycle::default);
            if let Some(lifecycle) = states.data_map.get::<PopupLifecycle>() {
                lifecycle.mapped.store(false, Ordering::Relaxed);
                lifecycle.dismissed.store(false, Ordering::Relaxed);
            }
        });
    }

    fn mark_popup_dismissed(&self, popup: &PopupSurface) {
        with_states(popup.wl_surface(), |states| {
            if let Some(lifecycle) = states.data_map.get::<PopupLifecycle>() {
                lifecycle.dismissed.store(true, Ordering::Relaxed);
            }
        });
    }

    /// Positioners are relative to the parent's window geometry, including
    /// committed ancestor-popup offsets for nested menus.
    pub(super) fn unconstrain_popup(&self, popup: &PopupSurface) -> bool {
        let kind = PopupKind::Xdg(popup.clone());
        let Ok(root) = find_popup_root_surface(&kind) else { return false; };
        let Some(parent_geometry) = self.surface_geometry(&root) else { return false; };
        // A layer belongs to its assigned output even if its geometry extends
        // outside it. For windows use the output containing the window centre.
        let output = self.outputs().find(|output| {
            layer_map_for_output(output)
                .layer_for_surface(&root, WindowSurfaceType::TOPLEVEL).is_some()
        }).or_else(|| {
            let center = (
                f64::from(parent_geometry.loc.x) + f64::from(parent_geometry.size.w) / 2.0,
                f64::from(parent_geometry.loc.y) + f64::from(parent_geometry.size.h) / 2.0,
            ).into();
            self.output_at(center)
        }).unwrap_or(&self.output);
        let mut target = self.space.output_geometry(output).unwrap_or_else(|| self.output_geometry());
        target.loc -= get_popup_toplevel_coords(&kind);
        target.loc -= parent_geometry.loc;
        popup.with_pending_state(|state| {
            let geometry = state.positioner.get_unconstrained_geometry(target);
            let changed = state.geometry != geometry;
            state.geometry = geometry;
            changed
        })
    }

    /// Run after layout and input dispatch so moves, scale/output changes,
    /// layer placement, and parent popup commits use the same constraints.
    pub(crate) fn refresh_popup_constraints(&self) {
        if self.lock.is_locked() || self.xdg_shell_state.popup_surfaces().is_empty() { return; }
        let mut roots: Vec<_> = self.stack.visible_bottom_to_top()
            .filter_map(|window| window.wl_surface().map(|surface| surface.into_owned())).collect();
        for output in self.outputs() {
            roots.extend(layer_map_for_output(output).layers().map(|layer| layer.wl_surface().clone()));
        }
        for root in roots {
            for (kind, _) in PopupManager::popups_for_surface(&root) {
                let PopupKind::Xdg(popup) = kind else { continue; };
                let reactive = with_states(popup.wl_surface(), |states| {
                    states.data_map.get::<XdgPopupSurfaceData>()
                        .and_then(|data| data.lock().ok())
                        .is_some_and(|data| data.initial_configure_sent && data.current.positioner.reactive)
                });
                if reactive && self.unconstrain_popup(&popup) {
                    if let Err(err) = popup.send_pending_configure() {
                        warn!(%err, "cannot update reactive popup constraints");
                    }
                }
            }
        }
    }

    /// Validate every input device before installing either half of a popup
    /// grab. A failed pointer check must not leave a keyboard grab behind.
    pub(super) fn popup_grab_allowed(&mut self, popup: &PopupSurface, seat: &Seat<Self>, serial: Serial) -> bool {
        if seat != &self.seat || self.lock.is_locked() || self.overview.is_some() { return false; }
        let Ok(root) = find_popup_root_surface(&PopupKind::Xdg(popup.clone())) else { return false; };
        if self.surface_geometry(&root).is_none() { return false; }
        // An exclusive keyboard layer (launcher, lock-like panel) owns input;
        // another client's menu must not steal it with an old serial.
        let blocked_by_layer = match &self.focus {
            Some(FocusTarget::Layer(focused)) if focused != &root => self.outputs().any(|output| {
                layer_map_for_output(output).layer_for_surface(focused, WindowSurfaceType::TOPLEVEL)
                    .is_some_and(|layer| layer.cached_state().keyboard_interactivity == KeyboardInteractivity::Exclusive)
            }),
            _ => false,
        };
        if blocked_by_layer { return false; }
        let parent = popup.get_parent_surface();
        let inherited = self.popup_grab.as_ref().filter(|grab| {
            !grab.has_ended() && grab.keyboard_grab_start_data().focus.as_ref() == Some(&root)
                && grab.current_grab().as_ref() == parent.as_ref()
                && parent.as_ref() != Some(&root)
        });
        let inherited_serial = inherited.map(|grab| grab.serial());

        let keyboard_available = seat.get_keyboard().map_or(true, |keyboard| {
            !keyboard.is_grabbed() || keyboard.with_grab(|_, grab| {
                inherited_serial.is_some() && grab.is::<PopupKeyboardGrab<Self>>()
            }).unwrap_or(false)
        });
        let mut pointer_authorized = false;
        let pointer_available = seat.get_pointer().map_or(true, |pointer| {
            pointer.with_grab(|grab_serial, grab| {
                if inherited_serial.is_some() && grab.is::<PopupPointerGrab<Self>>() { return true; }
                pointer_authorized = grab_serial == serial && grab.is::<ClickGrab<Self>>()
                    && grab.start_data().focus.as_ref()
                        .is_some_and(|(surface, _)| self.surface_belongs_to_root(surface, &root));
                pointer_authorized
            }).unwrap_or(true)
        });
        let mut touch_authorized = false;
        let touch_available = seat.get_touch().map_or(true, |touch| {
            touch.with_grab(|grab_serial, grab| {
                touch_authorized = grab_serial == serial && grab.is::<TouchDownGrab<Self>>()
                    && self.touch_input.has_contact(grab.start_data().slot)
                    && grab.start_data().focus.as_ref()
                        .is_some_and(|(surface, _)| self.surface_belongs_to_root(surface, &root));
                touch_authorized
            }).unwrap_or(true)
        });
        if !keyboard_available || !pointer_available || !touch_available { return false; }
        // A submenu must extend the currently grabbed popup, never an
        // unrelated ungrabbed menu belonging to the same client.
        if parent.as_ref().is_some_and(|parent| self.popups.find_popup(parent).is_some())
            && inherited_serial.is_none()
        {
            return false;
        }
        pointer_authorized || touch_authorized || inherited_serial == Some(serial)
            || self.popup_input_authorized(serial, &root)
    }

    pub(super) fn deny_popup_grab(&mut self, popup: &PopupSurface) {
        self.mark_popup_dismissed(popup);
        let kind = PopupKind::Xdg(popup.clone());
        if let Some(root) = find_popup_root_surface(&kind).ok().filter(|root| root.is_alive()) {
            // Layer-shell assigns the parent after get_popup. Move any such
            // queued popup into its known tree before dismissing it, otherwise
            // a later surface commit could attach the already denied popup.
            self.popups.commit(popup.wl_surface());
            // Sending popup_done alone leaves a tracked popup in the scene.
            // Remove only the rejected subtree, preserving its parent's grab.
            if PopupManager::popups_for_surface(&root).any(|(candidate, _)| candidate == kind)
                && PopupManager::dismiss_popup(&root, &kind).is_ok()
            {
                self.needs_redraw = true;
                return;
            }
        }
        // A missing root or an as-yet-untracked popup still needs the refusal.
        popup.send_popup_done();
    }

    pub(super) fn popup_grab_was_denied(&self, popup: &PopupSurface) -> bool {
        with_states(popup.wl_surface(), |states| states.data_map.get::<PopupLifecycle>()
            .is_some_and(|lifecycle| lifecycle.dismissed.load(Ordering::Relaxed)))
    }

    /// A popup which drops its mapped buffer must stop owning input. Preserve
    /// a visible parent menu when only a submenu is removed; initial bufferless
    /// commits still need their normal configure handshake.
    pub(super) fn dismiss_unmapped_popup(&mut self, popup: &PopupSurface) -> bool {
        let mapped = with_renderer_surface_state(popup.wl_surface(), |state| state.buffer().is_some())
            .unwrap_or(false);
        let was_mapped = with_states(popup.wl_surface(), |states| {
            states.data_map.get::<PopupLifecycle>().is_some_and(|lifecycle| {
                if mapped { lifecycle.mapped.store(true, Ordering::Relaxed); }
                lifecycle.mapped.load(Ordering::Relaxed)
            })
        });
        if mapped || !was_mapped { return false; }

        let mut current = self.popup_grab.as_ref().and_then(|grab| grab.current_grab());
        let mut descendants = 0;
        while let Some(surface) = current {
            if surface == *popup.wl_surface() {
                self.mark_popup_dismissed(popup);
                if let Some(grab) = self.popup_grab.as_mut() {
                    for _ in 0..=descendants { grab.ungrab(PopupUngrabStrategy::Topmost); }
                }
                self.needs_redraw = true;
                return true;
            }
            current = self.popups.find_popup(&surface).and_then(|popup| match popup {
                PopupKind::Xdg(popup) => popup.get_parent_surface(),
                _ => None,
            });
            descendants += 1;
        }
        self.deny_popup_grab(popup);
        true
    }

    /// Restore focus immediately when a menu is destroyed or its parent is
    /// hidden. Smithay's default grabs otherwise wait for the next input event.
    /// Returns true when the window focus policy needs to be reapplied.
    pub(crate) fn refresh_popup_grab(&mut self) -> bool {
        let Some(grab) = self.popup_grab.as_ref() else { return false; };
        let root = grab.keyboard_grab_start_data().focus.clone();
        let current = grab.current_grab();
        let valid = !self.lock.is_locked()
            && root.as_ref().is_some_and(|root| root.is_alive() && self.surface_geometry(root).is_some())
            && current != root
            && current.as_ref().is_some_and(|surface| surface.is_alive() && self.popups.find_popup(surface).is_some());
        if valid {
            if let Some(keyboard) = self.seat.get_keyboard() {
                let owns = keyboard.with_grab(|_, grab| grab.is::<PopupKeyboardGrab<Self>>()).unwrap_or(false);
                if owns && keyboard.current_focus() != current {
                    keyboard.set_focus(self, current, SERIAL_COUNTER.next_serial());
                }
            }
            return false;
        }
        self.dismiss_popup_grab();
        true
    }

    pub(crate) fn dismiss_popup_grab(&mut self) {
        let Some(mut grab) = self.popup_grab.take() else { return; };
        grab.ungrab(PopupUngrabStrategy::All);
        let serial = SERIAL_COUNTER.next_serial();
        if let Some(keyboard) = self.seat.get_keyboard() {
            if keyboard.with_grab(|_, grab| grab.is::<PopupKeyboardGrab<Self>>()).unwrap_or(false) {
                // Clear keyboard ownership first: a pointer unset hook must
                // never restore focus to an invisible or destroyed parent.
                keyboard.unset_grab(self);
                keyboard.set_focus(self, None, serial);
            }
        }
        if let Some(pointer) = self.seat.get_pointer() {
            let start = pointer.with_grab(|_, grab| grab.is::<PopupPointerGrab<Self>>()
                .then(|| grab.start_data().clone())).flatten();
            if let Some(start) = start {
                let time = Duration::from(self.clock.now()).as_millis() as u32;
                self.drain_pointer_grab(start, serial, time);
            }
        }
        self.focus = None;
        self.needs_redraw = true;
    }
}
