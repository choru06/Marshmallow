// SPDX-License-Identifier: GPL-3.0-or-later
//! Direct scanout: hand a fullscreen client's DMA-BUF to the primary plane
//! instead of compositing it into our own buffer.
//!
//! The planner in `scanout.rs` decides whether the picture would be the
//! same. This module turns the client buffer into a KMS framebuffer, asks the
//! kernel with a TEST_ONLY commit whether the plane can show it, and only
//! then queues the real page flip. Anything that fails before the flip is a
//! quiet "no": the frame is composited as usual and the format is not tried
//! again on this output, so a driver that cannot scan it out costs one
//! attempt, not one per frame.
//!
//! The client may not reuse a buffer that the display still reads. Each
//! frame therefore keeps the compositor's reference to the buffer (which
//! delays `wl_buffer.release`) and its framebuffer until a later flip has
//! replaced it on screen.
#![cfg_attr(not(feature = "native-session"), allow(dead_code))]

use std::{any::Any, io, time::{Duration, Instant}};

use smithay::{
    backend::allocator::{dmabuf::Dmabuf, Buffer as _, Fourcc, Modifier},
    reexports::drm::{
        buffer::{self, PlanarBuffer},
        control::{atomic::AtomicModeReq, framebuffer, property, AtomicCommitFlags, Device as _, FbCmd2Flags},
    },
};

use super::{add_property, invalid, PendingFlip, ProbeDevice, VkmsOutput};

/// A client buffer that KMS shows or is about to show.
pub(super) struct ClientFrame {
    fb: framebuffer::Handle,
    /// Identity of the client buffer, to skip a flip to the same buffer.
    key: u64,
    /// Keeps the client from reusing the buffer while KMS reads it.
    _hold: Box<dyn Any>,
}

impl ClientFrame {
    /// Remove the framebuffer once no plane shows it any more, then let
    /// the client have its buffer back.
    pub(super) fn destroy(self, device: &ProbeDevice) {
        if let Err(err) = device.destroy_framebuffer(self.fb) {
            tracing::warn!(%err, "client framebuffer cleanup failed");
        }
    }

    pub(super) fn fb(&self) -> framebuffer::Handle {
        self.fb
    }
}

/// What happened to a frame offered for direct scanout.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(crate) enum ClientScanout {
    /// The flip to the client buffer is queued.
    Queued,
    /// KMS already shows this exact buffer; nothing to do.
    Unchanged,
    /// KMS cannot show it now; composite this frame instead.
    Declined,
}

/// The planes of a client DMA-BUF as GEM handles on the KMS device.
struct ClientPlanes {
    size: (u32, u32),
    format: Fourcc,
    modifier: Option<Modifier>,
    handles: [Option<buffer::Handle>; 4],
    pitches: [u32; 4],
    offsets: [u32; 4],
}

impl PlanarBuffer for ClientPlanes {
    fn size(&self) -> (u32, u32) { self.size }
    fn format(&self) -> Fourcc { self.format }
    fn modifier(&self) -> Option<Modifier> { self.modifier }
    fn pitches(&self) -> [u32; 4] { self.pitches }
    fn handles(&self) -> [Option<buffer::Handle>; 4] { self.handles }
    fn offsets(&self) -> [u32; 4] { self.offsets }
}

/// `DRM_FORMAT_MOD_INVALID` means "implicit layout": add the framebuffer
/// without a modifier and let the driver use the buffer's own layout.
fn explicit_modifier(modifier: Modifier) -> Option<Modifier> {
    (modifier != Modifier::Invalid).then_some(modifier)
}

/// Import every plane's fd on the KMS device and wrap the buffer in a
/// framebuffer. The GEM handles are closed again either way: the
/// framebuffer holds its own reference to the memory.
fn client_framebuffer(device: &ProbeDevice, dmabuf: &Dmabuf) -> io::Result<framebuffer::Handle> {
    let planes = dmabuf.num_planes();
    if planes == 0 || planes > 4 {
        return Err(invalid("unsupported DMA-BUF plane count"));
    }
    let size = dmabuf.size();
    let (Ok(width), Ok(height)) = (u32::try_from(size.w), u32::try_from(size.h)) else {
        return Err(invalid("negative DMA-BUF size"));
    };
    let format = dmabuf.format();
    let mut imported: Vec<buffer::Handle> = Vec::new();
    let mut planar = ClientPlanes {
        size: (width, height),
        format: format.code,
        modifier: explicit_modifier(format.modifier),
        handles: [None; 4],
        pitches: [0; 4],
        offsets: [0; 4],
    };
    let mut import = || -> io::Result<framebuffer::Handle> {
        let planes = dmabuf.handles().zip(dmabuf.offsets()).zip(dmabuf.strides());
        for (index, ((fd, offset), stride)) in planes.enumerate().take(4) {
            let handle = device.prime_fd_to_buffer(fd)?;
            // Planes of one allocation often share a single fd and handle.
            if !imported.contains(&handle) {
                imported.push(handle);
            }
            planar.handles[index] = Some(handle);
            planar.offsets[index] = offset;
            planar.pitches[index] = stride;
        }
        let flags = if planar.modifier.is_some() { FbCmd2Flags::MODIFIERS } else { FbCmd2Flags::empty() };
        device.add_planar_framebuffer(&planar, flags)
    };
    let result = import();
    for handle in imported {
        if let Err(err) = device.close_buffer(handle) {
            tracing::debug!(%err, "closing an imported GEM handle failed");
        }
    }
    result
}

