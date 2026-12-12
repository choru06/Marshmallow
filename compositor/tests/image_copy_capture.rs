// SPDX-License-Identifier: GPL-3.0-or-later
//! Black-box tests for ext-image-copy-capture-v1 with ext-image-capture-source-v1
//! output and toplevel sources: real SHM pixels, pacing by damage, buffer
//! constraints, lock behaviour, window-only content, cursor sessions and the
//! trusted-client filter.

#![allow(clippy::expect_used, clippy::unwrap_used)]

use std::{
    fs::{self, File},
    io::{Read as _, Seek as _, SeekFrom, Write as _},
    os::{
        fd::AsFd,
        unix::{
            fs::PermissionsExt,
            net::{UnixListener, UnixStream},
        },
    },
    path::{Path, PathBuf},
    process::{Child, Command, Stdio},
    sync::atomic::{AtomicU32, Ordering},
    thread,
    time::{Duration, Instant},
};

use wayland_client::{
    delegate_noop,
    protocol::{
        wl_buffer::WlBuffer,
        wl_compositor::WlCompositor,
        wl_output::{self, WlOutput},
        wl_pointer::WlPointer,
        wl_registry::{self, WlRegistry},
        wl_seat::WlSeat,
        wl_shm::{self, WlShm},
        wl_shm_pool::WlShmPool,
        wl_surface::WlSurface,
    },
    Connection, Dispatch, EventQueue, QueueHandle, WEnum,
};
use wayland_protocols::{
    ext::{
        foreign_toplevel_list::v1::client::{
            ext_foreign_toplevel_handle_v1::{self, ExtForeignToplevelHandleV1},
            ext_foreign_toplevel_list_v1::{self, ExtForeignToplevelListV1},
        },
        image_capture_source::v1::client::{
            ext_foreign_toplevel_image_capture_source_manager_v1::ExtForeignToplevelImageCaptureSourceManagerV1,
            ext_image_capture_source_v1::ExtImageCaptureSourceV1,
            ext_output_image_capture_source_manager_v1::ExtOutputImageCaptureSourceManagerV1,
        },
        image_copy_capture::v1::client::{
            ext_image_copy_capture_cursor_session_v1::ExtImageCopyCaptureCursorSessionV1,
            ext_image_copy_capture_frame_v1::{self as frame_v1, ExtImageCopyCaptureFrameV1},
            ext_image_copy_capture_manager_v1::{self as manager_v1, ExtImageCopyCaptureManagerV1},
            ext_image_copy_capture_session_v1::{self as session_v1, ExtImageCopyCaptureSessionV1},
        },
        session_lock::v1::client::{
            ext_session_lock_manager_v1::ExtSessionLockManagerV1,
            ext_session_lock_v1::{self, ExtSessionLockV1},
        },
    },
    wp::security_context::v1::client::{
        wp_security_context_manager_v1::WpSecurityContextManagerV1, wp_security_context_v1::WpSecurityContextV1,
    },
    xdg::shell::client::{
        xdg_surface::{self, XdgSurface},
        xdg_toplevel::XdgToplevel,
        xdg_wm_base::{self, XdgWmBase},
    },
};

const TIMEOUT: Duration = Duration::from_secs(10);
static NEXT_ID: AtomicU32 = AtomicU32::new(0);

struct Compositor {
    child: Child,
    runtime_dir: PathBuf,
    socket: PathBuf,
}

impl Compositor {
    fn start(extra_args: &[&str]) -> Self {
        let id = NEXT_ID.fetch_add(1, Ordering::Relaxed);
        let runtime_dir = std::env::temp_dir().join(format!("mm-icc-{}-{id}", std::process::id()));
        let _ = fs::remove_dir_all(&runtime_dir);
        fs::create_dir_all(&runtime_dir).unwrap();
        fs::set_permissions(&runtime_dir, fs::Permissions::from_mode(0o700)).unwrap();
        let socket_name = "wayland-icc";
        let socket = runtime_dir.join(socket_name);
        let ipc_socket = runtime_dir.join(format!("marshmallow-compositor-{socket_name}.sock"));
        let cfg_dir = runtime_dir.join("marshmallow");
        fs::create_dir_all(&cfg_dir).unwrap();
        fs::write(cfg_dir.join("compositor.toml"), "window_animation_ms = 0\n").unwrap();
        let mut child = Command::new(env!("CARGO_BIN_EXE_marshmallow-compositor"))
            .args(["--backend", "headless", "--no-autostart", "--socket", socket_name])
            .args(extra_args)
            .env("XDG_RUNTIME_DIR", &runtime_dir)
            .env("XDG_CONFIG_HOME", &runtime_dir)
            .env_remove("WAYLAND_DISPLAY")
            .env_remove("WAYLAND_SOCKET")
            .env_remove("DISPLAY")
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .spawn()
            .expect("spawn compositor");
        let deadline = Instant::now() + TIMEOUT;
        while Instant::now() < deadline {
            if socket.exists() && ipc_socket.exists() {
                return Self { child, runtime_dir, socket };
            }
            if let Some(status) = child.try_wait().unwrap() {
                panic!("compositor exited early: {status}");
            }
            thread::sleep(Duration::from_millis(20));
        }
        panic!("compositor socket did not appear");
    }

