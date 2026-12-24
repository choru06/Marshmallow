// SPDX-License-Identifier: GPL-3.0-or-later
//! Read cached DRM topology and print an advisory connector/CRTC plan.

mod atomic;
pub(crate) mod client_scanout;
pub(crate) mod cursor_plane;
pub(crate) mod plan;
pub(crate) mod scanout;

pub use self::atomic::test_atomic;

use std::{
    fs::File,
    io,
    os::fd::{AsFd, BorrowedFd},
    os::unix::fs::{FileTypeExt, OpenOptionsExt},
    path::Path,
};

use smithay::reexports::{
    drm::{
        self,
        control::{
            connector, crtc, Device as ControlDevice, Mode, ModeFlags, ModeTypeFlags,
            ResourceHandles,
        },
        node::{CreateDrmNodeError, DrmNode, NodeType},
    },
    rustix::fs::OFlags,
};

pub(crate) use self::plan::effective_vrr;
use self::cursor_plane::CursorPlaneCaps;
use self::plan::{assign_crtcs, choose_mode, refresh_millihertz, ModeCandidate};

/// A device-wide scan can succeed for some connectors even if another one
/// disappeared or could not be read. Absence then needs a positive disconnect.
#[cfg(feature = "native-session")]
#[derive(Default)]
pub(crate) struct ConnectorInventory {
    observed: std::collections::BTreeMap<String, connector::State>,
    incomplete: bool,
    /// Connectors with the kernel's `non-desktop` property set, such as a
    /// head-mounted display. They are never adopted as desktop outputs; the
    /// DRM lease server offers them to VR runtimes instead.
    non_desktop: std::collections::BTreeSet<String>,
}

#[cfg(feature = "native-session")]
impl ConnectorInventory {
    pub(crate) fn connected_names(&self) -> Vec<String> {
        self.observed.iter().filter(|(name, state)| **state == connector::State::Connected && !self.non_desktop.contains(*name))
            .map(|(name, _)| name.clone()).collect()
    }

    pub(crate) fn disconnected(&self, name: &str) -> bool {
        match self.observed.get(name) {
            Some(state) => *state == connector::State::Disconnected,
            None => !self.incomplete,
        }
    }
}

use std::{collections::{HashMap, HashSet, VecDeque}, ffi::OsStr, io::Read, os::fd::AsRawFd, time::{Duration, Instant}};
use crate::drm_lease::LeaseSession;
use smithay::{
    backend::{allocator::{dmabuf::{Dmabuf, DmabufFlags}, Modifier}, renderer::sync::SyncPoint},
    reexports::{drm::{
        buffer::{Buffer, DrmFourcc},
        control::{atomic::AtomicModeReq, dumbbuffer::DumbBuffer, framebuffer, plane, property, AtomicCommitFlags, Event, PlaneType, ResourceHandle},
        ClientCapability, Device as BasicDevice, DriverCapability,
    }, rustix::event::{poll, PollFd, PollFlags, Timespec}},
};


struct ProbeDevice(File);

impl AsFd for ProbeDevice {
    fn as_fd(&self) -> BorrowedFd<'_> {
        self.0.as_fd()
    }
}

impl drm::Device for ProbeDevice {}
impl ControlDevice for ProbeDevice {}

fn invalid_device(message: &str) -> io::Error {
    io::Error::new(io::ErrorKind::InvalidInput, message)
}

impl ProbeDevice {
    fn open_primary(path: &Path, writable: bool) -> io::Result<Self> {
        let expected = match DrmNode::from_path(path) {
            Ok(node) if node.ty() == NodeType::Primary => node,
            Err(CreateDrmNodeError::Io(err)) => return Err(err),
            _ => return Err(invalid_device("expected a DRM primary character device")),
        };
        let file = File::options()
            .read(true)
            .write(writable)
            .custom_flags(OFlags::NONBLOCK.bits() as i32)
            .open(path)?;
        if !file.metadata()?.file_type().is_char_device()
            || DrmNode::from_file(&file).ok() != Some(expected)
        {
            return Err(invalid_device("DRM primary device changed while opening"));
        }
        Ok(ProbeDevice(file))
    }

    fn possible_crtcs(
        &self,
        resources: &ResourceHandles,
        connector: &connector::Info,
    ) -> io::Result<Vec<crtc::Handle>> {
        let mut possible = Vec::new();
        for &encoder in connector.encoders() {
            possible.extend(resources.filter_crtcs(self.get_encoder(encoder)?.possible_crtcs()));
        }
        Ok(resources
            .crtcs()
            .iter()
            .copied()
            .filter(|crtc| possible.contains(crtc))
            .collect())
    }
}

pub(crate) fn connector_name(info: &connector::Info) -> String {
    format!("{}-{}", info.interface().as_str(), info.interface_id())
}

/// Largest framebuffer any mode may need; bounds allocations for malformed EDIDs.
const MAX_MODE_PIXELS: u64 = 64 * 1024 * 1024;

/// `((width, height), refresh in mHz)`, the form `VkmsOutput::mode` reports.
fn mode_spec(candidate: &ModeCandidate) -> ((i32, i32), i32) {
    ((i32::from(candidate.width), i32::from(candidate.height)), candidate.refresh as i32)
}

/// The progressive modes a display offers that this backend can drive, one
/// per size and refresh rate, in the kernel's order.
fn offered_modes(info: &connector::Info) -> Vec<Mode> {
    let mut specs = Vec::new();
    let mut modes = Vec::new();
    for mode in info.modes() {
        let Some(candidate) = ModeCandidate::from_drm(mode) else { continue };
        if candidate.interlace || candidate.width == 0 || candidate.height == 0 || candidate.refresh == 0
            || i32::try_from(candidate.refresh).is_err()
            || u64::from(candidate.width) * u64::from(candidate.height) > MAX_MODE_PIXELS
        {
            continue;
        }
        let spec = mode_spec(&candidate);
        if !specs.contains(&spec) {
            specs.push(spec);
            modes.push(*mode);
        }
    }
    modes
}

impl ModeCandidate {
    fn from_drm(mode: &Mode) -> Option<Self> {
        let (width, height) = mode.size();
        let flags = mode.flags();
        let interlace = flags.contains(ModeFlags::INTERLACE);
        Some(Self {
            width,
            height,
            refresh: refresh_millihertz(
                mode.clock(),
                mode.hsync().2,
                mode.vsync().2,
                interlace,
                flags.contains(ModeFlags::DBLSCAN),
                mode.vscan(),
            )?,
            preferred: mode.mode_type().contains(ModeTypeFlags::PREFERRED),
            interlace,
        })
    }
}

/// Report a cached KMS topology and a non-binding assignment plan.
/// A kernel atomic TEST_ONLY commit will still be required before modesetting:
/// encoder, plane, bandwidth, and other constraints are not captured here.
/// Opening an unowned primary node may implicitly acquire DRM master until
/// the file closes. This command uses only cached topology queries.
pub fn probe(path: &Path) -> io::Result<()> {
    let device = ProbeDevice::open_primary(path, false)?;
    let resources = device.resource_handles()?;
    println!("DRM node: {}", path.display());
    println!("CRTCs: {}", resources.crtcs().len());

    let mut connected = Vec::new();
    let mut candidates = Vec::new();
    for &handle in resources.connectors() {
        // false: do not force a connector detection cycle.
        let info = device.get_connector(handle, false)?;
        let name = connector_name(&info);
        println!("{name}: {:?} ({} modes)", info.state(), info.modes().len());
        if info.state() != connector::State::Connected || info.modes().is_empty() {
            continue;
        }

        let handles = device.possible_crtcs(&resources, &info)?;
        let possible = resources
            .crtcs()
            .iter()
            .enumerate()
            .filter_map(|(index, crtc)| handles.contains(crtc).then_some(index))
            .collect::<Vec<_>>();
        let modes: Vec<_> = info
            .modes()
            .iter()
            .filter_map(ModeCandidate::from_drm)
            .collect();
        let selected = choose_mode(&modes);
        for (index, mode) in modes.iter().enumerate() {
            let marker = if selected == Some(index) {
                " [recommended]"
            } else {
                ""
            };
            println!(
                "  {}x{} @ {}.{:03} Hz{}{}{}",
                mode.width,
                mode.height,
                mode.refresh / 1000,
                mode.refresh % 1000,
                if mode.preferred { " preferred" } else { "" },
                if mode.interlace { " interlaced" } else { "" },
                marker
            );
        }
        if selected.is_none() {
            println!("  no valid mode timings");
            continue;
        }
        println!("  candidate CRTC indices: {possible:?}");
        connected.push(name);
        candidates.push(possible);
    }

    println!("Proposed independent output assignment (advisory; atomic validation required):");
    for (name, assignment) in connected
        .iter()
        .zip(assign_crtcs(&candidates, resources.crtcs().len()))
    {
        match assignment {
            Some(index) => println!("  {name} -> {:?}", resources.crtcs()[index]),
            None => println!("  {name} -> no available CRTC"),
        }
    }
    Ok(())
}

fn invalid(message: impl Into<String>) -> io::Error {
    io::Error::new(io::ErrorKind::InvalidInput, message.into())
}

fn property_handle<H: ResourceHandle>(device: &ProbeDevice, object: H, name: &str) -> io::Result<property::Handle> {
    for (&id, _) in device.get_properties(object)?.iter() {
        if device.get_property(id)?.name().to_bytes() == name.as_bytes() {
            return Ok(id);
        }
    }
    Err(invalid(format!("missing atomic property {name} on object {}", Into::<u32>::into(object))))
}

/// Accept only an enum that advertises both power states; prefer named values.
fn find_dpms_property<D: drm::control::Device>(
    device: &D,
    connector: connector::Handle,
) -> Option<(property::Handle, u64, u64)> {
    for (&handle, _) in device.get_properties(connector).ok()?.iter() {
        let Some(info) = device.get_property(handle).ok() else {
            continue;
        };
        if info.name().to_bytes() != b"DPMS" {
            continue;
        }
        let property::ValueType::Enum(values) = info.value_type() else {
            return None;
        };
        let (raw, enums) = values.values();
        let named_value = |name: &[u8]| {
            enums.iter().find(|value| value.name().to_bytes() == name)
                .map(|value| value.value())
        };
        let on = named_value(b"On").or_else(|| raw.contains(&0).then_some(0u64))?;
        let off = named_value(b"Off").or_else(|| raw.contains(&3).then_some(3u64))?;
        return Some((handle, on, off));
    }
    None
}

pub(crate) fn is_primary<D: ControlDevice>(device: &D, handle: plane::Handle) -> io::Result<bool> {
    for (&id, &value) in device.get_properties(handle)?.iter() {
        if device.get_property(id)?.name().to_bytes() == b"type" {
            return Ok(value == PlaneType::Primary as u64);
        }
    }
    Ok(false)
}

/// The kernel marks displays that must not be part of the desktop, such as
/// VR headsets, with the connector property `non-desktop` set to 1. A
/// connector whose properties cannot be read counts as a desktop display,
/// which keeps the previous behaviour.
pub(crate) fn connector_is_non_desktop<D: ControlDevice>(device: &D, handle: connector::Handle) -> bool {
    let Ok(properties) = device.get_properties(handle) else { return false };
    let non_desktop = properties.iter().any(|(&id, &value)| value == 1
        && device.get_property(id).is_ok_and(|info| info.name().to_bytes() == b"non-desktop"));
    non_desktop
}

fn is_virtual_test_driver(name: &OsStr) -> bool {
    name == OsStr::new("vkms")
}

/// Real atomic commits are restricted to an otherwise unused VKMS device.
/// Use only a dedicated virtual test session, never a desktop GPU.
pub fn verify_vkms(path: &Path, name: &str) -> io::Result<()> {
    check_atomic(path, name, true)
}

