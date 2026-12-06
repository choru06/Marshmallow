// SPDX-License-Identifier: GPL-3.0-or-later
//! Stage 1 groundwork: read-only DRM topology and connector/CRTC planning.
//! No master acquisition, connector force-probe, modeset, or device changes.

use std::{
    fs::File,
    io,
    os::fd::{AsFd, BorrowedFd},
    path::Path,
};

use smithay::reexports::drm::{self, control::{connector, Device as ControlDevice}};

struct ProbeDevice(File);

impl AsFd for ProbeDevice {
    fn as_fd(&self) -> BorrowedFd<'_> {
        self.0.as_fd()
    }
}

impl drm::Device for ProbeDevice {}
impl ControlDevice for ProbeDevice {}

/// Maximum-cardinality matching between connectors and distinct CRTCs.
/// An augmenting path can move an earlier flexible connector to another CRTC
/// when a later connector has fewer options. Never assign a CRTC twice.
/// Candidate indices must refer to the same resource snapshot.
fn assign_crtcs(candidates: &[Vec<usize>], crtc_count: usize) -> Vec<Option<usize>> {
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

/// Report a cached KMS topology and a non-binding assignment plan.
/// A kernel atomic TEST_ONLY commit will still be required before modesetting:
/// encoder, plane, bandwidth, and other constraints are not captured here.
pub fn probe(path: &Path) -> io::Result<()> {
    let device = ProbeDevice(File::open(path)?);
    let resources = device.resource_handles()?;
    println!("DRM node: {}", path.display());
    println!("CRTCs: {}", resources.crtcs().len());

    let mut connected = Vec::new();
    let mut candidates = Vec::new();
    for &handle in resources.connectors() {
        // false: do not force a connector detection cycle.
        let info = device.get_connector(handle, false)?;
        let name = format!("{}-{}", info.interface().as_str(), info.interface_id());
        println!("{name}: {:?} ({} modes)", info.state(), info.modes().len());
        if info.state() != connector::State::Connected || info.modes().is_empty() {
            continue;
        }

        let mut possible = Vec::new();
        for &encoder in info.encoders() {
            let encoder = device.get_encoder(encoder)?;
            for crtc in resources.filter_crtcs(encoder.possible_crtcs()) {
                if let Some(index) = resources.crtcs().iter().position(|&value| value == crtc) {
                    possible.push(index);
                }
            }
        }
        possible.sort_unstable();
        possible.dedup();
        for mode in info.modes() {
            let (w, h) = mode.size();
            println!("  {w}x{h} @ {} Hz {:?}", mode.vrefresh(), mode.mode_type());
        }
        println!("  candidate CRTC indices: {possible:?}");
        connected.push(name);
        candidates.push(possible);
    }

    println!("Proposed independent output assignment (not applied):");
    for (name, assignment) in connected.iter().zip(assign_crtcs(&candidates, resources.crtcs().len())) {
        match assignment {
            Some(index) => println!("  {name} -> {:?}", resources.crtcs()[index]),
            None => println!("  {name} -> no available CRTC"),
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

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
        assert_eq!(assign_crtcs(&[vec![], vec![3], vec![0, 0]], 1), vec![None, None, Some(0)]);
        assert_eq!(assign_crtcs(&[vec![0]], 0), vec![None]);
        assert!(assign_crtcs(&[], 2).is_empty());
    }
}
