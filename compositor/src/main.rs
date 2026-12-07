// SPDX-License-Identifier: GPL-3.0-or-later
//! Marshmallow compositor, stage 0: a Smithay-based floating Wayland
//! compositor that runs nested (winit) or headless.

mod backend;
mod cli;
mod config;
mod drm_lease;
mod drm_probe;
#[cfg(feature = "native-session")]
mod gbm_scanout;
mod grabs;
mod handlers;
mod input;
#[cfg(feature = "native-session")]
mod native_session;
mod render;
mod shell;
mod spawn;
mod state;
mod wm;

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
    cli::{BackendKind, Command, Options},
    state::{InitParams, State},
};

/// Default log filter: our own info messages, only warnings from libraries.
const DEFAULT_LOG_FILTER: &str = "warn,marshmallow_compositor=info";

fn main() -> ExitCode {
    let options = match cli::parse(std::env::args_os().skip(1)) {
        Ok(Command::Run(options)) => options,
        Ok(Command::VerifyVkms(path, connector)) => {
            return match drm_probe::verify_vkms(&path, &connector) {
                Ok(()) => ExitCode::SUCCESS,
                Err(err) => {
                    eprintln!("VKMS verification {} {connector}: {err}", path.display());
                    ExitCode::FAILURE
                }
            };
        }
        Ok(Command::TestDrmMulti(path, connectors)) => {
            return match drm_probe::test_multi_atomic(&path, &connectors) {
                Ok(()) => ExitCode::SUCCESS,
                Err(err) => {
                    eprintln!("multi-output DRM TEST_ONLY {}: {err}", path.display());
                    ExitCode::FAILURE
                }
            };
        }
        Ok(Command::VerifyVkmsMulti(path, connectors)) => {
            return match drm_probe::verify_multi_vkms(&path, &connectors) {
                Ok(()) => ExitCode::SUCCESS,
                Err(err) => {
                    eprintln!("multi-output VKMS verification {}: {err}", path.display());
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
        Ok(Command::ProbeDrm(path)) => {
            return match drm_probe::probe(&path) {
                Ok(()) => ExitCode::SUCCESS,
                Err(err) => {
                    eprintln!("DRM probe {}: {err}", path.display());
                    ExitCode::FAILURE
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
    let config_path = options.config.clone().or_else(config::default_path);
    let config = match &config_path {
        Some(path) => config::load(path).unwrap_or_else(|err| {
            warn!(path = %path.display(), %err, "using default config");
            config::Config::default()
        }),
        None => config::Config::default(),
    };

    let mut event_loop: EventLoop<'static, State> = EventLoop::try_new()?;
    let handle = event_loop.handle();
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
            if let Some((path, names)) = &options.vkms_multi_output {
                let (backend, output, extra) = backend::headless::init_multi_vkms(path, names)?;
                multi_outputs = extra;
                (Backend::Headless(backend), output)
            } else if let Some((path, connector)) = &options.native_output {
                #[cfg(not(feature = "native-session"))]
                {
                    let _ = (path, connector);
                    return Err("native output requires a build with --features native-session".into());
                }
                #[cfg(feature = "native-session")]
                {
                    let (session, notifier) = native_session::open()?;
                    let render = options.render_node.as_deref().ok_or("missing render node")?;
                    let (path, render, monitor, device_id) = native_session::discover(&session, path, render)?;
                    let input = native_session::input(&session, &options.input_devices, options.input_auto)?;
                    let (backend, output) = if options.native_multi_connectors.is_empty() {
                        backend::headless::init_native(&session, &path, connector, Some(&render), options.native_gbm)?
                    } else {
                        let (backend, output, extra) = backend::headless::init_multi_native(&session, &path, &options.native_multi_connectors, &render)?;
                        multi_outputs = extra;
                        (backend, output)
                    };
                    let resume = options.native_resume.then(|| native_session::ResumeConfig {
                        primary: path, render, connector: connector.clone(), gbm: options.native_gbm,
                        input_paths: options.input_devices.clone(), input_auto: options.input_auto,
                    });
                    native_events = Some((session, notifier, input, monitor, device_id, resume));
                    (Backend::Headless(backend), output)
                }
            } else {
            let (backend, output) = match (&options.lease_output, &options.vkms_output) {
                (Some((socket, connector)), None) => backend::headless::init_leased(socket, connector, options.render_node.as_deref())?,
                (None, Some((path, connector))) => backend::headless::init_vkms(path, connector, options.headless_gles, options.render_node.as_deref(), options.vkms_direct)?,
                (None, None) => backend::headless::init(options.size, options.headless_gles, options.render_node.as_deref())?,
                (Some(_), Some(_)) => return Err("conflicting KMS outputs".into()),
            };
            (Backend::Headless(backend), output)
            }
        }
    };

    let extra_outputs = if multi_outputs.is_empty() { backend::headless::virtual_outputs(&output, &options.extra_outputs)? } else { multi_outputs };
    let mut state = State::new(InitParams {
        display,
        loop_handle: handle.clone(),
        loop_signal: event_loop.get_signal(),
        backend,
        output,
        extra_outputs,
        config,
        socket: options.socket.clone(),
    })?;

    match winit_events {
        Some(events) => backend::winit::register(&mut state, events, &handle)?,
        None => backend::headless::register(&mut state, &handle)?,
    }

    #[cfg(feature = "native-session")]
    if let Some((session, notifier, input, monitor, device_id, resume)) = native_events {
        native_session::register(&handle, session, notifier, input, monitor, device_id, resume)?;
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

    let mut commands: Vec<Vec<String>> = Vec::new();
    if options.autostart {
        commands.extend(state.config.autostart.iter().cloned());
    }
    commands.extend(options.spawn.iter().map(|command| spawn::shell_argv(command)));
    for argv in &commands {
        spawn::spawn(argv, &state.socket_name);
    }

    info!(
        backend = state.backend.seat_name(),
        socket = ?state.socket_name,
        "compositor running"
    );
    event_loop.run(Some(Duration::from_millis(16)), &mut state, |state| {
        state.refresh();
        if state.primary_dirty {
            state.backend.schedule_redraw();
        }
        if let Err(err) = backend::headless::schedule_virtual_frames(state) {
            state.fail_kms(&err);
        }
    })?;
    if matches!(&state.backend, Backend::Headless(backend) if backend.failed()) {
        return Err("KMS scanout failed".into());
    }
    info!("compositor stopped");
    Ok(())
}
