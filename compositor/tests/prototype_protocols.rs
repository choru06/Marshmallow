// SPDX-License-Identifier: GPL-3.0-or-later
//! Black-box protocol tests for stage 1-5 prototypes:
//! - wlr-screencopy-unstable-v1 (real SHM pixel readback + lock rejection)
//! - wlr-foreign-toplevel-management-v1 (window metadata + minimize/maximize/close control)
//! - --transform 90 output transform propagation

#![allow(clippy::expect_used, clippy::unwrap_used)]

use std::{
    fs::{self, File},
    io::{Read as _, Seek as _, SeekFrom, Write as _},
    os::{
        fd::AsFd,
        unix::{fs::PermissionsExt, net::UnixStream},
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
        wl_registry::{self, WlRegistry},
        wl_seat::WlSeat,
        wl_shm::{self, WlShm},
        wl_shm_pool::WlShmPool,
        wl_surface::WlSurface,
    },
    Connection, Dispatch, EventQueue, QueueHandle, WEnum,
};
use wayland_protocols::{
    ext::session_lock::v1::client::{
        ext_session_lock_manager_v1::ExtSessionLockManagerV1,
        ext_session_lock_v1::{self, ExtSessionLockV1},
    },
    xdg::shell::client::{
        xdg_surface::{self, XdgSurface},
        xdg_toplevel::{self, XdgToplevel},
        xdg_wm_base::{self, XdgWmBase},
    },
};
use wayland_protocols_wlr::{
    foreign_toplevel::v1::client::{
        zwlr_foreign_toplevel_handle_v1::{self as ft_handle, ZwlrForeignToplevelHandleV1},
        zwlr_foreign_toplevel_manager_v1::{self as ft_manager, ZwlrForeignToplevelManagerV1},
    },
    gamma_control::v1::client::{
        zwlr_gamma_control_manager_v1::ZwlrGammaControlManagerV1,
        zwlr_gamma_control_v1::{self as gc, ZwlrGammaControlV1},
    },
    output_management::v1::client::{
        zwlr_output_configuration_head_v1::ZwlrOutputConfigurationHeadV1,
        zwlr_output_configuration_v1::{self as om_cfg, ZwlrOutputConfigurationV1},
        zwlr_output_head_v1::{self as om_head, ZwlrOutputHeadV1},
        zwlr_output_manager_v1::{self as om_mgr, ZwlrOutputManagerV1},
        zwlr_output_mode_v1::{self as om_mode, ZwlrOutputModeV1},
    },
    output_power_management::v1::client::{
        zwlr_output_power_manager_v1::ZwlrOutputPowerManagerV1,
        zwlr_output_power_v1::{self as op, ZwlrOutputPowerV1},
    },
    screencopy::v1::client::{
        zwlr_screencopy_frame_v1::{self as sc_frame, ZwlrScreencopyFrameV1},
        zwlr_screencopy_manager_v1::ZwlrScreencopyManagerV1,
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
        Self::start_with_config(extra_args, "window_animation_ms = 0\n")
    }

    fn start_with_config(extra_args: &[&str], config_toml: &str) -> Self {
        let id = NEXT_ID.fetch_add(1, Ordering::Relaxed);
        let runtime_dir = std::env::temp_dir().join(format!("mm-proto-{}-{id}", std::process::id()));
        let _ = fs::remove_dir_all(&runtime_dir);
        fs::create_dir_all(&runtime_dir).unwrap();
        fs::set_permissions(&runtime_dir, fs::Permissions::from_mode(0o700)).unwrap();
        let socket_name = "wayland-proto";
        let socket = runtime_dir.join(socket_name);
        let ipc_socket = runtime_dir.join(format!("marshmallow-compositor-{socket_name}.sock"));
        let cfg_dir = runtime_dir.join("marshmallow");
        fs::create_dir_all(&cfg_dir).unwrap();
        fs::write(cfg_dir.join("compositor.toml"), config_toml).unwrap();

        let mut cmd = Command::new(env!("CARGO_BIN_EXE_marshmallow-compositor"));
        cmd.args(["--backend", "headless", "--no-autostart", "--socket", socket_name])
            .args(extra_args)
            .env("XDG_RUNTIME_DIR", &runtime_dir)
            .env("XDG_CONFIG_HOME", &runtime_dir)
            .env_remove("WAYLAND_DISPLAY")
            .env_remove("WAYLAND_SOCKET")
            .env_remove("DISPLAY")
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null());
        let mut child = cmd.spawn().expect("spawn compositor");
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
        let stream = UnixStream::connect(&self.socket).expect("connect wayland socket");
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

#[derive(Default)]
struct ToplevelRecord {
    handle: Option<ZwlrForeignToplevelHandleV1>,
    title: String,
    app_id: String,
    maximized: bool,
    minimized: bool,
    activated: bool,
    fullscreen: bool,
    outputs: Vec<WlOutput>,
    done: bool,
    closed: bool,
}

#[derive(Default)]
struct ScreencopyResult {
    buffer_info: Option<(wl_shm::Format, u32, u32, u32)>,
    buffer_events: usize,
    buffer_done: bool,
    ready: bool,
    failed: bool,
}

#[derive(Default)]
struct OutputHeadRecord {
    head: Option<ZwlrOutputHeadV1>,
    name: String,
    scale: f64,
    transform: Option<wl_output::Transform>,
    modes: Vec<ZwlrOutputModeV1>,
}

#[derive(Default)]
struct ClientState {
    compositor: Option<WlCompositor>,
    shm: Option<WlShm>,
    wm_base: Option<XdgWmBase>,
    output: Option<WlOutput>,
    seat: Option<WlSeat>,
    lock_manager: Option<ExtSessionLockManagerV1>,
    screencopy_manager: Option<ZwlrScreencopyManagerV1>,
    foreign_manager: Option<ZwlrForeignToplevelManagerV1>,
    output_manager: Option<ZwlrOutputManagerV1>,
    output_power_manager: Option<ZwlrOutputPowerManagerV1>,
    gamma_manager: Option<ZwlrGammaControlManagerV1>,
    output_transform: Option<wl_output::Transform>,
    output_scale: Option<i32>,
    output_heads: Vec<OutputHeadRecord>,
    output_manager_serial: Option<u32>,
    output_config_result: Option<&'static str>,
    power_modes: Vec<op::Mode>,
    power_failed: bool,
    gamma_size: Option<u32>,
    gamma_failed: bool,
    xdg_configured: bool,
    xdg_configure_size: Option<(i32, i32)>,
    xdg_closed: bool,
    xdg_maximized: bool,
    locked: bool,
    toplevels: Vec<ToplevelRecord>,
    screencopy: ScreencopyResult,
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
                "wl_output" if state.output.is_none() => {
                    state.output = Some(registry.bind(name, version.min(4), qh, ()));
                }
                "wl_seat" if state.seat.is_none() => {
                    state.seat = Some(registry.bind(name, version.min(7), qh, ()));
                }
                "ext_session_lock_manager_v1" => {
                    state.lock_manager = Some(registry.bind(name, 1, qh, ()));
                }
                "zwlr_screencopy_manager_v1" => {
                    state.screencopy_manager = Some(registry.bind(name, version.min(3), qh, ()));
                }
                "zwlr_foreign_toplevel_manager_v1" => {
                    state.foreign_manager = Some(registry.bind(name, version.min(3), qh, ()));
                }
                "zwlr_output_manager_v1" => {
                    state.output_manager = Some(registry.bind(name, version.min(4), qh, ()));
                }
                "zwlr_output_power_manager_v1" => {
                    state.output_power_manager = Some(registry.bind(name, 1, qh, ()));
                }
                "zwlr_gamma_control_manager_v1" => {
                    state.gamma_manager = Some(registry.bind(name, 1, qh, ()));
                }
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
delegate_noop!(ClientState: ignore WlSeat);
delegate_noop!(ClientState: ignore ExtSessionLockManagerV1);
delegate_noop!(ClientState: ignore ZwlrScreencopyManagerV1);
delegate_noop!(ClientState: ignore ZwlrOutputPowerManagerV1);
delegate_noop!(ClientState: ignore ZwlrGammaControlManagerV1);
delegate_noop!(ClientState: ignore ZwlrOutputConfigurationHeadV1);

impl Dispatch<WlOutput, ()> for ClientState {
    fn event(
        state: &mut Self,
        _: &WlOutput,
        event: wl_output::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        match event {
            wl_output::Event::Geometry { transform: WEnum::Value(transform), .. } => {
                state.output_transform = Some(transform);
            }
            wl_output::Event::Scale { factor } => {
                state.output_scale = Some(factor);
            }
            _ => {}
        }
    }
}

impl Dispatch<ZwlrOutputManagerV1, ()> for ClientState {
    fn event(
        state: &mut Self,
        _: &ZwlrOutputManagerV1,
        event: om_mgr::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        match event {
            om_mgr::Event::Head { head } => {
                state.output_heads.push(OutputHeadRecord {
                    head: Some(head),
                    ..OutputHeadRecord::default()
                });
            }
            om_mgr::Event::Done { serial } => {
                state.output_manager_serial = Some(serial);
            }
            _ => {}
        }
    }

    wayland_client::event_created_child!(ClientState, ZwlrOutputManagerV1, [
        om_mgr::EVT_HEAD_OPCODE => (ZwlrOutputHeadV1, ()),
    ]);
}

impl Dispatch<ZwlrOutputHeadV1, ()> for ClientState {
    fn event(
        state: &mut Self,
        head: &ZwlrOutputHeadV1,
        event: om_head::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        let Some(rec) = state.output_heads.iter_mut().find(|r| r.head.as_ref() == Some(head)) else {
            return;
        };
        match event {
            om_head::Event::Name { name } => rec.name = name,
            om_head::Event::Scale { scale } => rec.scale = scale,
            om_head::Event::Transform { transform: WEnum::Value(t) } => rec.transform = Some(t),
            om_head::Event::Mode { mode } => rec.modes.push(mode),
            _ => {}
        }
    }

    wayland_client::event_created_child!(ClientState, ZwlrOutputHeadV1, [
        om_head::EVT_MODE_OPCODE => (ZwlrOutputModeV1, ()),
    ]);
}

impl Dispatch<ZwlrOutputModeV1, ()> for ClientState {
    fn event(
        _: &mut Self,
        _: &ZwlrOutputModeV1,
        _: om_mode::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
    }
}

impl Dispatch<ZwlrOutputConfigurationV1, ()> for ClientState {
    fn event(
        state: &mut Self,
        _: &ZwlrOutputConfigurationV1,
        event: om_cfg::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        match event {
            om_cfg::Event::Succeeded => state.output_config_result = Some("succeeded"),
            om_cfg::Event::Failed => state.output_config_result = Some("failed"),
            om_cfg::Event::Cancelled => state.output_config_result = Some("cancelled"),
            _ => {}
        }
    }
}

impl Dispatch<ZwlrOutputPowerV1, ()> for ClientState {
    fn event(
        state: &mut Self,
        _: &ZwlrOutputPowerV1,
        event: op::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        match event {
            op::Event::Mode { mode: WEnum::Value(mode) } => state.power_modes.push(mode),
            op::Event::Failed => state.power_failed = true,
            _ => {}
        }
    }
}

impl Dispatch<ZwlrGammaControlV1, ()> for ClientState {
    fn event(
        state: &mut Self,
        _: &ZwlrGammaControlV1,
        event: gc::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        match event {
            gc::Event::GammaSize { size } => state.gamma_size = Some(size),
            gc::Event::Failed => state.gamma_failed = true,
            _ => {}
        }
    }
}

impl Dispatch<XdgWmBase, ()> for ClientState {
    fn event(
        _: &mut Self,
        wm: &XdgWmBase,
        event: xdg_wm_base::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        if let xdg_wm_base::Event::Ping { serial } = event {
            wm.pong(serial);
        }
    }
}

impl Dispatch<XdgSurface, ()> for ClientState {
    fn event(
        state: &mut Self,
        xdg: &XdgSurface,
        event: xdg_surface::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        if let xdg_surface::Event::Configure { serial } = event {
            xdg.ack_configure(serial);
            state.xdg_configured = true;
        }
    }
}

impl Dispatch<XdgToplevel, ()> for ClientState {
    fn event(
        state: &mut Self,
        _: &XdgToplevel,
        event: xdg_toplevel::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        match event {
            xdg_toplevel::Event::Configure { width, height, states } => {
                if width > 0 && height > 0 {
                    state.xdg_configure_size = Some((width, height));
                }
                state.xdg_maximized = states
                    .chunks_exact(4)
                    .any(|b| u32::from_ne_bytes(b.try_into().unwrap()) == xdg_toplevel::State::Maximized as u32);
            }
            xdg_toplevel::Event::Close => state.xdg_closed = true,
            _ => {}
        }
    }
}

impl Dispatch<ExtSessionLockV1, ()> for ClientState {
    fn event(
        state: &mut Self,
        _: &ExtSessionLockV1,
        event: ext_session_lock_v1::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        if matches!(event, ext_session_lock_v1::Event::Locked) {
            state.locked = true;
        }
    }
}

impl Dispatch<ZwlrScreencopyFrameV1, ()> for ClientState {
    fn event(
        state: &mut Self,
        _: &ZwlrScreencopyFrameV1,
        event: sc_frame::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        match event {
            sc_frame::Event::Buffer { format: WEnum::Value(format), width, height, stride } => {
                state.screencopy.buffer_events += 1;
                if state.screencopy.buffer_info.is_none() {
                    state.screencopy.buffer_info = Some((format, width, height, stride));
                }
            }
            sc_frame::Event::BufferDone => state.screencopy.buffer_done = true,
            sc_frame::Event::Ready { .. } => state.screencopy.ready = true,
            sc_frame::Event::Failed => state.screencopy.failed = true,
            _ => {}
        }
    }
}

impl Dispatch<ZwlrForeignToplevelManagerV1, ()> for ClientState {
    fn event(
        state: &mut Self,
        _: &ZwlrForeignToplevelManagerV1,
        event: ft_manager::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        if let ft_manager::Event::Toplevel { toplevel } = event {
            state.toplevels.push(ToplevelRecord {
                handle: Some(toplevel),
                ..Default::default()
            });
        }
    }
    wayland_client::event_created_child!(
        ClientState,
        ZwlrForeignToplevelManagerV1,
        [0 => (ZwlrForeignToplevelHandleV1, ())]
    );
}

impl Dispatch<ZwlrForeignToplevelHandleV1, ()> for ClientState {
    fn event(
        state: &mut Self,
        proxy: &ZwlrForeignToplevelHandleV1,
        event: ft_handle::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        let Some(entry) = state.toplevels.iter_mut().find(|e| e.handle.as_ref() == Some(proxy)) else {
            return;
        };
        match event {
            ft_handle::Event::Title { title } => entry.title = title,
            ft_handle::Event::AppId { app_id } => entry.app_id = app_id,
            ft_handle::Event::State { state } => {
                entry.maximized = false;
                entry.minimized = false;
                entry.activated = false;
                entry.fullscreen = false;
                for bytes in state.chunks_exact(4) {
                    match u32::from_ne_bytes(bytes.try_into().unwrap()) {
                        0 => entry.maximized = true,
                        1 => entry.minimized = true,
                        2 => entry.activated = true,
                        3 => entry.fullscreen = true,
                        _ => {}
                    }
                }
            }
            ft_handle::Event::OutputEnter { output } => {
                assert!(!entry.outputs.contains(&output), "duplicate output_enter");
                entry.outputs.push(output);
            }
            ft_handle::Event::OutputLeave { output } => {
                assert!(entry.outputs.contains(&output), "output_leave without enter");
                entry.outputs.retain(|previous| previous != &output);
            }
            ft_handle::Event::Done => entry.done = true,
            ft_handle::Event::Closed => entry.closed = true,
            _ => {}
        }
    }
}

fn create_shm_buffer(
    dir: &Path,
    name: &str,
    shm: &WlShm,
    qh: &QueueHandle<ClientState>,
    width: i32,
    height: i32,
    format: wl_shm::Format,
    pixel_bgra: [u8; 4],
) -> (File, WlBuffer) {
    let stride = width * 4;
    let size = (stride * height) as usize;
    let path = dir.join(name);
    let mut file = fs::OpenOptions::new()
        .read(true)
        .write(true)
        .create(true)
        .truncate(true)
        .open(&path)
        .unwrap();
    let mut data = Vec::with_capacity(size);
    for _ in 0..(width * height) {
        data.extend_from_slice(&pixel_bgra);
    }
    file.write_all(&data).unwrap();
    let pool = shm.create_pool(file.as_fd(), size as i32, qh, ());
    let buffer = pool.create_buffer(0, width, height, stride, format, qh, ());
    pool.destroy();
    (file, buffer)
}

#[test]
fn screencopy_reads_real_window_pixels_and_blocks_while_locked() {
    let comp = Compositor::start(&["--size", "320x240"]);
    let (mut queue, mut state) = comp.connect();
    let qh = queue.handle();

    // Map a solid red window centered on the 320x240 output.
    let surface = state.compositor.as_ref().unwrap().create_surface(&qh, ());
    let xdg = state.wm_base.as_ref().unwrap().get_xdg_surface(&surface, &qh, ());
    let toplevel = xdg.get_toplevel(&qh, ());
    toplevel.set_title("RedBox".into());
    toplevel.set_app_id("red.box".into());
    surface.commit();
    queue.roundtrip(&mut state).unwrap();
    assert!(state.xdg_configured);

    // Little-endian ARGB8888 red = [B=0, G=0, R=255, A=255]
    let (_win_file, win_buf) = create_shm_buffer(
        &comp.runtime_dir,
        "win.shm",
        state.shm.as_ref().unwrap(),
        &qh,
        160,
        120,
        wl_shm::Format::Argb8888,
        [0, 0, 255, 255],
    );
    surface.attach(Some(&win_buf), 0, 0);
    surface.damage_buffer(0, 0, 160, 120);
    surface.commit();
    queue.roundtrip(&mut state).unwrap();

    // Capture full output via zwlr_screencopy_manager_v1.
    let sc_mgr = state.screencopy_manager.as_ref().expect("screencopy global advertised");
    let output = state.output.as_ref().unwrap();
    let frame = sc_mgr.capture_output(0, output, &qh, ());
    queue.roundtrip(&mut state).unwrap();
    assert!(state.screencopy.buffer_done, "v3 should emit buffer_done");
    assert_eq!(state.screencopy.buffer_events, 1, "one SHM format per frame");
    let (format, width, height, stride) = state.screencopy.buffer_info.expect("buffer event");
    assert_eq!((width, height, stride), (320, 240, 320 * 4));

    let (mut cap_file, cap_buf) = create_shm_buffer(
        &comp.runtime_dir,
        "cap.shm",
        state.shm.as_ref().unwrap(),
        &qh,
        width as i32,
        height as i32,
        format,
        [0, 0, 0, 0],
    );
    frame.copy(&cap_buf);
    queue.roundtrip(&mut state).unwrap();
    assert!(state.screencopy.ready, "screencopy should complete with ready");
    assert!(!state.screencopy.failed);

    // Center pixel (160, 120) must be red (BGRA = [0, 0, 255, 255]).
    let mut bytes = Vec::new();
    cap_file.seek(SeekFrom::Start(0)).unwrap();
    cap_file.read_to_end(&mut bytes).unwrap();
    let center = (120 * 320 + 160) * 4;
    assert_eq!(&bytes[center..center + 4], &[0, 0, 255, 255]);

    frame.destroy();
    state.screencopy = ScreencopyResult::default();
    let retired_frame = state.screencopy_manager.as_ref().unwrap()
        .capture_output(0, state.output.as_ref().unwrap(), &qh, ());
    queue.roundtrip(&mut state).unwrap();
    assert_eq!(state.screencopy.buffer_events, 1);
    let (mut retired_file, retired_buffer) = create_shm_buffer(
        &comp.runtime_dir, "retired.shm", state.shm.as_ref().unwrap(), &qh,
        width as i32, height as i32, format, [17, 19, 23, 29],
    );

    // Lock the session and confirm screencopy refuses capture while locked.
    let lock = state.lock_manager.as_ref().unwrap().lock(&qh, ());
    let deadline = Instant::now() + TIMEOUT;
    while !state.locked && Instant::now() < deadline {
        queue.roundtrip(&mut state).unwrap();
        thread::sleep(Duration::from_millis(20));
    }
    assert!(state.locked);

    state.screencopy = ScreencopyResult::default();
    let _locked_frame = state
        .screencopy_manager
        .as_ref()
        .unwrap()
        .capture_output(0, state.output.as_ref().unwrap(), &qh, ());
    queue.roundtrip(&mut state).unwrap();
    assert!(state.screencopy.failed, "screencopy must fail while session is locked");
    assert!(!state.screencopy.ready);
    _locked_frame.destroy();
    lock.unlock_and_destroy();
    queue.roundtrip(&mut state).unwrap();

    state.screencopy = ScreencopyResult::default();
    retired_frame.copy(&retired_buffer);
    queue.roundtrip(&mut state).unwrap();
    assert!(state.screencopy.failed, "a pre-lock frame cannot survive unlock");
    assert!(!state.screencopy.ready);
    let mut untouched = Vec::new();
    retired_file.seek(SeekFrom::Start(0)).unwrap();
    retired_file.read_to_end(&mut untouched).unwrap();
    assert_eq!(untouched.len(), (width * height * 4) as usize);
    assert!(untouched.chunks_exact(4).all(|pixel| pixel == [17, 19, 23, 29]));
    retired_frame.destroy();

    state.screencopy = ScreencopyResult::default();
    let fresh_frame = state.screencopy_manager.as_ref().unwrap()
        .capture_output(0, state.output.as_ref().unwrap(), &qh, ());
    queue.roundtrip(&mut state).unwrap();
    assert_eq!(state.screencopy.buffer_events, 1);
    fresh_frame.copy(&cap_buf);
    queue.roundtrip(&mut state).unwrap();
    assert!(state.screencopy.ready, "a fresh post-unlock capture works");
    assert!(!state.screencopy.failed);
    fresh_frame.destroy();
}

#[test]
fn wlr_foreign_toplevel_reports_and_controls_windows() {
    let comp = Compositor::start(&["--size", "640x480"]);
    let (mut queue, mut state) = comp.connect();
    let qh = queue.handle();
    assert!(state.foreign_manager.is_some(), "zwlr_foreign_toplevel_manager_v1 advertised");

    let surface = state.compositor.as_ref().unwrap().create_surface(&qh, ());
    let xdg = state.wm_base.as_ref().unwrap().get_xdg_surface(&surface, &qh, ());
    let toplevel = xdg.get_toplevel(&qh, ());
    toplevel.set_title("ControlTarget".into());
    toplevel.set_app_id("org.marshmallow.test".into());
    surface.commit();
    queue.roundtrip(&mut state).unwrap();

    let (_f, buf) = create_shm_buffer(
        &comp.runtime_dir,
        "ctrl.shm",
        state.shm.as_ref().unwrap(),
        &qh,
        200,
        150,
        wl_shm::Format::Argb8888,
        [255, 128, 64, 255],
    );
    surface.attach(Some(&buf), 0, 0);
    surface.commit();
    queue.roundtrip(&mut state).unwrap();
    queue.roundtrip(&mut state).unwrap();

    let rec = state.toplevels.iter().find(|t| t.title == "ControlTarget").expect("toplevel announced");
    assert_eq!(rec.app_id, "org.marshmallow.test");
    assert!(rec.done);
    assert!(rec.activated);
    assert!(!rec.minimized);
    assert_eq!(rec.outputs.as_slice(), &[state.output.clone().unwrap()]);
    let handle = rec.handle.clone().unwrap();

    // Maximize via wlr-foreign-toplevel.
    handle.set_maximized();
    queue.roundtrip(&mut state).unwrap();
    queue.roundtrip(&mut state).unwrap();
    assert!(state.xdg_maximized, "set_maximized should configure toplevel maximized");

    // Minimize and restore via wlr-foreign-toplevel.
    handle.set_minimized();
    queue.roundtrip(&mut state).unwrap();
    queue.roundtrip(&mut state).unwrap();
    let rec = state.toplevels.iter().find(|t| t.title == "ControlTarget").unwrap();
    assert!(rec.minimized);
    assert!(rec.outputs.is_empty());

    handle.unset_minimized();
    queue.roundtrip(&mut state).unwrap();
    queue.roundtrip(&mut state).unwrap();
    let rec = state.toplevels.iter().find(|t| t.title == "ControlTarget").unwrap();
    assert!(!rec.minimized);
    assert_eq!(rec.outputs.as_slice(), &[state.output.clone().unwrap()]);

    // Close via wlr-foreign-toplevel.
    handle.close();
    queue.roundtrip(&mut state).unwrap();
    assert!(state.xdg_closed, "close request should send xdg_toplevel.close");
}

#[test]
fn output_transform_cli_propagates_to_wl_output() {
    let comp = Compositor::start(&["--size", "640x480", "--transform", "90"]);
    let (_queue, state) = comp.connect();
    assert_eq!(state.output_transform, Some(wl_output::Transform::_90));
}

#[test]
fn wlr_output_management_applies_scale_and_transform() {
    let comp = Compositor::start(&["--size", "800x600"]);
    let (mut queue, mut state) = comp.connect();
    let qh = queue.handle();
    assert!(state.output_manager.is_some(), "zwlr_output_manager_v1 advertised");
    let serial = state.output_manager_serial.expect("initial done serial");
    assert_eq!(state.output_heads.len(), 1);
    let head = state.output_heads[0].head.clone().unwrap();

    // Stale serial must cancel without mutating output.
    let stale_cfg = state
        .output_manager
        .as_ref()
        .unwrap()
        .create_configuration(serial.wrapping_add(7), &qh, ());
    let stale_head = stale_cfg.enable_head(&head, &qh, ());
    stale_head.set_scale(2.0);
    stale_cfg.apply();
    queue.roundtrip(&mut state).unwrap();
    assert_eq!(state.output_config_result, Some("cancelled"));

    // Valid serial applies scale=2.0 and transform=90 live.
    state.output_config_result = None;
    let cfg = state
        .output_manager
        .as_ref()
        .unwrap()
        .create_configuration(serial, &qh, ());
    let cfg_head = cfg.enable_head(&head, &qh, ());
    cfg_head.set_scale(2.0);
    cfg_head.set_transform(wl_output::Transform::_90);
    cfg.apply();
    queue.roundtrip(&mut state).unwrap();
    queue.roundtrip(&mut state).unwrap();

    assert_eq!(state.output_config_result, Some("succeeded"));
    assert_ne!(state.output_manager_serial, Some(serial));
    assert_eq!(state.output_transform, Some(wl_output::Transform::_90));
    assert_eq!(state.output_scale, Some(2));
}

#[test]
fn wlr_output_power_global_is_not_advertised_without_hardware_dpms() {
    let comp = Compositor::start(&["--size", "640x480"]);
    let (_q1, s1) = comp.connect();

    assert!(
        s1.output_power_manager.is_none(),
        "zwlr_output_power_manager_v1 must not be advertised without hardware DPMS confirmation"
    );
}

#[test]
fn wlr_gamma_control_fails_honestly_on_unsupported_headless_backend() {
    let comp = Compositor::start(&["--size", "640x480"]);
    let (mut q1, mut s1) = comp.connect();
    let qh1 = q1.handle();

    let _g1 = s1
        .gamma_manager
        .as_ref()
        .expect("gamma_manager")
        .get_gamma_control(s1.output.as_ref().unwrap(), &qh1, ());
    q1.roundtrip(&mut s1).unwrap();
    assert!(
        s1.gamma_failed,
        "headless backend without DRM CRTC gamma must fail honestly"
    );
    assert_eq!(s1.gamma_size, None);
}

#[test]
fn output_config_applies_scale_and_transform_from_toml() {
    let comp = Compositor::start_with_config(
        &["--size", "640x480"],
        "window_animation_ms = 0\n[[output]]\nname = \"*\"\nscale = 2.0\ntransform = \"270\"\n",
    );
    let (_queue, state) = comp.connect();
    assert_eq!(state.output_scale, Some(2));
    assert_eq!(state.output_transform, Some(wl_output::Transform::_270));
}

#[test]
fn window_rule_configures_size_and_focus_ring_renders_pastel_border() {
    let cfg = concat!(
        "window_animation_ms = 0\n",
        "[appearance]\n",
        "focus_ring_width = 4\n",
        "focus_ring_gap = 0\n",
        "focus_ring_color = \"#F4B6C2\"\n",
        "[[window_rule]]\n",
        "app_id = \"org.marshmallow.ring\"\n",
        "size = [200, 120]\n",
        "center = true\n",
    );
    let comp = Compositor::start_with_config(&["--size", "640x480"], cfg);
    let (mut queue, mut state) = comp.connect();
    let qh = queue.handle();

    let surface = state.compositor.as_ref().unwrap().create_surface(&qh, ());
    let xdg = state.wm_base.as_ref().unwrap().get_xdg_surface(&surface, &qh, ());
    let toplevel = xdg.get_toplevel(&qh, ());
    toplevel.set_app_id("org.marshmallow.ring".into());
    toplevel.set_title("RingTest".into());
    surface.commit();
    queue.roundtrip(&mut state).unwrap();
    assert_eq!(state.xdg_configure_size, Some((200, 120)));

    // Attach solid pure-blue window (BGRA = [255, 0, 0, 255]).
    let (_win_file, win_buf) = create_shm_buffer(
        &comp.runtime_dir,
        "ring_win.shm",
        state.shm.as_ref().unwrap(),
        &qh,
        200,
        120,
        wl_shm::Format::Argb8888,
        [255, 0, 0, 255],
    );
    surface.attach(Some(&win_buf), 0, 0);
    surface.commit();
    queue.roundtrip(&mut state).unwrap();
    queue.roundtrip(&mut state).unwrap();

    // Capture full screen via zwlr_screencopy_manager_v1 and inspect pixels.
    let frame = state
        .screencopy_manager
        .as_ref()
        .unwrap()
        .capture_output(0, state.output.as_ref().unwrap(), &qh, ());
    queue.roundtrip(&mut state).unwrap();
    let (fmt, w, h, stride) = state.screencopy.buffer_info.expect("buffer info");
    assert_eq!((w, h), (640, 480));
    let (mut cap_file, cap_buf) = create_shm_buffer(
        &comp.runtime_dir,
        "ring_cap.shm",
        state.shm.as_ref().unwrap(),
        &qh,
        w as i32,
        h as i32,
        fmt,
        [0, 0, 0, 0],
    );
    frame.copy(&cap_buf);
    let deadline = Instant::now() + TIMEOUT;
    while !state.screencopy.ready && !state.screencopy.failed && Instant::now() < deadline {
        queue.roundtrip(&mut state).unwrap();
        thread::sleep(Duration::from_millis(20));
    }
    assert!(state.screencopy.ready, "screencopy frame ready");

    let mut data = vec![0u8; (stride * h) as usize];
    cap_file.seek(SeekFrom::Start(0)).unwrap();
    cap_file.read_exact(&mut data).unwrap();

    let pixel = |x: usize, y: usize| -> [u8; 4] {
        let off = y * stride as usize + x * 4;
        [data[off], data[off + 1], data[off + 2], data[off + 3]]
    };
    // Centered 200x120 inside 640x480 sits at x=220..420, y=180..300.
    // Interior pixel at (320, 240) must be blue (BGR = [255, 0, 0]).
    let center = pixel(320, 240);
    assert!(center[0] > 240 && center[1] < 15 && center[2] < 15, "center={center:?}");

    // Top focus-ring bar at (320, 178) must be Marshmallow pastel #F4B6C2 (B=194, G=182, R=244).
    let border = pixel(320, 178);
    assert!(
        border[2].abs_diff(0xF4) <= 3 && border[1].abs_diff(0xB6) <= 3 && border[0].abs_diff(0xC2) <= 3,
        "expected pastel focus ring #F4B6C2 (BGR=[194,182,244]), got {border:?}"
    );
}

#[test]
fn ipc_msg_queries_live_state_and_runs_actions() {
    let comp = Compositor::start(&["--size", "640x480"]);
    let (mut queue, mut state) = comp.connect();
    let qh = queue.handle();

    let surface = state.compositor.as_ref().unwrap().create_surface(&qh, ());
    let xdg_surface = state.wm_base.as_ref().unwrap().get_xdg_surface(&surface, &qh, ());
    let toplevel = xdg_surface.get_toplevel(&qh, ());
    toplevel.set_app_id("org.marshmallow.ipc".into());
    toplevel.set_title("IPC Test Window".into());
    surface.commit();
    queue.roundtrip(&mut state).unwrap();

    let (_win_file, win_buf) = create_shm_buffer(
        &comp.runtime_dir,
        "ipc_win.shm",
        state.shm.as_ref().unwrap(),
        &qh,
        160,
        100,
        wl_shm::Format::Argb8888,
        [200, 100, 50, 255],
    );
    surface.attach(Some(&win_buf), 0, 0);
    surface.commit();
    queue.roundtrip(&mut state).unwrap();

    let socket_name = comp.socket.file_name().expect("socket filename");
    let run_msg = |args: &[&str]| -> String {
        let out = Command::new(env!("CARGO_BIN_EXE_marshmallow-compositor"))
            .env("XDG_RUNTIME_DIR", &comp.runtime_dir)
            .env("WAYLAND_DISPLAY", socket_name)
            .arg("msg")
            .args(args)
            .output()
            .expect("run marshmallow-compositor msg");
        assert!(
            out.status.success(),
            "msg {args:?} failed: stderr={}",
            String::from_utf8_lossy(&out.stderr)
        );
        String::from_utf8(out.stdout).unwrap()
    };

    let status = run_msg(&["status"]);
    assert!(status.contains("\"ok\":true"), "status={status}");
    assert!(status.contains("\"workspace\":1"), "status={status}");
    assert!(status.contains("\"focused_app_id\":\"org.marshmallow.ipc\""), "status={status}");

    let outputs = run_msg(&["outputs"]);
    assert!(outputs.contains("\"width\":640") && outputs.contains("\"height\":480"), "outputs={outputs}");

    let windows = run_msg(&["windows"]);
    assert!(windows.contains("\"app_id\":\"org.marshmallow.ipc\""), "windows={windows}");
    assert!(windows.contains("\"title\":\"IPC Test Window\""), "windows={windows}");

    let switch = run_msg(&["action", "workspace-2"]);
    assert!(switch.contains("\"ok\":true"), "switch={switch}");

    let status_after = run_msg(&["status"]);
    assert!(status_after.contains("\"workspace\":2"), "status_after={status_after}");

    let workspaces = run_msg(&["workspaces"]);
    assert!(workspaces.contains("\"number\":2,\"active\":true"), "workspaces={workspaces}");

    let bad = run_msg(&["action", "no-such-action-xyz"]);
    assert!(bad.contains("\"ok\":false"), "bad={bad}");
}

#[test]
fn ipc_subscribe_streams_workspace_and_focus_events() {
    use std::io::{BufRead as _, BufReader};

    let comp = Compositor::start(&["--size", "640x480"]);
    let socket_name = comp.socket.file_name().expect("socket filename");
    let bin = env!("CARGO_BIN_EXE_marshmallow-compositor");

    let mut subscriber = Command::new(bin)
        .env("XDG_RUNTIME_DIR", &comp.runtime_dir)
        .env("WAYLAND_DISPLAY", socket_name)
        .args(["msg", "subscribe"])
        .stdout(Stdio::piped())
        .spawn()
        .expect("spawn msg subscribe");
    let (tx, rx) = std::sync::mpsc::channel::<String>();
    let stdout = subscriber.stdout.take().expect("subscriber stdout");
    thread::spawn(move || {
        for line in BufReader::new(stdout).lines().map_while(Result::ok) {
            if tx.send(line).is_err() {
                break;
            }
        }
    });
    let ack = rx.recv_timeout(Duration::from_secs(5)).expect("subscribe acknowledgement");
    assert!(ack.contains("\"subscribed\":true"), "ack={ack}");

    let switch = Command::new(bin)
        .env("XDG_RUNTIME_DIR", &comp.runtime_dir)
        .env("WAYLAND_DISPLAY", socket_name)
        .args(["msg", "action", "workspace-3"])
        .output()
        .expect("run msg action");
    assert!(switch.status.success());

    let deadline = Instant::now() + Duration::from_secs(5);
    let mut seen = Vec::new();
    let found = loop {
        let remaining = deadline.saturating_duration_since(Instant::now());
        match rx.recv_timeout(remaining) {
            Ok(line) if line == "{\"event\":\"workspace\",\"workspace\":3}" => break true,
            Ok(line) => seen.push(line),
            Err(_) => break false,
        }
    };
    let _ = subscriber.kill();
    let _ = subscriber.wait();
    assert!(found, "workspace event missing; saw {seen:?}");
}

#[test]
fn appearance_background_color_renders_custom_backdrop_pixels() {
    let comp = Compositor::start_with_config(
        &["--size", "320x240"],
        "[appearance]\nbackground_color = \"#224466\"\n",
    );
    let (mut queue, mut state) = comp.connect();
    let qh = queue.handle();

    let frame = state
        .screencopy_manager
        .as_ref()
        .unwrap()
        .capture_output(0, state.output.as_ref().unwrap(), &qh, ());
    queue.roundtrip(&mut state).unwrap();
    let (fmt, w, h, stride) = state.screencopy.buffer_info.expect("buffer info");
    let (mut cap_file, cap_buf) = create_shm_buffer(
        &comp.runtime_dir,
        "bg_cap.shm",
        state.shm.as_ref().unwrap(),
        &qh,
        w as i32,
        h as i32,
        fmt,
        [0, 0, 0, 0],
    );
    frame.copy(&cap_buf);
    let deadline = Instant::now() + TIMEOUT;
    while !state.screencopy.ready && !state.screencopy.failed && Instant::now() < deadline {
        queue.roundtrip(&mut state).unwrap();
        thread::sleep(Duration::from_millis(20));
    }
    assert!(state.screencopy.ready, "screencopy frame ready");

    let mut data = vec![0u8; (stride * h) as usize];
    cap_file.seek(SeekFrom::Start(0)).unwrap();
    cap_file.read_exact(&mut data).unwrap();
    let off = (120 * stride as usize) + (160 * 4);
    let bg = [data[off], data[off + 1], data[off + 2], data[off + 3]];
    // ARGB8888 little-endian bytes are [B, G, R, A] => #224466 is [0x66, 0x44, 0x22, 0xFF].
    assert!(
        bg[2].abs_diff(0x22) <= 2 && bg[1].abs_diff(0x44) <= 2 && bg[0].abs_diff(0x66) <= 2,
        "expected backdrop #224466 (BGR=[102,68,34]), got {bg:?}"
    );
}

#[test]
fn wallpaper_png_renders_real_pixels_and_hides_on_lock() {
    let png_path = std::env::temp_dir().join(format!("mm-wallpaper-{}-{}.png", std::process::id(), NEXT_ID.fetch_add(1, Ordering::Relaxed)));
    let mut encoder = png::Encoder::new(File::create(&png_path).unwrap(), 32, 32);
    encoder.set_color(png::ColorType::Rgba);
    encoder.set_depth(png::BitDepth::Eight);
    encoder.write_header().unwrap().write_image_data(&[0x10, 0xb9, 0x81, 0xff].repeat(32 * 32)).unwrap();
    let comp = Compositor::start_with_config(
        &["--size", "320x240"],
        &format!("[appearance]\nwallpaper = {0:?}\nbackground_color = \"#224466\"\n", png_path.to_str().unwrap()),
    );
    let (mut queue, mut state) = comp.connect();
    let qh = queue.handle();

    let frame = state
        .screencopy_manager
        .as_ref()
        .unwrap()
        .capture_output(0, state.output.as_ref().unwrap(), &qh, ());
    queue.roundtrip(&mut state).unwrap();
    let (fmt, w, h, stride) = state.screencopy.buffer_info.expect("buffer info");
    let (mut cap_file, cap_buf) = create_shm_buffer(
        &comp.runtime_dir,
        "bg_cap.shm",
        state.shm.as_ref().unwrap(),
        &qh,
        w as i32,
        h as i32,
        fmt,
        [0, 0, 0, 0],
    );
    frame.copy(&cap_buf);
    let deadline = Instant::now() + TIMEOUT;
    while !state.screencopy.ready && !state.screencopy.failed && Instant::now() < deadline {
        queue.roundtrip(&mut state).unwrap();
        thread::sleep(Duration::from_millis(20));
    }
    assert!(state.screencopy.ready, "screencopy frame ready");

    let mut data = vec![0u8; (stride * h) as usize];
    cap_file.seek(SeekFrom::Start(0)).unwrap();
    cap_file.read_exact(&mut data).unwrap();
    for y in 0..h as usize {
        let row = &data[y * stride as usize..y * stride as usize + w as usize * 4];
        assert!(row.chunks_exact(4).all(|pixel| pixel == [0x81, 0xb9, 0x10, 0xff]),
            "every captured pixel must match the emerald PNG, row {y}");
    }
    frame.destroy();
    let lock = state.lock_manager.as_ref().unwrap().lock(&qh, ());
    let deadline = Instant::now() + TIMEOUT;
    while !state.locked && Instant::now() < deadline {
        queue.roundtrip(&mut state).unwrap();
    }
    assert!(state.locked);
    state.screencopy = ScreencopyResult::default();
    let locked_frame = state.screencopy_manager.as_ref().unwrap()
        .capture_output(0, state.output.as_ref().unwrap(), &qh, ());
    queue.roundtrip(&mut state).unwrap();
    assert!(state.screencopy.failed);
    assert!(!state.screencopy.ready);
    locked_frame.destroy();
    lock.unlock_and_destroy();
    fs::remove_file(png_path).unwrap();
}
