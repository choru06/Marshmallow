// SPDX-License-Identifier: GPL-3.0-or-later
//! `xdg_toplevel_drag_v1`: a browser drags a tab out into its own window.
//!
//! The client starts an ordinary `wl_data_device` drag and attaches a
//! toplevel to it. While Smithay's drag grab runs, every pointer motion moves
//! that toplevel so its grab point (window geometry coordinates) stays under
//! the pointer. It is placed when it maps, takes no part in choosing the drop
//! target, and stays where it was dropped as a floating window with focus.
//!
//! Limits: only pointer drags move the window (a touch drag still drops
//! normally); a window that is maximized, snapped, fullscreen, hidden or on
//! another workspace is left where it is; reattaching the same toplevel
//! only updates its grab point; using the source for a selection is not
//! reported as `invalid_source`.

use smithay::{
    desktop::Window,
    reexports::{
        wayland_protocols::xdg::toplevel_drag::v1::server::{
            xdg_toplevel_drag_manager_v1::{self, XdgToplevelDragManagerV1},
            xdg_toplevel_drag_v1::{self, XdgToplevelDragV1},
        },
        wayland_server::{
            backend::ClientId,
            protocol::{wl_data_source::WlDataSource, wl_surface::WlSurface},
            Client, DataInit, Dispatch, DisplayHandle, GlobalDispatch, New, Resource,
        },
    },
    utils::{Logical, Point, Size},
    wayland::seat::WaylandFocus,
};

use crate::state::State;