fn check_atomic(path: &Path, name: &str, verify: bool) -> io::Result<()> {
    let device = ProbeDevice(File::options().read(true).write(true).open(path)?);
    if verify && !is_virtual_test_driver(device.get_driver()?.name()) {
        return Err(invalid("real page flips are restricted to the vkms test driver"));
    }
    // Per-file capability negotiation; no explicit DRM master acquisition.
    device.set_client_capability(ClientCapability::Atomic, true)?;
    let OutputPlan { connector, crtc, plane, mode, candidate, .. } = select_output(&device, name, verify, None, None)?;
    let size = (u32::from(candidate.width), u32::from(candidate.height));
    let mut buffer = device.create_dumb_buffer(size, DrmFourcc::Xrgb8888, 32)?;
    if verify {
        let filled = device.map_dumb_buffer(&mut buffer).map(|mut map| map.as_mut().fill(0x20));
        if let Err(err) = filled {
            let _ = device.destroy_dumb_buffer(buffer);
            return Err(err);
        }
    }
    let result = (|| {
        let framebuffer = device.add_framebuffer(&buffer, 24, 32)?;
        let result = (|| {
            let blob = device.create_property_blob(&mode)?;
            let blob_id = blob.as_blob().ok_or_else(|| invalid("invalid mode blob"))?;
            let result = (|| {
                let request = modeset_request(&device, connector, crtc, plane, size, framebuffer, blob)?;
                device.atomic_commit(AtomicCommitFlags::TEST_ONLY | AtomicCommitFlags::ALLOW_MODESET, request.clone())?;
                if verify {
                    run_vkms_flips(&device, connector, crtc, plane, size, framebuffer, request)?;
                }
                Ok(())
            })();
            result.and(device.destroy_property_blob(blob_id))
        })();
        result.and(device.destroy_framebuffer(framebuffer))
    })();
    result.and(device.destroy_dumb_buffer(buffer))?;
    let result = if verify { "VKMS modeset/page flip/disable passed" } else { "Atomic TEST_ONLY passed (not applied)" };
    println!("{result}: {name} {}x{} @ {}.{:03} Hz, {crtc:?}, {plane:?}",
        size.0, size.1, candidate.refresh / 1000, candidate.refresh % 1000);
    Ok(())
}


fn wait_page_flip(device: &ProbeDevice, expected_crtc: crtc::Handle) -> io::Result<(u32, Duration)> {
    let deadline = Instant::now() + Duration::from_secs(3);
    loop {
        let remaining = deadline.saturating_duration_since(Instant::now());
        if remaining.is_zero() {
            return Err(io::Error::new(io::ErrorKind::TimedOut, "no matching page flip event"));
        }
        let timeout = Timespec {
            tv_sec: remaining.as_secs() as _,
            tv_nsec: remaining.subsec_nanos() as _,
        };
        let mut fds = [PollFd::new(device, PollFlags::IN)];
        match poll(&mut fds, Some(&timeout)) {
            Ok(0) => return Err(io::Error::new(io::ErrorKind::TimedOut, "page flip timed out")),
            Ok(_) => {}
            Err(err) if err == smithay::reexports::rustix::io::Errno::INTR => continue,
            Err(err) => return Err(err.into()),
        }
        if fds[0].revents().intersects(PollFlags::ERR | PollFlags::HUP | PollFlags::NVAL) {
            return Err(io::Error::other("DRM event fd became unusable"));
        }
        if !fds[0].revents().contains(PollFlags::IN) {
            continue;
        }
        for event in device.receive_events()? {
            if let Event::PageFlip(event) = event {
                if event.crtc == expected_crtc {
                    // drm-rs names this field duration; the kernel stores the
                    // vblank timestamp, not the interval between frames.
                    return Ok((event.frame, event.duration));
                }
            }
        }
    }
}

fn run_vkms_flips(
    device: &ProbeDevice,
    connector: connector::Handle,
    crtc: crtc::Handle,
    plane: plane::Handle,
    size: (u32, u32),
    first: framebuffer::Handle,
    initial: AtomicModeReq,
) -> io::Result<()> {
    // Prepare the disable request before activating anything.
    let disable = disable_request(device, connector, crtc, plane)?;

    let mut second_buffer = device.create_dumb_buffer(size, DrmFourcc::Xrgb8888, 32)?;
    let result = (|| {
        device.map_dumb_buffer(&mut second_buffer)?.as_mut().fill(0xc0);
        let second = device.add_framebuffer(&second_buffer, 24, 32)?;
        let result = (|| {
            // A blocking initial modeset, then one nonblocking flip at a time.
            device.atomic_commit(AtomicCommitFlags::ALLOW_MODESET, initial)?;
            let flips = (|| {
                let mut previous: Option<(u32, Duration)> = None;
                for (index, framebuffer) in [second, first, second].into_iter().enumerate() {
                    let mut request = AtomicModeReq::new();
                    add_property(device, &mut request, plane, "FB_ID", property::Value::Framebuffer(Some(framebuffer)))?;
                    device.atomic_commit(AtomicCommitFlags::NONBLOCK | AtomicCommitFlags::PAGE_FLIP_EVENT, request)?;
                    let (sequence, timestamp) = wait_page_flip(device, crtc)?;
                    if let Some((last_sequence, last_timestamp)) = previous {
                        if !sequence_advanced(last_sequence, sequence) || timestamp <= last_timestamp {
                            return Err(io::Error::other("page flip sequence/timestamp did not advance"));
                        }
                    }
                    // A completion event must correspond to the submitted framebuffer.
                    if device.get_plane(plane)?.framebuffer() != Some(framebuffer) {
                        return Err(io::Error::other("page flip framebuffer mismatch"));
                    }
                    println!("VKMS flip {}: sequence={sequence} timestamp={timestamp:?}", index + 1);
                    previous = Some((sequence, timestamp));
                }
                Ok(())
            })();
            // Always attempt to restore the originally disabled output before
            // destroying either framebuffer, even after a failed event wait.
            let cleanup = device.atomic_commit(AtomicCommitFlags::ALLOW_MODESET, disable);
            if let Err(err) = &cleanup {
                eprintln!("VKMS disable failed: {err}");
            }
            flips.and(cleanup)
        })();
        result.and(device.destroy_framebuffer(second))
    })();
    result.and(device.destroy_dumb_buffer(second_buffer))
}

fn sequence_advanced(previous: u32, current: u32) -> bool {
    let delta = current.wrapping_sub(previous);
    delta != 0 && delta < (1 << 31)
}


struct OutputPlan {
    connector: connector::Handle,
    crtc: crtc::Handle,
    plane: plane::Handle,
    mode: drm::control::Mode,
    candidate: ModeCandidate,
    /// Takeover only: the previous DRM master's state that a plain modeset
    /// would keep (cursor/overlay planes on our CRTC, primary rotation).
    takeover: Option<TakeoverCleanup>,
}

struct TakeoverCleanup {
    detach_planes: Vec<plane::Handle>,
}

/// Planes other than `primary` still attached to `crtc`, for example a
/// cursor or overlay left by fbcon, a greeter or a compositor on another VT.
fn planes_to_detach<P: Copy + PartialEq, C: Copy + PartialEq>(crtc: C, primary: P, planes: &[(P, Option<C>)]) -> Vec<P> {
    planes.iter()
        .filter(|(plane, owner)| *plane != primary && *owner == Some(crtc))
        .map(|(plane, _)| *plane)
        .collect()
}

/// `wanted` picks that exact display mode (a resume or a requested mode
/// change) instead of the default policy, and fails if it is not offered.
fn select_output(device: &ProbeDevice, name: &str, verify: bool, connector_id: Option<u32>, wanted: Option<&Mode>) -> io::Result<OutputPlan> {
    let resources = device.resource_handles()?;
    if verify {
        // Do not overwrite an existing virtual desktop, even on VKMS.
        for &handle in resources.crtcs() {
            let info = device.get_crtc(handle)?;
            if info.mode().is_some() || info.framebuffer().is_some() {
                return Err(invalid("KMS device must have no active CRTC"));
            }
        }
        for handle in device.plane_handles()? {
            let info = device.get_plane(handle)?;
            if info.crtc().is_some() || info.framebuffer().is_some() {
                return Err(invalid("KMS device must have no active plane"));
            }
        }
    }
    let mut target = None;
    // `auto` skips non-desktop displays (VR headsets) and takes the first of
    // them only when no desktop display is connected at all.
    let mut skipped_non_desktop = None;
    let mut occupied = Vec::new();
    let mut other_crtcs = Vec::new();
    for &handle in resources.connectors() {
        let info = device.get_connector(handle, false)?;
        let current = match info.current_encoder() {
            Some(encoder) => device.get_encoder(encoder)?.crtc(),
            None => None,
        };
        if let Some(crtc) = current {
            if verify {
                return Err(invalid("KMS device must have no attached connector"));
            }
            occupied.push(crtc);
        }
        let auto_candidate = connector_id.is_none() && name == "auto" && info.state() == connector::State::Connected;
        let non_desktop = auto_candidate && connector_is_non_desktop(device, handle);
        let matched = connector_id.map_or_else(
            || {
                if name == "auto" {
                    target.is_none() && auto_candidate && !non_desktop
                } else {
                    format!("{}-{}", info.interface().as_str(), info.interface_id()) == name
                }
            },
            |id| u32::from(handle) == id,
        );
        if matched {
            target = Some((info, current));
        } else if non_desktop && skipped_non_desktop.is_none() {
            skipped_non_desktop = Some((info, current));
        } else if let Some(crtc) = current {
            other_crtcs.push(crtc);
        }
    }
    let (info, current) = match (target, skipped_non_desktop) {
        (Some(target), skipped) => {
            if let Some((_, Some(crtc))) = skipped {
                other_crtcs.push(crtc);
            }
            target
        }
        (None, Some(skipped)) => {
            tracing::info!(connector = %connector_name(&skipped.0), "only a non-desktop display is connected; using it as the desktop output");
            skipped
        }
        (None, None) => return Err(invalid(format!("unknown connector {name}"))),
    };
    if info.state() != connector::State::Connected {
        return Err(invalid("connector is not connected"));
    }
    let valid_modes: Vec<_> = info.modes().iter().filter_map(|mode| {
        ModeCandidate::from_drm(mode).map(|candidate| (mode, candidate))
    }).collect();
    let candidates: Vec<_> = valid_modes.iter().map(|(_, candidate)| *candidate).collect();
    let index = match wanted {
        Some(wanted) => valid_modes.iter().position(|(mode, _)| **mode == *wanted)
            .ok_or_else(|| invalid("requested display mode is not offered"))?,
        None => choose_mode(&candidates).ok_or_else(|| invalid("no valid display mode"))?,
    };
    let (mode, candidate) = valid_modes[index];
    if i32::try_from(candidate.refresh).is_err() {
        return Err(invalid("mode refresh exceeds signed Wayland range"));
    }
    // Limit memory allocated by this diagnostic even for malformed EDIDs.
    if u64::from(candidate.width) * u64::from(candidate.height) > MAX_MODE_PIXELS {
        return Err(invalid("test framebuffer exceeds the 64-megapixel diagnostic limit"));
    }

    let mut possible = Vec::new();
    for &encoder in info.encoders() {
        possible.extend(resources.filter_crtcs(device.get_encoder(encoder)?.possible_crtcs()));
    }
    // Do not plan to take a CRTC already serving another connector.
    let mut selected = current.filter(|crtc| possible.contains(crtc) && !other_crtcs.contains(crtc));
    if selected.is_none() {
        for &crtc in &possible {
            if !occupied.contains(&crtc) && device.get_crtc(crtc)?.mode().is_none() {
                selected = Some(crtc);
                break;
            }
        }
    }
    let crtc = selected.ok_or_else(|| invalid("no unshared compatible CRTC"))?;
    let mut primary = None;
    for handle in device.plane_handles()? {
        let plane = device.get_plane(handle)?;
        if plane.crtc().is_some_and(|owner| owner != crtc)
            || !resources.filter_crtcs(plane.possible_crtcs()).contains(&crtc)
            || !plane.formats().contains(&(DrmFourcc::Xrgb8888 as u32))
            || !is_primary(device, handle)?
        {
            continue;
        }
        primary = Some(handle);
        if plane.crtc() == Some(crtc) {
            break;
        }
    }
    let plane = primary.ok_or_else(|| invalid("no compatible XRGB8888 primary plane"))?;
    // `verify` already refused any active plane, so only a takeover can
    // inherit planes from the previous master.
    let takeover = if verify {
        None
    } else {
        let mut owners = Vec::new();
        for handle in device.plane_handles()? {
            owners.push((handle, device.get_plane(handle)?.crtc()));
        }
        Some(TakeoverCleanup { detach_planes: planes_to_detach(crtc, plane, &owners) })
    };
    Ok(OutputPlan { connector: info.handle(), crtc, plane, mode: *mode, candidate, takeover })

}


