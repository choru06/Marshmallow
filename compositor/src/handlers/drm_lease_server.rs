// SPDX-License-Identifier: GPL-3.0-or-later
//! Server side of drm-lease-v1 (`wp_drm_lease_device_v1`) for the native
//! KMS session. VR runtimes such as Monado or SteamVR lease the connector of
//! a head-mounted display instead of the compositor lighting it up as a
//! desktop output. The client side, where this compositor itself leases a
//! connector from a parent compositor, is `crate::drm_lease`.
//!
//! Only connectors with the kernel's `non-desktop` property are offered.
//! The global appears once the first such display is connected and stays
//! for the rest of the session. Smithay withdraws a leased connector from
//! every client and offers it again when the lease ends; this module picks
//! a free CRTC and primary plane for each requested connector and keeps the
//! kernel lease alive until the client ends it.
//!
//! The decisions (which connectors are candidates, which CRTC and plane a
//! lease gets, whether a request is valid) are pure functions below, tested
//! without hardware. The DRM calls around them stay thin.
//
// The handler wiring follows the Smithay 0.7 `wayland::drm_lease` module
// example (MIT); see PROVENANCE.md.

use std::{
    fs::File,
    io,
    os::fd::{AsFd, BorrowedFd, OwnedFd},
};

use smithay::{
    backend::drm::{DrmDevice, DrmDeviceFd, DrmNode},
    delegate_drm_lease,
    reexports::{
        drm::control::{connector, crtc, plane, Device as ControlDevice},
        wayland_server::DisplayHandle,
    },
    utils::DeviceFd,
    wayland::drm_lease::{
        DrmLease, DrmLeaseBuilder, DrmLeaseHandler, DrmLeaseRequest, DrmLeaseState, LeaseRejected,
    },
};
use tracing::{info, warn};

use crate::{
    backend::Backend,
    drm_probe::{assign_output_paths, connector_is_non_desktop, connector_name, is_primary},
    state::{is_trusted, State},
};

/// Shown to VR runtimes next to the connector name.
const DESCRIPTION: &str = "Non-desktop display (VR headset)";

/// What one connector scan says about a connector.
#[derive(Debug, Clone, PartialEq, Eq)]
struct ConnectorFacts<H> {
    handle: H,
    name: String,
    connected: bool,
    non_desktop: bool,
}

/// One scan of every connector on the device. A connector that could not be
/// read is listed apart: a failed read is no proof that it was unplugged.
#[derive(Debug)]
struct ConnectorScan<H> {
    facts: Vec<ConnectorFacts<H>>,
    unreadable: Vec<H>,
}

/// Connected non-desktop displays that no output of ours drives. A
/// non-desktop display that was chosen by name, or taken by `auto` because
/// nothing else was connected, is a desktop output and is not offered.
fn lease_candidates<H: Copy>(facts: &[ConnectorFacts<H>], driven: &[String]) -> Vec<(H, String)> {
    facts.iter()
        .filter(|fact| fact.connected && fact.non_desktop && !driven.contains(&fact.name))
        .map(|fact| (fact.handle, fact.name.clone()))
        .collect()
}

/// `(to offer, to withdraw)`. A connector the scan could not read keeps its
/// current offer, so a transient read error does not end a running lease.
fn offer_changes<H: Copy + PartialEq>(offered: &[H], wanted: &[H], unreadable: &[H]) -> (Vec<H>, Vec<H>) {
    let add = wanted.iter().copied().filter(|handle| !offered.contains(handle)).collect();
    let withdraw = offered.iter().copied()
        .filter(|handle| !wanted.contains(handle) && !unreadable.contains(handle))
        .collect();
    (add, withdraw)
}

/// Why a lease request was refused before any hardware was asked.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Refusal {
    Empty,
    Duplicate,
    NotOffered,
    AlreadyLeased,
}

impl Refusal {
    fn describe(self) -> &'static str {
        match self {
            Self::Empty => "the request names no connector",
            Self::Duplicate => "the request names a connector twice",
            Self::NotOffered => "a requested connector is not offered for leasing",
            Self::AlreadyLeased => "a requested connector is already leased",
        }
    }
}

