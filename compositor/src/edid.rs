// SPDX-License-Identifier: GPL-3.0-or-later
//! Monitor identity from a connector's EDID base block.
//!
//! Only the 128-byte base block is read: the PNP manufacturer code, the
//! product code, the numeric serial and the monitor name and serial string
//! descriptors. Anything that fails the header or checksum test is ignored,
//! so the output keeps the backend's own make and model.
//!
//! The identity is also kept on the [`Output`] so that wlr-output-management
//! and IPC can report the serial, which Smithay's `PhysicalProperties` does
//! not carry, and so that a monitor swapped on the same connector is shown
//! with its own identity once the connector has been probed again.

use std::sync::Mutex;

use smithay::output::Output;

const HEADER: [u8; 8] = [0x00, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0x00];
const BASE_BLOCK_LEN: usize = 128;
const DESCRIPTOR_OFFSETS: [usize; 4] = [54, 72, 90, 108];
const DESCRIPTOR_LEN: usize = 18;
const TAG_SERIAL: u8 = 0xFF;
const TAG_NAME: u8 = 0xFC;

/// Make, model and serial of the monitor behind an output.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct MonitorIdentity {
    /// Three-letter PNP manufacturer code such as `DEL`.
    pub make: String,
    /// The monitor name descriptor, else the product code as `0x40B2`.
    pub model: String,
    /// The serial string descriptor, else the numeric serial in decimal.
    pub serial: Option<String>,
}

/// Parse an EDID blob. `None` when it is too short, has no EDID header or
/// fails the base block checksum, or when the manufacturer code is invalid.
pub fn parse(edid: &[u8]) -> Option<MonitorIdentity> {
    let block = edid.get(..BASE_BLOCK_LEN)?;
    if block[..HEADER.len()] != HEADER {
        return None;
    }
    if block.iter().fold(0u8, |sum, byte| sum.wrapping_add(*byte)) != 0 {
        return None;
    }
    let make = pnp_id(u16::from_be_bytes([block[8], block[9]]))?;
    let product = u16::from_le_bytes([block[10], block[11]]);
    let number = u32::from_le_bytes([block[12], block[13], block[14], block[15]]);
    let mut name = None;
    let mut serial_text = None;
    for offset in DESCRIPTOR_OFFSETS {
        let descriptor = &block[offset..offset + DESCRIPTOR_LEN];
        // Display descriptors have a zero pixel clock; detailed timings do not.
        if descriptor[0] != 0 || descriptor[1] != 0 || descriptor[2] != 0 {
            continue;
        }
        let slot = match descriptor[3] {
            TAG_NAME => &mut name,
            TAG_SERIAL => &mut serial_text,
            _ => continue,
        };
        if slot.is_none() {
            *slot = descriptor_text(&descriptor[5..]);
        }
    }
    let model = name.unwrap_or_else(|| format!("0x{product:04X}"));
    let serial = serial_text.or_else(|| (number != 0).then(|| number.to_string()));
    Some(MonitorIdentity { make, model, serial })
}

/// Three letters of five bits each, `1` being `A`; bit 15 is reserved.
fn pnp_id(code: u16) -> Option<String> {
    let mut id = String::with_capacity(3);
    for shift in [10u16, 5, 0] {
        let letter = ((code >> shift) & 0x1F) as u8;
        if !(1..=26).contains(&letter) {
            return None;
        }
        id.push(char::from(b'A' + letter - 1));
    }
    Some(id)
}

/// Descriptor text ends at a line feed and is padded with spaces. Bytes that
/// are not printable ASCII are dropped; empty text counts as absent.
fn descriptor_text(bytes: &[u8]) -> Option<String> {
    let text: String = bytes
        .iter()
        .take_while(|byte| **byte != 0x0A)
        .filter(|byte| (0x20..=0x7E).contains(*byte))
        .map(|byte| char::from(*byte))
        .collect();
    let trimmed = text.trim();
    (!trimmed.is_empty()).then(|| trimmed.to_owned())
}