pub fn register(dh: &DisplayHandle) {
    dh.create_global::<State, XdgToplevelDragManagerV1, _>(1, ());
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Phase {
    /// Created for a data source whose drag has not started yet.
    Prepared,
    Dragging,
    /// The drag dropped or was cancelled; the object may be destroyed.
    Ended,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Violation {
    ToplevelAttached,
    OngoingDrag,
}

#[derive(Clone, Debug, PartialEq)]
struct Attachment<T> {
    toplevel: T,
    /// Grab point in window geometry coordinates.
    offset: Point<i32, Logical>,
    /// Seen mapped while attached; a later unmap detaches it.
    seen_mapped: bool,
    /// Already floated and raised for this attachment.
    placed: bool,
}

/// Protocol state of one `xdg_toplevel_drag_v1`, independent of Wayland
/// objects so the error rules can be tested directly.
#[derive(Debug)]
struct Session<T> {
    phase: Phase,
    attached: Option<Attachment<T>>,
}

impl<T: PartialEq> Session<T> {
    fn new() -> Self {
        Self { phase: Phase::Prepared, attached: None }
    }

    /// A toplevel that lost its role or was unmapped is detached by itself.
    fn observe(&mut self, alive: bool, mapped: bool) {
        let Some(attached) = &mut self.attached else { return };
        if !alive || (attached.seen_mapped && !mapped) {
            self.attached = None;
        } else if mapped {
            attached.seen_mapped = true;
        }
    }

    fn attach(&mut self, toplevel: T, offset: Point<i32, Logical>) -> Result<(), Violation> {
        if self.attached.as_ref().is_some_and(|current| current.toplevel != toplevel) {
            return Err(Violation::ToplevelAttached);
        }
        self.attached = Some(Attachment { toplevel, offset, seen_mapped: false, placed: false });
        Ok(())
    }

    fn check_destroy(&self) -> Result<(), Violation> {
        if self.phase == Phase::Dragging { Err(Violation::OngoingDrag) } else { Ok(()) }
    }

    fn start(&mut self) {
        if self.phase == Phase::Prepared {
            self.phase = Phase::Dragging;
        }
    }

    /// Returns the toplevel that should keep focus where it was dropped.
    fn end(&mut self) -> Option<T> {
        let was_dragging = self.phase == Phase::Dragging;
        self.phase = Phase::Ended;
        self.attached.take().filter(|_| was_dragging).map(|attached| attached.toplevel)
    }

    fn following(&self) -> Option<&Attachment<T>> {
        if self.phase == Phase::Dragging { self.attached.as_ref() } else { None }
    }
}

/// Where the window's geometry origin goes so that its grab point is under
/// the pointer. The grab point is kept inside the window, so a bogus offset
/// cannot throw the window away from the pointer.
fn follow_origin(
    pointer: Point<f64, Logical>,
    offset: Point<i32, Logical>,
    size: Size<i32, Logical>,
) -> Point<i32, Logical> {
    let grip = Point::<i32, Logical>::from((offset.x.clamp(0, size.w.max(0)), offset.y.clamp(0, size.h.max(0))));
    (pointer - grip.to_f64()).to_i32_round()
}

struct Entry {
    drag: XdgToplevelDragV1,
    source: WlDataSource,
    session: Session<WlSurface>,
}

#[derive(Default)]
pub(crate) struct ToplevelDrags {
    entries: Vec<Entry>,
    /// Last pointer position seen during the current drag. A touch drag
    /// never sets it, so its window is not moved to a stale pointer.
    pointer: Option<Point<f64, Logical>>,
    /// A drop is finished in `State::refresh`, outside Smithay's pointer lock.
    dropped: Option<WlSurface>,
}

impl ToplevelDrags {
    fn index_of(&self, drag: &XdgToplevelDragV1) -> Option<usize> {
        self.entries.iter().position(|entry| &entry.drag == drag)
    }

    fn following(&self) -> Option<(usize, WlSurface)> {
        self.entries.iter().enumerate().find_map(|(index, entry)| {
            entry.session.following().map(|attached| (index, attached.toplevel.clone()))
        })
    }

    /// `ClientDndGrabHandler::started`; only records state.
    pub(crate) fn drag_started(&mut self, source: Option<&WlDataSource>) {
        self.end_all();
        self.pointer = None;
        let Some(source) = source else { return };
        if let Some(entry) = self.entries.iter_mut().find(|entry| &entry.source == source) {
            entry.session.start();
        }
    }

    /// `ClientDndGrabHandler::dropped`. This runs inside Smithay's pointer
    /// lock, so it only records state.
    pub(crate) fn drag_ended(&mut self) {
        self.end_all();
        self.pointer = None;
    }

    fn end_all(&mut self) {
        for entry in &mut self.entries {
            if entry.session.phase != Phase::Dragging {
                continue;
            }
            if let Some(toplevel) = entry.session.end() {
                self.dropped = Some(toplevel);
            }
        }
    }
}

impl State {
    fn mapped_drag_window(&self, surface: &WlSurface) -> Option<Window> {
        self.window_for_surface(surface).filter(|window| self.stack.contains(window))
    }

    fn observe_toplevel_drag(&mut self, index: usize) {
        let Some(surface) = self.toplevel_drags.entries.get(index)
            .and_then(|entry| entry.session.attached.as_ref())
            .map(|attached| attached.toplevel.clone()) else { return };
        let alive = surface.is_alive();
        let mapped = alive && self.mapped_drag_window(&surface).is_some();
        if let Some(entry) = self.toplevel_drags.entries.get_mut(index) {
            entry.session.observe(alive, mapped);
        }
    }

    /// The window that follows the current drag. Hit testing skips it, so it
    /// never becomes its own drop target.
    pub(crate) fn toplevel_drag_window(&self) -> Option<Window> {
        let (_, surface) = self.toplevel_drags.following()?;
        self.mapped_drag_window(&surface)
    }

    /// Pointer motion hook, called after the motion reached the drag grab.
    pub(crate) fn follow_toplevel_drag(&mut self, pointer: Point<f64, Logical>) {
        if !self.toplevel_drags.entries.iter().any(|entry| entry.session.phase == Phase::Dragging) {
            return;
        }
        // Kept even before a toplevel is attached, for the map hook.
        self.toplevel_drags.pointer = Some(pointer);
        let Some((index, surface)) = self.toplevel_drags.following() else { return };
        self.observe_toplevel_drag(index);
        if let Some(window) = self.mapped_drag_window(&surface) {
            self.place_toplevel_drag_window(index, &window, pointer);
        }
    }

    /// Map hook: a window attached before its first buffer appears at the
    /// pointer instead of the usual placement.
    pub(crate) fn place_toplevel_drag_on_map(&mut self, window: &Window) {
        let Some(pointer) = self.toplevel_drags.pointer else { return };
        let Some((index, surface)) = self.toplevel_drags.following() else { return };
        if window.wl_surface().as_deref() == Some(&surface) {
            self.observe_toplevel_drag(index);
            self.place_toplevel_drag_window(index, window, pointer);
        }
    }

    fn place_toplevel_drag_window(&mut self, index: usize, window: &Window, pointer: Point<f64, Logical>) {
        if self.overview.is_some() || !self.can_move_floating(window) {
            return;
        }
        let Some((offset, placed)) = self.toplevel_drags.entries.get(index)
            .and_then(|entry| entry.session.following())
            .map(|attached| (attached.offset, attached.placed)) else { return };
        if !placed {
            // No auto layout or snap may claim the window while it follows the
            // pointer or after it is dropped.
            self.float_dragged_window(window);
            self.stack.raise(window);
            if let Some(attached) = self.toplevel_drags.entries.get_mut(index)
                .and_then(|entry| entry.session.attached.as_mut())
            {
                attached.placed = true;
            }
        }
        let location = follow_origin(pointer, offset, window.geometry().size);
        let moved = self.space.element_location(window) != Some(location);
        if moved {
            self.space.map_element(window.clone(), location, false);
        }
        if moved || !placed {
            self.sync_space();
        }
    }

    /// Called from `State::refresh` after every dispatch.
    pub(crate) fn refresh_toplevel_drags(&mut self) {
        self.toplevel_drags.entries.retain(|entry| entry.drag.is_alive());
        for index in 0..self.toplevel_drags.entries.len() {
            self.observe_toplevel_drag(index);
        }
        let Some(surface) = self.toplevel_drags.dropped.take() else { return };
        if let Some(window) = self.mapped_drag_window(&surface) {
            if self.stack.is_visible(&window) {
                self.activate_window(&window);
            }
        }
    }

    fn attach_toplevel_drag(&mut self, drag: &XdgToplevelDragV1, surface: WlSurface, offset: Point<i32, Logical>) {
        let Some(index) = self.toplevel_drags.index_of(drag) else { return };
        self.observe_toplevel_drag(index);
        let Some(entry) = self.toplevel_drags.entries.get_mut(index) else { return };
        if entry.session.phase == Phase::Ended {
            return;
        }
        match entry.session.attach(surface, offset) {
            Ok(()) => {
                // A mapped window jumps under the pointer at once.
                let following = self.toplevel_drags.entries.get(index)
                    .and_then(|entry| entry.session.following())
                    .map(|attached| attached.toplevel.clone());
                if let (Some(pointer), Some(surface)) = (self.toplevel_drags.pointer, following) {
                    if let Some(window) = self.mapped_drag_window(&surface) {
                        self.place_toplevel_drag_window(index, &window, pointer);
                    }
                }
            }
            Err(violation) => post_violation(drag, violation),
        }
    }

    fn destroy_toplevel_drag(&mut self, drag: &XdgToplevelDragV1) {
        let Some(index) = self.toplevel_drags.index_of(drag) else { return };
        if let Err(violation) = self.toplevel_drags.entries[index].session.check_destroy() {
            post_violation(drag, violation);
            return;
        }
        self.toplevel_drags.entries.remove(index);
    }
}

fn post_violation(drag: &XdgToplevelDragV1, violation: Violation) {
    match violation {
        Violation::ToplevelAttached => drag.post_error(
            xdg_toplevel_drag_v1::Error::ToplevelAttached,
            "another toplevel is still attached to this drag",
        ),
        Violation::OngoingDrag => drag.post_error(
            xdg_toplevel_drag_v1::Error::OngoingDrag,
            "the drag has not ended yet",
        ),
    }
}

impl GlobalDispatch<XdgToplevelDragManagerV1, ()> for State {
    fn bind(
        _: &mut Self,
        _: &DisplayHandle,
        _: &Client,
        resource: New<XdgToplevelDragManagerV1>,
        _: &(),
        init: &mut DataInit<'_, Self>,
    ) {
        init.init(resource, ());
    }
}

impl Dispatch<XdgToplevelDragManagerV1, ()> for State {
    fn request(
        state: &mut Self,
        _: &Client,
        manager: &XdgToplevelDragManagerV1,
        request: xdg_toplevel_drag_manager_v1::Request,
        _: &(),
        _: &DisplayHandle,
        init: &mut DataInit<'_, Self>,
    ) {
        match request {
            xdg_toplevel_drag_manager_v1::Request::GetXdgToplevelDrag { id, data_source } => {
                // Initialize first: a new object is always given a handler,
                // even when the request is a protocol error.
                let drag = init.init(id, ());
                state.toplevel_drags.entries.retain(|entry| entry.drag.is_alive());
                if state.toplevel_drags.entries.iter().any(|entry| entry.source == data_source) {
                    manager.post_error(
                        xdg_toplevel_drag_manager_v1::Error::InvalidSource,
                        "data source already has a toplevel drag",
                    );
                    return;
                }
                state.toplevel_drags.entries.push(Entry { drag, source: data_source, session: Session::new() });
            }
            xdg_toplevel_drag_manager_v1::Request::Destroy => {}
            _ => {}
        }
    }
}

impl Dispatch<XdgToplevelDragV1, ()> for State {
    fn request(
        state: &mut Self,
        _: &Client,
        drag: &XdgToplevelDragV1,
        request: xdg_toplevel_drag_v1::Request,
        _: &(),
        _: &DisplayHandle,
        _: &mut DataInit<'_, Self>,
    ) {
        match request {
            xdg_toplevel_drag_v1::Request::Attach { toplevel, x_offset, y_offset } => {
                let surface = state.xdg_shell_state.get_toplevel(&toplevel)
                    .map(|toplevel| toplevel.wl_surface().clone());
                if let Some(surface) = surface {
                    state.attach_toplevel_drag(drag, surface, (x_offset, y_offset).into());
                }
            }
            xdg_toplevel_drag_v1::Request::Destroy => state.destroy_toplevel_drag(drag),
            _ => {}
        }
    }

    fn destroyed(state: &mut Self, _: ClientId, drag: &XdgToplevelDragV1, _: &()) {
        state.toplevel_drags.entries.retain(|entry| &entry.drag != drag);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn point(x: i32, y: i32) -> Point<i32, Logical> {
        (x, y).into()
    }

    #[test]
    fn grab_point_stays_under_the_pointer_inside_the_window() {
        let size = Size::from((200, 120));
        assert_eq!(follow_origin((400.0, 300.0).into(), point(10, 20), size), point(390, 280));
        assert_eq!(follow_origin((400.4, 300.6).into(), point(0, 0), size), point(400, 301));
        // Offsets outside the window are clamped to its edges.
        assert_eq!(follow_origin((400.0, 300.0).into(), point(-50, 9000), size), point(400, 180));
        assert_eq!(follow_origin((400.0, 300.0).into(), point(i32::MAX, i32::MIN), size), point(200, 300));
        // Before the first commit the size is unknown; the origin follows.
        assert_eq!(follow_origin((5.0, 6.0).into(), point(30, 40), Size::from((0, 0))), point(5, 6));
    }

    #[test]
    fn attaching_a_second_toplevel_needs_the_first_detached() {
        let mut session = Session::new();
        assert_eq!(session.attach(1, point(1, 2)), Ok(()));
        // Reattaching the same toplevel only updates its grab point.
        assert_eq!(session.attach(1, point(3, 4)), Ok(()));
        assert_eq!(session.attached.as_ref().map(|attached| attached.offset), Some(point(3, 4)));
        assert_eq!(session.attach(2, point(0, 0)), Err(Violation::ToplevelAttached));
        // A toplevel not yet mapped stays attached until it maps and unmaps.
        session.observe(true, false);
        assert_eq!(session.attach(2, point(0, 0)), Err(Violation::ToplevelAttached));
        session.observe(true, true);
        session.observe(true, false);
        assert_eq!(session.attach(2, point(5, 6)), Ok(()));
        // A destroyed toplevel is detached too.
        session.observe(false, false);
        assert!(session.attached.is_none());
        assert_eq!(session.attach(3, point(0, 0)), Ok(()));
    }

    #[test]
    fn destroy_is_an_error_only_while_the_drag_runs() {
        let mut session = Session::<u8>::new();
        assert_eq!(session.check_destroy(), Ok(()));
        assert!(session.following().is_none());
        session.attach(7, point(1, 1)).unwrap();
        assert!(session.following().is_none(), "nothing moves before start_drag");
        session.start();
        assert_eq!(session.check_destroy(), Err(Violation::OngoingDrag));
        assert_eq!(session.following().map(|attached| attached.toplevel), Some(7));
        assert_eq!(session.end(), Some(7));
        assert_eq!(session.check_destroy(), Ok(()));
        assert!(session.following().is_none());
        // An ended drag never starts again.
        session.start();
        assert_eq!(session.phase, Phase::Ended);
        // Ending a drag that never started gives nothing to focus.
        let mut idle = Session::<u8>::new();
        idle.attach(1, point(0, 0)).unwrap();
        assert_eq!(idle.end(), None);
    }

    mod live {
        use std::{io, time::{Duration, Instant}};

        use wayland_client::{
            protocol::{
                wl_callback::WlCallback,
                wl_data_device::{self, WlDataDevice},
                wl_data_device_manager::WlDataDeviceManager,
                wl_data_offer::WlDataOffer,
                wl_data_source::{self, WlDataSource as ClientSource},
                wl_registry::{self, WlRegistry},
            },
            Connection, Dispatch as ClientDispatch, EventQueue, QueueHandle,
        };
        use wayland_protocols::xdg::toplevel_drag::v1::client::{
            xdg_toplevel_drag_manager_v1::XdgToplevelDragManagerV1 as ClientManager,
            xdg_toplevel_drag_v1::XdgToplevelDragV1 as ClientDrag,
        };

        use crate::{shell::Hit, test_support::{TestClient, TestServer}};

        const BTN_LEFT: u32 = 0x110;

        #[derive(Default)]
        struct Observer {
            data_manager: Option<(WlRegistry, u32)>,
            drag_manager: Option<(WlRegistry, u32)>,
            syncs: usize,
            cancelled: usize,
        }

        impl ClientDispatch<WlRegistry, ()> for Observer {
            fn event(state: &mut Self, registry: &WlRegistry, event: wl_registry::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
                if let wl_registry::Event::Global { name, interface, .. } = event {
                    match interface.as_str() {
                        "wl_data_device_manager" => state.data_manager = Some((registry.clone(), name)),
                        "xdg_toplevel_drag_manager_v1" => state.drag_manager = Some((registry.clone(), name)),
                        _ => {}
                    }
                }
            }
        }

        impl ClientDispatch<WlCallback, ()> for Observer {
            fn event(state: &mut Self, _: &WlCallback, _: wayland_client::protocol::wl_callback::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
                state.syncs += 1;
            }
        }

        impl ClientDispatch<ClientSource, ()> for Observer {
            fn event(state: &mut Self, _: &ClientSource, event: wl_data_source::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
                if let wl_data_source::Event::Cancelled = event {
                    state.cancelled += 1;
                }
            }
        }

        impl ClientDispatch<WlDataDevice, ()> for Observer {
            fn event(_: &mut Self, _: &WlDataDevice, _: wl_data_device::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {}

            wayland_client::event_created_child!(Observer, WlDataDevice, [
                wl_data_device::EVT_DATA_OFFER_OPCODE => (WlDataOffer, ())
            ]);
        }

        wayland_client::delegate_noop!(Observer: ignore WlDataDeviceManager);
        wayland_client::delegate_noop!(Observer: ignore WlDataOffer);
        wayland_client::delegate_noop!(Observer: ignore ClientManager);
        wayland_client::delegate_noop!(Observer: ignore ClientDrag);

        struct Drags {
            queue: EventQueue<Observer>,
            observer: Observer,
        }

        impl Drags {
            fn new(server: &mut TestServer, client: &TestClient) -> Self {
                let queue = client.connection.new_event_queue();
                client.connection.display().get_registry(&queue.handle(), ());
                let mut drags = Self { queue, observer: Observer::default() };
                drags.roundtrip(server, client);
                drags
            }

            fn roundtrip(&mut self, server: &mut TestServer, client: &TestClient) {
                let target = self.observer.syncs + 1;
                client.connection.display().sync(&self.queue.handle(), ());
                let deadline = Instant::now() + Duration::from_secs(5);
                while self.observer.syncs < target {
                    client.connection.flush().unwrap();
                    server.pump();
                    if let Some(read) = client.connection.prepare_read() {
                        match read.read() {
                            Ok(_) => {}
                            Err(wayland_client::backend::WaylandError::Io(error))
                                if error.kind() == io::ErrorKind::WouldBlock => {}
                            Err(error) => panic!("toplevel-drag read: {error}"),
                        }
                    }
                    self.queue.dispatch_pending(&mut self.observer).unwrap();
                    assert!(Instant::now() < deadline, "toplevel-drag roundtrip timed out");
                }
            }
        }

        #[test]
        fn attached_window_follows_the_drag_and_keeps_its_drop_position() {
            let mut server = TestServer::new();
            let mut client = server.connect();
            let mut drags = Drags::new(&mut server, &client);
            let origin = server.window(&mut client, 300, 200);
            let torn = server.window(&mut client, 200, 120);
            server.state.activate_window(&origin.window);
            assert_eq!(server.state.focused_window(), Some(origin.window.clone()));

            let qh = drags.queue.handle();
            let (registry, name) = drags.observer.data_manager.clone().expect("wl_data_device_manager");
            let data_manager: WlDataDeviceManager = registry.bind(name, 1, &qh, ());
            let (registry, name) = drags.observer.drag_manager.clone().expect("xdg_toplevel_drag_manager_v1");
            let drag_manager: ClientManager = registry.bind(name, 1, &qh, ());
            let device = data_manager.get_data_device(client.data.seat.as_ref().expect("wl_seat"), &qh, ());
            let source = data_manager.create_data_source(&qh, ());
            source.offer("text/x-moz-tabbrowser-tab".to_owned());
            let drag = drag_manager.get_xdg_toplevel_drag(&source, &qh, ());
            drags.roundtrip(&mut server, &client);

            let serial = server.pointer_press(&origin.server_surface, BTN_LEFT);
            drag.attach(&torn.toplevel, 10, 20);
            device.start_drag(Some(&source), &origin.surface, None, serial.into());
            drags.roundtrip(&mut server, &client);

            server.state.on_pointer_motion((400.0, 300.0).into(), 3);
            assert_eq!(server.state.space.element_location(&torn.window), Some((390, 280).into()));
            // The dragged window is never its own drop target.
            assert!(!matches!(server.state.hit_test((400.0, 300.0).into()),
                Some((Hit::Window(window), _, _)) if window == torn.window));
            server.state.on_pointer_motion((420.0, 310.0).into(), 4);
            assert_eq!(server.state.space.element_location(&torn.window), Some((410, 290).into()));

            server.pointer_release(BTN_LEFT);
            drags.roundtrip(&mut server, &client);
            assert_eq!(drags.observer.cancelled, 1);
            assert_eq!(server.state.space.element_location(&torn.window), Some((410, 290).into()));
            assert_eq!(server.state.focused_window(), Some(torn.window.clone()));
            assert!(server.state.toplevel_drag_window().is_none());

            // After the drag ends, the pointer moves freely and destroy is valid.
            server.state.on_pointer_motion((600.0, 400.0).into(), 5);
            assert_eq!(server.state.space.element_location(&torn.window), Some((410, 290).into()));
            drag.destroy();
            drags.roundtrip(&mut server, &client);
            assert!(client.connection.protocol_error().is_none());
        }
    }
}
