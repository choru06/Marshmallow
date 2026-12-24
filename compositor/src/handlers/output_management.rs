// SPDX-License-Identifier: GPL-3.0-or-later
//! Trusted wlr-output-management subscriptions and atomic configuration plans.
//!
//! The registered manager synchronizes observed outputs and accepts logical
//! position, scale and transform changes. Native displays also accept any
//! mode they offer and being turned off and on, the primary output included
//! while another output stays on; the backend relights the display before the
//! new state is published. Other
//! outputs have fixed render targets, so Test and Apply reject mode and
//! enable changes for them rather than publishing unsupported physical state.

use std::sync::Mutex;

use smithay::{
    desktop::layer_map_for_output,
    output::{Mode, Output, Scale},
    reexports::{
        wayland_protocols_wlr::output_management::v1::server::{
            zwlr_output_configuration_head_v1::{
                self as configuration_head, ZwlrOutputConfigurationHeadV1,
            },
            zwlr_output_configuration_v1::{self as configuration, ZwlrOutputConfigurationV1},
            zwlr_output_head_v1::{self as head, ZwlrOutputHeadV1},
            zwlr_output_manager_v1::{self as manager, ZwlrOutputManagerV1},
            zwlr_output_mode_v1::{self as mode, ZwlrOutputModeV1},
        },
        wayland_server::{
            backend::ClientId, protocol::wl_output, Client, DataInit, Dispatch, DisplayHandle,
            GlobalDispatch, New, Resource, WEnum,
        },
    },
    utils::Transform,
};

use crate::{drm_probe::plan::OfferedMode, output_config::AdaptiveSyncMode, state::State};
use validation::{add_plan, resolve_kms_mode, validate_plan, validate_fixed_target, Head, ModeSpec, Plan, PlanError};

#[derive(Clone, PartialEq)]
struct Snapshot {
    output: Output,
    name: String,
    description: String,
    physical_size: (i32, i32),
    make: String,
    model: String,
    /// The monitor's EDID serial; empty on the wire when unknown.
    serial: Option<String>,
    modes: Vec<ModeSpec>,
    preferred: Option<ModeSpec>,
    current: Option<ModeSpec>,
    enabled: bool,
    position: (i32, i32),
    transform: Transform,
    scale: f64,
    vrr_capable: bool,
    vrr_enabled: bool,
    /// A native display: modes and the enabled state can change.
    reconfigurable: bool,
}

fn mode_spec(mode: Mode) -> ModeSpec {
    (mode.size.w, mode.size.h, mode.refresh)
}

fn protocol_modes(output: &Output, offered: Option<Vec<OfferedMode>>) -> (Vec<ModeSpec>, Option<ModeSpec>) {
    let Some(offered) = offered else {
        return (output.modes().into_iter().map(mode_spec).collect(), output.preferred_mode().map(mode_spec));
    };
    let mut preferred = None;
    let mut modes = Vec::with_capacity(offered.len());
    for mode in offered {
        let ((w, h), refresh) = mode.spec;
        let spec = (w, h, refresh);
        if mode.preferred && preferred.is_none() { preferred = Some(spec); }
        modes.push(spec);
    }
    (modes, preferred)
}

fn snapshots(state: &State) -> Vec<Snapshot> {
    std::iter::once(&state.output)
        .chain(state.extra_outputs.iter().map(|extra| &extra.output))
        .map(|output| {
            let physical = output.physical_properties();
            let position = state
                .space
                .output_geometry(output)
                .map_or_else(|| output.current_location(), |geometry| geometry.loc);
            let (vrr_capable, vrr_enabled) = state.output_vrr(output);
            let offered = state.output_backend(output).and_then(|backend| backend.native_mode_choices());
            let (modes, preferred) = protocol_modes(output, offered);
            let identity = state.output_identity(output);
            Snapshot {
                vrr_capable,
                vrr_enabled,
                reconfigurable: state.output_reconfigurable(output),
                output: output.clone(),
                name: output.name(),
                description: output.description(),
                physical_size: (physical.size.w, physical.size.h),
                make: identity.make,
                model: identity.model,
                serial: identity.serial,
                modes,
                preferred,
                current: output.current_mode().map(mode_spec),
                enabled: state.space.outputs().any(|mapped| mapped == output),
                position: (position.x, position.y),
                transform: output.current_transform(),
                scale: output.current_scale().fractional_scale(),
            }
        })
        .collect()
}

struct AdvertisedMode {
    resource: ZwlrOutputModeV1,
    mode: ModeSpec,
    preferred: bool,
}

struct AdvertisedHead {
    resource: ZwlrOutputHeadV1,
    snapshot: Snapshot,
    modes: Vec<AdvertisedMode>,
}

impl AdvertisedHead {
    fn finish(&self) {
        for mode in &self.modes {
            if mode.resource.is_alive() {
                mode.resource.finished();
            }
        }
        if self.resource.is_alive() {
            self.resource.finished();
        }
    }

    fn update(
        &mut self,
        client: &Client,
        dh: &DisplayHandle,
        next: &Snapshot,
        initial: bool,
    ) -> Result<(), ()> {
        let resource = &self.resource;
        if !resource.is_alive() {
            return Ok(());
        }
        if initial {
            resource.name(next.name.clone());
            resource.description(next.description.clone());
            resource.physical_size(next.physical_size.0, next.physical_size.1);
            if resource.version() >= 2 {
                resource.make(next.make.clone());
                resource.model(next.model.clone());
                // The serial comes from the monitor's EDID. An empty serial
                // explicitly advertises that it is unknown.
                resource.serial_number(next.serial.clone().unwrap_or_default());
            }
        }
        if resource.version() >= 4 && (initial || self.snapshot.vrr_enabled != next.vrr_enabled) {
            resource.adaptive_sync(if next.vrr_enabled {
                head::AdaptiveSyncState::Enabled
            } else {
                head::AdaptiveSyncState::Disabled
            });
        }
        self.modes.retain(|mode| {
            let keep = next.modes.contains(&mode.mode)
                && (!mode.preferred || next.preferred == Some(mode.mode));
            if !keep && mode.resource.is_alive() {
                mode.resource.finished();
            }
            keep
        });
        for spec in &next.modes {
            let preferred = next.preferred == Some(*spec);
            if let Some(mode) = self.modes.iter_mut().find(|mode| mode.mode == *spec) {
                if preferred && !mode.preferred && mode.resource.is_alive() {
                    mode.resource.preferred();
                }
                mode.preferred = preferred;
                continue;
            }
            let mode = client
                .create_resource::<ZwlrOutputModeV1, ModeData, State>(
                    dh,
                    resource.version().min(3),
                    ModeData {
                        head: resource.clone(),
                        mode: *spec,
                    },
                )
                .map_err(|_| ())?;
            resource.mode(&mode);
            mode.size(spec.0, spec.1);
            mode.refresh(spec.2);
            if preferred {
                mode.preferred();
            }
            self.modes.push(AdvertisedMode {
                resource: mode,
                mode: *spec,
                preferred,
            });
        }
        let previous = &self.snapshot;
        if initial || previous.enabled != next.enabled {
            resource.enabled(i32::from(next.enabled));
        }
        if next.enabled {
            // Always resend current_mode: its resource may have been replaced
            // when a preferred flag was removed without changing the mode.
            if let Some(mode) = self
                .modes
                .iter()
                .find(|mode| Some(mode.mode) == next.current && mode.resource.is_alive())
            {
                resource.current_mode(&mode.resource);
            }
            if initial || !previous.enabled || previous.position != next.position {
                resource.position(next.position.0, next.position.1);
            }
            if initial || !previous.enabled || previous.transform != next.transform {
                resource.transform(to_wl_transform(next.transform));
            }
            if initial || !previous.enabled || previous.scale != next.scale {
                resource.scale(next.scale);
            }
        }
        self.snapshot = next.clone();
        Ok(())
    }
}

