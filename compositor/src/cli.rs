// SPDX-License-Identifier: GPL-3.0-or-later
//! Command-line options.

use std::{ffi::OsString, path::PathBuf, time::Duration};

pub const USAGE: &str = "\
usage: marshmallow-compositor [options]

  --backend winit|headless   winit: nested window in the current session (default)
                             headless: no window, CPU (pixman) rendering
  --config PATH              config file (default: $XDG_CONFIG_HOME/marshmallow/compositor.toml)
  --socket NAME              Wayland socket name (default: first free wayland-N)
  --size WxH                 output size in logical pixels (default 1280x800)
  --refresh-mhz RATE         headless refresh in millihertz (default 60000; 1000..1000000)
  --headless-output WxH@MILLIHZ  append a CPU virtual output to the right (repeatable)
  --screenshot-output INDEX  1-based output index (default 1)
  --vkms-output PATH CONNECTOR  experimental headless scanout on unused VKMS only
  --vkms-multi-output PATH A,B[,C]  live Wayland outputs on idle multi-connector VKMS
  --lease-output SOCKET CONNECTOR  explicitly offered host DRM lease, direct GLES scanout
  --native-output PATH|auto CONNECTOR|auto  libseat native KMS (requires native-session feature); auto also
                             lights up every other connected display and displays plugged in later
  --native-single-output     with --native-output auto, drive only the first connected display
  --native-multi-output PATH|auto A,B[,C]  same-GPU GBM multi-output (requires --native-gbm)
  --native-gbm               allocate scanout buffers using GBM (requires --native-output)
  --native-resume            opt-in VT suspend/resume with fresh KMS buffers
  --allow-active-takeover    accepted for compatibility; native output takes over fbcon/greeter CRTCs by default
  --require-idle-output      native only: refuse to start if the device already shows something (dedicated test seats)
  --transform TRANSFORM      output transform: normal, 90, 180, 270, flipped[-90|-180|-270]
  --xwayland-satellite       start external xwayland-satellite and propagate DISPLAY
  --input-device PATH        explicit evdev input path for native session (repeatable)
  --input-auto               discover and hotplug inputs on active seat (native only)
  --controller-device PATH   opt-in gamepad Overview navigation (native only; stable event-joystick symlink)
  --controller-stick-range MIN:MAX  optional calibrated ABS_X/Y range; default D-pad only
  --headless-gles            render headless scenes with offscreen EGL/GLES
  --vkms-direct              render directly into exported VKMS DMA-BUFs (requires GLES and VKMS)
  --render-node PATH|auto    exact EGL DRM render node (auto is native-only)
  --spawn COMMAND            run COMMAND with `sh -c` after start (repeatable)
  --no-autostart             ignore the config's autostart list (also skipped when
                             MARSHMALLOW_SESSION_SAFE_MODE=1)
  --check-config             validate config syntax and bindings, without starting a session
  --list-bindings            list configured keys/actions as TSV, without starting a session
  --exit-after SECONDS       quit after SECONDS
  --screenshot PATH          write the composited output to PATH (PNG)
  --screenshot-after SECONDS when to take the screenshot (default 3)
  --record PATH              experimental native WebM capture to a new file
  --record-for SECONDS       required recording duration (integer 1–60)
  --record-control           opt in to local recording requests (keyboard approval)
  --probe-drm PATH           read cached DRM topology and print an advisory CRTC plan
  --test-drm PATH CONNECTOR  run atomic TEST_ONLY for one connector on an idle DRM card
  --test-drm-multi PATH A,B[,C]  combined atomic TEST_ONLY for 2-8 idle outputs
  --verify-vkms-multi PATH A,B[,C]  real independent flips on idle VKMS only
  --verify-vkms PATH CONNECTOR  perform real page flips on an unused VKMS device only
  --group-profiles           read-only JSON inventory of default group profiles (standalone option)
  --group-control inspect NAME | save|launch|restore|auto-start|auto-poll|auto-cancel NAME WORKSPACE TARGET REVISION EPOCH
                             explicit profile IPC; use '-' for the unnamed slot
  --group-control overview WORKSPACE PAGE | navigate workspace|window|group SOURCE DEST TARGET EPOCH
                             explicit workspace overview and navigation (protocol v2)
  --group-control relocate window|group ACTIVE ORIGIN DEST TARGET EPOCH
                             move without switching workspace (protocol v3)
  --group-control search QUERY WORKSPACE FILTER PAGE
                             cross-workspace window search (protocol v4; 0 = all)
  --group-control catalog QUERY all|apps|groups|workspaces PAGE
                             live desktop catalog (protocol v5)
  msg [--socket NAME] status|outputs|windows|workspaces|binds|input-devices|reload|subscribe|stats|stats reset|action NAME
                             query or control a running compositor over its IPC socket
  -h, --help                 show this help
  -V, --version              show the version
";

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum BackendKind {
    Winit,
    Headless,
}

#[derive(Debug, Clone, PartialEq)]
pub struct Options {
    pub backend: BackendKind,
    pub config: Option<PathBuf>,
    pub socket: Option<String>,
    pub size: (i32, i32),
    pub headless_refresh: Option<i32>,
    pub extra_outputs: Vec<((i32, i32), i32)>,
    pub screenshot_output: usize,
    pub vkms_output: Option<(PathBuf, String)>,
    pub vkms_multi_output: Option<(PathBuf, Vec<String>)>,
    pub lease_output: Option<(PathBuf, String)>,
    pub native_output: Option<(PathBuf, String)>,
    pub native_multi_connectors: Vec<String>,
    pub native_gbm: bool,
    pub native_resume: bool,
    /// Explicit `--allow-active-takeover`. Taking over is already the native default.
    pub allow_active_takeover: bool,
    /// Opt-in diagnostic refusal of an already active CRTC/plane at first start.
    pub require_idle_output: bool,
    pub native_single_output: bool,
    pub transform: Option<smithay::utils::Transform>,
    pub xwayland_satellite: bool,
    pub input_devices: Vec<PathBuf>,
    pub input_auto: bool,
    pub controller_device: Option<PathBuf>,
    pub controller_stick_range: Option<(i32, i32)>,
    pub headless_gles: bool,
    pub vkms_direct: bool,
    pub render_node: Option<PathBuf>,
    pub spawn: Vec<String>,
    pub autostart: bool,
    pub exit_after: Option<Duration>,
    pub screenshot: Option<PathBuf>,
    pub screenshot_after: Duration,
    pub record: Option<PathBuf>,
    pub record_for: Option<u32>,
    pub record_control: bool,
}

