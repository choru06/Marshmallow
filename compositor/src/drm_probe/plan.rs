// SPDX-License-Identifier: GPL-3.0-or-later
//! Mode selection and connector/CRTC matching without KMS I/O.

/// Maximum-cardinality matching between connectors and distinct CRTCs.
/// An augmenting path can move an earlier flexible connector to another CRTC
/// when a later connector has fewer options. Never assign a CRTC twice.
/// Candidate indices must refer to the same resource snapshot.
pub(super) fn assign_crtcs(candidates: &[Vec<usize>], crtc_count: usize) -> Vec<Option<usize>> {
    fn augment(
        connector: usize,
        candidates: &[Vec<usize>],
        owners: &mut [Option<usize>],
        seen: &mut [bool],
    ) -> bool {
        for &crtc in &candidates[connector] {
            if crtc >= owners.len() || seen[crtc] {
                continue;
            }
            seen[crtc] = true;
            if owners[crtc].is_none()
                || owners[crtc].is_some_and(|other| augment(other, candidates, owners, seen))
            {
                owners[crtc] = Some(connector);
                return true;
            }
        }
        false
    }

    let mut owners = vec![None; crtc_count];
    for connector in 0..candidates.len() {
        let mut seen = vec![false; crtc_count];
        augment(connector, candidates, &mut owners, &mut seen);
    }
    let mut assigned = vec![None; candidates.len()];
    for (crtc, owner) in owners.into_iter().enumerate() {
        if let Some(connector) = owner {
            assigned[connector] = Some(crtc);
        }
    }
    assigned
}

/// Convert KMS pixel clock (kHz) and complete scan timings to millihertz.
/// Avoid integer vrefresh rounding and reject malformed zero timings before
/// selecting a mode. Interlace and doublescan follow the DRM convention.
pub(super) fn refresh_millihertz(
    clock_khz: u32,
    htotal: u16,
    vtotal: u16,
    interlace: bool,
    doublescan: bool,
    vscan: u16,
) -> Option<u32> {
    let numerator = u64::from(clock_khz) * 1_000_000 * if interlace { 2 } else { 1 };
    let denominator = u64::from(htotal)
        * u64::from(vtotal)
        * if doublescan { 2 } else { 1 }
        * u64::from(vscan.max(1));
    if numerator == 0 || denominator == 0 {
        return None;
    }
    u32::try_from((numerator + denominator / 2) / denominator)
        .ok()
        .filter(|refresh| *refresh > 0)
}

#[derive(Clone, Copy, Debug)]
pub(super) struct ModeCandidate {
    pub(super) width: u16,
    pub(super) height: u16,
    pub(super) refresh: u32,
    pub(super) preferred: bool,
    pub(super) interlace: bool,
}

/// Conservative initial modeset policy: progressive first, EDID preferred
/// mode next, then largest resolution and fastest refresh; ties keep the
/// original kernel order. Explicit user overrides are a separate policy.
pub(super) fn choose_mode(modes: &[ModeCandidate]) -> Option<usize> {
    let mut best = None;
    for (index, mode) in modes.iter().enumerate() {
        if mode.width == 0 || mode.height == 0 || mode.refresh == 0 {
            continue;
        }
        let score = (
            !mode.interlace,
            mode.preferred,
            u32::from(mode.width) * u32::from(mode.height),
            mode.refresh,
        );
        if best
            .as_ref()
            .map_or(true, |(_, previous)| score > *previous)
        {
            best = Some((index, score));
        }
    }
    best.map(|(index, _)| index)
}

/// A display mode as `((width, height), refresh in mHz)`.
#[cfg_attr(not(feature = "native-session"), allow(dead_code))]
pub(crate) type ModeSpec = ((i32, i32), i32);

/// One mode a connected display offers right now.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
#[cfg_attr(not(feature = "native-session"), allow(dead_code))]
pub(crate) struct OfferedMode {
    pub(crate) spec: ModeSpec,
    /// The display's EDID marks this mode as its native one.
    pub(crate) preferred: bool,
}

/// A mode the user asked for in the `[[output]]` config: the size, and the
/// refresh rate in mHz when one was given.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
#[cfg_attr(not(feature = "native-session"), allow(dead_code))]
pub(crate) struct ModeWish {
    pub(crate) size: (i32, i32),
    pub(crate) refresh: Option<i32>,
}