/// Every requested connector must be offered, named once and not leased.
fn validate_request<H: Copy + PartialEq>(requested: &[H], offered: &[H], leased: &[H]) -> Result<(), Refusal> {
    if requested.is_empty() {
        return Err(Refusal::Empty);
    }
    for (index, handle) in requested.iter().enumerate() {
        if requested[..index].contains(handle) {
            return Err(Refusal::Duplicate);
        }
        if !offered.contains(handle) {
            return Err(Refusal::NotOffered);
        }
        if leased.contains(handle) {
            return Err(Refusal::AlreadyLeased);
        }
    }
    Ok(())
}

/// Indices of the CRTCs a new lease must not take: one an output of ours
/// drives (even while its display is unplugged), one already leased, and
/// one that is lit for a connector outside this request or lit with no
/// connector at all. `lit` pairs each lit CRTC with the connector routed to
/// it, if any.
fn busy_crtc_indices<H: PartialEq>(crtcs: &[u32], driven: &[u32], leased: &[u32], lit: &[(Option<H>, u32)], requested: &[H]) -> Vec<usize> {
    (0..crtcs.len()).filter(|&index| {
        let id = crtcs[index];
        driven.contains(&id) || leased.contains(&id) || lit.iter().any(|(owner, crtc)| {
            *crtc == id && !owner.as_ref().is_some_and(|owner| requested.contains(owner))
        })
    }).collect()
}

/// Indices of the primary planes a new lease must not take: one already
/// leased, and one attached to a busy CRTC. `planes` pairs each plane id
/// with the CRTC it is attached to.
fn busy_plane_indices(planes: &[(u32, Option<u32>)], busy_crtcs: &[u32], leased: &[u32]) -> Vec<usize> {
    (0..planes.len()).filter(|&index| {
        let (id, attached) = planes[index];
        leased.contains(&id) || attached.is_some_and(|crtc| busy_crtcs.contains(&crtc))
    }).collect()
}

/// One distinct free CRTC and primary plane for every requested connector,
/// as `(crtc index, plane index)`, or `None` if the free ones do not reach.
fn assign_lease_paths(
    connector_crtcs: &[Vec<usize>], crtc_planes: &[Vec<usize>], plane_count: usize,
    busy_crtcs: &[usize], busy_planes: &[usize],
) -> Option<Vec<(usize, usize)>> {
    let connector_crtcs: Vec<Vec<usize>> = connector_crtcs.iter()
        .map(|choices| choices.iter().copied().filter(|crtc| !busy_crtcs.contains(crtc)).collect())
        .collect();
    let crtc_planes: Vec<Vec<usize>> = crtc_planes.iter()
        .map(|choices| choices.iter().copied().filter(|plane| !busy_planes.contains(plane)).collect())
        .collect();
    assign_output_paths(&connector_crtcs, &crtc_planes, plane_count)
}

/// Read-only view of a DRM file for the scan before the lease device exists.
struct ProbeFile<'a>(&'a File);

impl AsFd for ProbeFile<'_> {
    fn as_fd(&self) -> BorrowedFd<'_> {
        self.0.as_fd()
    }
}

impl smithay::reexports::drm::Device for ProbeFile<'_> {}
impl ControlDevice for ProbeFile<'_> {}

/// Uses the kernel's cached connector state: the udev change that triggers
/// a refresh is sent after the kernel probed the connectors.
fn connector_scan<D: ControlDevice>(device: &D) -> io::Result<ConnectorScan<connector::Handle>> {
    let resources = device.resource_handles()?;
    let mut scan = ConnectorScan { facts: Vec::new(), unreadable: Vec::new() };
    for &handle in resources.connectors() {
        match device.get_connector(handle, false) {
            Ok(info) => scan.facts.push(ConnectorFacts {
                handle,
                name: connector_name(&info),
                connected: info.state() == connector::State::Connected,
                non_desktop: connector_is_non_desktop(device, handle),
            }),
            Err(err) => {
                warn!(?handle, %err, "could not read connector for DRM leasing");
                scan.unreadable.push(handle);
            }
        }
    }
    Ok(scan)
}

/// A Smithay `DrmDevice` on a duplicate of the outputs' DRM file. Smithay
/// needs it to build leases and claim planes; it never modesets here.
///
/// The duplicate shares the open file description, and with it DRM master,
/// with the outputs. Dropping the last handle of a `DrmDeviceFd` drops
/// master, and dropping a `DrmDevice` commits the state it saw when it was
/// created. Neither may happen while the session holds master, so a failed
/// open leaks its handle instead of dropping it.
fn open_device(file: File) -> Result<DrmDevice, String> {
    let fd = DrmDeviceFd::new(DeviceFd::from(OwnedFd::from(file)));
    let guard = fd.clone();
    match DrmDevice::new(fd, false) {
        // The notifier reads DRM events; the outputs already own that queue,
        // so it is dropped without being registered.
        Ok((device, _notifier)) => {
            drop(guard);
            Ok(device)
        }
        Err(err) => {
            std::mem::forget(guard);
            Err(err.to_string())
        }
    }
}

