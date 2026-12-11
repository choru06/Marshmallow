// SPDX-License-Identifier: MIT
//! The snap zone editor's own small TOML profiles (`--helper snap-zones ...`),
//! as in snap_zone_profile.py. compositor.toml is never rewritten. A save needs
//! the revision the editor read, and a changed file is a "conflict".
use super::shell_helpers::home;
use crate::output_control::sha256_hex;
use serde_json::{json, Value};
use std::{env, ffi::CString, fs::{self, DirBuilder, File, Metadata, OpenOptions}, io::{self, Read, Write},
          os::{fd::AsRawFd, unix::fs::{DirBuilderExt, FileExt, MetadataExt, OpenOptionsExt}}, path::{Path, PathBuf}};

const MAX_BYTES: usize = 8192;
const HEADER: &str = "version = 1\n[snap_zones]\n";
const SLOTS: [&str; 3] = ["creative", "development", "everyday"];

#[derive(Debug, PartialEq)]
enum Fault { Conflict, Busy, Invalid }
type Outcome<T> = Result<T, Fault>;
impl From<io::Error> for Fault { fn from(_: io::Error) -> Self { Self::Invalid } }

#[derive(Clone, Debug, PartialEq)]
struct Zone { name: String, bounds: [u64; 4] }

fn check(zones: &[Zone]) -> Outcome<()> {
    let valid = zones.len() <= 32 && zones.iter().enumerate().all(|(at, zone)| {
        let [left, top, right, bottom] = zone.bounds;
        (1..=32).contains(&zone.name.len())
            && zone.name.bytes().all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'_' || b == b'-')
            && zones[..at].iter().all(|other| other.name != zone.name)
            && left < right && top < bottom && right <= 10_000 && bottom <= 10_000
    });
    if valid { Ok(()) } else { Err(Fault::Invalid) }
}

fn encode(zones: &[Zone]) -> Outcome<String> {
    check(zones)?;
    Ok(zones.iter().fold(HEADER.to_owned(), |mut text, Zone { name, bounds: [a, b, c, d] }| {
        text.push_str(&format!("{name} = [{a}, {b}, {c}, {d}]\n"));
        text
    }))
}

/// Only what `encode` writes: a file edited elsewhere is not overwritten.
fn decode(data: &[u8]) -> Outcome<Vec<Zone>> {
    let text = std::str::from_utf8(data).ok().filter(|_| data.len() <= MAX_BYTES).ok_or(Fault::Invalid)?;
    let zone = |line: &str| {
        let (name, rest) = line.split_once(" = [")?;
        let bounds: Vec<u64> = rest.strip_suffix(']')?.split(", ").map(|number| number.parse().ok()).collect::<Option<_>>()?;
        Some(Zone { name: name.to_owned(), bounds: bounds.try_into().ok()? })
    };
    let zones: Vec<Zone> = text.strip_prefix(HEADER).and_then(|body| body.lines().map(zone).collect()).ok_or(Fault::Invalid)?;
    if encode(&zones)? == text { Ok(zones) } else { Err(Fault::Invalid) }
}

pub(super) type Stamp = (u64, u64, u32, u64, (i64, i64), (i64, i64));
/// Everything that changes when a file's identity or contents do.
pub(super) fn stamp(info: &Metadata) -> Stamp {
    (info.dev(), info.ino(), info.mode(), info.size(), (info.mtime(), info.mtime_nsec()), (info.ctime(), info.ctime_nsec()))
}

/// The configuration folder, pinned even if it is renamed meanwhile.
struct Folder { path: PathBuf, pinned: File }

