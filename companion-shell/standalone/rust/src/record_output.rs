// SPDX-License-Identifier: MIT
//! Bound complete JSON records before acquiring the shared stdout lock.
use serde::ser::{Serialize, SerializeMap, Serializer};
use serde_json::{Map, Value};
use std::io::{self, Write};

pub(crate) const MAX_RECORD_BYTES: usize = 8 * 1024 * 1024;
// Retain ordinary window records across events, not a pathological large
// snapshot for the remainder of an otherwise idle session.
const RETAIN_BYTES: usize = 256 * 1024;

pub(crate) struct RecordBuffer {
    bytes: Vec<u8>,
    limit: usize,
}

impl RecordBuffer {
    pub(crate) fn new() -> Self {
        Self { bytes: Vec::new(), limit: MAX_RECORD_BYTES }
    }

    fn encode(&mut self, value: &impl Serialize) -> io::Result<&[u8]> {
        self.bytes.clear();
        if let Err(error) = serde_json::to_writer(&mut *self, value) {
            self.bytes.clear();
            self.release_large();
            return Err(io::Error::new(
                error.io_error_kind().unwrap_or(io::ErrorKind::Other),
                error,
            ));
        }
        Ok(&self.bytes)
    }

    pub(crate) fn encode_window(&mut self, value: &Value, epoch: u32) -> io::Result<&[u8]> {
        let fields = value.as_object().ok_or_else(|| {
            io::Error::new(io::ErrorKind::InvalidData, "window record is not an object")
        })?;
        self.encode(&WindowRecord { fields, epoch })
    }

    pub(crate) fn release_large(&mut self) {
        if self.bytes.capacity() > RETAIN_BYTES {
            self.bytes = Vec::new();
        }
    }
}

impl Write for RecordBuffer {
    fn write(&mut self, bytes: &[u8]) -> io::Result<usize> {
        // Reject before extending or reserving the buffer. In particular,
        // escaping a huge title must not allocate an unbounded second copy.
        if bytes.len() > self.limit - self.bytes.len() {
            return Err(io::Error::new(io::ErrorKind::InvalidData, "daemon record too large"));
        }
        let needed = self.bytes.len() + bytes.len();
        if needed > self.bytes.capacity() {
            let growth = self.bytes.capacity().saturating_mul(2).max(128).min(self.limit);
            let capacity = needed.max(growth);
            self.bytes.try_reserve_exact(capacity - self.bytes.len())
                .map_err(io::Error::other)?;
        }
        self.bytes.extend_from_slice(bytes);
        Ok(bytes.len())
    }

    fn flush(&mut self) -> io::Result<()> { Ok(()) }
}

struct WindowRecord<'a> {
    fields: &'a Map<String, Value>,
    epoch: u32,
}

impl Serialize for WindowRecord<'_> {
    fn serialize<S: Serializer>(&self, serializer: S) -> Result<S::Ok, S::Error> {
        let mut map = serializer.serialize_map(Some(
            self.fields.len() + if self.fields.contains_key("sessionEpoch") { 0 } else { 1 }
        ))?;
        for (key, value) in self.fields {
            if key != "sessionEpoch" {
                map.serialize_entry(key, value)?;
            }
        }
        // The daemon owns the epoch, even if a backend supplies the key.
        // Borrow the rest of the snapshot; the stream's dedup state is untouched.
        map.serialize_entry("sessionEpoch", &self.epoch)?;
        map.end()
    }
}

