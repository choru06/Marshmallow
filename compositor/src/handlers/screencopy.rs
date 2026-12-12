// SPDX-License-Identifier: GPL-3.0-or-later
//! wlr-screencopy into SHM or dmabuf buffers, restricted to trusted clients.
//!
//! Every output keeps a retained, damage-tracked readback target per cursor
//! mode (`render::screencopy_target`). `copy` completes from it at once;
//! `copy_with_damage` waits until that output changed since the same manager
//! instance last copied it, so a static desktop costs no rendering at all.
//! Waiting frames are retried when their output is about to be repainted.
//! Buffers are in the output's buffer orientation (mode size, the output
//! transform applied), which clients undo using the `wl_output` transform.
//!
//! Version 3 clients are also offered dmabuf formats when the output renders
//! with GLES. A dmabuf frame is a GPU blit from the retained target and costs
//! no read-back; SHM frames read the target back at most once per change.
//! The SHM `buffer` event is always sent, so SHM stays the fallback.

use std::{
    collections::HashMap,
    sync::{atomic::{AtomicBool, Ordering}, Arc, Mutex},
};

use smithay::{
    backend::allocator::{dmabuf::Dmabuf, Buffer as _, Fourcc},
    output::Output,
    reexports::{
        wayland_protocols_wlr::screencopy::v1::server::{
            zwlr_screencopy_frame_v1::{self, ZwlrScreencopyFrameV1},
            zwlr_screencopy_manager_v1::{self, ZwlrScreencopyManagerV1},
        },
        wayland_server::{
            backend::ObjectId,
            protocol::{wl_buffer::WlBuffer, wl_output::WlOutput, wl_shm},
            Client, DataInit, Dispatch, DisplayHandle, GlobalDispatch, New, Resource,
        },
    },
    utils::Transform,
    wayland::{dmabuf::get_dmabuf, shm::with_buffer_contents_mut},
};

use self::conversion::{buffer_region, region_damage, rgba_to_shm_region, PixelFormat, Quota};
pub(super) use self::conversion::{split_timestamp, validate_region, Lease, Region};
use crate::{
    backend::{Backend, ScreencopyCapture, ScreencopyDelivery},
    render::CapturedFrame,
    state::State,
};

/// Outputs and cursor modes one manager instance remembers; older entries fall back to full damage.
const MAX_SEEN_ENTRIES: usize = 16;

/// Server-wide quota, retained targets and frames waiting for damage.
#[derive(Default)]
pub struct ScreencopyState {
    quota: Quota,
    captures: Vec<(Output, bool, ScreencopyCapture)>,
    // Offers must expire even when the client delays copy until the old
    // geometry or the same wl_output has returned.
    offered: HashMap<ObjectId, PendingFrame>,
    waiting: Vec<WaitingFrame>,
}

/// What each manager instance last received, per output and cursor mode.
/// Damage is reported relative to it, as the protocol defines.
#[derive(Default)]
pub struct ManagerData {
    seen: Mutex<Vec<(Output, bool, u64)>>,
}

impl ManagerData {
    fn seen(&self, output: &Output, overlay_cursor: bool) -> Option<u64> {
        let seen = self.seen.lock().ok()?;
        seen.iter()
            .find(|(entry, cursor, _)| entry == output && *cursor == overlay_cursor)
            .map(|(_, _, generation)| *generation)
    }

    fn mark_seen(&self, output: &Output, overlay_cursor: bool, generation: u64) {
        let Ok(mut seen) = self.seen.lock() else { return };
        seen.retain(|(entry, cursor, _)| !(entry == output && *cursor == overlay_cursor));
        if seen.len() >= MAX_SEEN_ENTRIES {
            seen.remove(0);
        }
        seen.push((output.clone(), overlay_cursor, generation));
    }
}

struct PendingFrame {
    _lease: Lease,
    manager: Arc<ManagerData>,
    output: Output,
    lock_epoch: u64,
    output_size: (i32, i32),
    scale: f64,
    transform: Transform,
    overlay_cursor: bool,
    region: Region,
    /// Dmabuf formats offered for this frame; empty when only SHM was.
    dmabuf_formats: Vec<Fourcc>,
}

struct WaitingFrame {
    frame: ZwlrScreencopyFrameV1,
    buffer: WlBuffer,
    /// Set when `buffer` is a dmabuf; SHM otherwise.
    dmabuf: Option<Dmabuf>,
    pending: PendingFrame,
    with_damage: bool,
}

enum Attempt {
    Done,
    Wait,
    Failed,
}

/// Distinguish a late first copy of an expired offer from a duplicate copy.
pub struct FrameData {
    used: AtomicBool,
}

/// Register protocol versions 1 through 3. Sandboxed clients cannot see it.
pub fn register(dh: &DisplayHandle) {
    dh.create_global::<State, ZwlrScreencopyManagerV1, _>(3, ());
}

pub(super) fn output_index(state: &State, output: &Output) -> Option<usize> {
    // Disabled heads keep their wl_output and mode. The last unplugged
    // primary even stays in the layout, but its KMS backend is parked.
    if !state.space.outputs().any(|mapped| mapped == output) {
        return None;
    }
    if output == &state.output {
        let parked = matches!(&state.backend, Backend::Headless(backend) if backend.parked());
        (!parked).then_some(0)
    } else {
        state
            .extra_outputs
            .iter()
            .position(|entry| &entry.output == output && !entry.backend.parked())
            .map(|index| index + 1)
    }
}

/// The advertised buffer is only valid while the output keeps its geometry
/// and the session stays unlocked in the same lock epoch.
fn still_valid(state: &State, pending: &PendingFrame) -> bool {
    !state.lock.is_locked()
        && pending.lock_epoch == state.lock_epoch
        && output_index(state, &pending.output).is_some()
        && pending.output.current_mode().map(|mode| (mode.size.w, mode.size.h)) == Some(pending.output_size)
        && pending.output.current_scale().fractional_scale() == pending.scale
        && pending.output.current_transform() == pending.transform
}