impl Folder {
    fn open(path: &Path) -> io::Result<Self> {
        let pinned = OpenOptions::new().read(true).custom_flags(libc::O_DIRECTORY).open(path)?;
        Ok(Self { path: path.to_path_buf(), pinned })
    }
    fn entry(&self, name: &str) -> PathBuf {
        Path::new("/proc/self/fd").join(self.pinned.as_raw_fd().to_string()).join(name)
    }
    fn stamp(&self, name: &str) -> io::Result<Option<Stamp>> {
        match fs::symlink_metadata(self.entry(name)) {
            Ok(info) => Ok(Some(stamp(&info))),
            Err(error) if error.kind() == io::ErrorKind::NotFound => Ok(None),
            Err(error) => Err(error),
        }
    }
    fn check(&self) -> Outcome<()> {
        let current = fs::metadata(&self.path).map_err(|error|
            if error.kind() == io::ErrorKind::NotFound { Fault::Conflict } else { Fault::Invalid })?;
        let pinned = self.pinned.metadata()?;
        if (current.dev(), current.ino()) == (pinned.dev(), pinned.ino()) { Ok(()) } else { Err(Fault::Conflict) }
    }
    /// The zones, their revision and the file's identity.
    fn read(&self, name: &str) -> Outcome<(Vec<Zone>, String, Option<Stamp>)> {
        let opened = OpenOptions::new().read(true).custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK).open(self.entry(name));
        let file = match opened {
            Err(error) if error.kind() == io::ErrorKind::NotFound => return Ok((Vec::new(), "missing".into(), None)),
            opened => opened?,
        };
        let info = file.metadata()?;
        if !info.is_file() { return Err(Fault::Invalid); }
        let before = stamp(&info);
        let mut data = Vec::new();
        (&file).take(MAX_BYTES as u64 + 1).read_to_end(&mut data)?;
        if stamp(&file.metadata()?) != before || self.stamp(name)? != Some(before) { return Err(Fault::Conflict); }
        Ok((decode(&data)?, sha256_hex(&data), Some(before)))
    }
    /// The lock must be this user's private file at its name.
    fn check_lock(&self, lock: &File, name: &str) -> Outcome<()> {
        let (info, named) = (lock.metadata()?, fs::symlink_metadata(self.entry(name))?);
        // SAFETY: no arguments.
        let uid = unsafe { libc::getuid() };
        let private = info.is_file() && info.uid() == uid && info.nlink() == 1 && info.mode() & 0o077 == 0;
        if private && (info.dev(), info.ino()) == (named.dev(), named.ino()) { Ok(()) } else { Err(Fault::Invalid) }
    }
}

fn read(base: &Path, name: &str) -> Outcome<(Vec<Zone>, String)> {
    let folder = match Folder::open(base) {
        Err(error) if error.kind() == io::ErrorKind::NotFound => return Ok((Vec::new(), "missing".into())),
        opened => opened?,
    };
    let (zones, revision, _) = folder.read(name)?;
    folder.check()?;
    Ok((zones, revision))
}

fn temporary_name() -> io::Result<String> {
    let mut random = [0u8; 16];
    // SAFETY: writes at most the buffer's length.
    if unsafe { libc::getrandom(random.as_mut_ptr().cast(), random.len(), 0) } != random.len() as isize {
        return Err(io::Error::last_os_error());
    }
    Ok(format!(".snap-zones-{}", random.map(|byte| format!("{byte:02x}")).concat()))
}

fn content(file: &File, expected: &[u8]) -> Outcome<()> {
    let mut data = vec![0; expected.len() + 1];
    let count = file.read_at(&mut data, 0)?;
    if data[..count] == *expected { Ok(()) } else { Err(Fault::Conflict) }
}