    fn connect(&self) -> (EventQueue<ClientState>, ClientState) {
        self.connect_at(&self.socket)
    }

    fn connect_at(&self, socket: &Path) -> (EventQueue<ClientState>, ClientState) {
        let stream = UnixStream::connect(socket).expect("connect wayland socket");
        let conn = Connection::from_socket(stream).expect("wayland connection");
        let mut queue = conn.new_event_queue::<ClientState>();
        let qh = queue.handle();
        let _registry = conn.display().get_registry(&qh, ());
        let mut state = ClientState::default();
        queue.roundtrip(&mut state).expect("initial roundtrip");
        queue.roundtrip(&mut state).expect("output roundtrip");
        (queue, state)
    }
}

impl Drop for Compositor {
    fn drop(&mut self) {
        let _ = self.child.kill();
        let _ = self.child.wait();
        let _ = fs::remove_dir_all(&self.runtime_dir);
    }
}

/// Everything a session and its current frame reported.
#[derive(Default)]
struct SessionRecord {
    buffer_size: Option<(u32, u32)>,
    shm_formats: Vec<wl_shm::Format>,
    dmabuf_device: Option<Vec<u8>>,
    dmabuf_formats: Vec<u32>,
    done: usize,
    stopped: bool,
    transform: Option<wl_output::Transform>,
    damage: Vec<(i32, i32, i32, i32)>,
    presented: bool,
    ready: bool,
    failed: Option<WEnum<frame_v1::FailureReason>>,
}

impl SessionRecord {
    fn reset_frame(&mut self) {
        self.transform = None;
        self.damage.clear();
        self.presented = false;
        self.ready = false;
        self.failed = None;
    }
}

#[derive(Default)]
struct ClientState {
    compositor: Option<WlCompositor>,
    shm: Option<WlShm>,
    wm_base: Option<XdgWmBase>,
    output: Option<WlOutput>,
    seat: Option<WlSeat>,
    lock_manager: Option<ExtSessionLockManagerV1>,
    security_context_manager: Option<WpSecurityContextManagerV1>,
    source_manager: Option<ExtOutputImageCaptureSourceManagerV1>,
    toplevel_source_manager: Option<ExtForeignToplevelImageCaptureSourceManagerV1>,
    toplevel_list: Option<ExtForeignToplevelListV1>,
    /// Toplevel handles with the app id they announced.
    toplevels: Vec<(ExtForeignToplevelHandleV1, Option<String>)>,
    capture_manager: Option<ExtImageCopyCaptureManagerV1>,
    xdg_configured: bool,
    locked: bool,
    session: SessionRecord,
}

impl Dispatch<WlRegistry, ()> for ClientState {
    fn event(
        state: &mut Self,
        registry: &WlRegistry,
        event: wl_registry::Event,
        _: &(),
        _: &Connection,
        qh: &QueueHandle<Self>,
    ) {
        if let wl_registry::Event::Global { name, interface, version } = event {
            match interface.as_str() {
                "wl_compositor" => state.compositor = Some(registry.bind(name, version.min(5), qh, ())),
                "wl_shm" => state.shm = Some(registry.bind(name, version.min(2), qh, ())),
                "xdg_wm_base" => state.wm_base = Some(registry.bind(name, version.min(6), qh, ())),
                "wl_output" if state.output.is_none() => state.output = Some(registry.bind(name, version.min(4), qh, ())),
                "wl_seat" if state.seat.is_none() => state.seat = Some(registry.bind(name, version.min(7), qh, ())),
                "ext_session_lock_manager_v1" => state.lock_manager = Some(registry.bind(name, 1, qh, ())),
                "wp_security_context_manager_v1" => state.security_context_manager = Some(registry.bind(name, 1, qh, ())),
                "ext_output_image_capture_source_manager_v1" => state.source_manager = Some(registry.bind(name, 1, qh, ())),
                "ext_image_copy_capture_manager_v1" => state.capture_manager = Some(registry.bind(name, 1, qh, ())),
                "ext_foreign_toplevel_image_capture_source_manager_v1" =>
                    state.toplevel_source_manager = Some(registry.bind(name, 1, qh, ())),
                "ext_foreign_toplevel_list_v1" => state.toplevel_list = Some(registry.bind(name, 1, qh, ())),
                _ => {}
            }
        }
    }
}