/// What a connector looks like after a hotplug event.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
#[cfg_attr(not(feature = "native-session"), allow(dead_code))]
pub(crate) enum ConnectorStatus {
    /// Nothing is plugged in.
    Disconnected,
    /// Connected and still offering the exact mode the output was lit with.
    Ready,
    /// Connected, but the mode the output was lit with is gone, for example
    /// because the display came back from a replug with other timings.
    ModeMissing,
}

/// Why [`fallback_mode`] picked its mode; logged so a changed resolution or
/// refresh rate after a replug can be traced back.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
#[cfg_attr(not(feature = "native-session"), allow(dead_code))]
pub(crate) enum FallbackReason {
    /// The mode from the user's `[[output]]` entry, at the nearest refresh
    /// rate the display offers when that exact rate is gone.
    Configured,
    /// The same size and refresh rate as before, with new timings.
    SameMode,
    /// The same size as before at the nearest refresh rate offered.
    SameResolution,
    /// The display's own preferred mode.
    Preferred,
    /// No preferred mode: the largest one, fastest first.
    Largest,
}

/// The offered mode of this size whose refresh rate is closest to `refresh`.
/// A tie goes to the faster mode.
#[cfg_attr(not(feature = "native-session"), allow(dead_code))]
fn nearest_refresh(offered: &[OfferedMode], size: (i32, i32), refresh: i32) -> Option<ModeSpec> {
    offered.iter()
        .map(|mode| mode.spec)
        .filter(|&(mode_size, mode_refresh)| mode_size == size && mode_refresh > 0)
        .min_by_key(|&(_, mode_refresh)| {
            ((i64::from(mode_refresh) - i64::from(refresh)).abs(), std::cmp::Reverse(mode_refresh))
        })
}

/// Choose the mode for a display that is connected but no longer offers the
/// mode its output was lit with. In order: the size from the user's config
/// (its refresh rate, or the previous one, as close as offered); the same
/// size as before at the nearest refresh rate; the display's preferred mode;
/// the largest mode. `None` only when the display offers no usable mode, so
/// a connected display is never left dark while it has one.
#[cfg_attr(not(feature = "native-session"), allow(dead_code))]
pub(crate) fn fallback_mode(
    previous: ModeSpec,
    configured: Option<ModeWish>,
    offered: &[OfferedMode],
) -> Option<(ModeSpec, FallbackReason)> {
    let usable: Vec<OfferedMode> = offered.iter().copied()
        .filter(|mode| mode.spec.0 .0 > 0 && mode.spec.0 .1 > 0 && mode.spec.1 > 0)
        .collect();
    if let Some(wish) = configured {
        if let Some(spec) = nearest_refresh(&usable, wish.size, wish.refresh.unwrap_or(previous.1)) {
            return Some((spec, FallbackReason::Configured));
        }
    }
    if let Some(spec) = nearest_refresh(&usable, previous.0, previous.1) {
        let reason = if spec == previous { FallbackReason::SameMode } else { FallbackReason::SameResolution };
        return Some((spec, reason));
    }
    if let Some(mode) = usable.iter().find(|mode| mode.preferred) {
        return Some((mode.spec, FallbackReason::Preferred));
    }
    let mut best: Option<ModeSpec> = None;
    for mode in &usable {
        let ((width, height), refresh) = mode.spec;
        let score = (i64::from(width) * i64::from(height), refresh);
        if best.map_or(true, |((best_width, best_height), best_refresh)| {
            score > (i64::from(best_width) * i64::from(best_height), best_refresh)
        }) {
            best = Some(mode.spec);
        }
    }
    best.map(|spec| (spec, FallbackReason::Largest))
}

/// Effective variable-refresh state. A locked session never keeps VRR active
/// in `Fullscreen` mode; `On` is an explicit user choice and ignores it.
pub(crate) fn effective_vrr(
    mode: crate::output_config::AdaptiveSyncMode,
    vrr_capable: bool,
    fullscreen_active: bool,
    locked: bool,
) -> bool {
    use crate::output_config::AdaptiveSyncMode::{Fullscreen, Off, On};
    vrr_capable
        && match mode {
            Off => false,
            On => true,
            Fullscreen => fullscreen_active && !locked,
        }
}

/// A connector as seen by one hotplug re-probe.
#[cfg_attr(not(feature = "native-session"), allow(dead_code))]
#[derive(Clone, Debug, PartialEq, Eq)]
pub(crate) struct ConnectorSnapshot {
    pub(crate) name: String,
    pub(crate) connected: bool,
    pub(crate) crtc: Option<u32>,
    /// Active mode as width, height and refresh in millihertz.
    pub(crate) mode: Option<(u16, u16, u32)>,
}

