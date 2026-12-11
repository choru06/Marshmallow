// SPDX-License-Identifier: GPL-3.0-or-later
//! Pure hardware-cursor eligibility and image placement; no KMS I/O.

// The software Xcursor decoder also caps images at 512x512. Larger plane
// buffers would add memory cost without improving the supported images.
const MAX_CURSOR_DIMENSION: u32 = 512;
const MIN_CURSOR_DIMENSION: u32 = 8;

/// Driver cursor limits. A missing or unusable cursor plane means software cursor only.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) struct CursorPlaneCaps {
    pub(crate) has_cursor_plane: bool,
    pub(crate) max_width: u32,
    pub(crate) max_height: u32,
}

impl CursorPlaneCaps {
    /// Drivers that omit the capability use the historical 64x64 limit.
    pub(crate) fn from_capabilities(has_plane: bool, width: Option<u64>, height: Option<u64>) -> Self {
        let dimension = |value: Option<u64>| {
            let value = u32::try_from(value.unwrap_or(64)).ok()?;
            (MIN_CURSOR_DIMENSION..=MAX_CURSOR_DIMENSION).contains(&value).then_some(value)
        };
        let (width, height) = (dimension(width), dimension(height));
        // Do not manufacture valid capabilities from an explicitly invalid
        // report. The driver may require its exact cursor-buffer dimensions.
        Self {
            has_cursor_plane: has_plane && width.is_some() && height.is_some(),
            max_width: width.unwrap_or(64),
            max_height: height.unwrap_or(64),
        }
    }

    pub(crate) fn usable(self) -> bool {
        self.has_cursor_plane
            && (MIN_CURSOR_DIMENSION..=MAX_CURSOR_DIMENSION).contains(&self.max_width)
            && (MIN_CURSOR_DIMENSION..=MAX_CURSOR_DIMENSION).contains(&self.max_height)
    }

    pub(crate) fn preferred_size(self, requested: u32) -> Option<u32> {
        self.usable().then(|| requested.clamp(
            MIN_CURSOR_DIMENSION, self.max_width.min(self.max_height)))
    }
}

/// Everything besides driver caps that can force the software cursor.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) struct CursorRequest {
    pub(crate) size: (u32, u32),
    /// Output transform is anything but `Normal`; the plane cannot rotate.
    pub(crate) transformed: bool,
    /// Pointer confinement, lock or screen zoom needs the software path.
    pub(crate) confined_or_zoomed: bool,
    pub(crate) forced_software: bool,
}

pub(crate) fn can_use_hardware_cursor(caps: CursorPlaneCaps, request: CursorRequest) -> bool {
    caps.usable()
        && !request.forced_software
        && !request.transformed
        && !request.confined_or_zoomed
        && request.size.0 > 0
        && request.size.1 > 0
        && request.size.0 <= caps.max_width
        && request.size.1 <= caps.max_height
}

/// Top-left plane position in physical output pixels. The visible hotspot
/// stays on the pointer; the legacy cursor ioctl accepts negative positions.
pub(crate) fn plane_position(pointer: (f64, f64), hotspot: (u32, u32)) -> (i32, i32) {
    let axis = |value: f64, hot: u32| {
        let value = if value.is_finite() { value.round() } else { 0.0 };
        (value.clamp(-1.0e6, 1.0e6) as i32).saturating_sub(i32::try_from(hot).unwrap_or(i32::MAX))
    };
    (axis(pointer.0, hotspot.0), axis(pointer.1, hotspot.1))
}

/// Pad a tightly packed ARGB8888 image into the plane's fixed buffer. The
/// destination stride is `max_width * 4`; every unused pixel is transparent.
pub(crate) fn pad_cursor_image(
    pixels: &[u8],
    size: (u32, u32),
    plane: (u32, u32),
) -> Option<Vec<u8>> {
    if plane.0 > MAX_CURSOR_DIMENSION || plane.1 > MAX_CURSOR_DIMENSION {
        return None;
    }
    let (width, height) = (usize::try_from(size.0).ok()?, usize::try_from(size.1).ok()?);
    let (plane_w, plane_h) = (usize::try_from(plane.0).ok()?, usize::try_from(plane.1).ok()?);
    if width == 0 || height == 0 || width > plane_w || height > plane_h
        || pixels.len() != width.checked_mul(height)?.checked_mul(4)?
    {
        return None;
    }
    let length = plane_w.checked_mul(plane_h)?.checked_mul(4)?;
    let mut padded = Vec::new();
    padded.try_reserve_exact(length).ok()?;
    padded.resize(length, 0);
    for (source, target) in pixels.chunks_exact(width * 4).zip(padded.chunks_exact_mut(plane_w * 4)) {
        target[..width * 4].copy_from_slice(source);
    }
    Some(padded)
}

#[cfg(test)]
mod tests {
    use super::*;