impl Default for Options {
    fn default() -> Self {
        Self {
            backend: BackendKind::Winit,
            config: None,
            socket: None,
            size: (1280, 800),
            headless_refresh: None,
            extra_outputs: Vec::new(),
            screenshot_output: 1,
            vkms_output: None,
            vkms_multi_output: None,
            lease_output: None,
            native_output: None,
            native_multi_connectors: Vec::new(),
            native_gbm: false,
            native_resume: false,
            allow_active_takeover: false,
            require_idle_output: false,
            native_single_output: false,
            transform: None,
            xwayland_satellite: false,
            input_devices: Vec::new(),
            input_auto: false,
            controller_device: None,
            controller_stick_range: None,
            headless_gles: false,
            vkms_direct: false,
            render_node: None,
            spawn: Vec::new(),
            autostart: true,
            exit_after: None,
            screenshot: None,
            screenshot_after: Duration::from_secs(3),
            record: None,
            record_for: None,
            record_control: false,
        }
    }
}

impl Options {
    /// libseat grants the DRM device only to the active session, so the
    /// session owner takes over whatever fbcon, Plymouth or a greeter left
    /// on the CRTC. `--require-idle-output` keeps the old refusal for
    /// dedicated diagnostic seats. VT resume always takes over (see
    /// `HeadlessBackend::resume_native`): the output was ours before the switch.
    #[cfg_attr(not(feature = "native-session"), allow(dead_code))]
    pub fn native_takeover(&self) -> bool {
        !self.require_idle_output
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum InspectMode {
    Check,
    ListBindings,
}

#[derive(Debug, Clone, PartialEq)]
pub enum Command {
    Run(Options),
    ProbeDrm(PathBuf),
    TestDrm(PathBuf, String),
    TestDrmMulti(PathBuf, Vec<String>),
    VerifyVkmsMulti(PathBuf, Vec<String>),
    VerifyVkms(PathBuf, String),
    GroupProfiles,
    GroupControl(crate::group_control_client::Request),
    Msg { socket: Option<String>, request: crate::ipc::IpcRequest },
    Inspect { config: Option<PathBuf>, mode: InspectMode },
    Help,
    Version,
}

fn seconds(value: &str) -> Result<Duration, String> {
    value
        .parse::<f64>()
        .ok()
        .filter(|secs| secs.is_finite() && *secs >= 0.0 && *secs < 86_400.0 * 365.0)
        .map(Duration::from_secs_f64)
        .ok_or_else(|| format!("invalid number of seconds: {value:?}"))
}

fn size(value: &str) -> Result<(i32, i32), String> {
    let parsed = value.split_once(['x', 'X']).and_then(|(w, h)| {
        let w = w.parse::<i32>().ok()?;
        let h = h.parse::<i32>().ok()?;
        ((64..=16384).contains(&w) && (64..=16384).contains(&h)).then_some((w, h))
    });
    parsed.ok_or_else(|| format!("invalid size {value:?}, expected WxH between 64 and 16384"))
}

fn socket_name(value: &str) -> Result<String, String> {
    let valid = !value.is_empty()
        && value.len() <= 64
        && value
            .chars()
            .all(|c| c.is_ascii_alphanumeric() || matches!(c, '-' | '_' | '.'))
        && !value.starts_with('.');
    if valid {
        Ok(value.to_owned())
    } else {
        Err(format!("invalid socket name {value:?}"))
    }
}

fn connectors(value: &str) -> Result<Vec<String>, String> {
    let names: Vec<_> = value.split(',').map(str::to_owned).collect();
    if !(2..=8).contains(&names.len()) || names.iter().any(|name| name.is_empty() || name.len() > 64 || !name.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'-'))
        || names.iter().collect::<std::collections::HashSet<_>>().len() != names.len()
    {
        return Err("expected 2-8 distinct comma-separated connector names".into());
    }
    Ok(names)
}

pub fn parse<I>(args: I) -> Result<Command, String>
where
    I: IntoIterator<Item = OsString>,
{
    let args: Vec<_> = args.into_iter().collect();
    if args.first().is_some_and(|arg| arg == "--group-control") {
        return crate::group_control_client::parse(&args[1..]).map(Command::GroupControl);
    }
    if args.first().is_some_and(|arg| arg == "msg") {
        let mut iter = args[1..].iter();
        let mut socket = None;
        let mut rest = Vec::new();
        while let Some(arg) = iter.next() {
            let s = arg
                .to_str()
                .ok_or_else(|| format!("argument is not UTF-8: {arg:?}"))?;
            if s == "--socket" && rest.is_empty() && socket.is_none() {
                let name = iter
                    .next()
                    .and_then(|v| v.to_str())
                    .ok_or_else(|| "--socket needs a value".to_owned())?;
                socket = Some(socket_name(name)?);
            } else {
                rest.push(s.to_owned());
            }
        }
        let line = rest.join(" ");
        let request = crate::ipc::parse_request(&line)?;
        return Ok(Command::Msg { socket, request });
    }
    if args.len() == 1 && args[0] == "--group-profiles" { return Ok(Command::GroupProfiles); }
    if args.iter().any(|arg| arg == "--group-profiles") {
        return Err("--group-profiles must be used alone".into());
    }
    if args.iter().any(|arg| arg == "--check-config" || arg == "--list-bindings")
        && args.iter().any(|arg| matches!(arg.to_str(), Some("--probe-drm" | "--test-drm" | "--test-drm-multi" | "--verify-vkms" | "--verify-vkms-multi")))
    {
        return Err("configuration inspection only accepts --config".into());
    }
    let mut options = Options::default();
    let mut inspect = None;
    let mut run_option = false;
    let mut args = args.into_iter().peekable();
    if args.peek().is_some_and(|arg| arg == "--test-drm") {
        args.next();
        let device = args.next().filter(|value| !value.is_empty());
        let connector = args.next().and_then(|value| value.into_string().ok());
        return match (device, connector, args.next()) {
            (Some(path), Some(connector), None) if !connector.is_empty() => {
                Ok(Command::TestDrm(PathBuf::from(path), connector))
            }
            _ => Err("expected --test-drm PATH CONNECTOR".into()),
        };
    }
    while let Some(arg) = args.next() {
        let arg = arg
            .into_string()
            .map_err(|arg| format!("argument is not UTF-8: {arg:?}"))?;
        let mut value = |name: &str| -> Result<String, String> {
            args.next()
                .ok_or_else(|| format!("{name} needs a value"))?
                .into_string()
                .map_err(|value| format!("value of {name} is not UTF-8: {value:?}"))
        };
        if !matches!(arg.as_str(), "--config" | "--check-config" | "--list-bindings" | "-h" | "--help" | "-V" | "--version") {
            run_option = true;
        }
        match arg.as_str() {
            "-h" | "--help" => return Ok(Command::Help),
            "-V" | "--version" => return Ok(Command::Version),
            "--probe-drm" => return Ok(Command::ProbeDrm(PathBuf::from(value(&arg)?))),
            "--test-drm-multi" | "--verify-vkms-multi" => {
                let path = PathBuf::from(value(&arg)?);
                let names = connectors(&value(&arg)?)?;
                if args.next().is_some() { return Err("unexpected arguments after multi-output diagnostic".into()); }
                return Ok(if arg == "--test-drm-multi" { Command::TestDrmMulti(path, names) } else { Command::VerifyVkmsMulti(path, names) });
            }
            "--verify-vkms" => return Ok(Command::VerifyVkms(PathBuf::from(value(&arg)?), value(&arg)?)),
            "--backend" => {
                options.backend = match value(&arg)?.as_str() {
                    "winit" => BackendKind::Winit,
                    "headless" => BackendKind::Headless,
                    other => return Err(format!("unknown backend {other:?}")),
                }
            }
            "--config" => options.config = Some(PathBuf::from(value(&arg)?)),
            "--check-config" | "--list-bindings" => {
                if inspect.is_some() {
                    return Err("choose only one configuration inspection mode".into());
                }
                inspect = Some(if arg == "--check-config" { InspectMode::Check } else { InspectMode::ListBindings });
            }
            "--socket" => options.socket = Some(socket_name(&value(&arg)?)?),
            "--size" => options.size = size(&value(&arg)?)?,
            "--refresh-mhz" => {
                let raw = value(&arg)?;
                options.headless_refresh = Some(raw.parse::<i32>().ok()
                    .filter(|rate| (1_000..=1_000_000).contains(rate))
                    .ok_or_else(|| format!("invalid refresh {raw:?}, expected 1000..1000000 mHz"))?);
            }
            "--headless-output" => {
                let spec = value(&arg)?;
                let (dimensions, rate) = spec.split_once('@').ok_or("expected WxH@MILLIHZ")?;
                let refresh = rate.parse::<i32>().ok().filter(|rate| (1000..=1_000_000).contains(rate))
                    .ok_or("headless refresh must be 1000..1000000 mHz")?;
                options.extra_outputs.push((size(dimensions)?, refresh));
            }
            "--screenshot-output" => options.screenshot_output = value(&arg)?.parse().map_err(|_| "invalid screenshot output index")?,
            "--vkms-output" => options.vkms_output = Some((PathBuf::from(value(&arg)?), value(&arg)?)),
            "--vkms-multi-output" => options.vkms_multi_output = Some((PathBuf::from(value(&arg)?), connectors(&value(&arg)?)?)),
            "--lease-output" => options.lease_output = Some((PathBuf::from(value(&arg)?), value(&arg)?)),
            "--native-output" => {
                if options.native_output.is_some() { return Err("duplicate native output configuration".into()); }
                options.native_output = Some((PathBuf::from(value(&arg)?), value(&arg)?));
            }
            "--native-multi-output" => {
                if options.native_output.is_some() { return Err("duplicate native output configuration".into()); }
                let path = PathBuf::from(value(&arg)?);
                let names = connectors(&value(&arg)?)?;
                options.native_output = Some((path, names[0].clone()));
                options.native_multi_connectors = names;
            }
            "--native-gbm" => options.native_gbm = true,
            "--native-resume" => options.native_resume = true,
            "--allow-active-takeover" => options.allow_active_takeover = true,
            "--require-idle-output" => options.require_idle_output = true,
            "--native-single-output" => options.native_single_output = true,
            "--transform" => {
                options.transform = Some(crate::input_config::parse_output_transform(&value(&arg)?)?);
            }
            "--xwayland-satellite" => options.xwayland_satellite = true,
            "--input-device" => options.input_devices.push(PathBuf::from(value(&arg)?)),
            "--input-auto" => options.input_auto = true,
            "--controller-device" => {
                if options.controller_device.is_some() { return Err("duplicate controller device".into()); }
                let path = PathBuf::from(value(&arg)?);
                if !matches!(path.parent(), Some(parent) if parent == std::path::Path::new("/dev/input/by-id")
                    || parent == std::path::Path::new("/dev/input/by-path"))
                    || !path.file_name().and_then(|name| name.to_str()).is_some_and(|name| name.ends_with("-event-joystick")) {
                    return Err("--controller-device requires /dev/input/by-id or by-path/*-event-joystick".into());
                }
                options.controller_device = Some(path);
            }
            "--controller-stick-range" => {
                if options.controller_stick_range.is_some() { return Err("duplicate controller stick range".into()); }
                let raw = value(&arg)?;
                let (min, max) = raw.split_once(':').ok_or("expected MIN:MAX")?;
                let min = min.parse::<i32>().map_err(|_| "invalid stick minimum")?;
                let max = max.parse::<i32>().map_err(|_| "invalid stick maximum")?;
                if i64::from(max) - i64::from(min) < 8 { return Err("stick range must span at least 8 units".into()); }
                options.controller_stick_range = Some((min, max));
            }
            "--headless-gles" => options.headless_gles = true,
            "--vkms-direct" => options.vkms_direct = true,
            "--render-node" => options.render_node = Some(PathBuf::from(value(&arg)?)),
            "--spawn" => options.spawn.push(value(&arg)?),
            "--no-autostart" => options.autostart = false,
            "--exit-after" => options.exit_after = Some(seconds(&value(&arg)?)?),
            "--screenshot" => options.screenshot = Some(PathBuf::from(value(&arg)?)),
            "--screenshot-after" => options.screenshot_after = seconds(&value(&arg)?)?,
            "--record" => options.record = Some(PathBuf::from(value(&arg)?)),
            "--record-control" => options.record_control = true,
            "--record-for" => {
                options.record_for = Some(value(&arg)?.parse::<u32>().ok()
                    .filter(|seconds| (1..=60).contains(seconds))
                    .ok_or_else(|| "--record-for needs an integer from 1 to 60".to_owned())?);
            }
            other => return Err(format!("unknown option {other:?}")),
        }
    }
    if let Some(mode) = inspect {
        if run_option {
            return Err("configuration inspection only accepts --config".into());
        }
        return Ok(Command::Inspect { config: options.config, mode });
    }
    if options.vkms_output.is_some() && (options.backend != BackendKind::Headless || options.autostart) {
        return Err("--vkms-output requires --backend headless --no-autostart".into());
    }
    if options.headless_gles && options.backend != BackendKind::Headless {
        return Err("--headless-gles requires --backend headless".into());
    }
    if options.render_node.is_some() && !options.headless_gles {
        return Err("--render-node requires --headless-gles".into());
    }
    if options.vkms_direct && (!options.headless_gles || options.vkms_output.is_none()) {
        return Err("--vkms-direct requires --headless-gles and --vkms-output".into());
    }
    if let Some((socket, connector)) = &options.lease_output {
        if options.backend != BackendKind::Headless || options.autostart || !options.headless_gles
            || options.render_node.is_none() || options.vkms_output.is_some() || options.vkms_direct
            || !socket.is_absolute() || connector.is_empty()
        {
            return Err("--lease-output requires --backend headless --no-autostart --headless-gles --render-node PATH and an absolute host socket; cannot combine with VKMS".into());
        }
    }
    if let Some((path, connector)) = &options.native_output {
        // The native output is the real login session, so the config's
        // autostart list runs there (the VKMS and lease test outputs still refuse it).
        if options.backend != BackendKind::Headless || !options.headless_gles
            || options.render_node.is_none() || options.vkms_output.is_some() || options.lease_output.is_some()
            || options.vkms_direct || (!path.is_absolute() && path != std::path::Path::new("auto")) || connector.is_empty()
        {
            return Err("--native-output requires --backend headless --headless-gles --render-node PATH and an absolute DRM device or auto; cannot combine with VKMS or lease".into());
        }
    } else if !options.input_devices.is_empty() || options.input_auto || options.controller_device.is_some() {
        return Err("native input options require --native-output".into());
    }
    if options.controller_stick_range.is_some() && options.controller_device.is_none() {
        return Err("--controller-stick-range requires --controller-device".into());
    }
    if options.input_auto && !options.input_devices.is_empty() {
        return Err("--input-auto cannot combine with --input-device".into());
    }
    if options.render_node.as_deref() == Some(std::path::Path::new("auto")) && options.native_output.is_none() {
        return Err("--render-node auto requires --native-output".into());
    }
    if options.input_devices.iter().any(|path| !path.is_absolute()) {
        return Err("--input-device requires an absolute evdev path".into());
    }
    if options.native_gbm && options.native_output.is_none() {
        return Err("--native-gbm requires --native-output".into());
    }
    if !options.native_multi_connectors.is_empty() && !options.native_gbm {
        return Err("native multi-output requires --native-gbm".into());
    }
    if options.native_single_output && (options.native_output.is_none() || !options.native_multi_connectors.is_empty()) {
        return Err("--native-single-output requires --native-output and conflicts with --native-multi-output".into());
    }
    if options.native_resume && options.native_output.is_none() {
        return Err("--native-resume requires --native-output".into());
    }
    if options.allow_active_takeover && options.native_output.is_none() {
        return Err("--allow-active-takeover requires --native-output".into());
    }
    if options.require_idle_output && options.native_output.is_none() {
        return Err("--require-idle-output requires --native-output".into());
    }
    if options.require_idle_output && options.allow_active_takeover {
        return Err("--require-idle-output cannot combine with --allow-active-takeover".into());
    }
    if !options.extra_outputs.is_empty() {
        if options.backend != BackendKind::Headless || options.headless_gles || options.native_output.is_some()
            || options.vkms_output.is_some() || options.lease_output.is_some()
        {
            return Err("--headless-output currently requires CPU-only headless rendering".into());
        }
        let pixels = u64::try_from(options.size.0).unwrap_or_default() * u64::try_from(options.size.1).unwrap_or_default()
            + options.extra_outputs.iter().map(|((w,h),_)| (*w as u64) * (*h as u64)).sum::<u64>();
        if options.extra_outputs.len() > 7 || pixels > 32 * 1024 * 1024 {
            return Err("virtual outputs limited to 8 total and 32 megapixels".into());
        }
    }
    if let Some((path, _)) = &options.vkms_multi_output {
        if options.backend != BackendKind::Headless || options.autostart || options.headless_gles
            || options.vkms_output.is_some() || options.native_output.is_some() || options.lease_output.is_some()
            || !options.extra_outputs.is_empty() || !path.is_absolute()
        {
            return Err("--vkms-multi-output requires CPU headless --no-autostart, an absolute device path, and no other output options".into());
        }
    }
    let output_count = if options.native_multi_connectors.is_empty() {
        options.vkms_multi_output.as_ref().map_or(options.extra_outputs.len() + 1, |(_, names)| names.len())
    } else { options.native_multi_connectors.len() };
    if options.screenshot_output == 0 || options.screenshot_output > output_count
        || (options.screenshot_output != 1 && options.screenshot.is_none()) {
        return Err("invalid screenshot output index or missing screenshot path".into());
    }
    if options.headless_refresh.is_some() && options.backend != BackendKind::Headless {
        return Err("--refresh-mhz is only supported by the headless backend".into());
    }
    if options.record.is_some() != options.record_for.is_some() {
        return Err("--record and --record-for must be used together".into());
    }
    if options.record.is_some() && options.screenshot.is_some() {
        return Err("--record cannot be combined with --screenshot".into());
    }
    if options.record_control && (options.record.is_some() || options.screenshot.is_some()) {
        return Err("--record-control cannot be combined with startup capture".into());
    }
    Ok(Command::Run(options))
}

/// Whether a native session drives displays beyond the primary one: every
/// display connected at startup and every display plugged in later. Naming
/// one connector keeps the session on that display; `auto` or an explicit
/// multi-output list adopts the others unless `--native-single-output`.
#[cfg_attr(not(feature = "native-session"), allow(dead_code))]
pub fn adopts_connected_displays(connector: &str, multi_output: bool, single_output: bool) -> bool {
    !single_output && (multi_output || connector == "auto")
}

#[cfg(test)]
mod tests {
    use super::*;