struct Subscription {
    manager: ZwlrOutputManagerV1,
    heads: Vec<AdvertisedHead>,
    retired: Vec<Output>,
}

impl Subscription {
    fn finish(&self) {
        for head in &self.heads {
            head.finish();
        }
        if self.manager.is_alive() {
            self.manager.finished();
        }
    }

    fn refresh(&mut self, dh: &DisplayHandle, snapshots: &[Snapshot], serial: u32) -> bool {
        if !self.manager.is_alive() {
            return false;
        }
        let Some(client) = self.manager.client() else {
            return false;
        };
        self.retired
            .retain(|output| snapshots.iter().any(|row| &row.output == output));
        self.heads.retain(|head| {
            let keep = snapshots
                .iter()
                .any(|row| row.output == head.snapshot.output);
            if !keep {
                head.finish();
            }
            keep
        });
        for row in snapshots {
            if self.retired.contains(&row.output) {
                continue;
            }
            if let Some(index) = self
                .heads
                .iter()
                .position(|head| head.snapshot.output == row.output)
            {
                if !self.heads[index].resource.is_alive() {
                    self.retired.push(row.output.clone());
                    continue;
                }
                // These properties are immutable during a head's lifetime.
                let old = &self.heads[index].snapshot;
                if old.name == row.name
                    && old.description == row.description
                    && old.physical_size == row.physical_size
                    && old.make == row.make
                    && old.model == row.model
                    && old.serial == row.serial
                {
                    if self.heads[index].update(&client, dh, row, false).is_err() {
                        self.finish();
                        return false;
                    }
                    continue;
                }
                self.heads.remove(index).finish();
            }
            let Ok(head) = client.create_resource::<ZwlrOutputHeadV1, HeadData, State>(
                dh,
                self.manager.version(),
                HeadData {
                    manager: self.manager.clone(),
                    output: row.output.clone(),
                },
            ) else {
                self.finish();
                return false;
            };
            self.manager.head(&head);
            let mut entry = AdvertisedHead {
                resource: head,
                snapshot: row.clone(),
                modes: Vec::new(),
            };
            if entry.update(&client, dh, row, true).is_err() {
                entry.finish();
                self.finish();
                return false;
            }
            self.heads.push(entry);
        }
        self.manager.done(serial);
        true
    }
}

/// Protocol serial and the last enabled/disabled topology sent to subscribers.
pub struct OutputManagementState {
    serial: u32,
    initialized: bool,
    snapshots: Vec<Snapshot>,
    subscribers: Vec<Subscription>,
    pending_configurations: usize,
}

impl Default for OutputManagementState {
    fn default() -> Self {
        Self {
            serial: 1,
            initialized: false,
            snapshots: Vec::new(),
            subscribers: Vec::new(),
            pending_configurations: 0,
        }
    }
}

impl OutputManagementState {
    /// Publish protocol versions 1 through 4 to trusted clients only.
    pub fn register(dh: &DisplayHandle) {
        dh.create_global::<State, ZwlrOutputManagerV1, _>(4, ());
    }

    /// Broadcast changes to the enabled/disabled output topology.
    pub fn sync_outputs(state: &mut State) {
        broadcast(state, false);
    }
}

/// Resource data retain output identity across hotplug and index changes.
pub struct HeadData {
    manager: ZwlrOutputManagerV1,
    output: Output,
}

/// An advertised mode belongs to exactly one head resource.
pub struct ModeData {
    head: ZwlrOutputHeadV1,
    mode: ModeSpec,
}

struct Transaction {
    serial: u32,
    manager: ZwlrOutputManagerV1,
    outputs: Vec<Output>,
    plans: Vec<(usize, Plan)>,
    children: Vec<ZwlrOutputConfigurationHeadV1>,
    used: bool,
    destroyed: bool,
    invalid: bool,
}

impl Transaction {
    fn mark_used(&mut self, management: &mut OutputManagementState) {
        // Destroy and the resource teardown callback can both follow Test or Apply.
        if !self.used {
            self.used = true;
            management.pending_configurations -= 1;
        }
    }
}

/// Single-use configuration shared with its per-head configuration resources.
pub struct ConfigurationData {
    pending: Mutex<Transaction>,
}

/// Per-head overrides live in the parent transaction, never in compositor state.
pub struct ConfigurationHeadData {
    configuration: ZwlrOutputConfigurationV1,
    head: ZwlrOutputHeadV1,
    index: Option<usize>,
}

/// Publish protocol versions 1 through 4 to trusted clients only.
pub fn register(dh: &DisplayHandle) {
    OutputManagementState::register(dh);
}

/// Reconcile after backend resize, hotplug, layout, scale or transform changes.
pub fn sync_outputs(state: &mut State) {
    OutputManagementState::sync_outputs(state);
}

/// Bind and explicit topology changes always take a fresh snapshot. A pending
/// configuration can outlive its manager and must observe transient changes.
pub(crate) fn poll_outputs(state: &mut State) {
    let management = &state.output_management;
    if !management.subscribers.is_empty() || management.pending_configurations != 0 {
        sync_outputs(state);
    }
}

#[cfg(test)]
#[test]
fn idle_dispatch_does_not_enumerate_modes_before_output_management_is_used() {
    let mut server = crate::test_support::TestServer::new();
    server.state.refresh();
    assert!(server.state.output_management.snapshots.is_empty());
    // Bind and configuration requests always perform a synchronous refresh.
    sync_outputs(&mut server.state);
    assert_eq!(server.state.output_management.snapshots.len(), 1);
    let initial = server.state.output_management.serial;
    server.state.output.change_current_state(None, None, Some(Scale::Integer(2)), None);
    sync_outputs(&mut server.state);
    assert_ne!(server.state.output_management.serial, initial);
    assert_eq!(server.state.output_management.snapshots[0].scale, 2.0);
}

fn broadcast(state: &mut State, force: bool) {
    let next = snapshots(state);
    let management = &mut state.output_management;
    management.subscribers.retain(|sub| sub.manager.is_alive());
    if management.initialized && next == management.snapshots && !force {
        return;
    }
    if management.initialized {
        // Exhaustion is fail-closed instead of reusing a serial belonging to
        // an ancient transaction. A u32 cannot increase beyond this point.
        let Some(serial) = management.serial.checked_add(1) else {
            for sub in &management.subscribers {
                sub.finish();
            }
            management.subscribers.clear();
            return;
        };
        management.serial = serial;
    }
    management.initialized = true;
    management.snapshots = next;
    management.subscribers.retain_mut(|sub| {
        sub.refresh(
            &state.display_handle,
            &management.snapshots,
            management.serial,
        )
    });
}

fn from_wl_transform(value: u32) -> Option<Transform> {
    match value {
        0 => Some(Transform::Normal),
        1 => Some(Transform::_90),
        2 => Some(Transform::_180),
        3 => Some(Transform::_270),
        4 => Some(Transform::Flipped),
        5 => Some(Transform::Flipped90),
        6 => Some(Transform::Flipped180),
        7 => Some(Transform::Flipped270),
        _ => None,
    }
}