pub(crate) struct DrmLeaseServer {
    lease_state: DrmLeaseState,
    /// `None` while the session is paused; see [`DrmLeaseServer::detach`].
    device: Option<DrmDevice>,
    /// Connectors registered with Smithay, leased ones included.
    offered: Vec<(connector::Handle, String)>,
    /// Kernel leases, revoked when dropped.
    leases: Vec<DrmLease>,
}

impl DrmLeaseServer {
    fn new(display: &DisplayHandle, file: File) -> Result<Self, String> {
        let node = DrmNode::from_file(&file).map_err(|err| err.to_string())?;
        // A DRM lease hands out a display: sandboxed clients never see it.
        let mut lease_state = DrmLeaseState::new_with_filter::<State, _>(display, &node, is_trusted)
            .map_err(|err| err.to_string())?;
        match open_device(file) {
            Ok(device) => Ok(Self { lease_state, device: Some(device), offered: Vec::new(), leases: Vec::new() }),
            Err(err) => {
                lease_state.disable_global::<State>();
                Err(err)
            }
        }
    }

    /// After a resume: the same GPU through the session's new DRM file.
    fn attach(&mut self, file: File) -> Result<(), String> {
        let node = DrmNode::from_file(&file).map_err(|err| err.to_string())?;
        if node != self.lease_state.node() {
            return Err("the native DRM device changed".into());
        }
        self.device = Some(open_device(file)?);
        Ok(())
    }

    /// The session paused and libseat already took DRM master away, so
    /// nothing can be leased until the resume. Every offer is withdrawn and
    /// every lease ended (the kernel ends a lease that cannot be revoked now
    /// once the old DRM file closes). Dropping the device here closes our
    /// duplicate of the old file, which the outputs gave up as well; its
    /// state commit and master release fail harmlessly without master.
    fn detach(&mut self) {
        for (handle, _) in self.offered.drain(..) {
            self.lease_state.withdraw_connector(handle);
        }
        self.leases.clear();
        drop(self.device.take());
    }

    fn refresh(&mut self, scan: &ConnectorScan<connector::Handle>, driven: &[String]) {
        let candidates = lease_candidates(&scan.facts, driven);
        let offered: Vec<_> = self.offered.iter().map(|(handle, _)| *handle).collect();
        let wanted: Vec<_> = candidates.iter().map(|(handle, _)| *handle).collect();
        let (add, withdraw) = offer_changes(&offered, &wanted, &scan.unreadable);
        for handle in withdraw {
            self.lease_state.withdraw_connector(handle);
            // Smithay forgets a lease that held the connector; ending ours
            // revokes it in the kernel too.
            self.leases.retain(|lease| !lease.connectors().any(|leased| *leased == handle));
            if let Some(index) = self.offered.iter().position(|(offered, _)| *offered == handle) {
                let (_, name) = self.offered.remove(index);
                info!(connector = %name, "non-desktop display gone; no longer offered for DRM leasing");
            }
        }
        for (handle, name) in candidates {
            if !add.contains(&handle) {
                continue;
            }
            self.lease_state.add_connector::<State>(handle, name.clone(), DESCRIPTION.to_owned());
            info!(connector = %name, "non-desktop display offered for DRM leasing");
            self.offered.push((handle, name));
        }
    }

    fn build_lease(&self, node: DrmNode, requested: &[connector::Handle], driven: &[u32]) -> Result<DrmLeaseBuilder, String> {
        let device = self.device.as_ref().ok_or("the session is paused")?;
        if node != self.lease_state.node() {
            return Err("the request is for another DRM device".into());
        }
        let offered: Vec<_> = self.offered.iter().map(|(handle, _)| *handle).collect();
        let leased: Vec<_> = self.leases.iter().flat_map(|lease| lease.connectors().copied()).collect();
        validate_request(requested, &offered, &leased).map_err(|refusal| refusal.describe().to_owned())?;
        let paths = self.plan_lease(device, requested, driven).map_err(|err| err.to_string())?
            .ok_or("no free CRTC and primary plane for every requested connector")?;
        let mut builder = DrmLeaseBuilder::new(device);
        for (connector, crtc, plane) in paths {
            let claim = device.claim_plane(plane, crtc).ok_or("the primary plane is already claimed")?;
            builder.add_connector(connector);
            builder.add_crtc(crtc);
            builder.add_plane(plane, claim);
        }
        Ok(builder)
    }