#[derive(Debug, Default, PartialEq, Eq)]
#[cfg_attr(not(feature = "native-session"), allow(dead_code))]
pub(crate) struct HotplugDiff {
    pub(crate) added: Vec<String>,
    pub(crate) removed: Vec<String>,
    /// Still connected, but mode or CRTC changed.
    pub(crate) reconfigured: Vec<String>,
    pub(crate) kept: Vec<String>,
    /// CRTCs freed by removed connectors and not claimed by a surviving one.
    pub(crate) reclaimed_crtcs: Vec<u32>,
}

/// Compare two probes. Names are unique per snapshot; the result is sorted
/// so callers and tests are deterministic.
#[cfg_attr(not(feature = "native-session"), allow(dead_code))]
pub(crate) fn diff_connectors(previous: &[ConnectorSnapshot], current: &[ConnectorSnapshot]) -> HotplugDiff {
    let find = |list: &'_ [ConnectorSnapshot], name: &str| -> Option<ConnectorSnapshot> {
        list.iter().find(|connector| connector.name == name && connector.connected).cloned()
    };
    let mut diff = HotplugDiff::default();
    for old in previous.iter().filter(|connector| connector.connected) {
        match find(current, &old.name) {
            None => diff.removed.push(old.name.clone()),
            Some(new) if new.mode != old.mode || new.crtc != old.crtc => diff.reconfigured.push(old.name.clone()),
            Some(_) => diff.kept.push(old.name.clone()),
        }
    }
    for new in current.iter().filter(|connector| connector.connected) {
        if find(previous, &new.name).is_none() {
            diff.added.push(new.name.clone());
        }
    }
    for old in previous.iter().filter(|connector| diff.removed.contains(&connector.name)) {
        if let Some(crtc) = old.crtc {
            let claimed = current.iter().any(|connector| connector.connected && connector.crtc == Some(crtc));
            if !claimed && !diff.reclaimed_crtcs.contains(&crtc) {
                diff.reclaimed_crtcs.push(crtc);
            }
        }
    }
    diff.added.sort();
    diff.removed.sort();
    diff.reconfigured.sort();
    diff.kept.sort();
    diff.reclaimed_crtcs.sort_unstable();
    diff
}

/// An output this session already drives, as seen by one hotplug re-probe.
#[cfg_attr(not(feature = "native-session"), allow(dead_code))]
#[derive(Clone, Debug, PartialEq, Eq)]
pub(crate) struct OwnedConnector {
    pub(crate) name: String,
    /// The primary output owns the device's event queue. It is parked and
    /// unparked elsewhere and never retired or adopted here.
    pub(crate) primary: bool,
    /// Still connected and still offering the mode it was started with.
    pub(crate) ready: bool,
    pub(crate) crtc: Option<u32>,
}

/// What one hotplug re-probe should change, in this order: retire first so
/// a reused CRTC is free again, then adopt.
#[derive(Debug, Default, PartialEq, Eq)]
#[cfg_attr(not(feature = "native-session"), allow(dead_code))]
pub(crate) struct HotplugPlan {
    pub(crate) retire: Vec<String>,
    pub(crate) adopt: Vec<String>,
    pub(crate) reclaimed_crtcs: Vec<u32>,
}

