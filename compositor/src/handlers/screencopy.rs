// SPDX-License-Identifier: GPL-3.0-or-later
//! SHM-only screencopy prototype, restricted to trusted clients.
//!
//! Integration: add `State::screencopy: ScreencopyState`, initialize it with
//! `Default::default()`, and call `register`. The backend must implement
//! `State::capture_screencopy_rgba(usize, bool) -> Result<CapturedFrame, String>`.

use std::sync::Mutex;

use smithay::{
    output::Output,
    reexports::{
        wayland_protocols_wlr::screencopy::v1::server::{
            zwlr_screencopy_frame_v1::{self, ZwlrScreencopyFrameV1},
            zwlr_screencopy_manager_v1::{self, ZwlrScreencopyManagerV1},
        },
        wayland_server::{
            protocol::{wl_buffer::WlBuffer, wl_output::WlOutput, wl_shm},
            Client, DataInit, Dispatch, DisplayHandle, GlobalDispatch, New, Resource,
        },
    },
    utils::Transform,
    wayland::shm::with_buffer_contents_mut,
};

use self::conversion::{
    physical_region, rgba_to_shm_region, split_timestamp, Lease, PixelFormat, Quota, Region,
};
use crate::{render::CapturedFrame, state::State};

/// Server-wide quota, shared by all manager bindings and all clients.
#[derive(Default)]
pub struct ScreencopyState {
    quota: Quota,
}

struct PendingFrame {
    _lease: Lease,
    output: Output,
    output_index: usize,
    lock_epoch: u64,
    output_size: (i32, i32),
    scale: f64,
    overlay_cursor: bool,
    region: Region,
}

/// Resource-local single-use state. Dropping a resource also returns its quota.
pub struct FrameData {
    pending: Mutex<Option<PendingFrame>>,
}

/// Register protocol versions 1 through 3. Sandboxed clients cannot see it.
pub fn register(dh: &DisplayHandle) {
    dh.create_global::<State, ZwlrScreencopyManagerV1, _>(3, ());
}

fn output_at(state: &State, index: usize) -> Option<&Output> {
    if index == 0 {
        Some(&state.output)
    } else {
        state
            .extra_outputs
            .get(index - 1)
            .map(|entry| &entry.output)
    }
}

fn prepare_frame(
    state: &State,
    resource: &WlOutput,
    overlay_cursor: bool,
    requested: Option<(i32, i32, i32, i32)>,
) -> Option<PendingFrame> {
    if state.lock.is_locked() {
        return None;
    }
    let output = Output::from_resource(resource)?;
    let index = if output == state.output {
        0
    } else {
        state
            .extra_outputs
            .iter()
            .position(|entry| entry.output == output)?
            + 1
    };
    let size = output.current_mode()?.size;
    let scale = output.current_scale().fractional_scale();
    // The backend readback is top-down and in untransformed mode pixels.
    // Reject transformed outputs rather than silently cropping the wrong area.
    if output.current_transform() != Transform::Normal || !scale.is_finite() || scale <= 0.0 {
        return None;
    }
    let region = physical_region((size.w, size.h), scale, requested)?;
    Some(PendingFrame {
        _lease: state.screencopy.quota.acquire()?,
        output,
        output_index: index,
        lock_epoch: state.lock_epoch,
        output_size: (size.w, size.h),
        scale,
        overlay_cursor,
        region,
    })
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
        init.init(resource, ());
    }
}

