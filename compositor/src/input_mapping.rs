// SPDX-License-Identifier: GPL-3.0-or-later
//! Which output a direct input device (touchscreen, pen tablet, absolute
//! pointer) puts its coordinates on.
//!
//! Order of preference for one device:
//! 1. its `[[input_device]] map_to_output` entry (exact name, then `*`);
//! 2. a built-in touchscreen or pen follows the built-in panel (eDP, LVDS, DSI);
//!    an external touchscreen follows a display that is not the built-in panel;
//! 3. the layout primary (the nearest remaining output if the original is off).
//!
//! The preference is kept by output name and resolved for every sample, so a
//! device falls back while its output is unplugged or turned off and returns
//! to it when the output comes back. Held contacts keep the mapping in effect
//! at contact start, including changes that preserve the logical output size.
//!
//! An entry with an exact device name may also carry the pointer settings of
//! `[input]` that the shell manages (`natural_scroll`, `tap_to_click`,
//! `disable_while_typing`, `left_handed`, `accel_speed`, `accel_profile`).
//! For that device each key the entry sets wins over `[input]`; a key it does
//! not set falls back to `[input]`. The `*` entry cannot carry them: settings
//! for every device belong in `[input]`.

use std::collections::HashMap;

use serde::Deserialize;
use smithay::{
    backend::input::{AbsolutePositionEvent, Device, DeviceCapability, InputBackend},
    output::{Mode, Output},
    utils::{Logical, Point, Rectangle, Transform},
};

use crate::{
    input_config::{AccelProfile, InputDeviceConfig},
    state::State,
};

/// Maximum number of `[[input_device]]` entries, including the wildcard.
pub const MAX_INPUT_DEVICE_RULES: usize = 64;
const MAX_NAME_LEN: usize = 256;

/// One validated `[[input_device]]` entry.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct InputDeviceRule {
    /// libinput device name as reported by `libinput list-devices`, or `*`.
    pub name: String,
    /// Output (connector) name such as `eDP-1`. `None` keeps automatic mapping.
    pub map_to_output: Option<String>,
    /// Pointer settings for exactly this device. A set key overrides `[input]`,
    /// an unset one follows it. Always unset on the `*` entry.
    pub input: InputDeviceConfig,
}

/// A single `[[input_device]]` entry, validated by [`parse_input_device_rules`].
#[derive(Debug, Default, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct RawInputDeviceRule {
    name: String,
    map_to_output: Option<String>,
    natural_scroll: Option<bool>,
    tap_to_click: Option<bool>,
    disable_while_typing: Option<bool>,
    left_handed: Option<bool>,
    accel_speed: Option<f64>,
    accel_profile: Option<String>,
}

fn checked_name(what: &str, value: &str) -> Result<String, String> {
    let trimmed = value.trim();
    if trimmed.is_empty() {
        return Err(format!("input_device {what} must not be empty"));
    }
    if trimmed.len() > MAX_NAME_LEN || trimmed.chars().any(char::is_control) {
        return Err(format!("input_device {what} {value:?} is too long or has control characters"));
    }
    Ok(trimmed.to_owned())
}

pub fn parse_input_device_rules(raw: Vec<RawInputDeviceRule>) -> Result<Vec<InputDeviceRule>, String> {
    if raw.len() > MAX_INPUT_DEVICE_RULES {
        return Err(format!("at most {MAX_INPUT_DEVICE_RULES} [[input_device]] entries are allowed"));
    }
    let mut rules: Vec<InputDeviceRule> = Vec::with_capacity(raw.len());
    for entry in raw {
        let name = checked_name("name", &entry.name)?;
        if rules.iter().any(|rule| rule.name == name) {
            return Err(format!("duplicate [[input_device]] name {name:?}"));
        }
        let map_to_output = entry.map_to_output.as_deref().map(|value| checked_name("map_to_output", value)).transpose()?;
        let accel_profile = entry.accel_profile.as_deref().map(AccelProfile::parse).transpose()
            .map_err(|err| format!("input_device {name:?}: {err}"))?;
        let input = InputDeviceConfig {
            natural_scroll: entry.natural_scroll,
            tap_to_click: entry.tap_to_click,
            disable_while_typing: entry.disable_while_typing,
            left_handed: entry.left_handed,
            accel_speed: entry.accel_speed,
            accel_profile,
            ..InputDeviceConfig::default()
        };
        input.validate().map_err(|err| format!("input_device {name:?}: {err}"))?;
        if name == "*" && !input.is_unset() {
            return Err("input_device \"*\" cannot carry pointer settings: put settings for every device in [input] \
                and name one device exactly to override them".into());
        }
        rules.push(InputDeviceRule { name, map_to_output, input });
    }
    Ok(rules)
}

/// Applies the pointer settings to every connected device again. Called
/// after a reload with `[input]` and the `[[input_device]]` entries.
pub type InputReloader = Box<dyn FnMut(&InputDeviceConfig, &[InputDeviceRule])>;

/// The exact-name entry for a device, or the `*` entry when it has none.
pub fn match_input_device_rule<'a>(rules: &'a [InputDeviceRule], device_name: &str) -> Option<&'a InputDeviceRule> {
    rules.iter().find(|rule| rule.name == device_name)
        .or_else(|| rules.iter().find(|rule| rule.name == "*"))
}

/// The pointer settings one device gets: `[input]`, with each key its exact
/// `[[input_device]]` entry sets taken from that entry. The `*` entry never
/// takes part. A key set in neither place stays unset, which leaves the
/// device as it is.
#[cfg_attr(not(any(feature = "native-session", test)), allow(dead_code))]
pub fn effective_input_config(global: &InputDeviceConfig, rules: &[InputDeviceRule], device_name: &str) -> InputDeviceConfig {
    match rules.iter().find(|rule| rule.name == device_name) {
        Some(rule) => global.overlaid(&rule.input),
        None => global.clone(),
    }
}

