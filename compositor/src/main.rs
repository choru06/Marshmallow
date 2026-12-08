// SPDX-License-Identifier: GPL-3.0-or-later
//! Marshmallow compositor, stage 0: a Smithay-based floating Wayland
//! compositor that runs nested (winit) or headless.

mod activation;
mod backend;
mod cli;
mod config;
mod drm_probe;
mod grabs;
mod handlers;
mod input;
mod overview;
mod overview_text;
mod overview_skin;
mod pointer_constraints;
mod render;
mod reload;
mod shell;
mod spawn;
mod state;
mod touch;
mod wm;
mod zone_profile;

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
    cli::{BackendKind, Command, Options},
    state::{InitParams, State},
};

/// Default log filter: our own info messages, only warnings from libraries.
const DEFAULT_LOG_FILTER: &str = "warn,marshmallow_compositor=info";

fn main() -> ExitCode {
    let options = match cli::parse(std::env::args_os().skip(1)) {
        Ok(Command::Run(options)) => options,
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
    // Explicit --config sessions stay isolated from editor profiles.
    let zone_profile_path = config_path.as_deref()
        .filter(|_| options.config.is_none())
        .and_then(|path| path.parent()?.parent())
        .map(|base| base.join("marshmallow-snap-zones.toml"));
    let mut zone_monitor = None;
    let config = match &config_path {
        Some(path) => config::load(path).map(|mut loaded| {
            zone_monitor = zone_profile::Monitor::initialize(zone_profile_path.as_deref(), &mut loaded);
            loaded
        }).unwrap_or_else(|err| {
            warn!(path = %path.display(), %err, "using default config");
            config::Config::default()
        }),
        None => config::Config::default(),
    };

    let mut event_loop: EventLoop<'static, State> = EventLoop::try_new()?;
    let handle = event_loop.handle();
    let display: Display<State> = Display::new()?;

    let mut winit_events = None;
    let (backend, output) = match options.backend {
        BackendKind::Winit => {
            let (backend, events, output) = backend::winit::init(options.size)?;
            winit_events = Some(events);
            (Backend::Winit(backend), output)
        }
        BackendKind::Headless => {
            let (backend, output) = backend::headless::init(options.size, options.headless_refresh.unwrap_or(60_000))?;
            (Backend::Headless(backend), output)
        }
    };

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

    match winit_events {
        Some(events) => backend::winit::register(&mut state, events, &handle)?,
        None => backend::headless::register(&mut state)?,
    }

    // A lightweight maintenance heartbeat, not a redraw timer. It also
    // bounds background config/profile mailbox delivery and close-confirmation
    // expiry to 250ms when there is no input or client activity. Smithay's
    // per-surface throttle still controls callback delivery frequency.
    handle.insert_source(Timer::from_duration(Duration::from_millis(250)), |_, _, state| {
        state.service_occluded_frames();
        TimeoutAction::ToDuration(Duration::from_millis(250))
    })?;

    if let Some(after) = options.exit_after {
        handle.insert_source(Timer::from_duration(after), |_, _, state| {
            info!("--exit-after elapsed");
            state.loop_signal.stop();
            TimeoutAction::Drop
        })?;
    }
    if let Some(path) = options.screenshot.clone() {
        handle.insert_source(Timer::from_duration(options.screenshot_after), move |_, _, state| {
            state.take_screenshot(&path);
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
    // Prime the output before blocking. Backend frame timers and protocol
    // sources wake the loop on demand; an idle desktop need not poll at 60 Hz.
    state.refresh();
    if state.needs_redraw {
        state.backend.schedule_redraw(&state.loop_handle);
    }
    event_loop.run(None, &mut state, |state| {
        state.refresh();
        if state.needs_redraw {
            state.backend.schedule_redraw(&state.loop_handle);
        }
    })?;
    info!("compositor stopped");
    Ok(())
}
