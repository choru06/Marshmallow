// SPDX-License-Identifier: GPL-3.0-or-later
//! wp_pointer_warp_v1 (staging): a client may move the pointer inside a
//! surface that already has its pointer focus. Smithay 0.7 has no module for
//! it, so the global and its one request are handled here.
//!
//! The request is only honoured when the given wl_pointer is this seat's, the
//! surface currently has pointer focus (an implicit click grab included), the
//! serial is the latest pointer enter serial and the target point still hits
//! that surface. Anything else is ignored silently, as the protocol has no
//! error for it. A honoured warp moves the pointer through the ordinary
//! absolute motion path, so focus, cursor and constraints stay consistent.

use smithay::{
    backend::renderer::utils::with_renderer_surface_state,
    input::pointer::{ClickGrab, PointerHandle},
    reexports::{
        wayland_protocols::wp::pointer_warp::v1::server::wp_pointer_warp_v1::{
            self, WpPointerWarpV1,
        },
        wayland_server::{
            protocol::{wl_pointer::WlPointer, wl_surface::WlSurface},
            Client, DataInit, Dispatch, DisplayHandle, GlobalDispatch, New,
        },
    },
    utils::{Logical, Point, Size},
};

use crate::state::State;

pub fn register(dh: &DisplayHandle) {
    dh.create_global::<State, WpPointerWarpV1, _>(1, ());
}

/// Why a warp request was ignored. Only used for logging.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Rejection {
    /// Session lock, compositor UI or a compositor grab owns the pointer.
    Busy,
    /// The wl_pointer does not belong to this compositor's seat.
    ForeignPointer,
    /// The surface does not have pointer focus.
    NotFocused,
    /// The serial is not the latest pointer enter serial.
    StaleSerial,
    /// The point lies outside the surface, or is not a finite number.
    OutOfBounds,
}

/// Everything the decision needs, gathered from the live state first so the
/// policy itself stays a pure function.
struct Facts {
    busy: bool,
    our_pointer: bool,
    focused: bool,
    last_enter: Option<u32>,
    size: Option<Size<i32, Logical>>,
}

fn check(facts: &Facts, local: Point<f64, Logical>, serial: u32) -> Result<(), Rejection> {
    if facts.busy {
        return Err(Rejection::Busy);
    }
    if !facts.our_pointer {
        return Err(Rejection::ForeignPointer);
    }
    if !facts.focused {
        return Err(Rejection::NotFocused);
    }
    if facts.last_enter != Some(serial) {
        return Err(Rejection::StaleSerial);
    }
    let Some(size) = facts.size else {
        return Err(Rejection::OutOfBounds);
    };
    let inside = local.x.is_finite()
        && local.y.is_finite()
        && local.x >= 0.0
        && local.y >= 0.0
        && local.x < f64::from(size.w)
        && local.y < f64::from(size.h);
    if inside {
        Ok(())
    } else {
        Err(Rejection::OutOfBounds)
    }
}

impl State {
    /// Compositor UI, the lock screen and compositor grabs own the pointer.
    /// A plain implicit click grab inside the application does not.
    fn pointer_warp_busy(&self, pointer: &PointerHandle<Self>) -> bool {
        self.lock.is_locked()
            || self.overview.is_some()
            || self.switcher.is_some()
            || self.assist_pointer.active()
            || self.assist_touch.active()
            || self.touch_window_grab_active()
            || self.dnd_icon.is_some()
            || self.ssd_pressed_button.is_some()
            || self.overview_pointer_press.is_some()
            || self.pointer_locked()
            || self
                .popup_grab
                .as_ref()
                .is_some_and(|grab| !grab.has_ended())
            || (pointer.is_grabbed()
                && !pointer
                    .with_grab(|_, grab| grab.is::<ClickGrab<Self>>())
                    .unwrap_or(false))
    }

    /// Global position of the focused surface's origin, the same one the
    /// motion path used when it gave the surface focus.
    fn pointer_warp_origin(
        &self,
        pointer: &PointerHandle<Self>,
        surface: &WlSurface,
    ) -> Option<Point<f64, Logical>> {
        if pointer.is_grabbed() {
            let start = pointer.grab_start_data()?;
            let (focus, origin) = start.focus?;
            return (&focus == surface).then_some(origin);
        }
        let (_, hit, origin) = self.hit_test(pointer.current_location())?;
        (&hit == surface).then_some(origin)
    }

