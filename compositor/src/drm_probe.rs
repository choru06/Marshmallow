// SPDX-License-Identifier: GPL-3.0-or-later
//! Read cached DRM topology and print an advisory connector/CRTC plan.

mod atomic;
mod plan;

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

use self::plan::{assign_crtcs, choose_mode, refresh_millihertz, ModeCandidate};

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

fn connector_name(info: &connector::Info) -> String {
    format!("{}-{}", info.interface().as_str(), info.interface_id())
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