    /// Reads the topology and hands the choice to [`assign_lease_paths`].
    fn plan_lease(&self, device: &DrmDevice, requested: &[connector::Handle], driven: &[u32])
        -> io::Result<Option<Vec<(connector::Handle, crtc::Handle, plane::Handle)>>> {
        let fd = device.device_fd();
        let resources = fd.resource_handles()?;
        let crtcs = resources.crtcs();
        let crtc_ids: Vec<u32> = crtcs.iter().map(|&crtc| u32::from(crtc)).collect();
        let mut lit = Vec::new();
        for &handle in resources.connectors() {
            let info = fd.get_connector(handle, false)?;
            if let Some(encoder) = info.current_encoder() {
                if let Some(crtc) = fd.get_encoder(encoder)?.crtc() {
                    lit.push((Some(handle), u32::from(crtc)));
                }
            }
        }
        for &crtc in crtcs {
            let id = u32::from(crtc);
            if !lit.iter().any(|(_, lit_crtc)| *lit_crtc == id) && fd.get_crtc(crtc)?.mode().is_some() {
                lit.push((None, id));
            }
        }
        let leased_crtcs: Vec<u32> = self.leases.iter().flat_map(|lease| lease.crtcs().map(|&crtc| u32::from(crtc))).collect();
        let leased_planes: Vec<u32> = self.leases.iter().flat_map(|lease| lease.planes().map(|&plane| u32::from(plane))).collect();
        let busy_crtcs = busy_crtc_indices(&crtc_ids, driven, &leased_crtcs, &lit, requested);
        let busy_crtc_ids: Vec<u32> = busy_crtcs.iter().map(|&index| crtc_ids[index]).collect();

        let mut primaries = Vec::new();
        let mut crtc_planes = vec![Vec::new(); crtcs.len()];
        for handle in fd.plane_handles()? {
            if !is_primary(fd, handle)? {
                continue;
            }
            let info = fd.get_plane(handle)?;
            let compatible = resources.filter_crtcs(info.possible_crtcs());
            for (index, crtc) in crtcs.iter().enumerate() {
                if compatible.contains(crtc) {
                    crtc_planes[index].push(primaries.len());
                }
            }
            primaries.push((handle, info.crtc().map(u32::from)));
        }
        let plane_facts: Vec<(u32, Option<u32>)> = primaries.iter().map(|&(handle, attached)| (u32::from(handle), attached)).collect();
        let busy_planes = busy_plane_indices(&plane_facts, &busy_crtc_ids, &leased_planes);

        let mut connector_crtcs = Vec::with_capacity(requested.len());
        for &handle in requested {
            let info = fd.get_connector(handle, false)?;
            let mut possible = Vec::new();
            for &encoder in info.encoders() {
                let compatible = resources.filter_crtcs(fd.get_encoder(encoder)?.possible_crtcs());
                for (index, crtc) in crtcs.iter().enumerate() {
                    if compatible.contains(crtc) && !possible.contains(&index) {
                        possible.push(index);
                    }
                }
            }
            connector_crtcs.push(possible);
        }
        let paths = assign_lease_paths(&connector_crtcs, &crtc_planes, primaries.len(), &busy_crtcs, &busy_planes);
        Ok(paths.map(|paths| requested.iter().zip(paths)
            .map(|(&connector, (crtc, plane))| (connector, crtcs[crtc], primaries[plane].0))
            .collect()))
    }
}

impl Drop for DrmLeaseServer {
    /// At exit the outputs still turn their CRTCs off after this, which
    /// needs DRM master: never drop the device (see [`open_device`]). The
    /// kernel cleans up when the process closes the file.
    fn drop(&mut self) {
        if let Some(device) = self.device.take() {
            std::mem::forget(device);
        }
    }
}

