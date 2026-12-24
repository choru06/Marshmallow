// SPDX-License-Identifier: GPL-3.0-or-later
//! Black-box protocol tests for stage 1-5 prototypes:
//! - wlr-screencopy-unstable-v1 (real SHM pixel readback + lock rejection,
//!   copy_with_damage waiting for damage, rotated outputs)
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
        wl_region::WlRegion,
        wl_seat::WlSeat,
        wl_shm::{self, WlShm},
        wl_shm_pool::WlShmPool,
        wl_surface::WlSurface,
    },
    Connection, Dispatch, EventQueue, Proxy, QueueHandle, WEnum,
};
use wayland_protocols::wp::security_context::v1::client::{
    wp_security_context_manager_v1::WpSecurityContextManagerV1,
    wp_security_context_v1::WpSecurityContextV1,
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
    layer_shell::v1::client::{
        zwlr_layer_shell_v1::{self, ZwlrLayerShellV1},
        zwlr_layer_surface_v1::{self, ZwlrLayerSurfaceV1},
    },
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

// These bindings are generated from upstream ext-background-effect-v1.xml,
// also vendored in protocols/. Generating its bitfield locally would require
// adding a direct bitflags dependency; reuse the existing XML client instead.
use wayland_protocols::ext::background_effect::v1::client::{
    ext_background_effect_manager_v1::{self as background_effect, ExtBackgroundEffectManagerV1},
    ext_background_effect_surface_v1::{self as effect_surface, ExtBackgroundEffectSurfaceV1},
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
        Self::start_with_setup(extra_args, config_toml, |_, _| {})
    }

    fn start_with_setup(
        extra_args: &[&str],
        config_toml: &str,
        setup: impl FnOnce(&Path, &mut Command),
    ) -> Self {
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
        setup(&runtime_dir, &mut cmd);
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
    linux_dmabuf: Vec<(u32, u32, u32)>,
    ready: bool,
    failed: bool,
    damage: Vec<(u32, u32, u32, u32)>,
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
    security_context_manager: Option<WpSecurityContextManagerV1>,
    background_effect_manager: Option<ExtBackgroundEffectManagerV1>,
    blur_capabilities: Option<u32>,
    layer_shell: Option<ZwlrLayerShellV1>,
    layer_configured: bool,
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
                "wp_security_context_manager_v1" => {
                    state.security_context_manager = Some(registry.bind(name, 1, qh, ()));
                }
                "ext_background_effect_manager_v1" => {
                    state.background_effect_manager = Some(registry.bind(name, 1, qh, ()));
                }
                "zwlr_layer_shell_v1" => {
                    state.layer_shell = Some(registry.bind(name, version.min(4), qh, ()));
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
delegate_noop!(ClientState: ignore WlRegion);
delegate_noop!(ClientState: ignore ZwlrLayerShellV1);
delegate_noop!(ClientState: ignore ExtBackgroundEffectSurfaceV1);
delegate_noop!(ClientState: ignore WlSeat);
delegate_noop!(ClientState: ignore ExtSessionLockManagerV1);
delegate_noop!(ClientState: ignore ZwlrScreencopyManagerV1);
delegate_noop!(ClientState: ignore ZwlrOutputPowerManagerV1);
delegate_noop!(ClientState: ignore ZwlrGammaControlManagerV1);
delegate_noop!(ClientState: ignore WpSecurityContextManagerV1);
delegate_noop!(ClientState: ignore WpSecurityContextV1);
delegate_noop!(ClientState: ignore ZwlrOutputConfigurationHeadV1);

impl Dispatch<ExtBackgroundEffectManagerV1, ()> for ClientState {
    fn event(
        state: &mut Self,
        _: &ExtBackgroundEffectManagerV1,
        event: background_effect::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        if let background_effect::Event::Capabilities { flags } = event {
            state.blur_capabilities = Some(match flags {
                WEnum::Value(flags) => flags.bits(),
                WEnum::Unknown(flags) => flags,
            });
        }
    }
}

impl Dispatch<ZwlrLayerSurfaceV1, ()> for ClientState {
    fn event(
        state: &mut Self,
        layer: &ZwlrLayerSurfaceV1,
        event: zwlr_layer_surface_v1::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        if let zwlr_layer_surface_v1::Event::Configure { serial, .. } = event {
            layer.ack_configure(serial);
            state.layer_configured = true;
        }
    }
}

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
            sc_frame::Event::LinuxDmabuf { format, width, height } => {
                assert!(!state.screencopy.buffer_done, "dmabuf formats precede buffer_done");
                state.screencopy.linux_dmabuf.push((format, width, height));
            }
            sc_frame::Event::Damage { x, y, width, height } => state.screencopy.damage.push((x, y, width, height)),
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

/// Layer-shell gives the pixel fixture fixed placement independent of window rules.
struct BlurScene {
    background: WlSurface,
    overlay: WlSurface,
    _roles: [ZwlrLayerSurfaceV1; 2],
    _buffers: [WlBuffer; 2],
    _files: [File; 2],
}

impl BlurScene {
    fn map(comp: &Compositor, queue: &mut EventQueue<ClientState>, state: &mut ClientState) -> Self {
        let qh = queue.handle();
        let compositor = state.compositor.as_ref().unwrap().clone();
        let shell = state.layer_shell.as_ref().expect("layer-shell fixture global").clone();
        let background = compositor.create_surface(&qh, ());
        let overlay = compositor.create_surface(&qh, ());
        let mut roles = Vec::new();
        let mut buffers = Vec::new();
        let mut files = Vec::new();
        for (surface, layer, width, height, name, color) in [
            (&background, zwlr_layer_shell_v1::Layer::Background, 320, 240, "split.shm", [0, 0, 255, 255]),
            // Premultiplied white with alpha 64/255: sharp red/blue become
            // BGRA [64,64,255,255] / [255,64,64,255].
            (&overlay, zwlr_layer_shell_v1::Layer::Overlay, 160, 120, "glass.shm", [64, 64, 64, 64]),
        ] {
            let role = shell.get_layer_surface(surface, state.output.as_ref(), layer, "blur-test".into(), &qh, ());
            role.set_size(width as u32, height as u32);
            role.set_exclusive_zone(-1);
            state.layer_configured = false;
            surface.commit();
            queue.roundtrip(state).unwrap();
            assert!(state.layer_configured, "layer must configure before mapping");
            let (mut file, buffer) = create_shm_buffer(
                &comp.runtime_dir, name, state.shm.as_ref().unwrap(), &qh,
                width, height, wl_shm::Format::Argb8888, color,
            );
            if layer == zwlr_layer_shell_v1::Layer::Background {
                let mut data = Vec::with_capacity((width * height * 4) as usize);
                for _ in 0..height {
                    data.extend_from_slice(&[0, 0, 255, 255].repeat(160));
                    data.extend_from_slice(&[255, 0, 0, 255].repeat(160));
                }
                file.seek(SeekFrom::Start(0)).unwrap();
                file.write_all(&data).unwrap();
            }
            surface.attach(Some(&buffer), 0, 0);
            surface.damage_buffer(0, 0, width, height);
            surface.commit();
            queue.roundtrip(state).unwrap();
            roles.push(role);
            buffers.push(buffer);
            files.push(file);
        }
        Self {
            background, overlay,
            _roles: roles.try_into().unwrap(),
            _buffers: buffers.try_into().unwrap(),
            _files: files.try_into().unwrap(),
        }
    }

    fn effect(&self, queue: &EventQueue<ClientState>, state: &ClientState) -> ExtBackgroundEffectSurfaceV1 {
        state.background_effect_manager.as_ref().expect("background effect global advertised")
            .get_background_effect(&self.overlay, &queue.handle(), ())
    }

    fn set_top_region(&self, effect: &ExtBackgroundEffectSurfaceV1, queue: &EventQueue<ClientState>, state: &ClientState) {
        let region = state.compositor.as_ref().unwrap().create_region(&queue.handle(), ());
        region.add(0, 0, 160, 60);
        effect.set_blur_region(Some(&region));
        // Copy semantics: later mutations and destruction must not change the
        // pending region (in particular, the bottom half must stay sharp).
        region.add(0, 60, 160, 60);
        region.destroy();
    }
}

struct CapturedPixels {
    data: Vec<u8>,
    stride: usize,
}

impl CapturedPixels {
    fn pixel(&self, x: usize, y: usize) -> [u8; 4] {
        let offset = y * self.stride + x * 4;
        self.data[offset..offset + 4].try_into().unwrap()
    }
}

fn capture_pixels(comp: &Compositor, queue: &mut EventQueue<ClientState>, state: &mut ClientState) -> CapturedPixels {
    state.screencopy = ScreencopyResult::default();
    let qh = queue.handle();
    let frame = state.screencopy_manager.as_ref().unwrap()
        .capture_output(0, state.output.as_ref().unwrap(), &qh, ());
    queue.roundtrip(state).unwrap();
    assert!(!state.screencopy.failed, "unlocked capture must be allowed");
    let (format, width, height, stride) = state.screencopy.buffer_info.expect("capture buffer offer");
    assert_eq!((width, height), (320, 240));
    let id = NEXT_ID.fetch_add(1, Ordering::Relaxed);
    let (mut file, buffer) = create_shm_buffer(
        &comp.runtime_dir, &format!("blur-capture-{id}.shm"), state.shm.as_ref().unwrap(),
        &qh, width as i32, height as i32, format, [17, 19, 23, 29],
    );
    frame.copy(&buffer);
    let deadline = Instant::now() + TIMEOUT;
    while !state.screencopy.ready && !state.screencopy.failed && Instant::now() < deadline {
        queue.roundtrip(state).unwrap();
        thread::sleep(Duration::from_millis(10));
    }
    assert!(state.screencopy.ready && !state.screencopy.failed, "pixel capture must finish");
    let mut data = vec![0; (stride * height) as usize];
    file.seek(SeekFrom::Start(0)).unwrap();
    file.read_exact(&mut data).unwrap();
    frame.destroy();
    buffer.destroy();
    CapturedPixels { data, stride: stride as usize }
}

fn assert_sharp_split(pixels: &CapturedPixels, y: usize) {
    for (x, expected) in [(159, [64u8, 64, 255, 255]), (160, [255, 64, 64, 255])] {
        let actual = pixels.pixel(x, y);
        assert!(actual.iter().zip(expected).all(|(a, e)| a.abs_diff(e) <= 2),
            "sharp translucent split at ({x},{y}): expected {expected:?}, got {actual:?}");
    }
}

fn assert_blurred_split(pixels: &CapturedPixels) {
    for x in [159, 160] {
        let pixel = pixels.pixel(x, 90);
        assert!(pixel[0] > 85 && pixel[0] < 230 && pixel[2] > 85 && pixel[2] < 230
                && pixel[1].abs_diff(64) <= 2,
            "backdrop must mix real red and blue beneath the white overlay at ({x},90), got {pixel:?}");
    }
    assert_sharp_split(pixels, 150);
    assert_eq!(pixels.pixel(159, 30), [0, 0, 255, 255], "background outside overlay stays red");
    assert_eq!(pixels.pixel(160, 30), [255, 0, 0, 255], "background outside overlay stays blue");
}

fn blur_config(enabled: bool) -> String {
    format!("window_animation_ms = 0\n[appearance]\nfocus_ring_width = 0\nblur_enabled = {enabled}\nblur_layer_surfaces = false\nblur_noise = 0.0\nblur_saturation = 1.0\nblur_brightness = 1.0\n")
}

fn map_blur_window(
    comp: &Compositor,
    queue: &mut EventQueue<ClientState>,
    state: &mut ClientState,
    rect: (i32, i32, i32, i32),
) -> (WlSurface, XdgSurface, XdgToplevel, ExtBackgroundEffectSurfaceV1, File, WlBuffer) {
    let qh = queue.handle();
    let surface = state.compositor.as_ref().unwrap().create_surface(&qh, ());
    let xdg = state.wm_base.as_ref().unwrap().get_xdg_surface(&surface, &qh, ());
    let toplevel = xdg.get_toplevel(&qh, ());
    toplevel.set_app_id("org.marshmallow.blur-window".into());
    surface.commit();
    queue.roundtrip(state).unwrap();
    assert_eq!(state.xdg_configure_size, Some((160, 120)));
    let effect = state.background_effect_manager.as_ref().unwrap()
        .get_background_effect(&surface, &qh, ());
    let region = state.compositor.as_ref().unwrap().create_region(&qh, ());
    region.add(rect.0, rect.1, rect.2, rect.3);
    effect.set_blur_region(Some(&region));
    region.destroy();
    let (file, buffer) = create_shm_buffer(
        &comp.runtime_dir, "moving-glass.shm", state.shm.as_ref().unwrap(), &qh,
        160, 120, wl_shm::Format::Argb8888, [64, 64, 64, 64],
    );
    surface.attach(Some(&buffer), 0, 0);
    surface.damage_buffer(0, 0, 160, 120);
    surface.commit();
    queue.roundtrip(state).unwrap();
    (surface, xdg, toplevel, effect, file, buffer)
}

fn blur_window_config() -> String {
    format!("{}{}", blur_config(true), concat!(
        "shadow_enabled = false\n",
        "[[window_rule]]\napp_id = \"org.marshmallow.blur-window\"\n",
        "size = [160, 120]\ncenter = true\n",
    ))
}

#[test]
fn backdrop_blur_follows_scaled_window_during_open() {
    let config = blur_window_config().replace("window_animation_ms = 0", "window_animation_ms = 500");
    let comp = Compositor::start_with_config(&["--size", "320x240"], &config);
    let (mut queue, mut state) = comp.connect();
    let scene = BlurScene::map(&comp, &mut queue, &mut state);
    scene.overlay.attach(None, 0, 0);
    scene.overlay.commit();
    queue.roundtrip(&mut state).unwrap();
    let _window = map_blur_window(&comp, &mut queue, &mut state, (0, 30, 160, 30));
    let pixels = capture_pixels(&comp, &mut queue, &mut state);
    let mixed = pixels.pixel(159, 100);
    assert!(mixed[1] > 0 && mixed[1] < 60,
        "capture must observe an opening window, got {mixed:?}");
    assert!(mixed[0] > mixed[1] + 8 && mixed[2] < 245,
        "opening Scaled surface must retain explicit blur, got {mixed:?}");
    // Scaling about (160,120) moves the local y=30 edge below output y=90.
    let outside = pixels.pixel(159, 90);
    assert!(outside[0].abs_diff(outside[1]) <= 2,
        "the scaled region must leave y=90 sharp, got {outside:?}");
}

#[test]
fn backdrop_blur_region_follows_incoming_workspace_glide() {
    let config = blur_window_config().replacen("window_animation_ms = 0",
        "window_animation_ms = 0\nworkspace_animation_ms = 600", 1);
    let comp = Compositor::start_with_config(&["--size", "320x240"], &config);
    let (mut queue, mut state) = comp.connect();
    let scene = BlurScene::map(&comp, &mut queue, &mut state);
    scene.overlay.attach(None, 0, 0);
    scene.overlay.commit();
    queue.roundtrip(&mut state).unwrap();
    let _window = map_blur_window(&comp, &mut queue, &mut state, (80, 0, 80, 120));
    let switch = |action: &str| {
        let result = Command::new(env!("CARGO_BIN_EXE_marshmallow-compositor"))
            .env("XDG_RUNTIME_DIR", &comp.runtime_dir)
            .env("WAYLAND_DISPLAY", comp.socket.file_name().unwrap())
            .args(["msg", "action", action]).output().unwrap();
        assert!(result.status.success());
        assert!(String::from_utf8_lossy(&result.stdout).contains("\"ok\":true"));
    };
    switch("workspace-2");
    thread::sleep(Duration::from_millis(650));
    switch("workspace-1");
    let deadline = Instant::now() + TIMEOUT;
    loop {
        let pixels = capture_pixels(&comp, &mut queue, &mut state);
        let left = (0..160).find(|x| pixels.pixel(*x, 90)[1] > 8);
        if let Some(left) = left.filter(|left| (50..76).contains(left)) {
            let mixed = pixels.pixel(159, 90);
            assert!(mixed[0] > mixed[1] + 20 && mixed[2] < 245,
                "local right-half blur must glide left past x=159 with the window (left={left}), got {mixed:?}");
            break;
        }
        assert!(left != Some(80) && Instant::now() < deadline,
            "capture must observe a displaced incoming window, left={left:?}");
    }
}

#[test]
fn backdrop_blur_layer_samples_lower_rounded_ring_and_shadow() {
    let config = format!("{}{}", blur_config(true).replace("focus_ring_width = 0", "focus_ring_width = 4"), concat!(
        "corner_radius = 12\nfocus_ring_gap = 0\nfocus_ring_color = '#00FF00'\n",
        "shadow_enabled = true\nshadow_radius = 12\nshadow_offset_y = 6\n",
        "shadow_opacity = 0.8\nshadow_color = '#000000'\n",
        "[[window_rule]]\napp_id = \"org.marshmallow.blur-window\"\n",
        "size = [160, 120]\ncenter = true\n",
    ));
    let comp = Compositor::start_with_config(&["--size", "320x240"], &config);
    let (mut queue, mut state) = comp.connect();
    let scene = BlurScene::map(&comp, &mut queue, &mut state);
    let window = map_blur_window(&comp, &mut queue, &mut state, (0, 0, 160, 60));
    window.3.set_blur_region(None);
    window.0.commit();
    // Transparent lower content isolates the ring and shadow in the readback.
    let (_file, buffer) = create_shm_buffer(
        &comp.runtime_dir, "decoration-window.shm", state.shm.as_ref().unwrap(), &queue.handle(),
        160, 120, wl_shm::Format::Argb8888, [0, 0, 0, 0],
    );
    window.0.attach(Some(&buffer), 0, 0);
    window.0.damage_buffer(0, 0, 160, 120);
    window.0.commit();
    // Extend the overlay to cover both decorations outside the window body.
    scene._roles[1].set_size(240, 200);
    let (_glass_file, glass_buffer) = create_shm_buffer(
        &comp.runtime_dir, "decoration-glass.shm", state.shm.as_ref().unwrap(), &queue.handle(),
        240, 200, wl_shm::Format::Argb8888, [64, 64, 64, 64],
    );
    scene.overlay.attach(Some(&glass_buffer), 0, 0);
    scene.overlay.damage_buffer(0, 0, 240, 200);
    scene.overlay.commit();
    queue.roundtrip(&mut state).unwrap();
    let sharp = capture_pixels(&comp, &mut queue, &mut state);
    let effect = scene.effect(&queue, &state);
    let region = state.compositor.as_ref().unwrap().create_region(&queue.handle(), ());
    region.add(0, 0, 240, 200);
    effect.set_blur_region(Some(&region));
    region.destroy();
    scene.overlay.commit();
    queue.roundtrip(&mut state).unwrap();
    let blurred = capture_pixels(&comp, &mut queue, &mut state);
    let ring = sharp.pixel(110, 58);
    assert!(ring[1] > 200, "fixture must contain the lower green rounded ring, got {ring:?}");
    let spread = blurred.pixel(110, 53);
    assert!(spread[1] > sharp.pixel(110, 53)[1] + 5,
        "blur must sample lower Label ring pixels, got {spread:?}");
    let shadow = sharp.pixel(110, 188);
    assert!(shadow[2] < 250, "fixture must contain the lower diffuse shadow, got {shadow:?}");
    let filtered_shadow = blurred.pixel(110, 188);
    assert!(filtered_shadow[2] < 250 && filtered_shadow != shadow,
        "blur must filter lower Label shadow pixels, sharp={shadow:?}, blurred={filtered_shadow:?}");
}

#[test]
fn ext_background_effect_blurs_real_backdrop_pixels() {
    assert_ext_background_effect_pixels(&[]);
}

#[test]
#[ignore = "requires surfaceless EGL; run with LIBGL_ALWAYS_SOFTWARE=1 EGL_PLATFORM=surfaceless"]
fn gles_ext_background_effect_blurs_real_backdrop_pixels() {
    assert_ext_background_effect_pixels(&["--headless-gles"]);
}

fn assert_ext_background_effect_pixels(renderer_args: &[&str]) {
    let mut args = vec!["--size", "320x240"];
    args.extend_from_slice(renderer_args);
    let comp = Compositor::start_with_config(&args, &blur_config(true));
    let (mut queue, mut state) = comp.connect();
    assert_eq!(state.blur_capabilities.map(|flags| flags & 1), Some(1), "blur capability must be truthful");
    let scene = BlurScene::map(&comp, &mut queue, &mut state);
    let effect = scene.effect(&queue, &state);
    assert_sharp_split(&capture_pixels(&comp, &mut queue, &mut state), 90);
    scene.set_top_region(&effect, &queue, &state);
    queue.roundtrip(&mut state).unwrap();
    assert_sharp_split(&capture_pixels(&comp, &mut queue, &mut state), 90);
    scene.overlay.commit();
    queue.roundtrip(&mut state).unwrap();
    assert_blurred_split(&capture_pixels(&comp, &mut queue, &mut state));
}

#[test]
fn backdrop_blur_xdg_toplevel_samples_only_lower_surfaces_in_local_region() {
    assert_xdg_backdrop_blur_pixels(&[]);
}

#[test]
#[ignore = "requires surfaceless EGL; run with LIBGL_ALWAYS_SOFTWARE=1 EGL_PLATFORM=surfaceless"]
fn gles_backdrop_blur_xdg_toplevel_samples_only_lower_surfaces_in_local_region() {
    assert_xdg_backdrop_blur_pixels(&["--headless-gles"]);
}

fn assert_xdg_backdrop_blur_pixels(renderer_args: &[&str]) {
    let config = format!("{}{}", blur_config(true), concat!(
        "[[window_rule]]\n",
        "app_id = \"org.marshmallow.blur-window\"\n",
        "size = [160, 120]\n",
        "center = true\n",
    ));
    let mut args = vec!["--size", "320x240"];
    args.extend_from_slice(renderer_args);
    let comp = Compositor::start_with_config(&args, &config);
    let (mut queue, mut state) = comp.connect();
    let scene = BlurScene::map(&comp, &mut queue, &mut state);
    // Keep the split background, but remove the fixture's layer-shell glass:
    // this test must exercise the normal xdg window composition path.
    scene.overlay.attach(None, 0, 0);
    scene.overlay.commit();
    queue.roundtrip(&mut state).unwrap();

    let qh = queue.handle();
    let surface = state.compositor.as_ref().unwrap().create_surface(&qh, ());
    let xdg = state.wm_base.as_ref().unwrap().get_xdg_surface(&surface, &qh, ());
    let toplevel = xdg.get_toplevel(&qh, ());
    toplevel.set_app_id("org.marshmallow.blur-window".into());
    toplevel.set_title("Explicit xdg backdrop blur".into());
    surface.commit();
    queue.roundtrip(&mut state).unwrap();
    assert!(state.xdg_configured);
    assert_eq!(state.xdg_configure_size, Some((160, 120)));
    let (_file, buffer) = create_shm_buffer(
        &comp.runtime_dir, "xdg-glass.shm", state.shm.as_ref().unwrap(), &qh,
        160, 120, wl_shm::Format::Argb8888, [64, 64, 64, 64],
    );
    surface.attach(Some(&buffer), 0, 0);
    surface.damage_buffer(0, 0, 160, 120);
    surface.commit();
    queue.roundtrip(&mut state).unwrap();
    let sharp = capture_pixels(&comp, &mut queue, &mut state);
    assert_sharp_split(&sharp, 90);
    assert_sharp_split(&sharp, 150);

    let effect = state.background_effect_manager.as_ref().expect("background effect manager")
        .get_background_effect(&surface, &qh, ());
    let region = state.compositor.as_ref().unwrap().create_region(&qh, ());
    // Local (0,0)..(160,60) maps to output (80,60)..(240,120).
    region.add(0, 0, 160, 60);
    effect.set_blur_region(Some(&region));
    region.destroy();
    surface.commit();
    queue.roundtrip(&mut state).unwrap();
    let blurred = capture_pixels(&comp, &mut queue, &mut state);
    // G=64 proves the white window itself was not included in its backdrop:
    // blurring an already composited window would apply its tint twice.
    assert_blurred_split(&blurred);

    // Put an opaque green 16x8 layer above the window at (152,116).
    // Its edge is inside the blur kernel's reach of the uncovered samples at
    // (159,110)/(160,110), but a lower-Z backdrop must never sample it.
    let higher = state.compositor.as_ref().unwrap().create_surface(&qh, ());
    let higher_role = state.layer_shell.as_ref().unwrap().get_layer_surface(
        &higher, state.output.as_ref(), zwlr_layer_shell_v1::Layer::Overlay,
        "above-xdg-blur".into(), &qh, (),
    );
    higher_role.set_size(16, 8);
    higher_role.set_exclusive_zone(-1);
    state.layer_configured = false;
    higher.commit();
    queue.roundtrip(&mut state).unwrap();
    assert!(state.layer_configured);
    let (_higher_file, higher_buffer) = create_shm_buffer(
        &comp.runtime_dir, "higher-green.shm", state.shm.as_ref().unwrap(), &qh,
        16, 8, wl_shm::Format::Argb8888, [0, 255, 0, 255],
    );
    higher.attach(Some(&higher_buffer), 0, 0);
    higher.damage_buffer(0, 0, 16, 8);
    higher.commit();
    queue.roundtrip(&mut state).unwrap();
    let with_higher = capture_pixels(&comp, &mut queue, &mut state);
    assert_eq!(with_higher.pixel(160, 120), [0, 255, 0, 255],
        "higher-Z surface must render sharply above the blurred window");
    assert_blurred_split(&with_higher);
    for x in [159, 160] {
        assert_eq!(with_higher.pixel(x, 110), blurred.pixel(x, 110),
            "higher-Z green pixels must not bleed into the xdg backdrop at ({x},110)");
    }
}

#[test]
fn backdrop_blur_disabled_keeps_translucent_split_sharp() {
    let comp = Compositor::start_with_config(&["--size", "320x240"], &blur_config(false));
    let (mut queue, mut state) = comp.connect();
    assert_eq!(state.blur_capabilities.unwrap_or(0) & 1, 0, "disabled blur cannot advertise support");
    let scene = BlurScene::map(&comp, &mut queue, &mut state);
    if state.background_effect_manager.is_some() {
        let effect = scene.effect(&queue, &state);
        scene.set_top_region(&effect, &queue, &state);
        scene.overlay.commit();
        queue.roundtrip(&mut state).unwrap();
    }
    let pixels = capture_pixels(&comp, &mut queue, &mut state);
    assert_sharp_split(&pixels, 90);
    assert_sharp_split(&pixels, 150);
}

#[test]
fn backdrop_blur_null_region_and_destroy_clear_only_on_surface_commit() {
    let comp = Compositor::start_with_config(&["--size", "320x240"], &blur_config(true));
    let (mut queue, mut state) = comp.connect();
    let scene = BlurScene::map(&comp, &mut queue, &mut state);
    let effect = scene.effect(&queue, &state);
    scene.set_top_region(&effect, &queue, &state);
    scene.overlay.commit();
    queue.roundtrip(&mut state).unwrap();
    assert_blurred_split(&capture_pixels(&comp, &mut queue, &mut state));
    effect.set_blur_region(None);
    queue.roundtrip(&mut state).unwrap();
    assert_blurred_split(&capture_pixels(&comp, &mut queue, &mut state));
    scene.overlay.commit();
    queue.roundtrip(&mut state).unwrap();
    assert_sharp_split(&capture_pixels(&comp, &mut queue, &mut state), 90);

    scene.set_top_region(&effect, &queue, &state);
    scene.overlay.commit();
    queue.roundtrip(&mut state).unwrap();
    assert_blurred_split(&capture_pixels(&comp, &mut queue, &mut state));
    effect.destroy();
    queue.roundtrip(&mut state).unwrap();
    assert_blurred_split(&capture_pixels(&comp, &mut queue, &mut state));
    scene.overlay.commit();
    queue.roundtrip(&mut state).unwrap();
    assert_sharp_split(&capture_pixels(&comp, &mut queue, &mut state), 90);

    // Destroying the extension releases the per-surface slot for a new object.
    let replacement = scene.effect(&queue, &state);
    scene.set_top_region(&replacement, &queue, &state);
    scene.overlay.commit();
    queue.roundtrip(&mut state).unwrap();
    assert_blurred_split(&capture_pixels(&comp, &mut queue, &mut state));
}

#[test]
fn backdrop_blur_duplicate_object_is_a_fatal_protocol_error() {
    let comp = Compositor::start_with_config(&["--size", "320x240"], &blur_config(true));
    let (mut queue, mut state) = comp.connect();
    let surface = state.compositor.as_ref().unwrap().create_surface(&queue.handle(), ());
    let manager = state.background_effect_manager.as_ref().expect("background effect manager");
    let _first = manager.get_background_effect(&surface, &queue.handle(), ());
    queue.roundtrip(&mut state).unwrap();
    let manager = state.background_effect_manager.as_ref().unwrap().clone();
    let _duplicate = manager.get_background_effect(&surface, &queue.handle(), ());
    let error = queue.roundtrip(&mut state).expect_err("duplicate effect must disconnect the offending client");
    match error {
        wayland_client::DispatchError::Backend(wayland_client::backend::WaylandError::Protocol(error)) => {
            assert_eq!(error.object_id, manager.id().protocol_id());
            assert_eq!(error.object_interface, "ext_background_effect_manager_v1");
            assert_eq!(error.code, background_effect::Error::BackgroundEffectExists as u32);
        }
        other => panic!("expected duplicate-effect protocol error, got {other:?}"),
    }
    // A misbehaving client must not take the compositor or other clients down.
    let (_queue, healthy) = comp.connect();
    assert_eq!(healthy.blur_capabilities.map(|flags| flags & 1), Some(1));
}

#[test]
fn backdrop_blur_surface_destruction_rejects_late_region_request() {
    let comp = Compositor::start_with_config(&["--size", "320x240"], &blur_config(true));
    let (mut queue, mut state) = comp.connect();
    let surface = state.compositor.as_ref().unwrap().create_surface(&queue.handle(), ());
    let effect = state.background_effect_manager.as_ref().expect("background effect manager")
        .get_background_effect(&surface, &queue.handle(), ());
    surface.destroy();
    queue.roundtrip(&mut state).unwrap();
    effect.set_blur_region(None);
    let error = queue.roundtrip(&mut state).expect_err("request on a destroyed surface must fail");
    match error {
        wayland_client::DispatchError::Backend(wayland_client::backend::WaylandError::Protocol(error)) => {
            assert_eq!(error.object_id, effect.id().protocol_id());
            assert_eq!(error.object_interface, "ext_background_effect_surface_v1");
            assert_eq!(error.code, effect_surface::Error::SurfaceDestroyed as u32);
        }
        other => panic!("expected surface-destroyed protocol error, got {other:?}"),
    }
    let (_queue, healthy) = comp.connect();
    assert!(healthy.background_effect_manager.is_some());
}

#[test]
fn backdrop_blur_lock_rejects_capture_and_retires_prelock_frames() {
    assert_lock_retires_blur(&[]);
}

#[test]
#[ignore = "requires surfaceless EGL; run with LIBGL_ALWAYS_SOFTWARE=1 EGL_PLATFORM=surfaceless"]
fn gles_backdrop_blur_lock_never_exposes_the_desktop_or_its_gpu_cache() {
    assert_lock_retires_blur(&["--headless-gles"]);
}

#[test]
#[ignore = "requires surfaceless EGL; run with LIBGL_ALWAYS_SOFTWARE=1 EGL_PLATFORM=surfaceless"]
fn gles_shader_blur_boosts_rec709_saturation_of_the_frosted_pixels() {
    // The same frosted seam rendered at neutral and boosted saturation: only
    // the GPU grading pass differs, and it must widen the channel spread.
    let spread = |saturation: &str| {
        let config = blur_config(true).replace("blur_saturation = 1.0", &format!("blur_saturation = {saturation}"));
        let comp = Compositor::start_with_config(&["--size", "320x240", "--headless-gles"], &config);
        let (mut queue, mut state) = comp.connect();
        let scene = BlurScene::map(&comp, &mut queue, &mut state);
        let effect = scene.effect(&queue, &state);
        scene.set_top_region(&effect, &queue, &state);
        scene.overlay.commit();
        queue.roundtrip(&mut state).unwrap();
        let pixels = capture_pixels(&comp, &mut queue, &mut state);
        let pixel = pixels.pixel(150, 90);
        let (max, min) = (pixel[..3].iter().max().copied().unwrap(), pixel[..3].iter().min().copied().unwrap());
        (pixel, i32::from(max) - i32::from(min))
    };
    let (neutral, neutral_spread) = spread("1.0");
    let (boosted, boosted_spread) = spread("1.6");
    assert!(boosted_spread >= neutral_spread + 25,
        "saturation 1.6 must widen the channel spread: neutral {neutral:?} ({neutral_spread}), boosted {boosted:?} ({boosted_spread})");
}

fn assert_lock_retires_blur(renderer_args: &[&str]) {
    let mut args = vec!["--size", "320x240"];
    args.extend_from_slice(renderer_args);
    let comp = Compositor::start_with_setup(&args, &blur_config(true),
        |runtime, command| {
            command.arg("--screenshot").arg(runtime.join("locked.png"))
                .args(["--screenshot-after", "5"]);
        });
    let (mut queue, mut state) = comp.connect();
    let scene = BlurScene::map(&comp, &mut queue, &mut state);
    let effect = scene.effect(&queue, &state);
    scene.set_top_region(&effect, &queue, &state);
    scene.overlay.commit();
    queue.roundtrip(&mut state).unwrap();
    assert_blurred_split(&capture_pixels(&comp, &mut queue, &mut state));

    let qh = queue.handle();
    state.screencopy = ScreencopyResult::default();
    let retired = state.screencopy_manager.as_ref().unwrap()
        .capture_output(0, state.output.as_ref().unwrap(), &qh, ());
    queue.roundtrip(&mut state).unwrap();
    let (format, width, height, _) = state.screencopy.buffer_info.unwrap();
    let (mut file, buffer) = create_shm_buffer(
        &comp.runtime_dir, "blur-lock.shm", state.shm.as_ref().unwrap(), &qh,
        width as i32, height as i32, format, [17, 19, 23, 29],
    );
    let lock = state.lock_manager.as_ref().unwrap().lock(&qh, ());
    let deadline = Instant::now() + TIMEOUT;
    while !state.locked && Instant::now() < deadline {
        queue.roundtrip(&mut state).unwrap();
        thread::sleep(Duration::from_millis(10));
    }
    assert!(state.locked);
    let screenshot = comp.runtime_dir.join("locked.png");
    assert!(!screenshot.exists(), "fixture must lock before the scheduled screenshot");
    // Normal surfaces may still commit, but neither their contents nor a blur
    // cache may become capturable while the lock scene is active.
    scene.background.commit();
    scene.overlay.commit();
    state.screencopy = ScreencopyResult::default();
    let blocked = state.screencopy_manager.as_ref().unwrap()
        .capture_output(0, state.output.as_ref().unwrap(), &qh, ());
    queue.roundtrip(&mut state).unwrap();
    assert!(state.screencopy.failed && !state.screencopy.ready);
    assert!(state.screencopy.buffer_info.is_none(), "lock must not offer a readable frame");
    blocked.destroy();

    // The privileged CLI screenshot observes the real locked scene even though
    // screencopy is denied. Every pixel must be black: neither the red/blue
    // desktop nor its already populated blur readback may leak into the lock.
    let deadline = Instant::now() + TIMEOUT;
    let (info, pixels) = loop {
        let decoded = (|| {
            let file = File::open(&screenshot).ok()?;
            let mut reader = png::Decoder::new(file).read_info().ok()?;
            let mut pixels = vec![0; reader.output_buffer_size()];
            let info = reader.next_frame(&mut pixels).ok()?;
            pixels.truncate(info.buffer_size());
            Some((info, pixels))
        })();
        if let Some(decoded) = decoded {
            break decoded;
        }
        assert!(Instant::now() < deadline, "locked scene screenshot did not finish");
        queue.roundtrip(&mut state).unwrap();
        thread::sleep(Duration::from_millis(20));
    };
    assert_eq!((info.width, info.height), (320, 240));
    let channels = match info.color_type {
        png::ColorType::Rgb => 3,
        png::ColorType::Rgba => 4,
        other => panic!("unexpected screenshot color type {other:?}"),
    };
    assert!(pixels.chunks_exact(channels).all(|pixel| pixel[..3] == [0, 0, 0]),
        "locked scene must contain no backdrop or blurred desktop pixels");
    lock.unlock_and_destroy();
    queue.roundtrip(&mut state).unwrap();

    state.screencopy = ScreencopyResult::default();
    retired.copy(&buffer);
    queue.roundtrip(&mut state).unwrap();
    assert!(state.screencopy.failed && !state.screencopy.ready, "prelock blur capture must stay retired after unlock");
    let mut bytes = Vec::new();
    file.seek(SeekFrom::Start(0)).unwrap();
    file.read_to_end(&mut bytes).unwrap();
    assert!(bytes.chunks_exact(4).all(|pixel| pixel == [17, 19, 23, 29]), "retired frame must never write desktop pixels");
    retired.destroy();
    buffer.destroy();
    assert_blurred_split(&capture_pixels(&comp, &mut queue, &mut state));
}

const RULE_BLUR_APP: &str = "org.marshmallow.rule-blur";

fn rule_blur_config(global_blur: bool, rule: &str) -> String {
    format!("{}shadow_enabled = false\n[[window_rule]]\napp_id = \"{RULE_BLUR_APP}\"\nsize = [160, 120]\ncenter = true\n{rule}",
        blur_config(global_blur))
}

/// Maps a translucent 160x120 client that never binds ext-background-effect.
fn map_rule_blur_window(
    comp: &Compositor, queue: &mut EventQueue<ClientState>, state: &mut ClientState,
) -> (WlSurface, XdgSurface, XdgToplevel, File, WlBuffer) {
    let qh = queue.handle();
    let surface = state.compositor.as_ref().unwrap().create_surface(&qh, ());
    let xdg = state.wm_base.as_ref().unwrap().get_xdg_surface(&surface, &qh, ());
    let toplevel = xdg.get_toplevel(&qh, ());
    toplevel.set_app_id(RULE_BLUR_APP.into());
    surface.commit();
    queue.roundtrip(state).unwrap();
    assert_eq!(state.xdg_configure_size, Some((160, 120)));
    let (file, buffer) = create_shm_buffer(
        &comp.runtime_dir, "rule-glass.shm", state.shm.as_ref().unwrap(), &qh,
        160, 120, wl_shm::Format::Argb8888, [64, 64, 64, 64],
    );
    surface.attach(Some(&buffer), 0, 0);
    surface.damage_buffer(0, 0, 160, 120);
    surface.commit();
    queue.roundtrip(state).unwrap();
    (surface, xdg, toplevel, file, buffer)
}

fn rule_blur_capture(global_blur: bool, rule: &str) -> CapturedPixels {
    let comp = Compositor::start_with_config(&["--size", "320x240"], &rule_blur_config(global_blur, rule));
    let (mut queue, mut state) = comp.connect();
    let scene = BlurScene::map(&comp, &mut queue, &mut state);
    scene.overlay.attach(None, 0, 0);
    scene.overlay.commit();
    queue.roundtrip(&mut state).unwrap();
    let _window = map_rule_blur_window(&comp, &mut queue, &mut state);
    capture_pixels(&comp, &mut queue, &mut state)
}

fn seam_step(pixels: &CapturedPixels, y: usize) -> u8 {
    pixels.pixel(159, y)[0].abs_diff(pixels.pixel(160, y)[0])
}

#[test]
fn window_rule_blur_frosts_client_without_background_effect_protocol() {
    let sharp = rule_blur_capture(true, "opacity = 0.8\nblur = false\n");
    let blurred = rule_blur_capture(true, "opacity = 0.8\nblur = true\n");
    for y in [90, 150] {
        assert!(seam_step(&sharp, y) > 100, "unblurred seam must stay sharp at y={y}: {:?}", sharp.pixel(159, y));
        assert!(seam_step(&blurred, y) + 60 < seam_step(&sharp, y),
            "rule blur must mix the seam across the whole window at y={y}: {:?} vs {:?}",
            blurred.pixel(159, y), blurred.pixel(160, y));
    }
    // Outside the window the desktop is untouched.
    assert_eq!(blurred.pixel(159, 30), [0, 0, 255, 255]);
    assert_eq!(blurred.pixel(160, 30), [255, 0, 0, 255]);
}

#[test]
fn window_rule_blur_respects_global_disable() {
    let pixels = rule_blur_capture(false, "opacity = 0.8\nblur = true\n");
    assert!(seam_step(&pixels, 90) > 100, "blur_enabled = false must win over the rule");
}

#[test]
fn window_rule_blur_false_suppresses_explicit_background_effect() {
    let comp = Compositor::start_with_config(&["--size", "320x240"], &rule_blur_config(true, "blur = false\n"));
    let (mut queue, mut state) = comp.connect();
    let scene = BlurScene::map(&comp, &mut queue, &mut state);
    scene.overlay.attach(None, 0, 0);
    scene.overlay.commit();
    queue.roundtrip(&mut state).unwrap();
    let (surface, _xdg, _toplevel, _file, _buffer) = map_rule_blur_window(&comp, &mut queue, &mut state);
    let qh = queue.handle();
    let effect = state.background_effect_manager.as_ref().unwrap().get_background_effect(&surface, &qh, ());
    let region = state.compositor.as_ref().unwrap().create_region(&qh, ());
    region.add(0, 0, 160, 120);
    effect.set_blur_region(Some(&region));
    region.destroy();
    surface.commit();
    queue.roundtrip(&mut state).unwrap();
    let pixels = capture_pixels(&comp, &mut queue, &mut state);
    assert!(seam_step(&pixels, 90) > 100, "blur = false is the per-app escape hatch");
}

#[test]
fn window_rule_blur_yields_to_explicit_client_region() {
    let comp = Compositor::start_with_config(&["--size", "320x240"], &rule_blur_config(true, "blur = true\n"));
    let (mut queue, mut state) = comp.connect();
    let scene = BlurScene::map(&comp, &mut queue, &mut state);
    scene.overlay.attach(None, 0, 0);
    scene.overlay.commit();
    queue.roundtrip(&mut state).unwrap();
    let (surface, _xdg, _toplevel, _file, _buffer) = map_rule_blur_window(&comp, &mut queue, &mut state);
    let qh = queue.handle();
    let effect = state.background_effect_manager.as_ref().unwrap().get_background_effect(&surface, &qh, ());
    let region = state.compositor.as_ref().unwrap().create_region(&qh, ());
    region.add(0, 0, 160, 60);
    effect.set_blur_region(Some(&region));
    region.destroy();
    surface.commit();
    queue.roundtrip(&mut state).unwrap();
    let pixels = capture_pixels(&comp, &mut queue, &mut state);
    assert!(seam_step(&pixels, 90) < 100, "explicit region blurs its own rows");
    assert!(seam_step(&pixels, 150) > 100, "rows outside the explicit region stay sharp");
}

#[test]
fn window_rule_blur_is_hidden_by_lock() {
    let comp = Compositor::start_with_setup(&["--size", "320x240"], &rule_blur_config(true, "opacity = 0.8\nblur = true\n"),
        |runtime, command| {
            command.arg("--screenshot").arg(runtime.join("rule-locked.png"))
                .args(["--screenshot-after", "5"]);
        });
    let (mut queue, mut state) = comp.connect();
    let scene = BlurScene::map(&comp, &mut queue, &mut state);
    scene.overlay.attach(None, 0, 0);
    scene.overlay.commit();
    queue.roundtrip(&mut state).unwrap();
    let _window = map_rule_blur_window(&comp, &mut queue, &mut state);
    assert!(seam_step(&capture_pixels(&comp, &mut queue, &mut state), 90) < 100);
    let qh = queue.handle();
    let lock = state.lock_manager.as_ref().unwrap().lock(&qh, ());
    let deadline = Instant::now() + TIMEOUT;
    while !state.locked && Instant::now() < deadline {
        queue.roundtrip(&mut state).unwrap();
        thread::sleep(Duration::from_millis(10));
    }
    assert!(state.locked);
    let screenshot = comp.runtime_dir.join("rule-locked.png");
    let deadline = Instant::now() + TIMEOUT;
    let (info, pixels) = loop {
        let decoded = (|| {
            let file = File::open(&screenshot).ok()?;
            let mut reader = png::Decoder::new(file).read_info().ok()?;
            let mut pixels = vec![0; reader.output_buffer_size()];
            let info = reader.next_frame(&mut pixels).ok()?;
            pixels.truncate(info.buffer_size());
            Some((info, pixels))
        })();
        if let Some(decoded) = decoded { break decoded; }
        assert!(Instant::now() < deadline, "locked scene screenshot did not finish");
        queue.roundtrip(&mut state).unwrap();
        thread::sleep(Duration::from_millis(20));
    };
    let channels = if info.color_type == png::ColorType::Rgba { 4 } else { 3 };
    assert!(pixels.chunks_exact(channels).all(|pixel| pixel[..3] == [0, 0, 0]),
        "locked scene must show neither the window nor its rule blur");
    lock.unlock_and_destroy();
    queue.roundtrip(&mut state).unwrap();
}

struct StreamingHelper(Child);

#[test]
fn backdrop_blur_automatically_frosts_layer_surfaces_by_default() {
    let comp = Compositor::start(&["--size", "320x240"]);
    let (mut queue, mut state) = comp.connect();
    let _scene = BlurScene::map(&comp, &mut queue, &mut state);
    // Exercise the actual polished defaults, including noise and color grading;
    // only require red and blue to mix on both halves of the glass surface.
    let pixels = capture_pixels(&comp, &mut queue, &mut state);
    for y in [90, 150] {
        for x in [159, 160] {
            let pixel = pixels.pixel(x, y);
            assert!(pixel[0] > 85 && pixel[0] < 240 && pixel[2] > 85 && pixel[2] < 240,
                "automatic layer blur must mix the split behind ({x},{y}), got {pixel:?}");
        }
    }
    assert_eq!(pixels.pixel(159, 30), [0, 0, 255, 255]);
    assert_eq!(pixels.pixel(160, 30), [255, 0, 0, 255]);
}

#[test]
fn backdrop_blur_automatic_transparent_layer_preserves_sharp_background() {
    assert_automatic_transparent_layer_pixels(&[]);
}

#[test]
#[ignore = "requires surfaceless EGL; run with LIBGL_ALWAYS_SOFTWARE=1 EGL_PLATFORM=surfaceless"]
fn gles_backdrop_blur_automatic_transparent_layer_preserves_sharp_background() {
    assert_automatic_transparent_layer_pixels(&["--headless-gles"]);
}

fn assert_automatic_transparent_layer_pixels(renderer_args: &[&str]) {
    let config = blur_config(true).replace("blur_layer_surfaces = false", "blur_layer_surfaces = true");
    let mut args = vec!["--size", "320x240"];
    args.extend_from_slice(renderer_args);
    let comp = Compositor::start_with_config(&args, &config);
    let (mut queue, mut state) = comp.connect();
    let scene = BlurScene::map(&comp, &mut queue, &mut state);
    // Populate the automatic blur cache before changing the requester's alpha.
    let before = capture_pixels(&comp, &mut queue, &mut state);
    let mixed = before.pixel(159, 90);
    assert!(mixed[0] > 85 && mixed[0] < 230 && mixed[2] > 85 && mixed[2] < 230,
        "fixture must start with visible automatic blur, got {mixed:?}");

    let (_file, buffer) = create_shm_buffer(
        &comp.runtime_dir, "transparent-glass.shm", state.shm.as_ref().unwrap(), &queue.handle(),
        160, 120, wl_shm::Format::Argb8888, [0, 0, 0, 0],
    );
    scene.overlay.attach(Some(&buffer), 0, 0);
    scene.overlay.damage_buffer(0, 0, 160, 120);
    scene.overlay.commit();
    queue.roundtrip(&mut state).unwrap();
    let pixels = capture_pixels(&comp, &mut queue, &mut state);
    for y in 0..240 {
        for x in 0..320 {
            let expected = if x < 160 { [0, 0, 255, 255] } else { [255, 0, 0, 255] };
            assert_eq!(pixels.pixel(x, y), expected,
                "fully transparent automatic layer must leave the raw split untouched at ({x},{y})");
        }
    }
}

#[test]
fn backdrop_blur_automatic_layer_respects_rounded_silhouette_and_transparent_hole() {
    assert_automatic_layer_silhouette_pixels(&[]);
}

#[test]
#[ignore = "requires surfaceless EGL; run with LIBGL_ALWAYS_SOFTWARE=1 EGL_PLATFORM=surfaceless"]
fn gles_backdrop_blur_automatic_layer_respects_rounded_silhouette_and_transparent_hole() {
    assert_automatic_layer_silhouette_pixels(&["--headless-gles"]);
}

fn assert_automatic_layer_silhouette_pixels(renderer_args: &[&str]) {
    let config = blur_config(true).replace("blur_layer_surfaces = false", "blur_layer_surfaces = true");
    let mut args = vec!["--size", "320x240"];
    args.extend_from_slice(renderer_args);
    let comp = Compositor::start_with_config(&args, &config);
    let (mut queue, mut state) = comp.connect();
    let scene = BlurScene::map(&comp, &mut queue, &mut state);
    let _before = capture_pixels(&comp, &mut queue, &mut state);
    let (mut file, buffer) = create_shm_buffer(
        &comp.runtime_dir, "silhouette-glass.shm", state.shm.as_ref().unwrap(), &queue.handle(),
        160, 120, wl_shm::Format::Argb8888, [0, 0, 0, 0],
    );
    let mut data = Vec::with_capacity(160 * 120 * 4);
    for y in 0i32..120 {
        for x in 0i32..160 {
            // A 24px-radius rounded rectangle with a circular transparent hole
            // of radius 24 at local (80,60), directly over the red/blue split.
            let dx = if x < 24 { 24 - x } else { (x - 135).max(0) };
            let dy = if y < 24 { 24 - y } else { (y - 95).max(0) };
            let in_silhouette = dx * dx + dy * dy <= 24 * 24;
            let in_hole = (x - 80).pow(2) + (y - 60).pow(2) < 24 * 24;
            let pixel = if in_silhouette && !in_hole { [64, 64, 64, 64] } else { [0, 0, 0, 0] };
            data.extend_from_slice(&pixel);
        }
    }
    file.seek(SeekFrom::Start(0)).unwrap();
    file.write_all(&data).unwrap();
    scene.overlay.attach(Some(&buffer), 0, 0);
    scene.overlay.damage_buffer(0, 0, 160, 120);
    scene.overlay.commit();
    queue.roundtrip(&mut state).unwrap();
    let pixels = capture_pixels(&comp, &mut queue, &mut state);

    // Hand-picked points cross the split inside the hole, including its upper
    // and lower edges. They must show neither blur nor the surrounding tint.
    for y in [100, 120, 140] {
        assert_eq!(pixels.pixel(159, y), [0, 0, 255, 255],
            "transparent hole must preserve sharp red at (159,{y})");
        assert_eq!(pixels.pixel(160, y), [255, 0, 0, 255],
            "transparent hole must preserve sharp blue at (160,{y})");
    }
    for (x, y, expected) in [
        (84, 64, [0, 0, 255, 255]), (235, 64, [255, 0, 0, 255]),
        (84, 175, [0, 0, 255, 255]), (235, 175, [255, 0, 0, 255]),
    ] {
        assert_eq!(pixels.pixel(x, y), expected,
            "rounded silhouette's transparent corner must leave the background untouched at ({x},{y})");
    }
    for y in [90, 150] {
        for x in [159, 160] {
            let pixel = pixels.pixel(x, y);
            assert!(pixel[0] > 85 && pixel[0] < 230 && pixel[2] > 85 && pixel[2] < 230
                    && pixel[1].abs_diff(64) <= 2,
                "nontransparent silhouette must still blur the backdrop at ({x},{y}), got {pixel:?}");
        }
    }
}

#[test]
fn backdrop_blur_explicit_null_overrides_automatic_layer_blur_until_destroy_commit() {
    let config = blur_config(true).replace("blur_layer_surfaces = false", "blur_layer_surfaces = true");
    let comp = Compositor::start_with_config(&["--size", "320x240"], &config);
    let (mut queue, mut state) = comp.connect();
    let scene = BlurScene::map(&comp, &mut queue, &mut state);
    let before = capture_pixels(&comp, &mut queue, &mut state);
    let effect = scene.effect(&queue, &state);
    effect.set_blur_region(None);
    queue.roundtrip(&mut state).unwrap();
    let pending = capture_pixels(&comp, &mut queue, &mut state);
    for y in [90, 150] {
        let pixel = before.pixel(159, y);
        assert!(pixel[0] > 85 && pixel[0] < 230 && pixel[2] > 85 && pixel[2] < 230,
            "automatic blur must be visible before explicit NULL: {pixel:?}");
        assert_eq!(pending.pixel(159, y), pixel, "NULL must stay pending until commit");
    }
    scene.overlay.commit();
    queue.roundtrip(&mut state).unwrap();
    let cleared = capture_pixels(&comp, &mut queue, &mut state);
    assert_sharp_split(&cleared, 90);
    assert_sharp_split(&cleared, 150);
    effect.destroy();
    queue.roundtrip(&mut state).unwrap();
    assert_sharp_split(&capture_pixels(&comp, &mut queue, &mut state), 90);
    scene.overlay.commit();
    queue.roundtrip(&mut state).unwrap();
    let restored = capture_pixels(&comp, &mut queue, &mut state);
    for y in [90, 150] {
        assert_eq!(restored.pixel(159, y), before.pixel(159, y),
            "destroy + commit must restore automatic blur");
    }
}

impl Drop for StreamingHelper {
    fn drop(&mut self) {
        let _ = self.0.kill();
        let _ = self.0.wait();
    }
}

#[test]
fn blur_capability_helper_detects_compositor_blur() {
    use std::io::{BufRead as _, BufReader};

    // Use the default appearance as well: shell capability discovery must work
    // on a normal session, without a test-only command or a one-shot helper.
    let comp = Compositor::start(&["--size", "320x240"]);
    let mut helper = StreamingHelper(Command::new("python3")
        .arg(Path::new(env!("CARGO_MANIFEST_DIR")).join("../companion-shell/blur-capability.py"))
        .env("XDG_RUNTIME_DIR", &comp.runtime_dir)
        .env("WAYLAND_DISPLAY", comp.socket.file_name().unwrap())
        .env_remove("WAYLAND_SOCKET")
        .stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::null())
        .spawn().expect("spawn real blur capability helper"));
    let stdout = helper.0.stdout.take().unwrap();
    let (sender, receiver) = std::sync::mpsc::channel();
    let reader = thread::spawn(move || {
        for line in BufReader::new(stdout).lines() {
            if sender.send(line.expect("helper output line")).is_err() {
                break;
            }
        }
    });
    assert_eq!(receiver.recv_timeout(TIMEOUT).expect("initial unavailable state"), "0");
    assert_eq!(receiver.recv_timeout(TIMEOUT).expect("live compositor must advertise supported blur after initial 0"), "1");
    assert!(helper.0.try_wait().unwrap().is_none(), "capability helper must remain a live watcher");
    drop(helper);
    reader.join().unwrap();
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
    assert!(state.screencopy.linux_dmabuf.is_empty(),
        "the pixman renderer cannot blit into dmabufs, so only SHM is offered");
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

/// Map a 160x120 window filled with one ARGB8888 colour (little-endian BGRA).
fn map_solid_window(
    comp: &Compositor, queue: &mut wayland_client::EventQueue<ClientState>, state: &mut ClientState,
    bgra: [u8; 4],
) -> (WlSurface, Vec<(File, WlBuffer)>) {
    let qh = queue.handle();
    let surface = state.compositor.as_ref().unwrap().create_surface(&qh, ());
    let xdg = state.wm_base.as_ref().unwrap().get_xdg_surface(&surface, &qh, ());
    let toplevel = xdg.get_toplevel(&qh, ());
    toplevel.set_title("CaptureBox".into());
    toplevel.set_app_id("capture.box".into());
    surface.commit();
    queue.roundtrip(state).unwrap();
    assert!(state.xdg_configured);
    let buffer = create_shm_buffer(&comp.runtime_dir, "box.shm", state.shm.as_ref().unwrap(), &qh,
        160, 120, wl_shm::Format::Argb8888, bgra);
    surface.attach(Some(&buffer.1), 0, 0);
    surface.damage_buffer(0, 0, 160, 120);
    surface.commit();
    queue.roundtrip(state).unwrap();
    (surface, vec![buffer])
}

fn wait_for_capture(queue: &mut wayland_client::EventQueue<ClientState>, state: &mut ClientState) {
    let deadline = Instant::now() + TIMEOUT;
    while !state.screencopy.ready && !state.screencopy.failed && Instant::now() < deadline {
        queue.roundtrip(state).unwrap();
        thread::sleep(Duration::from_millis(20));
    }
}

fn read_pixels(file: &mut File) -> Vec<u8> {
    let mut bytes = Vec::new();
    file.seek(SeekFrom::Start(0)).unwrap();
    file.read_to_end(&mut bytes).unwrap();
    bytes
}

#[test]
fn screencopy_with_damage_waits_for_a_change_and_reports_where() {
    let comp = Compositor::start(&["--size", "320x240"]);
    let (mut queue, mut state) = comp.connect();
    let qh = queue.handle();
    let (surface, mut buffers) = map_solid_window(&comp, &mut queue, &mut state, [0, 0, 255, 255]);
    let manager = state.screencopy_manager.clone().expect("screencopy global advertised");
    let output = state.output.clone().unwrap();

    // The first copy_with_damage of a manager instance reports everything.
    let first = manager.capture_output(0, &output, &qh, ());
    queue.roundtrip(&mut state).unwrap();
    let (format, width, height, _) = state.screencopy.buffer_info.expect("buffer event");
    let (mut file, buffer) = create_shm_buffer(&comp.runtime_dir, "cap.shm", state.shm.as_ref().unwrap(), &qh,
        width as i32, height as i32, format, [0, 0, 0, 0]);
    first.copy_with_damage(&buffer);
    wait_for_capture(&mut queue, &mut state);
    assert!(state.screencopy.ready && !state.screencopy.failed, "first damage copy completes at once");
    assert_eq!(state.screencopy.damage, vec![(0, 0, width, height)]);
    let center = ((height / 2 * width + width / 2) * 4) as usize;
    assert_eq!(&read_pixels(&mut file)[center..center + 4], &[0, 0, 255, 255]);
    first.destroy();

    // Nothing changed: the next copy_with_damage stays pending.
    state.screencopy = ScreencopyResult::default();
    let second = manager.capture_output(0, &output, &qh, ());
    queue.roundtrip(&mut state).unwrap();
    second.copy_with_damage(&buffer);
    for _ in 0..10 {
        queue.roundtrip(&mut state).unwrap();
        thread::sleep(Duration::from_millis(20));
    }
    assert!(!state.screencopy.ready && !state.screencopy.failed,
        "copy_with_damage must wait while the output is unchanged");

    // Repainting the window completes it with damage covering the window.
    let blue = create_shm_buffer(&comp.runtime_dir, "blue.shm", state.shm.as_ref().unwrap(), &qh,
        160, 120, wl_shm::Format::Argb8888, [255, 0, 0, 255]);
    surface.attach(Some(&blue.1), 0, 0);
    surface.damage_buffer(0, 0, 160, 120);
    surface.commit();
    buffers.push(blue);
    wait_for_capture(&mut queue, &mut state);
    assert!(state.screencopy.ready && !state.screencopy.failed, "a repaint completes the waiting frame");
    assert!(!state.screencopy.damage.is_empty());
    for &(x, y, w, h) in &state.screencopy.damage {
        assert!(w > 0 && h > 0 && x + w <= width && y + h <= height, "damage {x},{y} {w}x{h} outside output");
    }
    let (cx, cy) = (width / 2, height / 2);
    assert!(state.screencopy.damage.iter().any(|&(x, y, w, h)| (x..x + w).contains(&cx) && (y..y + h).contains(&cy)),
        "damage {:?} must cover the repainted window", state.screencopy.damage);
    assert_eq!(&read_pixels(&mut file)[center..center + 4], &[255, 0, 0, 255]);
    second.destroy();

    // A plain copy still completes immediately on an unchanged output.
    state.screencopy = ScreencopyResult::default();
    let third = manager.capture_output(0, &output, &qh, ());
    queue.roundtrip(&mut state).unwrap();
    third.copy(&buffer);
    wait_for_capture(&mut queue, &mut state);
    assert!(state.screencopy.ready && !state.screencopy.failed);
    assert!(state.screencopy.damage.is_empty(), "plain copy sends no damage events");
    third.destroy();

    // A waiting frame fails once the session starts locking.
    state.screencopy = ScreencopyResult::default();
    let waiting = manager.capture_output(0, &output, &qh, ());
    queue.roundtrip(&mut state).unwrap();
    waiting.copy_with_damage(&buffer);
    queue.roundtrip(&mut state).unwrap();
    assert!(!state.screencopy.ready && !state.screencopy.failed);
    let lock = state.lock_manager.as_ref().unwrap().lock(&qh, ());
    wait_for_capture(&mut queue, &mut state);
    assert!(state.screencopy.failed && !state.screencopy.ready, "locking fails frames waiting for damage");
    waiting.destroy();
    let deadline = Instant::now() + TIMEOUT;
    while !state.locked && Instant::now() < deadline {
        queue.roundtrip(&mut state).unwrap();
        thread::sleep(Duration::from_millis(20));
    }
    lock.unlock_and_destroy();
    queue.roundtrip(&mut state).unwrap();
}

#[test]
fn screencopy_reads_rotated_outputs_in_buffer_orientation() {
    let comp = Compositor::start(&["--size", "320x240", "--transform", "90"]);
    let (mut queue, mut state) = comp.connect();
    let qh = queue.handle();
    assert_eq!(state.output_transform, Some(wl_output::Transform::_90));
    let (_surface, _buffers) = map_solid_window(&comp, &mut queue, &mut state, [0, 0, 255, 255]);
    let manager = state.screencopy_manager.clone().expect("screencopy global advertised");
    let output = state.output.clone().unwrap();

    let frame = manager.capture_output(0, &output, &qh, ());
    queue.roundtrip(&mut state).unwrap();
    assert!(!state.screencopy.failed, "rotated outputs can be captured");
    let (format, width, height, stride) = state.screencopy.buffer_info.expect("buffer event");
    // The buffer keeps the mode size; clients apply the wl_output transform.
    assert_eq!((width, height, stride), (320, 240, 320 * 4));
    let (mut file, buffer) = create_shm_buffer(&comp.runtime_dir, "rot.shm", state.shm.as_ref().unwrap(), &qh,
        width as i32, height as i32, format, [7, 7, 7, 7]);
    frame.copy(&buffer);
    wait_for_capture(&mut queue, &mut state);
    assert!(state.screencopy.ready && !state.screencopy.failed);
    let pixels = read_pixels(&mut file);
    let red = pixels.chunks_exact(4).filter(|pixel| *pixel == [0, 0, 255, 255]).count();
    assert!(red > 0, "the mapped window must be visible in the rotated capture");
    assert!(!pixels.chunks_exact(4).any(|pixel| pixel == [7, 7, 7, 7]), "every pixel is written");
    frame.destroy();

    // A logical region of the upright 240x320 output maps to a rotated buffer.
    state.screencopy = ScreencopyResult::default();
    let region = manager.capture_output_region(0, &output, 10, 20, 30, 100, &qh, ());
    queue.roundtrip(&mut state).unwrap();
    assert!(!state.screencopy.failed);
    let (_, width, height, _) = state.screencopy.buffer_info.expect("region buffer event");
    assert_eq!((width, height), (100, 30));
    region.destroy();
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

fn start_with_virtual_gamma() -> Compositor {
    Compositor::start_with_setup(&["--size", "640x480"], "window_animation_ms = 0
", |_, cmd| {
        cmd.env("MARSHMALLOW_VIRTUAL_GAMMA", "256");
    })
}

fn msg_outputs(comp: &Compositor) -> String {
    let out = Command::new(env!("CARGO_BIN_EXE_marshmallow-compositor"))
        .env("XDG_RUNTIME_DIR", &comp.runtime_dir)
        .env("WAYLAND_DISPLAY", comp.socket.file_name().expect("socket filename"))
        .args(["msg", "outputs"])
        .output()
        .expect("run msg outputs");
    assert!(out.status.success(), "msg outputs failed");
    String::from_utf8(out.stdout).unwrap()
}

/// A warm Night Light table: full red, attenuated green and blue.
fn warm_ramp_file(dir: &Path, name: &str) -> File {
    let path = dir.join(name);
    let mut file = File::create(&path).unwrap();
    let channel = |scale: u32| (0..256u32).flat_map(move |i| ((i * 257 * scale / 100) as u16).to_ne_bytes());
    let bytes: Vec<u8> = channel(100).chain(channel(80)).chain(channel(60)).collect();
    assert_eq!(bytes.len(), 256 * 3 * 2);
    file.write_all(&bytes).unwrap();
    File::open(&path).unwrap()
}

#[test]
fn gamma_control_applies_and_restores_ramp_over_wayland() {
    let comp = start_with_virtual_gamma();
    let (mut queue, mut state) = comp.connect();
    let qh = queue.handle();
    let initial = msg_outputs(&comp);
    assert!(initial.contains("\"gamma_size\":256") && initial.contains("\"gamma_active\":false"), "{initial}");

    let control = state
        .gamma_manager
        .as_ref()
        .expect("trusted client must see gamma manager")
        .get_gamma_control(state.output.as_ref().unwrap(), &qh, ());
    queue.roundtrip(&mut state).unwrap();
    assert_eq!(state.gamma_size, Some(256));
    assert!(!state.gamma_failed);

    let ramp = warm_ramp_file(&comp.runtime_dir, "warm.gamma");
    control.set_gamma(ramp.as_fd());
    queue.roundtrip(&mut state).unwrap();
    assert!(!state.gamma_failed);
    let active = msg_outputs(&comp);
    assert!(active.contains("\"gamma_active\":true"), "{active}");

    control.destroy();
    queue.roundtrip(&mut state).unwrap();
    let restored = msg_outputs(&comp);
    assert!(restored.contains("\"gamma_active\":false"), "{restored}");
}

#[test]
fn gamma_control_rejects_second_owner_and_hides_from_untrusted() {
    let comp = start_with_virtual_gamma();
    let (mut q1, mut s1) = comp.connect();
    let (mut q2, mut s2) = comp.connect();
    let qh1 = q1.handle();
    let qh2 = q2.handle();

    let _first = s1.gamma_manager.as_ref().unwrap().get_gamma_control(s1.output.as_ref().unwrap(), &qh1, ());
    q1.roundtrip(&mut s1).unwrap();
    assert_eq!(s1.gamma_size, Some(256));

    let _second = s2.gamma_manager.as_ref().unwrap().get_gamma_control(s2.output.as_ref().unwrap(), &qh2, ());
    q2.roundtrip(&mut s2).unwrap();
    assert!(s2.gamma_failed, "second owner must receive failed");
    assert_eq!(s2.gamma_size, None);
    q1.roundtrip(&mut s1).unwrap();
    assert!(!s1.gamma_failed, "first owner keeps its lease");

    let address = comp.runtime_dir.join("sandbox-wayland");
    let listener = std::os::unix::net::UnixListener::bind(&address).unwrap();
    let (close_fd, _keep) = UnixStream::pair().unwrap();
    let manager = s1.security_context_manager.as_ref().expect("security context manager");
    let context = manager.create_listener(listener.as_fd(), close_fd.as_fd(), &qh1, ());
    context.set_sandbox_engine("org.marshmallow.TestSandbox".into());
    context.commit();
    q1.roundtrip(&mut s1).unwrap();

    let (_q3, sandbox) = comp.connect_at(&address);
    assert!(sandbox.output.is_some(), "sandbox connection must work");
    assert!(sandbox.gamma_manager.is_none(), "untrusted client must not see gamma control");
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
        // Exercise the legacy solid-color bars; rounded glint is covered above.
        "corner_radius = 0\n",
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

    // Frame timing: the window's first frame is counted, and a reset starts a new window.
    let number_after = |json: &str, key: &str| -> u64 {
        let start = json.find(key).unwrap_or_else(|| panic!("{key} missing: {json}")) + key.len();
        json[start..].chars().take_while(char::is_ascii_digit).collect::<String>().parse()
            .unwrap_or_else(|_| panic!("{key} is not a number: {json}"))
    };
    // Let the measurement window grow well past one request's round trip.
    thread::sleep(Duration::from_millis(300));
    let deadline = Instant::now() + Duration::from_secs(5);
    let stats = loop {
        let stats = run_msg(&["stats"]);
        assert!(stats.contains("\"ok\":true") && stats.contains("\"outputs\":[{\"name\":"), "stats={stats}");
        if number_after(&stats, "\"frames\":") > 0 || Instant::now() > deadline {
            break stats;
        }
        thread::sleep(Duration::from_millis(50));
    };
    assert!(number_after(&stats, "\"frames\":") > 0, "no rendered frame counted: {stats}");
    assert!(stats.contains("\"hardware_timestamps\":false"), "headless has no vblank times: {stats}");
    assert!(stats.contains("\"render_ms\":{\"count\":"), "stats={stats}");
    let before = number_after(&stats, "\"window_ms\":");
    let reset = run_msg(&["stats", "reset"]);
    assert!(reset.contains("\"ok\":true"), "reset={reset}");
    let after = number_after(&run_msg(&["stats"]), "\"window_ms\":");
    assert!(after < before, "reset must start a new window: before={before} after={after}");

    let windows = run_msg(&["windows"]);
    assert!(windows.contains("\"app_id\":\"org.marshmallow.ipc\""), "windows={windows}");
    assert!(windows.contains("\"title\":\"IPC Test Window\""), "windows={windows}");

    let switch = run_msg(&["action", "workspace-2"]);
    assert!(switch.contains("\"ok\":true"), "switch={switch}");

    let status_after = run_msg(&["status"]);
    assert!(status_after.contains("\"workspace\":2"), "status_after={status_after}");

    let workspaces = run_msg(&["workspaces"]);
    assert!(workspaces.contains("\"number\":2,\"active\":true"), "workspaces={workspaces}");

    // The test config adds no bindings, so the live ones are the built-in ones.
    let binds = run_msg(&["binds"]);
    assert!(
        binds.starts_with("{\"ok\":true,\"binds\":[{\"keys\":\"Super+Q\",\"action\":\"close\",\"default\":true},"),
        "binds={binds}"
    );
    assert!(binds.contains("{\"keys\":\"Super+Return\",\"action\":\"spawn\",\"default\":true}"), "binds={binds}");
    assert!(binds.trim_end().ends_with("],\"super_tap\":null}"), "binds={binds}");

    // A headless session has no libinput device to list.
    let devices = run_msg(&["input-devices"]);
    assert_eq!(devices.trim_end(), "{\"ok\":true,\"devices\":[]}", "devices={devices}");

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