    fn run(args: &[&str]) -> Result<Options, String> {
        match parse(args.iter().map(OsString::from))? {
            Command::Run(options) => Ok(options),
            other => Err(format!("unexpected {other:?}")),
        }
    }

    #[test]
    fn native_multi_output_requires_gbm_and_supports_resume() {
        let args = ["--backend", "headless", "--no-autostart", "--headless-gles", "--render-node", "auto", "--native-multi-output", "auto", "DP-1,HDMI-A-1", "--native-gbm", "--input-auto"];
        let parsed = run(&args).unwrap();
        assert_eq!(parsed.native_multi_connectors, vec!["DP-1", "HDMI-A-1"]);
        assert!(run(&args[..args.len()-2]).is_err());
        let mut resume = args.to_vec();
        resume.push("--native-resume");
        assert!(run(&resume).unwrap().native_resume);
        let mut single = args.to_vec();
        single.push("--native-single-output");
        assert!(run(&single).is_err());
        let mut duplicate = args.to_vec();
        duplicate.extend(["--native-output", "auto", "DP-1"]);
        assert!(run(&duplicate).is_err());
    }

    #[test]
    fn live_multi_vkms_is_opt_in_and_exclusive() {
        let args = ["--backend", "headless", "--no-autostart", "--vkms-multi-output", "/dev/dri/card1", "Virtual-1,Virtual-2"];
        assert_eq!(run(&args).unwrap().vkms_multi_output.unwrap().1.len(), 2);
        assert!(run(&["--vkms-multi-output", "/dev/dri/card1", "Virtual-1,Virtual-2"]).is_err());
        let mut conflict = args.to_vec();
        conflict.extend(["--headless-output", "800x600@60000"]);
        assert!(run(&conflict).is_err());
        let mut capture = args.to_vec();
        capture.extend(["--screenshot", "/tmp/output.png", "--screenshot-output", "2"]);
        assert!(run(&capture).is_ok());
    }

