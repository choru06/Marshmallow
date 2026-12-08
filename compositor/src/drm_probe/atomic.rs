// SPDX-License-Identifier: GPL-3.0-or-later
//! A single, opt-in atomic TEST_ONLY diagnostic for an idle DRM card.

use std::io;
use std::path::Path;

use smithay::reexports::drm::{
    buffer::DrmFourcc,
    control::{
        atomic::AtomicModeReq, connector, crtc, dumbbuffer::DumbBuffer, framebuffer, plane,
        property, AtomicCommitFlags, Device as ControlDevice, Mode, PlaneType, RawResourceHandle,
        ResourceHandle,
    },
    ClientCapability, Device as BasicDevice,
};

use super::{choose_mode, connector_name, ModeCandidate, ProbeDevice};

#[cfg(test)]
mod tests;

type PropertyWrite = (RawResourceHandle, &'static str, u64);

#[derive(Clone, Copy)]
struct Target {
    connector: RawResourceHandle,
    crtc: RawResourceHandle,
    plane: RawResourceHandle,
}

struct Properties(Vec<(property::Info, u64)>);

impl Properties {
    fn read<H: ResourceHandle>(device: &ProbeDevice, object: H) -> io::Result<Self> {
        device
            .get_properties(object)?
            .iter()
            .map(|(&handle, &value)| Ok((device.get_property(handle)?, value)))
            .collect::<io::Result<Vec<_>>>()
            .map(Self)
    }

    fn get(&self, name: &str) -> io::Result<(property::Handle, u64)> {
        self.0
            .iter()
            .find(|(info, _)| info.name().to_bytes() == name.as_bytes())
            .map(|(info, value)| (info.handle(), *value))
            .ok_or_else(|| invalid(format!("missing atomic property {name}")))
    }
}

struct PlaneCandidate {
    handle: plane::Handle,
    possible_crtcs: Vec<crtc::Handle>,
    properties: Properties,
}

fn invalid(message: impl Into<String>) -> io::Error {
    io::Error::new(io::ErrorKind::InvalidInput, message.into())
}

fn require_idle(values: impl IntoIterator<Item = u64>) -> io::Result<()> {
    if values.into_iter().any(|value| value != 0) {
        return Err(io::Error::new(
            io::ErrorKind::WouldBlock,
            "atomic test requires an idle DRM card",
        ));
    }
    Ok(())
}

fn choose_route<'a>(
    possible_crtcs: &[crtc::Handle],
    planes: &'a [PlaneCandidate],
) -> Option<(crtc::Handle, &'a PlaneCandidate)> {
    possible_crtcs.iter().find_map(|&crtc| {
        planes
            .iter()
            .find(|plane| plane.possible_crtcs.contains(&crtc))
            .map(|plane| (crtc, plane))
    })
}

/// Check one recommended mode and one XRGB8888 primary plane. Opening
/// an unowned primary node can implicitly acquire master for the fd lifetime.
/// An idle test card and the usual atomic KMS permissions are required.
pub fn test_atomic(path: &Path, name: &str) -> io::Result<()> {
    let device = ProbeDevice::open_primary(path, true)?;
    device.set_client_capability(ClientCapability::Atomic, true)?;
    let resources = device.resource_handles()?;
    let mut connector = None;
    for &handle in resources.connectors() {
        let properties = Properties::read(&device, handle)?;
        require_idle([properties.get("CRTC_ID")?.1])?;
        let info = device.get_connector(handle, false)?;
        if connector_name(&info) == name {
            connector = Some((info, properties));
        }
    }
    let (connector, connector_properties) =
        connector.ok_or_else(|| invalid(format!("unknown connector {name}")))?;
    if connector.state() != connector::State::Connected {
        return Err(invalid("connector is not connected"));
    }
    let modes: Vec<_> = connector
        .modes()
        .iter()
        .filter_map(|mode| ModeCandidate::from_drm(mode).map(|candidate| (mode, candidate)))
        .collect();
    let candidates: Vec<_> = modes.iter().map(|&(_, candidate)| candidate).collect();
    let index = choose_mode(&candidates).ok_or_else(|| invalid("no valid display mode"))?;
    let (mode, candidate) = modes[index];

    let possible_crtcs = device.possible_crtcs(&resources, &connector)?;
    for &handle in resources.crtcs() {
        let properties = Properties::read(&device, handle)?;
        require_idle([properties.get("ACTIVE")?.1, properties.get("MODE_ID")?.1])?;
    }
    let mut planes = Vec::new();
    for handle in device.plane_handles()? {
        let properties = Properties::read(&device, handle)?;
        require_idle([properties.get("CRTC_ID")?.1, properties.get("FB_ID")?.1])?;
        let plane = device.get_plane(handle)?;
        if properties.get("type")?.1 == PlaneType::Primary as u64
            && plane.formats().contains(&(DrmFourcc::Xrgb8888 as u32))
        {
            planes.push(PlaneCandidate {
                handle,
                possible_crtcs: resources.filter_crtcs(plane.possible_crtcs()),
                properties,
            });
        }
    }
    let (crtc, plane) = choose_route(&possible_crtcs, &planes)
        .ok_or_else(|| invalid("no compatible CRTC and XRGB8888 primary plane"))?;
    let crtc_properties = Properties::read(&device, crtc)?;
    require_idle([
        crtc_properties.get("ACTIVE")?.1,
        crtc_properties.get("MODE_ID")?.1,
    ])?;
    let target = Target {
        connector: connector.handle().into(),
        crtc: crtc.into(),
        plane: plane.handle.into(),
    };
    let io = KernelTest {
        device: &device,
        mode,
        properties: [
            (target.connector, &connector_properties),
            (target.crtc, &crtc_properties),
            (target.plane, &plane.properties),
        ],
    };
    let size = (u32::from(candidate.width), u32::from(candidate.height));
    run_test(&io, target, size)?;
    println!(
        "Atomic TEST_ONLY passed: {name} {}x{} @ {}.{:03} Hz, {:?}, {:?} (not applied)",
        size.0,
        size.1,
        candidate.refresh / 1000,
        candidate.refresh % 1000,
        crtc,
        plane.handle
    );
    Ok(())
}

