// SPDX-License-Identifier: GPL-3.0-or-later
//! Real xdg-shell clients on a private socket, with deterministic seat input.

#![allow(clippy::expect_used, clippy::unwrap_used)]

use std::{
    collections::HashMap,
    fs::{self, File},
    io::{ErrorKind, Write},
    os::unix::{fs::DirBuilderExt, net::UnixStream},
    path::Path,
    process::Command,
    time::{Duration, Instant},
};

use smithay::backend::input::KeyState;
use smithay::reexports::{calloop::EventLoop, wayland_server::Display};
use wayland_client::{
    delegate_noop,
    protocol::{
        wl_buffer::WlBuffer, wl_compositor::WlCompositor, wl_registry, wl_shm,
        wl_shm_pool::WlShmPool, wl_surface::WlSurface,
    },
    Connection, Dispatch, EventQueue, QueueHandle,
};
use wayland_protocols::{
    ext::session_lock::v1::client::{
        ext_session_lock_manager_v1::ExtSessionLockManagerV1,
        ext_session_lock_v1::{self, ExtSessionLockV1},
    },
    xdg::shell::client::{
        xdg_surface::{self, XdgSurface},
        xdg_toplevel::{self, XdgToplevel},
        xdg_wm_base::XdgWmBase,
    },
};

use super::{title_and_app_id, State, Window};
use crate::{
    backend::{headless, Backend},
    config::Config,
    state::InitParams,
};

#[derive(Default)]
struct Client {
    compositor: Option<WlCompositor>,
    shm: Option<wl_shm::WlShm>,
    xdg: Option<XdgWmBase>,
    lock_manager: Option<ExtSessionLockManagerV1>,
    configured: bool,
    sizes: HashMap<String, (i32, i32)>,
    locked: bool,
}

impl Dispatch<wl_registry::WlRegistry, ()> for Client {
    fn event(
        state: &mut Self,
        registry: &wl_registry::WlRegistry,
        event: wl_registry::Event,
        _: &(),
        _: &Connection,
        qh: &QueueHandle<Self>,
    ) {
        if let wl_registry::Event::Global {
            name, interface, ..
        } = event
        {
            match interface.as_str() {
                "wl_compositor" => state.compositor = Some(registry.bind(name, 1, qh, ())),
                "wl_shm" => state.shm = Some(registry.bind(name, 1, qh, ())),
                "xdg_wm_base" => state.xdg = Some(registry.bind(name, 6, qh, ())),
                "ext_session_lock_manager_v1" => {
                    state.lock_manager = Some(registry.bind(name, 1, qh, ()))
                }
                _ => {}
            }
        }
    }
}

impl Dispatch<XdgSurface, ()> for Client {
    fn event(
        state: &mut Self,
        surface: &XdgSurface,
        event: xdg_surface::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        if let xdg_surface::Event::Configure { serial } = event {
            surface.ack_configure(serial);
            state.configured = true;
        }
    }
}

impl Dispatch<XdgToplevel, String> for Client {
    fn event(
        state: &mut Self,
        _: &XdgToplevel,
        event: xdg_toplevel::Event,
        title: &String,
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        if let xdg_toplevel::Event::Configure { width, height, .. } = event {
            state.sizes.insert(title.clone(), (width, height));
        }
    }
}

impl Dispatch<ExtSessionLockV1, ()> for Client {
    fn event(
        state: &mut Self,
        _: &ExtSessionLockV1,
        event: ext_session_lock_v1::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        if let ext_session_lock_v1::Event::Locked = event {
            state.locked = true;
        }
    }
}

delegate_noop!(Client: ignore WlCompositor);
delegate_noop!(Client: ignore wl_shm::WlShm);
delegate_noop!(Client: ignore WlShmPool);
delegate_noop!(Client: ignore WlBuffer);
delegate_noop!(Client: ignore WlSurface);
delegate_noop!(Client: ignore XdgWmBase);
delegate_noop!(Client: ignore ExtSessionLockManagerV1);

struct Session<'a> {
    state: State,
    event_loop: EventLoop<'static, State>,
    queue: EventQueue<Client>,
    client: Client,
    runtime: &'a Path,
}

