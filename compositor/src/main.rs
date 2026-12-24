// SPDX-License-Identifier: GPL-3.0-or-later
//! Marshmallow compositor, stage 0: a Smithay-based floating Wayland
//! compositor that runs nested (winit) or headless.

#![deny(unsafe_code)]

mod a11y_dbus;
mod a11y_keyboard;
mod a11y_keys;
mod activation;
mod app_icons;
mod backend;
mod binds;
mod cli;
mod config;
mod cursor_config;
#[cfg(any(feature = "native-session", test))]
mod controller;
#[cfg(feature = "native-session")]
mod controller_device;
mod drm_lease;
mod drm_probe;
mod focus_ring;
mod frame_barriers;
mod frame_stats;
mod wallpaper;
#[cfg(feature = "native-session")]
mod gbm_scanout;
mod grabs;
mod handlers;
mod input;
mod input_config;
mod input_mapping;
mod input_state;
mod ipc;
#[cfg(feature = "native-session")]
mod native_session;
mod output_config;
mod overview;
mod overview_text;
mod overview_skin;
mod pointer_constraints;
mod client_gestures;
mod tablet_input;
mod physical_touches;
mod render;
mod quit_offer;
mod recording;
mod recording_control;
mod recording_lease;
mod reduced_motion;
mod reload;
mod shell;
mod sleep_watch;
mod screen_reader;
mod snapshot;
mod backdrop_blur;
mod spawn;
mod state;
mod switcher;
mod osd;
mod osk_avoid;
mod hot_corner;
mod zoom;
mod ssd;
mod toplevel_icon;
mod touch;
mod wm;
mod xcursor;
mod xwayland;
mod zone_profile;
mod group_session;
mod group_inventory;
mod group_control_client;
mod group_auto_restore;
mod group_overview;
mod window_effects;
mod window_rules;
mod window_search;
mod desktop_catalog;

#[cfg(test)]
mod test_support;

use std::{io::IsTerminal, process::ExitCode, time::Duration};

use smithay::reexports::{
    calloop::{
        timer::{TimeoutAction, Timer},
        EventLoop,
    },
    wayland_server::Display,
};
use tracing::{error, info, warn};
use tracing_subscriber::EnvFilter;

use crate::{
    backend::Backend,
    cli::{BackendKind, Command, InspectMode, Options},
    state::{InitParams, State},
};

/// Default log filter: our own info messages, only warnings from libraries.
const DEFAULT_LOG_FILTER: &str = "warn,marshmallow_compositor=info";