fn prepare_frame(
    state: &State,
    manager: &Arc<ManagerData>,
    resource: &WlOutput,
    overlay_cursor: bool,
    requested: Option<(i32, i32, i32, i32)>,
) -> Option<PendingFrame> {
    if state.lock.is_locked() {
        return None;
    }
    let output = Output::from_resource(resource)?;
    output_index(state, &output)?;
    let size = output.current_mode()?.size;
    let scale = output.current_scale().fractional_scale();
    let transform = output.current_transform();
    let region = buffer_region((size.w, size.h), transform, scale, requested)?;
    Some(PendingFrame {
        _lease: state.screencopy.quota.acquire()?,
        manager: manager.clone(),
        output,
        lock_epoch: state.lock_epoch,
        output_size: (size.w, size.h),
        scale,
        transform,
        overlay_cursor,
        region,
        dmabuf_formats: Vec::new(),
    })
}

fn take_capture(state: &mut State, output: &Output, overlay_cursor: bool) -> ScreencopyCapture {
    let captures = &mut state.screencopy.captures;
    captures
        .iter()
        .position(|(entry, cursor, _)| entry == output && *cursor == overlay_cursor)
        .map(|index| captures.swap_remove(index).2)
        .unwrap_or_default()
}

/// Try to complete one frame from its output's retained target.
fn attempt(state: &mut State, waiting: &WaitingFrame) -> Attempt {
    let pending = &waiting.pending;
    if !still_valid(state, pending) {
        return Attempt::Failed;
    }
    let output = pending.output.clone();
    match with_refreshed_capture(state, &output, pending.overlay_cursor, |state, index, capture| {
        complete(state, waiting, index, capture)
    }) {
        Ok(result) => result,
        Err(error) => {
            // The failed target was discarded; the next request starts fresh.
            tracing::debug!(%error, "screencopy failed");
            Attempt::Failed
        }
    }
}

fn complete(state: &mut State, waiting: &WaitingFrame, index: usize, capture: &mut ScreencopyCapture) -> Attempt {
    let pending = &waiting.pending;
    let Some(pixels) = capture.pixels() else {
        return Attempt::Failed;
    };
    let size = pixels.size();
    if !still_valid(state, pending) || (size.w, size.h) != pending.output_size {
        return Attempt::Failed;
    }
    let generation = pixels.generation();
    let seen = pending.manager.seen(&pending.output, pending.overlay_cursor);
    let damage = if waiting.with_damage {
        let damage = match pixels.damage_since(seen) {
            Some(rects) => region_damage(pending.region, &rects),
            None => vec![(0, 0, pending.region.width as u32, pending.region.height as u32)],
        };
        if damage.is_empty() {
            // Nothing in the requested area changed since this client's
            // last copy; keep the frame until a repaint brings damage.
            return Attempt::Wait;
        }
        damage
    } else {
        Vec::new()
    };
    if let Err(error) = deliver(state, waiting, index, capture) {
        tracing::debug!(%error, "screencopy failed");
        return Attempt::Failed;
    }
    for (x, y, width, height) in damage {
        waiting.frame.damage(x, y, width, height);
    }
    // Both SHM rows and blitted dmabufs are top-down: no y_invert.
    waiting.frame.flags(zwlr_screencopy_frame_v1::Flags::empty());
    let (hi, lo, nsec) = split_timestamp(state.clock.now().into());
    waiting.frame.ready(hi, lo, nsec);
    pending
        .manager
        .mark_seen(&pending.output, pending.overlay_cursor, generation);
    Attempt::Done
}

/// Copy the refreshed target into the client's buffer.
fn deliver(state: &mut State, waiting: &WaitingFrame, index: usize, capture: &mut ScreencopyCapture) -> Result<(), String> {
    let stride = ShmStride::Exact;
    deliver_buffer(state, index, capture, &waiting.buffer, waiting.dmabuf.as_ref(), waiting.pending.region, stride)
}

/// Which SHM strides a capture protocol accepts.
#[derive(Clone, Copy)]
pub(super) enum ShmStride {
    /// Exactly four bytes per pixel, as wlr-screencopy advertises.
    Exact,
    /// Any stride that holds a row, as ext-image-copy-capture allows.
    AtLeastRow,
}

/// Copy `region` of a refreshed target into `buffer`: a GPU blit for a
/// dmabuf, a read-back and conversion for SHM. Shared with
/// ext-image-copy-capture.
pub(super) fn deliver_buffer(
    state: &mut State,
    index: usize,
    capture: &mut ScreencopyCapture,
    buffer: &WlBuffer,
    dmabuf: Option<&Dmabuf>,
    region: Region,
    stride: ShmStride,
) -> Result<(), String> {
    if let Some(dmabuf) = dmabuf {
        let mut dmabuf = dmabuf.clone();
        let region = smithay::utils::Rectangle::new((region.x, region.y).into(), (region.width, region.height).into());
        return state.deliver_screencopy(index, capture, ScreencopyDelivery::Dmabuf { dmabuf: &mut dmabuf, region });
    }
    state.deliver_screencopy(index, capture, ScreencopyDelivery::ReadBack)?;
    let frame = capture.pixels().and_then(|pixels| pixels.frame()).ok_or("missing read-back")?;
    write_shm(buffer, frame, region, stride)
}

/// Refresh the retained target of `output` and hand it to `use_target`,
/// then keep it for the next request. A target whose refresh failed is
/// dropped, so the next request starts from a fresh one with full damage.
/// Shared with ext-image-copy-capture.
pub(super) fn with_refreshed_capture<T>(
    state: &mut State,
    output: &Output,
    overlay_cursor: bool,
    use_target: impl FnOnce(&mut State, usize, &mut ScreencopyCapture) -> T,
) -> Result<T, String> {
    let index = output_index(state, output).ok_or("output is gone")?;
    let mut capture = take_capture(state, output, overlay_cursor);
    state.refresh_screencopy(index, overlay_cursor, &mut capture)?;
    let result = use_target(state, index, &mut capture);
    state.screencopy.captures.push((output.clone(), overlay_cursor, capture));
    Ok(result)
}