delegate_noop!(ClientState: ignore WlCompositor);
delegate_noop!(ClientState: ignore WlShm);
delegate_noop!(ClientState: ignore WlShmPool);
delegate_noop!(ClientState: ignore WlBuffer);
delegate_noop!(ClientState: ignore WlSurface);
delegate_noop!(ClientState: ignore WlOutput);
delegate_noop!(ClientState: ignore WlSeat);
delegate_noop!(ClientState: ignore WlPointer);
delegate_noop!(ClientState: ignore XdgToplevel);
delegate_noop!(ClientState: ignore ExtSessionLockManagerV1);
delegate_noop!(ClientState: ignore WpSecurityContextManagerV1);
delegate_noop!(ClientState: ignore WpSecurityContextV1);
delegate_noop!(ClientState: ignore ExtOutputImageCaptureSourceManagerV1);
delegate_noop!(ClientState: ignore ExtForeignToplevelImageCaptureSourceManagerV1);

impl Dispatch<ExtForeignToplevelListV1, ()> for ClientState {
    fn event(
        _: &mut Self,
        _: &ExtForeignToplevelListV1,
        _: ext_foreign_toplevel_list_v1::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
    }

    wayland_client::event_created_child!(ClientState, ExtForeignToplevelListV1, [
        ext_foreign_toplevel_list_v1::EVT_TOPLEVEL_OPCODE => (ExtForeignToplevelHandleV1, ()),
    ]);
}

impl Dispatch<ExtForeignToplevelHandleV1, ()> for ClientState {
    fn event(
        state: &mut Self,
        handle: &ExtForeignToplevelHandleV1,
        event: ext_foreign_toplevel_handle_v1::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        let position = match state.toplevels.iter().position(|(known, _)| known == handle) {
            Some(position) => position,
            None => {
                state.toplevels.push((handle.clone(), None));
                state.toplevels.len() - 1
            }
        };
        match event {
            ext_foreign_toplevel_handle_v1::Event::AppId { app_id } => state.toplevels[position].1 = Some(app_id),
            ext_foreign_toplevel_handle_v1::Event::Closed => {
                state.toplevels.remove(position);
            }
            _ => {}
        }
    }
}
delegate_noop!(ClientState: ignore ExtImageCaptureSourceV1);
delegate_noop!(ClientState: ignore ExtImageCopyCaptureManagerV1);
delegate_noop!(ClientState: ignore ExtImageCopyCaptureCursorSessionV1);

impl Dispatch<XdgWmBase, ()> for ClientState {
    fn event(_: &mut Self, wm: &XdgWmBase, event: xdg_wm_base::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        if let xdg_wm_base::Event::Ping { serial } = event {
            wm.pong(serial);
        }
    }
}

impl Dispatch<XdgSurface, ()> for ClientState {
    fn event(state: &mut Self, xdg: &XdgSurface, event: xdg_surface::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        if let xdg_surface::Event::Configure { serial } = event {
            xdg.ack_configure(serial);
            state.xdg_configured = true;
        }
    }
}

impl Dispatch<ExtSessionLockV1, ()> for ClientState {
    fn event(state: &mut Self, _: &ExtSessionLockV1, event: ext_session_lock_v1::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        if matches!(event, ext_session_lock_v1::Event::Locked) {
            state.locked = true;
        }
    }
}