fn main() -> ExitCode {
    let options = match cli::parse(std::env::args_os().skip(1)) {
        Ok(Command::Run(options)) => options,
        Ok(Command::GroupControl(request)) => {
            println!("{}", group_control_client::run(request));
            return ExitCode::SUCCESS;
        }
        Ok(Command::Msg { socket, request: ipc::IpcRequest::Subscribe }) => {
            return match ipc::default_socket_path(socket.as_deref()).and_then(|path| {
                ipc::subscribe_stream(&path, |line| {
                    // println! would panic on a closed pipe; stop streaming instead.
                    let mut out = std::io::stdout().lock();
                    std::io::Write::write_all(&mut out, format!("{line}\n").as_bytes())
                        .and_then(|()| std::io::Write::flush(&mut out))
                        .is_ok()
                })
            }) {
                Ok(()) => ExitCode::SUCCESS,
                Err(err) => {
                    eprintln!("marshmallow-compositor msg: {err}");
                    ExitCode::FAILURE
                }
            };
        }
        Ok(Command::Msg { socket, request }) => {
            return match ipc::default_socket_path(socket.as_deref())
                .and_then(|path| ipc::send_request(&path, &request))
            {
                Ok(reply) => {
                    println!("{reply}");
                    ExitCode::SUCCESS
                }
                Err(err) => {
                    eprintln!("marshmallow-compositor msg: {err}");
                    ExitCode::FAILURE
                }
            };
        }
        Ok(Command::GroupProfiles) => {
            println!("{}", group_inventory::default_inventory());
            return ExitCode::SUCCESS;
        }
        Ok(Command::VerifyVkms(path, connector)) => {
            return match drm_probe::verify_vkms(&path, &connector) {
                Ok(()) => ExitCode::SUCCESS,
                Err(err) => { eprintln!("VKMS verification {} {connector}: {err}", path.display()); ExitCode::FAILURE }
            };
        }
        Ok(Command::TestDrmMulti(path, connectors)) => {
            return match drm_probe::test_multi_atomic(&path, &connectors) {
                Ok(()) => ExitCode::SUCCESS,
                Err(err) => { eprintln!("multi-output DRM TEST_ONLY {}: {err}", path.display()); ExitCode::FAILURE }
            };
        }
        Ok(Command::VerifyVkmsMulti(path, connectors)) => {
            return match drm_probe::verify_multi_vkms(&path, &connectors) {
                Ok(()) => ExitCode::SUCCESS,
                Err(err) => { eprintln!("multi-output VKMS verification {}: {err}", path.display()); ExitCode::FAILURE }
            };
        }
        Ok(Command::ProbeDrm(path)) => {
            return match drm_probe::probe(&path) {
                Ok(()) => ExitCode::SUCCESS,
                Err(err) => {
                    eprintln!("DRM probe {}: {err}", path.display());
                    ExitCode::FAILURE
                }
            };
        }
        Ok(Command::TestDrm(path, connector)) => {
            return match drm_probe::test_atomic(&path, &connector) {
                Ok(()) => ExitCode::SUCCESS,
                Err(err) => {
                    eprintln!("DRM atomic test {} {connector}: {err}", path.display());
                    ExitCode::FAILURE
                }
            };
        }
        Ok(Command::Inspect { config, mode }) => {
            let result = match config {
                Some(path) => std::fs::read_to_string(&path)
                    .map_err(|err| config::ConfigError::Read(format!("{}: {err}", path.display())))
                    .and_then(|text| config::parse(&text)),
                None => config::default_path().map_or_else(
                    || Ok(config::Config::default()), |path| config::load(&path)),
            };
            return match result {
                Ok(config) => {
                    match mode {
                        InspectMode::Check => println!("configuration syntax and bindings OK"),
                        InspectMode::ListBindings => print!("{}", config::binding_report(&config)),
                    }
                    ExitCode::SUCCESS
                }
                Err(err) => {
                    eprintln!("marshmallow-compositor: {err}");
                    ExitCode::from(2)
                }
            };
        }
        Ok(Command::Help) => {
            print!("{}", cli::USAGE);
            return ExitCode::SUCCESS;
        }
        Ok(Command::Version) => {
            println!("marshmallow-compositor {}", env!("CARGO_PKG_VERSION"));
            return ExitCode::SUCCESS;
        }
        Err(err) => {
            eprintln!("marshmallow-compositor: {err}\n\n{}", cli::USAGE);
            return ExitCode::from(2);
        }
    };

    let filter = EnvFilter::try_from_default_env().unwrap_or_else(|_| EnvFilter::new(DEFAULT_LOG_FILTER));
    tracing_subscriber::fmt()
        .with_env_filter(filter)
        .with_writer(std::io::stderr)
        .with_ansi(std::io::stderr().is_terminal())
        .init();

    match run(options) {
        Ok(()) => ExitCode::SUCCESS,
        Err(err) => {
            error!("{err}");
            ExitCode::FAILURE
        }
    }
}