fn save(base: &Path, name: &str, zones: &[Zone], expected: &str) -> Outcome<String> {
    let text = encode(zones)?;
    let data = text.as_bytes();
    DirBuilder::new().recursive(true).mode(0o700).create(base)?;
    let folder = Folder::open(base)?;
    let lock_name = name.replace(".toml", ".lock");
    let lock = OpenOptions::new().read(true).write(true).create(true).truncate(false).mode(0o600)
        .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK).open(folder.entry(&lock_name))?;
    folder.check_lock(&lock, &lock_name)?;
    // SAFETY: an owned descriptor.
    if unsafe { libc::flock(lock.as_raw_fd(), libc::LOCK_EX | libc::LOCK_NB) } != 0 { return Err(Fault::Busy); }
    let (_, revision, before) = folder.read(name)?;
    if revision != expected { return Err(Fault::Conflict); }
    let staged = temporary_name()?;
    let file = OpenOptions::new().read(true).write(true).create_new(true).mode(0o600)
        .custom_flags(libc::O_NOFOLLOW).open(folder.entry(&staged))?;
    let published = publish(&folder, &file, data, &staged, name, &lock, &lock_name, before);
    // Never knowingly remove another file at the staging name.
    if let (Ok(Some(named)), Ok(own)) = (folder.stamp(&staged), file.metadata()) {
        if (named.0, named.1) == (own.dev(), own.ino()) { let _ = fs::remove_file(folder.entry(&staged)); }
    }
    let written = published?;
    // Linking and renaming change ctime: take a fresh receipt, then check it after the sync.
    let receipt = stamp(&file.metadata()?);
    if (receipt.0, receipt.1, receipt.2, receipt.3, receipt.4) != (written.0, written.1, written.2, written.3, written.4)
        || folder.stamp(name)? != Some(receipt) { return Err(Fault::Conflict); }
    folder.pinned.sync_all()?;
    folder.check()?;
    folder.check_lock(&lock, &lock_name)?;
    content(&file, data)?;
    if stamp(&file.metadata()?) != receipt || folder.stamp(name)? != Some(receipt) { return Err(Fault::Conflict); }
    Ok(sha256_hex(data))
}

#[allow(clippy::too_many_arguments)]
fn publish(folder: &Folder, mut file: &File, data: &[u8], staged: &str, name: &str, lock: &File, lock_name: &str, before: Option<Stamp>) -> Outcome<Stamp> {
    file.write_all(data)?;
    let written = stamp(&file.metadata()?);
    file.sync_all()?;
    folder.check()?;
    folder.check_lock(lock, lock_name)?;
    content(file, data)?;
    if folder.stamp(name)? != before || stamp(&file.metadata()?) != written || folder.stamp(staged)? != Some(written) {
        return Err(Fault::Conflict);
    }
    if before.is_some() {
        // The lock coordinates editors; this is no compare-and-swap against other writers.
        fs::rename(folder.entry(staged), folder.entry(name))?;
    } else {
        // Publish the verified inode itself, without replacing a competing file.
        let source = CString::new(format!("/proc/self/fd/{}", file.as_raw_fd())).map_err(|_| Fault::Invalid)?;
        let target = CString::new(name).map_err(|_| Fault::Invalid)?;
        // SAFETY: valid C strings and an owned directory descriptor.
        let linked = unsafe { libc::linkat(libc::AT_FDCWD, source.as_ptr(), folder.pinned.as_raw_fd(), target.as_ptr(), libc::AT_SYMLINK_FOLLOW) };
        if linked != 0 {
            let error = io::Error::last_os_error();
            return Err(if error.kind() == io::ErrorKind::AlreadyExists { Fault::Conflict } else { Fault::Invalid });
        }
    }
    Ok(written)
}

fn slot_file(slot: &str) -> Outcome<String> {
    if SLOTS.contains(&slot) { Ok(format!("marshmallow-snap-zones-{slot}.toml")) } else { Err(Fault::Invalid) }
}

fn slots(base: &Path) -> Value {
    SLOTS.iter().map(|slot| match slot_file(slot).and_then(|name| read(base, &name)) {
        Ok((zones, revision)) => json!({"id": slot, "revision": revision, "count": zones.len()}),
        // A broken slot must not prevent editing the active layout.
        Err(_) => json!({"id": slot, "revision": null, "count": 0}),
    }).collect()
}