/// Unit-capacity max flow: connector -> CRTC in -> CRTC out -> plane.
/// The split CRTC vertex prevents two connectors from sharing one CRTC,
/// even if they could use different planes. Residual paths can reassign
/// both flexible connectors and planes; independent greedy matching cannot.
pub(crate) fn assign_output_paths(
    connector_crtcs: &[Vec<usize>], crtc_planes: &[Vec<usize>], plane_count: usize,
) -> Option<Vec<(usize, usize)>> {
    let nc = connector_crtcs.len();
    let nr = crtc_planes.len();
    if nc == 0 || nc > 8 || nr > 64 || plane_count > 64 { return None; }
    let source = 0;
    let connectors = 1;
    let cin = connectors + nc;
    let cout = cin + nr;
    let planes = cout + nr;
    let sink = planes + plane_count;
    let n = sink + 1;
    let mut residual = vec![vec![0u8; n]; n];
    for (i, choices) in connector_crtcs.iter().enumerate() {
        residual[source][connectors+i] = 1;
        for &r in choices {
            if r < nr { residual[connectors+i][cin+r] = 1; }
        }
    }
    for (r, choices) in crtc_planes.iter().enumerate() {
        residual[cin+r][cout+r] = 1;
        for &p in choices {
            if p < plane_count { residual[cout+r][planes+p] = 1; }
        }
    }
    for p in 0..plane_count { residual[planes+p][sink] = 1; }
    for _ in 0..nc {
        let mut previous = vec![None; n];
        previous[source] = Some(source);
        let mut queue = VecDeque::from([source]);
        while let Some(u) = queue.pop_front() {
            if u == sink { break; }
            for v in 0..n {
                if residual[u][v] != 0 && previous[v].is_none() {
                    previous[v] = Some(u);
                    queue.push_back(v);
                }
            }
        }
        previous[sink]?;
        let mut v = sink;
        while v != source {
            let u = previous[v]?;
            residual[u][v] -= 1;
            residual[v][u] += 1;
            v = u;
        }
    }
    (0..nc).map(|i| {
        let r = (0..nr).find(|&r| residual[cin+r][connectors+i] != 0)?;
        let p = (0..plane_count).find(|&p| residual[planes+p][cout+r] != 0)?;
        Some((r,p))
    }).collect()
}

fn plan_multi(device: &ProbeDevice, names: &[String]) -> io::Result<Vec<OutputPlan>> {
    if !(2..=8).contains(&names.len()) || names.iter().any(|name| name.is_empty())
        || names.iter().collect::<HashSet<_>>().len() != names.len() {
        return Err(invalid("provide 2 to 8 distinct connector names"));
    }
    let resources = device.resource_handles()?;
    if resources.crtcs().len() > 64 { return Err(invalid("too many CRTCs")); }
    // Diagnostic only: avoid touching resources of an existing desktop.
    for &handle in resources.crtcs() {
        let info = device.get_crtc(handle)?;
        if info.mode().is_some() || info.framebuffer().is_some() {
            return Err(invalid("multi-output test requires an idle DRM device"));
        }
    }
    let mut primary = Vec::new();
    let mut crtc_planes = vec![Vec::new(); resources.crtcs().len()];
    for handle in device.plane_handles()? {
        let info = device.get_plane(handle)?;
        if info.crtc().is_some() || info.framebuffer().is_some() {
            return Err(invalid("multi-output test requires idle planes"));
        }
        if !is_primary(device, handle)? || !info.formats().contains(&(DrmFourcc::Xrgb8888 as u32)) { continue; }
        if primary.len() == 64 { return Err(invalid("too many primary planes")); }
        let compatible = resources.filter_crtcs(info.possible_crtcs());
        for (index, crtc) in resources.crtcs().iter().enumerate() {
            if compatible.contains(crtc) { crtc_planes[index].push(primary.len()); }
        }
        primary.push(handle);
    }
    let mut connectors = HashMap::new();
    for &handle in resources.connectors() {
        let info = device.get_connector(handle, false)?;
        if let Some(encoder) = info.current_encoder() {
            if device.get_encoder(encoder)?.crtc().is_some() {
                return Err(invalid("multi-output test requires unattached connectors"));
            }
        }
        let name = format!("{}-{}", info.interface().as_str(), info.interface_id());
        if names.contains(&name) {
            if connectors.insert(name, info).is_some() { return Err(invalid("ambiguous connector name")); }
        }
    }
    let mut modes = Vec::new();
    let mut connector_crtcs = Vec::new();
    let mut pixels = 0u64;
    for name in names {
        let info = connectors.remove(name).ok_or_else(|| invalid(format!("unknown connector {name}")))?;
        if info.state() != connector::State::Connected { return Err(invalid(format!("{name} disconnected"))); }
        let valid: Vec<_> = info.modes().iter().filter_map(|mode| ModeCandidate::from_drm(mode).map(|c| (*mode,c))).collect();
        let candidates: Vec<_> = valid.iter().map(|(_,c)| *c).collect();
        let index = choose_mode(&candidates).ok_or_else(|| invalid(format!("{name}: no valid mode")))?;
        let (mode, candidate) = valid[index];
        if i32::try_from(candidate.refresh).is_err() { return Err(invalid("invalid mode refresh")); }
        pixels += u64::from(candidate.width) * u64::from(candidate.height);
        if pixels > 32 * 1024 * 1024 { return Err(invalid("multi-output total exceeds 32 megapixels")); }
        let mut possible = Vec::new();
        for &encoder in info.encoders() {
            let compatible = resources.filter_crtcs(device.get_encoder(encoder)?.possible_crtcs());
            for (i, crtc) in resources.crtcs().iter().enumerate() {
                if compatible.contains(crtc) { possible.push(i); }
            }
        }
        possible.sort_unstable();
        possible.dedup();
        connector_crtcs.push(possible);
        modes.push((info.handle(), mode, candidate));
    }
    let paths = assign_output_paths(&connector_crtcs, &crtc_planes, primary.len())
        .ok_or_else(|| invalid("no disjoint connector/CRTC/primary plane assignment"))?;
    Ok(modes.into_iter().zip(paths).map(|((connector,mode,candidate),(r,p))|
        OutputPlan { connector, crtc: resources.crtcs()[r], plane: primary[p], mode, candidate, takeover: None }).collect())
}

/// Simultaneous TEST_ONLY for the complete set, including shared driver
/// constraints such as encoder routing and display bandwidth. Never applies
/// the request, and never explicitly takes DRM master.
pub fn test_multi_atomic(path: &Path, names: &[String]) -> io::Result<()> {
    check_multi_atomic(path, names, false)
}

/// Real combined modeset and independent page flips only on an idle VKMS
/// device. No physical display is ever modified by this diagnostic.
pub fn verify_multi_vkms(path: &Path, names: &[String]) -> io::Result<()> {
    check_multi_atomic(path, names, true)
}

fn check_multi_atomic(path: &Path, names: &[String], verify: bool) -> io::Result<()> {
    let device = ProbeDevice(File::options().read(true).write(true)
        .custom_flags(OFlags::NONBLOCK.bits() as i32).open(path)?);
    if verify && !is_virtual_test_driver(device.get_driver()?.name()) {
        return Err(invalid("real multi-output flips are restricted to vkms"));
    }
    device.set_client_capability(ClientCapability::Atomic, true)?;
    let plans = plan_multi(&device, names)?;
    let mut buffers = Vec::new();
    let mut blobs = Vec::new();
    let mut front = Vec::new();
    let mut back = Vec::new();
    let mut active = false;
    let mut disable = AtomicModeReq::new();
    let result: io::Result<()> = (|| {
        let mut request = AtomicModeReq::new();
        for plan in &plans {
            let size = (u32::from(plan.candidate.width), u32::from(plan.candidate.height));
            let buffer = ScanoutBuffer::allocate(&device, size)?;
            let fb = buffer.fb;
            front.push(fb);
            buffers.push(buffer);
            let blob = device.create_property_blob(&plan.mode)?;
            blobs.push(blob.as_blob().ok_or_else(|| invalid("invalid mode blob"))?);
            append_modeset(&device, &mut request, plan.connector, plan.crtc, plan.plane, size, fb, blob)?;
            if verify {
                let mut buffer = ScanoutBuffer::allocate(&device, size)?;
                back.push(buffer.fb);
                // Keep allocated storage owned by the cleanup path even if
                // mapping fails. Distinct pixels on the second framebuffer.
                let filled = match &mut buffer.buffer {
                    ScanoutStorage::Dumb(dumb) => device.map_dumb_buffer(dumb).map(|mut map| map.as_mut().fill(0x80)),
                    #[cfg(feature = "native-session")]
                    ScanoutStorage::Gbm(_) => Err(invalid("unexpected GBM diagnostic buffer")),
                };
                buffers.push(buffer);
                filled?;
                append_disable(&device, &mut disable, plan.connector, plan.crtc, plan.plane)?;
            }
        }
        device.atomic_commit(AtomicCommitFlags::TEST_ONLY | AtomicCommitFlags::ALLOW_MODESET, request.clone())?;
        if verify {
            device.atomic_commit(AtomicCommitFlags::ALLOW_MODESET, request)?;
            active = true;
            let mut previous = HashMap::new();
            for targets in [&back, &front, &back] {
                let mut pending = HashMap::new();
                // Submit independent nonblocking flips before waiting for
                // any output. Each CRTC has its own completion and sequence.
                for (plan, &fb) in plans.iter().zip(targets) {
                    let mut request = AtomicModeReq::new();
                    add_property(&device, &mut request, plan.plane, "FB_ID", property::Value::Framebuffer(Some(fb)))?;
                    device.atomic_commit(AtomicCommitFlags::NONBLOCK | AtomicCommitFlags::PAGE_FLIP_EVENT, request)?;
                    pending.insert(plan.crtc, (plan.plane, fb));
                }
                wait_multi_flips(&device, &mut pending, &mut previous)?;
            }
        }
        for (name, plan) in names.iter().zip(&plans) {
            let c = plan.candidate;
            println!("{name}: {}x{} @ {}.{:03} Hz, {:?}, {:?}", c.width, c.height, c.refresh/1000, c.refresh%1000, plan.crtc, plan.plane);
        }
        Ok(())
    })();
    if active {
        if let Err(err) = device.atomic_commit(AtomicCommitFlags::ALLOW_MODESET, disable) {
            // Do not explicitly destroy buffers which may still be scanned
            // out. Close this DRM file and report the cleanup failure.
            eprintln!("multi-output VKMS disable failed: {err}");
            return result.and(Err(err));
        }
    }
    let mut cleanup = Ok(());
    for blob in blobs {
        cleanup = cleanup.and(device.destroy_property_blob(blob));
    }
    for buffer in buffers { buffer.destroy(&device); }
    result.and(cleanup)?;
    if verify {
        println!("Combined VKMS modeset, independent page flips and disable passed: {} outputs", plans.len());
    } else {
        println!("Combined atomic TEST_ONLY passed: {} outputs (not applied)", plans.len());
    }
    Ok(())
}

fn wait_multi_flips(
    device: &ProbeDevice,
    pending: &mut HashMap<crtc::Handle, (plane::Handle, framebuffer::Handle)>,
    previous: &mut HashMap<crtc::Handle, (u32, Duration)>,
) -> io::Result<()> {
    let deadline = Instant::now() + Duration::from_secs(3);
    while !pending.is_empty() {
        let remaining = deadline.saturating_duration_since(Instant::now());
        if remaining.is_zero() { return Err(io::Error::new(io::ErrorKind::TimedOut, "missing output completion")); }
        let timeout = Timespec { tv_sec: remaining.as_secs() as _, tv_nsec: remaining.subsec_nanos() as _ };
        let mut fds = [PollFd::new(device, PollFlags::IN)];
        match poll(&mut fds, Some(&timeout)) {
            Ok(0) => return Err(io::Error::new(io::ErrorKind::TimedOut, "multi-output page flip timed out")),
            Ok(_) => {}
            Err(err) if err == smithay::reexports::rustix::io::Errno::INTR => continue,
            Err(err) => return Err(err.into()),
        }
        if fds[0].revents().intersects(PollFlags::ERR | PollFlags::HUP | PollFlags::NVAL) {
            return Err(io::Error::other("multi-output DRM event source lost"));
        }
        if !fds[0].revents().contains(PollFlags::IN) { continue; }
        let mut bytes = [0u8; 1024];
        let count = match (&device.0).read(&mut bytes) {
            Ok(0) => return Err(io::Error::new(io::ErrorKind::UnexpectedEof, "DRM event stream closed")),
            Ok(count) => count,
            Err(err) if matches!(err.kind(), io::ErrorKind::Interrupted | io::ErrorKind::WouldBlock) => continue,
            Err(err) => return Err(err),
        };
        for event in drm::control::Events::with_event_buf(bytes, count) {
            let Event::PageFlip(event) = event else { continue; };
            let Some(&(plane, fb)) = pending.get(&event.crtc) else { continue; };
            if let Some(&(last, timestamp)) = previous.get(&event.crtc) {
                if !sequence_advanced(last, event.frame) || event.duration <= timestamp {
                    return Err(io::Error::other("non-advancing output completion"));
                }
            }
            if device.get_plane(plane)?.framebuffer() != Some(fb) {
                return Err(io::Error::other("multi-output framebuffer mismatch"));
            }
            previous.insert(event.crtc, (event.frame, event.duration));
            pending.remove(&event.crtc);
            println!("VKMS {:?}: sequence={} timestamp={:?}", event.crtc, event.frame, event.duration);
        }
    }
    Ok(())
}