fn flip_request(device: &ProbeDevice, output: &VkmsOutput, fb: framebuffer::Handle) -> io::Result<AtomicModeReq> {
    let mut request = AtomicModeReq::new();
    add_property(device, &mut request, output.plan.plane, "FB_ID", property::Value::Framebuffer(Some(fb)))?;
    Ok(request)
}

impl VkmsOutput {
    /// Show `dmabuf` on the primary plane at the next vblank. `key`
    /// identifies the client buffer and `hold` keeps it from being reused
    /// until a later flip replaces it. Errors are the same as for a
    /// composited flip; `Declined` asks the caller to composite instead.
    pub(crate) fn present_client(&mut self, dmabuf: &Dmabuf, key: u64, hold: Box<dyn Any>) -> io::Result<ClientScanout> {
        if self.poisoned || self.parked || !self.session_active() {
            return Err(io::Error::other("KMS output failed or session inactive; refusing client scanout"));
        }
        if self.pending.is_some() {
            return Err(io::Error::new(io::ErrorKind::WouldBlock, "page flip already pending"));
        }
        if self.client_front.as_ref().is_some_and(|frame| frame.key == key) {
            return Ok(ClientScanout::Unchanged);
        }
        let format = dmabuf.format();
        let fourcc = format.code as u32;
        let modifier = u64::from(format.modifier);
        let fb = match client_framebuffer(&self.device, dmabuf) {
            Ok(fb) => fb,
            Err(err) => {
                self.give_up_on_format(fourcc, modifier, &err);
                return Ok(ClientScanout::Declined);
            }
        };
        let test = flip_request(&self.device, self, fb)
            .and_then(|request| self.device.atomic_commit(AtomicCommitFlags::TEST_ONLY, request));
        if let Err(err) = test {
            let _ = self.device.destroy_framebuffer(fb);
            // A busy device says nothing about the format; try it again later.
            if !crate::backend::kms_recovery::is_transient_commit_error(&err) {
                self.give_up_on_format(fourcc, modifier, &err);
            }
            return Ok(ClientScanout::Declined);
        }
        let result = flip_request(&self.device, self, fb).and_then(|request| {
            self.device.atomic_commit(AtomicCommitFlags::NONBLOCK | AtomicCommitFlags::PAGE_FLIP_EVENT, request)
        });
        if let Err(err) = result {
            let _ = self.device.destroy_framebuffer(fb);
            let failed: io::Result<()> = Err(err);
            self.poison_unless_transient(&failed);
            return failed.map(|()| ClientScanout::Declined);
        }
        self.client_pending = Some(ClientFrame { fb, key, _hold: hold });
        // The composited front buffer stays as it is; the flip only swaps
        // which framebuffer the plane reads.
        self.pending = Some(PendingFlip { buffer: self.front, deadline: Instant::now() + Duration::from_secs(3) });
        Ok(ClientScanout::Queued)
    }

    fn give_up_on_format(&mut self, fourcc: u32, modifier: u64, err: &io::Error) {
        let before = self.plane_formats.len();
        self.plane_formats.retain(|&format| format != (fourcc, modifier));
        if self.plane_formats.len() != before {
            tracing::info!(%err, fourcc = %format!("{fourcc:#010x}"), modifier = %format!("{modifier:#018x}"),
                "direct scanout of this buffer format failed; compositing it from now on");
        }
    }
}

/// Release client frames that no plane can show any more, for example after
/// a modeset put the composited buffer back on screen.
pub(super) fn release(device: &ProbeDevice, frames: [Option<ClientFrame>; 2]) {
    for frame in frames.into_iter().flatten() {
        frame.destroy(device);
    }
}

/// The same hand-off against a real KMS driver; the file says how to run it.
#[cfg(all(test, feature = "native-session"))]
mod vkms;

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn implicit_layout_is_added_without_a_modifier() {
        assert_eq!(explicit_modifier(Modifier::Invalid), None);
        assert_eq!(explicit_modifier(Modifier::Linear), Some(Modifier::Linear));
        let tiled = Modifier::from(0x0100_0000_0000_0001);
        assert_eq!(explicit_modifier(tiled), Some(tiled));
    }
}