/// Decide which secondary outputs to drop and which connected displays to
/// light up. `connected` is `None` when the device could not be enumerated:
/// lost outputs are still retired, but nothing new is adopted from a probe
/// that failed. A connector that failed to come up stays in `rejected` and
/// is not tried again until it is unplugged, so a GPU without a free CRTC
/// does not retry a full modeset on every udev event.
#[cfg_attr(not(feature = "native-session"), allow(dead_code))]
pub(crate) fn plan_hotplug(
    owned: &[OwnedConnector],
    connected: Option<&[String]>,
    adopt_new: bool,
    rejected: &std::collections::BTreeSet<String>,
) -> HotplugPlan {
    let snapshot = |connector: &OwnedConnector, connected: bool| ConnectorSnapshot {
        name: connector.name.clone(),
        connected,
        crtc: connector.crtc,
        mode: None,
    };
    let secondary = || owned.iter().filter(|connector| !connector.primary);
    let previous: Vec<_> = secondary().map(|connector| snapshot(connector, true)).collect();
    let mut current: Vec<_> = secondary().map(|connector| snapshot(connector, connector.ready)).collect();
    let mut candidates = Vec::new();
    if let Some(connected) = connected {
        for name in connected {
            if !owned.iter().any(|connector| connector.name == *name) && !candidates.contains(name) {
                candidates.push(name.clone());
            }
        }
        current.extend(candidates.iter().map(|name| ConnectorSnapshot {
            name: name.clone(),
            connected: true,
            crtc: None,
            mode: None,
        }));
    }
    let diff = diff_connectors(&previous, &current);
    let mut plan = HotplugPlan { retire: diff.removed, adopt: Vec::new(), reclaimed_crtcs: diff.reclaimed_crtcs };
    if adopt_new {
        if let Some(connected) = connected {
            // A display that is still plugged in but lost its mode is retired
            // and brought back with the mode it offers now.
            let returning = plan.retire.iter().filter(|name| connected.contains(name)).cloned();
            plan.adopt = diff.added.into_iter().chain(returning)
                .filter(|name| !rejected.contains(name))
                .collect();
            plan.adopt.sort();
            plan.adopt.dedup();
        }
    }
    plan
}

/// Connected displays that no output of this session drives, for the log
/// line of a session that does not adopt new displays. The primary display
/// is owned even while it is parked, so a replug never reports it as new.
#[cfg_attr(not(feature = "native-session"), allow(dead_code))]
pub(crate) fn unowned_connected(owned: &[OwnedConnector], connected: &[String]) -> Vec<String> {
    let mut names: Vec<String> = connected.iter()
        .filter(|name| !owned.iter().any(|owned| owned.name == **name))
        .cloned()
        .collect();
    names.sort();
    names.dedup();
    names
}

/// Forget failed adoptions of displays that are no longer plugged in, so
/// plugging one in again gets a fresh attempt.
#[cfg_attr(not(feature = "native-session"), allow(dead_code))]
pub(crate) fn forget_unplugged(rejected: &mut std::collections::BTreeSet<String>, disconnected: impl Fn(&str) -> bool) {
    rejected.retain(|name| !disconnected(name));
}