/// Whether two lists of entries give some device different pointer settings.
/// Entries without pointer settings do not count.
pub fn input_overrides_differ(old: &[InputDeviceRule], new: &[InputDeviceRule]) -> bool {
    fn overrides<'a>(rules: &'a [InputDeviceRule]) -> Vec<(&'a str, &'a InputDeviceConfig)> {
        rules.iter().filter(|rule| !rule.input.is_unset()).map(|rule| (rule.name.as_str(), &rule.input)).collect()
    }
    overrides(old) != overrides(new)
}

/// Whether an exact `[[input_device]]` entry sets pointer settings for this device.
pub fn has_input_override(rules: &[InputDeviceRule], device_name: &str) -> bool {
    rules.iter().any(|rule| rule.name == device_name && !rule.input.is_unset())
}

/// Could a `[[input_device]]` entry name exactly this device? Not when the
/// name is one the config parser would change or refuse, or is the wildcard.
pub fn is_exact_rule_name(device_name: &str) -> bool {
    device_name != "*" && checked_name("name", device_name).is_ok_and(|name| name == device_name)
}

/// Whether a device is built into the machine, as far as udev can tell.
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq)]
pub enum Integration {
    Internal,
    External,
    #[default]
    Unknown,
}

/// `ID_INTEGRATION` (systemd's udev rules) decides when present. Otherwise the
/// nearest bus between the device and the root does: USB and Bluetooth are
/// plugged in, I2C, SPI, RMI4 and serio are on the board.
pub fn classify_integration(id_integration: Option<&str>, subsystems: &[&str]) -> Integration {
    match id_integration.map(str::trim) {
        Some(value) if value.eq_ignore_ascii_case("internal") => return Integration::Internal,
        Some(value) if value.eq_ignore_ascii_case("external") => return Integration::External,
        _ => {}
    }
    for subsystem in subsystems {
        match *subsystem {
            "usb" | "bluetooth" => return Integration::External,
            "i2c" | "spi" | "rmi4" | "serio" => return Integration::Internal,
            _ => {}
        }
    }
    Integration::Unknown
}

/// Read the integration of a libinput device from udev. Never fails: a device
/// udev cannot describe is `Unknown` and keeps the primary-output mapping.
#[cfg(feature = "native-session")]
pub fn probe_integration(syspath: Option<&std::path::Path>) -> Integration {
    use smithay::reexports::udev;
    let Some(path) = syspath else { return Integration::Unknown; };
    let Ok(device) = udev::Device::from_syspath(path) else { return Integration::Unknown; };
    let id_integration = device.property_value("ID_INTEGRATION")
        .and_then(|value| value.to_str()).map(str::to_owned);
    let mut subsystems = Vec::new();
    let mut current = Some(device);
    // sysfs is a tree, but bound the walk anyway.
    while let Some(device) = current.take() {
        if subsystems.len() >= 64 { break; }
        if let Some(subsystem) = device.subsystem().and_then(|value| value.to_str()) {
            subsystems.push(subsystem.to_owned());
        }
        current = device.parent();
    }
    let subsystems: Vec<&str> = subsystems.iter().map(String::as_str).collect();
    classify_integration(id_integration.as_deref(), &subsystems)
}

#[cfg(not(feature = "native-session"))]
pub fn probe_integration(_syspath: Option<&std::path::Path>) -> Integration {
    // Nested and headless devices have no udev record to read.
    classify_integration(None, &[])
}

/// Is this output the built-in panel of a laptop or tablet?
pub fn is_builtin_panel(output_name: &str) -> bool {
    ["eDP", "LVDS", "DSI"].iter().any(|prefix| {
        output_name.get(..prefix.len()).is_some_and(|head| head.eq_ignore_ascii_case(prefix))
            && matches!(output_name.as_bytes().get(prefix.len()), None | Some(b'-'))
    })
}

/// What the compositor knows about one connected input device.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct DirectDevice {
    pub name: String,
    pub integration: Integration,
    pub touch: bool,
    pub tablet: bool,
}

struct PublishedName(String);

/// One output as the resolver sees it, in layout order.
#[derive(Debug, Clone, Copy)]
pub struct Candidate<'a> {
    /// Published output name, also accepted in configuration.
    pub name: &'a str,
    /// Physical DRM connector, when the backend supplies one.
    pub connector: Option<&'a str>,
    pub enabled: bool,
    pub primary: bool,
}

impl Candidate<'_> {
    fn builtin(&self) -> bool {
        is_builtin_panel(self.connector.unwrap_or(self.name))
    }
}

// A strictly better match replaces the first enabled output at the previous
// priority. Published names must beat even an earlier connector alias.
#[derive(Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
enum Preference {
    First,
    Primary,
    Device,
    ExternalPrimary,
    Connector,
    Name,
}

fn select_output<'a, T, U>(
    device: Option<&DirectDevice>,
    rule: Option<&InputDeviceRule>,
    outputs: impl Iterator<Item = (Candidate<'a>, T)>,
    mut mapped: impl FnMut(T) -> Option<U>,
) -> Option<U> {
    use Preference::*;
    let target = rule.and_then(|rule| rule.map_to_output.as_deref());
    let internal = device.is_some_and(|d| d.integration == Integration::Internal && (d.touch || d.tablet));
    let external = device.is_some_and(|d| d.integration == Integration::External && d.touch);
    let best_possible = if target.is_some() { Name } else if internal { Device }
        else if external { ExternalPrimary } else { Primary };

    let mut best = None;
    let mut result = None;
    for (candidate, output) in outputs {
        if !candidate.enabled { continue; }
        let preference = if target == Some(candidate.name) {
            Name
        } else if target.is_some() && candidate.connector == target {
            Connector
        } else if internal && candidate.builtin() {
            Device
        } else if external && !candidate.builtin() {
            if candidate.primary { ExternalPrimary } else { Device }
        } else if candidate.primary {
            Primary
        } else {
            First
        };
        if best >= Some(preference) { continue; }
        // Only ask Smithay for geometry if this output could win.
        if let Some(value) = mapped(output) {
            best = Some(preference);
            result = Some(value);
            if preference == best_possible { break; }
        }
    }
    result
}