    #[test]
    fn multi_output_diagnostics_require_distinct_connector_list() {
        let parse_args = |args: &[&str]| parse(args.iter().map(OsString::from));
        assert_eq!(parse_args(&["--test-drm-multi", "/dev/dri/card1", "DP-1,HDMI-A-1"]),
            Ok(Command::TestDrmMulti(PathBuf::from("/dev/dri/card1"), vec!["DP-1".into(), "HDMI-A-1".into()])));
        assert!(matches!(parse_args(&["--verify-vkms-multi", "/dev/dri/card1", "Virtual-1,Virtual-2"]), Ok(Command::VerifyVkmsMulti(_, _))));
        for invalid in ["DP-1", "DP-1,DP-1", "DP-1,", "DP-1, HDMI-A-1", "a,b,c,d,e,f,g,h,i"] {
            assert!(parse_args(&["--test-drm-multi", "/dev/dri/card1", invalid]).is_err());
        }
        assert!(parse_args(&["--verify-vkms-multi", "/dev/dri/card1", "Virtual-1,Virtual-2", "--spawn"]).is_err());
    }

    #[test]
    fn virtual_outputs_require_cpu_headless_and_valid_rates() {
        let args = ["--backend", "headless", "--headless-output", "800x600@144000", "--headless-output", "640x480@59940"];
        assert_eq!(run(&args).unwrap().extra_outputs, vec![((800,600),144000),((640,480),59940)]);
        assert!(run(&["--headless-output", "800x600@144000"]).is_err());
        assert!(run(&["--backend", "headless", "--headless-output", "800x600@0"]).is_err());
        assert!(run(&["--backend", "headless", "--headless-gles", "--headless-output", "800x600@60000"]).is_err());
        assert!(run(&["--backend", "headless", "--headless-output", "16384x16384@60000"]).is_err());
        assert!(run(&["--screenshot-output", "2"]).is_err());
    }