impl Session<'_> {
    fn until(&mut self, description: &str, ready: impl Fn(&Self) -> bool) {
        let deadline = Instant::now() + Duration::from_secs(5);
        while !ready(self) {
            self.queue.flush().unwrap();
            self.event_loop
                .dispatch(Duration::from_millis(10), &mut self.state)
                .unwrap();
            self.state.refresh();
            if let Some(guard) = self.queue.prepare_read() {
                match guard.read() {
                    Ok(_) => {}
                    Err(wayland_client::backend::WaylandError::Io(err))
                        if err.kind() == ErrorKind::WouldBlock => {}
                    Err(err) => panic!("read Wayland events: {err}"),
                }
            }
            self.queue.dispatch_pending(&mut self.client).unwrap();
            assert!(Instant::now() < deadline, "waiting for {description}");
        }
    }

    fn window(&mut self, name: &str, location: (i32, i32)) -> Window {
        let qh = self.queue.handle();
        let surface = self
            .client
            .compositor
            .as_ref()
            .unwrap()
            .create_surface(&qh, ());
        let xdg = self
            .client
            .xdg
            .as_ref()
            .unwrap()
            .get_xdg_surface(&surface, &qh, ());
        let role = xdg.get_toplevel(&qh, name.to_owned());
        role.set_title(name.into());
        self.client.configured = false;
        surface.commit();
        self.until("initial xdg configure", |s| s.client.configured);

        let (w, h) = (160, 120);
        let mut file = File::options()
            .read(true)
            .write(true)
            .create_new(true)
            .open(self.runtime.join(name))
            .unwrap();
        file.write_all(&[0x32, 0x29, 0x25, 0xff].repeat((w * h) as usize))
            .unwrap();
        let pool = self.client.shm.as_ref().unwrap().create_pool(
            std::os::fd::AsFd::as_fd(&file),
            w * h * 4,
            &qh,
            (),
        );
        let buffer = pool.create_buffer(0, w, h, w * 4, wl_shm::Format::Xrgb8888, &qh, ());
        surface.attach(Some(&buffer), 0, 0);
        surface.commit();
        self.until("new xdg window to map", |s| {
            s.state
                .stack
                .top_visible()
                .is_some_and(|window| title_and_app_id(window).0 == name)
        });
        let window = self.state.focused_window().unwrap();
        self.state
            .space
            .map_element(window.clone(), location, false);
        window
    }

    fn shortcut(&mut self, evdev: u32, super_alt: bool) {
        // libinput hands Smithay XKB keycodes (evdev + 8).
        let modifiers: &[u32] = if super_alt { &[125, 56] } else { &[125] };
        for key in modifiers {
            self.state.on_key((key + 8).into(), KeyState::Pressed, 0);
        }
        self.state.on_key((evdev + 8).into(), KeyState::Pressed, 0);
        self.state.on_key((evdev + 8).into(), KeyState::Released, 0);
        for key in modifiers.iter().rev() {
            self.state.on_key((key + 8).into(), KeyState::Released, 0);
        }
    }

    fn capture(&mut self) -> Vec<u8> {
        let path = self.runtime.join("assist.png");
        self.state.take_screenshot(&path);
        let mut reader = png::Decoder::new(File::open(path).unwrap())
            .read_info()
            .unwrap();
        let mut pixels = vec![0; reader.output_buffer_size()];
        let frame = reader.next_frame(&mut pixels).unwrap();
        assert_eq!((frame.width, frame.height), (640, 480));
        pixels
    }
}

