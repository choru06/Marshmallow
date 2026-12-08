// SPDX-License-Identifier: GPL-3.0-or-later
//! Marshmallow compositor, stage 0: a Smithay-based floating Wayland
//! compositor that runs nested (winit) or headless.

mod backend;
mod cli;
mod config;
mod grabs;
mod handlers;
mod input;
mod render;
mod shell;
mod spawn;
mod state;
mod wm;
mod zone_profile;
mod group_session;
mod group_inventory;
mod group_control_client;
mod group_auto_restore;
mod group_overview;
mod window_search;
mod desktop_catalog;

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
        Ok(Command::GroupControl(request)) => {
            println!("{}", group_control_client::run(request));
            return ExitCode::SUCCESS;
        }
        Ok(Command::GroupProfiles) => {
            println!("{}", group_inventory::default_inventory());
            return ExitCode::SUCCESS;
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
    let (config, main_valid) = match &config_path {
        Some(path) => match config::load(path) {
            Ok(config) => (config, true),
            Err(err) => {
                warn!(path = %path.display(), %err, "using default config");
                (config::Config::default(), false)
            }
        },
        None => (config::Config::default(), false),
    };
    let mut zone_monitor = zone_profile::Monitor::start(
        config_path.as_deref(), options.config.is_some(), main_valid, &config,
    );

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
            let (backend, output) = backend::headless::init(options.size)?;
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

    // Explicit --config sessions are isolated from the default user's snapshot.
    if options.config.is_none() && main_valid && state.config.snap_group_session {
        state.group_session_path = config_path.as_deref().and_then(|p| p.parent())
            .filter(|p| p.is_absolute()).map(|p| p.join("snap-group-session.toml"));
    }

    if state.config.snap_group_control && state.group_session_path.is_some() {
        state.display_handle.create_global::<State, handlers::group_control::Manager, _>(5, ());
    }

    match winit_events {
        Some(events) => backend::winit::register(&mut state, events, &handle)?,
        None => backend::headless::register(&mut state, &handle)?,
    }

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
    event_loop.run(Some(Duration::from_millis(16)), &mut state, |state| {
        if let Some(monitor) = &mut zone_monitor {
            // Neither an active move nor a locked/grabbed session may see
            // different preview and drop rules midway through an interaction.
            let safe = state.drag_snap.is_none() && state.can_toggle_desktop();
            monitor.poll(&mut state.config, safe);
        }
        if state.auto_restore.as_ref().is_some_and(|job| job.expired(std::time::Instant::now())) {
            state.auto_restore=None;
        }
        state.refresh();
        if state.needs_redraw {
            state.backend.schedule_redraw();
        }
    })?;
    info!("compositor stopped");
    Ok(())
}