fn modeset_request(
    device: &ProbeDevice, connector: connector::Handle, crtc: crtc::Handle,
    plane: plane::Handle, size: (u32, u32), framebuffer: framebuffer::Handle,
    blob: property::Value<'_>,
) -> io::Result<AtomicModeReq> {
    let mut request = AtomicModeReq::new();
    append_modeset(device, &mut request, connector, crtc, plane, size, framebuffer, blob)?;
    Ok(request)
}

#[allow(clippy::too_many_arguments)]
fn append_modeset(
    device: &ProbeDevice, request: &mut AtomicModeReq, connector: connector::Handle, crtc: crtc::Handle,
    plane: plane::Handle, size: (u32, u32), framebuffer: framebuffer::Handle,
    blob: property::Value<'_>,
) -> io::Result<()> {
    add_property(device, request, connector, "CRTC_ID", property::Value::CRTC(Some(crtc)))?;
    add_property(device, request, crtc, "MODE_ID", blob)?;
    add_property(device, request, crtc, "ACTIVE", property::Value::Boolean(true))?;
    add_property(device, request, plane, "FB_ID", property::Value::Framebuffer(Some(framebuffer)))?;
    add_property(device, request, plane, "CRTC_ID", property::Value::CRTC(Some(crtc)))?;
    for (name, value) in [
        ("SRC_X", 0), ("SRC_Y", 0),
        ("SRC_W", u64::from(size.0) << 16), ("SRC_H", u64::from(size.1) << 16),
        ("CRTC_W", u64::from(size.0)), ("CRTC_H", u64::from(size.1)),
    ] {
        add_property(device, request, plane, name, property::Value::UnsignedRange(value))?;
    }
    for name in ["CRTC_X", "CRTC_Y"] {
        add_property(device, request, plane, name, property::Value::SignedRange(0))?;
    }
    Ok(())
}

/// Detach inherited planes and reset the primary plane's rotation in the
/// same modeset, so a takeover starts from a known state rather than a
/// cursor or rotation that the previous DRM master left behind.
fn append_takeover_cleanup(device: &ProbeDevice, request: &mut AtomicModeReq, primary: plane::Handle, takeover: &TakeoverCleanup) -> io::Result<()> {
    for &plane in &takeover.detach_planes {
        add_property(device, request, plane, "FB_ID", property::Value::Framebuffer(None))?;
        add_property(device, request, plane, "CRTC_ID", property::Value::CRTC(None))?;
    }
    // Optional property; the raw value 1 is DRM_MODE_ROTATE_0.
    if let Ok(rotation) = property_handle(device, primary, "rotation") {
        request.add_property(primary, rotation, property::Value::UnsignedRange(1));
    }
    Ok(())
}

fn disable_request(device: &ProbeDevice, connector: connector::Handle, crtc: crtc::Handle, plane: plane::Handle) -> io::Result<AtomicModeReq> {
    let mut disable = AtomicModeReq::new();
    append_disable(device, &mut disable, connector, crtc, plane)?;
    Ok(disable)
}

fn append_disable(device: &ProbeDevice, disable: &mut AtomicModeReq, connector: connector::Handle, crtc: crtc::Handle, plane: plane::Handle) -> io::Result<()> {
    add_property(device, disable, plane, "FB_ID", property::Value::Framebuffer(None))?;
    add_property(device, disable, plane, "CRTC_ID", property::Value::CRTC(None))?;
    add_property(device, disable, connector, "CRTC_ID", property::Value::CRTC(None))?;
    add_property(device, disable, crtc, "ACTIVE", property::Value::Boolean(false))?;
    add_property(device, disable, crtc, "MODE_ID", property::Value::Blob(0))?;

    Ok(())
}

#[cfg(feature = "native-session")]
use smithay::{
    backend::{
        allocator::{dmabuf::AsDmabuf, gbm::{GbmAllocator, GbmBuffer}},
        renderer::{gles::GlesRenderer, Bind, Frame, Renderer},
    },
    reexports::drm::{buffer::PlanarBuffer, control::FbCmd2Flags},
    utils::{Rectangle, Transform},
};

enum ScanoutStorage {
    Dumb(DumbBuffer),
    #[cfg(feature = "native-session")]
    Gbm(GbmBuffer),
}

struct ScanoutBuffer {
    buffer: ScanoutStorage,
    fb: framebuffer::Handle,
}

impl ScanoutBuffer {
    fn allocate(device: &ProbeDevice, size: (u32, u32)) -> io::Result<Self> {
        let mut buffer = device.create_dumb_buffer(size, DrmFourcc::Xrgb8888, 32)?;
        let result = (|| {
            device.map_dumb_buffer(&mut buffer)?.as_mut().fill(0);
            device.add_framebuffer(&buffer, 24, 32)
        })();
        match result {
            Ok(fb) => Ok(Self { buffer: ScanoutStorage::Dumb(buffer), fb }),
            Err(err) => {
                let _ = device.destroy_dumb_buffer(buffer);
                Err(err)
            }
        }
    }

    #[cfg(feature = "native-session")]
    fn allocate_gbm(device: &ProbeDevice, allocator: &mut GbmAllocator<File>, size: (u32, u32), modifier: Modifier) -> io::Result<Self> {
        let buffer = crate::gbm_scanout::allocate(allocator, size, modifier)?;
        let flags = if PlanarBuffer::modifier(&buffer).is_some() { FbCmd2Flags::MODIFIERS } else { FbCmd2Flags::empty() };
        let fb = device.add_planar_framebuffer(&buffer, flags)?;
        Ok(Self { buffer: ScanoutStorage::Gbm(buffer), fb })
    }

    /// Export the exact scanout storage, not a second allocation. Dumb
    /// buffers are single-plane linear XRGB8888; the kernel supplies pitch.
    fn export(&self, device: &ProbeDevice) -> io::Result<Dmabuf> {
        let buffer = match &self.buffer {
            ScanoutStorage::Dumb(buffer) => buffer,
            #[cfg(feature = "native-session")]
            ScanoutStorage::Gbm(buffer) => return buffer.export().map_err(io::Error::other),
        };
        let (width, height) = buffer.size();
        let fd = device.buffer_to_prime_fd(
            buffer.handle(), (OFlags::CLOEXEC | OFlags::RDWR).bits(),
        )?;
        let mut builder = Dmabuf::builder(
            (width as i32, height as i32), DrmFourcc::Xrgb8888, Modifier::Linear, DmabufFlags::empty(),
        );
        if !builder.add_plane(fd, 0, 0, buffer.pitch()) {
            return Err(invalid("cannot attach scanout DMA-BUF plane"));
        }
        builder.build().ok_or_else(|| invalid("empty scanout DMA-BUF"))
    }

    fn destroy(self, device: &ProbeDevice) {
        if let Err(err) = device.destroy_framebuffer(self.fb) {
            tracing::warn!(%err, "VKMS framebuffer cleanup failed");
        }
        match self.buffer {
            ScanoutStorage::Dumb(buffer) => {
                if let Err(err) = device.destroy_dumb_buffer(buffer) {
                    tracing::warn!(%err, "KMS dumb buffer cleanup failed");
                }
            }
            #[cfg(feature = "native-session")]
            ScanoutStorage::Gbm(buffer) => drop(buffer),
        }
    }
}

/// Copy packed XRGB8888 rows to a possibly padded KMS framebuffer. Validate
/// all lengths before writing anything, including the last row's padding.
fn copy_rows(source: &[u8], destination: &mut [u8], width: usize, height: usize, pitch: usize) -> io::Result<()> {
    let row = width.checked_mul(4).ok_or_else(|| invalid("row overflow"))?;
    let source_len = row.checked_mul(height).ok_or_else(|| invalid("source size overflow"))?;
    let destination_len = pitch.checked_mul(height).ok_or_else(|| invalid("destination size overflow"))?;
    if width == 0 || height == 0 || pitch < row || source.len() != source_len || destination.len() < destination_len {
        return Err(invalid("incompatible XRGB framebuffer dimensions or stride"));
    }
    for (src, dst) in source.chunks_exact(row).zip(destination[..destination_len].chunks_exact_mut(pitch)) {
        dst[..row].copy_from_slice(src);
        dst[row..].fill(0);
    }
    Ok(())
}

/// Single-output KMS scanout for an idle VKMS test device or an explicit host
/// DRM lease. No VT/session ownership, hotplug, or multi-output support.
/// A failed flip permanently poisons this instance: never overwrite a
/// buffer whose scanout lifetime is uncertain.
#[derive(Clone, Copy, Debug)]
struct PendingFlip {
    buffer: usize,
    deadline: Instant,
}

/// Presentation sequence after the first flip or after a recovery modeset.
/// The first flip reports the kernel's counter; later restarts continue from
/// the last reported value because the counter may have been reset.
fn restart_sequence(previous: u64, sequence: u32) -> u64 {
    if previous == 0 { u64::from(sequence) } else { previous.saturating_add(1) }
}

/// A broker may return another duplicate of an existing kernel DRM file
/// description instead of a brand-new event queue. Discard all pre-existing
/// bytes after the blocking initial modeset and before admitting new flips.
/// Bound the drain so a malfunctioning device cannot hang the event loop.
fn drain_stale_events(mut read: impl FnMut() -> io::Result<usize>) -> io::Result<()> {
    for _ in 0..64 {
        match read() {
            Ok(0) => return Err(io::Error::new(io::ErrorKind::UnexpectedEof, "DRM event stream closed")),
            Ok(_) => {}
            Err(err) if err.kind() == io::ErrorKind::WouldBlock => return Ok(()),
            Err(err) if err.kind() == io::ErrorKind::Interrupted => {}
            Err(err) => return Err(err),
        }
    }
    Err(io::Error::other("DRM event queue failed to become idle"))
}

/// Completion metadata for the exact buffer submitted to KMS.
pub struct FlipCompletion {
    pub sequence: u64,
    pub monotonic_time: Option<Duration>,
}

/// Variable refresh state read from the connector/CRTC properties.
#[derive(Default)]
struct VrrState {
    capable: bool,
    crtc_property: Option<property::Handle>,
    enabled: bool,
}

/// Legacy cursor ioctls drive the driver's cursor plane, also for atomic
/// clients. Absence or any failure leaves the software cursor in charge.
struct HwCursor {
    caps: CursorPlaneCaps,
    buffer: Option<DumbBuffer>,
    /// Identity of the uploaded image; a different key triggers an upload.
    key: Option<u64>,
    visible: bool,
    failed: bool,
}

impl Default for HwCursor {
    fn default() -> Self {
        Self {
            caps: CursorPlaneCaps { has_cursor_plane: false, max_width: 64, max_height: 64 },
            buffer: None, key: None, visible: false, failed: false,
        }
    }
}

fn plane_type(device: &ProbeDevice, handle: plane::Handle) -> Option<u64> {
    for (&id, &value) in device.get_properties(handle).ok()?.iter() {
        if device.get_property(id).ok()?.name().to_bytes() == b"type" {
            return Some(value);
        }
    }
    None
}

impl VrrState {
    fn probe(device: &ProbeDevice, connector: connector::Handle, crtc: crtc::Handle) -> Self {
        let capable = device.get_properties(connector).ok().is_some_and(|set| {
            set.iter().any(|(&id, &value)| value != 0
                && device.get_property(id).is_ok_and(|info| info.name().to_bytes() == b"vrr_capable"))
        });
        let crtc_property = if capable { property_handle(device, crtc, "VRR_ENABLED").ok() } else { None };
        let enabled = crtc_property.is_some() && device.get_properties(crtc).ok().is_some_and(|set| {
            set.iter().any(|(&id, &value)| value != 0
                && device.get_property(id).is_ok_and(|info| info.name().to_bytes() == b"VRR_ENABLED"))
        });
        Self { capable: capable && crtc_property.is_some(), crtc_property, enabled }
    }
}

pub struct VkmsOutput {
    device: ProbeDevice,
    plan: OutputPlan,
    /// The connector's kernel name, such as `HDMI-A-1`, even when the
    /// output was opened with `auto`.
    #[cfg_attr(not(feature = "native-session"), allow(dead_code))]
    connector_name: String,
    /// Display modes that can be requested through output management.
    offered_modes: Vec<Mode>,
    buffers: [Option<ScanoutBuffer>; 2],
    front: usize,
    disable: Option<AtomicModeReq>,
    last_flip: Option<(u32, Duration)>,
    extended_sequence: u64,
    monotonic: bool,
    pending: Option<PendingFlip>,
    poisoned: bool,
    /// The connector went away; the CRTC is off until the display returns.
    parked: bool,
    lease: Option<LeaseSession>,
    vrr: VrrState,
    cursor: HwCursor,
    /// Primary-plane `(fourcc, modifier)` pairs for the direct-scanout planner.
    plane_formats: Vec<(u32, u64)>,
    /// Client buffer on screen through direct scanout, if any.
    client_front: Option<client_scanout::ClientFrame>,
    /// Client buffer of the queued flip, if that flip shows one.
    client_pending: Option<client_scanout::ClientFrame>,
    // Must outlive the GBM buffer objects, including on error unwinding.
    #[cfg(feature = "native-session")]
    gbm_allocator: Option<GbmAllocator<File>>,
    #[cfg(feature = "native-session")]
    seat_device: Option<std::rc::Rc<crate::native_session::SeatDevice>>,
}

