// SPDX-License-Identifier: GPL-3.0-or-later
//! `zwlr_output_power_management_v1` (DPMS) for trusted clients.
//!
//! The state machine is ready for a backend power transaction, but its global
//! must not be advertised until hardware/host confirmation and wake handling
//! exist. Merely skipping redraw leaves the last framebuffer visible.
#![allow(dead_code)] // Backend wiring (is_off/any_on/wake_all/output_removed) lands separately.

use std::collections::HashMap;

use smithay::{
    output::Output,
    reexports::{
        wayland_protocols_wlr::output_power_management::v1::server::{
            zwlr_output_power_manager_v1::{self, ZwlrOutputPowerManagerV1},
            zwlr_output_power_v1::{self, ZwlrOutputPowerV1},
        },
        wayland_server::{
            backend::ClientId, Client, DataInit, Dispatch, DisplayHandle, GlobalDispatch, New,
            Resource, WEnum,
        },
    },
};

use crate::state::State;

/// DPMS state of one output. Outputs are `On` unless a client switched them off.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub enum PowerMode {
    #[default]
    On,
    Off,
}

impl PowerMode {
    fn to_protocol(self) -> zwlr_output_power_v1::Mode {
        match self {
            PowerMode::On => zwlr_output_power_v1::Mode::On,
            PowerMode::Off => zwlr_output_power_v1::Mode::Off,
        }
    }
}

/// A live listener the state can notify; implemented by the protocol resource.
pub trait PowerListener: Clone + PartialEq {
    fn is_alive(&self) -> bool;
    fn send_mode(&self, mode: PowerMode);
    fn send_failed(&self);
}

impl PowerListener for ZwlrOutputPowerV1 {
    fn is_alive(&self) -> bool {
        Resource::is_alive(self)
    }

    fn send_mode(&self, mode: PowerMode) {
        self.mode(mode.to_protocol());
    }

    fn send_failed(&self) {
        self.failed();
    }
}

/// Per-output power modes plus the live `zwlr_output_power_v1` resources.
pub struct OutputPowerState<L = ZwlrOutputPowerV1> {
    /// Only `Off` outputs are stored; absence means `On`.
    modes: HashMap<String, PowerMode>,
    listeners: Vec<(String, L)>,
}

impl<L> Default for OutputPowerState<L> {
    fn default() -> Self {
        Self {
            modes: HashMap::new(),
            listeners: Vec::new(),
        }
    }
}

impl OutputPowerState<ZwlrOutputPowerV1> {
    /// Publish version 1 to trusted clients only (see `GlobalDispatch::can_view`).
    pub fn register(dh: &DisplayHandle) {
        dh.create_global::<State, ZwlrOutputPowerManagerV1, _>(1, ());
    }
}

/// Free-function form of [`OutputPowerState::register`], matching the other handlers.
pub fn register(dh: &DisplayHandle) {
    OutputPowerState::<ZwlrOutputPowerV1>::register(dh);
}

impl<L: PowerListener> OutputPowerState<L> {
    pub fn mode(&self, output_name: &str) -> PowerMode {
        self.modes.get(output_name).copied().unwrap_or_default()
    }

    pub fn is_off(&self, output_name: &str) -> bool {
        self.mode(output_name) == PowerMode::Off
    }

    /// True when at least one of `output_names` is powered on.
    pub fn any_on(&self, output_names: &[&str]) -> bool {
        output_names.iter().any(|name| !self.is_off(name))
    }

    /// Returns `true` if the mode changed; listeners of that output are notified.
    pub fn set_mode(&mut self, output_name: &str, mode: PowerMode) -> bool {
        if self.mode(output_name) == mode {
            return false;
        }
        match mode {
            PowerMode::On => {
                self.modes.remove(output_name);
            }
            PowerMode::Off => {
                self.modes.insert(output_name.to_owned(), PowerMode::Off);
            }
        }
        self.listeners.retain(|(_, listener)| listener.is_alive());
        for (name, listener) in &self.listeners {
            if name == output_name {
                listener.send_mode(mode);
            }
        }
        true
    }

    /// Turns every `Off` output back `On`; returns `true` if any woke up.
    pub fn wake_all(&mut self) -> bool {
        let sleeping: Vec<String> = self.modes.keys().cloned().collect();
        let woke = !sleeping.is_empty();
        for name in sleeping {
            self.set_mode(&name, PowerMode::On);
        }
        woke
    }