pub(crate) fn encode_record(value: &Value) -> io::Result<Vec<u8>> {
    let mut buffer = RecordBuffer::new();
    buffer.encode(value)?;
    Ok(buffer.bytes)
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde::ser::SerializeSeq;
    use serde_json::json;
    use std::{cell::Cell, hint::black_box, time::Instant};

    fn legacy_window(value: &Value, epoch: u32) -> Vec<u8> {
        let mut record = value.clone();
        record["sessionEpoch"] = json!(epoch);
        serde_json::to_vec(&record).unwrap()
    }

    #[test]
    fn window_projection_matches_legacy_without_mutating_snapshot() {
        let mut buffer = RecordBuffer::new();
        for value in [
            json!({}),
            json!({"sessionEpoch": 999, "windows": [{"id": "1", "title": "한글\n\"\\😀", "active": true}], "outputs": [], "ok": true}),
            json!({"kind":"error","ok":false,"detail":null}),
        ] {
            let original = value.clone();
            for epoch in [1, 2, 2_147_483_647] {
                let actual: Value = serde_json::from_slice(buffer.encode_window(&value, epoch).unwrap()).unwrap();
                let expected: Value = serde_json::from_slice(&legacy_window(&value, epoch)).unwrap();
                assert_eq!(actual, expected);
                assert_eq!(value, original);
            }
        }
        assert_eq!(buffer.encode_window(&json!([]), 1).unwrap_err().kind(), io::ErrorKind::InvalidData);
    }

    #[test]
    fn byte_limit_counts_escaping_utf8_and_epoch_and_allows_exact_boundary() {
        let value = json!({"title":"한글\n\\\"😀"});
        let plain = serde_json::to_vec(&value).unwrap();
        let projected = legacy_window(&value, 42);
        let mut buffer = RecordBuffer { bytes: Vec::new(), limit: plain.len() };
        assert_eq!(buffer.encode(&value).unwrap(), plain.as_slice());
        buffer.limit = projected.len() - 1;
        assert_eq!(buffer.encode_window(&value, 42).unwrap_err().kind(), io::ErrorKind::InvalidData);
        assert!(buffer.bytes.is_empty());
        buffer.limit += 1;
        let actual: Value = serde_json::from_slice(buffer.encode_window(&value, 42).unwrap()).unwrap();
        assert_eq!(actual, serde_json::from_slice::<Value>(&projected).unwrap());
    }

    // A producer with more data after the first oversized field proves that
    // serialization is interrupted, rather than rejected after building it.
    struct Oversized<'a>(&'a Cell<bool>);
    impl Serialize for Oversized<'_> {
        fn serialize<S: Serializer>(&self, serializer: S) -> Result<S::Ok, S::Error> {
            let mut seq = serializer.serialize_seq(Some(2))?;
            seq.serialize_element(&"x".repeat(4096))?;
            self.0.set(true);
            seq.serialize_element(&"never reached")?;
            seq.end()
        }
    }

    #[test]
    fn oversized_record_aborts_before_serializing_remaining_fields_and_recovers() {
        let visited = Cell::new(false);
        let mut buffer = RecordBuffer { bytes: Vec::new(), limit: 64 };
        assert_eq!(buffer.encode(&Oversized(&visited)).unwrap_err().kind(), io::ErrorKind::InvalidData);
        assert!(!visited.get());
        assert!(buffer.bytes.is_empty());
        assert!(buffer.bytes.capacity() <= 64);
        assert_eq!(buffer.encode(&json!({"ok":true})).unwrap(), br#"{"ok":true}"#);
    }

    #[test]
    fn ordinary_capacity_is_reused_but_large_capacity_is_released() {
        let mut buffer = RecordBuffer::new();
        buffer.encode(&json!({"title":"x".repeat(4096)})).unwrap();
        let capacity = buffer.bytes.capacity();
        buffer.release_large();
        buffer.encode(&json!({"ok":true})).unwrap();
        assert_eq!(buffer.bytes.capacity(), capacity);
        buffer.encode(&json!({"title":"x".repeat(RETAIN_BYTES + 1)})).unwrap();
        assert!(buffer.bytes.capacity() > RETAIN_BYTES);
        buffer.release_large();
        assert_eq!(buffer.bytes.capacity(), 0);
    }

    fn percentile(samples: &mut [u128], percent: usize) -> u128 {
        samples.sort_unstable();
        samples[(samples.len() * percent).div_ceil(100) - 1]
    }

    #[test]
    #[ignore = "opt-in release benchmark; no machine-dependent pass threshold"]
    fn paired_window_encoding_benchmark() {
        for count in [32, 512, 4096] {
            let value = json!({"version":1,"backend":"ext-toplevel","ok":true,"outputs":[],
                "capabilities":["window-list"],"windows": (0..count).map(|i| json!({
                    "id":format!("ext-toplevel:{i}"),"appId":"org.blender.Blender",
                    "title":format!("작업 {i} — project\\\".blend"),"active":i==0,
                    "output":null,"workspace":null
                })).collect::<Vec<_>>()});
            let mut buffer = RecordBuffer::new();
            let expected: Value = serde_json::from_slice(&legacy_window(&value, 1)).unwrap();
            let actual: Value = serde_json::from_slice(buffer.encode_window(&value, 1).unwrap()).unwrap();
            assert_eq!(actual, expected);
            buffer.release_large();
            let mut baseline = Vec::new();
            let mut candidate = Vec::new();
            for sample in 0..41 {
                for old in [sample % 2 == 0, sample % 2 != 0] {
                    let start = Instant::now();
                    for epoch in 1..=4 {
                        if old {
                            black_box(legacy_window(black_box(&value), epoch));
                        } else {
                            black_box(buffer.encode_window(black_box(&value), epoch).unwrap());
                            buffer.release_large();
                        }
                    }
                    let elapsed = start.elapsed().as_nanos() / 4;
                    if old { baseline.push(elapsed); } else { candidate.push(elapsed); }
                }
            }
            eprintln!("MM-RECORD windows={count} samples=41 baseline_p50_ns={} baseline_p95_ns={} candidate_p50_ns={} candidate_p95_ns={}",
                percentile(&mut baseline, 50), percentile(&mut baseline, 95),
                percentile(&mut candidate, 50), percentile(&mut candidate, 95));
        }
    }
}