trait TestIo {
    type Buffer;

    fn create_buffer(&self, size: (u32, u32)) -> io::Result<Self::Buffer>;
    fn add_framebuffer(&self, buffer: &Self::Buffer) -> io::Result<framebuffer::Handle>;
    fn create_blob(&self) -> io::Result<u64>;
    fn submit(&self, flags: AtomicCommitFlags, writes: &[PropertyWrite]) -> io::Result<()>;
    fn destroy_blob(&self, blob: u64) -> io::Result<()>;
    fn destroy_framebuffer(&self, framebuffer: framebuffer::Handle) -> io::Result<()>;
    fn destroy_buffer(&self, buffer: Self::Buffer) -> io::Result<()>;
}

struct KernelTest<'a> {
    device: &'a ProbeDevice,
    mode: &'a Mode,
    properties: [(RawResourceHandle, &'a Properties); 3],
}

impl TestIo for KernelTest<'_> {
    type Buffer = DumbBuffer;

    fn create_buffer(&self, size: (u32, u32)) -> io::Result<Self::Buffer> {
        self.device
            .create_dumb_buffer(size, DrmFourcc::Xrgb8888, 32)
    }

    fn add_framebuffer(&self, buffer: &Self::Buffer) -> io::Result<framebuffer::Handle> {
        self.device.add_framebuffer(buffer, 24, 32)
    }

    fn create_blob(&self) -> io::Result<u64> {
        self.device
            .create_property_blob(self.mode)?
            .as_blob()
            .ok_or_else(|| invalid("invalid mode blob"))
    }

    fn submit(&self, flags: AtomicCommitFlags, writes: &[PropertyWrite]) -> io::Result<()> {
        let mut request = AtomicModeReq::new();
        for &(object, name, value) in writes {
            let (_, properties) = self
                .properties
                .iter()
                .find(|(id, _)| *id == object)
                .ok_or_else(|| invalid("unknown atomic target object"))?;
            request.add_raw_property(object, properties.get(name)?.0, value);
        }
        self.device.atomic_commit(flags, request)
    }

    fn destroy_blob(&self, blob: u64) -> io::Result<()> {
        self.device.destroy_property_blob(blob)
    }

    fn destroy_framebuffer(&self, framebuffer: framebuffer::Handle) -> io::Result<()> {
        self.device.destroy_framebuffer(framebuffer)
    }

    fn destroy_buffer(&self, buffer: Self::Buffer) -> io::Result<()> {
        self.device.destroy_dumb_buffer(buffer)
    }
}

fn run_test(device: &impl TestIo, target: Target, size: (u32, u32)) -> io::Result<()> {
    let (width, height) = (u64::from(size.0), u64::from(size.1));
    if width * height == 0 || width * height > 64 * 1024 * 1024 {
        return Err(invalid(
            "test framebuffer must be within the 64-megapixel diagnostic limit",
        ));
    }
    let buffer = device.create_buffer(size)?;
    let result = (|| {
        let framebuffer = device.add_framebuffer(&buffer)?;
        let result = (|| {
            let blob = device.create_blob()?;
            let crtc = u64::from(target.crtc.get());
            let writes = [
                (target.connector, "CRTC_ID", crtc),
                (target.crtc, "MODE_ID", blob),
                (target.crtc, "ACTIVE", 1),
                (target.plane, "FB_ID", u64::from(u32::from(framebuffer))),
                (target.plane, "CRTC_ID", crtc),
                (target.plane, "SRC_X", 0),
                (target.plane, "SRC_Y", 0),
                (target.plane, "SRC_W", width << 16),
                (target.plane, "SRC_H", height << 16),
                (target.plane, "CRTC_X", 0),
                (target.plane, "CRTC_Y", 0),
                (target.plane, "CRTC_W", width),
                (target.plane, "CRTC_H", height),
            ];
            let result = device.submit(
                AtomicCommitFlags::TEST_ONLY | AtomicCommitFlags::ALLOW_MODESET,
                &writes,
            );
            result.and(device.destroy_blob(blob))
        })();
        result.and(device.destroy_framebuffer(framebuffer))
    })();
    result.and(device.destroy_buffer(buffer))
}