    fn warp_pointer(
        &mut self,
        surface: &WlSurface,
        wl_pointer: &WlPointer,
        local: Point<f64, Logical>,
        serial: u32,
    ) {
        let Some(pointer) = self.seat.get_pointer() else {
            return;
        };
        let facts = Facts {
            busy: self.pointer_warp_busy(&pointer),
            our_pointer: PointerHandle::<Self>::from_resource(wl_pointer).as_ref()
                == Some(&pointer),
            focused: pointer.current_focus().as_ref() == Some(surface),
            last_enter: pointer.last_enter().map(u32::from),
            size: with_renderer_surface_state(surface, |state| state.surface_size()).flatten(),
        };
        if let Err(reason) = check(&facts, local, serial) {
            tracing::debug!(?reason, "ignored pointer warp");
            return;
        }
        let Some(origin) = self.pointer_warp_origin(&pointer, surface) else {
            tracing::debug!("ignored pointer warp: surface origin unknown");
            return;
        };
        let target = origin + local;
        // The point must still reach this surface: not covered by another
        // window or compositor UI, inside the input region and on an output.
        let hits_surface = self
            .hit_test(target)
            .is_some_and(|(_, hit, _)| &hit == surface);
        if !hits_surface || self.assist_card_at(target).is_some() {
            tracing::debug!("ignored pointer warp: target does not reach the surface");
            return;
        }
        // A warp is not the user pushing into a corner. Disarming first means
        // the shared motion path below cannot fire the hot corner.
        self.hot_corner.disarm();
        let time = std::time::Duration::from(self.clock.now()).as_millis() as u32;
        self.on_pointer_motion(target, time);
    }
}

impl GlobalDispatch<WpPointerWarpV1, ()> for State {
    fn bind(
        _: &mut Self,
        _: &DisplayHandle,
        _: &Client,
        resource: New<WpPointerWarpV1>,
        _: &(),
        init: &mut DataInit<'_, Self>,
    ) {
        init.init(resource, ());
    }
}

