// SPDX-License-Identifier: MIT
//! `--output-power off|on`: one bounded request through
//! `zwlr_output_power_management_v1` for every output.
//!
//! The Marshmallow compositor advertises the global only to trusted clients on
//! a backend that confirms a hardware DPMS change, and turns every output back
//! on by itself at the next input. So nothing stays running to wake a screen:
//! the shell asks once when its idle timeout fires and once more (`on`) when
//! the idle period ends for a reason other than input.
use serde_json::{json, Value};
use std::{io, sync::mpsc, thread, time::Duration};
use wayland_client::{protocol::{wl_output, wl_registry}, Connection, Dispatch, QueueHandle, WEnum};
use wayland_protocols_wlr::output_power_management::v1::client::{
    zwlr_output_power_manager_v1::ZwlrOutputPowerManagerV1,
    zwlr_output_power_v1::{self as power, ZwlrOutputPowerV1},
};

/// A stuck compositor only leaves the worker thread behind until exit.
const LIMIT: Duration = Duration::from_secs(3);
/// More heads than this is not a desk; refuse rather than half-apply.
const MAX_OUTPUTS: usize = 32;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum Mode {
    On,
    Off,
}

impl Mode {
    pub(crate) fn parse(value: &str) -> Option<Self> {
        match value {
            "on" => Some(Self::On),
            "off" => Some(Self::Off),
            _ => None,
        }
    }
    fn label(self) -> &'static str {
        match self {
            Self::On => "on",
            Self::Off => "off",
        }
    }
    fn protocol(self) -> power::Mode {
        match self {
            Self::On => power::Mode::On,
            Self::Off => power::Mode::Off,
        }
    }
}

/// What the compositor reported for one output's control object.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub(crate) struct Control {
    pub(crate) mode: Option<Mode>,
    pub(crate) failed: bool,
}

/// Which controls still need a `set_mode`: reported, not failed and not
/// already in the target mode. An unchanged mode is never re-requested.
pub(crate) fn pending(target: Mode, controls: &[Control]) -> Vec<bool> {
    controls.iter().map(|control| !control.failed && control.mode.is_some() && control.mode != Some(target)).collect()
}

#[derive(Debug, PartialEq, Eq)]
pub(crate) enum Outcome {
    /// No Wayland display, or the connection broke or timed out.
    NoDisplay,
    /// The compositor does not offer output power management to this client.
    Unavailable,
    /// More outputs than this helper will touch at once.
    TooMany,
    Done { controls: Vec<Control>, requested: Vec<bool> },
}

/// The single JSON line the shell reads. `ok` only when every output is
/// confirmed in the target mode; a partial result is a failure.
pub(crate) fn record(target: Mode, outcome: &Outcome) -> Value {
    let mut value = json!({"version":1, "kind":"output-power", "mode":target.label()});
    let error = match outcome {
        Outcome::NoDisplay => Some("no-display"),
        Outcome::Unavailable => Some("unavailable"),
        Outcome::TooMany => Some("too-many-outputs"),
        Outcome::Done { controls, requested } => {
            let failed = controls.iter().filter(|control| control.failed || control.mode.is_none()).count();
            let reached = controls.iter().filter(|control| !control.failed && control.mode == Some(target)).count();
            let changed = controls.iter().zip(requested)
                .filter(|(control, asked)| **asked && !control.failed && control.mode == Some(target)).count();
            value["outputs"] = json!(controls.len());
            value["changed"] = json!(changed);
            value["failed"] = json!(failed);
            if controls.is_empty() { Some("no-outputs") }
            else if failed > 0 || reached != controls.len() { Some("failed") }
            else { None }
        }
    };
    value["ok"] = json!(error.is_none());
    if let Some(error) = error {
        value["error"] = json!(error);
    }
    value
}

#[derive(Default)]
struct State {
    manager: Option<ZwlrOutputPowerManagerV1>,
    outputs: Vec<wl_output::WlOutput>,
    overflow: bool,
    controls: Vec<Control>,
}