impl Dispatch<ExtImageCopyCaptureSessionV1, ()> for ClientState {
    fn event(
        state: &mut Self,
        _: &ExtImageCopyCaptureSessionV1,
        event: session_v1::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        let session = &mut state.session;
        match event {
            session_v1::Event::BufferSize { width, height } => session.buffer_size = Some((width, height)),
            session_v1::Event::ShmFormat { format: WEnum::Value(format) } => session.shm_formats.push(format),
            session_v1::Event::DmabufDevice { device } => session.dmabuf_device = Some(device),
            session_v1::Event::DmabufFormat { format, .. } => session.dmabuf_formats.push(format),
            session_v1::Event::Done => session.done += 1,
            session_v1::Event::Stopped => session.stopped = true,
            _ => {}
        }
    }
}

impl Dispatch<ExtImageCopyCaptureFrameV1, ()> for ClientState {
    fn event(
        state: &mut Self,
        _: &ExtImageCopyCaptureFrameV1,
        event: frame_v1::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        let session = &mut state.session;
        match event {
            frame_v1::Event::Transform { transform: WEnum::Value(transform) } => session.transform = Some(transform),
            frame_v1::Event::Damage { x, y, width, height } => session.damage.push((x, y, width, height)),
            frame_v1::Event::PresentationTime { .. } => session.presented = true,
            frame_v1::Event::Ready => {
                assert!(session.transform.is_some() && session.presented, "transform and time precede ready");
                session.ready = true;
            }
            frame_v1::Event::Failed { reason } => session.failed = Some(reason),
            _ => {}
        }
    }
}

/// An SHM buffer of `stride`-byte rows filled with one little-endian BGRA colour.
fn shm_buffer(
    dir: &Path,
    name: &str,
    state: &ClientState,
    qh: &QueueHandle<ClientState>,
    (width, height, stride): (i32, i32, i32),
    format: wl_shm::Format,
    bgra: [u8; 4],
) -> (File, WlBuffer) {
    let size = (stride * height) as usize;
    let mut file = fs::OpenOptions::new().read(true).write(true).create(true).truncate(true)
        .open(dir.join(name)).unwrap();
    let mut data = Vec::with_capacity(size);
    for _ in 0..height {
        for _ in 0..width {
            data.extend_from_slice(&bgra);
        }
        data.resize(data.len() + (stride - width * 4) as usize, 0xee);
    }
    file.write_all(&data).unwrap();
    let pool = state.shm.as_ref().unwrap().create_pool(file.as_fd(), size as i32, qh, ());
    let buffer = pool.create_buffer(0, width, height, stride, format, qh, ());
    pool.destroy();
    (file, buffer)
}

fn read_all(file: &mut File) -> Vec<u8> {
    let mut bytes = Vec::new();
    file.seek(SeekFrom::Start(0)).unwrap();
    file.read_to_end(&mut bytes).unwrap();
    bytes
}

/// Map a 160x120 window of one colour; the compositor places it. `name`
/// keeps each window's SHM file apart.
fn map_window(
    comp: &Compositor,
    queue: &mut EventQueue<ClientState>,
    state: &mut ClientState,
    name: &str,
    bgra: [u8; 4],
) -> (WlSurface, XdgToplevel, Vec<(File, WlBuffer)>) {
    let qh = queue.handle();
    let surface = state.compositor.as_ref().unwrap().create_surface(&qh, ());
    let xdg = state.wm_base.as_ref().unwrap().get_xdg_surface(&surface, &qh, ());
    let toplevel = xdg.get_toplevel(&qh, ());
    toplevel.set_title("CaptureBox".into());
    toplevel.set_app_id(name.into());
    state.xdg_configured = false;
    surface.commit();
    queue.roundtrip(state).unwrap();
    assert!(state.xdg_configured);
    let buffer = shm_buffer(&comp.runtime_dir, &format!("{name}.shm"), state, &qh, (160, 120, 640),
        wl_shm::Format::Argb8888, bgra);
    surface.attach(Some(&buffer.1), 0, 0);
    surface.damage_buffer(0, 0, 160, 120);
    surface.commit();
    queue.roundtrip(state).unwrap();
    (surface, toplevel, vec![buffer])
}

fn output_session(queue: &mut EventQueue<ClientState>, state: &mut ClientState, options: manager_v1::Options)
    -> ExtImageCopyCaptureSessionV1
{
    let qh = queue.handle();
    let source = state.source_manager.as_ref().expect("output source manager advertised")
        .create_source(state.output.as_ref().unwrap(), &qh, ());
    let session = state.capture_manager.as_ref().expect("capture manager advertised")
        .create_session(&source, options, &qh, ());
    source.destroy();
    queue.roundtrip(state).unwrap();
    session
}