impl Dispatch<ZwlrScreencopyManagerV1, ()> for State {
    fn request(
        state: &mut Self,
        _: &Client,
        _: &ZwlrScreencopyManagerV1,
        request: zwlr_screencopy_manager_v1::Request,
        _: &(),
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
        let pending = prepare_frame(state, &output, overlay_cursor != 0, region);
        let dimensions = pending.as_ref().map(|pending| pending.region);
        // Even rejected new_ids must be initialized before sending failed.
        let frame = init.init(
            frame,
            FrameData {
                pending: Mutex::new(pending),
            },
        );
        if let Some(region) = dimensions {
            // The protocol sends the SHM buffer event once, even in v3.
            // Keep the original first advertised format for older clients.
            frame.buffer(
                wl_shm::Format::Argb8888,
                region.width as u32,
                region.height as u32,
                region.width as u32 * 4,
            );
            if frame.version() >= 3 {
                frame.buffer_done();
            }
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
        let (buffer, damage) = match request {
            zwlr_screencopy_frame_v1::Request::Copy { buffer } => (buffer, false),
            zwlr_screencopy_frame_v1::Request::CopyWithDamage { buffer } => (buffer, true),
            zwlr_screencopy_frame_v1::Request::Destroy => {
                if let Ok(mut pending) = data.pending.lock() {
                    pending.take();
                }
                return;
            }
            _ => return,
        };
        let pending = match data.pending.lock() {
            Ok(mut pending) => pending.take(),
            Err(_) => {
                frame.failed();
                return;
            }
        };
        let Some(pending) = pending else {
            frame.post_error(
                zwlr_screencopy_frame_v1::Error::AlreadyUsed,
                "frame has already completed",
            );
            return;
        };
        // Validate identity as well as index: hot-unplug can shift indices.
        let unchanged = output_at(state, pending.output_index).is_some_and(|output| {
            output == &pending.output
                && output.current_mode().map(|mode| (mode.size.w, mode.size.h))
                    == Some(pending.output_size)
                && output.current_scale().fractional_scale() == pending.scale
                && output.current_transform() == Transform::Normal
        });
        // A pre-lock frame must not become usable again after unlock.
        if state.lock.is_locked() || pending.lock_epoch != state.lock_epoch || !unchanged {
            frame.failed();
            return;
        }
        let result = state
            .capture_screencopy_rgba(pending.output_index, pending.overlay_cursor)
            .and_then(|captured| {
                if state.lock.is_locked()
                    || pending.lock_epoch != state.lock_epoch
                    || (captured.size.w, captured.size.h) != pending.output_size
                {
                    return Err("output changed or session locked during capture".into());
                }
                write_shm(&buffer, &captured, pending.region)
            });
        if let Err(error) = result {
            tracing::debug!(%error, "screencopy failed");
            frame.failed();
            return;
        }
        if damage {
            frame.damage(
                0,
                0,
                pending.region.width as u32,
                pending.region.height as u32,
            );
        }
        frame.flags(zwlr_screencopy_frame_v1::Flags::empty());
        let (hi, lo, nsec) = split_timestamp(state.clock.now().into());
        frame.ready(hi, lo, nsec);
    }

    fn destroyed(
        _: &mut Self,
        _: smithay::reexports::wayland_server::backend::ClientId,
        _: &ZwlrScreencopyFrameV1,
        data: &FrameData,
    ) {
        // Also covers disconnects; no maintenance tick is required to prune.
        if let Ok(mut pending) = data.pending.lock() {
            pending.take();
        }
    }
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

fn write_shm(buffer: &WlBuffer, captured: &CapturedFrame, region: Region) -> Result<(), String> {
    with_buffer_contents_mut(buffer, |ptr, len, spec| {
        let format = match spec.format {
            wl_shm::Format::Argb8888 => PixelFormat::Argb8888,
            wl_shm::Format::Xrgb8888 => PixelFormat::Xrgb8888,
            _ => return Err("unsupported SHM format".into()),
        };
        if spec.width != region.width
            || spec.height != region.height
            || spec.stride != region.width * 4
        {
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
        let mut converted = Vec::new();
        converted
            .try_reserve_exact(bytes)
            .map_err(|_| "cannot allocate conversion buffer")?;
        converted.resize(bytes, 0);
        rgba_to_shm_region(
            &captured.rgba,
            (captured.size.w, captured.size.h),
            region,
            format,
            stride,
            &mut converted,
        )
        .map_err(str::to_owned)?;
        write_shm_bytes(ptr, offset, &converted);
        Ok(())
    })
    .map_err(|error| error.to_string())?
}

// Self-contained pixel/quota logic can be tested without a Wayland runtime.
mod conversion {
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
    pub(super) struct Region {
        pub x: i32,
        pub y: i32,
        pub width: i32,
        pub height: i32,
    }

    pub(super) fn validate_region(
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

    pub(super) fn rgba_to_shm_region(
        rgba: &[u8],
        size: (i32, i32),
        region: Region,
        format: PixelFormat,
        stride: usize,
        destination: &mut [u8],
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
            || destination.len() < destination_len
            || destination_len > MAX_FRAME_BYTES
        {
            return Err("pixel buffer too small or exceeds limit");
        }
        // All validation precedes mutation. Preserve row padding and trailing bytes.
        for row in 0..region.height as usize {
            let source = (region.y as usize + row) * source_stride + region.x as usize * 4;
            let destination_row = &mut destination[row * stride..row * stride + row_bytes];
            for (rgba, pixel) in rgba[source..source + row_bytes]
                .chunks_exact(4)
                .zip(destination_row.chunks_exact_mut(4))
            {
                let alpha = match format {
                    PixelFormat::Argb8888 => rgba[3],
                    PixelFormat::Xrgb8888 => 255,
                };
                pixel.copy_from_slice(&[rgba[2], rgba[1], rgba[0], alpha]);
            }
        }
        Ok(())
    }

    pub(super) fn split_timestamp(time: Duration) -> (u32, u32, u32) {
        (
            (time.as_secs() >> 32) as u32,
            time.as_secs() as u32,
            time.subsec_nanos(),
        )
    }

    #[derive(Default)]
    pub(super) struct Quota(Arc<AtomicUsize>);

    pub(super) struct Lease(Arc<AtomicUsize>);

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

        #[test]
        fn argb_and_xrgb_convert_channels_and_alpha() {
            let region = validate_region((2, 1), (0, 0, 2, 1)).unwrap();
            for (format, expected) in [
                (PixelFormat::Argb8888, [3, 2, 1, 4, 30, 20, 10, 40]),
                (PixelFormat::Xrgb8888, [3, 2, 1, 255, 30, 20, 10, 255]),
            ] {
                let mut bytes = [0; 8];
                rgba_to_shm_region(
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
                rgba_to_shm_region(&source, (3, 2), region, format, 12, &mut bytes).unwrap();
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
            rgba_to_shm_region(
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
                assert!(rgba_to_shm_region(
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
            assert!(rgba_to_shm_region(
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