fn to_wl_transform(value: Transform) -> wl_output::Transform {
    value.into()
}

fn configured_index(
    state: &State,
    pending: &Transaction,
    resource: &ZwlrOutputHeadV1,
) -> Option<usize> {
    let sub = state
        .output_management
        .subscribers
        .iter()
        .find(|sub| sub.manager == pending.manager && sub.manager.is_alive())?;
    let head = sub
        .heads
        .iter()
        .find(|head| &head.resource == resource && resource.is_alive())?;
    let data = resource.data::<HeadData>()?;
    if data.manager != pending.manager || data.output != head.snapshot.output {
        return None;
    }
    pending
        .outputs
        .iter()
        .position(|output| output == &data.output)
}

impl GlobalDispatch<ZwlrOutputManagerV1, ()> for State {
    fn can_view(client: Client, _: &()) -> bool {
        crate::state::is_trusted(&client)
    }

    fn bind(
        state: &mut Self,
        dh: &DisplayHandle,
        _: &Client,
        resource: New<ZwlrOutputManagerV1>,
        _: &(),
        init: &mut DataInit<'_, Self>,
    ) {
        let manager = init.init(resource, ());
        sync_outputs(state);
        if state.output_management.subscribers.len() >= 32
            || state.output_management.serial == u32::MAX
        {
            manager.finished();
            return;
        }
        let mut sub = Subscription {
            manager,
            heads: Vec::new(),
            retired: Vec::new(),
        };
        if sub.refresh(
            dh,
            &state.output_management.snapshots,
            state.output_management.serial,
        ) {
            state.output_management.subscribers.push(sub);
        }
    }
}

impl Dispatch<ZwlrOutputManagerV1, ()> for State {
    fn request(
        state: &mut Self,
        _: &Client,
        resource: &ZwlrOutputManagerV1,
        request: manager::Request,
        _: &(),
        _: &DisplayHandle,
        init: &mut DataInit<'_, Self>,
    ) {
        match request {
            manager::Request::Stop => {
                state
                    .output_management
                    .subscribers
                    .retain(|sub| &sub.manager != resource);
                resource.finished();
            }
            manager::Request::CreateConfiguration { id, serial } => {
                sync_outputs(state);
                state.output_management.pending_configurations += 1;
                init.init(
                    id,
                    ConfigurationData {
                        pending: Mutex::new(Transaction {
                            serial,
                            manager: resource.clone(),
                            outputs: state
                                .output_management
                                .snapshots
                                .iter()
                                .map(|row| row.output.clone())
                                .collect(),
                            plans: Vec::new(),
                            children: Vec::new(),
                            used: false,
                            destroyed: false,
                            invalid: false,
                        }),
                    },
                );
            }
            _ => {}
        }
    }

    fn destroyed(state: &mut Self, _: ClientId, resource: &ZwlrOutputManagerV1, _: &()) {
        state
            .output_management
            .subscribers
            .retain(|sub| &sub.manager != resource);
    }
}

impl Dispatch<ZwlrOutputHeadV1, HeadData> for State {
    fn request(
        _: &mut Self,
        _: &Client,
        _: &ZwlrOutputHeadV1,
        _: head::Request,
        _: &HeadData,
        _: &DisplayHandle,
        _: &mut DataInit<'_, Self>,
    ) {
    }
}

impl Dispatch<ZwlrOutputModeV1, ModeData> for State {
    fn request(
        _: &mut Self,
        _: &Client,
        _: &ZwlrOutputModeV1,
        _: mode::Request,
        _: &ModeData,
        _: &DisplayHandle,
        _: &mut DataInit<'_, Self>,
    ) {
    }
}

fn finish_configuration(
    state: &mut State,
    resource: &ZwlrOutputConfigurationV1,
    data: &ConfigurationData,
    apply: bool,
) {
    sync_outputs(state);
    let Ok(mut pending) = data.pending.lock() else {
        resource.failed();
        return;
    };
    if pending.used {
        resource.post_error(
            configuration::Error::AlreadyUsed,
            "configuration has already been used",
        );
        return;
    }
    pending.mark_used(&mut state.output_management);
    if pending.serial != state.output_management.serial {
        resource.cancelled();
        return;
    }
    if state.lock.is_locked() || pending.invalid || state.output_management.serial == u32::MAX {
        resource.failed();
        return;
    }
    let current = &state.output_management.snapshots;
    if pending.outputs.len() != current.len()
        || pending
            .outputs
            .iter()
            .zip(current)
            .any(|(output, row)| output != &row.output)
    {
        resource.cancelled();
        return;
    }
    let heads: Vec<_> = current
        .iter()
        .map(|row| Head {
            modes: row.modes.clone(),
            current: row.current,
            scale: row.scale,
            position: row.position,
            transform: to_wl_transform(row.transform) as u32,
            vrr_capable: row.vrr_capable,
        })
        .collect();
    match validate_plan(
        pending.serial,
        state.output_management.serial,
        &heads,
        &pending.plans,
    ) {
        Ok(()) => {}
        Err(PlanError::Cancelled) => {
            resource.cancelled();
            return;
        }
        Err(PlanError::DuplicateHead) => {
            resource.post_error(
                configuration::Error::AlreadyConfiguredHead,
                "head configured twice",
            );
            return;
        }
        Err(PlanError::UnconfiguredHead) => {
            resource.post_error(
                configuration::Error::UnconfiguredHead,
                "every head must be configured",
            );
            return;
        }
        Err(PlanError::Invalid) => {
            resource.failed();
            return;
        }
    }
    // Non-native backends allocate their render/scanout targets at
    // initialization (or host resize), not through this protocol. A logical
    // mode or enabled-state change alone cannot fulfill that hardware
    // request. Test and Apply must reject it before any head is mutated.
    // Native displays accept any mode they offer.
    let mut steps = Vec::new();
    for (index, plan) in &pending.plans {
        let row = &current[*index];
        if row.reconfigurable {
            let Some(step) = HardwareStep::from_plan(row, plan) else {
                resource.failed();
                return;
            };
            steps.push(step);
        } else if !validate_fixed_target(row.enabled, row.current, plan) {
            resource.failed();
            return;
        }
    }
    // Light displays before turning others off, so the output that takes over
    // the primary role is already in the layout when the primary goes dark.
    steps.sort_by_key(|step| !step.enabled);
    if !apply {
        resource.succeeded();
        return;
    }
    let plans = pending.plans.clone();
    let outputs = pending.outputs.clone();
    drop(pending);
    // Relight native displays first: this is the only fallible part. On a
    // failure, undo what already changed and leave the layout untouched.
    if let Err(err) = state.with_deferred_lid_policy(|state| apply_hardware_steps(state, &steps)) {
        tracing::warn!(%err, "output configuration could not be applied");
        broadcast(state, true);
        resource.failed();
        return;
    }
    // All validation precedes mutation. Smithay's following setters are infallible.
    let pointer = state.prepare_output_moves(plans.iter().filter_map(|(index, plan)| {
        plan.position.filter(|_| plan.enabled).map(|position| (&outputs[*index], position))
    }));
    for (index, plan) in &plans {
        let output = &outputs[*index];
        if !plan.enabled {
            // Already disabled, or turned off by the hardware steps above.
            continue;
        }
        // The selected mode was proven to be the current allocated target.
        // Leave the mode and frame pacer untouched; apply logical changes only.
        let scale = plan.scale.map(|scale| {
            if scale.fract() == 0.0 {
                Scale::Integer(scale as i32)
            } else {
                Scale::Fractional(scale)
            }
        });
        let transform = plan.transform.and_then(from_wl_transform);
        if scale.is_some_and(|value| value.fractional_scale() != output.current_scale().fractional_scale())
            || transform.is_some_and(|value| value != output.current_transform())
        {
            state.cancel_window_grabs_for_output(output);
        }
        output.change_current_state(
            None,
            transform,
            scale,
            plan.position.map(Into::into),
        );
        state.space.map_output(output, output.current_location());
        layer_map_for_output(output).arrange();
        // Validation proved the value is 0, or 1 on a VRR-capable output.
        if let Some(value) = plan.adaptive_sync {
            let mode = if value == 1 { AdaptiveSyncMode::On } else { AdaptiveSyncMode::Off };
            state.set_adaptive_sync_override(&output.name(), mode);
        }
    }
    state.refresh_adaptive_sync();
    state.finish_output_layout(pointer);
    broadcast(state, true);
    resource.succeeded();
}