/// Connected devices and the mapping of each active physical touch sequence.
#[derive(Debug, Default)]
pub(crate) struct DirectInputDevices {
    devices: HashMap<String, DirectDevice>,
    pub(crate) touch_mappings: HashMap<String, DirectMapping>,
}

/// Output identity distinguishes a replacement with the same connector name.
/// The Output itself is mutable, so snapshot the coordinate system separately.
#[derive(Debug, Clone, PartialEq)]
pub(crate) struct DirectMapping {
    output: Output,
    mode: Option<Mode>,
    scale: (i32, f64),
    transform: Transform,
    pub bounds: Rectangle<i32, Logical>,
}

impl DirectMapping {
    pub(crate) fn available(&self) -> bool {
        self.bounds.size.w > 0 && self.bounds.size.h > 0
    }

    /// Where the event lands on the output as the user sees it. Under the
    /// magnifier this is screen space; see `State::screen_to_scene`.
    pub(crate) fn location<B: InputBackend, E: AbsolutePositionEvent<B>>(&self, event: &E) -> Point<f64, Logical> {
        let size = self.transform.invert().transform_size(self.bounds.size);
        let local = self.transform.transform_point_in(event.position_transformed(size), &size.to_f64());
        // A rotation or flip can map zero to width or height. Outputs are
        // half-open, and Smithay rounds points for explicit input regions.
        // Stop at the last Wayland 24.8 value that rounds to the final pixel.
        // Keep non-finite and off-panel samples invalid for gesture handling.
        let endpoint = |value: f64, extent: i32| {
            let end = f64::from(extent);
            if extent > 0 && (0.0..=end).contains(&value) {
                value.min(end - (0.5 + 1.0 / 256.0))
            } else {
                value
            }
        };
        let x = endpoint(local.x, self.bounds.size.w);
        let y = endpoint(local.y, self.bounds.size.h);
        Point::from((x, y)) + self.bounds.loc.to_f64()
    }

    pub(crate) fn output(&self) -> &Output {
        &self.output
    }
}

impl State {
    pub(crate) fn register_input_device<D: Device>(&mut self, device: &D) {
        let id = device.id();
        let info = DirectDevice {
            name: device.name(),
            integration: probe_integration(device.syspath().as_deref()),
            touch: device.has_capability(DeviceCapability::Touch),
            tablet: device.has_capability(DeviceCapability::TabletTool),
        };
        self.insert_input_device(id, info);
    }

    /// A device may already have delivered events before registration.
    pub(crate) fn insert_input_device(&mut self, id: String, info: DirectDevice) {
        let direct = info.touch || info.tablet;
        let (name, integration) = (info.name.clone(), info.integration);
        self.direct_input.devices.insert(id.clone(), info);
        if direct {
            self.revalidate_direct_input();
            tracing::info!(device = %id, %name, ?integration, output = %self.direct_input_output(&id).name(),
                "direct input device mapped");
        }
    }

    pub(crate) fn forget_input_device(&mut self, id: &str) {
        self.direct_input.devices.remove(id);
        self.direct_input.touch_mappings.remove(id);
    }

    /// The output a device's absolute coordinates belong to right now.
    pub(crate) fn direct_input_output(&self, device_id: &str) -> Output {
        if self.extra_outputs.is_empty() { return self.output.clone(); }
        self.direct_output_bounds(device_id).0
    }

    fn direct_output_bounds(&self, device_id: &str) -> (Output, Rectangle<i32, Logical>) {
        let backend = self.output_backend(&self.output);
        let bounds = self.space.output_geometry(&self.output);
        if self.extra_outputs.is_empty() {
            // A parked last output retains its layout but cannot accept input.
            let bounds = bounds.filter(|_| !backend.is_some_and(|b| b.parked()));
            return (self.output.clone(), bounds.unwrap_or_default());
        }

        let device = self.direct_input.devices.get(device_id);
        let rule = device.and_then(|device| match_input_device_rule(&self.config.input_devices, &device.name));
        let fallback = bounds.is_none().then(|| self.layout_primary());
        let primary = fallback.as_ref().unwrap_or(&self.output);
        let outputs = std::iter::once((&self.output, backend))
            .chain(self.extra_outputs.iter().map(|extra| (&extra.output, Some(&extra.backend))))
            .map(|(output, backend)| {
                // Only the published name is immutable for this Output's lifetime.
                let name = output.user_data().get_or_insert_threadsafe(|| PublishedName(output.name()));
                let candidate = Candidate {
                    name: &name.0,
                    #[cfg(feature = "native-session")]
                    connector: backend.and_then(|b| b.connector_name()),
                    #[cfg(not(feature = "native-session"))]
                    connector: None,
                    enabled: !backend.is_some_and(|b| b.parked()),
                    primary: output == primary,
                };
                (candidate, output)
            });
        select_output(device, rule, outputs, |output| {
            let geometry = if output == &self.output { bounds } else { self.space.output_geometry(output) };
            geometry.map(|rect| (output, rect))
        }).map(|(output, rect)| (output.clone(), rect))
            .unwrap_or_else(|| (primary.clone(), Rectangle::default()))
    }