    const CAPS: CursorPlaneCaps = CursorPlaneCaps { has_cursor_plane: true, max_width: 64, max_height: 64 };
    const REQUEST: CursorRequest = CursorRequest {
        size: (32, 32), transformed: false, confined_or_zoomed: false, forced_software: false,
    };

    #[test]
    fn eligible_only_when_every_condition_holds() {
        assert!(can_use_hardware_cursor(CAPS, REQUEST));
        assert!(can_use_hardware_cursor(CAPS, CursorRequest { size: (64, 64), ..REQUEST }));
        assert!(!can_use_hardware_cursor(CAPS, CursorRequest { size: (65, 32), ..REQUEST }));
        assert!(!can_use_hardware_cursor(CAPS, CursorRequest { size: (32, 65), ..REQUEST }));
        assert!(!can_use_hardware_cursor(CAPS, CursorRequest { size: (0, 32), ..REQUEST }));
        assert!(!can_use_hardware_cursor(CursorPlaneCaps { has_cursor_plane: false, ..CAPS }, REQUEST));
        assert!(!can_use_hardware_cursor(CAPS, CursorRequest { transformed: true, ..REQUEST }));
        assert!(!can_use_hardware_cursor(CAPS, CursorRequest { confined_or_zoomed: true, ..REQUEST }));
        assert!(!can_use_hardware_cursor(CAPS, CursorRequest { forced_software: true, ..REQUEST }));
    }

    #[test]
    fn capability_defaults_to_64_and_rejects_nonsense() {
        let default = CursorPlaneCaps::from_capabilities(true, None, None);
        assert_eq!((default.max_width, default.max_height), (64, 64));
        let zero = CursorPlaneCaps::from_capabilities(true, Some(0), Some(u64::MAX));
        assert_eq!((zero.max_width, zero.max_height), (64, 64));
        assert!(!zero.usable());
        let big = CursorPlaneCaps::from_capabilities(true, Some(256), Some(128));
        assert_eq!((big.max_width, big.max_height), (256, 128));
    }

    #[test]
    fn invalid_explicit_limits_disable_hardware_cursor_without_clamping_panic() {
        for dimension in [0, 1, 7, 513, u64::from(u32::MAX), u64::MAX] {
            for (width, height) in [(dimension, 64), (64, dimension)] {
                let caps = CursorPlaneCaps::from_capabilities(true, Some(width), Some(height));
                assert!(!caps.usable(), "{width}x{height}");
                assert_eq!(caps.preferred_size(24), None);
                assert!(!can_use_hardware_cursor(caps, REQUEST));
            }
        }
        assert_eq!(CursorPlaneCaps::from_capabilities(false, None, None).preferred_size(24), None);
        assert_eq!(CursorPlaneCaps::from_capabilities(true, None, None).preferred_size(128), Some(64));
        assert_eq!(CursorPlaneCaps::from_capabilities(true, Some(8), Some(16)).preferred_size(1), Some(8));
        assert_eq!(CursorPlaneCaps::from_capabilities(true, Some(512), Some(512)).preferred_size(1024), Some(512));
    }

    #[test]
    fn padding_rejects_oversized_plane_before_allocating() {
        let pixel = [0xff; 4];
        assert!(pad_cursor_image(&pixel, (1, 1), (513, 64)).is_none());
        assert!(pad_cursor_image(&pixel, (1, 1), (64, 513)).is_none());
        assert!(pad_cursor_image(&pixel, (1, 1), (u32::MAX, u32::MAX)).is_none());
        assert_eq!(pad_cursor_image(&pixel, (1, 1), (512, 512)).map(|buffer| buffer.len()), Some(1024 * 1024));
    }

    #[test]
    fn position_subtracts_hotspot_and_tolerates_edges() {
        assert_eq!(plane_position((100.4, 50.6), (4, 3)), (96, 48));
        assert_eq!(plane_position((0.0, 0.0), (8, 8)), (-8, -8));
        assert_eq!(plane_position((f64::NAN, f64::INFINITY), (1, 1)), (-1, -1));
    }

    #[test]
    fn padding_places_rows_and_validates_lengths() {
        let pixels = vec![0xff; 2 * 2 * 4];
        let padded = pad_cursor_image(&pixels, (2, 2), (4, 4)).unwrap();
        assert_eq!(padded.len(), 4 * 4 * 4);
        assert!(padded[..8].iter().all(|&byte| byte == 0xff));
        assert!(padded[8..16].iter().all(|&byte| byte == 0));
        assert!(padded[16..24].iter().all(|&byte| byte == 0xff));
        assert!(pad_cursor_image(&pixels, (2, 2), (1, 1)).is_none());
        assert!(pad_cursor_image(&pixels[1..], (2, 2), (4, 4)).is_none());
        assert!(pad_cursor_image(&[], (0, 0), (4, 4)).is_none());
    }
}