/// What a configuration asks of one native display.
struct HardwareStep {
    output: Output,
    was_enabled: bool,
    enabled: bool,
    target: Option<ModeSpec>,
}

impl HardwareStep {
    fn from_plan(row: &Snapshot, plan: &Plan) -> Option<Self> {
        // Enabling may negotiate a different mode. Only an explicit request
        // asks the backend to switch away from the mode it just negotiated.
        let target = if plan.enabled && (plan.mode.is_some() || plan.custom_mode.is_some()) {
            Some(resolve_kms_mode(&row.modes, plan)?)
        } else {
            None
        };
        Some(Self {
            output: row.output.clone(),
            was_enabled: row.enabled,
            enabled: plan.enabled,
            target,
        })
    }
}

/// Turn displays on or off and switch modes. Stops at the first failure and
/// reverts the steps already taken, newest first.
fn apply_hardware_steps(state: &mut State, steps: &[HardwareStep]) -> Result<(), String> {
    enum Done { Enabled(Output, bool), Mode(Output, ModeSpec) }
    let mut done = Vec::new();
    let mut result = Ok(());
    for step in steps {
        if step.enabled != step.was_enabled {
            if let Err(err) = state.set_output_enabled(&step.output, step.enabled) {
                result = Err(err);
                break;
            }
            done.push(Done::Enabled(step.output.clone(), step.was_enabled));
        }
        if let Some(target) = step.target {
            let Some(current) = step.output.current_mode().map(mode_spec) else {
                result = Err("enabled output has no current mode".into());
                break;
            };
            if target != current {
                state.cancel_window_grabs_for_output(&step.output);
                if let Err(err) = state.switch_output_mode(&step.output, target) {
                    result = Err(err);
                    break;
                }
                done.push(Done::Mode(step.output.clone(), current));
            }
        }
    }
    if result.is_err() {
        for undo in done.into_iter().rev() {
            let reverted = match undo {
                Done::Enabled(output, enabled) => state.set_output_enabled(&output, enabled),
                Done::Mode(output, mode) => state.switch_output_mode(&output, mode),
            };
            if let Err(err) = reverted {
                tracing::warn!(%err, "reverting an output configuration step failed");
            }
        }
    } else {
        // Only committed enable-state changes supersede a pending lid restore.
        for change in done {
            if let Done::Enabled(output, _) = change {
                state.forget_lid_restore_for(&output);
            }
        }
    }
    result
}

impl Dispatch<ZwlrOutputConfigurationV1, ConfigurationData> for State {
    fn request(
        state: &mut Self,
        _: &Client,
        resource: &ZwlrOutputConfigurationV1,
        request: configuration::Request,
        data: &ConfigurationData,
        dh: &DisplayHandle,
        init: &mut DataInit<'_, Self>,
    ) {
        match request {
            configuration::Request::Test => {
                finish_configuration(state, resource, data, false);
                return;
            }
            configuration::Request::Apply => {
                finish_configuration(state, resource, data, true);
                return;
            }
            configuration::Request::Destroy => {
                let children = if let Ok(mut pending) = data.pending.lock() {
                    pending.mark_used(&mut state.output_management);
                    pending.destroyed = true;
                    std::mem::take(&mut pending.children)
                } else {
                    Vec::new()
                };
                for child in children {
                    let _ = dh.backend_handle().destroy_object::<State>(&child.id());
                }
                return;
            }
            _ => {}
        }
        let Ok(mut pending) = data.pending.lock() else {
            if let configuration::Request::EnableHead { id, head } = request {
                init.init(
                    id,
                    ConfigurationHeadData {
                        configuration: resource.clone(),
                        head,
                        index: None,
                    },
                );
            }
            resource.failed();
            return;
        };
        let (head, enabled) = match request {
            configuration::Request::EnableHead { id, head } => {
                let index = configured_index(state, &pending, &head);
                let child = init.init(
                    id,
                    ConfigurationHeadData {
                        configuration: resource.clone(),
                        head: head.clone(),
                        index,
                    },
                );
                pending.children.push(child);
                (head, true)
            }
            configuration::Request::DisableHead { head } => (head, false),
            _ => return,
        };
        if pending.used {
            resource.post_error(
                configuration::Error::AlreadyUsed,
                "configuration has already been used",
            );
            return;
        }
        let Some(index) = configured_index(state, &pending, &head) else {
            pending.invalid = true;
            return;
        };
        if add_plan(
            &mut pending.plans,
            index,
            Plan {
                enabled,
                ..Plan::default()
            },
        )
        .is_err()
        {
            resource.post_error(
                configuration::Error::AlreadyConfiguredHead,
                "head configured twice",
            );
        }
    }

    fn destroyed(
        state: &mut Self,
        _: ClientId,
        _: &ZwlrOutputConfigurationV1,
        data: &ConfigurationData,
    ) {
        if let Ok(mut pending) = data.pending.lock() {
            pending.mark_used(&mut state.output_management);
            pending.destroyed = true;
            pending.children.clear();
        }
    }
}