    pub(crate) fn direct_mapping(&self, device_id: &str) -> DirectMapping {
        let (output, bounds) = self.direct_output_bounds(device_id);
        let scale = output.current_scale();
        DirectMapping {
            mode: output.current_mode(),
            scale: (scale.integer_scale(), scale.fractional_scale()),
            transform: output.current_transform(),
            bounds,
            output,
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn resolve_output(device: Option<&DirectDevice>, rule: Option<&InputDeviceRule>, outputs: &[Candidate<'_>]) -> Option<usize> {
        select_output(device, rule, outputs.iter().copied().enumerate().map(|(i, output)| (output, i)), Some)
    }

    // Frozen resolver and snapshot path from 1781e5c0 for differential tests and timing.
    /// Index of the output a device maps to. `None` only when no output is enabled.
    fn reference_output(device: Option<&DirectDevice>, rule: Option<&InputDeviceRule>, outputs: &[Candidate<'_>]) -> Option<usize> {
        fn find(outputs: &[Candidate<'_>], accept: impl Fn(&Candidate<'_>) -> bool) -> Option<usize> {
            outputs.iter().position(|output| output.enabled && accept(output))
        }
        if let Some(target) = rule.and_then(|rule| rule.map_to_output.as_deref()) {
            if let Some(index) = find(outputs, |output| output.name == target)
                .or_else(|| find(outputs, |output| output.connector == Some(target))) {
                return Some(index);
            }
        }
        if let Some(device) = device.filter(|device| device.touch || device.tablet) {
            match device.integration {
                Integration::Internal => {
                    if let Some(index) = find(outputs, |output| output.builtin()) { return Some(index); }
                }
                // A plugged-in touchscreen is a monitor of its own. A pen tablet
                // without a screen has no such display, so it keeps the primary.
                Integration::External if device.touch => {
                    if let Some(index) = find(outputs, |output| output.primary && !output.builtin())
                        .or_else(|| find(outputs, |output| !output.builtin())) {
                        return Some(index);
                    }
                }
                _ => {}
            }
        }
        find(outputs, |output| output.primary).or_else(|| find(outputs, |_| true))
    }

    impl State {
        /// The output a device's absolute coordinates belong to right now.
        fn reference_direct_output(&self, device_id: &str) -> Output {
            let device = self.direct_input.devices.get(device_id);
            let rule = device.and_then(|device| match_input_device_rule(&self.config.input_devices, &device.name));
            let primary = self.layout_primary();
            let names: Vec<String> = self.outputs().map(Output::name).collect();
            let candidates: Vec<Candidate<'_>> = self.outputs().zip(&names).map(|(output, name)| Candidate {
                name,
                #[cfg(feature = "native-session")]
                connector: self.output_backend(output).and_then(|backend| backend.connector_name()),
                #[cfg(not(feature = "native-session"))]
                connector: None,
                enabled: self.space.output_geometry(output).is_some()
                    && !self.output_backend(output).is_some_and(|backend| backend.parked()),
                primary: output == &primary,
            }).collect();
            reference_output(device, rule, &candidates)
                .and_then(|index| self.outputs().nth(index)).cloned()
                .unwrap_or(primary)
        }

        fn reference_mapping(&self, device_id: &str) -> DirectMapping {
            let output = self.reference_direct_output(device_id);
            // The last unplugged primary can stay in the layout while parked.
            let bounds = self.space.output_geometry(&output)
                .filter(|_| !self.output_backend(&output).is_some_and(|backend| backend.parked()))
                .unwrap_or_default();
            let scale = output.current_scale();
            DirectMapping {
                mode: output.current_mode(),
                scale: (scale.integer_scale(), scale.fractional_scale()),
                transform: output.current_transform(),
                bounds,
                output,
            }
        }
    }

    #[test]
    fn published_names_beat_earlier_connector_aliases_and_ties_keep_layout_order() {
        let mut list = [
            Candidate { name: "NATIVE-1", connector: Some("eDP-1"), enabled: true, primary: false },
            Candidate { name: "eDP-1", connector: Some("DP-2"), enabled: true, primary: true },
            Candidate { name: "DSI-1", connector: None, enabled: true, primary: false },
        ];
        let devices = [
            device(Integration::Internal, true, false),
            device(Integration::Internal, false, true),
            device(Integration::External, true, true),
            device(Integration::External, false, true),
            device(Integration::Unknown, true, false),
        ];
        for mask in 0..8 {
            for (index, output) in list.iter_mut().enumerate() {
                output.enabled = mask & (1 << index) != 0;
            }
            for dev in &devices {
                for target in [None, Some("eDP-1"), Some("DP-2"), Some("missing")] {
                    let mapped = rule("dev", target);
                    assert_eq!(
                        resolve_output(Some(dev), Some(&mapped), &list),
                        reference_output(Some(dev), Some(&mapped), &list),
                        "{dev:?} target={target:?} mask={mask}"
                    );
                }
            }
        }
    }

    #[test]
    fn mapping_matches_reference_across_layout_changes() {
        let mut server = crate::test_support::TestServer::new();
        let state = &mut server.state;
        let extras = crate::backend::headless::virtual_outputs(&state.output, &[((640, 480), 60_000); 2]).unwrap();
        let second = extras[0].output.clone();
        let third = extras[1].output.clone();
        state.insert_input_device("touch".into(), device(Integration::Internal, true, false));
        state.insert_input_device("pen".into(), device(Integration::External, false, true));
        state.config.input_devices = vec![rule("*", Some(&third.name()))];
        for id in ["touch", "pen", "unknown"] {
            assert_eq!(state.direct_mapping(id), state.reference_mapping(id));
        }
        state.space.unmap_output(&state.output);
        assert!(!state.direct_mapping("touch").available());
        assert_eq!(state.direct_mapping("touch"), state.reference_mapping("touch"));
        state.space.map_output(&state.output, (0, 0));
        state.add_extra_outputs(extras);
        second.change_current_state(None, Some(Transform::_90), Some(smithay::output::Scale::Fractional(1.5)), None);
        let outputs = [state.output.clone(), second.clone(), third];
        for mask in 0..8 {
            for (index, output) in outputs.iter().enumerate() {
                if mask & (1 << index) == 0 {
                    state.space.unmap_output(output);
                } else {
                    state.space.map_output(output, output.current_location());
                }
            }
            for rules in [
                vec![],
                vec![rule("*", Some(&outputs[2].name()))],
                vec![rule("*", Some(&outputs[2].name())), rule("dev", Some(&second.name()))],
                vec![rule("dev", Some("absent"))],
            ] {
                state.config.input_devices = rules;
                for id in ["touch", "pen", "unknown"] {
                    assert_eq!(state.direct_mapping(id), state.reference_mapping(id), "{id} mask={mask}");
                }
            }
        }
    }

    #[test]
    #[ignore = "release comparison of 1781e5c0 and current input mapping"]
    fn benchmark_direct_mapping() {
        use std::{hint::black_box, time::Instant};
        const SAMPLES: usize = 100_000;
        fn measure(state: &State, id: &str, map: fn(&State, &str) -> DirectMapping) -> f64 {
            let start = Instant::now();
            for _ in 0..SAMPLES {
                black_box(map(black_box(state), black_box(id)));
            }
            start.elapsed().as_secs_f64() * 1e9 / SAMPLES as f64
        }

        for count in [1, 2, 4] {
            let mut server = crate::test_support::TestServer::new();
            let state = &mut server.state;
            let specs = vec![((640, 480), 60_000); count - 1];
            state.add_extra_outputs(crate::backend::headless::virtual_outputs(&state.output, &specs).unwrap());
            state.insert_input_device("touch".into(), device(Integration::Internal, true, false));
            state.insert_input_device("pen".into(), device(Integration::Internal, false, true));
            for id in ["absolute", "touch", "pen"] {
                if id == "pen" {
                    let last = state.outputs().last().unwrap().name();
                    state.config.input_devices = vec![rule("dev", Some(&last))];
                }
                assert_eq!(state.direct_mapping(id), state.reference_mapping(id));
                let mut old = [0.0; 5];
                let mut new = [0.0; 5];
                for i in 0..old.len() {
                    if i % 2 == 0 {
                        old[i] = measure(state, id, State::reference_mapping);
                        new[i] = measure(state, id, State::direct_mapping);
                    } else {
                        new[i] = measure(state, id, State::direct_mapping);
                        old[i] = measure(state, id, State::reference_mapping);
                    }
                }
                old.sort_by(f64::total_cmp);
                new.sort_by(f64::total_cmp);
                eprintln!("{count} outputs {id}: {:.1} -> {:.1} ns/sample ({:.2}x)", old[2], new[2], old[2] / new[2]);
            }
        }
    }

    fn rule(name: &str, output: Option<&str>) -> InputDeviceRule {
        InputDeviceRule { name: name.into(), map_to_output: output.map(Into::into), input: InputDeviceConfig::default() }
    }

    fn device(integration: Integration, touch: bool, tablet: bool) -> DirectDevice {
        DirectDevice { name: "dev".into(), integration, touch, tablet }
    }

    fn outputs<'a>(list: &'a [(&'a str, bool)]) -> Vec<Candidate<'a>> {
        list.iter().enumerate().map(|(index, (name, enabled))| Candidate { name, connector: None, enabled: *enabled, primary: index == 0 }).collect()
    }

    #[test]
    fn builtin_panel_names() {
        for name in ["eDP-1", "edp-2", "LVDS-1", "DSI-1", "eDP"] {
            assert!(is_builtin_panel(name), "{name}");
        }
        for name in ["DP-1", "HDMI-A-1", "eDPX-1", "VKMS-1", "HEADLESS-1", "", "DS"] {
            assert!(!is_builtin_panel(name), "{name}");
        }
    }

    #[test]
    fn integration_prefers_udev_property_then_nearest_bus() {
        assert_eq!(classify_integration(Some("internal"), &["usb"]), Integration::Internal);
        assert_eq!(classify_integration(Some(" External "), &["i2c"]), Integration::External);
        assert_eq!(classify_integration(None, &["input", "input", "hid", "i2c", "pci"]), Integration::Internal);
        assert_eq!(classify_integration(None, &["input", "input", "hid", "usb", "usb", "pci"]), Integration::External);
        assert_eq!(classify_integration(None, &["input", "hid", "bluetooth"]), Integration::External);
        assert_eq!(classify_integration(Some("bogus"), &["input", "pci"]), Integration::Unknown);
        assert_eq!(classify_integration(None, &[]), Integration::Unknown);
    }

    #[test]
    fn builtin_touch_and_pen_follow_the_internal_panel() {
        let list = outputs(&[("DP-1", true), ("eDP-1", true)]);
        for (touch, tablet) in [(true, false), (false, true), (true, true)] {
            let dev = device(Integration::Internal, touch, tablet);
            assert_eq!(resolve_output(Some(&dev), None, &list), Some(1));
        }
        // Not a direct device, or not built in: primary output as before.
        assert_eq!(resolve_output(Some(&device(Integration::Internal, false, false)), None, &list), Some(0));
        assert_eq!(resolve_output(Some(&device(Integration::Unknown, true, false)), None, &list), Some(0));
        assert_eq!(resolve_output(None, None, &list), Some(0));
    }

    #[test]
    fn external_touchscreen_avoids_the_builtin_panel_but_external_pen_keeps_primary() {
        let list = outputs(&[("eDP-1", true), ("HDMI-A-1", true)]);
        assert_eq!(resolve_output(Some(&device(Integration::External, true, false)), None, &list), Some(1));
        assert_eq!(resolve_output(Some(&device(Integration::External, false, true)), None, &list), Some(0));
        let only_panel = outputs(&[("eDP-1", true)]);
        assert_eq!(resolve_output(Some(&device(Integration::External, true, false)), None, &only_panel), Some(0));
    }

    #[test]
    fn usb_touch_avoids_an_aliased_internal_panel_unless_either_name_is_configured() {
        let usb_touch = device(Integration::External, true, false);
        let mut list = [
            Candidate { name: "NATIVE-1", connector: Some("eDP-1"), enabled: true, primary: true },
            Candidate { name: "HDMI-A-1", connector: Some("HDMI-A-1"), enabled: true, primary: false },
        ];
        assert_eq!(resolve_output(Some(&usb_touch), None, &list), Some(1));
        for name in ["eDP-1", "NATIVE-1"] {
            let mapped = rule("dev", Some(name));
            assert_eq!(resolve_output(Some(&usb_touch), Some(&mapped), &list), Some(0), "{name}");
        }
        list[0].enabled = false;
        let mapped = rule("dev", Some("eDP-1"));
        assert_eq!(resolve_output(Some(&usb_touch), Some(&mapped), &list), Some(1));
    }

    #[test]
    fn explicit_mapping_wins_falls_back_while_gone_and_returns() {
        let dev = device(Integration::Internal, true, false);
        let mapped = rule("dev", Some("HDMI-A-1"));
        let all = outputs(&[("eDP-1", true), ("HDMI-A-1", true)]);
        assert_eq!(resolve_output(Some(&dev), Some(&mapped), &all), Some(1));
        // Turned off: the built-in touchscreen falls back to its own panel.
        let off = outputs(&[("eDP-1", true), ("HDMI-A-1", false)]);
        assert_eq!(resolve_output(Some(&dev), Some(&mapped), &off), Some(0));
        // Unplugged: same fallback.
        let unplugged = outputs(&[("eDP-1", true)]);
        assert_eq!(resolve_output(Some(&dev), Some(&mapped), &unplugged), Some(0));
        // Back again: the mapping returns with no state kept anywhere.
        assert_eq!(resolve_output(Some(&dev), Some(&mapped), &all), Some(1));
    }

    #[test]
    fn panel_off_remaps_to_a_remaining_output() {
        let dev = device(Integration::Internal, true, true);
        assert_eq!(resolve_output(Some(&dev), None, &outputs(&[("eDP-1", false), ("DP-1", true), ("DP-2", true)])), Some(1));
        assert_eq!(resolve_output(Some(&dev), None, &outputs(&[("eDP-1", false), ("DP-1", false)])), None);
    }

    #[test]
    fn pen_follows_the_nearest_layout_primary_after_unplug_and_back_on_replug() {
        let mut server = crate::test_support::TestServer::new();
        let state = &mut server.state;
        let primary = state.output.clone();
        let extras = crate::backend::headless::virtual_outputs(&primary, &[((640, 480), 60_000); 2])
            .expect("two extra outputs");
        // The first extra is farther away than the second one at x = 1440.
        extras[0].output.change_current_state(None, None, None, Some((2400, 0).into()));
        let nearest = extras[1].output.clone();
        state.add_extra_outputs(extras);
        state.insert_input_device("pen".into(), device(Integration::External, false, true));

        assert_eq!(state.direct_input_output("pen"), primary);
        state.primary_display_lost();
        assert_eq!(state.direct_input_output("pen"), nearest);
        state.primary_display_returned();
        assert_eq!(state.direct_input_output("pen"), primary);
    }

    #[test]
    fn configured_samples_reuse_the_published_name_but_refresh_the_mapping() {
        let mut server = crate::test_support::TestServer::new();
        let state = &mut server.state;
        let extras = crate::backend::headless::virtual_outputs(&state.output, &[((640, 480), 60_000)]).unwrap();
        let target = extras[0].output.clone();
        state.add_extra_outputs(extras);
        state.config.input_devices = vec![rule("dev", Some(&target.name()))];
        state.insert_input_device("pen".into(), device(Integration::Internal, false, true));
        assert_eq!(state.direct_mapping("pen").output, target);
        let cached = || target.user_data().get::<PublishedName>().map(|name| name.0.as_str());
        assert_eq!(cached(), Some(target.name().as_str()));
        let name = cached().unwrap();
        state.space.unmap_output(&target);
        assert_eq!(state.direct_mapping("pen").output, state.output);
        state.space.map_output(&target, (-640, 80));
        let restored = state.direct_mapping("pen");
        assert_eq!(restored.output, target);
        assert_eq!(restored.bounds.loc, (-640, 80).into());
        assert!(std::ptr::eq(name, cached().unwrap()));
    }

    #[test]
    fn rules_match_exact_name_before_wildcard() {
        let rules = vec![rule("*", Some("DP-1")), rule("Wacom Pen", Some("eDP-1"))];
        assert_eq!(match_input_device_rule(&rules, "Wacom Pen").and_then(|r| r.map_to_output.as_deref()), Some("eDP-1"));
        assert_eq!(match_input_device_rule(&rules, "Other").and_then(|r| r.map_to_output.as_deref()), Some("DP-1"));
        assert!(match_input_device_rule(&rules[1..], "Other").is_none());
    }

    #[test]
    fn parse_validates_entries() {
        let raw = |name: &str, output: Option<&str>| RawInputDeviceRule {
            name: name.into(), map_to_output: output.map(Into::into), ..Default::default()
        };
        let parsed = parse_input_device_rules(vec![raw(" ELAN Touch ", Some(" eDP-1 ")), raw("*", None)]).unwrap();
        assert_eq!(parsed, vec![rule("ELAN Touch", Some("eDP-1")), rule("*", None)]);
        assert!(parse_input_device_rules(vec![raw("", Some("eDP-1"))]).is_err());
        assert!(parse_input_device_rules(vec![raw("a", Some("  "))]).is_err());
        assert!(parse_input_device_rules(vec![raw("a", None), raw("a", Some("DP-1"))]).is_err());
        assert!(parse_input_device_rules(vec![raw("a\nb", None)]).is_err());
        assert!(parse_input_device_rules((0..=MAX_INPUT_DEVICE_RULES).map(|i| raw(&format!("d{i}"), None)).collect()).is_err());
    }

    #[test]
    fn config_reads_input_device_entries() {
        let config = crate::config::parse("[[input_device]]\nname = \"ELAN Touch\"\nmap_to_output = \"eDP-1\"\n").unwrap();
        assert_eq!(config.input_devices, vec![rule("ELAN Touch", Some("eDP-1"))]);
        assert!(crate::config::parse("").unwrap().input_devices.is_empty());
        assert!(crate::config::parse("[[input_device]]\nname = \"x\"\nbogus = 1\n").is_err());
        assert!(crate::config::parse("[[input_device]]\nmap_to_output = \"eDP-1\"\n").is_err());
    }

    const POINTER_ENTRIES: &str = r#"
        [input]
        natural_scroll = true
        tap_to_click = true
        accel_speed = 0.25

        [[input_device]]
        name = "Logitech USB Optical Mouse"
        natural_scroll = false
        left_handed = true
        accel_speed = -0.5
        accel_profile = "Flat"

        [[input_device]]
        name = "ELAN Touchpad"
        map_to_output = "eDP-1"
        tap_to_click = false
        disable_while_typing = true

        [[input_device]]
        name = "Wacom Pen"
        map_to_output = "DP-1"

        [[input_device]]
        name = "*"
        map_to_output = "eDP-1"
    "#;

    #[test]
    fn exact_entries_read_the_pointer_settings() {
        let config = crate::config::parse(POINTER_ENTRIES).unwrap();
        let rules = &config.input_devices;
        assert_eq!(rules.len(), 4);
        assert_eq!(rules[0].map_to_output, None);
        assert_eq!(rules[0].input, InputDeviceConfig {
            natural_scroll: Some(false),
            left_handed: Some(true),
            accel_speed: Some(-0.5),
            accel_profile: Some(AccelProfile::Flat),
            ..Default::default()
        });
        assert_eq!(rules[1].map_to_output.as_deref(), Some("eDP-1"));
        assert_eq!(rules[1].input, InputDeviceConfig {
            tap_to_click: Some(false),
            disable_while_typing: Some(true),
            ..Default::default()
        });
        // An entry without the new keys is exactly what it was before them.
        assert_eq!(rules[2], rule("Wacom Pen", Some("DP-1")));
        assert_eq!(rules[3], rule("*", Some("eDP-1")));
        assert!(has_input_override(rules, "Logitech USB Optical Mouse"));
        assert!(has_input_override(rules, "ELAN Touchpad"));
        assert!(!has_input_override(rules, "Wacom Pen"));
        assert!(!has_input_override(rules, "*"));
        assert!(!has_input_override(rules, "Unlisted Mouse"));
        // Output mapping is unchanged by the pointer keys next to it.
        assert_eq!(match_input_device_rule(rules, "ELAN Touchpad").and_then(|r| r.map_to_output.as_deref()), Some("eDP-1"));
        assert_eq!(match_input_device_rule(rules, "Logitech USB Optical Mouse").and_then(|r| r.map_to_output.as_deref()), None);

        // A whole number is a speed too, as in [input].
        let whole = crate::config::parse("[[input_device]]\nname = \"m\"\naccel_speed = 1\n").unwrap();
        assert_eq!(whole.input_devices[0].input.accel_speed, Some(1.0));
    }

    #[test]
    fn pointer_settings_on_an_entry_are_validated_like_the_input_table() {
        let entry = |body: &str| crate::config::parse(&format!("[[input_device]]\nname = \"m\"\n{body}\n"));
        for bad in [
            "accel_speed = 1.5",
            "accel_speed = -1.01",
            "accel_speed = nan",
            "accel_speed = inf",
            "accel_speed = \"fast\"",
            "accel_profile = \"custom\"",
            "accel_profile = \"\"",
            "accel_profile = 1",
            "natural_scroll = \"yes\"",
            "tap_to_click = 1",
            "left_handed = \"true\"",
            "disable_while_typing = 0",
            // Only the six keys the shell manages; the rest stay in [input].
            "tap_and_drag = true",
            "scroll_method = \"edge\"",
            "click_method = \"clickfinger\"",
            "middle_emulation = true",
            "tap_button_map = \"lrm\"",
        ] {
            assert!(entry(bad).is_err(), "{bad}");
        }
        for good in ["accel_speed = -1.0", "accel_speed = 1.0", "accel_speed = 0", "accel_profile = \" adaptive \"", "natural_scroll = false"] {
            assert!(entry(good).is_ok(), "{good}");
        }
        let error = entry("accel_speed = 2.0").unwrap_err().to_string();
        assert!(error.contains("\"m\"") && error.contains("accel_speed"), "{error}");
        let error = entry("accel_profile = \"custom\"").unwrap_err().to_string();
        assert!(error.contains("\"m\"") && error.contains("accel_profile"), "{error}");
    }

    #[test]
    fn the_wildcard_entry_cannot_carry_pointer_settings() {
        for key in [
            "natural_scroll = true",
            "tap_to_click = false",
            "disable_while_typing = true",
            "left_handed = false",
            "accel_speed = 0.0",
            "accel_profile = \"flat\"",
        ] {
            let text = format!("[[input_device]]\nname = \"*\"\nmap_to_output = \"eDP-1\"\n{key}\n");
            let error = crate::config::parse(&text).unwrap_err().to_string();
            assert!(error.contains("\"*\"") && error.contains("[input]"), "{key}: {error}");
        }
        // Padding around the star is still the star.
        assert!(crate::config::parse("[[input_device]]\nname = \" * \"\nleft_handed = true\n").is_err());
        assert!(crate::config::parse("[[input_device]]\nname = \"*\"\nmap_to_output = \"eDP-1\"\n").is_ok());
        assert!(crate::config::parse("[[input_device]]\nname = \"*\"\n").is_ok());
    }

    #[test]
    fn duplicate_names_are_refused_with_pointer_settings_too() {
        let raw = |name: &str, natural_scroll: Option<bool>| RawInputDeviceRule {
            name: name.into(), natural_scroll, ..Default::default()
        };
        let error = parse_input_device_rules(vec![raw("Mouse", Some(true)), raw(" Mouse ", Some(false))]).unwrap_err();
        assert!(error.contains("duplicate") && error.contains("Mouse"), "{error}");
        assert!(parse_input_device_rules(vec![raw("Mouse", None), raw("Mouse", Some(false))]).is_err());
        assert!(crate::config::parse(concat!(
            "[[input_device]]\nname = \"Mouse\"\nmap_to_output = \"DP-1\"\n",
            "[[input_device]]\nname = \"Mouse\"\nnatural_scroll = false\n",
        )).is_err());
        let parsed = parse_input_device_rules(vec![raw("Mouse", Some(true)), raw("Mouse 2", None)]).unwrap();
        assert_eq!(parsed[0].input.natural_scroll, Some(true));
        assert!(parsed[1].input.is_unset());
    }

    #[test]
    fn effective_settings_overlay_the_exact_entry_on_the_input_table() {
        let config = crate::config::parse(POINTER_ENTRIES).unwrap();
        let effective = |name: &str| effective_input_config(&config.input, &config.input_devices, name);
        assert_eq!(effective("Logitech USB Optical Mouse"), InputDeviceConfig {
            natural_scroll: Some(false),
            tap_to_click: Some(true),
            left_handed: Some(true),
            accel_speed: Some(-0.5),
            accel_profile: Some(AccelProfile::Flat),
            ..Default::default()
        });
        assert_eq!(effective("ELAN Touchpad"), InputDeviceConfig {
            natural_scroll: Some(true),
            tap_to_click: Some(false),
            disable_while_typing: Some(true),
            accel_speed: Some(0.25),
            ..Default::default()
        });
        // No entry, an entry without pointer keys and the wildcard all follow [input].
        assert_eq!(effective("Unlisted Mouse"), config.input);
        assert_eq!(effective("Wacom Pen"), config.input);
        assert_eq!(effective("*"), config.input);
        // The name is matched exactly, as the output mapping matches it.
        assert_eq!(effective("logitech usb optical mouse"), config.input);
        assert_eq!(effective("Logitech USB Optical Mouse "), config.input);

        // Removing the entry makes the device follow [input] again on the next
        // apply. A key [input] does not set is then unset: it is not written.
        let removed = crate::config::parse("[input]\nnatural_scroll = true\n").unwrap();
        let after = effective_input_config(&removed.input, &removed.input_devices, "Logitech USB Optical Mouse");
        assert_eq!(after.natural_scroll, Some(true));
        assert_eq!(after.left_handed, None);
        assert_eq!(after, removed.input);
        // Without [input] an entry alone decides, and nothing else is touched.
        let alone = crate::config::parse("[[input_device]]\nname = \"m\"\nleft_handed = true\n").unwrap();
        assert_eq!(effective_input_config(&alone.input, &alone.input_devices, "m"),
            InputDeviceConfig { left_handed: Some(true), ..Default::default() });
        assert!(effective_input_config(&alone.input, &alone.input_devices, "other").is_unset());
    }

    #[test]
    fn only_pointer_settings_count_as_a_changed_override() {
        let entries = |text: &str| crate::config::parse(text).unwrap().input_devices;
        let plain = entries("[[input_device]]\nname = \"m\"\nmap_to_output = \"DP-1\"\n");
        let scroll = entries("[[input_device]]\nname = \"m\"\nmap_to_output = \"DP-1\"\nnatural_scroll = true\n");
        let moved = entries("[[input_device]]\nname = \"m\"\nmap_to_output = \"DP-2\"\nnatural_scroll = true\n");
        let other = entries("[[input_device]]\nname = \"n\"\nnatural_scroll = true\n");
        let off = entries("[[input_device]]\nname = \"m\"\nnatural_scroll = false\n");
        assert!(!input_overrides_differ(&[], &[]));
        assert!(!input_overrides_differ(&[], &plain));
        assert!(!input_overrides_differ(&plain, &[]));
        assert!(!input_overrides_differ(&scroll, &scroll));
        assert!(!input_overrides_differ(&scroll, &moved));
        assert!(input_overrides_differ(&plain, &scroll));
        assert!(input_overrides_differ(&scroll, &plain));
        assert!(input_overrides_differ(&scroll, &[]));
        assert!(input_overrides_differ(&scroll, &other));
        assert!(input_overrides_differ(&scroll, &off));
    }

    #[test]
    fn only_names_an_entry_can_spell_are_exact_rule_names() {
        for name in ["ELAN0001:00 04F3:3140 Touchpad", "마우스", "a\"b\\c", "x"] {
            assert!(is_exact_rule_name(name), "{name:?}");
        }
        let long = "n".repeat(MAX_NAME_LEN + 1);
        for name in ["", " ", "*", " padded", "padded ", "tab\tinside", "line\nbreak", long.as_str()] {
            assert!(!is_exact_rule_name(name), "{name:?}");
        }
        assert!(is_exact_rule_name(&"n".repeat(MAX_NAME_LEN)));
    }
}