    #[test]
    fn recording_options_require_a_bounded_duration_and_exclude_other_capture() {
        assert!(run(&["--record", "test.webm", "--record-for", "60"]).is_ok());
        assert!(run(&["--record-control"]).is_ok());
        for args in [
            vec!["--record", "test.webm"],
            vec!["--record-for", "1"],
            vec!["--record", "test.webm", "--record-for", "0"],
            vec!["--record", "test.webm", "--record-for", "61"],
            vec!["--record", "test.webm", "--record-for", "1.5"],
            vec!["--record", "test.webm", "--record-for", "1", "--screenshot", "test.png"],
            vec!["--record-control", "--screenshot", "test.png"],
            vec!["--record-control", "--record", "test.webm", "--record-for", "1"],
        ] {
            assert!(run(&args).is_err(), "accepted {args:?}");
        }
    }

    #[test]
    fn headless_refresh_accepts_fractional_hz_as_integer_millihertz() {
        assert_eq!(run(&["--refresh-mhz", "59940", "--backend", "headless"]).map(|o| o.headless_refresh), Ok(Some(59_940)));
        assert_eq!(run(&["--backend", "headless", "--refresh-mhz", "240000"]).map(|o| o.headless_refresh), Ok(Some(240_000)));
        assert!(run(&["--refresh-mhz", "144000"]).is_err());
        assert!(run(&["--backend", "headless", "--refresh-mhz", "0"]).is_err());
        assert!(run(&["--backend", "headless", "--refresh-mhz", "1000001"]).is_err());
    }