/// One more pending capture against the shared server-wide quota.
pub(super) fn acquire_lease(state: &State) -> Option<Lease> {
    state.screencopy.quota.acquire()
}

/// Retry frames waiting for damage on the output at `index`, just before it
/// is repainted. Frames whose output went away or changed fail.
pub fn service_waiting(state: &mut State, index: usize) {
    super::image_copy_capture::service_waiting(state, index);
    if state.screencopy.waiting.is_empty() {
        return;
    }
    let waiting = std::mem::take(&mut state.screencopy.waiting);
    let mut keep = Vec::with_capacity(waiting.len());
    for frame in waiting {
        if !frame.frame.is_alive() {
            continue;
        }
        let target = still_valid(state, &frame.pending)
            .then(|| output_index(state, &frame.pending.output))
            .flatten();
        if target.is_some_and(|target| target != index) {
            keep.push(frame);
            continue;
        }
        let result = if target.is_some() { attempt(state, &frame) } else { Attempt::Failed };
        match result {
            Attempt::Done => {}
            Attempt::Wait => keep.push(frame),
            Attempt::Failed => frame.frame.failed(),
        }
    }
    keep.append(&mut state.screencopy.waiting);
    state.screencopy.waiting = keep;
}

/// Drop every retained target and fail every waiting frame. Used when the
/// session starts locking, so no pre-lock pixels survive.
pub fn invalidate(state: &mut State) {
    super::image_copy_capture::invalidate(state);
    state.screencopy.captures.clear();
    state.screencopy.offered.clear();
    for frame in std::mem::take(&mut state.screencopy.waiting) {
        if frame.frame.is_alive() {
            frame.frame.failed();
        }
    }
}

/// Forget targets of removed outputs and fail frames that can no longer complete.
pub fn prune_outputs(state: &mut State) {
    super::image_copy_capture::prune_outputs(state);
    let mut captures = std::mem::take(&mut state.screencopy.captures);
    captures.retain(|(output, _, capture)| {
        output_index(state, output).is_some()
            && output.current_mode().is_some_and(|mode| capture.pixels().is_some_and(|pixels| pixels.size() == mode.size))
    });
    state.screencopy.captures = captures;
    let mut offered = std::mem::take(&mut state.screencopy.offered);
    offered.retain(|_, pending| still_valid(state, pending));
    state.screencopy.offered = offered;
    let waiting = std::mem::take(&mut state.screencopy.waiting);
    let mut keep = Vec::with_capacity(waiting.len());
    for frame in waiting {
        if !frame.frame.is_alive() {
            continue;
        }
        if still_valid(state, &frame.pending) {
            keep.push(frame);
        } else {
            frame.frame.failed();
        }
    }
    keep.append(&mut state.screencopy.waiting);
    state.screencopy.waiting = keep;
}

impl GlobalDispatch<ZwlrScreencopyManagerV1, ()> for State {
    fn can_view(client: Client, _: &()) -> bool {
        crate::state::is_trusted(&client)
    }

    fn bind(
        _: &mut Self,
        _: &DisplayHandle,
        _: &Client,
        resource: New<ZwlrScreencopyManagerV1>,
        _: &(),
        init: &mut DataInit<'_, Self>,
    ) {
        init.init(resource, Arc::new(ManagerData::default()));
    }
}

impl Dispatch<ZwlrScreencopyManagerV1, Arc<ManagerData>> for State {
    fn request(
        state: &mut Self,
        _: &Client,
        manager_resource: &ZwlrScreencopyManagerV1,
        request: zwlr_screencopy_manager_v1::Request,
        manager: &Arc<ManagerData>,
        _: &DisplayHandle,
        init: &mut DataInit<'_, Self>,
    ) {
        let (frame, overlay_cursor, output, region) = match request {
            zwlr_screencopy_manager_v1::Request::CaptureOutput {
                frame,
                overlay_cursor,
                output,
            } => (frame, overlay_cursor, output, None),
            zwlr_screencopy_manager_v1::Request::CaptureOutputRegion {
                frame,
                overlay_cursor,
                output,
                x,
                y,
                width,
                height,
            } => (frame, overlay_cursor, output, Some((x, y, width, height))),
            zwlr_screencopy_manager_v1::Request::Destroy => return,
            _ => return,
        };
        let manager_version = manager_resource.version();
        let mut pending = prepare_frame(state, manager, &output, overlay_cursor != 0, region);
        if let Some(pending) = pending.as_mut().filter(|_| frame_version_offers_dmabuf(manager_version)) {
            if let Some(index) = output_index(state, &pending.output) {
                pending.dmabuf_formats = state.screencopy_dmabuf_info(index)
                    .formats.into_iter().map(|(code, _)| code).collect();
            }
        }
        // Even rejected new_ids must be initialized before sending failed.
        let frame = init.init(frame, FrameData { used: AtomicBool::new(pending.is_none()) });
        if let Some(pending) = pending {
            let region = pending.region;
            // The protocol sends the SHM buffer event once, even in v3.
            // Keep the original first advertised format for older clients.
            frame.buffer(
                wl_shm::Format::Argb8888,
                region.width as u32,
                region.height as u32,
                region.width as u32 * 4,
            );
            if frame.version() >= 3 {
                for &format in &pending.dmabuf_formats {
                    frame.linux_dmabuf(format as u32, region.width as u32, region.height as u32);
                }
                frame.buffer_done();
            }
            state.screencopy.offered.insert(frame.id(), pending);
        } else {
            frame.failed();
        }
    }
}