fn wait_for_frame(queue: &mut EventQueue<ClientState>, state: &mut ClientState) {
    let deadline = Instant::now() + TIMEOUT;
    while !state.session.ready && state.session.failed.is_none() && Instant::now() < deadline {
        queue.roundtrip(state).unwrap();
        thread::sleep(Duration::from_millis(20));
    }
}

fn assert_stays_pending(queue: &mut EventQueue<ClientState>, state: &mut ClientState, why: &str) {
    for _ in 0..10 {
        queue.roundtrip(state).unwrap();
        thread::sleep(Duration::from_millis(20));
    }
    assert!(!state.session.ready && state.session.failed.is_none(), "{why}");
}

fn capture(session: &ExtImageCopyCaptureSessionV1, buffer: &WlBuffer, qh: &QueueHandle<ClientState>)
    -> ExtImageCopyCaptureFrameV1
{
    let frame = session.create_frame(qh, ());
    frame.attach_buffer(buffer);
    frame.damage_buffer(0, 0, 1, 1);
    frame.capture();
    frame
}

#[test]
fn output_session_copies_pixels_then_waits_for_damage() {
    let comp = Compositor::start(&["--size", "320x240"]);
    let (mut queue, mut state) = comp.connect();
    let qh = queue.handle();
    let (surface, _toplevel, mut buffers) = map_window(&comp, &mut queue, &mut state, "capture.box", [0, 0, 255, 255]);

    let session = output_session(&mut queue, &mut state, manager_v1::Options::empty());
    assert_eq!(state.session.buffer_size, Some((320, 240)));
    assert_eq!(state.session.shm_formats, vec![wl_shm::Format::Argb8888, wl_shm::Format::Xrgb8888]);
    assert!(state.session.dmabuf_device.is_none() && state.session.dmabuf_formats.is_empty(),
        "the pixman renderer cannot blit into dmabufs, so only SHM is offered");
    assert_eq!(state.session.done, 1);
    assert!(!state.session.stopped);

    // Padded rows are allowed; the padding is left alone.
    let stride = 320 * 4 + 64;
    let (mut file, buffer) = shm_buffer(&comp.runtime_dir, "capture.shm", &state, &qh, (320, 240, stride),
        wl_shm::Format::Xrgb8888, [0, 0, 0, 0]);
    let first = capture(&session, &buffer, &qh);
    wait_for_frame(&mut queue, &mut state);
    assert!(state.session.ready, "the first frame completes at once: {:?}", state.session.failed);
    assert_eq!(state.session.transform, Some(wl_output::Transform::Normal));
    assert_eq!(state.session.damage, vec![(0, 0, 320, 240)], "the first frame is fully damaged");
    let bytes = read_all(&mut file);
    let center = (120 * stride + 160 * 4) as usize;
    assert_eq!(&bytes[center..center + 4], &[0, 0, 255, 255]);
    assert!(bytes[320 * 4..stride as usize].iter().all(|byte| *byte == 0xee), "row padding is untouched");
    first.destroy();

    // Nothing changed: the next frame waits.
    state.session.reset_frame();
    let second = capture(&session, &buffer, &qh);
    assert_stays_pending(&mut queue, &mut state, "a frame waits while the output is unchanged");

    // Repainting the window completes it with damage over the window only.
    let blue = shm_buffer(&comp.runtime_dir, "blue.shm", &state, &qh, (160, 120, 640),
        wl_shm::Format::Argb8888, [255, 0, 0, 255]);
    surface.attach(Some(&blue.1), 0, 0);
    surface.damage_buffer(0, 0, 160, 120);
    surface.commit();
    buffers.push(blue);
    wait_for_frame(&mut queue, &mut state);
    assert!(state.session.ready, "a repaint completes the waiting frame: {:?}", state.session.failed);
    assert!(!state.session.damage.is_empty());
    assert!(state.session.damage.iter().any(|&(x, y, w, h)| (x..x + w).contains(&160) && (y..y + h).contains(&120)),
        "damage {:?} must cover the repainted window", state.session.damage);
    assert_eq!(&read_all(&mut file)[center..center + 4], &[255, 0, 0, 255]);
    second.destroy();
}