impl VkmsOutput {
    pub fn open(path: &Path, name: &str) -> io::Result<Self> {
        let device = ProbeDevice(File::options().read(true).write(true)
            .custom_flags(smithay::reexports::rustix::fs::OFlags::NONBLOCK.bits() as i32)
            .open(path)?);
        if !is_virtual_test_driver(device.get_driver()?.name()) {
            return Err(invalid("live CPU scanout is restricted to vkms"));
        }
        Self::open_device(device, name, None, None, false, #[cfg(feature = "native-session")] None, #[cfg(feature = "native-session")] None, #[cfg(feature = "native-session")] None)
    }

    /// One DRM file description for the entire virtual display device.
    /// All outputs are activated in a single atomic transaction; the
    /// caller must register exactly one reader for the shared event queue.
    pub fn open_multi_vkms(path: &Path, names: &[String]) -> io::Result<Vec<Self>> {
        let device = ProbeDevice(File::options().read(true).write(true)
            .custom_flags(OFlags::NONBLOCK.bits() as i32).open(path)?);
        if !is_virtual_test_driver(device.get_driver()?.name()) {
            return Err(invalid("live multi-output runtime is restricted to vkms"));
        }
        Self::open_multi_device(device, names, #[cfg(feature = "native-session")] None, #[cfg(feature = "native-session")] None)
    }

    #[cfg(feature = "native-session")]
    pub fn open_multi_native(
        session: &smithay::backend::session::libseat::LibSeatSession,
        path: &Path, names: &[String], renderers: &mut [GlesRenderer],
    ) -> Result<Vec<Self>, String> {
        if renderers.len() != names.len() { return Err("one GLES renderer required per output".into()); }
        let (guard, file) = crate::native_session::SeatDevice::open(session, path)?;
        Self::open_multi_device(ProbeDevice(file), names, Some(std::rc::Rc::new(guard)), Some(renderers))
            .map_err(|err| err.to_string())
    }

    fn open_multi_device(
        device: ProbeDevice, names: &[String],
        #[cfg(feature = "native-session")] seat_device: Option<std::rc::Rc<crate::native_session::SeatDevice>>,
        #[cfg(feature = "native-session")] mut renderers: Option<&mut [GlesRenderer]>,
    ) -> io::Result<Vec<Self>> {
        device.set_client_capability(ClientCapability::Atomic, true)?;
        let plans = plan_multi(&device, names)?;
        let monotonic = device.get_driver_capability(DriverCapability::MonotonicTimestamp).unwrap_or(0) != 0;
        let mut outputs = Vec::with_capacity(plans.len());
        let mut blobs = Vec::new();
        let mut disables = Vec::new();
        let result = (|| {
            let mut front = AtomicModeReq::new();
            let mut back = AtomicModeReq::new();
            for plan in plans {
                let size = (u32::from(plan.candidate.width), u32::from(plan.candidate.height));
                let info = device.get_connector(plan.connector, false)?;
                let connector_name = connector_name(&info);
                let offered_modes = offered_modes(&info);
                let mut output = Self {
                    device: ProbeDevice(device.0.try_clone()?), plan, connector_name, offered_modes,
                    buffers: [None, None], front: 0, disable: None,
                    last_flip: None, extended_sequence: 0, monotonic, pending: None,
                    poisoned: false, parked: false, lease: None, vrr: VrrState::default(), cursor: HwCursor::default(), plane_formats: Vec::new(), client_front: None, client_pending: None,
                    #[cfg(feature = "native-session")]
                    seat_device: seat_device.clone(),
                    #[cfg(feature = "native-session")]
                    gbm_allocator: None,
                };
                output.probe_features();
                #[cfg(feature = "native-session")]
                if let Some(renderers) = renderers.as_deref_mut() {
                    output.prepare_gbm(&mut renderers[outputs.len()], size)?;
                }
                if output.buffers[0].is_none() {
                    for slot in &mut output.buffers {
                        *slot = Some(ScanoutBuffer::allocate(&output.device, size)?);
                    }
                }
                let plan = &output.plan;
                let blob = device.create_property_blob(&plan.mode)?;
                blobs.push(blob.as_blob().ok_or_else(|| invalid("invalid mode blob"))?);
                let fb = |i: usize| output.buffers[i].as_ref().map(|b| b.fb).ok_or_else(|| invalid("missing scanout buffer"));
                append_modeset(&device, &mut front, plan.connector, plan.crtc, plan.plane, size, fb(0)?, blob)?;
                append_modeset(&device, &mut back, plan.connector, plan.crtc, plan.plane, size, fb(1)?, blob)?;
                disables.push(disable_request(&device, plan.connector, plan.crtc, plan.plane)?);
                outputs.push(output);
            }
            device.atomic_commit(AtomicCommitFlags::TEST_ONLY | AtomicCommitFlags::ALLOW_MODESET, front.clone())?;
            device.atomic_commit(AtomicCommitFlags::TEST_ONLY | AtomicCommitFlags::ALLOW_MODESET, back)?;
            if outputs.iter().any(|output| !output.session_active()) {
                return Err(invalid("native session became inactive before combined modeset"));
            }
            device.atomic_commit(AtomicCommitFlags::ALLOW_MODESET, front)?;
            // Arm cleanup immediately after a successful combined commit.
            for (output, disable) in outputs.iter_mut().zip(disables) {
                output.disable = Some(disable);
            }
            let mut bytes = [0u8; 1024];
            drain_stale_events(|| (&device.0).read(&mut bytes))
        })();
        let mut cleanup = Ok(());
        for blob in blobs {
            cleanup = cleanup.and(device.destroy_property_blob(blob));
        }
        result.and(cleanup)?;
        Ok(outputs)
    }

    pub fn open_leased(socket: &Path, name: &str) -> Result<Self, String> {
        let (lease, file, connector_id) = LeaseSession::acquire(socket, name)?;
        let flags = smithay::reexports::rustix::fs::fcntl_getfl(&file).map_err(|err| err.to_string())?;
        smithay::reexports::rustix::fs::fcntl_setfl(&file, flags | OFlags::NONBLOCK).map_err(|err| err.to_string())?;
        Self::open_device(ProbeDevice(file), name, Some(connector_id), Some(lease), false, #[cfg(feature = "native-session")] None, #[cfg(feature = "native-session")] None, #[cfg(feature = "native-session")] None).map_err(|err| err.to_string())
    }

    #[cfg(feature = "native-session")]
    pub fn open_native(session: &smithay::backend::session::libseat::LibSeatSession, path: &Path, name: &str, gbm_renderer: Option<&mut GlesRenderer>, expected_mode: Option<drm::control::Mode>, allow_active_takeover: bool) -> Result<Self, String> {
        let (guard, file) = crate::native_session::SeatDevice::open(session, path)?;
        let output = Self::open_device(ProbeDevice(file), name, None, None, allow_active_takeover, Some(std::rc::Rc::new(guard)), gbm_renderer, expected_mode).map_err(|err| err.to_string())?;
        let mut bytes = [0u8; 1024];
        drain_stale_events(|| (&output.device.0).read(&mut bytes)).map_err(|err| err.to_string())?;
        Ok(output)
    }

    /// Light up one more display on the GPU that `primary` already drives.
    /// The new output shares the primary's DRM file description, so its
    /// page-flip events arrive on the primary's single reader, and it keeps
    /// the same libseat device alive. Only idle CRTCs and planes, or the
    /// connector's own CRTC when no other output uses it, are taken; the
    /// outputs already lit are never touched. The shared event queue is not
    /// drained here because it may hold the primary's pending completion.
    #[cfg(feature = "native-session")]
    pub fn open_native_extra(primary: &VkmsOutput, name: &str, gbm_renderer: Option<&mut GlesRenderer>,
        expected_mode: Option<drm::control::Mode>) -> Result<Self, String> {
        let seat_device = primary.seat_device.clone().ok_or("extra outputs need a native primary output")?;
        if !seat_device.is_active() {
            return Err("native session inactive".into());
        }
        if name == "auto" || name == primary.connector_name {
            return Err(format!("connector {name} is already driven by the primary output"));
        }
        let file = primary.device.0.try_clone().map_err(|err| err.to_string())?;
        // Never touches the outputs already lit: the planner refuses a CRTC
        // that another connector is using, and the takeover cleanup only
        // detaches planes left on the CRTC chosen for this connector (for
        // example by fbcon or another VT before a resume).
        Self::open_device(ProbeDevice(file), name, None, None, true, Some(seat_device), gbm_renderer, expected_mode)
            .map_err(|err| format!("{name}: {err}"))
    }

    fn open_device(device: ProbeDevice, name: &str, connector_id: Option<u32>, lease: Option<LeaseSession>, allow_active_takeover: bool,
        #[cfg(feature = "native-session")] seat_device: Option<std::rc::Rc<crate::native_session::SeatDevice>>,
        #[cfg(feature = "native-session")] gbm_renderer: Option<&mut GlesRenderer>,
        #[cfg(feature = "native-session")] expected_mode: Option<drm::control::Mode>) -> io::Result<Self> {
        device.set_client_capability(ClientCapability::Atomic, true)?;
        #[cfg(feature = "native-session")]
        let wanted = expected_mode.as_ref();
        #[cfg(not(feature = "native-session"))]
        let wanted: Option<&Mode> = None;
        let plan = select_output(&device, name, !allow_active_takeover, connector_id, wanted)?;
        #[cfg(feature = "native-session")]
        if expected_mode.is_some_and(|mode| mode != plan.mode) {
            return Err(invalid("native resume requires unchanged display mode"));
        }
        if let Some(id) = connector_id {
            // Independently verify the kernel lease grants exactly the
            // requested connector and includes our chosen CRTC/plane.
            let resources = drm::control::get_lease(&device)?;
            if resources.connectors.len() != 1
                || u32::from(plan.connector) != id
                || !resources.connectors.contains(&plan.connector)
                || !resources.crtcs.contains(&plan.crtc)
                || !resources.planes.contains(&plan.plane)
            {
                return Err(invalid("DRM lease does not cover exactly the requested output"));
            }
        }
        let monotonic = device.get_driver_capability(DriverCapability::MonotonicTimestamp).unwrap_or(0) != 0;
        let size = (u32::from(plan.candidate.width), u32::from(plan.candidate.height));
        let info = device.get_connector(plan.connector, false)?;
        let connector_name = connector_name(&info);
        let offered_modes = offered_modes(&info);
        let mut output = Self {
            device, plan, connector_name, offered_modes, buffers: [None, None], front: 0, disable: None,
            last_flip: None, extended_sequence: 0, monotonic, pending: None, poisoned: false, parked: false, lease,
            vrr: VrrState::default(), cursor: HwCursor::default(), plane_formats: Vec::new(), client_front: None, client_pending: None,
            #[cfg(feature = "native-session")]
            seat_device,
            #[cfg(feature = "native-session")]
            gbm_allocator: None,
        };
        output.probe_features();
        #[cfg(feature = "native-session")]
        if let Some(renderer) = gbm_renderer {
            output.prepare_gbm(renderer, size)?;
            output.activate()?;
            return Ok(output);
        }
        for slot in &mut output.buffers {
            *slot = Some(ScanoutBuffer::allocate(&output.device, size)?);
        }
        output.activate()?;
        Ok(output)
    }

    /// Allocate and initialize both candidate buffers before any modeset.
    /// Only retry allocations/binds/TEST_ONLY, never a real modeset failure.
    #[cfg(feature = "native-session")]
    fn prepare_gbm(&mut self, renderer: &mut GlesRenderer, size: (u32, u32)) -> io::Result<()> {
        let formats = <GlesRenderer as Bind<Dmabuf>>::supported_formats(renderer)
            .ok_or_else(|| invalid("EGL does not expose DMA-BUF render formats"))?;
        let candidates = crate::gbm_scanout::candidates(&self.device, self.plan.plane, &formats)?;
        self.gbm_allocator = Some(crate::gbm_scanout::allocator(self.device.0.try_clone()?)?);
        let mut last = None;
        for modifier in candidates {
            let attempt: io::Result<()> = (|| {
                let allocator = self.gbm_allocator.as_mut().ok_or_else(|| invalid("missing GBM allocator"))?;
                for slot in &mut self.buffers {
                    *slot = Some(ScanoutBuffer::allocate_gbm(&self.device, allocator, size, modifier)?);
                }
                let mut images = self.export_targets()?;
                for image in &mut images {
                    let mut target = renderer.bind(image).map_err(|err| io::Error::other(err.to_string()))?;
                    let physical = (size.0 as i32, size.1 as i32).into();
                    let mut frame = renderer.render(&mut target, physical, Transform::Normal).map_err(|err| io::Error::other(err.to_string()))?;
                    frame.clear(crate::render::LOCKED_COLOR, &[Rectangle::from_size(physical)]).map_err(|err| io::Error::other(err.to_string()))?;
                    frame.finish().map_err(|err| io::Error::other(err.to_string()))?.wait().map_err(io::Error::other)?;
                }
                self.commit_mode(true, 0)?;
                self.commit_mode(true, 1)
            })();
            match attempt {
                Ok(()) => {
                    tracing::info!(?modifier, "GBM scanout modifier selected");
                    return Ok(());
                }
                Err(err) => {
                    tracing::warn!(?modifier, %err, "GBM scanout candidate rejected");
                    last = Some(err);
                    for slot in &mut self.buffers {
                        if let Some(buffer) = slot.take() {
                            buffer.destroy(&self.device);
                        }
                    }
                }
            }
        }
        Err(last.unwrap_or_else(|| invalid("no usable GBM scanout candidate")))
    }

    fn commit_mode(&self, test_only: bool, index: usize) -> io::Result<()> {
        let flags = if test_only { AtomicCommitFlags::TEST_ONLY | AtomicCommitFlags::ALLOW_MODESET } else { AtomicCommitFlags::ALLOW_MODESET };
        self.commit_mode_with(flags, index)
    }

    fn commit_mode_with(&self, flags: AtomicCommitFlags, index: usize) -> io::Result<()> {
        if !self.session_active() {
            return Err(io::Error::other("native session inactive"));
        }
        let fb = self.buffers[index].as_ref().ok_or_else(|| invalid("missing initial framebuffer"))?.fb;
        let size = (u32::from(self.plan.candidate.width), u32::from(self.plan.candidate.height));
        let blob = self.device.create_property_blob(&self.plan.mode)?;
        let blob_id = blob.as_blob().ok_or_else(|| invalid("invalid mode blob"))?;
        let result: io::Result<()> = (|| {
            let mut request = modeset_request(&self.device, self.plan.connector, self.plan.crtc, self.plan.plane, size, fb, blob)?;
            if let Some(takeover) = &self.plan.takeover {
                append_takeover_cleanup(&self.device, &mut request, self.plan.plane, takeover)?;
            }
            // Every modeset states the variable refresh setting, so a resume
            // or a recovery cannot silently lose it (or keep one that
            // another compositor left on the CRTC).
            if let Some(handle) = self.vrr.crtc_property.filter(|_| self.vrr.capable) {
                request.add_property(self.plan.crtc, handle, property::Value::Boolean(self.vrr.enabled));
            }
            self.device.atomic_commit(flags, request)
        })();
        result.and(self.device.destroy_property_blob(blob_id))
    }

    fn activate(&mut self) -> io::Result<()> {
        let disable = disable_request(&self.device, self.plan.connector, self.plan.crtc, self.plan.plane)?;
        self.commit_mode(true, 0)?;
        // Install cleanup before the real ioctl. Even a blob-destruction error
        // after a successful commit must not leave the output active.
        self.disable = Some(disable);
        self.commit_mode(false, 0)
    }

    #[cfg(feature = "native-session")]
    pub fn connector_name(&self) -> &str {
        &self.connector_name
    }

    /// Display modes this connector offers, as `((width, height), refresh in mHz)`.
    pub fn offered_mode_specs(&self) -> Vec<((i32, i32), i32)> {
        self.offered_modes.iter().filter_map(ModeCandidate::from_drm).map(|candidate| mode_spec(&candidate)).collect()
    }

    /// The same modes with the display's preferred flag, for picking a mode
    /// after the one in use went away.
    #[cfg(feature = "native-session")]
    pub(crate) fn offered_mode_choices(&self) -> Vec<plan::OfferedMode> {
        self.offered_modes.iter().filter_map(ModeCandidate::from_drm)
            .map(|candidate| plan::OfferedMode { spec: mode_spec(&candidate), preferred: candidate.preferred })
            .collect()
    }

    /// Light the same display with another of its modes. The output is turned
    /// off and opened again on the same DRM file, so page flips keep arriving
    /// on the existing reader. If the new mode cannot be lit, the old one is
    /// restored when possible, and when the display no longer offers the old
    /// one either (it was replugged with other timings), the mode the display
    /// prefers now; the error then carries the restored output.
    #[cfg(feature = "native-session")]
    pub fn switch_mode(self, spec: ((i32, i32), i32), mut gbm_renderer: Option<&mut GlesRenderer>) -> Result<Self, (Option<Self>, String)> {
        if !self.is_native() {
            return Err((Some(self), "only native outputs can change their display mode".into()));
        }
        let Some(wanted) = self.offered_modes.iter().copied()
            .find(|mode| ModeCandidate::from_drm(mode).is_some_and(|candidate| mode_spec(&candidate) == spec))
        else {
            return Err((Some(self), "the display does not offer that mode".into()));
        };
        let original = self.plan.mode;
        let name = self.connector_name.clone();
        let seat_device = self.seat_device.clone();
        let files = self.device.0.try_clone().and_then(|file| Ok((file, self.device.0.try_clone()?, self.device.0.try_clone()?)));
        let (file, fallback, last_resort) = match files {
            Ok(files) => files,
            Err(err) => return Err((Some(self), err.to_string())),
        };
        // Dropping turns the CRTC off and frees the old scanout buffers.
        drop(self);
        match Self::open_device(ProbeDevice(file), &name, None, None, true, seat_device.clone(), gbm_renderer.as_deref_mut(), Some(wanted)) {
            Ok(output) => Ok(output),
            Err(err) => {
                let restored = match Self::open_device(ProbeDevice(fallback), &name, None, None, true, seat_device.clone(), gbm_renderer.as_deref_mut(), Some(original)) {
                    Ok(output) => Ok(output),
                    Err(restore) => {
                        tracing::warn!(output = %name, %restore, "the previous display mode cannot be restored; trying the mode the display prefers");
                        Self::open_device(ProbeDevice(last_resort), &name, None, None, true, seat_device, gbm_renderer, None)
                    }
                };
                if let Err(restore) = &restored {
                    tracing::error!(output = %name, %restore, "restoring a display mode failed");
                }
                Err((restored.ok(), format!("{name}: {err}")))
            }
        }
    }

    /// Scanout buffers come from GBM rather than dumb buffers.
    pub fn uses_gbm(&self) -> bool {
        #[cfg(feature = "native-session")]
        { self.gbm_allocator.is_some() }
        #[cfg(not(feature = "native-session"))]
        { false }
    }

    pub fn is_native(&self) -> bool {
        #[cfg(feature = "native-session")]
        { self.seat_device.is_some() }
        #[cfg(not(feature = "native-session"))]
        { false }
    }

    fn session_active(&self) -> bool {
        #[cfg(feature = "native-session")]
        if let Some(device) = &self.seat_device {
            return device.is_active();
        }
        true
    }

    #[cfg(feature = "native-session")]
    pub fn drm_mode(&self) -> drm::control::Mode {
        self.plan.mode
    }

    /// Ask the kernel to probe the connector again and refresh the modes it
    /// offers, which a replugged display may have changed. A display that
    /// went away is told apart from one that came back without the exact
    /// mode this output was lit with.
    #[cfg(feature = "native-session")]
    pub(crate) fn reprobe_native_connector(&mut self) -> Result<plan::ConnectorStatus, String> {
        if !self.session_active() { return Err("native session inactive".into()); }
        let info = self.device.get_connector(self.plan.connector, true).map_err(|err| err.to_string())?;
        match info.state() {
            connector::State::Disconnected => return Ok(plan::ConnectorStatus::Disconnected),
            connector::State::Unknown => return Err(format!("connection state of {} is unknown", self.connector_name())),
            connector::State::Connected => {}
        }
        self.offered_modes = offered_modes(&info);
        Ok(if info.modes().contains(&self.plan.mode) {
            plan::ConnectorStatus::Ready
        } else {
            plan::ConnectorStatus::ModeMissing
        })
    }

    /// Turn the CRTC off after its display went away. The DRM file, both
    /// scanout buffers and the mode stay, so the same mode can be committed
    /// again when the display returns. Nothing is presented while parked.
    #[cfg(feature = "native-session")]
    pub fn park(&mut self) {
        self.pending = None;
        self.parked = true;
        self.cursor.visible = false;
        self.cursor.key = None;
        if !self.session_active() || (self.poisoned && self.disable.is_none()) { return; }
        let result = disable_request(&self.device, self.plan.connector, self.plan.crtc, self.plan.plane)
            .and_then(|request| self.device.atomic_commit(AtomicCommitFlags::ALLOW_MODESET, request));
        if result.is_ok() {
            self.release_client_frames();
        }
        if let Err(err) = result {
            // Leaving a disconnected CRTC on is harmless; keep the session.
            tracing::warn!(%err, "turning off the disconnected output failed");
        }
    }

    /// Give client buffers back once the plane no longer reads them.
    fn release_client_frames(&mut self) {
        let frames = [self.client_front.take(), self.client_pending.take()];
        client_scanout::release(&self.device, frames);
    }

    pub fn is_parked(&self) -> bool {
        self.parked
    }

    pub fn is_poisoned(&self) -> bool {
        self.poisoned
    }

    /// Give up on a flip that never completed. The buffers may still belong
    /// to the kernel, so the next frame needs a fresh modeset first.
    pub fn abandon_flip(&mut self) {
        if self.pending.take().is_some() {
            self.poisoned = true;
        }
    }

    /// Commit the mode again with the last presented buffer after a failed
    /// flip, a lost completion or a returning display. Non-blocking: if an
    /// earlier commit is still in flight the kernel answers EBUSY and the
    /// caller retries later instead of stalling the event loop.
    pub fn reactivate(&mut self) -> io::Result<()> {
        if self.lease.is_some() && self.disable.is_none() {
            return Err(io::Error::other("revoked DRM lease cannot be reactivated"));
        }
        if self.disable.is_none() {
            return Err(io::Error::other("paused KMS output cannot be reactivated"));
        }
        self.commit_mode_with(AtomicCommitFlags::ALLOW_MODESET | AtomicCommitFlags::NONBLOCK, self.front)?;
        self.pending = None;
        // The modeset put our own front buffer back on the plane.
        self.release_client_frames();
        self.poisoned = false;
        self.parked = false;
        // Vblank counters may restart after a modeset; see `restart_sequence`.
        self.last_flip = None;
        // A modeset may drop the legacy cursor; upload it again when shown.
        self.cursor.visible = false;
        self.cursor.key = None;
        Ok(())
    }

    /// Probe each connector independently so a failed read on one port does
    /// not hide a monitor connected on another.
    #[cfg(feature = "native-session")]
    pub(crate) fn connector_inventory(&self) -> Result<ConnectorInventory, String> {
        if !self.session_active() { return Err("native session inactive".into()); }
        let resources = self.device.resource_handles().map_err(|err| err.to_string())?;
        let mut inventory = ConnectorInventory::default();
        for &handle in resources.connectors() {
            match self.device.get_connector(handle, true) {
                Ok(info) => {
                    let name = connector_name(&info);
                    if connector_is_non_desktop(&self.device, handle) {
                        inventory.non_desktop.insert(name.clone());
                    }
                    inventory.observed.insert(name, info.state());
                }
                Err(err) => {
                    inventory.incomplete = true;
                    tracing::warn!(?handle, %err, "could not read connector during hotplug scan");
                }
            }
        }
        Ok(inventory)
    }

    #[cfg(feature = "native-session")]
    pub fn pause_native(&mut self) {
        self.poisoned = true;
        self.disable = None;
    }

    pub fn is_leased(&self) -> bool {
        self.lease.is_some()
    }

    pub fn lease_event_fd(&self) -> Result<Option<std::os::fd::OwnedFd>, String> {
        self.lease.as_ref().map(LeaseSession::event_fd).transpose()
    }

    pub fn dispatch_lease(&mut self) -> Result<(), String> {
        let lease = self.lease.as_mut().ok_or("no host DRM lease")?;
        if let Err(err) = lease.dispatch() {
            self.poisoned = true;
            // A revoked lease no longer permits a disable commit. Do not
            // attempt to change state that now belongs to the lessor.
            self.disable = None;
            return Err(err);
        }
        Ok(())
    }

    pub fn mode(&self) -> ((i32, i32), i32) {
        ((i32::from(self.plan.candidate.width), i32::from(self.plan.candidate.height)),
            self.plan.candidate.refresh as i32)
    }

    pub fn event_file(&self) -> io::Result<File> {
        self.device.0.try_clone()
    }

    pub fn busy(&self) -> bool {
        self.pending.is_some()
    }

    pub fn timed_out(&self, now: Instant) -> bool {
        self.pending.is_some_and(|flip| now >= flip.deadline)
    }

    pub fn export_targets(&self) -> io::Result<[Dmabuf; 2]> {
        let export = |index: usize| {
            self.buffers[index].as_ref().ok_or_else(|| invalid("missing scanout buffer"))?.export(&self.device)
        };
        Ok([export(0)?, export(1)?])
    }

    /// The compositor may render only into the non-displayed buffer when
    /// no flip is pending. Both buffers belong to KMS during a queued flip.
    pub fn back_index(&self) -> io::Result<usize> {
        if self.poisoned || self.parked || !self.session_active() {
            return Err(io::Error::other("KMS output failed or session inactive; refusing buffer reuse"));
        }
        if self.pending.is_some() {
            return Err(io::Error::new(io::ErrorKind::WouldBlock, "page flip already pending"));
        }
        Ok(1 - self.front)
    }

    /// Submit the already-rendered back buffer with an explicit input fence
    /// when supported. Otherwise wait for rendering before queueing KMS.
    /// The kernel retains its own fence reference after a successful ioctl.
    pub fn present_rendered(&mut self, index: usize, sync: SyncPoint) -> io::Result<()> {
        if self.back_index()? != index {
            return Err(invalid("attempted to present a non-back buffer"));
        }
        let result = self.queue_flip(index, Some(sync));
        self.poison_unless_transient(&result);
        result
    }

    pub fn present(&mut self, pixels: &[u8]) -> io::Result<()> {
        let next = self.back_index()?;
        let result = self.present_inner(next, pixels);
        self.poison_unless_transient(&result);
        result
    }

    /// EBUSY/EINTR leave nothing queued and the same buffers valid; the next
    /// frame simply tries again. Anything else needs a fresh modeset.
    fn poison_unless_transient(&mut self, result: &io::Result<()>) {
        if let Err(err) = result {
            if !crate::backend::kms_recovery::is_transient_commit_error(err) {
                self.poisoned = true;
            }
        }
    }

    fn present_inner(&mut self, next: usize, pixels: &[u8]) -> io::Result<()> {
        let target = self.buffers[next].as_mut().ok_or_else(|| invalid("missing back buffer"))?;
        let buffer = match &mut target.buffer {
            ScanoutStorage::Dumb(buffer) => buffer,
            #[cfg(feature = "native-session")]
            ScanoutStorage::Gbm(_) => return Err(invalid("CPU upload is unavailable for GBM scanout")),
        };
        let pitch = buffer.pitch() as usize;
        let width = usize::from(self.plan.candidate.width);
        let height = usize::from(self.plan.candidate.height);
        {
            let mut map = self.device.map_dumb_buffer(buffer)?;
            copy_rows(pixels, map.as_mut(), width, height, pitch)?;
        }
        self.queue_flip(next, None)
    }

    fn queue_flip(&mut self, next: usize, sync: Option<SyncPoint>) -> io::Result<()> {
        let target = self.buffers[next].as_ref().ok_or_else(|| invalid("missing back buffer"))?;
        let mut request = AtomicModeReq::new();
        add_property(&self.device, &mut request, self.plan.plane, "FB_ID", property::Value::Framebuffer(Some(target.fb)))?;
        // Keep the exported fd alive through the atomic ioctl. If either
        // exporting or the plane property is unavailable, wait explicitly.
        let fence = sync.as_ref().and_then(|sync| {
            let property = property_handle(&self.device, self.plan.plane, "IN_FENCE_FD").ok()?;
            let fd = sync.export()?;
            request.add_property(self.plan.plane, property, property::Value::SignedRange(i64::from(fd.as_raw_fd())));
            Some(fd)
        });
        if fence.is_none() {
            if let Some(sync) = sync.as_ref() {
                sync.wait().map_err(io::Error::other)?;
            }
        }
        self.device.atomic_commit(AtomicCommitFlags::NONBLOCK | AtomicCommitFlags::PAGE_FLIP_EVENT, request)?;
        drop(fence);
        self.pending = Some(PendingFlip { buffer: next, deadline: Instant::now() + Duration::from_secs(3) });
        Ok(())
    }

    /// Only called from the readable DRM fd source. O_NONBLOCK protects
    /// against spurious readiness; drain all events from each kernel read.
    pub fn receive_completion(&mut self) -> io::Result<Option<FlipCompletion>> {
        if !self.session_active() { return Err(io::Error::other("native session inactive")); }
        let result = self.receive_inner();
        if result.is_err() {
            self.poisoned = true;
        }
        result
    }

    fn receive_inner(&mut self) -> io::Result<Option<FlipCompletion>> {
        let mut completion = None;
        for event in self.read_flip_events()? {
            if let Some(result) = self.complete_event(&event)? {
                completion = Some(result);
            }
        }
        Ok(completion)
    }

    /// Read the device-wide queue once. The caller dispatches by CRTC, not
    /// by submission order or by the output that registered the fd.
    pub fn read_flip_events(&self) -> io::Result<Vec<drm::control::PageFlipEvent>> {
        if !self.session_active() { return Err(io::Error::other("native session inactive")); }
        let mut bytes = [0u8; 1024];
        let count = match (&self.device.0).read(&mut bytes) {
            Ok(0) => return Err(io::Error::new(io::ErrorKind::UnexpectedEof, "DRM event stream closed")),
            Ok(count) => count,
            Err(err) if matches!(err.kind(), io::ErrorKind::WouldBlock | io::ErrorKind::Interrupted) => return Ok(Vec::new()),
            Err(err) => return Err(err),
        };
        Ok(drm::control::Events::with_event_buf(bytes, count).filter_map(|event| match event {
            Event::PageFlip(event) => Some(event),
            _ => None,
        }).collect())
    }

    /// Read VRR and cursor-plane capabilities. Never fails the output: a
    /// missing property just means the feature stays unavailable.
    fn probe_features(&mut self) {
        self.vrr = VrrState::probe(&self.device, self.plan.connector, self.plan.crtc);
        #[cfg(feature = "native-session")]
        { self.plane_formats = crate::gbm_scanout::plane_formats(&self.device, self.plan.plane); }
        let has_plane = self.device.resource_handles().ok().zip(self.device.plane_handles().ok())
            .is_some_and(|(resources, planes)| planes.into_iter().any(|handle| {
                plane_type(&self.device, handle) == Some(PlaneType::Cursor as u64)
                    && self.device.get_plane(handle).is_ok_and(|info|
                        resources.filter_crtcs(info.possible_crtcs()).contains(&self.plan.crtc))
            }));
        let capability = |cap| self.device.get_driver_capability(cap).ok();
        self.cursor.caps = CursorPlaneCaps::from_capabilities(
            has_plane, capability(DriverCapability::CursorWidth), capability(DriverCapability::CursorHeight));
    }

    pub(crate) fn plane_formats(&self) -> &[(u32, u64)] {
        &self.plane_formats
    }

    /// The KMS device node, the target device of the scanout tranche.
    pub(crate) fn kms_node(&self) -> Option<smithay::backend::drm::DrmNode> {
        smithay::backend::drm::DrmNode::from_file(&self.device.0).ok()
    }

    pub fn vrr_capable(&self) -> bool {
        self.vrr.capable
    }

    pub fn vrr_enabled(&self) -> bool {
        self.vrr.enabled
    }

    /// Toggle CRTC `VRR_ENABLED` without a modeset. Refuses to touch a
    /// session-inactive or poisoned device, or one with a pending flip.
    pub fn set_vrr(&mut self, on: bool) -> io::Result<()> {
        let Some(handle) = self.vrr.crtc_property.filter(|_| self.vrr.capable) else {
            return Err(io::Error::new(io::ErrorKind::Unsupported, "output is not VRR capable"));
        };
        if self.vrr.enabled == on {
            return Ok(());
        }
        if self.poisoned || !self.session_active() || self.pending.is_some() {
            return Err(io::Error::new(io::ErrorKind::WouldBlock, "KMS output busy or inactive"));
        }
        let mut request = AtomicModeReq::new();
        request.add_property(self.plan.crtc, handle, property::Value::Boolean(on));
        self.device.atomic_commit(AtomicCommitFlags::empty(), request)?;
        self.vrr.enabled = on;
        Ok(())
    }

    /// The hardware cursor is used only on native seat-owned outputs.
    pub(crate) fn hw_cursor_caps(&self) -> Option<CursorPlaneCaps> {
        (self.is_native() && !self.cursor.failed && !self.poisoned
            && self.session_active() && self.cursor.caps.usable()).then_some(self.cursor.caps)
    }

    /// Upload (when `key` changed) and place an ARGB8888 image. Any error
    /// permanently disables the hardware cursor for this output.
    pub(crate) fn show_hw_cursor(
        &mut self, key: u64, pixels: &[u8], size: (u32, u32), hotspot: (u32, u32), position: (i32, i32),
    ) -> io::Result<()> {
        let result = self.show_hw_cursor_inner(key, pixels, size, hotspot, position);
        if let Err(err) = &result {
            tracing::warn!(%err, "hardware cursor failed; using software cursor");
            self.disable_hw_cursor();
        }
        result
    }

    fn show_hw_cursor_inner(
        &mut self, key: u64, pixels: &[u8], size: (u32, u32), hotspot: (u32, u32), position: (i32, i32),
    ) -> io::Result<()> {
        if self.cursor.failed || self.poisoned || !self.session_active() || !self.cursor.caps.usable() {
            return Err(io::Error::new(io::ErrorKind::Unsupported, "hardware cursor unavailable"));
        }
        let plane = (self.cursor.caps.max_width, self.cursor.caps.max_height);
        if self.cursor.key != Some(key) || self.cursor.buffer.is_none() {
            let padded = cursor_plane::pad_cursor_image(pixels, size, plane)
                .ok_or_else(|| invalid("cursor image does not fit the cursor plane"))?;
            let buffer = match self.cursor.buffer.take() {
                Some(buffer) => buffer,
                None => self.device.create_dumb_buffer(plane, DrmFourcc::Argb8888, 32)?,
            };
            let mut buffer = buffer;
            let write = (|| {
                let pitch = buffer.pitch() as usize;
                let mut map = self.device.map_dumb_buffer(&mut buffer)?;
                copy_rows(&padded, map.as_mut(), plane.0 as usize, plane.1 as usize, pitch)
            })();
            self.cursor.buffer = Some(buffer);
            write?;
            #[allow(deprecated)]
            self.device.set_cursor2(self.plan.crtc, self.cursor.buffer.as_ref(),
                (hotspot.0 as i32, hotspot.1 as i32))?;
            self.cursor.key = Some(key);
        }
        #[allow(deprecated)]
        self.device.move_cursor(self.plan.crtc, position)?;
        self.cursor.visible = true;
        Ok(())
    }

    /// Hide the plane (best effort) while keeping the uploaded image cached.
    pub(crate) fn hide_hw_cursor(&mut self) {
        if !self.cursor.visible {
            return;
        }
        self.cursor.visible = false;
        if self.session_active() && !self.poisoned {
            #[allow(deprecated)]
            if let Err(err) = self.device.set_cursor(self.plan.crtc, None::<&DumbBuffer>) {
                tracing::warn!(%err, "hiding hardware cursor failed");
                self.cursor.failed = true;
            }
            self.cursor.key = None;
        }
    }

    fn disable_hw_cursor(&mut self) {
        self.cursor.failed = true;
        self.cursor.visible = false;
        self.cursor.key = None;
        if self.session_active() && !self.poisoned {
            #[allow(deprecated)]
            let _ = self.device.set_cursor(self.plan.crtc, None::<&DumbBuffer>);
        }
    }

    pub fn crtc(&self) -> crtc::Handle {
        self.plan.crtc
    }

    pub fn gamma_length(&self) -> Option<usize> {
        if !self.session_active() {
            return None;
        }
        self.device
            .get_crtc(self.plan.crtc)
            .ok()
            .map(|info| info.gamma_length() as usize)
            .filter(|&len| len >= 2)
    }

    pub fn set_gamma(&self, red: &[u16], green: &[u16], blue: &[u16]) -> io::Result<()> {
        if !self.session_active() {
            return Err(io::Error::new(io::ErrorKind::PermissionDenied, "KMS session inactive"));
        }
        self.device.set_gamma(self.plan.crtc, red, green, blue)
    }

    /// Whether the active connector advertises both DPMS power states.
    #[allow(dead_code)] // Hardware backend wiring lands in the integration pass.
    pub fn dpms_supported(&self) -> bool {
        if !self.session_active() {
            return false;
        }
        find_dpms_property(&self.device, self.plan.connector).is_some()
    }

    /// Apply connector DPMS, returning success only after the hardware ioctl.
    #[allow(dead_code)] // Hardware backend wiring lands in the integration pass.
    pub fn set_dpms(&self, on: bool) -> io::Result<()> {
        if !self.session_active() {
            return Err(io::Error::new(io::ErrorKind::PermissionDenied, "KMS session inactive"));
        }
        let (prop, on_val, off_val) = find_dpms_property(&self.device, self.plan.connector)
            .ok_or_else(|| io::Error::new(io::ErrorKind::Unsupported, "DRM connector lacks DPMS property"))?;
        self.device.set_property(self.plan.connector, prop, if on { on_val } else { off_val })
    }

    pub fn complete_event(&mut self, event: &drm::control::PageFlipEvent) -> io::Result<Option<FlipCompletion>> {
        if event.crtc != self.plan.crtc { return Ok(None); }
        if self.poisoned || !self.session_active() { return Err(io::Error::other("KMS output inactive")); }
        let Some(pending) = self.pending else { return Ok(None); };
        let sequence = event.frame;
        let timestamp = event.duration;
        let extended = match self.last_flip {
            Some((last, time)) if sequence_advanced(last, sequence) && (!self.monotonic || timestamp >= time) =>
                self.extended_sequence + u64::from(sequence.wrapping_sub(last)),
            Some(_) => { self.poisoned = true; return Err(io::Error::other("stale KMS completion")); }
            None => restart_sequence(self.extended_sequence, sequence),
        };
        let fb = match &self.client_pending {
            Some(frame) => frame.fb(),
            None => self.buffers[pending.buffer].as_ref().ok_or_else(|| invalid("missing queued framebuffer"))?.fb,
        };
        if self.device.get_plane(self.plan.plane)?.framebuffer() != Some(fb) {
            self.poisoned = true;
            return Err(io::Error::other("unexpected KMS framebuffer after flip"));
        }
        self.pending = None;
        self.last_flip = Some((sequence, timestamp));
        self.extended_sequence = extended;
        self.front = pending.buffer;
        // Whatever the plane showed before is off screen now: a client
        // buffer replaced by the next one or by a composited frame.
        let shown = self.client_pending.take();
        if let Some(previous) = std::mem::replace(&mut self.client_front, shown) {
            previous.destroy(&self.device);
        }
        tracing::debug!(crtc = ?self.plan.crtc, sequence, ?timestamp, "KMS scene presented");
        Ok(Some(FlipCompletion { sequence: extended, monotonic_time: self.monotonic.then_some(timestamp) }))
    }

}

impl Drop for VkmsOutput {
    fn drop(&mut self) {
        if !self.session_active() || ((self.lease.is_some() || self.is_native()) && self.disable.is_none() && self.poisoned) {
            return;
        }
        if let Some(buffer) = self.cursor.buffer.take() {
            #[allow(deprecated)]
            let _ = self.device.set_cursor(self.plan.crtc, None::<&DumbBuffer>);
            let _ = self.device.destroy_dumb_buffer(buffer);
        }
        if let Some(disable) = self.disable.take() {
            if let Err(err) = self.device.atomic_commit(AtomicCommitFlags::ALLOW_MODESET, disable) {
                // Do not explicitly destroy a potentially still scanned-out
                // buffer; closing the file lets the kernel clean up its objects.
                tracing::error!(%err, "VKMS output disable failed");
                return;
            }
        }
        self.release_client_frames();
        for slot in &mut self.buffers {
            if let Some(buffer) = slot.take() {
                buffer.destroy(&self.device);
            }
        }
    }
}

fn add_property<H: ResourceHandle>(
    device: &ProbeDevice, request: &mut AtomicModeReq, object: H, name: &str, value: property::Value<'_>,
) -> io::Result<()> {
    request.add_property(object, property_handle(device, object, name)?, value);
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[cfg(feature = "native-session")]
    #[test]
    fn partial_connector_inventory_preserves_unknown_ports_and_adopts_known_displays() {
        use connector::State::{Connected, Disconnected, Unknown};
        let mut scan = ConnectorInventory {
            observed: [("DP-1".into(), Unknown), ("DP-2".into(), Connected), ("DP-3".into(), Disconnected)].into(),
            incomplete: true,
            non_desktop: Default::default(),
        };
        let mut rejected = ["DP-1", "DP-3", "DP-4"].map(str::to_owned).into();
        plan::forget_unplugged(&mut rejected, |name| scan.disconnected(name));
        assert!(rejected.contains("DP-1") && rejected.contains("DP-4"));
        assert!(!rejected.contains("DP-3"));
        let attached = scan.connected_names();
        assert_eq!(plan::plan_hotplug(&[], Some(&attached), true, &rejected).adopt, ["DP-2"]);

        scan.incomplete = false;
        plan::forget_unplugged(&mut rejected, |name| scan.disconnected(name));
        assert!(!rejected.contains("DP-4"), "connector removed from a complete inventory");
        assert!(rejected.contains("DP-1"), "unknown status is not a confirmed unplug");
    }

    #[cfg(feature = "native-session")]
    #[test]
    fn non_desktop_connectors_are_never_adopted_but_still_report_unplug() {
        use connector::State::{Connected, Disconnected};
        let scan = ConnectorInventory {
            observed: [("DP-1".into(), Connected), ("DP-2".into(), Connected), ("HDMI-A-1".into(), Disconnected)].into(),
            incomplete: false,
            non_desktop: ["DP-2".to_owned(), "HDMI-A-1".to_owned()].into(),
        };
        assert_eq!(scan.connected_names(), ["DP-1"]);
        assert!(scan.disconnected("HDMI-A-1"));
        assert!(!scan.disconnected("DP-2"));
    }

    #[test]
    fn presentation_sequence_never_goes_back_after_a_recovery_modeset() {
        // First flip of a fresh output reports the kernel counter as is.
        assert_eq!(restart_sequence(0, 1234), 1234);
        // After a recovery modeset the kernel counter may restart at 0 or
        // jump; clients still see the next number after the last one.
        assert_eq!(restart_sequence(1234, 0), 1235);
        assert_eq!(restart_sequence(1234, u32::MAX), 1235);
        assert_eq!(restart_sequence(u64::MAX, 7), u64::MAX);
    }

    #[test]
    fn xrgb_copy_respects_padding_and_validates_before_writing() {
        let source = [1, 2, 3, 4, 5, 6, 7, 8];
        let mut dest = [0xff; 12];
        copy_rows(&source, &mut dest, 1, 2, 6).unwrap();
        assert_eq!(dest, [1, 2, 3, 4, 0, 0, 5, 6, 7, 8, 0, 0]);
        let previous = dest;
        assert!(copy_rows(&source[..7], &mut dest, 1, 2, 6).is_err());
        assert!(copy_rows(&source, &mut dest, 1, 2, 3).is_err());
        assert!(copy_rows(&source, &mut dest, 1, 3, 6).is_err());
        assert!(copy_rows(&source, &mut dest, usize::MAX, 1, 6).is_err());
        assert_eq!(dest, previous);
    }

    #[test]
    fn real_commits_are_limited_to_virtual_kernel_modesetting() {
        assert!(is_virtual_test_driver(OsStr::new("vkms")));
        for name in ["amdgpu", "i915", "xe", "nouveau", "nvidia-drm", "simpledrm", ""] {
            assert!(!is_virtual_test_driver(OsStr::new(name)));
        }
    }

    #[test]
    fn stale_event_drain_stops_at_would_block_and_retries_interrupts() {
        let mut reads = [
            Ok(32),
            Err(io::Error::from(io::ErrorKind::Interrupted)),
            Ok(64),
            Err(io::Error::from(io::ErrorKind::WouldBlock)),
        ].into_iter();
        drain_stale_events(|| reads.next().expect("unexpected read")).unwrap();
        assert!(reads.next().is_none());
    }

    #[test]
    fn stale_event_drain_is_bounded_and_rejects_closed_stream() {
        let mut calls = 0;
        assert!(drain_stale_events(|| { calls += 1; Ok(32) }).is_err());
        assert_eq!(calls, 64);
        assert_eq!(drain_stale_events(|| Ok(0)).unwrap_err().kind(), io::ErrorKind::UnexpectedEof);
        assert_eq!(drain_stale_events(|| Err(io::Error::from(io::ErrorKind::PermissionDenied))).unwrap_err().kind(), io::ErrorKind::PermissionDenied);
    }

    #[test]
    fn page_flip_sequence_handles_wrap_but_rejects_stale_events() {
        assert!(sequence_advanced(10, 11));
        assert!(sequence_advanced(u32::MAX, 0));
        assert!(!sequence_advanced(10, 10));
        assert!(!sequence_advanced(10, 9));
    }

    #[test]
    fn fractional_refresh_is_not_rounded_to_integer_hz() {
        assert_eq!(refresh_millihertz(148_500, 2200, 1125, false, false, 1), Some(60_000));
        assert_eq!(refresh_millihertz(148_352, 2200, 1125, false, false, 1), Some(59_940));
        assert_eq!(refresh_millihertz(74_250, 2200, 1125, true, false, 1), Some(60_000));
        assert_eq!(refresh_millihertz(148_500, 2200, 1125, false, true, 2), Some(15_000));
        assert_eq!(refresh_millihertz(148_500, 0, 1125, false, false, 1), None);
    }

    #[test]
    fn initial_mode_respects_progressive_preferred_and_stable_ties() {
        let native = ModeCandidate { width: 1920, height: 1080, refresh: 60_000, preferred: true, interlace: false };
        let high_refresh = ModeCandidate { refresh: 144_000, preferred: false, ..native };
        let interlaced = ModeCandidate { interlace: true, ..native };
        let invalid = ModeCandidate { width: 0, ..native };
        assert_eq!(choose_mode(&[interlaced, high_refresh, native, native]), Some(2));
        assert_eq!(choose_mode(&[invalid, high_refresh]), Some(1));
        assert_eq!(choose_mode(&[invalid]), None);
        assert_eq!(choose_mode(&[ModeCandidate { preferred: false, ..native }, high_refresh]), Some(1));
    }

    #[test]
    fn takeover_detaches_only_inherited_planes_on_the_chosen_crtc() {
        // (plane, owning CRTC): 10 primary on CRTC 1, 11 cursor on CRTC 1,
        // 12 overlay idle, 20 primary on CRTC 2, 21 cursor on CRTC 2.
        let planes = [(10, Some(1)), (11, Some(1)), (12, None), (20, Some(2)), (21, Some(2))];
        assert_eq!(planes_to_detach(1, 10, &planes), vec![11]);
        // Never detach the primary we scan out from, nor another CRTC's planes.
        assert_eq!(planes_to_detach(2, 20, &planes), vec![21]);
        assert!(planes_to_detach(3, 30, &planes).is_empty());
        // A primary chosen from elsewhere still clears the old primary on our CRTC.
        assert_eq!(planes_to_detach(1, 12, &planes), vec![10, 11]);
    }

    #[test]
    fn multi_output_reassigns_crtc_and_plane_paths() {
        let paths = assign_output_paths(&[vec![0,1], vec![0]], &[vec![0,1], vec![0]], 2).unwrap();
        assert_eq!(paths, vec![(1,0),(0,1)]);
    }

    #[test]
    fn multi_output_rejects_shared_crtc_or_plane() {
        assert!(assign_output_paths(&[vec![0],vec![0]], &[vec![0,1]], 2).is_none());
        assert!(assign_output_paths(&[vec![0],vec![1]], &[vec![0],vec![0]], 1).is_none());
        assert!(assign_output_paths(&[vec![4]], &[vec![0]], 1).is_none());
        assert!(assign_output_paths(&[vec![0]], &[vec![4]], 1).is_none());
    }

    #[test]
    fn multi_output_matches_independent_paths_and_rejects_empty_topology() {
        let paths = assign_output_paths(&[vec![0,1,2],vec![1,2],vec![2]], &[vec![0,1],vec![0,2],vec![2]], 3).unwrap();
        assert_eq!(paths.iter().map(|p| p.0).collect::<HashSet<_>>().len(), 3);
        assert_eq!(paths.iter().map(|p| p.1).collect::<HashSet<_>>().len(), 3);
        assert!(assign_output_paths(&[], &[], 0).is_none());
        assert!(assign_output_paths(&vec![vec![0];9], &[vec![0]], 1).is_none());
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
        assert_eq!(assign_crtcs(&[vec![], vec![3], vec![0, 0]], 1), vec![None, None, Some(0)]);
        assert_eq!(assign_crtcs(&[vec![0]], 0), vec![None]);
        assert!(assign_crtcs(&[], 2).is_empty());
    }
}
