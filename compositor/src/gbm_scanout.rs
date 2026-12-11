// SPDX-License-Identifier: GPL-3.0-or-later
//! Bounded parsing of DRM IN_FORMATS and deterministic EGL/KMS modifier
//! negotiation. No unsafe reads of unaligned kernel property blobs.
use std::{fs::File, io};
use smithay::{
    backend::allocator::{gbm::{GbmAllocator, GbmBuffer, GbmBufferFlags, GbmDevice}, format::FormatSet, Allocator, Fourcc, Modifier},
    reexports::drm::{control::{self, plane, property}, DriverCapability},
};

fn invalid(message: &str) -> io::Error {
    io::Error::new(io::ErrorKind::InvalidData, message)
}

fn u32_at(blob: &[u8], offset: usize) -> Option<u32> {
    Some(u32::from_ne_bytes(blob.get(offset..offset.checked_add(4)?)?.try_into().ok()?))
}
fn u64_at(blob: &[u8], offset: usize) -> Option<u64> {
    Some(u64::from_ne_bytes(blob.get(offset..offset.checked_add(8)?)?.try_into().ok()?))
}

/// Linux drm_format_modifier_blob v1 header (6 u32s), format array
/// and 24-byte modifier entries. Each bit is relative to its entry offset.
fn parse_modifiers(blob: &[u8], fourcc: u32) -> io::Result<Vec<Modifier>> {
    let read = |offset| u32_at(blob, offset).ok_or_else(|| invalid("truncated IN_FORMATS header"));
    if read(0)? != 1 || read(4)? != 0 {
        return Err(invalid("unsupported IN_FORMATS header"));
    }
    let count = read(8)? as usize;
    let formats = read(12)? as usize;
    let mod_count = read(16)? as usize;
    let modifiers = read(20)? as usize;
    let range = |start: usize, n: usize, stride: usize| {
        start >= 24 && n.checked_mul(stride).and_then(|len| start.checked_add(len))
            .is_some_and(|end| end <= blob.len())
    };
    if !range(formats, count, 4) || !range(modifiers, mod_count, 24) || count > 4096 || mod_count > 4096 {
        return Err(invalid("invalid IN_FORMATS array bounds"));
    }
    let mut found = Vec::new();
    for i in 0..mod_count {
        let at = modifiers + i * 24;
        let mask = u64_at(blob, at).ok_or_else(|| invalid("truncated modifier mask"))?;
        let base = u32_at(blob, at + 8).ok_or_else(|| invalid("truncated modifier offset"))? as usize;
        let value = u64_at(blob, at + 16).ok_or_else(|| invalid("truncated modifier value"))?;
        let modifier = Modifier::from(value);
        for bit in 0..64 {
            if mask & (1u64 << bit) == 0 { continue; }
            let index = base.checked_add(bit).filter(|index| *index < count)
                .ok_or_else(|| invalid("modifier references nonexistent format"))?;
            if u32_at(blob, formats + index * 4) == Some(fourcc) && !found.contains(&modifier) {
                found.push(modifier);
            }
        }
    }
    Ok(found)
}

/// Every `(fourcc, modifier)` the plane accepts. Missing IN_FORMATS yields an empty list.
pub fn plane_formats(device: &impl control::Device, plane: plane::Handle) -> Vec<(u32, u64)> {
    let mut found = Vec::new();
    let Ok(props) = device.get_properties(plane) else { return found };
    let (ids, values) = props.as_props_and_values();
    for (&id, &value) in ids.iter().zip(values) {
        let Ok(info) = device.get_property(id) else { continue };
        if info.name().to_bytes() != b"IN_FORMATS" { continue; }
        if let property::Value::Blob(blob) = info.value_type().convert_value(value) {
            if let Ok(blob) = device.get_property_blob(blob) {
                for format in all_formats(&blob) {
                    for modifier in parse_modifiers(&blob, format).unwrap_or_default() {
                        found.push((format, u64::from(modifier)));
                    }
                }
            }
        }
        break;
    }
    found
}

fn all_formats(blob: &[u8]) -> Vec<u32> {
    let (Some(count), Some(offset)) = (u32_at(blob, 8), u32_at(blob, 12)) else { return Vec::new() };
    (0..count.min(4096) as usize).filter_map(|index| u32_at(blob, (offset as usize).checked_add(index * 4)?)).collect()
}