/// The last monitor identity read for an output.
struct OutputIdentity(Mutex<Option<MonitorIdentity>>);

/// Keep `identity` on `output`. `None` keeps the identity already known, so
/// a failed read or a backend that is closed for a moment (a VT switch)
/// does not take the monitor's name away.
pub(crate) fn remember(output: &Output, identity: Option<&MonitorIdentity>) {
    let Some(identity) = identity else { return };
    let slot = output.user_data().get_or_insert_threadsafe(|| OutputIdentity(Mutex::new(None)));
    let mut current = slot.0.lock().unwrap_or_else(|poisoned| poisoned.into_inner());
    if current.as_ref() != Some(identity) {
        *current = Some(identity.clone());
    }
}

/// The identity kept on `output`, else its Smithay make and model with no
/// serial (winit, headless and virtual outputs, or a display without EDID).
pub(crate) fn identity(output: &Output) -> MonitorIdentity {
    let known = output.user_data().get::<OutputIdentity>().and_then(|slot| {
        let current = slot.0.lock().unwrap_or_else(|poisoned| poisoned.into_inner());
        let copy = current.clone();
        copy
    });
    if let Some(known) = known {
        return known;
    }
    let physical = output.physical_properties();
    MonitorIdentity { make: physical.make, model: physical.model, serial: None }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn descriptor(tag: u8, text: &[u8]) -> [u8; DESCRIPTOR_LEN] {
        let mut bytes = [0u8; DESCRIPTOR_LEN];
        bytes[3] = tag;
        let mut body = [0x20u8; 13];
        body[..text.len()].copy_from_slice(text);
        if text.len() < body.len() {
            body[text.len()] = 0x0A;
        }
        bytes[5..].copy_from_slice(&body);
        bytes
    }

    fn fix_checksum(edid: &mut [u8; BASE_BLOCK_LEN]) {
        let sum = edid[..127].iter().fold(0u8, |sum, byte| sum.wrapping_add(*byte));
        edid[127] = 0u8.wrapping_sub(sum);
    }

    /// A base block shaped like a Dell U2720Q: one detailed timing, then a
    /// serial string, a monitor name and a range limits descriptor.
    fn dell(serial: &[u8], name: &[u8]) -> [u8; BASE_BLOCK_LEN] {
        let mut edid = [0u8; BASE_BLOCK_LEN];
        edid[..8].copy_from_slice(&HEADER);
        // "DEL": D=4, E=5, L=12.
        edid[8..10].copy_from_slice(&((4u16 << 10) | (5 << 5) | 12).to_be_bytes());
        edid[10..12].copy_from_slice(&0x40B2u16.to_le_bytes());
        edid[12..16].copy_from_slice(&0x4C4B_3732u32.to_le_bytes());
        edid[16] = 20;
        edid[17] = 30;
        edid[18] = 1;
        edid[19] = 4;
        // Detailed timing: a nonzero pixel clock (594 MHz in 10 kHz units).
        edid[54..56].copy_from_slice(&59400u16.to_le_bytes());
        edid[56] = 0x00;
        edid[58] = 0xF0;
        edid[72..90].copy_from_slice(&descriptor(TAG_SERIAL, serial));
        edid[90..108].copy_from_slice(&descriptor(TAG_NAME, name));
        let mut limits = descriptor(0xFD, &[]);
        limits[5..10].copy_from_slice(&[0x18, 0x4C, 0x1E, 0x8C, 0x3C]);
        edid[108..126].copy_from_slice(&limits);
        fix_checksum(&mut edid);
        edid
    }

    #[test]
    fn parses_make_model_and_serial_string() {
        let edid = dell(b"ABCD123", b"DELL U2720Q");
        assert_eq!(
            parse(&edid),
            Some(MonitorIdentity { make: "DEL".into(), model: "DELL U2720Q".into(), serial: Some("ABCD123".into()) })
        );
    }

    #[test]
    fn extension_blocks_after_the_base_block_are_ignored() {
        let mut blob = dell(b"ABCD123", b"DELL U2720Q").to_vec();
        blob.extend_from_slice(&[0x02; BASE_BLOCK_LEN]);
        assert_eq!(parse(&blob).map(|identity| identity.model), Some("DELL U2720Q".into()));
    }

    #[test]
    fn falls_back_to_product_code_and_numeric_serial() {
        let mut edid = dell(b"", b"");
        edid[72..90].copy_from_slice(&descriptor(0x10, &[]));
        edid[90..108].copy_from_slice(&descriptor(0x10, &[]));
        fix_checksum(&mut edid);
        let identity = parse(&edid).unwrap();
        assert_eq!(identity.make, "DEL");
        assert_eq!(identity.model, "0x40B2");
        assert_eq!(identity.serial.as_deref(), Some("1279997746"));
    }

    #[test]
    fn empty_descriptors_count_as_absent() {
        let edid = dell(b"   ", b"");
        let identity = parse(&edid).unwrap();
        assert_eq!(identity.model, "0x40B2");
        assert_eq!(identity.serial.as_deref(), Some("1279997746"));
    }

    #[test]
    fn no_serial_when_both_are_missing() {
        let mut edid = dell(b"", b"Panel");
        edid[12..16].copy_from_slice(&[0; 4]);
        fix_checksum(&mut edid);
        let identity = parse(&edid).unwrap();
        assert_eq!(identity.model, "Panel");
        assert_eq!(identity.serial, None);
    }

    #[test]
    fn text_stops_at_line_feed_and_drops_unprintable_bytes() {
        let edid = dell(b"S\x01N\x7F1 ", b"Name\nJunk");
        let identity = parse(&edid).unwrap();
        assert_eq!(identity.serial.as_deref(), Some("SN1"));
        assert_eq!(identity.model, "Name");
    }

    #[test]
    fn rejects_bad_header_checksum_and_short_blobs() {
        let good = dell(b"ABCD123", b"DELL U2720Q");
        let mut header = good;
        header[0] = 0x01;
        fix_checksum(&mut header);
        assert_eq!(parse(&header), None);
        let mut checksum = good;
        checksum[127] = checksum[127].wrapping_add(1);
        assert_eq!(parse(&checksum), None);
        assert_eq!(parse(&[]), None);
        assert_eq!(parse(&good[..127]), None);
    }

    #[test]
    fn output_keeps_the_last_identity_and_falls_back_to_physical_properties() {
        use smithay::output::{PhysicalProperties, Subpixel};
        let output = Output::new(
            "DP-1".into(),
            PhysicalProperties {
                size: (0, 0).into(),
                subpixel: Subpixel::Unknown,
                make: "Marshmallow".into(),
                model: "Native KMS GBM".into(),
            },
        );
        assert_eq!(
            identity(&output),
            MonitorIdentity { make: "Marshmallow".into(), model: "Native KMS GBM".into(), serial: None }
        );
        let first = parse(&dell(b"ABCD123", b"DELL U2720Q")).unwrap();
        remember(&output, Some(&first));
        // A failed read keeps the monitor's identity.
        remember(&output, None);
        assert_eq!(identity(&output), first);
        // Another monitor on the same connector replaces it.
        let swapped = parse(&dell(b"WXYZ999", b"DELL U2720Q")).unwrap();
        remember(&output, Some(&swapped));
        assert_eq!(identity(&output).serial.as_deref(), Some("WXYZ999"));
    }

    #[test]
    fn rejects_an_invalid_manufacturer_code() {
        let mut edid = dell(b"ABCD123", b"DELL U2720Q");
        edid[8..10].copy_from_slice(&[0, 0]);
        fix_checksum(&mut edid);
        assert_eq!(parse(&edid), None);
    }
}
