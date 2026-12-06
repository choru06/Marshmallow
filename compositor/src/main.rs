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
mod recording;
mod recording_control;
mod recording_lease;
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

    if options.record_control {
        state.recording_control = Some(recording_control::Control::bind(&state.socket_name)?);
        info!("native recording control enabled; start requires Super+Alt+R confirmation");
    }

    let mut commands: Vec<Vec<String>> = Vec::new();
    if options.autostart {
        commands.extend(state.config.autostart.iter().cloned());
    }
    commands.extend(options.spawn.iter().map(|command| spawn::shell_argv(command)));
    for argv in &commands {
        spawn::spawn(argv, &state.socket_name);
    }

    if let (Some(path), Some(seconds)) = (&options.record, options.record_for) {
        state.begin_recording(path, seconds, recording_lease::RecordingLease::acquire()?)?;
        info!(path = %path.display(), seconds, "experimental native recording requested");
        handle.insert_source(Timer::from_duration(Duration::ZERO), |_, _, state| {
            let _ = state.tick_recording(|| true);
            if state.recording.is_some() {
                TimeoutAction::ToDuration(Duration::from_millis(20))
            } else {
                TimeoutAction::Drop
            }
        })?;
    }

    info!(
        backend = state.backend.seat_name(),
        socket = ?state.socket_name,
        "compositor running"
    );
    event_loop.run(Some(Duration::from_millis(16)), &mut state, |state| {
        state.refresh();
        if let Some(mut control) = state.recording_control.take() {
            control.poll(state);
            state.recording_control = Some(control);
        }
        if state.needs_redraw {
            state.backend.schedule_redraw();
        }
    })?;
    state.clear_recording_capture();
    // Drop an unfinished lease before compositor exit; it cannot publish.
    if let Some(mut recording) = state.recording.take() {
        // Kill the child and give the worker a bounded cleanup window.
        recording.discard();
    }
    info!("compositor stopped");
    Ok(())
}