pub fn candidates(device: &impl control::Device, plane: plane::Handle, egl: &FormatSet) -> io::Result<Vec<Modifier>> {
    let mut kms = vec![Modifier::Invalid];
    if device.get_driver_capability(DriverCapability::AddFB2Modifiers)? != 0 {
        let props = device.get_properties(plane)?;
        let (ids, values) = props.as_props_and_values();
        for (&id, &value) in ids.iter().zip(values) {
            let info = device.get_property(id)?;
            if info.name().to_bytes() != b"IN_FORMATS" { continue; }
            if let property::Value::Blob(blob) = info.value_type().convert_value(value) {
                if blob != 0 {
                    kms = parse_modifiers(&device.get_property_blob(blob)?, Fourcc::Xrgb8888 as u32)?;
                }
            } else {
                return Err(invalid("IN_FORMATS is not a blob"));
            }
            break;
        }
    }
    let mut shared: Vec<_> = kms.into_iter().filter(|modifier| egl.iter().any(|format|
        format.code == Fourcc::Xrgb8888 && format.modifier == *modifier)).collect();
    // Prefer explicit vendor layouts, then linear, then implicit. Never
    // guess a tiled layout or silently substitute a different modifier.
    shared.sort_by_key(|modifier| (match modifier { Modifier::Invalid => 2, Modifier::Linear => 1, _ => 0 }, u64::from(*modifier)));
    shared.dedup();
    if shared.is_empty() {
        return Err(invalid("no common XRGB8888 KMS/EGL modifier"));
    }
    Ok(shared)
}

pub fn allocator(file: File) -> io::Result<GbmAllocator<File>> {
    Ok(GbmAllocator::new(GbmDevice::new(file)?, GbmBufferFlags::SCANOUT | GbmBufferFlags::RENDERING))
}

pub fn allocate(allocator: &mut GbmAllocator<File>, size: (u32, u32), modifier: Modifier) -> io::Result<GbmBuffer> {
    let bo = allocator.create_buffer(size.0, size.1, Fourcc::Xrgb8888, &[modifier])?;
    if smithay::backend::allocator::Buffer::format(&bo).modifier != modifier {
        return Err(invalid("GBM returned an unrequested modifier"));
    }
    Ok(bo)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn blob(mask: u64, base: u32, modifier: u64) -> Vec<u8> {
        let mut bytes = Vec::new();
        for value in [1u32, 0, 2, 24, 1, 32, Fourcc::Argb8888 as u32, Fourcc::Xrgb8888 as u32] {
            bytes.extend(value.to_ne_bytes());
        }
        bytes.extend(mask.to_ne_bytes());
        bytes.extend(base.to_ne_bytes());
        bytes.extend(0u32.to_ne_bytes());
        bytes.extend(modifier.to_ne_bytes());
        bytes
    }

    #[test]
    fn parses_only_requested_fourcc() {
        assert_eq!(parse_modifiers(&blob(2, 0, 0), Fourcc::Xrgb8888 as u32).unwrap(), vec![Modifier::Linear]);
        assert!(parse_modifiers(&blob(1, 0, 0), Fourcc::Xrgb8888 as u32).unwrap().is_empty());
        assert_eq!(parse_modifiers(&blob(1, 1, 0), Fourcc::Xrgb8888 as u32).unwrap(), vec![Modifier::Linear]);
    }

    #[test]
    fn rejects_truncated_and_out_of_range_records() {
        let valid = blob(2, 0, 0);
        for n in 0..valid.len() {
            assert!(parse_modifiers(&valid[..n], Fourcc::Xrgb8888 as u32).is_err());
        }
        assert!(parse_modifiers(&blob(4, 0, 0), Fourcc::Xrgb8888 as u32).is_err());
        assert!(parse_modifiers(&blob(1, u32::MAX, 0), Fourcc::Xrgb8888 as u32).is_err());
        let mut bad = valid;
        bad[12..16].copy_from_slice(&u32::MAX.to_ne_bytes());
        assert!(parse_modifiers(&bad, Fourcc::Xrgb8888 as u32).is_err());
    }
}