    #[test]
    fn drm_probe_requires_a_path_and_is_a_separate_command() {
        let fixture_card = "fixture/card0";
        assert_eq!(
            parse(["--probe-drm", fixture_card].iter().map(OsString::from)),
            Ok(Command::ProbeDrm(PathBuf::from(fixture_card))),
        );
        assert!(parse(["--probe-drm"].iter().map(OsString::from)).is_err());
    }

    #[test]
    fn test_drm_requires_an_explicit_device_and_connector() {
        let parsed = parse(["--test-drm", "fixture/card0", "Virtual-1"].iter().map(OsString::from));
        assert_eq!(
            parsed,
            Ok(Command::TestDrm(PathBuf::from("fixture/card0"), "Virtual-1".into()))
        );
        assert!(parse(["--test-drm", "fixture/card0"].iter().map(OsString::from)).is_err());
        assert!(parse(["--test-drm"].iter().map(OsString::from)).is_err());
        assert!(parse(["--test-drm", "fixture/card0", ""].iter().map(OsString::from)).is_err());
        assert!(parse(["--test-drm", "fixture/card0", "Virtual-1", "--backend", "winit"].iter().map(OsString::from)).is_err());
        assert!(parse(["--no-autostart", "--test-drm", "fixture/card0", "Virtual-1"].iter().map(OsString::from)).is_err());
    }

    #[test]
    fn group_profile_inventory_is_standalone() {
        assert_eq!(parse(["--group-profiles"].iter().map(OsString::from)),Ok(Command::GroupProfiles));
        assert!(parse(["--group-profiles","--spawn","bad"].iter().map(OsString::from)).is_err());
        assert!(parse(["--config","test","--group-profiles"].iter().map(OsString::from)).is_err());
    }

    #[test]
    fn group_control_routes_profile_and_auto_restore_requests() {
        use crate::group_control_client::Request;

        assert_eq!(
            parse(["--group-control", "inspect", "-"].iter().map(OsString::from)),
            Ok(Command::GroupControl(Request::Inspect(String::new())))
        );
        for operation in ["save", "launch", "restore", "auto-start", "auto-poll", "auto-cancel"] {
            assert_eq!(
                parse([
                    "--group-control", operation, "dev", "3", "0011223344556677",
                    "0123456789abcdef", "fedcba9876543210",
                ].iter().map(OsString::from)),
                Ok(Command::GroupControl(Request::Execute {
                    operation: operation.into(),
                    profile: "dev".into(),
                    workspace: 3,
                    target: "0011223344556677".into(),
                    revision: "0123456789abcdef".into(),
                    epoch: "fedcba9876543210".into(),
                }))
            );
        }
    }

    #[test]
    fn group_control_rejects_startup_and_diagnostic_option_mixing() {
        for args in [
            vec!["--group-control"],
            vec!["--group-control", "inspect", "-", "--record-control"],
            vec!["--group-control", "inspect", "-", "--probe-drm", "fixture/card0"],
            vec!["--record-control", "--group-control", "inspect", "-"],
        ] {
            assert!(parse(args.iter().map(OsString::from)).is_err(), "accepted {args:?}");
        }
    }

    #[test]
    fn inspection_accepts_config_in_either_order_and_no_run_options() {
        for args in [
            ["--list-bindings", "--config", "custom.toml"],
            ["--config", "custom.toml", "--list-bindings"],
        ] {
            assert_eq!(parse(args.iter().map(OsString::from)), Ok(Command::Inspect {
                config: Some(PathBuf::from("custom.toml")), mode: InspectMode::ListBindings,
            }));
        }
        assert_eq!(parse(["--check-config"].iter().map(OsString::from)),
                   Ok(Command::Inspect { config: None, mode: InspectMode::Check }));
        for args in [
            vec!["--check-config", "--list-bindings"],
            vec!["--check-config", "--record-control"],
            vec!["--record-control", "--list-bindings"],
            vec!["--list-bindings", "--probe-drm", "fixture/card0"],
            vec!["--probe-drm", "fixture/card0", "--check-config"],
            vec!["--check-config", "--test-drm", "fixture/card0", "Virtual-1"],
            vec!["--test-drm", "fixture/card0", "Virtual-1", "--list-bindings"],
            vec!["--list-bindings", "--group-control", "catalog", "", "all", "0"],

            vec!["--list-bindings", "--spawn", "ignored"],
            vec!["--size", "800x600", "--check-config"],
        ] {
            assert!(parse(args.iter().map(OsString::from)).is_err());
        }
    }

    #[test]
    fn no_arguments_give_defaults() {
        assert_eq!(run(&[]), Ok(Options::default()));
    }

    #[test]
    fn headless_backend_is_selectable() {
        assert_eq!(
            run(&["--backend", "headless"]).map(|o| o.backend),
            Ok(BackendKind::Headless)
        );
    }

    #[test]
    fn exit_after_accepts_fractions() {
        assert_eq!(
            run(&["--exit-after", "1.5"]).map(|o| o.exit_after),
            Ok(Some(Duration::from_millis(1500)))
        );
    }