impl Dispatch<ZwlrScreencopyFrameV1, FrameData> for State {
    fn request(
        state: &mut Self,
        _: &Client,
        frame: &ZwlrScreencopyFrameV1,
        request: zwlr_screencopy_frame_v1::Request,
        data: &FrameData,
        _: &DisplayHandle,
        _: &mut DataInit<'_, Self>,
    ) {
        let (buffer, with_damage) = match request {
            zwlr_screencopy_frame_v1::Request::Copy { buffer } => (buffer, false),
            zwlr_screencopy_frame_v1::Request::CopyWithDamage { buffer } => (buffer, true),
            zwlr_screencopy_frame_v1::Request::Destroy => return,
            _ => return,
        };
        if data.used.swap(true, Ordering::Relaxed) {
            frame.post_error(
                zwlr_screencopy_frame_v1::Error::AlreadyUsed,
                "frame has already completed",
            );
            return;
        }
        let Some(pending) = state.screencopy.offered.remove(&frame.id()) else {
            frame.failed();
            return;
        };
        let dmabuf = get_dmabuf(&buffer).ok().cloned();
        if let Some(dmabuf) = &dmabuf {
            let size = dmabuf.size();
            if !dmabuf_fits((size.w, size.h), dmabuf.format().code, pending.region, &pending.dmabuf_formats) {
                frame.failed();
                return;
            }
        }
        let waiting = WaitingFrame {
            frame: frame.clone(),
            buffer,
            dmabuf,
            pending,
            with_damage,
        };
        // A pre-lock frame must not become usable again after unlock.
        match attempt(state, &waiting) {
            Attempt::Done => {}
            Attempt::Wait => state.screencopy.waiting.push(waiting),
            Attempt::Failed => frame.failed(),
        }
    }

    fn destroyed(
        state: &mut Self,
        _: smithay::reexports::wayland_server::backend::ClientId,
        frame: &ZwlrScreencopyFrameV1,
        _: &FrameData,
    ) {
        // Also covers disconnects, including clients that never sent copy.
        let id = frame.id();
        state.screencopy.offered.remove(&id);
        state.screencopy.waiting.retain(|waiting| waiting.frame.id() != id);
    }
}

/// Frames of version 3 managers advertise dmabuf formats before `buffer_done`.
fn frame_version_offers_dmabuf(manager_version: u32) -> bool {
    manager_version >= 3
}

/// A client dmabuf is used only if it has the advertised size and one of the
/// advertised formats. Modifiers are the client's choice: the copy fails if
/// the renderer cannot import them.
fn dmabuf_fits(size: (i32, i32), format: Fourcc, region: Region, offered: &[Fourcc]) -> bool {
    size == (region.width, region.height) && offered.contains(&format)
}

#[allow(unsafe_code)]
fn write_shm_bytes(dst: *mut u8, offset: usize, src: &[u8]) {
    // SAFETY: Caller verified `offset + src.len() <= pool_len` inside
    // Smithay's `with_buffer_contents_mut`, which installs a SIGBUS guard for
    // truncated client pools. Using a raw pointer copy avoids creating a
    // Rust `&mut [u8]` alias over client-shared memory.
    unsafe {
        std::ptr::copy_nonoverlapping(src.as_ptr(), dst.add(offset), src.len());
    }
}

fn write_shm(buffer: &WlBuffer, captured: &CapturedFrame, region: Region, stride: ShmStride) -> Result<(), String> {
    with_buffer_contents_mut(buffer, |ptr, len, spec| {
        let format = match spec.format {
            wl_shm::Format::Argb8888 => PixelFormat::Argb8888,
            wl_shm::Format::Xrgb8888 => PixelFormat::Xrgb8888,
            _ => return Err("unsupported SHM format".into()),
        };
        let row = region.width.checked_mul(4).ok_or("SHM row overflow")?;
        let stride_fits = match stride {
            ShmStride::Exact => spec.stride == row,
            ShmStride::AtLeastRow => spec.stride >= row,
        };
        if spec.width != region.width || spec.height != region.height || !stride_fits {
            return Err("SHM dimensions or stride differ from advertisement".into());
        }
        let offset = usize::try_from(spec.offset).map_err(|_| "negative SHM offset")?;
        let stride = usize::try_from(spec.stride).map_err(|_| "negative SHM stride")?;
        let bytes = stride
            .checked_mul(region.height as usize)
            .ok_or("SHM size overflow")?;
        if offset
            .checked_add(bytes)
            .filter(|end| *end <= len)
            .is_none()
        {
            return Err("SHM buffer exceeds pool".into());
        }
        rgba_to_shm_region(
            &captured.rgba,
            (captured.size.w, captured.size.h),
            region,
            format,
            stride,
            bytes,
            |start, line| write_shm_bytes(ptr, offset + start, line),
        )
        .map_err(str::to_owned)
    })
    .map_err(|error| error.to_string())?
}

// Self-contained pixel/quota logic can be tested without a Wayland runtime.
mod conversion {
    use smithay::utils::{Buffer, Physical, Rectangle, Size, Transform};
    use std::{
        sync::{
            atomic::{AtomicUsize, Ordering},
            Arc,
        },
        time::Duration,
    };

    const MAX_PENDING_FRAMES: usize = 32;
    const MAX_FRAME_BYTES: usize = 64_000_000;

    #[derive(Clone, Copy, Debug, PartialEq, Eq)]
    pub(in crate::handlers) struct Region {
        pub x: i32,
        pub y: i32,
        pub width: i32,
        pub height: i32,
    }

    pub(in crate::handlers) fn validate_region(
        output: (i32, i32),
        rect: (i32, i32, i32, i32),
    ) -> Option<Region> {
        let (x, y, width, height) = rect;
        if output.0 <= 0
            || output.1 <= 0
            || x < 0
            || y < 0
            || width <= 0
            || height <= 0
            || x.checked_add(width)? > output.0
            || y.checked_add(height)? > output.1
        {
            return None;
        }
        let bytes = (width as usize)
            .checked_mul(4)?
            .checked_mul(height as usize)?;
        if bytes > MAX_FRAME_BYTES {
            return None;
        }
        Some(Region {
            x,
            y,
            width,
            height,
        })
    }