impl Dispatch<wl_registry::WlRegistry, ()> for State {
    fn event(state: &mut Self, registry: &wl_registry::WlRegistry, event: wl_registry::Event, _: &(), _: &Connection, queue: &QueueHandle<Self>) {
        let wl_registry::Event::Global { name, interface, version } = event else { return };
        match interface.as_str() {
            "zwlr_output_power_manager_v1" if version >= 1 && state.manager.is_none() => {
                state.manager = Some(registry.bind(name, 1, queue, ()));
            }
            "wl_output" if version >= 1 => {
                if state.outputs.len() >= MAX_OUTPUTS {
                    state.overflow = true;
                } else {
                    state.outputs.push(registry.bind(name, 1, queue, ()));
                }
            }
            _ => {}
        }
    }
}

impl Dispatch<wl_output::WlOutput, ()> for State {
    fn event(_: &mut Self, _: &wl_output::WlOutput, _: wl_output::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {}
}

impl Dispatch<ZwlrOutputPowerManagerV1, ()> for State {
    fn event(_: &mut Self, _: &ZwlrOutputPowerManagerV1, _: <ZwlrOutputPowerManagerV1 as wayland_client::Proxy>::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {}
}

impl Dispatch<ZwlrOutputPowerV1, usize> for State {
    fn event(state: &mut Self, _: &ZwlrOutputPowerV1, event: power::Event, index: &usize, _: &Connection, _: &QueueHandle<Self>) {
        let Some(control) = state.controls.get_mut(*index) else { return };
        match event {
            power::Event::Mode { mode: WEnum::Value(power::Mode::On) } => control.mode = Some(Mode::On),
            power::Event::Mode { mode: WEnum::Value(power::Mode::Off) } => control.mode = Some(Mode::Off),
            power::Event::Mode { .. } => control.mode = None,
            power::Event::Failed => control.failed = true,
            _ => {}
        }
    }
}

fn apply(target: Mode) -> Outcome {
    let Ok(connection) = Connection::connect_to_env() else { return Outcome::NoDisplay };
    let mut queue = connection.new_event_queue::<State>();
    let handle = queue.handle();
    let _registry = connection.display().get_registry(&handle, ());
    let mut state = State::default();
    if queue.roundtrip(&mut state).is_err() {
        return Outcome::NoDisplay;
    }
    let Some(manager) = state.manager.clone() else { return Outcome::Unavailable };
    if state.overflow {
        manager.destroy();
        return Outcome::TooMany;
    }
    let outputs = state.outputs.clone();
    state.controls = vec![Control::default(); outputs.len()];
    let powers: Vec<ZwlrOutputPowerV1> = outputs.iter().enumerate()
        .map(|(index, output)| manager.get_output_power(output, &handle, index)).collect();
    // Binding reports the current mode (or failed) for each output.
    if queue.roundtrip(&mut state).is_err() {
        return Outcome::NoDisplay;
    }
    let requested = pending(target, &state.controls);
    for (control, asked) in powers.iter().zip(&requested) {
        if *asked {
            control.set_mode(target.protocol());
        }
    }
    // The compositor reports a mode only after the hardware confirmed it.
    if requested.iter().any(|asked| *asked) && queue.roundtrip(&mut state).is_err() {
        return Outcome::NoDisplay;
    }
    for control in &powers {
        control.destroy();
    }
    manager.destroy();
    let _ = connection.flush();
    Outcome::Done { controls: state.controls, requested }
}

pub fn run(args: &[String], emit: fn(&Value) -> io::Result<()>) -> io::Result<u8> {
    let [mode] = args else { return Ok(2) };
    let Some(target) = Mode::parse(mode) else { return Ok(2) };
    let (sender, receiver) = mpsc::channel();
    thread::spawn(move || {
        let _ = sender.send(apply(target));
    });
    let outcome = receiver.recv_timeout(LIMIT).unwrap_or(Outcome::NoDisplay);
    let value = record(target, &outcome);
    emit(&value)?;
    Ok(if value["ok"] == true { 0 } else { 1 })
}

#[cfg(test)]
#[path = "output_power_tests.rs"]
mod tests;