fn run(options: Options) -> Result<(), Box<dyn std::error::Error>> {
    let mut event_loop: EventLoop<'static, State> = EventLoop::try_new()?;
    let handle = event_loop.handle();
    let config_path = options.config.clone().or_else(config::default_path);
    // Explicit --config sessions stay isolated from editor profiles.
    let zone_profile_path = config_path.as_deref()
        .filter(|_| options.config.is_none())
        .and_then(|path| path.parent()?.parent())
        .map(|base| base.join("marshmallow-snap-zones.toml"));
    let mut zone_monitor = None;
    let mut main_valid = false;
    let config = match &config_path {
        Some(path) => config::load(path).map(|mut loaded| {
            main_valid = true;
            zone_monitor = zone_profile::Monitor::initialize(
                zone_profile_path.as_deref(), &mut loaded, Some(event_loop.get_signal()),
            );
            loaded
        }).unwrap_or_else(|err| {
            warn!(path = %path.display(), %err, "using default config");
            config::Config::default()
        }),
        None => config::Config::default(),
    };

    let display: Display<State> = Display::new()?;

    let mut winit_events = None;
    let mut multi_outputs = Vec::new();
    #[cfg(feature = "native-session")]
    let mut native_events = None;
    let (backend, output) = match options.backend {
        BackendKind::Winit => {
            let (backend, events, output) = backend::winit::init(options.size)?;
            winit_events = Some(events);
            (Backend::Winit(backend), output)
        }
        BackendKind::Headless => {
            let (backend, output) = if let Some((path, names)) = &options.vkms_multi_output {
                let (backend, output, extra) = backend::headless::init_multi_vkms(path, names)?;
                multi_outputs = extra;
                (backend, output)
            } else if let Some((path, connector)) = &options.native_output {
                #[cfg(not(feature = "native-session"))]
                { let _ = (path, connector); return Err("native output requires a build with --features native-session".into()); }
                #[cfg(feature = "native-session")]
                {
                    let (session, notifier) = native_session::open()?;
                    let render = options.render_node.as_deref().ok_or("missing render node")?;
                    let single_connector = options.native_multi_connectors.is_empty().then_some(connector.as_str());
                    let (path, render, monitor, device_id) = native_session::discover(&session, path, render, single_connector)?;
                    let input = native_session::input(&session, &options.input_devices, options.input_auto)?;
                    let (backend, output) = if options.native_multi_connectors.is_empty() {
                        backend::headless::init_native(&session, &path, connector, Some(&render), options.native_gbm, options.native_takeover())?
                    } else {
                        let (backend, output, extra) = backend::headless::init_multi_native(&session, &path, &options.native_multi_connectors, &render)?;
                        multi_outputs = extra;
                        (backend, output)
                    };
                    let resume = options.native_resume.then(|| native_session::ResumeConfig {
                        primary: path, render, connector: connector.clone(), gbm: options.native_gbm,
                        input_paths: options.input_devices.clone(), input_auto: options.input_auto,
                    });
                    let adopt_new = cli::adopts_connected_displays(connector, !options.native_multi_connectors.is_empty(), options.native_single_output);
                    native_events = Some((session, notifier, input, monitor, device_id, resume, adopt_new));
                    (backend, output)
                }
            } else {
                match (&options.lease_output, &options.vkms_output) {
                    (Some((socket, connector)), None) => backend::headless::init_leased(socket, connector, options.render_node.as_deref())?,
                    (None, Some((path, connector))) => backend::headless::init_vkms(path, connector, options.headless_gles, options.render_node.as_deref(), options.vkms_direct)?,
                    (None, None) => backend::headless::init_with_renderer(options.size, options.headless_refresh.unwrap_or(60_000), options.headless_gles, options.render_node.as_deref())?,
                    (Some(_), Some(_)) => return Err("conflicting KMS outputs".into()),
                }
            };
            (Backend::Headless(backend), output)
        }
    };

    let effective_transform = options.transform.unwrap_or(config.output_transform);
    if effective_transform != smithay::utils::Transform::Normal {
        info!(transform = input_config::format_output_transform(effective_transform), "applying output transform");
        output.change_current_state(None, Some(effective_transform), None, None);
    }
    let mut state = State::new(InitParams {
        display,
        loop_handle: handle.clone(),
        loop_signal: event_loop.get_signal(),
        backend,
        output,
        config,
        socket: options.socket.clone(),
    })?;
    state.config_path = config_path;
    state.zone_profile_path = zone_profile_path;
    state.zone_profile_monitor = zone_monitor;
    // Explicit --config sessions are isolated from the default user's snapshot.
    if options.config.is_none() && main_valid && state.config.snap_group_session {
        state.group_session_path = state.config_path.as_deref().and_then(|p| p.parent())
            .filter(|p| p.is_absolute()).map(|p| p.join("snap-group-session.toml"));
    }
    if state.config.snap_group_control && state.group_session_path.is_some() {
        state.display_handle.create_global::<State, handlers::group_control::Manager, _>(5, ());
    }
    if multi_outputs.is_empty() {
        multi_outputs = backend::headless::virtual_outputs(&state.output, &options.extra_outputs)?;
    }
    // Apply the primary and additional output preferences together at startup.
    state.pending_output_configs.insert(state.output.name());
    state.add_extra_outputs(multi_outputs);

    match winit_events {
        Some(events) => backend::winit::register(&mut state, events, &handle)?,
        None => backend::headless::register(&mut state)?,
    }

    #[cfg(feature = "native-session")]
    let native_session_running = native_events.is_some();
    #[cfg(not(feature = "native-session"))]
    let native_session_running = false;
    #[cfg(feature = "native-session")]
    if let Some((session, notifier, input, monitor, device_id, resume, adopt_new)) = native_events {
        state.vt_switcher = Some(native_session::vt_switcher(&session));
        let hotplug = native_session::Hotplug::shared(adopt_new);
        state.input_reloader = Some(native_session::register(&handle, session, notifier, input, monitor, device_id, resume,
            options.controller_device.clone().map(|path| crate::controller_device::Config {
                path, stick_range: options.controller_stick_range,
            }), hotplug.clone())?);
        // `auto` drives every connected display, not only the first one.
        native_session::adopt_connected_displays(&mut state, &hotplug);
        // VR headsets were skipped above; offer them for DRM leasing.
        state.refresh_drm_lease();
    }

    if let Some(after) = options.exit_after {
        handle.insert_source(Timer::from_duration(after), |_, _, state| {
            info!("--exit-after elapsed");
            state.loop_signal.stop();
            TimeoutAction::Drop
        })?;
    }
    if let Some(path) = options.screenshot.clone() {
        let output_index = options.screenshot_output;
        handle.insert_source(Timer::from_duration(options.screenshot_after), move |_, _, state| {
            if output_index == 1 { state.take_screenshot(&path); }
            else { state.capture_virtual(output_index - 2, &path); }
            TimeoutAction::Drop
        })?;
    }

    if options.record_control {
        state.recording_control = Some(recording_control::Control::bind(&state.socket_name)?);
        recording_control::sync_source(&mut state)?;
    }
    if let (Some(path), Some(seconds)) = (&options.record, options.record_for) {
        state.begin_recording(path, seconds, recording_lease::RecordingLease::acquire()?)?;
        handle.insert_source(Timer::from_duration(Duration::ZERO), |_, _, state| {
            let _ = state.tick_recording(|| true);
            if state.recording.is_some() {
                TimeoutAction::ToDuration(Duration::from_millis(20))
            } else {
                TimeoutAction::Drop
            }
        })?;
    }

    let mut xwayland_config = state.config.xwayland.clone();
    if options.xwayland_satellite {
        xwayland_config.enabled = true;
    }
    if xwayland_config.enabled {
        match xwayland::XWaylandSupervisor::start(xwayland_config, state.socket_name.clone()) {
            Ok(mut supervisor) => {
                let _ = supervisor.poll(std::time::Instant::now());
                state.xwayland = Some(supervisor);
            }
            Err(err) => warn!(%err, "cannot start xwayland-satellite"),
        }
    } else {
        info!(
            "XWayland is off: X11-only apps cannot open \
             (pass --xwayland-satellite or set [xwayland] enabled = true)"
        );
    }

    state.start_ipc();

    let a11y_override = std::env::var("MARSHMALLOW_A11Y_BUS").ok();
    if screen_reader::bus_wanted(native_session_running, a11y_override.as_deref()) {
        match a11y_dbus::A11yBus::start(state.a11y.clone(), None) {
            Ok(bus) => state.a11y_bus = Some(bus),
            Err(err) => warn!(%err, "cannot start the screen-reader keyboard monitor"),
        }
    }
    if options.autostart && state.config.accessibility.screen_reader_autostart {
        state.start_screen_reader();
    }

    let safe_mode = spawn::session_safe_mode(std::env::var_os(spawn::SESSION_SAFE_MODE_ENV).as_deref());
    let configured = state.config.autostart.len();
    if options.autostart && configured > 0 {
        if safe_mode {
            info!(configured, "session safe mode: config autostart skipped");
        } else {
            info!(configured, "starting config autostart");
        }
    }
    let commands = spawn::startup_commands(&state.config.autostart, options.autostart, safe_mode, &options.spawn);
    for argv in &commands {
        spawn::spawn_with_env(
            argv,
            &state.socket_name,
            state.xwayland_display(),
            Some(&state.config.cursor),
        );
    }

    info!(
        backend = state.backend.seat_name(),
        socket = ?state.socket_name,
        "compositor running"
    );
    // Prime the output before blocking (inside run_event_loop). Backend frame
    // timers and protocol sources wake the loop on demand; an idle desktop
    // need not poll at 60 Hz.
    run_event_loop(&mut event_loop, &mut state, |state| {
        state.service_occluded_frames();
        state.poll_xwayland();
        state.expire_quit();
        if let Some(control) = state.recording_control.as_mut() {
            control.expire_request();
        }
    }, |state| {
        if state.auto_restore.as_ref().is_some_and(|job| job.expired(group_auto_restore::RestoreClock::now())) {
            state.auto_restore = None;
        }
        state.refresh();
        if state.recording_control.is_some() {
            if let Err(err) = recording_control::sync_source(state) {
                warn!(%err, "recording control unavailable");
                state.recording_control = None;
                state.clear_recording_capture();
                if let Some(mut recording) = state.recording.take() {
                    recording.discard();
                }
            }
        }
        if matches!(&state.backend, Backend::Headless(_)) {
            state.fanout_redraw();
            if let Err(err) = backend::headless::schedule_virtual_frames(state) {
                state.fail_kms(&err);
            }
        }
        if state.needs_redraw || state.primary_dirty {
            state.backend.schedule_redraw(&state.loop_handle);
        }
    })?;
    if matches!(&state.backend, Backend::Headless(backend) if backend.failed()) {
        return Err("KMS scanout failed".into());
    }
    state.clear_recording_capture();
    if let Some(mut recording) = state.recording.take() {
        recording.discard();
    }
    if let Some(mut xw) = state.xwayland.take() {
        xw.shutdown();
    }
    state.screen_reader.stop(&state.a11y);
    info!("compositor stopped");
    Ok(())
}