    #[test]
    fn negative_seconds_are_rejected() {
        assert!(run(&["--exit-after", "-1"]).is_err());
    }

    #[test]
    fn size_is_parsed() {
        assert_eq!(run(&["--size", "800x600"]).map(|o| o.size), Ok((800, 600)));
    }

    #[test]
    fn tiny_size_is_rejected() {
        assert!(run(&["--size", "10x10"]).is_err());
    }

    #[test]
    fn socket_name_with_slash_is_rejected() {
        assert!(run(&["--socket", "../evil"]).is_err());
    }

    #[test]
    fn spawn_is_repeatable() {
        assert_eq!(
            run(&["--spawn", "a", "--spawn", "b"]).map(|o| o.spawn),
            Ok(vec!["a".to_owned(), "b".to_owned()])
        );
    }

    #[test]
    fn missing_value_is_an_error() {
        assert!(run(&["--screenshot"]).is_err());
    }

    #[test]
    fn unknown_option_is_an_error() {
        assert!(run(&["--frobnicate"]).is_err());
    }

    #[test]
    fn native_output_takes_over_active_display_unless_idle_is_required() {
        let base = ["--backend", "headless", "--no-autostart", "--headless-gles", "--render-node", "auto", "--native-output", "auto", "auto", "--native-resume"];
        // The login launcher's plain arguments must start over fbcon or a greeter.
        assert!(run(&base).unwrap().native_takeover());
        let mut explicit = base.to_vec();
        explicit.push("--allow-active-takeover");
        assert!(run(&explicit).unwrap().native_takeover());
        let mut idle = base.to_vec();
        idle.push("--require-idle-output");
        assert!(!run(&idle).unwrap().native_takeover());
        let mut conflict = idle.clone();
        conflict.push("--allow-active-takeover");
        assert!(run(&conflict).is_err());
        assert!(run(&["--require-idle-output"]).is_err());
        assert!(run(&["--allow-active-takeover"]).is_err());
    }

    #[test]
    fn native_resume_is_explicit_and_native_only() {
        assert!(!Options::default().native_resume);
        assert!(run(&["--native-resume"]).is_err());
        assert!(run(&["--backend", "headless", "--no-autostart", "--headless-gles", "--render-node", "auto", "--native-output", "auto", "DP-1", "--native-resume"]).unwrap().native_resume);
    }

    #[test]
    fn controller_navigation_is_explicit_native_only_and_calibration_is_validated() {
        assert!(Options::default().controller_device.is_none());
        assert!(run(&["--controller-device", "/dev/input/event1"]).is_err());
        let base = ["--backend", "headless", "--no-autostart", "--headless-gles", "--render-node", "auto", "--native-output", "auto", "DP-1"];
        let mut args = base.to_vec();
        args.extend(["--controller-stick-range", "-32768:32767"]);
        assert!(run(&args).is_err());
        args.extend(["--controller-device", "/dev/input/by-id/usb-pad-event-joystick"]);
        let parsed = run(&args).unwrap();
        assert_eq!(parsed.controller_stick_range, Some((-32768, 32767)));
        for invalid in ["2:1", "0:7", "x:10", "1:2:3"] {
            let mut args = base.to_vec();
            args.extend(["--controller-device", "/dev/input/by-id/usb-pad-event-joystick", "--controller-stick-range", invalid]);
            assert!(run(&args).is_err());
        }
        let mut args = base.to_vec();
        args.extend(["--controller-device", "event1"]);
        assert!(run(&args).is_err());
        let mut args = base.to_vec();
        args.extend(["--controller-device", "/dev/input/event1"]);
        assert!(run(&args).is_err());
    }

    #[test]
    fn native_discovery_is_opt_in_and_exclusive() {
        let args = ["--backend", "headless", "--no-autostart", "--headless-gles", "--render-node", "auto", "--native-output", "auto", "DP-1", "--input-auto"];
        let parsed = run(&args).unwrap();
        assert!(parsed.input_auto);
        assert_eq!(parsed.native_output.unwrap().0, PathBuf::from("auto"));
        let mut conflict = args.to_vec();
        conflict.extend(["--input-device", "/dev/input/event1"]);
        assert!(run(&conflict).is_err());
        assert!(run(&["--input-auto"]).is_err());
        assert!(run(&["--backend", "headless", "--headless-gles", "--render-node", "auto"]).is_err());
    }

    #[test]
    fn gbm_is_explicit_and_native_only() {
        assert!(!Options::default().native_gbm);
        assert!(run(&["--native-gbm"]).is_err());
        assert!(run(&["--backend", "headless", "--no-autostart", "--headless-gles", "--vkms-output", "/dev/dri/card1", "Virtual-1", "--native-gbm"]).is_err());
        assert!(run(&["--backend", "headless", "--no-autostart", "--headless-gles", "--render-node", "/dev/dri/renderD128", "--native-output", "/dev/dri/card0", "DP-1", "--native-gbm"]).unwrap().native_gbm);
    }

    #[test]
    fn native_session_is_explicit_and_exclusive() {
        let base = ["--backend", "headless", "--no-autostart", "--headless-gles", "--render-node", "/dev/dri/renderD128"];
        let mut args = base.to_vec();
        args.extend(["--native-output", "/dev/dri/card0", "DP-1", "--input-device", "/dev/input/event1", "--input-device", "/dev/input/event2"]);
        let options = run(&args).unwrap();
        assert_eq!(options.input_devices.len(), 2);
        assert_eq!(options.native_output, Some((PathBuf::from("/dev/dri/card0"), "DP-1".into())));
        assert!(run(&["--native-output", "/dev/dri/card0", "DP-1"]).is_err());
        assert!(run(&["--input-device", "/dev/input/event1"]).is_err());
        args.extend(["--lease-output", "/run/user/1000/wayland-0", "DP-1"]);
        assert!(run(&args).is_err());
        let mut invalid = base.to_vec();
        invalid.extend(["--native-output", "/dev/dri/card0", "DP-1", "--input-device", "event1"]);
        assert!(run(&invalid).is_err());
    }