fn parse_draft(draft: &str) -> Outcome<(Vec<Zone>, String)> {
    let request: Value = serde_json::from_str(draft).ok().filter(|_| draft.len() <= MAX_BYTES).ok_or(Fault::Invalid)?;
    let exact = |value: &Value, keys: [&str; 2]| value.as_object()
        .is_some_and(|fields| fields.len() == 2 && keys.iter().all(|key| fields.contains_key(*key)));
    if !exact(&request, ["rows", "revision"]) { return Err(Fault::Invalid); }
    let zone = |row: &Value| {
        if !exact(row, ["name", "bounds"]) { return None; }
        let bounds: Vec<u64> = row["bounds"].as_array()?.iter().map(Value::as_u64).collect::<Option<_>>()?;
        Some(Zone { name: row["name"].as_str()?.to_owned(), bounds: bounds.try_into().ok()? })
    };
    let zones = request["rows"].as_array().and_then(|rows| rows.iter().map(zone).collect::<Option<Vec<_>>>()).ok_or(Fault::Invalid)?;
    // Anything but a known revision can only be a conflict.
    Ok((zones, request["revision"].as_str().unwrap_or_default().to_owned()))
}

fn request(base: &Path, args: &[&str], draft: &str) -> Outcome<Value> {
    let (verb, name) = match args {
        ["slots"] => return Ok(json!({"ok": true, "slots": slots(base)})),
        [verb @ ("read" | "save")] => (*verb, "marshmallow-snap-zones.toml".to_owned()),
        [verb @ ("slot-read" | "slot-save"), slot] => (*verb, slot_file(slot)?),
        _ => return Err(Fault::Invalid),
    };
    let (zones, revision) = if verb.ends_with("save") {
        let (zones, expected) = parse_draft(draft)?;
        let revision = save(base, &name, &zones, &expected)?;
        (zones, revision)
    } else {
        read(base, &name)?
    };
    if verb == "slot-read" && revision == "missing" { return Err(Fault::Invalid); }
    let rows: Vec<Value> = zones.iter().map(|zone| json!({"name": zone.name, "bounds": zone.bounds})).collect();
    let mut reply = json!({"ok": true, "rows": rows, "revision": revision});
    if verb == "read" { reply["slots"] = slots(base); }
    Ok(reply)
}