    #[derive(Clone, Copy)]
    pub(super) enum PixelFormat {
        Argb8888,
        Xrgb8888,
    }

    pub(super) fn physical_region(
        size: (i32, i32),
        scale: f64,
        requested: Option<(i32, i32, i32, i32)>,
    ) -> Option<Region> {
        if !scale.is_finite() || scale <= 0.0 {
            return None;
        }
        let Some((x, y, width, height)) = requested else {
            return validate_region(size, (0, 0, size.0, size.1));
        };
        // Match rounded xdg-output logical extents, then round pixel coverage
        // outwards. The last logical pixel can extend past the physical edge.
        let logical = (
            (f64::from(size.0) / scale).round(),
            (f64::from(size.1) / scale).round(),
        );
        if logical.0 > f64::from(i32::MAX) || logical.1 > f64::from(i32::MAX) {
            return None;
        }
        validate_region((logical.0 as i32, logical.1 as i32), (x, y, width, height))?;
        let left = (f64::from(x) * scale).floor();
        let top = (f64::from(y) * scale).floor();
        let right = (f64::from(x.checked_add(width)?) * scale).ceil().min(f64::from(size.0));
        let bottom = (f64::from(y.checked_add(height)?) * scale).ceil().min(f64::from(size.1));
        validate_region(size, (left as i32, top as i32, (right - left) as i32, (bottom - top) as i32))
    }

    /// The requested area in buffer coordinates of the output's readback.
    ///
    /// `requested` is in the output's logical (upright) space. It is scaled
    /// and rounded outwards in upright physical space, then mapped through the
    /// output transform the same way Smithay maps output space into a buffer.
    pub(super) fn buffer_region(
        mode: (i32, i32),
        transform: Transform,
        scale: f64,
        requested: Option<(i32, i32, i32, i32)>,
    ) -> Option<Region> {
        let upright = transform.transform_size(Size::<i32, Physical>::from(mode));
        let physical = physical_region((upright.w, upright.h), scale, requested)?;
        let rect = crate::render::screencopy_target::upright_to_buffer(
            Rectangle::<i32, Physical>::new((physical.x, physical.y).into(), (physical.width, physical.height).into())
                .to_logical(1),
            Size::from(mode),
            transform,
        );
        validate_region(mode, (rect.loc.x, rect.loc.y, rect.size.w, rect.size.h))
    }

    /// Clip buffer-space damage to `region` and make it region-relative.
    pub(super) fn region_damage(region: Region, damage: &[Rectangle<i32, Buffer>]) -> Vec<(u32, u32, u32, u32)> {
        let area = Rectangle::<i32, Buffer>::new((region.x, region.y).into(), (region.width, region.height).into());
        damage
            .iter()
            .filter_map(|rect| rect.intersection(area))
            .filter(|rect| rect.size.w > 0 && rect.size.h > 0)
            .map(|rect| (
                (rect.loc.x - region.x) as u32,
                (rect.loc.y - region.y) as u32,
                rect.size.w as u32,
                rect.size.h as u32,
            ))
            .collect()
    }