/// Keep callback/housekeeping progress bounded without using a display-rate
/// maintenance loop. Backend deadlines and input sources drive active work.
fn run_event_loop<Data: 'static>(
    event_loop: &mut EventLoop<'static, Data>,
    data: &mut Data,
    mut maintenance: impl FnMut(&mut Data) + 'static,
    mut refresh: impl FnMut(&mut Data),
) -> Result<(), smithay::reexports::calloop::Error> {
    // A lightweight maintenance heartbeat, not a redraw timer. It also
    // bounds background config/profile mailbox delivery and close-confirmation
    // expiry to 250ms when there is no input or client activity. Smithay's
    // per-surface throttle still controls callback delivery frequency.
    let interval = Duration::from_millis(250);
    let timer = event_loop.handle().insert_source(Timer::from_duration(interval), move |_, _, data| {
        maintenance(data);
        TimeoutAction::ToDuration(interval)
    })?;
    // A dirty initial scene must schedule its first frame before we block on
    // event sources. Later frames are driven by input, commits and backend timers.
    refresh(data);
    let result = event_loop.run(None, data, refresh);
    event_loop.handle().remove(timer);
    result
}

#[cfg(test)]
mod event_loop_tests {
    use super::*;

    #[test]
    fn startup_refresh_precedes_ready_frame_sources() {
        let mut event_loop = EventLoop::<Vec<&'static str>>::try_new().unwrap();
        let signal = event_loop.get_signal();
        event_loop.handle().insert_source(Timer::immediate(), move |_, _, events| {
            events.push("frame");
            signal.stop();
            TimeoutAction::Drop
        }).unwrap();
        let mut events = Vec::new();
        run_event_loop(&mut event_loop, &mut events,
            |events| events.push("maintenance"),
            |events| events.push("refresh"),
        ).unwrap();
        assert_eq!(events, ["refresh", "frame", "refresh"]);
    }

    #[test]
    fn idle_loop_dispatches_only_for_maintenance_deadlines() {
        #[derive(Default)]
        struct Counts { maintenance: usize, dispatches: usize }
        let mut event_loop = EventLoop::<Counts>::try_new().unwrap();
        let signal = event_loop.get_signal();
        let mut counts = Counts::default();
        run_event_loop(&mut event_loop, &mut counts, move |counts| {
            counts.maintenance += 1;
            if counts.maintenance == 3 { signal.stop(); }
        }, |counts| counts.dispatches += 1).unwrap();
        assert_eq!(counts.maintenance, 3);
        eprintln!("idle loop: {} dispatches for {} maintenance deadlines", counts.dispatches, counts.maintenance);
        assert!(counts.dispatches <= 5,
            "idle loop dispatched {} times for only three maintenance deadlines", counts.dispatches);
    }
}