impl Dispatch<WpPointerWarpV1, ()> for State {
    fn request(
        state: &mut Self,
        _: &Client,
        _: &WpPointerWarpV1,
        request: wp_pointer_warp_v1::Request,
        _: &(),
        _: &DisplayHandle,
        _: &mut DataInit<'_, Self>,
    ) {
        match request {
            wp_pointer_warp_v1::Request::WarpPointer {
                surface,
                pointer,
                x,
                y,
                serial,
            } => state.warp_pointer(&surface, &pointer, Point::from((x, y)), serial),
            // Destroy needs no state; the object holds none.
            _ => {}
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn facts() -> Facts {
        Facts {
            busy: false,
            our_pointer: true,
            focused: true,
            last_enter: Some(7),
            size: Some(Size::from((200, 100))),
        }
    }

    fn at(x: f64, y: f64) -> Point<f64, Logical> {
        Point::from((x, y))
    }

    #[test]
    fn focused_surface_with_latest_enter_serial_may_warp_inside_its_bounds() {
        assert_eq!(check(&facts(), at(0.0, 0.0), 7), Ok(()));
        assert_eq!(check(&facts(), at(199.5, 99.5), 7), Ok(()));
    }

    #[test]
    fn stale_serial_foreign_pointer_and_unfocused_surface_are_ignored() {
        assert_eq!(
            check(&facts(), at(10.0, 10.0), 6),
            Err(Rejection::StaleSerial)
        );
        let left = Facts {
            last_enter: None,
            ..facts()
        };
        assert_eq!(check(&left, at(10.0, 10.0), 7), Err(Rejection::StaleSerial));
        let foreign = Facts {
            our_pointer: false,
            ..facts()
        };
        assert_eq!(
            check(&foreign, at(10.0, 10.0), 7),
            Err(Rejection::ForeignPointer)
        );
        let unfocused = Facts {
            focused: false,
            ..facts()
        };
        assert_eq!(
            check(&unfocused, at(10.0, 10.0), 7),
            Err(Rejection::NotFocused)
        );
        let busy = Facts {
            busy: true,
            ..facts()
        };
        assert_eq!(check(&busy, at(10.0, 10.0), 7), Err(Rejection::Busy));
    }

    #[test]
    fn points_outside_the_surface_or_not_finite_are_ignored() {
        for point in [
            at(-0.5, 10.0),
            at(10.0, -0.5),
            at(200.0, 10.0),
            at(10.0, 100.0),
            at(f64::NAN, 10.0),
            at(10.0, f64::INFINITY),
        ] {
            assert_eq!(
                check(&facts(), point, 7),
                Err(Rejection::OutOfBounds),
                "{point:?}"
            );
        }
        let unmapped = Facts {
            size: None,
            ..facts()
        };
        assert_eq!(
            check(&unmapped, at(1.0, 1.0), 7),
            Err(Rejection::OutOfBounds)
        );
    }

    #[test]
    fn warp_moves_the_pointer_only_inside_the_focused_surface_with_its_enter_serial() {
        use crate::test_support::TestServer;
        use wayland_client::protocol::wl_pointer;

        let mut server = TestServer::new();
        let mut client = server.connect();
        let window = server.window(&mut client, 300, 200);
        let start = server
            .state
            .space
            .element_location(&window.window)
            .unwrap()
            .to_f64()
            + Point::from((100.0, 80.0));
        server.state.on_pointer_motion(start, 1);
        server.roundtrip(&mut client);
        let (_, hit, origin) = server.state.hit_test(start).unwrap();
        assert_eq!(hit, window.server_surface);
        let serial = client
            .data
            .pointer_events
            .iter()
            .rev()
            .find_map(|event| match event {
                wl_pointer::Event::Enter { serial, .. } => Some(*serial),
                _ => None,
            })
            .expect("pointer enter");
        let warp = client
            .data
            .pointer_warp
            .clone()
            .expect("wp_pointer_warp_v1 is advertised");
        let pointer = client.data.pointer.clone().unwrap();
        let location =
            |server: &TestServer| server.state.seat.get_pointer().unwrap().current_location();

        // A stale serial, a point outside the surface and a surface without
        // pointer focus change nothing.
        warp.warp_pointer(
            &window.surface,
            &pointer,
            20.0,
            30.0,
            serial.wrapping_add(1),
        );
        warp.warp_pointer(&window.surface, &pointer, 300.0, 30.0, serial);
        warp.warp_pointer(&window.surface, &pointer, -1.0, 30.0, serial);
        let other = client
            .data
            .compositor
            .as_ref()
            .unwrap()
            .create_surface(&client.queue.handle(), ());
        warp.warp_pointer(&other, &pointer, 20.0, 30.0, serial);
        server.roundtrip(&mut client);
        assert_eq!(location(&server), start);

        // The focused surface with its enter serial moves the pointer, and the
        // client sees ordinary motion at the requested surface position.
        client.data.pointer_events.clear();
        warp.warp_pointer(&window.surface, &pointer, 20.0, 30.0, serial);
        server.roundtrip(&mut client);
        assert_eq!(location(&server), origin + Point::from((20.0, 30.0)));
        assert!(client
            .data
            .pointer_events
            .iter()
            .any(|event| matches!(event,
            wl_pointer::Event::Motion { surface_x, surface_y, .. }
                if *surface_x == 20.0 && *surface_y == 30.0)));
        assert!(
            !client
                .data
                .pointer_events
                .iter()
                .any(|event| matches!(event, wl_pointer::Event::Leave { .. })),
            "a warp inside the surface keeps its focus"
        );

        // Compositor UI owns the pointer: the overview suspends warps.
        server.state.toggle_overview();
        assert!(server.state.overview.is_some());
        warp.warp_pointer(&window.surface, &pointer, 50.0, 60.0, serial);
        server.roundtrip(&mut client);
        assert_eq!(location(&server), origin + Point::from((20.0, 30.0)));
    }
}