    #[test]
    fn native_session_keeps_config_autostart_unless_disabled() {
        // The login session runs the config's autostart list; test outputs still refuse it.
        let native = ["--backend", "headless", "--headless-gles", "--render-node", "auto", "--native-output", "auto", "auto",
            "--native-gbm", "--input-auto", "--native-resume"];
        assert!(run(&native).unwrap().autostart);
        let mut disabled = native.to_vec();
        disabled.push("--no-autostart");
        assert!(!run(&disabled).unwrap().autostart);
        assert!(run(&["--backend", "headless", "--vkms-output", "/dev/dri/card1", "Virtual-1"]).is_err());
        assert!(run(&["--backend", "headless", "--headless-gles", "--render-node", "/dev/dri/renderD128",
            "--lease-output", "/run/user/1000/wayland-0", "DP-1"]).is_err());
    }

    #[test]
    fn lease_requires_explicit_host_and_render_device() {
        let base = ["--backend", "headless", "--no-autostart", "--headless-gles", "--render-node", "/dev/dri/renderD128"];
        let mut args = base.to_vec();
        args.extend(["--lease-output", "/run/user/1000/wayland-0", "DP-1"]);
        assert_eq!(run(&args).unwrap().lease_output, Some((PathBuf::from("/run/user/1000/wayland-0"), "DP-1".into())));
        assert!(run(&["--lease-output", "/run/user/1000/wayland-0", "DP-1"]).is_err());
        args.extend(["--vkms-output", "/dev/dri/card1", "Virtual-1"]);
        assert!(run(&args).is_err());
        let mut relative = base.to_vec();
        relative.extend(["--lease-output", "wayland-0", "DP-1"]);
        assert!(run(&relative).is_err());
    }

    #[test]
    fn direct_rendering_is_explicit_and_requires_gles_and_vkms() {
        assert!(run(&["--vkms-direct"]).is_err());
        assert!(run(&["--backend", "headless", "--headless-gles", "--vkms-direct"]).is_err());
        assert!(run(&["--backend", "headless", "--no-autostart", "--vkms-output", "/dev/dri/card1", "Virtual-1", "--vkms-direct"]).is_err());
        let args = ["--backend", "headless", "--no-autostart", "--vkms-output", "/dev/dri/card1", "Virtual-1", "--headless-gles", "--vkms-direct"];
        assert!(run(&args).unwrap().vkms_direct);
        assert!(!Options::default().vkms_direct);
    }

    #[test]
    fn gles_requires_headless_and_render_node_requires_gles() {
        assert!(run(&["--headless-gles"]).is_err());
        assert!(run(&["--backend", "headless", "--render-node", "/dev/dri/renderD128"]).is_err());
        assert_eq!(run(&["--backend", "headless", "--headless-gles", "--render-node", "/dev/dri/renderD128"]).map(|o| o.render_node),
            Ok(Some(PathBuf::from("/dev/dri/renderD128"))));
        assert!(run(&["--backend", "headless", "--headless-gles"]).unwrap().headless_gles);
    }

    #[test]
    fn vkms_output_requires_explicit_headless_test_session() {
        assert_eq!(
            run(&["--backend", "headless", "--no-autostart", "--vkms-output", "/dev/dri/card1", "Virtual-1"]).map(|o| o.vkms_output),
            Ok(Some((PathBuf::from("/dev/dri/card1"), "Virtual-1".into())))
        );
        assert!(run(&["--vkms-output", "/dev/dri/card1", "Virtual-1"]).is_err());
        assert!(run(&["--backend", "headless", "--vkms-output", "/dev/dri/card1", "Virtual-1"]).is_err());
        assert!(run(&["--backend", "headless", "--no-autostart", "--vkms-output", "/dev/dri/card1"]).is_err());
    }

    #[test]
    fn vkms_verification_requires_an_explicit_device_and_connector() {
        assert_eq!(
            parse(["--verify-vkms", "/dev/dri/card1", "Virtual-1"].iter().map(OsString::from)),
            Ok(Command::VerifyVkms(PathBuf::from("/dev/dri/card1"), "Virtual-1".into()))
        );
        assert!(parse(["--verify-vkms", "/dev/dri/card1"].iter().map(OsString::from)).is_err());
    }

    #[test]
    fn drm_test_requires_an_explicit_connector() {
        assert_eq!(
            parse(["--test-drm", "/dev/dri/card0", "DP-1"].iter().map(OsString::from)),
            Ok(Command::TestDrm(PathBuf::from("/dev/dri/card0"), "DP-1".into()))
        );
        assert!(parse(["--test-drm", "/dev/dri/card0"].iter().map(OsString::from)).is_err());
    }

    #[test]
    fn drm_probe_is_a_separate_command() {
        assert_eq!(
            parse(["--probe-drm", "/dev/dri/card0"].iter().map(OsString::from)),
            Ok(Command::ProbeDrm(PathBuf::from("/dev/dri/card0")))
        );
        assert!(parse(["--probe-drm"].iter().map(OsString::from)).is_err());
    }

    #[test]
    fn help_wins_over_other_options() {
        assert_eq!(
            parse(["--help"].iter().map(OsString::from)),
            Ok(Command::Help)
        );
    }

    #[test]
    fn auto_connector_adopts_every_display_unless_single_output() {
        assert!(adopts_connected_displays("auto", false, false));
        assert!(adopts_connected_displays("DP-1", true, false));
        assert!(!adopts_connected_displays("DP-1", false, false));
        assert!(!adopts_connected_displays("auto", false, true));
        let args = ["--backend", "headless", "--no-autostart", "--headless-gles", "--render-node", "auto",
            "--native-output", "auto", "auto", "--native-gbm", "--input-auto", "--native-resume", "--native-single-output"];
        assert!(run(&args).unwrap().native_single_output);
        assert!(run(&["--backend", "headless", "--native-single-output"]).is_err());
    }
}