    /// The output went away: tell its listeners the control is no longer valid.
    pub fn output_removed(&mut self, output_name: &str) {
        self.modes.remove(output_name);
        self.listeners.retain(|(name, listener)| {
            if name != output_name {
                return listener.is_alive();
            }
            if listener.is_alive() {
                listener.send_failed();
            }
            false
        });
    }

    /// Bind `listener` to `output_name` and send the current mode.
    pub fn bind(&mut self, output_name: &str, listener: L) {
        self.listeners.retain(|(_, existing)| existing.is_alive());
        listener.send_mode(self.mode(output_name));
        self.listeners.push((output_name.to_owned(), listener));
    }

    pub fn is_bound(&self, listener: &L) -> bool {
        self.listeners.iter().any(|(_, existing)| existing == listener)
    }

    /// Forget a destroyed resource.
    pub fn release(&mut self, listener: &L) {
        self.listeners.retain(|(_, existing)| existing != listener);
    }
}

/// Resource data: the output this control was requested for, if it resolved.
pub struct OutputPowerData {
    output: Option<Output>,
}

impl GlobalDispatch<ZwlrOutputPowerManagerV1, ()> for State {
    fn can_view(client: Client, _: &()) -> bool {
        crate::state::is_trusted(&client)
    }

    fn bind(
        _: &mut Self,
        _: &DisplayHandle,
        _: &Client,
        resource: New<ZwlrOutputPowerManagerV1>,
        _: &(),
        init: &mut DataInit<'_, Self>,
    ) {
        init.init(resource, ());
    }
}

impl Dispatch<ZwlrOutputPowerManagerV1, ()> for State {
    fn request(
        state: &mut Self,
        _: &Client,
        _: &ZwlrOutputPowerManagerV1,
        request: zwlr_output_power_manager_v1::Request,
        _: &(),
        _: &DisplayHandle,
        init: &mut DataInit<'_, Self>,
    ) {
        match request {
            zwlr_output_power_manager_v1::Request::GetOutputPower { id, output } => {
                let resolved = Output::from_resource(&output)
                    .filter(|output| state.outputs().any(|known| known == output));
                let power = init.init(
                    id,
                    OutputPowerData {
                        output: resolved.clone(),
                    },
                );
                match resolved {
                    Some(output) if state.backend.supports_output_power() =>
                        state.output_power.bind(&output.name(), power),
                    _ => power.failed(),
                }
            }
            zwlr_output_power_manager_v1::Request::Destroy => {}
            _ => {}
        }
    }
}

impl Dispatch<ZwlrOutputPowerV1, OutputPowerData> for State {
    fn request(
        state: &mut Self,
        _: &Client,
        resource: &ZwlrOutputPowerV1,
        request: zwlr_output_power_v1::Request,
        data: &OutputPowerData,
        _: &DisplayHandle,
        _: &mut DataInit<'_, Self>,
    ) {
        match request {
            zwlr_output_power_v1::Request::SetMode { mode } => {
                let mode = match mode {
                    WEnum::Value(zwlr_output_power_v1::Mode::On) => PowerMode::On,
                    WEnum::Value(zwlr_output_power_v1::Mode::Off) => PowerMode::Off,
                    _ => {
                        resource.post_error(
                            zwlr_output_power_v1::Error::InvalidMode,
                            "invalid output power mode",
                        );
                        return;
                    }
                };
                // After `failed` the object is inert; requests are ignored.
                if !state.output_power.is_bound(resource) {
                    return;
                }
                let Some(output) = data
                    .output
                    .as_ref()
                    .filter(|output| state.outputs().any(|known| known == *output))
                else {
                    state.output_power.release(resource);
                    resource.failed();
                    return;
                };
                // Keep the guard at the mutation boundary too. Even an
                // accidentally registered global cannot freeze scanout.
                if !state.backend.supports_output_power() {
                    state.output_power.release(resource);
                    resource.failed();
                    return;
                }
                if state.output_power.set_mode(&output.name(), mode) {
                    state.needs_redraw = true;
                }
            }
            zwlr_output_power_v1::Request::Destroy => state.output_power.release(resource),
            _ => {}
        }
    }