#[test]
fn frames_reject_mismatched_buffers_and_wait_out_a_lock() {
    let comp = Compositor::start(&["--size", "320x240"]);
    let (mut queue, mut state) = comp.connect();
    let qh = queue.handle();
    let _window = map_window(&comp, &mut queue, &mut state, "capture.box", [0, 0, 255, 255]);
    let session = output_session(&mut queue, &mut state, manager_v1::Options::PaintCursors);
    assert_eq!(state.session.buffer_size, Some((320, 240)));

    for (name, size) in [("small.shm", (160, 120, 640)), ("tall.shm", (320, 241, 1280))] {
        let (_file, buffer) = shm_buffer(&comp.runtime_dir, name, &state, &qh, size,
            wl_shm::Format::Argb8888, [0, 0, 0, 0]);
        state.session.reset_frame();
        let frame = capture(&session, &buffer, &qh);
        wait_for_frame(&mut queue, &mut state);
        assert_eq!(state.session.failed, Some(WEnum::Value(frame_v1::FailureReason::BufferConstraints)), "{name}");
        frame.destroy();
    }

    // A frame asked for while locked waits, sees no locked pixels, and
    // completes with the desktop after unlock.
    let lock = state.lock_manager.as_ref().unwrap().lock(&qh, ());
    let deadline = Instant::now() + TIMEOUT;
    while !state.locked && Instant::now() < deadline {
        queue.roundtrip(&mut state).unwrap();
        thread::sleep(Duration::from_millis(20));
    }
    assert!(state.locked);
    let (mut file, buffer) = shm_buffer(&comp.runtime_dir, "locked.shm", &state, &qh, (320, 240, 1280),
        wl_shm::Format::Argb8888, [17, 19, 23, 29]);
    state.session.reset_frame();
    let frame = capture(&session, &buffer, &qh);
    assert_stays_pending(&mut queue, &mut state, "nothing is captured while locked");
    assert!(read_all(&mut file).chunks_exact(4).all(|pixel| pixel == [17, 19, 23, 29]), "the buffer is untouched");
    lock.unlock_and_destroy();
    wait_for_frame(&mut queue, &mut state);
    assert!(state.session.ready, "the frame completes after unlock: {:?}", state.session.failed);
    let center = (120 * 320 + 160) * 4;
    assert_eq!(&read_all(&mut file)[center..center + 4], &[0, 0, 255, 255]);
    frame.destroy();
    assert!(!state.session.stopped);
}