/// One reply, always with a normal exit, as the editor expects.
pub(super) fn run(args: &[&str]) -> Value {
    let base = env::var_os("XDG_CONFIG_HOME").map(PathBuf::from).filter(|path| path.is_absolute())
        .or_else(|| home().map(|home| home.join(".config")));
    let draft = env::var("MARSHMALLOW_ZONE_DRAFT").unwrap_or_default();
    base.ok_or(Fault::Invalid).and_then(|base| request(&base, args, &draft))
        .unwrap_or_else(|fault| json!({"ok": false, "error": if fault == Fault::Conflict { "conflict" } else { "profile-error" }}))
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::os::unix::fs::{symlink, PermissionsExt};

    struct Base(PathBuf);
    impl Drop for Base {
        fn drop(&mut self) { let _ = fs::remove_dir_all(&self.0); }
    }
    fn base(name: &str) -> Base {
        let path = env::temp_dir().join(format!("mm-zones-{name}-{}", std::process::id()));
        let _ = fs::remove_dir_all(&path);
        Base(path)
    }
    const FILE: &str = "marshmallow-snap-zones.toml";
    /// Another test's fork can briefly hold a copy of the lock descriptor until it execs.
    fn request(base: &Path, args: &[&str], draft: &str) -> Outcome<Value> {
        for _ in 0..50 {
            match super::request(base, args, draft) {
                Err(Fault::Busy) => std::thread::sleep(std::time::Duration::from_millis(5)),
                result => return result,
            }
        }
        Err(Fault::Busy)
    }
    fn draft(revision: &str) -> String {
        json!({"rows": [{"name": "left", "bounds": [0, 0, 5000, 10000]}], "revision": revision}).to_string()
    }

    #[test]
    fn a_profile_is_saved_read_and_never_silently_overwritten() {
        let base = base("save");
        let missing = request(&base.0, &["read"], "").unwrap();
        assert_eq!((&missing["revision"], &missing["rows"], missing["slots"].as_array().unwrap().len()), (&json!("missing"), &json!([]), 3));
        let saved = request(&base.0, &["save"], &draft("missing")).unwrap();
        assert_eq!(fs::read_to_string(base.0.join(FILE)).unwrap(), format!("{HEADER}left = [0, 0, 5000, 10000]\n"));
        assert_eq!(fs::metadata(base.0.join(FILE)).unwrap().permissions().mode() & 0o777, 0o600);
        assert_eq!(request(&base.0, &["read"], "").unwrap()["revision"], saved["revision"]);
        // A stale editor, then the current one.
        assert_eq!(request(&base.0, &["save"], &draft("missing")), Err(Fault::Conflict));
        assert!(request(&base.0, &["save"], &draft(saved["revision"].as_str().unwrap())).is_ok());
        // Nothing staged is left behind.
        let mut names: Vec<_> = fs::read_dir(&base.0).unwrap().map(|entry| entry.unwrap().file_name().into_string().unwrap()).collect();
        names.sort();
        assert_eq!(names, ["marshmallow-snap-zones.lock", FILE]);
        fs::write(base.0.join(FILE), "version = 1\n[snap_zones]\n# mine\n").unwrap();
        assert_eq!(request(&base.0, &["read"], ""), Err(Fault::Invalid));
        assert_eq!(request(&base.0, &["save"], &draft("missing")), Err(Fault::Invalid));
    }

    #[test]
    fn slots_are_fixed_and_a_broken_one_is_only_unavailable() {
        let base = base("slots");
        assert_eq!(request(&base.0, &["slot-read", "everyday"], ""), Err(Fault::Invalid));
        request(&base.0, &["slot-save", "everyday"], &draft("missing")).unwrap();
        fs::write(base.0.join("marshmallow-snap-zones-creative.toml"), "x").unwrap();
        let slots = request(&base.0, &["slots"], "").unwrap()["slots"].clone();
        assert_eq!((&slots[0]["revision"], &slots[1]["revision"], &slots[2]["count"]), (&Value::Null, &json!("missing"), &json!(1)));
        for bad in [&["slot-read", "../x"][..], &["slot-save"], &["delete"], &[]] {
            assert_eq!(request(&base.0, bad, &draft("missing")), Err(Fault::Invalid), "{bad:?}");
        }
    }

    #[test]
    fn links_shared_locks_and_invalid_drafts_are_refused() {
        let base = base("unsafe");
        fs::create_dir_all(&base.0).unwrap();
        fs::write(base.0.join("other"), "").unwrap();
        symlink(base.0.join("other"), base.0.join(FILE)).unwrap();
        assert_eq!(request(&base.0, &["save"], &draft("missing")), Err(Fault::Invalid));
        fs::remove_file(base.0.join(FILE)).unwrap();
        fs::set_permissions(base.0.join("marshmallow-snap-zones.lock"), fs::Permissions::from_mode(0o644)).unwrap();
        assert_eq!(request(&base.0, &["save"], &draft("missing")), Err(Fault::Invalid));
        assert!(!base.0.join(FILE).exists());
        for rows in [json!([{"name": "A", "bounds": [0, 0, 1, 1]}]), json!([{"name": "a", "bounds": [1, 0, 1, 1]}]),
                     json!([{"name": "a", "bounds": [0, 0, 1, 10001]}]), json!([{"name": "a", "bounds": [0, 0, 1.5, 1]}]),
                     json!([{"name": "a", "bounds": [0, 0, 1]}]), json!([{"name": "a", "bounds": [0, 0, 1, 1], "x": 1}]),
                     json!([{"name": "a", "bounds": [0, 0, 1, 1]}, {"name": "a", "bounds": [0, 0, 1, 1]}]), json!({})] {
            let bad = json!({"rows": rows, "revision": "missing"}).to_string();
            let checked = parse_draft(&bad).and_then(|(zones, _)| check(&zones));
            assert_eq!(checked, Err(Fault::Invalid), "{bad}");
        }
    }
}