    fn destroyed(state: &mut Self, _: ClientId, resource: &ZwlrOutputPowerV1, _: &OutputPowerData) {
        state.output_power.release(resource);
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::{cell::RefCell, rc::Rc};

    #[derive(Clone)]
    struct Mock {
        id: u32,
        alive: Rc<RefCell<bool>>,
        log: Rc<RefCell<Vec<String>>>,
    }

    impl Mock {
        fn new(id: u32) -> Self {
            Self {
                id,
                alive: Rc::new(RefCell::new(true)),
                log: Rc::new(RefCell::new(Vec::new())),
            }
        }

        fn log(&self) -> Vec<String> {
            self.log.borrow().clone()
        }
    }

    impl PartialEq for Mock {
        fn eq(&self, other: &Self) -> bool {
            self.id == other.id
        }
    }

    impl PowerListener for Mock {
        fn is_alive(&self) -> bool {
            *self.alive.borrow()
        }

        fn send_mode(&self, mode: PowerMode) {
            self.log.borrow_mut().push(format!("{mode:?}"));
        }

        fn send_failed(&self) {
            self.log.borrow_mut().push("failed".into());
        }
    }

    #[test]
    fn outputs_default_to_on() {
        let state = OutputPowerState::<Mock>::default();
        assert_eq!(state.mode("DP-1"), PowerMode::On);
        assert!(!state.is_off("DP-1"));
    }

    #[test]
    fn on_off_on_transitions_report_changes_and_notify() {
        let mut state = OutputPowerState::<Mock>::default();
        let listener = Mock::new(1);
        let other = Mock::new(2);
        state.bind("DP-1", listener.clone());
        state.bind("DP-2", other.clone());
        assert_eq!(listener.log(), ["On"]);

        assert!(!state.set_mode("DP-1", PowerMode::On));
        assert!(state.set_mode("DP-1", PowerMode::Off));
        assert!(state.is_off("DP-1"));
        assert!(!state.set_mode("DP-1", PowerMode::Off));
        assert!(state.set_mode("DP-1", PowerMode::On));
        assert!(!state.is_off("DP-1"));

        assert_eq!(listener.log(), ["On", "Off", "On"]);
        assert_eq!(other.log(), ["On"]);
    }

    #[test]
    fn dead_listeners_are_pruned_on_broadcast() {
        let mut state = OutputPowerState::<Mock>::default();
        let listener = Mock::new(1);
        state.bind("DP-1", listener.clone());
        *listener.alive.borrow_mut() = false;
        assert!(state.set_mode("DP-1", PowerMode::Off));
        assert!(!state.is_bound(&listener));
        assert_eq!(listener.log(), ["On"]);
    }

    #[test]
    fn wake_all_turns_every_sleeping_output_on() {
        let mut state = OutputPowerState::<Mock>::default();
        let listener = Mock::new(1);
        state.bind("DP-1", listener.clone());
        assert!(!state.wake_all());
        state.set_mode("DP-1", PowerMode::Off);
        state.set_mode("DP-2", PowerMode::Off);
        assert!(state.wake_all());
        assert!(!state.is_off("DP-1"));
        assert!(!state.is_off("DP-2"));
        assert_eq!(listener.log(), ["On", "Off", "On"]);
        assert!(!state.wake_all());
    }

    #[test]
    fn any_on_requires_one_powered_output() {
        let mut state = OutputPowerState::<Mock>::default();
        assert!(!state.any_on(&[]));
        assert!(state.any_on(&["DP-1", "DP-2"]));
        state.set_mode("DP-1", PowerMode::Off);
        assert!(state.any_on(&["DP-1", "DP-2"]));
        state.set_mode("DP-2", PowerMode::Off);
        assert!(!state.any_on(&["DP-1", "DP-2"]));
    }

    #[test]
    fn output_removed_fails_its_listeners_and_forgets_state() {
        let mut state = OutputPowerState::<Mock>::default();
        let gone = Mock::new(1);
        let kept = Mock::new(2);
        state.bind("DP-1", gone.clone());
        state.bind("DP-2", kept.clone());
        state.set_mode("DP-1", PowerMode::Off);
        state.output_removed("DP-1");
        assert_eq!(gone.log(), ["On", "Off", "failed"]);
        assert!(!state.is_bound(&gone));
        assert!(state.is_bound(&kept));
        assert!(!state.is_off("DP-1"));
        assert_eq!(kept.log(), ["On"]);
    }
}