    pub(super) fn rgba_to_shm_region(
        rgba: &[u8],
        size: (i32, i32),
        region: Region,
        format: PixelFormat,
        stride: usize,
        capacity: usize,
        mut write_row: impl FnMut(usize, &[u8]),
    ) -> Result<(), &'static str> {
        validate_region(size, (region.x, region.y, region.width, region.height))
            .ok_or("invalid pixel region")?;
        let source_stride = (size.0 as usize)
            .checked_mul(4)
            .ok_or("source stride overflow")?;
        let source_len = source_stride
            .checked_mul(size.1 as usize)
            .ok_or("source size overflow")?;
        let row_bytes = region.width as usize * 4;
        let destination_len = stride
            .checked_mul(region.height as usize)
            .ok_or("destination size overflow")?;
        if rgba.len() < source_len
            || stride < row_bytes
            || capacity < destination_len
            || destination_len > MAX_FRAME_BYTES
        {
            return Err("pixel buffer too small or exceeds limit");
        }
        // Validate the whole frame before writing. Only stage pixels, never client padding.
        let mut line = Vec::new();
        line.try_reserve_exact(row_bytes)
            .map_err(|_| "cannot allocate conversion buffer")?;
        line.resize(row_bytes, 0);
        for row in 0..region.height as usize {
            let source = (region.y as usize + row) * source_stride + region.x as usize * 4;
            for (rgba, pixel) in rgba[source..source + row_bytes]
                .chunks_exact(4)
                .zip(line.chunks_exact_mut(4))
            {
                let alpha = match format {
                    PixelFormat::Argb8888 => rgba[3],
                    PixelFormat::Xrgb8888 => 255,
                };
                pixel.copy_from_slice(&[rgba[2], rgba[1], rgba[0], alpha]);
            }
            write_row(row * stride, &line);
        }
        Ok(())
    }

    pub(in crate::handlers) fn split_timestamp(time: Duration) -> (u32, u32, u32) {
        (
            (time.as_secs() >> 32) as u32,
            time.as_secs() as u32,
            time.subsec_nanos(),
        )
    }

    #[derive(Default)]
    pub(super) struct Quota(Arc<AtomicUsize>);

    pub(in crate::handlers) struct Lease(Arc<AtomicUsize>);

    impl Quota {
        pub fn acquire(&self) -> Option<Lease> {
            let mut count = self.0.load(Ordering::Relaxed);
            loop {
                if count >= MAX_PENDING_FRAMES {
                    return None;
                }
                match self.0.compare_exchange_weak(
                    count, count + 1, Ordering::Relaxed, Ordering::Relaxed,
                ) {
                    Ok(_) => return Some(Lease(self.0.clone())),
                    Err(current) => count = current,
                }
            }
        }
    }

    impl Drop for Lease {
        fn drop(&mut self) {
            self.0.fetch_sub(1, Ordering::Relaxed);
        }
    }

    #[cfg(test)]
    mod tests {
        use super::*;

        #[test]
        fn full_output_and_subregion_are_valid() {
            assert_eq!(
                validate_region((640, 480), (0, 0, 640, 480)),
                Some(Region {
                    x: 0,
                    y: 0,
                    width: 640,
                    height: 480
                })
            );
            assert_eq!(
                validate_region((640, 480), (600, 400, 40, 80)),
                Some(Region {
                    x: 600,
                    y: 400,
                    width: 40,
                    height: 80
                })
            );
        }

        #[test]
        fn logical_regions_scale_outwards_and_clip_only_rounding_at_the_edge() {
            assert_eq!(physical_region((8, 6), 2.0, Some((1, 1, 2, 1))),
                Some(Region { x: 2, y: 2, width: 4, height: 2 }));
            assert_eq!(physical_region((10, 10), 1.5, Some((1, 1, 1, 1))),
                Some(Region { x: 1, y: 1, width: 2, height: 2 }));
            assert_eq!(physical_region((101, 101), 2.0, Some((50, 50, 1, 1))),
                Some(Region { x: 100, y: 100, width: 1, height: 1 }));
            assert!(physical_region((8, 6), 2.0, Some((3, 0, 2, 1))).is_none());
            assert_eq!(physical_region((8, 6), 2.0, None),
                Some(Region { x: 0, y: 0, width: 8, height: 6 }));
        }

        #[test]
        fn normal_buffer_regions_match_physical_regions() {
            for requested in [None, Some((1, 1, 2, 1)), Some((0, 0, 4, 3))] {
                assert_eq!(buffer_region((8, 6), Transform::Normal, 2.0, requested),
                    physical_region((8, 6), 2.0, requested));
            }
        }

        #[test]
        fn rotated_regions_map_into_the_mode_sized_buffer() {
            // A 64x32 mode shown rotated is a 32x64 upright output.
            for transform in [Transform::_90, Transform::_270, Transform::Flipped90, Transform::Flipped270] {
                assert_eq!(buffer_region((64, 32), transform, 1.0, None),
                    Some(Region { x: 0, y: 0, width: 64, height: 32 }), "{transform:?}");
                // A tall upright region becomes a wide buffer region.
                let region = buffer_region((64, 32), transform, 1.0, Some((2, 4, 6, 20))).unwrap();
                assert_eq!((region.width, region.height), (20, 6), "{transform:?}");
                let expected = crate::render::screencopy_target::upright_to_buffer(
                    Rectangle::<i32, Physical>::new((2, 4).into(), (6, 20).into()).to_logical(1),
                    Size::from((64, 32)), transform);
                assert_eq!((region.x, region.y), (expected.loc.x, expected.loc.y), "{transform:?}");
                // Upright coordinates beyond the rotated width are rejected.
                assert!(buffer_region((64, 32), transform, 1.0, Some((30, 0, 4, 4))).is_none());
                assert!(buffer_region((64, 32), transform, 1.0, Some((0, 60, 4, 4))).is_some());
            }
            for transform in [Transform::_180, Transform::Flipped, Transform::Flipped180] {
                let region = buffer_region((64, 32), transform, 2.0, Some((1, 2, 3, 4))).unwrap();
                assert_eq!((region.width, region.height), (6, 8), "{transform:?}");
            }
        }

        #[test]
        fn damage_is_clipped_to_the_region_and_made_relative() {
            let region = Region { x: 10, y: 20, width: 30, height: 40 };
            let rect = |x, y, w, h| Rectangle::<i32, Buffer>::new((x, y).into(), (w, h).into());
            assert_eq!(region_damage(region, &[
                rect(0, 0, 5, 5),
                rect(15, 25, 5, 5),
                rect(35, 55, 100, 100),
                rect(0, 0, 1000, 1000),
            ]), vec![(5, 5, 5, 5), (25, 35, 5, 5), (0, 0, 30, 40)]);
            assert!(region_damage(region, &[]).is_empty());
            assert!(region_damage(region, &[rect(40, 20, 5, 5)]).is_empty(), "touching edges are not damage");
        }

        #[test]
        fn invalid_scales_and_unrepresentable_logical_sizes_are_rejected() {
            for scale in [0.0, -1.0, f64::NAN, f64::INFINITY, f64::NEG_INFINITY] {
                assert!(physical_region((8, 6), scale, None).is_none());
                assert!(physical_region((8, 6), scale, Some((0, 0, 1, 1))).is_none());
            }
            assert!(physical_region((8, 6), f64::MIN_POSITIVE, Some((0, 0, 1, 1))).is_none());
        }

        #[test]
        fn invalid_and_overflowing_regions_are_rejected() {
            for rect in [
                (-1, 0, 1, 1),
                (0, -1, 1, 1),
                (0, 0, 0, 1),
                (0, 0, 1, 0),
                (0, 0, -1, 1),
                (0, 0, 1, -1),
                (639, 0, 2, 1),
                (0, 479, 1, 2),
                (i32::MAX, 0, 1, 1),
                (0, i32::MAX, 1, 1),
                (1, 0, i32::MAX, 1),
                (0, 1, 1, i32::MAX),
            ] {
                assert!(validate_region((640, 480), rect).is_none(), "{rect:?}");
            }
            assert!(validate_region((i32::MAX, i32::MAX), (0, 0, i32::MAX, i32::MAX)).is_none());
            for size in [(0, 480), (640, 0), (-1, 480), (640, -1)] {
                assert!(validate_region(size, (0, 0, 1, 1)).is_none());
            }
        }

        // Pre-optimization conversion and full-frame staging for valid test inputs.
        fn reference_copy(
            rgba: &[u8],
            size: (i32, i32),
            region: Region,
            format: PixelFormat,
            stride: usize,
            dst: &mut [u8],
        ) {
            let bytes = stride * region.height as usize;
            let mut frame = Vec::new();
            frame.try_reserve_exact(bytes).unwrap();
            frame.resize(bytes, 0);
            let row_bytes = region.width as usize * 4;
            for row in 0..region.height as usize {
                let start = ((row + region.y as usize) * size.0 as usize + region.x as usize) * 4;
                let line = &mut frame[row * stride..row * stride + row_bytes];
                for (p, out) in rgba[start..start + row_bytes]
                    .chunks_exact(4)
                    .zip(line.chunks_exact_mut(4))
                {
                    let alpha = match format {
                        PixelFormat::Argb8888 => p[3],
                        PixelFormat::Xrgb8888 => 255,
                    };
                    out.copy_from_slice(&[p[2], p[1], p[0], alpha]);
                }
            }
            for (row, line) in frame.chunks_exact(stride).enumerate() {
                dst[row * stride..row * stride + row_bytes].copy_from_slice(&line[..row_bytes]);
            }
        }

        #[test]
        fn shm_copy_matches_full_frame_including_padding_and_tail() {
            let size = (71, 9);
            let source: Vec<_> = (0..71 * 9 * 4).map(|i| (i * 37 + i / 4) as u8).collect();
            for width in [1, 3, 4, 7, 8, 15, 16, 17, 31, 32, 33, 67] {
                let region = validate_region(size, (4, 2, width, 7)).unwrap();
                for stride in [width as usize * 4, width as usize * 4 + 13] {
                    for format in [PixelFormat::Argb8888, PixelFormat::Xrgb8888] {
                        let mut expected = vec![0x5a; stride * 7 + 11];
                        let mut actual = expected.clone();
                        reference_copy(&source, size, region, format, stride, &mut expected);
                        copy_into(&source, size, region, format, stride, &mut actual).unwrap();
                        assert_eq!(actual, expected, "width={width}, stride={stride}");
                    }
                }
            }
        }

        fn copy_into(
            rgba: &[u8],
            size: (i32, i32),
            region: Region,
            format: PixelFormat,
            stride: usize,
            dst: &mut [u8],
        ) -> Result<(), &'static str> {
            rgba_to_shm_region(rgba, size, region, format, stride, dst.len(), |start, line| {
                dst[start..start + line.len()].copy_from_slice(line);
            })
        }

        #[test]
        #[ignore = "release benchmark of RGBA conversion and SHM row copies"]
        fn bench_rgba_to_shm_copy() {
            use std::{hint::black_box, time::Instant};

            for (width, height, padding) in [(1920, 1200, 0), (3839, 2400, 4)] {
                let size = (width, height);
                let region = validate_region(size, (0, 0, width, height)).unwrap();
                let stride = width as usize * 4 + padding;
                let source: Vec<_> = (0..width * height * 4).map(|i| (i * 37) as u8).collect();
                let mut dst = vec![0; stride * height as usize];
                for (name, format) in [("ARGB", PixelFormat::Argb8888), ("XRGB", PixelFormat::Xrgb8888)] {
                    let mut samples = [[Duration::ZERO; 15]; 2];
                    for i in 0..15 {
                        for variant in [i % 2, 1 - i % 2] {
                            let src = black_box(&source);
                            let format = black_box(format);
                            let start = Instant::now();
                            if variant == 0 {
                                reference_copy(src, size, region, format, stride, &mut dst);
                            } else {
                                copy_into(src, size, region, format, stride, &mut dst).unwrap();
                            }
                            black_box(&dst);
                            samples[variant][i] = start.elapsed();
                        }
                    }
                    let [before, after] = samples.map(|mut times| {
                        times.sort_unstable();
                        times[7]
                    });
                    eprintln!("{name} {width}x{height} stride={stride} median {before:?} -> {after:?}");
                }
            }
        }

        #[test]
        fn argb_and_xrgb_convert_channels_and_alpha() {
            let region = validate_region((2, 1), (0, 0, 2, 1)).unwrap();
            for (format, expected) in [
                (PixelFormat::Argb8888, [3, 2, 1, 4, 30, 20, 10, 40]),
                (PixelFormat::Xrgb8888, [3, 2, 1, 255, 30, 20, 10, 255]),
            ] {
                let mut bytes = [0; 8];
                copy_into(
                    &[1, 2, 3, 4, 10, 20, 30, 40],
                    (2, 1),
                    region,
                    format,
                    8,
                    &mut bytes,
                )
                .unwrap();
                assert_eq!(bytes, expected);
            }
        }

        #[test]
        fn cropped_rows_preserve_custom_stride_padding_for_both_formats() {
            let source = [
                1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23,
                24,
            ];
            let region = validate_region((3, 2), (1, 0, 2, 2)).unwrap();
            for (format, alpha1, alpha2, alpha3, alpha4) in [
                (PixelFormat::Argb8888, 8, 12, 20, 24),
                (PixelFormat::Xrgb8888, 255, 255, 255, 255),
            ] {
                let mut bytes = [99; 26];
                copy_into(&source, (3, 2), region, format, 12, &mut bytes).unwrap();
                assert_eq!(
                    bytes,
                    [
                        7, 6, 5, alpha1, 11, 10, 9, alpha2, 99, 99, 99, 99, 19, 18, 17, alpha3, 23,
                        22, 21, alpha4, 99, 99, 99, 99, 99, 99
                    ]
                );
            }
        }

        #[test]
        fn cropping_with_nonzero_y_selects_the_correct_row() {
            let region = validate_region((2, 2), (1, 1, 1, 1)).unwrap();
            let mut bytes = [0; 4];
            copy_into(
                &[0, 0, 0, 0, 1, 1, 1, 1, 2, 2, 2, 2, 3, 4, 5, 6],
                (2, 2),
                region,
                PixelFormat::Argb8888,
                4,
                &mut bytes,
            )
            .unwrap();
            assert_eq!(bytes, [5, 4, 3, 6]);
        }

        #[test]
        fn padded_frame_over_limit_is_rejected_before_any_row_is_written() {
            let region = validate_region((1, 2), (0, 0, 1, 2)).unwrap();
            let stride = MAX_FRAME_BYTES / 2 + 1;
            assert!(rgba_to_shm_region(
                &[0; 8],
                (1, 2),
                region,
                PixelFormat::Xrgb8888,
                stride,
                stride * 2,
                |_, _| panic!("wrote pixels from an oversized frame"),
            )
            .is_err());
        }

        #[test]
        fn short_buffers_and_invalid_strides_fail_without_mutation() {
            let region = validate_region((2, 2), (0, 0, 2, 2)).unwrap();
            for (source_len, stride, destination_len) in [
                (15, 8, 16),
                (16, 8, 15),
                (16, 7, 16),
                (16, 12, 23),
                (16, usize::MAX, 16),
            ] {
                let source = vec![1; source_len];
                let mut bytes = vec![99; destination_len];
                assert!(copy_into(
                    &source,
                    (2, 2),
                    region,
                    PixelFormat::Argb8888,
                    stride,
                    &mut bytes
                )
                .is_err());
                assert!(bytes.iter().all(|byte| *byte == 99));
            }
        }

        #[test]
        fn converter_revalidates_region_instead_of_trusting_the_caller() {
            let region = Region {
                x: i32::MAX,
                y: 0,
                width: 1,
                height: 1,
            };
            assert!(copy_into(
                &[0; 4],
                (1, 1),
                region,
                PixelFormat::Argb8888,
                4,
                &mut [0; 4]
            )
            .is_err());
        }

        #[test]
        fn timestamps_split_seconds_without_losing_nanoseconds() {
            for (time, expected) in [
                (Duration::ZERO, (0, 0, 0)),
                (
                    Duration::new(u64::from(u32::MAX), 999_999_999),
                    (0, u32::MAX, 999_999_999),
                ),
                (Duration::new(1_u64 << 32, 1), (1, 0, 1)),
                (
                    Duration::new(0x1234_5678_9abc_def0, 123_456_789),
                    (0x1234_5678, 0x9abc_def0, 123_456_789),
                ),
                (Duration::new(u64::MAX, 0), (u32::MAX, u32::MAX, 0)),
            ] {
                assert_eq!(split_timestamp(time), expected);
            }
        }

        #[test]
        fn quota_is_bounded_and_returns_capacity_on_drop() {
            let quota = Quota::default();
            let mut leases: Vec<_> = (0..32).map(|_| quota.acquire().unwrap()).collect();
            assert!(quota.acquire().is_none());
            drop(leases.pop());
            let replacement = quota.acquire().unwrap();
            assert!(quota.acquire().is_none());
            drop(leases);
            drop(replacement);
            assert_eq!(quota.0.load(Ordering::Relaxed), 0);
            let all: Vec<_> = (0..32).map(|_| quota.acquire().unwrap()).collect();
            assert_eq!(all.len(), 32);
        }

        #[test]
        fn single_use_take_and_disconnect_return_quota_exactly_once() {
            let quota = Quota::default();
            let mut pending = Some(quota.acquire().unwrap());
            drop(pending.take());
            drop(pending.take());
            assert_eq!(quota.0.load(Ordering::Relaxed), 0);
            let pending = Some(quota.acquire().unwrap());
            drop(pending);
            assert_eq!(quota.0.load(Ordering::Relaxed), 0);
        }

        #[test]
        fn concurrent_clients_share_one_server_limit() {
            let quota = Arc::new(Quota::default());
            let barrier = Arc::new(std::sync::Barrier::new(65));
            let accepted = Arc::new(AtomicUsize::new(0));
            let workers: Vec<_> = (0..64).map(|_| {
                let (quota, barrier, accepted) = (quota.clone(), barrier.clone(), accepted.clone());
                std::thread::spawn(move || {
                    let lease = quota.acquire();
                    if lease.is_some() { accepted.fetch_add(1, Ordering::Relaxed); }
                    barrier.wait();
                    barrier.wait();
                    drop(lease);
                })
            }).collect();
            barrier.wait();
            let total = accepted.load(Ordering::Relaxed);
            let pending = quota.0.load(Ordering::Relaxed);
            barrier.wait();
            for worker in workers { worker.join().unwrap(); }
            assert_eq!(total, 32);
            assert_eq!(pending, 32);
            assert_eq!(quota.0.load(Ordering::Relaxed), 0);
        }
    }
}

#[cfg(test)]
mod dmabuf_tests {
    use super::*;

    #[test]
    fn only_version_three_frames_offer_dmabuf_formats() {
        assert!(!frame_version_offers_dmabuf(1));
        assert!(!frame_version_offers_dmabuf(2));
        assert!(frame_version_offers_dmabuf(3));
    }

    #[test]
    fn dmabufs_must_match_the_advertised_size_and_format() {
        let region = Region { x: 10, y: 20, width: 64, height: 32 };
        let offered = [Fourcc::Argb8888, Fourcc::Xrgb8888];
        assert!(dmabuf_fits((64, 32), Fourcc::Xrgb8888, region, &offered));
        assert!(dmabuf_fits((64, 32), Fourcc::Argb8888, region, &offered));
        assert!(!dmabuf_fits((32, 64), Fourcc::Xrgb8888, region, &offered), "rotated size");
        assert!(!dmabuf_fits((65, 32), Fourcc::Xrgb8888, region, &offered));
        assert!(!dmabuf_fits((64, 32), Fourcc::Abgr8888, region, &offered), "format never offered");
        assert!(!dmabuf_fits((64, 32), Fourcc::Xrgb8888, region, &[]), "SHM-only frames reject dmabufs");
    }
}