/// Place a new output directly right of the output that reaches furthest
/// right, top-aligned with it. Each entry is `(x, y, width)` in logical
/// coordinates. An empty layout starts at the origin.
#[cfg_attr(not(feature = "native-session"), allow(dead_code))]
pub(crate) fn next_output_position(layout: &[(i32, i32, i32)]) -> Option<(i32, i32)> {
    let mut best: Option<(i32, i32)> = None;
    for &(x, y, width) in layout {
        let right = x.checked_add(width.max(0))?;
        if best.map_or(true, |(edge, _)| right > edge) {
            best = Some((right, y));
        }
    }
    Some(best.unwrap_or((0, 0)))
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::output_config::AdaptiveSyncMode;

    #[test]
    fn fractional_refresh_is_not_rounded_to_integer_hz() {
        assert_eq!(
            refresh_millihertz(148_500, 2200, 1125, false, false, 1),
            Some(60_000)
        );
        assert_eq!(
            refresh_millihertz(148_352, 2200, 1125, false, false, 1),
            Some(59_940)
        );
        assert_eq!(
            refresh_millihertz(74_250, 2200, 1125, true, false, 1),
            Some(60_000)
        );
        assert_eq!(
            refresh_millihertz(148_500, 2200, 1125, false, true, 2),
            Some(15_000)
        );
        assert_eq!(refresh_millihertz(148_500, 0, 1125, false, false, 1), None);
    }

    #[test]
    fn initial_mode_respects_progressive_preferred_and_stable_ties() {
        let native = ModeCandidate {
            width: 1920,
            height: 1080,
            refresh: 60_000,
            preferred: true,
            interlace: false,
        };
        let high_refresh = ModeCandidate {
            refresh: 144_000,
            preferred: false,
            ..native
        };
        let interlaced = ModeCandidate {
            interlace: true,
            ..native
        };
        let invalid = ModeCandidate { width: 0, ..native };
        assert_eq!(
            choose_mode(&[interlaced, high_refresh, native, native]),
            Some(2)
        );
        assert_eq!(choose_mode(&[invalid, high_refresh]), Some(1));
        assert_eq!(choose_mode(&[invalid]), None);
        assert_eq!(
            choose_mode(&[
                ModeCandidate {
                    preferred: false,
                    ..native
                },
                high_refresh
            ]),
            Some(1)
        );
    }

    #[test]
    fn flexible_connector_yields_to_constrained_connector() {
        assert_eq!(
            assign_crtcs(&[vec![0, 1], vec![0]], 2),
            vec![Some(1), Some(0)]
        );
    }

    #[test]
    fn reassigns_along_multiple_edges() {
        assert_eq!(
            assign_crtcs(&[vec![0, 1], vec![1, 2], vec![0]], 3),
            vec![Some(1), Some(2), Some(0)]
        );
    }

    #[test]
    fn scarce_crtcs_are_never_shared() {
        let assignments = assign_crtcs(&[vec![0], vec![0], vec![0]], 1);
        assert_eq!(assignments.iter().flatten().count(), 1);
    }

    #[test]
    fn empty_and_invalid_candidates_do_not_panic() {
        assert_eq!(
            assign_crtcs(&[vec![], vec![3], vec![0, 0]], 1),
            vec![None, None, Some(0)]
        );
        assert_eq!(assign_crtcs(&[vec![0]], 0), vec![None]);
        assert!(assign_crtcs(&[], 2).is_empty());
    }

    #[test]
    fn vrr_policy_follows_mode_capability_fullscreen_and_lock() {
        use AdaptiveSyncMode::{Fullscreen, Off, On};
        for (mode, capable, fullscreen, locked, expected) in [
            (Off, true, true, false, false),
            (On, true, false, false, true),
            (On, true, false, true, true),
            (On, false, true, false, false),
            (Fullscreen, true, true, false, true),
            (Fullscreen, true, false, false, false),
            (Fullscreen, true, true, true, false),
            (Fullscreen, false, true, false, false),
        ] {
            assert_eq!(effective_vrr(mode, capable, fullscreen, locked), expected,
                "{mode:?} capable={capable} fullscreen={fullscreen} locked={locked}");
        }
    }

    fn connector(name: &str, connected: bool, crtc: Option<u32>, refresh: u32) -> ConnectorSnapshot {
        ConnectorSnapshot { name: name.into(), connected, crtc, mode: connected.then_some((1920, 1080, refresh)) }
    }

    #[test]
    fn hotplug_diff_reports_added_removed_kept_and_reconfigured() {
        let before = [
            connector("DP-1", true, Some(10), 60_000),
            connector("HDMI-A-1", true, Some(11), 60_000),
            connector("DP-2", true, Some(12), 60_000),
            connector("eDP-1", false, None, 0),
        ];
        let after = [
            connector("DP-1", true, Some(10), 60_000),
            connector("HDMI-A-1", true, Some(11), 144_000),
            connector("DP-2", false, None, 0),
            connector("DP-3", true, Some(12), 60_000),
        ];
        let diff = diff_connectors(&before, &after);
        assert_eq!(diff.kept, ["DP-1"]);
        assert_eq!(diff.reconfigured, ["HDMI-A-1"]);
        assert_eq!(diff.removed, ["DP-2"]);
        assert_eq!(diff.added, ["DP-3"]);
        // DP-3 immediately reuses CRTC 12, so nothing is stranded.
        assert!(diff.reclaimed_crtcs.is_empty());
    }

    #[test]
    fn removed_connector_frees_its_crtc_unless_reused() {
        let before = [connector("DP-1", true, Some(10), 60_000), connector("DP-2", true, Some(11), 60_000)];
        let after = [connector("DP-1", true, Some(10), 60_000)];
        assert_eq!(diff_connectors(&before, &after).reclaimed_crtcs, [11]);
        let moved = [connector("DP-1", true, Some(11), 60_000)];
        let diff = diff_connectors(&before, &moved);
        assert_eq!(diff.reconfigured, ["DP-1"]);
        assert_eq!(diff.removed, ["DP-2"]);
        assert!(diff.reclaimed_crtcs.is_empty());
        let gone = diff_connectors(&before, &[]);
        assert_eq!(gone.removed, ["DP-1", "DP-2"]);
        assert_eq!(gone.reclaimed_crtcs, [10, 11]);
    }

    #[test]
    fn identical_probes_and_disconnected_noise_produce_an_empty_diff() {
        let probe = [connector("DP-1", true, Some(10), 60_000), connector("DP-9", false, None, 0)];
        let diff = diff_connectors(&probe, &probe);
        assert_eq!(diff.kept, ["DP-1"]);
        assert!(diff.added.is_empty() && diff.removed.is_empty() && diff.reconfigured.is_empty());
        assert_eq!(diff_connectors(&[], &[]), HotplugDiff::default());
    }

    fn owned(name: &str, primary: bool, ready: bool, crtc: u32) -> OwnedConnector {
        OwnedConnector { name: name.into(), primary, ready, crtc: Some(crtc) }
    }

    fn names(list: &[&str]) -> Vec<String> {
        list.iter().map(|name| (*name).to_owned()).collect()
    }

    #[test]
    fn hotplug_adopts_every_new_display_but_never_the_primary_connector() {
        let owned = [owned("eDP-1", true, true, 10)];
        let connected = names(&["eDP-1", "HDMI-A-1", "DP-2"]);
        let plan = plan_hotplug(&owned, Some(connected.as_slice()), true, &Default::default());
        assert_eq!(plan.adopt, ["DP-2", "HDMI-A-1"]);
        assert!(plan.retire.is_empty());
        // An explicitly chosen single connector keeps the old behaviour.
        let fixed = plan_hotplug(&owned, Some(connected.as_slice()), false, &Default::default());
        assert!(fixed.adopt.is_empty() && fixed.retire.is_empty());
    }

    #[test]
    fn unplugged_secondary_is_retired_and_its_crtc_reclaimed() {
        let owned = [owned("eDP-1", true, true, 10), owned("HDMI-A-1", false, false, 11)];
        let plan = plan_hotplug(&owned, Some(names(&["eDP-1"]).as_slice()), true, &Default::default());
        assert_eq!(plan.retire, ["HDMI-A-1"]);
        assert_eq!(plan.reclaimed_crtcs, [11]);
        assert!(plan.adopt.is_empty());
    }

    #[test]
    fn primary_is_left_to_park_logic_even_when_unplugged() {
        let owned = [owned("eDP-1", true, false, 10), owned("DP-1", false, true, 11)];
        let plan = plan_hotplug(&owned, Some(names(&["DP-1"]).as_slice()), true, &Default::default());
        assert!(plan.retire.is_empty() && plan.adopt.is_empty());
    }

    #[test]
    fn display_that_changed_mode_is_retired_and_adopted_again() {
        let owned = [owned("eDP-1", true, true, 10), owned("DP-1", false, false, 11)];
        let plan = plan_hotplug(&owned, Some(names(&["eDP-1", "DP-1"]).as_slice()), true, &Default::default());
        assert_eq!(plan.retire, ["DP-1"]);
        assert_eq!(plan.adopt, ["DP-1"]);
    }

    #[test]
    fn failed_probe_retires_but_adopts_nothing() {
        let owned = [owned("eDP-1", true, true, 10), owned("DP-1", false, false, 11)];
        let plan = plan_hotplug(&owned, None, true, &Default::default());
        assert_eq!(plan.retire, ["DP-1"]);
        assert!(plan.adopt.is_empty());
    }

    #[test]
    fn rejected_display_waits_until_it_is_unplugged() {
        let owned = [owned("eDP-1", true, true, 10)];
        let mut rejected: std::collections::BTreeSet<String> = ["DP-1".to_owned()].into_iter().collect();
        let connected = names(&["eDP-1", "DP-1", "DP-1"]);
        assert!(plan_hotplug(&owned, Some(connected.as_slice()), true, &rejected).adopt.is_empty());
        forget_unplugged(&mut rejected, |name| !connected.iter().any(|connected| connected == name));
        assert_eq!(rejected.len(), 1);
        forget_unplugged(&mut rejected, |name| name == "DP-1");
        assert!(rejected.is_empty());
        assert_eq!(plan_hotplug(&owned, Some(connected.as_slice()), true, &rejected).adopt, ["DP-1"]);
    }

    #[test]
    fn new_output_goes_right_of_the_rightmost_output() {
        assert_eq!(next_output_position(&[]), Some((0, 0)));
        assert_eq!(next_output_position(&[(0, 0, 1920)]), Some((1920, 0)));
        assert_eq!(next_output_position(&[(1920, 200, 1280), (0, 0, 1920)]), Some((3200, 200)));
        assert_eq!(next_output_position(&[(-1280, 0, 1280), (0, 0, 1920)]), Some((1920, 0)));
        assert_eq!(next_output_position(&[(i32::MAX - 10, 0, 1920)]), None);
    }

    fn offer(width: i32, height: i32, refresh: i32, preferred: bool) -> OfferedMode {
        OfferedMode { spec: ((width, height), refresh), preferred }
    }

    #[test]
    fn replugged_display_keeps_its_size_at_the_nearest_refresh_rate() {
        // virtio-gpu: lit at its fallback 1280x800 at 75 Hz, replugged with
        // only the EDID modes left.
        let offered = [offer(1920, 1080, 60_000, true), offer(1280, 800, 60_000, false), offer(1280, 800, 50_000, false)];
        assert_eq!(fallback_mode(((1280, 800), 75_000), None, &offered),
            Some((((1280, 800), 60_000), FallbackReason::SameResolution)));
    }

    #[test]
    fn same_mode_with_new_timings_is_taken_as_is() {
        let offered = [offer(2560, 1440, 59_951, false), offer(2560, 1440, 144_000, true)];
        assert_eq!(fallback_mode(((2560, 1440), 59_951), None, &offered),
            Some((((2560, 1440), 59_951), FallbackReason::SameMode)));
    }

    #[test]
    fn equally_close_refresh_rates_prefer_the_faster_one() {
        let offered = [offer(1920, 1080, 50_000, false), offer(1920, 1080, 70_000, false)];
        assert_eq!(fallback_mode(((1920, 1080), 60_000), None, &offered),
            Some((((1920, 1080), 70_000), FallbackReason::SameResolution)));
    }

    #[test]
    fn lost_resolution_falls_back_to_the_preferred_mode() {
        let offered = [offer(3840, 2160, 30_000, false), offer(1920, 1080, 60_000, true), offer(1280, 720, 60_000, false)];
        assert_eq!(fallback_mode(((2560, 1440), 60_000), None, &offered),
            Some((((1920, 1080), 60_000), FallbackReason::Preferred)));
    }

    #[test]
    fn without_a_preferred_mode_the_largest_and_fastest_wins() {
        let offered = [offer(1280, 720, 60_000, false), offer(1920, 1080, 50_000, false), offer(1920, 1080, 60_000, false)];
        assert_eq!(fallback_mode(((2560, 1440), 60_000), None, &offered),
            Some((((1920, 1080), 60_000), FallbackReason::Largest)));
    }

    #[test]
    fn configured_mode_wins_over_the_previous_size() {
        let offered = [offer(1920, 1080, 60_000, true), offer(1280, 800, 60_000, false), offer(2560, 1440, 59_951, false)];
        let wish = ModeWish { size: (2560, 1440), refresh: Some(60_000) };
        assert_eq!(fallback_mode(((1280, 800), 75_000), Some(wish), &offered),
            Some((((2560, 1440), 59_951), FallbackReason::Configured)));
        // Without a configured refresh rate, the previous one is matched.
        let offered = [offer(2560, 1440, 144_000, false), offer(2560, 1440, 75_000, false)];
        let wish = ModeWish { size: (2560, 1440), refresh: None };
        assert_eq!(fallback_mode(((2560, 1440), 74_000), Some(wish), &offered),
            Some((((2560, 1440), 75_000), FallbackReason::Configured)));
    }

    #[test]
    fn configured_size_that_is_not_offered_does_not_leave_the_display_dark() {
        let offered = [offer(1280, 800, 60_000, false), offer(1920, 1080, 60_000, true)];
        let wish = ModeWish { size: (3840, 2160), refresh: None };
        assert_eq!(fallback_mode(((1280, 800), 75_000), Some(wish), &offered),
            Some((((1280, 800), 60_000), FallbackReason::SameResolution)));
    }

    #[test]
    fn a_display_without_usable_modes_gets_no_fallback() {
        assert_eq!(fallback_mode(((1280, 800), 60_000), None, &[]), None);
        let broken = [offer(0, 800, 60_000, true), offer(1280, 800, 0, true)];
        assert_eq!(fallback_mode(((1280, 800), 60_000), None, &broken), None);
    }

    #[test]
    fn replugged_primary_is_never_reported_as_a_new_display() {
        let owned = [owned("Virtual-1", true, false, 10), owned("DP-1", false, true, 11)];
        assert!(unowned_connected(&owned, &names(&["Virtual-1", "DP-1"])).is_empty());
        assert_eq!(unowned_connected(&owned, &names(&["Virtual-1", "HDMI-A-1", "HDMI-A-1"])), ["HDMI-A-1"]);
    }
}