impl State {
    fn driven_connectors(&self) -> Vec<String> {
        let mut names = Vec::new();
        if let Backend::Headless(primary) = &self.backend {
            names.extend(primary.connector_name().map(str::to_owned));
        }
        names.extend(self.extra_outputs.iter().filter_map(|extra| extra.backend.connector_name().map(str::to_owned)));
        names
    }

    fn driven_crtcs(&self) -> Vec<u32> {
        let mut crtcs = Vec::new();
        if let Backend::Headless(primary) = &self.backend {
            crtcs.extend(primary.crtc_id());
        }
        crtcs.extend(self.extra_outputs.iter().filter_map(|extra| extra.backend.crtc_id()));
        crtcs
    }

    /// Offer connected non-desktop displays for leasing and withdraw the
    /// ones that are gone. Creates the global when the first one appears,
    /// and reattaches the device after a resume. Only for a live native KMS
    /// output; winit, headless and VKMS test backends never get the global.
    pub(crate) fn refresh_drm_lease(&mut self) {
        let driven = self.driven_connectors();
        let Backend::Headless(primary) = &self.backend else { return };
        if primary.failed() || primary.is_suspended() {
            return;
        }
        let attached = self.drm_lease.as_ref()
            .and_then(|server| server.device.as_ref())
            .map(|device| connector_scan(device.device_fd()));
        let (scan, file) = match attached {
            Some(scan) => (scan, None),
            None => {
                let file = match primary.native_kms_file() {
                    None => return,
                    Some(Ok(file)) => file,
                    Some(Err(err)) => {
                        warn!(%err, "cannot open the DRM device for leasing");
                        return;
                    }
                };
                let scan = connector_scan(&ProbeFile(&file));
                (scan, Some(file))
            }
        };
        let scan = match scan {
            Ok(scan) => scan,
            Err(err) => {
                warn!(%err, "cannot read connectors for DRM leasing");
                return;
            }
        };
        if let Some(file) = file {
            if lease_candidates(&scan.facts, &driven).is_empty() {
                return;
            }
            if self.drm_lease.is_none() {
                match DrmLeaseServer::new(&self.display_handle, file) {
                    Ok(server) => {
                        info!("wp_drm_lease_device_v1 advertised for non-desktop displays");
                        self.drm_lease = Some(server);
                    }
                    Err(err) => {
                        warn!(%err, "cannot offer non-desktop displays for DRM leasing");
                        return;
                    }
                }
            } else if let Some(server) = self.drm_lease.as_mut() {
                if let Err(err) = server.attach(file) {
                    warn!(%err, "cannot offer non-desktop displays for DRM leasing after the resume");
                    return;
                }
            }
        }
        if let Some(server) = self.drm_lease.as_mut() {
            server.refresh(&scan, &driven);
        }
    }

    /// The session is pausing; see [`DrmLeaseServer::detach`].
    pub(crate) fn suspend_drm_lease(&mut self) {
        if let Some(server) = self.drm_lease.as_mut() {
            server.detach();
        }
    }
}

impl DrmLeaseHandler for State {
    fn drm_lease_state(&mut self, _node: DrmNode) -> &mut DrmLeaseState {
        match self.drm_lease.as_mut() {
            Some(server) => &mut server.lease_state,
            // The global is created together with the server, and the server
            // is kept for the rest of the session once it exists.
            None => unreachable!("drm-lease request without a lease server"),
        }
    }

    fn lease_request(&mut self, node: DrmNode, request: DrmLeaseRequest) -> Result<DrmLeaseBuilder, LeaseRejected> {
        let driven = self.driven_crtcs();
        let Some(server) = self.drm_lease.as_ref() else { return Err(LeaseRejected::default()) };
        server.build_lease(node, &request.connectors, &driven).map_err(|reason| {
            info!(%reason, "DRM lease request rejected");
            LeaseRejected::default()
        })
    }

    fn new_active_lease(&mut self, _node: DrmNode, lease: DrmLease) {
        let connectors: Vec<connector::Handle> = lease.connectors().copied().collect();
        info!(lease = lease.id(), ?connectors, "DRM lease granted");
        // Without a server the lease is dropped, which revokes it.
        if let Some(server) = self.drm_lease.as_mut() {
            server.leases.push(lease);
        }
    }

    fn lease_destroyed(&mut self, _node: DrmNode, lease_id: u32) {
        if let Some(server) = self.drm_lease.as_mut() {
            server.leases.retain(|lease| lease.id() != lease_id);
            info!(lease = lease_id, "DRM lease ended");
        }
    }
}