#[test]
fn keyboard_snap_assist_requires_fresh_consent() {
    const CHILD: &str = "MARSHMALLOW_SNAP_ASSIST_TEST_RUNTIME";
    let Some(runtime) = std::env::var_os(CHILD) else {
        let runtime = std::env::temp_dir().join(format!("mm-snap-assist-{}", std::process::id()));
        fs::DirBuilder::new().mode(0o700).create(&runtime).unwrap();
        let status = Command::new(std::env::current_exe().unwrap())
            .args([
                "--exact",
                "shell::snap_assist_tests::keyboard_snap_assist_requires_fresh_consent",
                "--nocapture",
            ])
            .env(CHILD, &runtime)
            .env("XDG_RUNTIME_DIR", &runtime)
            .status();
        fs::remove_dir_all(&runtime).unwrap();
        assert!(status.unwrap().success());
        return;
    };

    let runtime = Path::new(&runtime);
    let event_loop = EventLoop::try_new().unwrap();
    let (backend, output) = headless::init((640, 480)).unwrap();
    let state = State::new(InitParams {
        display: Display::new().unwrap(),
        loop_handle: event_loop.handle(),
        loop_signal: event_loop.get_signal(),
        backend: Backend::Headless(backend),
        output: output.clone(),
        config: Config::default(),
        socket: Some("wayland-snap-assist-test".into()),
    })
    .unwrap();
    let connection =
        Connection::from_socket(UnixStream::connect(runtime.join(&state.socket_name)).unwrap())
            .unwrap();
    let queue = connection.new_event_queue();
    connection.display().get_registry(&queue.handle(), ());

    let mut session = Session {
        state,
        event_loop,
        queue,
        client: Client::default(),
        runtime,
    };
    session.until("Wayland globals", |s| s.client.lock_manager.is_some());
    assert!(session.state.switch_workspace(2));
    let hidden = session.window("hidden", (40, 80));
    assert!(session.state.switch_workspace(1));
    let competitor = session.window("competitor", (320, 240));
    let candidate = session.window("candidate", (200, 140));
    let anchor = session.window("anchor", (40, 60));

    session.shortcut(105, false); // Super+Left
    assert!(session.state.is_snapped(&anchor));
    assert!(
        session.state.snap_assist_preview().is_none(),
        "automatic offers default to off"
    );
    session.shortcut(30, true); // Super+Alt+A
    let (source, target) = session.state.snap_assist_preview().unwrap();
    assert_eq!(source.loc, (200, 140).into());
    assert_eq!(target.loc, (320, 0).into());
    assert!(!session.state.is_snapped(&candidate));
    let pixel = |frame: &[u8], x: usize, y: usize| -> [u8; 4] {
        let offset = (y * 640 + x) * 4;
        frame[offset..offset + 4].try_into().unwrap()
    };
    let offer = session.capture();
    assert_eq!(pixel(&offer, 202, 160), [255, 184, 51, 255]);
    assert_eq!(pixel(&offer, 322, 80), [255, 255, 255, 255]);
    session.shortcut(30, true);
    assert_eq!(
        session.state.snap_assist_preview().unwrap().0.loc,
        (320, 240).into()
    );
    session.shortcut(30, true);
    assert_eq!(session.state.snap_assist_preview().unwrap().0, source);

    session.shortcut(1, true); // Super+Alt+Escape
    assert!(session.state.snap_assist_preview().is_none());
    let cancelled = session.capture();
    assert_ne!(pixel(&cancelled, 202, 160), pixel(&offer, 202, 160));
    assert_ne!(pixel(&cancelled, 322, 80), pixel(&offer, 322, 80));
    session.shortcut(28, true); // Super+Alt+Return
    assert!(!session.state.is_snapped(&candidate));

    session.shortcut(30, true);
    session.state.activate_window(&competitor);
    session.state.activate_window(&anchor);
    session.shortcut(28, true);
    assert!(
        !session.state.is_snapped(&candidate),
        "focus loss must discard old consent"
    );

    session.shortcut(30, true);
    let original_mode = output.current_mode().unwrap();
    let mut resized = original_mode;
    resized.size.w += 20;
    output.change_current_state(Some(resized), None, None, None);
    session.state.output_layout_changed();
    output.change_current_state(Some(original_mode), None, None, None);
    session.state.output_layout_changed();
    // Two geometry notifications can occur before the next event-loop refresh.
    session.shortcut(28, true);
    assert!(
        !session.state.is_snapped(&candidate),
        "an output change must discard old consent"
    );
    assert!(
        !session.state.is_snapped(&competitor),
        "an output change must discard old consent"
    );

    session.shortcut(30, true);
    let lock = session
        .client
        .lock_manager
        .as_ref()
        .unwrap()
        .lock(&session.queue.handle(), ());
    session.until("lock request handled", |s| s.state.lock.is_locked());
    session.state.render_frame();
    session.until("lock confirmed", |s| s.client.locked);
    lock.unlock_and_destroy();
    session.until("unlock returns focus to anchor", |s| {
        s.state.focused_window().as_ref() == Some(&anchor)
    });
    session.shortcut(28, true);
    assert!(
        !session.state.is_snapped(&candidate),
        "unlock must not revive the suggestion"
    );
    assert!(
        !session.state.is_snapped(&competitor),
        "unlock must not revive the suggestion"
    );

    let zones = crate::config::parse(
        r#"
        auto_snap_assist = true
        [snap_zones]
        editing = [0, 0, 6500, 10000]
        tools = [6500, 0, 10000, 5000]
    "#,
    )
    .unwrap();
    session.state.config = zones;
    let edit_zone = session.state.config.snap_zones["editing"];
    let tools = session.state.config.snap_zones["tools"];
    session
        .state
        .snap_window(&anchor, crate::wm::geometry::SnapSide::Zone(edit_zone));
    let (_, target) = session
        .state
        .snap_assist_preview()
        .expect("opt-in offers target an unbound custom zone");
    assert_eq!(target.loc, (416, 0).into());
    assert_eq!(target.size, (224, 240).into());
    session.state.config.snap_zones.remove("tools");
    session.shortcut(28, true);
    assert!(
        !session.state.is_snapped(&candidate),
        "a removed zone must reject old consent"
    );
    assert!(
        !session.state.is_snapped(&competitor),
        "a removed zone must reject old consent"
    );

    session
        .state
        .config
        .snap_zones
        .insert("tools".into(), tools);
    session.shortcut(30, true);
    let (source, _) = session.state.snap_assist_preview().unwrap();
    let (selected, title) = if source.loc == (200, 140).into() {
        (&candidate, "candidate")
    } else {
        (&competitor, "competitor")
    };
    session.shortcut(28, true);
    assert!(session.state.is_snapped(selected));
    assert_eq!(session.state.focused_window().as_ref(), Some(selected));
    assert!(!session.state.is_snapped(&hidden));
    session.until("xdg configure for the custom zone", |s| {
        s.client.sizes.get(title) == Some(&(224, 240))
    });
    session.shortcut(108, false); // Super+Down
    session.until("floating size restored", |s| {
        s.client.sizes.get(title) == Some(&(160, 120))
    });
    assert_eq!(
        session.state.space.element_location(selected),
        Some(source.loc)
    );
}
