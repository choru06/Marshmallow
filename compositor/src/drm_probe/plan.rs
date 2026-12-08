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

#[cfg(test)]
mod tests {
    use super::*;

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
}