delegate_drm_lease!(State);

#[cfg(test)]
mod tests {
    use super::*;

    fn fact(handle: u32, name: &str, connected: bool, non_desktop: bool) -> ConnectorFacts<u32> {
        ConnectorFacts { handle, name: name.to_owned(), connected, non_desktop }
    }

    #[test]
    fn only_connected_undriven_non_desktop_displays_are_lease_candidates() {
        let facts = [
            fact(1, "DP-1", true, false),
            fact(2, "DP-2", true, true),
            fact(3, "DP-3", false, true),
            fact(4, "HDMI-A-1", true, true),
        ];
        assert_eq!(lease_candidates(&facts, &[]), [(2, "DP-2".to_owned()), (4, "HDMI-A-1".to_owned())]);
        // Chosen by name, or taken by `auto` with nothing else connected.
        assert_eq!(lease_candidates(&facts, &["HDMI-A-1".to_owned()]), [(2, "DP-2".to_owned())]);
    }

    #[test]
    fn offers_follow_the_scan_but_an_unreadable_connector_keeps_its_offer() {
        assert_eq!(offer_changes(&[2, 4], &[2, 5], &[]), (vec![5], vec![4]));
        assert_eq!(offer_changes(&[2, 4], &[2], &[4]), (vec![], vec![]));
        assert_eq!(offer_changes::<u32>(&[], &[], &[]), (vec![], vec![]));
    }

    #[test]
    fn requests_must_name_offered_free_connectors_once() {
        assert_eq!(validate_request(&[2], &[2, 4], &[]), Ok(()));
        assert_eq!(validate_request(&[2, 4], &[2, 4], &[]), Ok(()));
        assert_eq!(validate_request::<u32>(&[], &[2], &[]), Err(Refusal::Empty));
        assert_eq!(validate_request(&[2, 2], &[2], &[]), Err(Refusal::Duplicate));
        assert_eq!(validate_request(&[1], &[2], &[]), Err(Refusal::NotOffered));
        assert_eq!(validate_request(&[2, 4], &[2, 4], &[4]), Err(Refusal::AlreadyLeased));
    }

    #[test]
    fn busy_crtcs_include_ours_leased_and_lit_for_other_connectors() {
        let crtcs = [10, 11, 12, 13, 14];
        // 10 drives our desktop, 11 is leased, 12 is lit for the requested
        // headset itself, 13 is lit for another connector, 14 is lit with no
        // connector routed to it.
        let lit = [(Some(2u32), 12), (Some(9), 13), (None, 14)];
        assert_eq!(busy_crtc_indices(&crtcs, &[10], &[11], &lit, &[2]), [0, 1, 3, 4]);
        // The same CRTC is busy for a request that does not include 2.
        assert_eq!(busy_crtc_indices(&crtcs, &[10], &[11], &lit, &[4]), [0, 1, 2, 3, 4]);
    }

    #[test]
    fn busy_planes_are_leased_or_on_a_busy_crtc() {
        let planes = [(20, Some(10)), (21, None), (22, Some(12)), (23, None)];
        assert_eq!(busy_plane_indices(&planes, &[10], &[23]), [0, 3]);
    }

    #[test]
    fn each_headset_gets_its_own_free_crtc_and_primary_plane() {
        // Three CRTCs with one primary plane each; CRTC 0 drives our desktop.
        let crtc_planes = [vec![0], vec![1], vec![2]];
        let both = [vec![0, 1, 2], vec![0, 1, 2]];
        let paths = assign_lease_paths(&both, &crtc_planes, 3, &[0], &[0]).expect("two free paths");
        assert_eq!(paths.len(), 2);
        assert!(paths.iter().all(|&(crtc, plane)| crtc != 0 && plane == crtc));
        assert_ne!(paths[0], paths[1]);
        // A headset that reaches only our desktop's CRTC cannot be leased.
        assert_eq!(assign_lease_paths(&[vec![0]], &crtc_planes, 3, &[0], &[0]), None);
        // A busy plane blocks its CRTC even when the CRTC itself is free.
        assert_eq!(assign_lease_paths(&[vec![1]], &crtc_planes, 3, &[], &[1]), None);
        assert_eq!(assign_lease_paths(&[vec![1, 2]], &crtc_planes, 3, &[], &[1]), Some(vec![(2, 2)]));
    }
}