#[test]
fn toplevel_session_captures_only_its_window_and_stops_when_it_closes() {
    let comp = Compositor::start(&["--size", "320x240"]);
    let (mut queue, mut state) = comp.connect();
    let qh = queue.handle();
    assert!(state.toplevel_list.is_some(), "the toplevel list is advertised");
    let (surface, toplevel, mut buffers) = map_window(&comp, &mut queue, &mut state, "capture.red", [0, 0, 255, 255]);
    queue.roundtrip(&mut state).unwrap();
    let handle = state.toplevels.iter()
        .find(|(_, app_id)| app_id.as_deref() == Some("capture.red"))
        .map(|(handle, _)| handle.clone())
        .expect("the window has a toplevel handle");

    let source = state.toplevel_source_manager.as_ref().expect("toplevel source manager advertised")
        .create_source(&handle, &qh, ());
    let session = state.capture_manager.as_ref().unwrap()
        .create_session(&source, manager_v1::Options::PaintCursors, &qh, ());
    source.destroy();
    queue.roundtrip(&mut state).unwrap();
    assert_eq!(state.session.buffer_size, Some((160, 120)), "the buffer is the window geometry, not the output");
    assert_eq!(state.session.done, 1);
    assert!(!state.session.stopped);

    let (mut file, buffer) = shm_buffer(&comp.runtime_dir, "window-capture.shm", &state, &qh, (160, 120, 640),
        wl_shm::Format::Argb8888, [0, 0, 0, 0]);
    let first = capture(&session, &buffer, &qh);
    wait_for_frame(&mut queue, &mut state);
    assert!(state.session.ready, "the first window frame completes at once: {:?}", state.session.failed);
    assert_eq!(state.session.transform, Some(wl_output::Transform::Normal));
    assert_eq!(state.session.damage, vec![(0, 0, 160, 120)]);
    assert!(read_all(&mut file).chunks_exact(4).all(|pixel| pixel == [0, 0, 255, 255]),
        "every pixel is the window's own, with no wallpaper, decoration or cursor");
    first.destroy();

    // Another window, even one stacked on top, neither shows up in the
    // capture nor wakes it.
    state.session.reset_frame();
    let second = capture(&session, &buffer, &qh);
    let _cover = map_window(&comp, &mut queue, &mut state, "capture.green", [0, 255, 0, 255]);
    assert_stays_pending(&mut queue, &mut state, "other windows do not damage a window capture");

    // The window's own repaint completes the frame.
    let blue = shm_buffer(&comp.runtime_dir, "red-to-blue.shm", &state, &qh, (160, 120, 640),
        wl_shm::Format::Argb8888, [255, 0, 0, 255]);
    surface.attach(Some(&blue.1), 0, 0);
    surface.damage_buffer(0, 0, 160, 120);
    surface.commit();
    buffers.push(blue);
    wait_for_frame(&mut queue, &mut state);
    assert!(state.session.ready, "the window's repaint completes the frame: {:?}", state.session.failed);
    assert!(read_all(&mut file).chunks_exact(4).all(|pixel| pixel == [255, 0, 0, 255]));
    second.destroy();

    // Closing the window stops the session and fails a waiting frame.
    state.session.reset_frame();
    let _third = capture(&session, &buffer, &qh);
    queue.roundtrip(&mut state).unwrap();
    toplevel.destroy();
    surface.destroy();
    let deadline = Instant::now() + TIMEOUT;
    while !state.session.stopped && Instant::now() < deadline {
        queue.roundtrip(&mut state).unwrap();
        thread::sleep(Duration::from_millis(20));
    }
    assert!(state.session.stopped, "closing the window stops the session");
    assert_eq!(state.session.failed, Some(WEnum::Value(frame_v1::FailureReason::Stopped)));

    // A source made from a closed handle stops its session at once.
    state.session = SessionRecord::default();
    let source = state.toplevel_source_manager.as_ref().unwrap().create_source(&handle, &qh, ());
    let _stopped = state.capture_manager.as_ref().unwrap()
        .create_session(&source, manager_v1::Options::empty(), &qh, ());
    queue.roundtrip(&mut state).unwrap();
    assert!(state.session.stopped && state.session.done == 0, "a closed window cannot be captured");
}

#[test]
fn a_second_frame_before_destroying_the_first_is_a_protocol_error() {
    let comp = Compositor::start(&["--size", "320x240"]);
    let (mut queue, mut state) = comp.connect();
    let qh = queue.handle();
    let session = output_session(&mut queue, &mut state, manager_v1::Options::empty());
    let _first = session.create_frame(&qh, ());
    let _second = session.create_frame(&qh, ());
    assert!(queue.roundtrip(&mut state).is_err(), "duplicate_frame must end the connection");
}

#[test]
fn cursor_sessions_stop_and_sandboxed_clients_see_no_capture_globals() {
    let comp = Compositor::start(&["--size", "320x240"]);
    let (mut queue, mut state) = comp.connect();
    let qh = queue.handle();
    let pointer = state.seat.as_ref().unwrap().get_pointer(&qh, ());
    let source = state.source_manager.as_ref().unwrap().create_source(state.output.as_ref().unwrap(), &qh, ());
    let cursor = state.capture_manager.as_ref().unwrap().create_pointer_cursor_session(&source, &pointer, &qh, ());
    let _session = cursor.get_capture_session(&qh, ());
    queue.roundtrip(&mut state).unwrap();
    assert!(state.session.stopped, "cursor images are not offered");
    assert_eq!(state.session.done, 0);

    let address = comp.runtime_dir.join("sandbox-wayland");
    let listener = UnixListener::bind(&address).unwrap();
    let (close_fd, _keep) = UnixStream::pair().unwrap();
    let manager = state.security_context_manager.as_ref().expect("security context manager");
    let context = manager.create_listener(listener.as_fd(), close_fd.as_fd(), &qh, ());
    context.set_sandbox_engine("org.marshmallow.TestSandbox".into());
    context.commit();
    queue.roundtrip(&mut state).unwrap();
    let (_sandbox_queue, sandbox) = comp.connect_at(&address);
    assert!(sandbox.output.is_some(), "the sandboxed connection works");
    assert!(sandbox.source_manager.is_none() && sandbox.toplevel_source_manager.is_none()
        && sandbox.capture_manager.is_none(), "sandboxed clients must not see capture globals");
}