impl Dispatch<ZwlrOutputConfigurationHeadV1, ConfigurationHeadData> for State {
    fn request(
        state: &mut Self,
        _: &Client,
        resource: &ZwlrOutputConfigurationHeadV1,
        request: configuration_head::Request,
        data: &ConfigurationHeadData,
        _: &DisplayHandle,
        _: &mut DataInit<'_, Self>,
    ) {
        let Some(configuration) = data.configuration.data::<ConfigurationData>() else {
            return;
        };
        let Ok(mut pending) = configuration.pending.lock() else {
            return;
        };
        if pending.destroyed {
            return;
        }
        if pending.used {
            data.configuration.post_error(
                configuration::Error::AlreadyUsed,
                "configuration has already been used",
            );
            return;
        }
        let Some(index) = data.index else {
            pending.invalid = true;
            return;
        };
        let Some((_, plan)) = pending
            .plans
            .iter_mut()
            .find(|(configured, _)| *configured == index)
        else {
            return;
        };
        let already_set = match request {
            configuration_head::Request::SetMode { .. }
            | configuration_head::Request::SetCustomMode { .. } => {
                plan.mode.is_some() || plan.custom_mode.is_some()
            }
            configuration_head::Request::SetPosition { .. } => plan.position.is_some(),
            configuration_head::Request::SetTransform { .. } => plan.transform.is_some(),
            configuration_head::Request::SetScale { .. } => plan.scale.is_some(),
            configuration_head::Request::SetAdaptiveSync { .. } => plan.adaptive_sync.is_some(),
            _ => return,
        };
        if already_set {
            resource.post_error(
                configuration_head::Error::AlreadySet,
                "property has already been set",
            );
            return;
        }
        match request {
            configuration_head::Request::SetMode { mode } => {
                let advertised = state.output_management.subscribers.iter().any(|sub| {
                    sub.heads.iter().any(|head| {
                        head.resource == data.head
                            && head.modes.iter().any(|entry| entry.resource == mode)
                    })
                });
                let mode_data = mode.data::<ModeData>().filter(|mode_data| {
                    advertised && mode_data.head == data.head && mode.is_alive()
                });
                if let Some(mode_data) = mode_data {
                    plan.mode = Some(mode_data.mode);
                } else {
                    pending.invalid = true;
                    resource.post_error(
                        configuration_head::Error::InvalidMode,
                        "mode does not belong to head",
                    );
                }
            }
            configuration_head::Request::SetCustomMode {
                width,
                height,
                refresh,
            } => plan.custom_mode = Some((width, height, refresh)),
            configuration_head::Request::SetPosition { x, y } => plan.position = Some((x, y)),
            configuration_head::Request::SetTransform { transform } => {
                plan.transform = Some(match transform {
                    WEnum::Value(value) => value as u32,
                    WEnum::Unknown(value) => value,
                })
            }
            configuration_head::Request::SetScale { scale } => plan.scale = Some(scale),
            configuration_head::Request::SetAdaptiveSync { state } => {
                plan.adaptive_sync = Some(match state {
                    WEnum::Value(value) => value as u32,
                    WEnum::Unknown(value) => value,
                })
            }
            _ => {}
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn idle_dispatch_skips_modes_after_explicit_sync_without_subscribers() {
        let mut server = crate::test_support::TestServer::new();
        sync_outputs(&mut server.state);
        let initial = server.state.output_management.serial;
        let mode = Mode { size: (640, 480).into(), refresh: 60_000 };
        server.state.output.add_mode(mode);
        server.state.refresh();
        assert_eq!(server.state.output_management.serial, initial);
        assert!(!server.state.output_management.snapshots[0].modes.contains(&(640, 480, 60_000)));

        sync_outputs(&mut server.state);
        assert_ne!(server.state.output_management.serial, initial);
        assert!(server.state.output_management.snapshots[0].modes.contains(&(640, 480, 60_000)));
    }

    mod subscriptions {
        use crate::test_support::{TestClient, TestClientState, TestServer};
        use smithay::output::Scale;
        use std::sync::{Arc, OnceLock, atomic::{AtomicU32, Ordering}};
        use wayland_client::{protocol::wl_registry::{self, WlRegistry}, Connection, Dispatch, QueueHandle};
        use wayland_protocols_wlr::output_management::v1::client::{
            zwlr_output_configuration_head_v1::ZwlrOutputConfigurationHeadV1 as ConfigHead,
            zwlr_output_configuration_v1::{self as config, ZwlrOutputConfigurationV1 as Config},
            zwlr_output_head_v1::{self as head, ZwlrOutputHeadV1 as Head},
            zwlr_output_manager_v1::{self as manager, ZwlrOutputManagerV1 as Manager},
            zwlr_output_mode_v1::ZwlrOutputModeV1 as Mode,
        };

        #[derive(Default)]
        struct Watch {
            head: OnceLock<Head>,
            serial: AtomicU32,
        }

        #[derive(Clone, Default)]
        struct Binding {
            manager: Arc<OnceLock<Manager>>,
            watch: Arc<Watch>,
        }

        impl Dispatch<WlRegistry, Binding> for TestClientState {
            fn event(_: &mut Self, registry: &WlRegistry, event: wl_registry::Event,
                     binding: &Binding, _: &Connection, qh: &QueueHandle<Self>) {
                if let wl_registry::Event::Global { name, interface, .. } = event {
                    if interface == "zwlr_output_manager_v1" {
                        let _ = binding.manager.set(registry.bind(name, 4, qh, binding.watch.clone()));
                    }
                }
            }
        }
        impl Dispatch<Manager, Arc<Watch>> for TestClientState {
            fn event(_: &mut Self, _: &Manager, event: manager::Event,
                     watch: &Arc<Watch>, _: &Connection, _: &QueueHandle<Self>) {
                match event {
                    manager::Event::Head { head } => { let _ = watch.head.set(head); }
                    manager::Event::Done { serial } => watch.serial.store(serial, Ordering::Relaxed),
                    _ => {}
                }
            }
            wayland_client::event_created_child!(TestClientState, Manager, [
                manager::EVT_HEAD_OPCODE => (Head, ())
            ]);
        }
        impl Dispatch<Head, ()> for TestClientState {
            fn event(_: &mut Self, _: &Head, _: head::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {}
            wayland_client::event_created_child!(TestClientState, Head, [
                head::EVT_MODE_OPCODE => (Mode, ())
            ]);
        }
        impl Dispatch<Config, Arc<OnceLock<config::Event>>> for TestClientState {
            fn event(_: &mut Self, _: &Config, event: config::Event,
                     result: &Arc<OnceLock<config::Event>>, _: &Connection, _: &QueueHandle<Self>) {
                let _ = result.set(event);
            }
        }
        wayland_client::delegate_noop!(TestClientState: ignore Mode);
        wayland_client::delegate_noop!(TestClientState: ignore ConfigHead);

        fn bind(server: &mut TestServer, client: &mut TestClient) -> (Manager, Arc<Watch>) {
            let binding = Binding::default();
            client.connection.display().get_registry(&client.queue.handle(), binding.clone());
            server.roundtrip(client);
            server.roundtrip(client);
            (binding.manager.get().unwrap().clone(), binding.watch)
        }

        #[test]
        fn polling_stops_with_the_last_manager_and_rebind_gets_current_outputs() {
            let mut server = TestServer::new();
            let mut client = server.connect();
            let (first, _) = bind(&mut server, &mut client);
            let (last, watch) = bind(&mut server, &mut client);
            first.stop();
            server.roundtrip(&mut client);
            let initial = watch.serial.load(Ordering::Relaxed);
            server.state.output.change_current_state(None, None, Some(Scale::Integer(2)), None);
            server.state.refresh();
            server.roundtrip(&mut client);
            let updated = watch.serial.load(Ordering::Relaxed);
            assert_ne!(updated, initial);

            last.stop();
            server.roundtrip(&mut client);
            server.state.output.change_current_state(None, None, Some(Scale::Integer(1)), None);
            server.state.refresh();
            assert_eq!(server.state.output_management.serial, updated);
            let (_, rebound) = bind(&mut server, &mut client);
            assert!(rebound.serial.load(Ordering::Relaxed) > updated);
            assert_eq!(server.state.output_management.snapshots[0].scale, 1.0);
        }

        #[test]
        fn pending_configuration_detects_transient_changes_after_stop() {
            let mut server = TestServer::new();
            let mut client = server.connect();
            let (manager, watch) = bind(&mut server, &mut client);
            let qh = client.queue.handle();
            let result = Arc::new(OnceLock::new());
            let serial = watch.serial.load(Ordering::Relaxed);
            let abandoned = manager.create_configuration(serial, &qh, Arc::default());
            let config = manager.create_configuration(serial, &qh, result.clone());
            config.enable_head(watch.head.get().unwrap(), &qh, ());
            manager.stop();
            abandoned.destroy();
            server.roundtrip(&mut client);

            // A final synchronous refresh alone would miss the round trip.
            for scale in [2, 1] {
                server.state.output.change_current_state(None, None, Some(Scale::Integer(scale)), None);
                server.state.refresh();
            }
            config.test();
            server.roundtrip(&mut client);
            assert!(matches!(result.get(), Some(config::Event::Cancelled)));
        }

        #[test]
        fn tested_and_destroyed_configurations_do_not_keep_polling() {
            let mut server = TestServer::new();
            let mut client = server.connect();
            let (manager, watch) = bind(&mut server, &mut client);
            let qh = client.queue.handle();
            let serial = watch.serial.load(Ordering::Relaxed);
            let result = Arc::new(OnceLock::new());
            let config = manager.create_configuration(serial, &qh, result.clone());
            config.enable_head(watch.head.get().unwrap(), &qh, ());
            let abandoned = manager.create_configuration(serial, &qh, Arc::default());
            manager.stop();
            config.test();
            abandoned.destroy();
            server.roundtrip(&mut client);
            assert!(matches!(result.get(), Some(config::Event::Succeeded)));

            server.state.output.change_current_state(None, None, Some(Scale::Integer(2)), None);
            server.state.refresh();
            assert_eq!(server.state.output_management.serial, serial);
        }
    }

    #[cfg(feature = "native-session")]
    fn lid_owned_panel() -> (crate::test_support::TestServer, Output) {
        let mut server = crate::test_support::TestServer::new();
        let state = &mut server.state;
        let extras = crate::backend::headless::virtual_outputs(&state.output, &[((640, 480), 60_000); 2]).unwrap();
        state.add_extra_outputs(extras);
        let panel = state.extra_outputs[0].output.clone();
        state.set_output_enabled(&panel, false).unwrap();
        state.primary_off.lid_closed = true;
        state.primary_off.lid_output = Some(panel.name());
        (server, panel)
    }

    #[cfg(feature = "native-session")]
    #[test]
    fn lid_restore_yields_only_to_a_committed_panel_enable_change() {
        let (mut server, panel) = lid_owned_panel();
        let state = &mut server.state;
        let step = |was_enabled, enabled| HardwareStep {
            output: panel.clone(), was_enabled, enabled, target: None,
        };
        let other = HardwareStep {
            output: state.extra_outputs[1].output.clone(), was_enabled: true, enabled: false, target: None,
        };
        apply_hardware_steps(state, &[other, step(false, false)]).unwrap();
        assert_eq!(state.primary_off.lid_output, Some(panel.name()), "restating off retains lid ownership");

        apply_hardware_steps(state, &[step(false, true)]).unwrap();
        assert!(state.primary_off.lid_output.is_none(), "a committed enable supersedes lid ownership");
        apply_hardware_steps(state, &[step(true, false)]).unwrap();
        state.set_lid_closed(false);
        assert!(state.space.output_geometry(&panel).is_none(), "the user's later disable must survive lid open");
    }

    #[cfg(feature = "native-session")]
    #[test]
    fn lid_restore_survives_rollback_after_a_later_head_rejects_its_mode() {
        let (mut server, panel) = lid_owned_panel();
        let state = &mut server.state;
        let enable = HardwareStep { output: panel.clone(), was_enabled: false, enabled: true, target: None };
        // The virtual extra can be remapped, but the fixed headless primary
        // cannot perform this native modeset. Rollback disables the extra.
        let fail = HardwareStep {
            output: state.output.clone(), was_enabled: true, enabled: true, target: Some((1024, 768, 60_000)),
        };
        assert!(apply_hardware_steps(state, &[enable, fail]).is_err());
        assert!(state.space.output_geometry(&panel).is_none());
        assert_eq!(state.primary_off.lid_output, Some(panel.name()));
        state.set_lid_closed(false);
        assert!(state.space.output_geometry(&panel).is_some(), "lid open restores the rolled-back panel");
    }

    #[cfg(feature = "native-session")]
    #[test]
    fn lid_restore_waits_for_rollback_when_a_broken_head_is_retired() {
        let (mut server, panel) = lid_owned_panel();
        let state = &mut server.state;
        state.primary_off.lid_closed = false;
        state.with_deferred_lid_policy(|state| {
            state.set_output_enabled(&panel, true).unwrap();
            // A modeset on the next head loses scanout. Retirement calls
            // apply_lid_policy synchronously, before the first enable is undone.
            state.retire_extra_output(1);
            state.set_output_enabled(&panel, false).unwrap();
        });
        assert!(state.space.output_geometry(&panel).is_some(), "retry against the rolled-back layout");
        assert!(state.primary_off.lid_output.is_none());
    }

    #[test]
    fn reprobed_inventory_replaces_boot_modes_and_preference_even_when_empty() {
        let server = crate::test_support::TestServer::new();
        let output = &server.state.output;
        assert_eq!(protocol_modes(output, None), (vec![(800, 600, 60_000)], Some((800, 600, 60_000))));
        let offered = vec![
            OfferedMode { spec: ((1280, 720), 60_000), preferred: false },
            OfferedMode { spec: ((1920, 1080), 59_940), preferred: true },
        ];
        assert_eq!(protocol_modes(output, Some(offered)),
            (vec![(1280, 720, 60_000), (1920, 1080, 59_940)], Some((1920, 1080, 59_940))));
        assert_eq!(protocol_modes(output, Some(vec![])), (vec![], None));
    }

    #[test]
    fn enable_honors_an_explicit_mode_but_keeps_the_negotiated_mode_when_unspecified() {
        let mut server = crate::test_support::TestServer::new();
        let mut before = snapshots(&server.state).remove(0);
        before.enabled = false;
        let implicit = Plan { enabled: true, ..Plan::default() };
        let explicit = Plan { mode: before.current, ..implicit.clone() };
        let explicit = HardwareStep::from_plan(&before, &explicit).expect("advertised mode");
        let implicit = HardwareStep::from_plan(&before, &implicit).expect("unspecified mode");

        // Model the already relit output. Its new mode differs from the one
        // captured by the configuration, and this fixed backend cannot switch back.
        let negotiated = Mode { size: (640, 480).into(), refresh: 60_000 };
        before.output.change_current_state(Some(negotiated), None, None, None);
        assert!(apply_hardware_steps(&mut server.state, &[implicit]).is_ok());
        assert!(apply_hardware_steps(&mut server.state, &[explicit]).is_err());
        assert_eq!(before.output.current_mode(), Some(negotiated));
    }

    #[test]
    fn transform_conversion_roundtrips_all_eight_variants() {
        for (wayland, smithay) in [
            (wl_output::Transform::Normal, Transform::Normal),
            (wl_output::Transform::_90, Transform::_90),
            (wl_output::Transform::_180, Transform::_180),
            (wl_output::Transform::_270, Transform::_270),
            (wl_output::Transform::Flipped, Transform::Flipped),
            (wl_output::Transform::Flipped90, Transform::Flipped90),
            (wl_output::Transform::Flipped180, Transform::Flipped180),
            (wl_output::Transform::Flipped270, Transform::Flipped270),
        ] {
            assert_eq!(from_wl_transform(wayland as u32), Some(smithay));
            assert_eq!(to_wl_transform(smithay), wayland);
        }
        assert_eq!(from_wl_transform(8), None);
        assert_eq!(from_wl_transform(u32::MAX), None);
    }
}

mod validation {
    pub(super) type ModeSpec = (i32, i32, i32);

    #[derive(Clone, Debug, Default)]
    pub(super) struct Plan {
        pub enabled: bool,
        pub mode: Option<ModeSpec>,
        pub custom_mode: Option<ModeSpec>,
        pub position: Option<(i32, i32)>,
        pub transform: Option<u32>,
        pub scale: Option<f64>,
        pub adaptive_sync: Option<u32>,
    }

    pub(super) struct Head {
        pub modes: Vec<ModeSpec>,
        pub current: Option<ModeSpec>,
        pub scale: f64,
        pub position: (i32, i32),
        pub transform: u32,
        pub vrr_capable: bool,
    }

    #[derive(Debug, PartialEq, Eq)]
    pub(super) enum PlanError {
        Cancelled,
        DuplicateHead,
        UnconfiguredHead,
        Invalid,
    }

    pub(super) fn add_plan(
        plans: &mut Vec<(usize, Plan)>,
        index: usize,
        plan: Plan,
    ) -> Result<(), PlanError> {
        if plans.iter().any(|(configured, _)| *configured == index) {
            return Err(PlanError::DuplicateHead);
        }
        plans.push((index, plan));
        Ok(())
    }

    /// Fixed-size render targets and physical scanout cannot be recreated by
    /// output-management yet. Explicitly restating their existing mode is
    /// valid, including a custom refresh of zero (unspecified).
    pub(super) fn validate_fixed_target(enabled: bool, current: Option<ModeSpec>, plan: &Plan) -> bool {
        if plan.enabled != enabled { return false; }
        if !enabled { return true; }
        let Some((w,h,r)) = current else { return false; };
        if let Some((width,height,refresh)) = plan.custom_mode {
            return width == w && height == h && (refresh == 0 || refresh == r);
        }
        plan.mode.map_or(true, |mode| mode == (w,h,r))
    }

    /// Resolve an explicit native mode request against the advertised modes.
    /// A custom refresh of zero picks the fastest mode of the requested size.
    pub(super) fn resolve_kms_mode(modes: &[ModeSpec], plan: &Plan) -> Option<ModeSpec> {
        if let Some(mode) = plan.mode {
            return modes.contains(&mode).then_some(mode);
        }
        if let Some((width, height, refresh)) = plan.custom_mode {
            return modes.iter().copied()
                .filter(|&(w, h, r)| w == width && h == height && (refresh == 0 || r == refresh))
                .max_by_key(|&(_, _, r)| r);
        }
        None
    }

    pub(super) fn validate_plan(
        serial: u32,
        current_serial: u32,
        heads: &[Head],
        plans: &[(usize, Plan)],
    ) -> Result<(), PlanError> {
        if serial != current_serial {
            return Err(PlanError::Cancelled);
        }
        let mut seen = vec![false; heads.len()];
        let mut enabled = 0;
        for (index, plan) in plans {
            let Some(head) = heads.get(*index) else {
                return Err(PlanError::Invalid);
            };
            if seen[*index] {
                return Err(PlanError::DuplicateHead);
            }
            seen[*index] = true;
            if !plan.enabled {
                // The primary display may go dark too: the layout hands its
                // role to an output that stays on (see output_evacuation).
                continue;
            }
            enabled += 1;
            let scale = plan.scale.unwrap_or(head.scale);
            if !scale.is_finite()
                || scale <= 0.0
                || plan
                    .scale
                    .is_some_and(|scale| !(0.25..=4.0).contains(&scale))
            {
                return Err(PlanError::Invalid);
            }
            if plan.transform.is_some_and(|transform| transform > 7)
                || plan.adaptive_sync.is_some_and(|value| value > 1 || (value == 1 && !head.vrr_capable))
                || (plan.mode.is_some() && plan.custom_mode.is_some())
                || plan.mode.is_some_and(|mode| !head.modes.contains(&mode))
            {
                return Err(PlanError::Invalid);
            }
            let mode = plan.custom_mode.or(plan.mode).or(head.current);
            let Some((width, height, refresh)) = mode else {
                return Err(PlanError::Invalid);
            };
            if !(1..=16384).contains(&width) || !(1..=16384).contains(&height) || refresh < 0 {
                return Err(PlanError::Invalid);
            }
            let (x, y) = plan.position.unwrap_or(head.position);
            if plan.position.is_some() && !crate::output_config::valid_position([x, y]) {
                return Err(PlanError::Invalid);
            }
            let (width, height) = if plan.transform.unwrap_or(head.transform) % 2 == 1 {
                (height, width)
            } else {
                (width, height)
            };
            let width = (f64::from(width) / scale).ceil();
            let height = (f64::from(height) / scale).ceil();
            if width > f64::from(i32::MAX)
                || height > f64::from(i32::MAX)
                || x.checked_add(width as i32).is_none()
                || y.checked_add(height as i32).is_none()
            {
                return Err(PlanError::Invalid);
            }
        }
        if seen.iter().any(|seen| !seen) {
            return Err(PlanError::UnconfiguredHead);
        }
        if enabled == 0 {
            return Err(PlanError::Invalid);
        }
        Ok(())
    }

    #[cfg(test)]
    mod tests {
        use super::*;

        fn head() -> Head {
            Head {
                modes: vec![(1920, 1080, 60_000)],
                current: Some((1920, 1080, 60_000)),
                scale: 1.0,
                position: (0, 0),
                transform: 0,
                vrr_capable: false,
            }
        }

        fn enabled() -> Plan {
            Plan {
                enabled: true,
                ..Plan::default()
            }
        }

        #[test]
        fn fixed_target_rejects_changes_that_cannot_reach_the_backend() {
            let current = Some((1920,1080,60_000));
            for mode in [(1920,1080,60_000), (1920,1080,144_000), (1280,720,60_000),
                         (1920,1080,0), (16384,16384,60_000)] {
                let advertised = Plan { mode: Some(mode), ..enabled() };
                let custom = Plan { custom_mode: Some(mode), ..enabled() };
                assert_eq!(validate_fixed_target(true,current,&advertised), Some(mode)==current);
                assert_eq!(validate_fixed_target(true,current,&custom),
                    mode.0==1920 && mode.1==1080 && (mode.2==0 || mode.2==60_000));
            }
            assert!(!validate_fixed_target(true,current,&Plan::default()));
            assert!(!validate_fixed_target(false,current,&enabled()));
            assert!(validate_fixed_target(false,current,&Plan::default()));
            assert!(!validate_fixed_target(true,None,&enabled()));
            for scale in [0.25,1.0,1.5,4.0] {
                for transform in 0..8 {
                    let logical = Plan { scale:Some(scale), transform:Some(transform),
                        position:Some((-1920,100)), ..enabled() };
                    assert!(validate_fixed_target(true,current,&logical));
                }
            }
        }

        #[test]
        fn native_display_accepts_only_modes_it_offers() {
            let modes = [(1920, 1080, 60_000), (1920, 1080, 144_000), (1280, 720, 60_000)];
            let current = Some((1920, 1080, 60_000));
            let pick = |plan: Plan| resolve_kms_mode(&modes, &plan);
            assert_eq!(pick(enabled()), None);
            assert_eq!(pick(Plan { mode: Some((1280, 720, 60_000)), ..enabled() }), Some((1280, 720, 60_000)));
            assert_eq!(pick(Plan { mode: Some((2560, 1440, 60_000)), ..enabled() }), None);
            assert_eq!(pick(Plan { custom_mode: Some((1920, 1080, 0)), ..enabled() }), Some((1920, 1080, 144_000)));
            assert_eq!(pick(Plan { custom_mode: Some((1920, 1080, 60_000)), ..enabled() }), current);
            assert_eq!(pick(Plan { custom_mode: Some((1920, 1080, 75_000)), ..enabled() }), None);
            assert_eq!(pick(Plan { custom_mode: Some((800, 600, 0)), ..enabled() }), None);
        }

        #[test]
        fn stale_serial_cancels_before_validating_the_plan() {
            assert_eq!(
                validate_plan(1, 2, &[head()], &[]),
                Err(PlanError::Cancelled)
            );
        }

        #[test]
        fn duplicate_enable_and_disable_requests_preserve_the_first_plan() {
            for first in [enabled(), Plan::default()] {
                for second in [enabled(), Plan::default()] {
                    let mut plans = Vec::new();
                    assert_eq!(add_plan(&mut plans, 0, first.clone()), Ok(()));
                    assert_eq!(
                        add_plan(&mut plans, 0, second),
                        Err(PlanError::DuplicateHead)
                    );
                    assert_eq!(plans.len(), 1);
                    assert_eq!(plans[0].1.enabled, first.enabled);
                }
            }
        }

        #[test]
        fn disabling_the_last_output_is_rejected() {
            assert_eq!(
                validate_plan(1, 1, &[head()], &[(0, Plan::default())]),
                Err(PlanError::Invalid)
            );
        }

        #[test]
        fn primary_disable_is_accepted_while_another_output_stays_on() {
            assert_eq!(
                validate_plan(
                    1,
                    1,
                    &[head(), head()],
                    &[(0, Plan::default()), (1, enabled())]
                ),
                Ok(())
            );
            // Turning every output off at once is still refused.
            assert_eq!(
                validate_plan(
                    1,
                    1,
                    &[head(), head()],
                    &[(0, Plan::default()), (1, Plan::default())]
                ),
                Err(PlanError::Invalid)
            );
        }

        #[test]
        fn invalid_scales_are_rejected() {
            for scale in [
                f64::NAN,
                f64::INFINITY,
                f64::NEG_INFINITY,
                -1.0,
                0.0,
                0.249,
                4.001,
            ] {
                let plan = Plan {
                    scale: Some(scale),
                    ..enabled()
                };
                assert_eq!(
                    validate_plan(1, 1, &[head()], &[(0, plan)]),
                    Err(PlanError::Invalid)
                );
            }
        }

        #[test]
        fn unsafe_coordinate_offsets_are_rejected_before_moving_a_display() {
            for position in [(i32::MIN, 0), (0, i32::MIN), (0, i32::MAX - 2000)] {
                let plan = Plan { position: Some(position), ..enabled() };
                assert_eq!(validate_plan(1, 1, &[head()], &[(0, plan)]), Err(PlanError::Invalid));
            }
        }

        #[test]
        fn valid_scale_transform_and_position_are_accepted() {
            for scale in [0.25, 1.0, 1.5, 4.0] {
                for transform in 0..8 {
                    let plan = Plan {
                        scale: Some(scale),
                        transform: Some(transform),
                        position: Some((-1920, 100)),
                        ..enabled()
                    };
                    assert_eq!(validate_plan(1, 1, &[head()], &[(0, plan)]), Ok(()));
                }
            }
        }

        #[test]
        fn missing_duplicate_and_unknown_heads_are_rejected() {
            assert_eq!(
                validate_plan(1, 1, &[head()], &[]),
                Err(PlanError::UnconfiguredHead)
            );
            assert_eq!(
                validate_plan(1, 1, &[head()], &[(0, enabled()), (0, enabled())]),
                Err(PlanError::DuplicateHead)
            );
            assert_eq!(
                validate_plan(1, 1, &[head()], &[(1, enabled())]),
                Err(PlanError::Invalid)
            );
        }

        #[test]
        fn invalid_mode_transform_and_adaptive_sync_are_rejected() {
            for plan in [
                Plan {
                    mode: Some((800, 600, 60_000)),
                    ..enabled()
                },
                Plan {
                    transform: Some(8),
                    ..enabled()
                },
                Plan {
                    adaptive_sync: Some(1),
                    ..enabled()
                },
                Plan {
                    mode: Some((1920, 1080, 60_000)),
                    custom_mode: Some((800, 600, 60_000)),
                    ..enabled()
                },
            ] {
                assert_eq!(
                    validate_plan(1, 1, &[head()], &[(0, plan)]),
                    Err(PlanError::Invalid)
                );
            }
        }

        #[test]
        fn adaptive_sync_enable_requires_a_vrr_capable_head() {
            let capable = Head { vrr_capable: true, ..head() };
            for (head, value, expected) in [
                (head(), 0, Ok(())),
                (head(), 1, Err(PlanError::Invalid)),
                (head(), 2, Err(PlanError::Invalid)),
                (capable, 0, Ok(())),
                (Head { vrr_capable: true, ..self::head() }, 1, Ok(())),
                (Head { vrr_capable: true, ..self::head() }, 2, Err(PlanError::Invalid)),
                (Head { vrr_capable: true, ..self::head() }, u32::MAX, Err(PlanError::Invalid)),
            ] {
                let plan = Plan { adaptive_sync: Some(value), ..enabled() };
                assert_eq!(validate_plan(1, 1, &[head], &[(0, plan)]), expected, "value {value}");
            }
        }

        #[test]
        fn custom_mode_dimensions_and_refresh_are_checked() {
            for mode in [
                (0, 600, 0),
                (-1, 600, 0),
                (800, 0, 0),
                (16385, 600, 0),
                (800, 16385, 0),
                (800, 600, -1),
            ] {
                let plan = Plan {
                    custom_mode: Some(mode),
                    ..enabled()
                };
                assert_eq!(
                    validate_plan(1, 1, &[head()], &[(0, plan)]),
                    Err(PlanError::Invalid)
                );
            }
            for mode in [(800, 600, 0), (16384, 16384, 60_000)] {
                let plan = Plan {
                    custom_mode: Some(mode),
                    ..enabled()
                };
                assert_eq!(validate_plan(1, 1, &[head()], &[(0, plan)]), Ok(()));
            }
        }

        #[test]
        fn secondary_output_can_be_disabled_and_enabled_again() {
            assert_eq!(
                validate_plan(
                    1,
                    1,
                    &[head(), head()],
                    &[(0, enabled()), (1, Plan::default())]
                ),
                Ok(())
            );
            assert_eq!(
                validate_plan(1, 1, &[head(), head()], &[(0, enabled()), (1, enabled())]),
                Ok(())
            );
        }

        #[test]
        fn inherited_geometry_is_checked_after_scale_and_rotation_changes() {
            let current = Head {
                position: (i32::MAX - 2000, 0),
                ..head()
            };
            let plan = Plan {
                scale: Some(0.25),
                ..enabled()
            };
            assert_eq!(
                validate_plan(1, 1, &[current], &[(0, plan)]),
                Err(PlanError::Invalid)
            );

            let current = Head {
                scale: 0.25,
                ..head()
            };
            let plan = Plan {
                position: Some((i32::MAX - 2000, 0)),
                ..enabled()
            };
            assert_eq!(
                validate_plan(1, 1, &[current], &[(0, plan)]),
                Err(PlanError::Invalid)
            );

            let current = Head {
                position: (i32::MAX - 1100, 0),
                ..head()
            };
            let plan = Plan {
                transform: Some(1),
                ..enabled()
            };
            assert_eq!(validate_plan(1, 1, &[current], &[(0, plan)]), Ok(()));
        }
    }
}
