// SPDX-License-Identifier: MIT
//! Storage in the control center: the home filesystem, a bounded estimate per
//! home folder, and removable drives through UDisks, including encrypted
//! volumes and powering a drive off. Nothing is deleted, formatted, forced or
//! run; a write needs the token of the row the user saw. A passphrase is read
//! once from stdin and handed only to UDisks' Unlock.
use super::{shell_helpers::{hidden, launch_file_manager, on_bus, on_bus_error, refusal, Refusal, Reply, NO_FILE_MANAGER}, unique_owner};
use crate::{capture::file_uri, output_control::sha256_hex};
use serde_json::{json, Value};
use std::{collections::{HashMap, HashSet, VecDeque}, ffi::{CStr, CString, OsStr, OsString}, fmt,
          fs::{self, File, Metadata, OpenOptions, ReadDir}, io::{self, Read},
          os::{fd::{AsFd, AsRawFd}, unix::{ffi::OsStrExt, fs::{MetadataExt, OpenOptionsExt}}},
          path::{Component, Path, PathBuf}, time::{Duration, Instant}};
use zbus::{Connection, Proxy, zvariant::{ObjectPath, OwnedObjectPath, OwnedValue, Value as Variant}};

pub(super) const MAX_ENTRIES: usize = 20_000;
pub(super) const SCAN_LIMIT: Duration = Duration::from_secs(3);
/// The largest integer JavaScript represents exactly.
const SAFE_INTEGER: u64 = (1 << 53) - 1;
const CHANGED_GROUP: Refusal = refusal("storage-changed", "폴더 정보가 바뀌었습니다. 다시 확인하세요.");
const OPEN_FAILED: Refusal = refusal("storage-open-failed", "폴더를 열지 못했습니다. 파일 관리자에서 확인하세요.");

fn digest(parts: &Value) -> String { sha256_hex(parts.to_string().as_bytes()) }

fn is_token(token: &str) -> bool {
    token.len() == 64 && token.bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
}

// ---- the home filesystem -------------------------------------------------------

pub(super) fn home_storage(home: Option<PathBuf>) -> Reply<Value> {
    home.and_then(|home| {
        let path = CString::new(home.as_os_str().as_bytes()).ok()?;
        // SAFETY: a valid C string and a zeroed struct the call fills in.
        let info = unsafe {
            let mut info: libc::statvfs = std::mem::zeroed();
            if libc::statvfs(path.as_ptr(), &mut info) != 0 { return None; }
            info
        };
        let block = if info.f_frsize != 0 { info.f_frsize } else { info.f_bsize };
        // f_bavail excludes space reserved from unprivileged users; f_bfree does not.
        let (total, available) = (block.checked_mul(info.f_blocks)?, block.checked_mul(info.f_bavail)?);
        (total > 0 && available <= total && total <= SAFE_INTEGER).then(|| json!({"total": total, "available": available}))
    }).ok_or(refusal("storage-unavailable", "저장 공간을 확인하지 못했습니다. 다시 확인하세요."))
}

// ---- home folders --------------------------------------------------------------

fn group_name(name: &str) -> bool {
    !name.is_empty() && name.chars().count() <= 255 && !matches!(name, "." | "..") && !name.contains('/') && !name.chars().any(hidden)
}

/// Binds a row to its observed home and directory; no inode or path is exposed.
fn group_token(home: &Path, root: &Metadata, kind: &str, name: &str, info: &Metadata) -> String {
    digest(&json!(["home-storage-group-v1", home.to_string_lossy(), root.dev(), root.ino(), kind, name,
                   info.dev(), info.ino(), info.ctime(), info.ctime_nsec()]))
}

/// A directory itself, never through a symlink.
fn open_dir(path: &Path) -> io::Result<File> {
    OpenOptions::new().read(true).custom_flags(libc::O_DIRECTORY | libc::O_NOFOLLOW | libc::O_NONBLOCK).open(path)
}

fn within(directory: &File, name: &OsStr) -> PathBuf {
    Path::new("/proc/self/fd").join(directory.as_raw_fd().to_string()).join(name)
}

fn list(directory: &File) -> io::Result<ReadDir> { fs::read_dir(within(directory, OsStr::new(""))) }

fn open_home(home: Option<PathBuf>) -> Option<(PathBuf, File, Metadata)> {
    let home = home.filter(|home| home.is_absolute())?.canonicalize().ok().filter(|home| home != Path::new("/"))?;
    let root = open_dir(&home).ok()?;
    let info = root.metadata().ok()?;
    Some((home, root, info))
}

pub(super) fn open_group(home: Option<PathBuf>, kind: &str, name: &str, token: &str) -> Reply<Value> {
    let known = match kind { "folder" => group_name(name), "files" => name.is_empty(), _ => false };
    let target = open_home(home).filter(|_| known && is_token(token)).and_then(|(home, root, root_info)| {
        let (target, info) = if kind == "folder" {
            (home.join(name), open_dir(&within(&root, name.as_ref())).ok()?.metadata().ok()?)
        } else {
            (home.clone(), root_info.clone())
        };
        let current = fs::symlink_metadata(&target).ok()?;
        let same = (current.dev(), current.ino(), current.ctime(), current.ctime_nsec())
            == (info.dev(), info.ino(), info.ctime(), info.ctime_nsec());
        (same && info.dev() == root_info.dev() && group_token(&home, &root_info, kind, name, &info) == token).then_some(target)
    }).ok_or(CHANGED_GROUP)?;
    let uri = file_uri(&target);
    launch_file_manager(&uri, &uri, NO_FILE_MANAGER, OPEN_FAILED)
}

struct Scan { deadline: Instant, scanned: usize, partial: bool, device: u64, directories: HashSet<(u64, u64)> }

/// Allocated bytes, counting a hard-linked file once.
fn allocated(scan: &mut Scan, info: &Metadata, seen: &mut HashSet<(u64, u64)>) -> u64 {
    if info.nlink() > 1 && !seen.insert((info.dev(), info.ino())) { return 0; }
    let size = info.blocks().saturating_mul(512);
    if size > SAFE_INTEGER { scan.partial = true; return 0; }
    size
}

/// A directory below home: each name with the identity it must still have.
type Chain = Vec<(OsString, u64, u64)>;

/// One top-level folder, read one entry at a time so that folders share the budget.
struct Cursor { pending: Vec<Chain>, chain: Chain, entries: Option<ReadDir>, next: Option<fs::DirEntry>, children: Vec<Chain>,
                seen: HashSet<(u64, u64)>, bytes: u64 }

impl Cursor {
    fn new(name: &str, info: &Metadata) -> Self {
        Self { pending: vec![vec![(name.into(), info.dev(), info.ino())]], chain: Vec::new(), entries: None, next: None,
               children: Vec::new(), seen: HashSet::new(), bytes: 0 }
    }

    /// Every ancestor is checked again from home: a moved or replaced folder is not followed.
    fn open(scan: &mut Scan, root: &File, chain: &Chain) -> Option<ReadDir> {
        let mut current: Option<File> = None;
        for (name, dev, ino) in chain {
            let child = open_dir(&within(current.as_ref().unwrap_or(root), name)).ok()?;
            let info = child.metadata().ok()?;
            if (info.dev(), info.ino()) != (*dev, *ino) { return None; }
            current = Some(child);
        }
        let (_, dev, ino) = chain.last()?;
        if !scan.directories.insert((*dev, *ino)) { return None; }
        list(&current?).ok()
    }

    /// Account for the entry found last time, then look for another without spending budget on it.
    fn step(&mut self, scan: &mut Scan, root: &File) -> bool {
        if let Some(entry) = self.next.take() {
            scan.scanned += 1;
            match entry.metadata() {
                Err(_) => scan.partial = true,
                Ok(info) if info.dev() != scan.device => (),
                Ok(info) if info.is_file() => self.bytes = self.bytes.saturating_add(allocated(scan, &info, &mut self.seen)),
                Ok(info) if info.is_dir() && self.chain.len() >= 24 => scan.partial = true,
                Ok(info) if info.is_dir() => {
                    let mut child = self.chain.clone();
                    child.push((entry.file_name(), info.dev(), info.ino()));
                    self.children.push(child);
                }
                Ok(_) => (),
            }
        }
        loop {
            if let Some(entries) = &mut self.entries {
                match entries.next() {
                    Some(Ok(entry)) => { self.next = Some(entry); return true; }
                    Some(Err(_)) => scan.partial = true,
                    None => (),
                }
                self.entries = None;
                self.pending.extend(self.children.drain(..).rev());
            }
            let Some(chain) = self.pending.pop() else { return false };
            if Instant::now() >= scan.deadline { scan.partial = true; return false; }
            self.entries = Self::open(scan, root, &chain);
            if self.entries.is_none() { scan.partial = true; }
            self.chain = chain;
        }
    }
}

/// A read-only estimate of what each folder directly in home allocates: no
/// symlink is followed, no file is opened and other filesystems are left out.
pub(super) fn breakdown(home: Option<PathBuf>, max_entries: usize, limit: Duration) -> Reply<Value> {
    const BATCH: usize = 32;
    let (home, root, root_info) = open_home(home).ok_or(refusal("storage-unavailable", "폴더별 용량을 확인하지 못했습니다."))?;
    let mut scan = Scan { deadline: Instant::now() + limit, scanned: 0, partial: false, device: root_info.dev(),
                          directories: HashSet::from([(root_info.dev(), root_info.ino())]) };
    let (mut direct, mut direct_seen, mut groups) = (0u64, HashSet::new(), Vec::new());
    let mut stopped = false;
    // Files directly in home first: a large folder may use up the shared budget.
    match list(&root) {
        Err(_) => scan.partial = true,
        Ok(entries) => for entry in entries {
            if scan.scanned >= max_entries || Instant::now() >= scan.deadline { scan.partial = true; stopped = true; break; }
            let Ok(entry) = entry else { scan.partial = true; break };
            scan.scanned += 1;
            match entry.metadata() {
                Err(_) => scan.partial = true,
                Ok(info) if info.dev() != scan.device => (),
                Ok(info) if info.is_file() => direct = direct.saturating_add(allocated(&mut scan, &info, &mut direct_seen)),
                Ok(info) if info.is_dir() => match entry.file_name().to_str().filter(|name| group_name(name)) {
                    Some(name) => groups.push((name.to_owned(), info)),
                    None => scan.partial = true,
                },
                Ok(_) => (),
            }
        },
    }
    let mut rows: Vec<(u64, &str, String, String)> = Vec::new();
    for (index, batch) in groups.chunks(BATCH).enumerate() {
        // Without budget, looking ahead can still prove the rest empty.
        if stopped || Instant::now() >= scan.deadline || (scan.scanned >= max_entries && scan.partial) { scan.partial = true; break; }
        let remaining = groups.len() - index * BATCH;
        // A proportional share for each remaining batch.
        let end = scan.scanned + (max_entries.saturating_sub(scan.scanned) * batch.len()).div_ceil(remaining);
        let mut cursors: Vec<Cursor> = batch.iter().map(|(name, info)| Cursor::new(name, info)).collect();
        let mut active: VecDeque<usize> = VecDeque::new();
        for (at, cursor) in cursors.iter_mut().enumerate() {
            if cursor.step(&mut scan, &root) { active.push_back(at); }
        }
        while scan.scanned < end && Instant::now() < scan.deadline {
            let Some(at) = active.pop_front() else { break };
            if cursors[at].step(&mut scan, &root) { active.push_back(at); }
        }
        if !active.is_empty() { scan.partial = true; }
        for ((name, info), cursor) in batch.iter().zip(cursors) {
            match cursor.bytes {
                0 => (),
                bytes if bytes <= SAFE_INTEGER => rows.push((bytes, "folder", name.clone(), group_token(&home, &root_info, "folder", name, info))),
                _ => scan.partial = true,
            }
        }
    }
    match direct {
        0 => (),
        bytes if bytes <= SAFE_INTEGER => rows.push((bytes, "files", String::new(), group_token(&home, &root_info, "files", "", &root_info))),
        _ => scan.partial = true,
    }
    rows.sort_by(|a, b| b.0.cmp(&a.0).then_with(|| (a.1, &a.2).cmp(&(b.1, &b.2))));
    rows.truncate(8);
    let rows: Vec<Value> = rows.into_iter()
        .map(|(bytes, kind, name, token)| json!({"kind": kind, "name": name, "bytes": bytes, "openToken": token})).collect();
    Ok(json!({"rows": rows, "partial": scan.partial, "scanned": scan.scanned}))
}

// ---- removable drives ----------------------------------------------------------

const UDISKS: &str = "org.freedesktop.UDisks2";
const UDISKS_PATH: &str = "/org/freedesktop/UDisks2";
const BLOCKS: &str = "/org/freedesktop/UDisks2/block_devices/";
const BLOCK: &str = "org.freedesktop.UDisks2.Block";
const DRIVE: &str = "org.freedesktop.UDisks2.Drive";
const ENCRYPTED: &str = "org.freedesktop.UDisks2.Encrypted";
const FILESYSTEM: &str = "org.freedesktop.UDisks2.Filesystem";
const SWAPSPACE: &str = "org.freedesktop.UDisks2.Swapspace";
const CHANGED_DEVICE: Refusal = refusal("storage-changed", "장치 상태가 바뀌었습니다. 다시 확인하세요.");
const UNREADABLE: Refusal = refusal("storage-unavailable", "외부 저장 장치를 확인하지 못했습니다. 파일 관리자에서 확인하세요.");

type Fields = HashMap<String, OwnedValue>;
type Objects = HashMap<OwnedObjectPath, HashMap<String, Fields>>;
type Index<'a> = HashMap<&'a str, &'a HashMap<String, Fields>>;

#[derive(Debug, Default, PartialEq)]
struct Drive { device: String, label: String, mounted: bool, url: String, folder: Option<PathBuf>,
               identity: Option<String>, open: Option<String>, unmount: Option<String>, mount: Option<String>,
               crypt: Option<Crypt>, removal: Removal }

/// An encrypted container (`backing` is None), or the filesystem it unlocked.
#[derive(Debug, Default, PartialEq)]
struct Crypt { kind: &'static str, locked: Option<bool>, cleartext: Option<String>, cleartext_mounted: Option<bool>,
               backing: Option<String>, unlock: Option<String>, lock: Option<String> }

/// The physical drive of a row; every row of one drive shares it. Ready means
/// that UDisks reports nothing of the drive mounted, unlocked or swapping.
#[derive(Debug, Default, PartialEq)]
struct Removal { path: String, key: String, can_power_off: bool, ready: bool, power_off: Option<String> }

#[derive(Debug, PartialEq)]
pub(super) struct Listing { drives: Vec<Drive>, truncated: bool }

impl Listing {
    pub(super) fn value(&self) -> Value {
        let rows: Vec<Value> = self.drives.iter().map(|drive| {
            let mut row = json!({"device": drive.device, "label": drive.label, "mounted": drive.mounted, "url": drive.url,
                                 "encrypted": drive.crypt.is_some(), "driveKey": drive.removal.key,
                                 "canPowerOff": drive.removal.can_power_off, "readyToRemove": drive.removal.ready});
            for (key, value) in [("storageIdentity", &drive.identity), ("openToken", &drive.open),
                                 ("unmountToken", &drive.unmount), ("mountToken", &drive.mount),
                                 ("powerOffToken", &drive.removal.power_off)] {
                if let Some(value) = value { row[key] = json!(value); }
            }
            if let Some(crypt) = &drive.crypt {
                row["encryption"] = json!(crypt.kind);
                if let Some(locked) = crypt.locked { row["locked"] = json!(locked); }
                if let Some(mounted) = crypt.cleartext_mounted { row["cleartextMounted"] = json!(mounted); }
                for (key, value) in [("cleartextDevice", &crypt.cleartext), ("backingDevice", &crypt.backing),
                                     ("unlockToken", &crypt.unlock), ("lockToken", &crypt.lock)] {
                    if let Some(value) = value { row[key] = json!(value); }
                }
            }
            row
        }).collect();
        json!({"rows": rows, "truncated": self.truncated})
    }
    fn drive(&self, device: &str) -> Option<&Drive> { self.drives.iter().find(|drive| drive.device == device) }
}

fn device_id(device: &str) -> bool {
    (1..=64).contains(&device.len()) && device.bytes().all(|b| b.is_ascii_alphanumeric() || b"_-".contains(&b))
}

/// Properties of exactly the expected type.
fn flag(fields: &Fields, key: &str) -> Option<bool> { fields.get(key)?.downcast_ref::<bool>().ok() }
fn text(fields: &Fields, key: &str) -> Option<String> { fields.get(key)?.downcast_ref::<&str>().ok().map(str::to_owned) }
fn identifier(fields: &Fields, key: &str) -> Option<String> {
    text(fields, key).filter(|text| (1..=1024).contains(&text.chars().count()))
}
/// An object path: None if mistyped, Some(None) if absent or "/".
fn reference(fields: &Fields, key: &str) -> Option<Option<String>> {
    let Some(value) = fields.get(key) else { return Some(None) };
    let path = value.downcast_ref::<ObjectPath>().ok()?;
    Some(Some(path.as_str().to_owned()).filter(|path| path != "/"))
}
fn private_use(c: char) -> bool { matches!(c as u32, 0xe000..=0xf8ff | 0xf_0000..=0x10_ffff) }
fn row_token(identity: &str, parts: &[&str]) -> String { digest(&json!([identity, parts])) }

/// What UDisks calls the encryption, in the shell's words.
fn crypt_kind(block: &Fields) -> Option<&'static str> {
    Some(match text(block, "IdType")?.as_str() { "crypto_LUKS" => "luks", "BitLocker" => "bitlocker", _ => "other" })
}

/// How many mount points, and the first that is a folder in this user's automount roots.
fn mount_points(filesystem: &Fields, roots: &[PathBuf]) -> Option<(usize, Option<PathBuf>)> {
    let points: Vec<Vec<u8>> = filesystem.get("MountPoints")?.try_clone().ok()?.try_into().ok()?;
    let mut folder = None;
    for raw in &points {
        let mount = PathBuf::from(OsStr::from_bytes(CStr::from_bytes_with_nul(raw).ok()?.to_bytes()));
        if !mount.is_absolute() || mount.components().any(|part| part == Component::ParentDir) { return None; }
        // Only this user's automount roots, and never a name with invisible characters.
        let safe = mount.to_str().is_some_and(|text| !text.chars().any(|c| hidden(c) || private_use(c)));
        if folder.is_none() && safe && roots.iter().any(|root| mount != *root && mount.starts_with(root)) { folder = Some(mount); }
    }
    Some((points.len(), folder))
}

/// The drive of a block, through its container when it is an unlocked filesystem.
fn owning_drive(index: &Index, block: &Fields) -> Option<String> {
    match reference(block, "CryptoBackingDevice")? {
        Some(backing) => reference(index.get(backing.as_str())?.get(BLOCK)?, "Drive")?,
        None => reference(block, "Drive")?,
    }
}

/// Drives with anything mounted, unlocked or swapping; whatever cannot be read counts as in use.
fn drives_in_use(objects: &Objects, index: &Index) -> HashSet<String> {
    let mut busy = HashSet::new();
    for interfaces in objects.values() {
        let Some(block) = interfaces.get(BLOCK) else { continue };
        let Some(drive) = owning_drive(index, block) else { continue };
        let mounted = interfaces.get(FILESYSTEM).is_some_and(|filesystem| {
            let points: Option<Vec<Vec<u8>>> = filesystem.get("MountPoints").and_then(|value| value.try_clone().ok())
                .and_then(|value| value.try_into().ok());
            points.map_or(true, |points| !points.is_empty())
        });
        let unlocked = interfaces.get(ENCRYPTED).is_some_and(|encrypted| match encrypted.get("CleartextDevice") {
            Some(value) => value.downcast_ref::<ObjectPath>().map_or(true, |path| path.as_str() != "/"),
            None => true,
        });
        let swapping = interfaces.get(SWAPSPACE).is_some_and(|swap| flag(swap, "Active") != Some(false));
        if mounted || unlocked || swapping { busy.insert(drive); }
    }
    busy
}

fn list_drives(objects: &Objects, user: &str) -> Option<Listing> {
    if objects.len() > 4096 { return None; }
    let roots = [Path::new("/run/media").join(user), Path::new("/media").join(user)];
    let index: Index = objects.iter().map(|(path, interfaces)| (path.as_str(), interfaces)).collect();
    let in_use = drives_in_use(objects, &index);
    let mut drives = Vec::new();
    for (path, interfaces) in objects {
        let Some(device) = path.as_str().strip_prefix(BLOCKS).filter(|device| device_id(device)) else { continue };
        let Some(block) = interfaces.get(BLOCK) else { continue };
        let (filesystem, encrypted) = (interfaces.get(FILESYSTEM), interfaces.get(ENCRYPTED));
        if filesystem.is_none() && encrypted.is_none() { continue; }
        // An unlocked filesystem has no drive of its own: it takes its container's drive and hints.
        let container = match reference(block, "CryptoBackingDevice")? {
            None => None,
            Some(backing) => {
                let Some(name) = backing.strip_prefix(BLOCKS).filter(|name| device_id(name)) else { continue };
                let Some(fields) = index.get(backing.as_str()).and_then(|interfaces| interfaces.get(BLOCK)) else { continue };
                Some((name.to_owned(), fields))
            }
        };
        let hints = container.as_ref().map_or(block, |(_, fields)| *fields);
        // An absent or mistyped property fails the whole listing: never guess about a device.
        if flag(hints, "HintSystem")? || flag(hints, "HintIgnore")? || flag(block, "HintIgnore")? { continue; }
        let drive_path = hints.get("Drive")?.downcast_ref::<ObjectPath>().ok()?;
        let Some(drive) = index.get(drive_path.as_str()).and_then(|interfaces| interfaces.get(DRIVE)) else { continue };
        if text(drive, "ConnectionBus")? != "usb" && !flag(drive, "Removable")? { continue; }
        if !flag(drive, "MediaAvailable")? { continue; }
        // No serial, UUID or raw path is ever part of the display text.
        let label: String = text(block, "IdLabel")?.chars().map(|c| if hidden(c) || private_use(c) { ' ' } else { c }).collect();
        let label: String = label.trim().chars().take(60).collect();
        let label = if label.is_empty() { device.to_owned() } else { label };
        let number = block.get("DeviceNumber").and_then(|value| value.downcast_ref::<u64>().ok()).filter(|number| *number > 0);
        let identity = match (identifier(block, "Id"), identifier(block, "IdUUID"), identifier(drive, "Id"), number) {
            (Some(block_id), Some(uuid), Some(drive_id), Some(number)) =>
                Some(digest(&json!([path.as_str(), drive_path.as_str(), block_id, uuid, drive_id, number]))),
            _ => None,
        };
        let token = |wanted: bool, parts: &[&str]| identity.as_deref().filter(|_| wanted).map(|identity| row_token(identity, parts));
        let key = digest(&json!(["drive-key-v1", drive_path.as_str(), identifier(drive, "Id").unwrap_or_default()]));
        let can_power_off = flag(drive, "CanPowerOff").unwrap_or(false);
        let ready = !in_use.contains(drive_path.as_str());
        let removal = Removal { power_off: token(can_power_off && ready, &["power-off", &key]), path: drive_path.as_str().to_owned(),
                                key, can_power_off, ready };
        if let Some(encrypted) = encrypted {
            let kind = crypt_kind(block)?;
            let cleartext = reference(encrypted, "CleartextDevice")?;
            // The unlocked filesystem: locking first unmounts it, so only when it is
            // unmounted or this user's single automount, never a shared mount.
            let (name, count, url) = match &cleartext {
                None => (None, 0, String::new()),
                Some(cleartext) => {
                    let name = cleartext.strip_prefix(BLOCKS).filter(|name| device_id(name)).map(str::to_owned);
                    let mounts = match index.get(cleartext.as_str()).and_then(|interfaces| interfaces.get(FILESYSTEM)) {
                        Some(filesystem) => mount_points(filesystem, &roots)?,
                        None => (0, None),
                    };
                    (name, mounts.0, mounts.1.as_deref().map(file_uri).unwrap_or_default())
                }
            };
            let locked = cleartext.is_none();
            let lockable = name.is_some() && (count == 0 || (count == 1 && !url.is_empty()));
            let crypt = Crypt {
                kind, locked: Some(locked), cleartext_mounted: (!locked).then_some(count > 0), backing: None,
                unlock: token(locked && kind != "other", &["unlock"]),
                lock: token(lockable, &["lock", name.as_deref().unwrap_or_default(), &url]), cleartext: name,
            };
            drives.push(Drive { device: device.to_owned(), label, identity, crypt: Some(crypt), removal, ..Drive::default() });
            continue;
        }
        let Some(filesystem) = filesystem else { continue };
        let (count, folder) = mount_points(filesystem, &roots)?;
        let url = folder.as_deref().map(file_uri).unwrap_or_default();
        let crypt = container.map(|(backing, fields)| Crypt { kind: crypt_kind(fields).unwrap_or("other"), backing: Some(backing), ..Crypt::default() });
        drives.push(Drive {
            open: token(!url.is_empty(), &["open", &url]),
            // Never unmount a multi-mount filesystem or another user's path.
            unmount: token(count == 1 && !url.is_empty(), &["unmount", &url]),
            mount: token(count == 0, &["mount"]),
            device: device.to_owned(), label, mounted: count > 0, url, folder, identity, crypt, removal,
        });
    }
    drives.sort_by_cached_key(|drive| (drive.label.to_lowercase(), drive.device.clone()));
    let truncated = drives.len() > 32;
    drives.truncate(32);
    Some(Listing { drives, truncated })
}

pub(super) fn user_name() -> Option<String> {
    // SAFETY: the entry is copied before any other passwd call.
    unsafe {
        let entry = libc::getpwuid(libc::getuid());
        if entry.is_null() { return None; }
        CStr::from_ptr((*entry).pw_name).to_str().ok().map(str::to_owned)
    }
}

pub(super) fn external() -> Reply<Listing> {
    on_bus(Duration::from_secs(4), async {
        let conn = Connection::system().await?;
        // UDisks is not started just to look.
        let Some(owner) = unique_owner(&conn, UDISKS).await? else { return Ok(None) };
        let manager = Proxy::new(&conn, owner, UDISKS_PATH, "org.freedesktop.DBus.ObjectManager").await?;
        manager.call::<_, _, Objects>("GetManagedObjects", &()).await.map(Some)
    }).flatten().and_then(|objects| list_drives(&objects, &user_name()?)).ok_or(UNREADABLE)
}

fn check_request(device: &str, token: &str) -> Reply<()> {
    if device_id(device) && is_token(token) { Ok(()) } else { Err(refusal("storage-device", "지원하지 않는 장치 정보입니다.")) }
}

fn is_mount(folder: &Path) -> bool {
    let (Ok(info), Ok(parent)) = (fs::symlink_metadata(folder), fs::metadata(folder.join(".."))) else { return false };
    info.is_dir() && (info.dev() != parent.dev() || info.ino() == parent.ino())
}

pub(super) fn open_external(device: &str, token: &str) -> Reply<Value> {
    check_request(device, token)?;
    let listing = external()?;
    // The mount may have gone between the listing and this request.
    let drive = listing.drive(device).filter(|drive| drive.open.as_deref() == Some(token)
        && drive.folder.as_deref().is_some_and(is_mount)).ok_or(CHANGED_DEVICE)?;
    launch_file_manager(&drive.url, &drive.url, NO_FILE_MANAGER, OPEN_FAILED)
}

/// UDisks defaults only: no options, force, lazy unmount, prompt or retry.
fn filesystem_call(device: &str, method: &'static str) -> Result<(), Failure> {
    on_bus_error(Duration::from_secs(20), async {
        let conn = Connection::system().await?;
        let Some(owner) = unique_owner(&conn, UDISKS).await? else { return Err(zbus::Error::InterfaceNotFound) };
        let options = HashMap::from([("auth.no_user_interaction", Variant::from(true))]);
        let filesystem = Proxy::new(&conn, owner, format!("{BLOCKS}{device}"), FILESYSTEM).await?;
        filesystem.call_method(method, &(options,)).await.map(drop)
    }).map_err(|error| failure(error, false))
}

pub(super) fn mount(device: &str, token: &str) -> Reply<Value> {
    const UNCONFIRMED: Refusal = refusal("storage-mount-unconfirmed", "장치 연결 상태를 확인하지 못했습니다. 다시 확인하세요.");
    check_request(device, token)?;
    let before = external()?;
    let identity = before.drive(device).filter(|drive| drive.mount.as_deref() == Some(token)).map(|drive| &drive.identity).ok_or(CHANGED_DEVICE)?;
    filesystem_call(device, "Mount").map_err(|_| refusal("storage-mount-failed", "장치를 연결하지 못했습니다. 파일 관리자에서 다시 확인하세요."))?;
    let after = external().map_err(|_| UNCONFIRMED)?;
    after.drive(device).filter(|drive| drive.identity == *identity && drive.unmount.is_some()).ok_or(UNCONFIRMED)?;
    Ok(after.value())
}

pub(super) fn unmount(device: &str, token: &str) -> Reply<Value> {
    const UNCONFIRMED: Refusal = refusal("storage-unmount-unconfirmed", "마운트 해제 상태를 확인하지 못했습니다. 장치를 빼지 말고 다시 확인하세요.");
    const FAILED: Refusal = refusal("storage-unmount-failed", "마운트를 해제하지 못했습니다. 사용 중인 파일을 닫고 장치 상태를 다시 확인하세요.");
    check_request(device, token)?;
    let before = external()?;
    let row = before.drive(device).filter(|drive| drive.unmount.as_deref() == Some(token)).ok_or(CHANGED_DEVICE)?;
    // An unlocked filesystem's container is locked again once it is unmounted.
    let (identity, backing) = (row.identity.clone(), row.crypt.as_ref().and_then(|crypt| crypt.backing.clone()));
    // Open files are reported, never forced or lazily detached.
    filesystem_call(device, "Unmount").map_err(|failure| match failure {
        Failure::Refused("busy") => BUSY,
        Failure::Refused("not-authorized") => NOT_AUTHORIZED,
        _ => FAILED,
    })?;
    // A method reply alone is not proof that this filesystem is unmounted.
    let after = external().map_err(|_| UNCONFIRMED)?;
    after.drive(device).filter(|drive| drive.identity == identity && !drive.mounted).ok_or(UNCONFIRMED)?;
    match backing {
        Some(backing) => relock(after, &backing),
        None => Ok(after.value()),
    }
}

// ---- encrypted volumes and safe removal ------------------------------------------

/// Long enough for the session's polkit agent to ask the user; one request's whole budget.
const INTERACTIVE_LIMIT: Duration = Duration::from_secs(60);
/// How long a finished call may take to show in UDisks' objects.
const SETTLE_LIMIT: Duration = Duration::from_secs(3);
const PASSPHRASE_MAX: usize = 512;
const PASSPHRASE_WAIT: Duration = Duration::from_secs(10);
const NO_PASSPHRASE: Refusal = refusal("storage-passphrase", "암호를 받지 못했습니다. 다시 입력하세요.");
const WRONG_PASSPHRASE: Refusal = refusal("storage-wrong-passphrase", "암호가 맞지 않습니다. 다시 입력하세요.");
const ALREADY_UNLOCKED: Refusal = refusal("storage-already-unlocked", "이미 잠금이 해제된 볼륨입니다.");
const ALREADY_LOCKED: Refusal = refusal("storage-already-locked", "이미 잠긴 볼륨입니다.");
const NOT_AUTHORIZED: Refusal = refusal("storage-not-authorized", "권한이 없어 작업하지 않았습니다. 관리자에게 문의하세요.");
const AUTH_CANCELLED: Refusal = refusal("storage-auth-cancelled", "인증을 취소해 작업하지 않았습니다.");
const TIMED_OUT: Refusal = refusal("storage-timeout", "응답이 늦어 결과를 확인하지 못했습니다. 장치를 빼지 말고 다시 확인하세요.");
const BUSY: Refusal = refusal("storage-busy", "사용 중인 파일이 있어 꺼낼 수 없습니다. 열린 파일과 복사를 마치고 다시 시도하세요.");
const NOT_READY: Refusal = refusal("storage-not-ready", "먼저 마운트를 모두 해제하고 암호화 볼륨을 잠그세요.");
const UNLOCK_FAILED: Refusal = refusal("storage-unlock-failed", "잠금을 해제하지 못했습니다. 파일 관리자에서 확인하세요.");
const UNLOCK_UNCONFIRMED: Refusal = refusal("storage-unlock-unconfirmed", "잠금 해제 상태를 확인하지 못했습니다. 다시 확인하세요.");
const UNLOCK_UNSUPPORTED: Refusal =
    refusal("storage-unlock-unsupported", "이 시스템의 UDisks2는 이 볼륨의 잠금 해제를 지원하지 않습니다.");
const BITLOCKER_UNSUPPORTED: Refusal =
    refusal("storage-unlock-unsupported", "이 시스템의 UDisks2는 이 BitLocker 볼륨의 잠금 해제를 지원하지 않습니다.");
const LOCK_FAILED: Refusal = refusal("storage-lock-failed", "볼륨을 잠그지 못했습니다. 장치를 빼지 말고 다시 확인하세요.");
const LOCK_UNCONFIRMED: Refusal = refusal("storage-lock-unconfirmed", "잠금 상태를 확인하지 못했습니다. 장치를 빼지 말고 다시 확인하세요.");
const POWER_OFF_FAILED: Refusal = refusal("storage-power-off-failed", "장치 전원을 끄지 못했습니다. 장치를 빼지 말고 다시 확인하세요.");
const POWER_OFF_UNSUPPORTED: Refusal =
    refusal("storage-power-off-unsupported", "이 장치는 전원 끄기를 지원하지 않습니다. 장치를 빼지 말고 다시 확인하세요.");
const UNLOCKED_NOT_MOUNTED: Refusal =
    refusal("storage-unlocked-not-mounted", "잠금은 해제했지만 연결하지 못했습니다. 장치 연결이나 다시 잠그기를 누르세요.");
const RELOCK_FAILED: Refusal =
    refusal("storage-relock-failed", "마운트는 해제했지만 다시 잠그지 못했습니다. 장치를 빼지 말고 다시 잠그기를 누르세요.");
const POWER_OFF_UNCONFIRMED: Refusal =
    refusal("storage-power-off-unconfirmed", "전원이 꺼졌는지 확인하지 못했습니다. 장치를 빼지 말고 다시 확인하세요.");

/// A passphrase that cannot be printed and is overwritten when dropped.
struct Passphrase(Vec<u8>);
impl Passphrase {
    fn as_str(&self) -> &str { std::str::from_utf8(&self.0).unwrap_or("") }
}
impl fmt::Debug for Passphrase {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result { f.write_str("Passphrase(<redacted>)") }
}
impl Drop for Passphrase {
    fn drop(&mut self) {
        self.0.iter_mut().for_each(|byte| *byte = 0);
        std::hint::black_box(&self.0);
    }
}

/// One line: 1..=512 bytes of UTF-8 without NUL, ended by a newline. Read a
/// byte at a time into a buffer that never grows, so no stray copy is left.
fn read_passphrase(input: &mut impl Read) -> Option<Passphrase> {
    let mut secret = Passphrase(Vec::with_capacity(PASSPHRASE_MAX));
    let mut byte = [0u8; 1];
    let complete = loop {
        match input.read(&mut byte) {
            Ok(0) => break false,
            Ok(_) if byte[0] == b'\n' => break true,
            Ok(_) if secret.0.len() == PASSPHRASE_MAX => break false,
            Ok(_) => secret.0.push(byte[0]),
            Err(error) if error.kind() == io::ErrorKind::Interrupted => (),
            Err(_) => break false,
        }
    };
    byte[0] = 0;
    std::hint::black_box(&byte);
    (complete && !secret.0.is_empty() && !secret.0.contains(&0) && std::str::from_utf8(&secret.0).is_ok()).then_some(secret)
}

/// A pipe that is given up on after a deadline.
struct Patient { file: File, until: Instant }
impl Read for Patient {
    fn read(&mut self, buffer: &mut [u8]) -> io::Result<usize> {
        let remaining = self.until.saturating_duration_since(Instant::now());
        if remaining.is_zero() { return Err(io::ErrorKind::TimedOut.into()); }
        let millis = remaining.as_millis().min(60_000) as libc::c_int + 1;
        let mut polled = libc::pollfd { fd: self.file.as_raw_fd(), events: libc::POLLIN, revents: 0 };
        // SAFETY: one valid pollfd for the duration of the call.
        match unsafe { libc::poll(&mut polled, 1, millis) } {
            ready if ready < 0 => Err(io::Error::last_os_error()),
            0 => Err(io::ErrorKind::TimedOut.into()),
            _ => self.file.read(buffer),
        }
    }
}

/// The passphrase arrives on the shell's private stdin pipe, never in argv
/// (visible in /proc) and never from a terminal, where it would be echoed.
fn stdin_passphrase() -> Option<Passphrase> {
    // SAFETY: isatty only inspects the descriptor.
    if unsafe { libc::isatty(libc::STDIN_FILENO) } == 1 { return None; }
    // A private unbuffered handle: std's stdin would keep a buffered copy.
    let file = File::from(io::stdin().as_fd().try_clone_to_owned().ok()?);
    read_passphrase(&mut Patient { file, until: Instant::now() + PASSPHRASE_WAIT })
}

/// How a UDisks call ended when it did not succeed.
#[derive(Debug, PartialEq)]
enum Failure { Refused(&'static str), TimedOut, Unknown }

/// What a UDisks error means for the user. Only an unlock may blame the
/// passphrase: UDisks reports a wrong one as a generic failure.
fn classify(name: &str, message: &str, unlocking: bool) -> &'static str {
    let message = message.to_lowercase();
    let says = |words: &[&str]| words.iter().any(|word| message.contains(word));
    match name.strip_prefix("org.freedesktop.UDisks2.Error.").unwrap_or(name) {
        "NotAuthorized" | "NotAuthorizedCanObtain" | "org.freedesktop.DBus.Error.AccessDenied" => "not-authorized",
        "NotAuthorizedDismissed" | "Cancelled" | "AlreadyCancelled" => "auth-cancelled",
        "Timedout" | "org.freedesktop.DBus.Error.NoReply" | "org.freedesktop.DBus.Error.Timeout" => "timeout",
        "DeviceBusy" | "AlreadyUnmounting" => "busy",
        "NotMounted" => "not-mounted",
        "NotSupported" => "unsupported",
        "Failed" if says(&["already unlocked"]) => "already-unlocked",
        "Failed" if says(&["not unlocked", "already locked"]) => "already-locked",
        "Failed" if says(&["busy", "in use"]) => "busy",
        // Older UDisks or cryptsetup, or a BitLocker mode cryptsetup cannot open:
        // not the passphrase's fault, so never reported as a wrong one.
        "Failed" if unlocking && says(&["not supported", "requires libcryptsetup"]) => "unsupported",
        "Failed" if unlocking && says(&["passphrase", "no key available", "operation not permitted", "incorrect"]) => "wrong-passphrase",
        _ => "failed",
    }
}

fn failure(error: Option<zbus::Error>, unlocking: bool) -> Failure {
    match &error {
        None => Failure::TimedOut,
        Some(zbus::Error::MethodError(name, message, _)) => match classify(name.as_str(), message.as_deref().unwrap_or(""), unlocking) {
            "timeout" => Failure::TimedOut,
            kind => Failure::Refused(kind),
        },
        Some(zbus::Error::FDO(error)) if matches!(**error, zbus::fdo::Error::NoReply(_) | zbus::fdo::Error::Timeout(_)) => Failure::TimedOut,
        Some(_) => Failure::Unknown,
    }
}

fn refused(kind: &str, failed: Refusal) -> Refusal {
    match kind {
        "wrong-passphrase" => WRONG_PASSPHRASE,
        "already-unlocked" => ALREADY_UNLOCKED,
        "already-locked" => ALREADY_LOCKED,
        "not-authorized" => NOT_AUTHORIZED,
        "auth-cancelled" => AUTH_CANCELLED,
        "busy" => BUSY,
        "timeout" => TIMED_OUT,
        _ => failed,
    }
}

fn with_listing(refusal: Refusal, listing: Option<&Listing>) -> Refusal {
    Refusal { value: listing.map(Listing::value), ..refusal }
}

/// One UDisks method with default options, finished by `until`; polkit may ask
/// through the session's agent because the user asked for this. Nothing is
/// forced or retried.
fn udisks_call(path: String, interface: &'static str, method: &'static str, passphrase: Option<&str>, until: Instant) -> Result<(), Failure> {
    on_bus_error(until.saturating_duration_since(Instant::now()), async {
        let conn = Connection::system().await?;
        let Some(owner) = unique_owner(&conn, UDISKS).await? else { return Err(zbus::Error::InterfaceNotFound) };
        let options = HashMap::from([("auth.no_user_interaction", Variant::from(false))]);
        let proxy = Proxy::new(&conn, owner, path, interface).await?;
        match passphrase {
            Some(passphrase) => proxy.call_method(method, &(passphrase, options)).await,
            None => proxy.call_method(method, &(options,)).await,
        }.map(drop)
    }).map_err(|error| failure(error, passphrase.is_some()))
}

/// The listing once `done` holds: a method reply alone is not proof.
fn settle(done: impl Fn(&Listing) -> bool) -> Option<Listing> {
    let deadline = Instant::now() + SETTLE_LIMIT;
    loop {
        if let Ok(listing) = external() {
            if done(&listing) { return Some(listing); }
        }
        if Instant::now() >= deadline { return None; }
        std::thread::sleep(Duration::from_millis(250));
    }
}

fn finish(call: Result<(), Failure>, failed: Refusal, unconfirmed: Refusal, done: impl Fn(&Listing) -> bool) -> Reply<Value> {
    settled(call, failed, unconfirmed, done).map(|after| after.value())
}

fn settled(call: Result<(), Failure>, failed: Refusal, unconfirmed: Refusal, done: impl Fn(&Listing) -> bool) -> Reply<Listing> {
    if let Err(Failure::Refused(kind)) = call {
        let refusal = refused(kind, failed);
        return Err(match kind {
            "already-unlocked" | "already-locked" => with_listing(refusal, external().ok().as_ref()),
            _ => refusal,
        });
    }
    match settle(done) {
        Some(after) => Ok(after),
        None if call == Err(Failure::TimedOut) => Err(TIMED_OUT),
        None => Err(unconfirmed),
    }
}

/// An unlock this system's UDisks cannot do, named by the kind of encryption.
fn unlock_unsupported(kind: &str) -> Refusal { if kind == "bitlocker" { BITLOCKER_UNSUPPORTED } else { UNLOCK_UNSUPPORTED } }

/// An encrypted container row, not the filesystem it unlocked.
fn container<'a>(listing: &'a Listing, device: &str) -> Reply<(&'a Drive, &'a Crypt)> {
    let drive = listing.drive(device).ok_or(CHANGED_DEVICE)?;
    drive.crypt.as_ref().filter(|crypt| crypt.backing.is_none()).map(|crypt| (drive, crypt)).ok_or(CHANGED_DEVICE)
}

fn crypt_state(listing: &Listing, device: &str, identity: &Option<String>, locked: bool) -> bool {
    container(listing, device).is_ok_and(|(drive, crypt)| drive.identity == *identity && crypt.locked == Some(locked))
}

pub(super) fn unlock(device: &str, token: &str) -> Reply<Value> {
    check_request(device, token)?;
    let passphrase = stdin_passphrase().ok_or(NO_PASSPHRASE)?;
    let before = external()?;
    let (drive, crypt) = container(&before, device)?;
    if crypt.unlock.as_deref() != Some(token) {
        // The same volume, unlocked since the row was shown.
        let same = drive.identity.as_deref().is_some_and(|identity| row_token(identity, &["unlock"]) == token);
        return Err(if same && crypt.locked == Some(false) { with_listing(ALREADY_UNLOCKED, Some(&before)) } else { CHANGED_DEVICE });
    }
    let (identity, kind) = (drive.identity.clone(), crypt.kind);
    let call = udisks_call(format!("{BLOCKS}{device}"), ENCRYPTED, "Unlock", Some(passphrase.as_str()), Instant::now() + INTERACTIVE_LIMIT);
    drop(passphrase);
    if call == Err(Failure::Refused("unsupported")) { return Err(unlock_unsupported(kind)); }
    let opened = settled(call, UNLOCK_FAILED, UNLOCK_UNCONFIRMED, |after| crypt_state(after, device, &identity, false))?;
    mount_cleartext(opened, device)
}

/// Mount what an unlock opened, with the same defaults as a plain mount. A
/// failure leaves the volume unlocked and listed, so it can be mounted or locked.
fn mount_cleartext(opened: Listing, device: &str) -> Reply<Value> {
    let cleartext = container(&opened, device).ok().and_then(|(_, crypt)| crypt.cleartext.clone());
    let Some(row) = cleartext.as_deref().and_then(|name| opened.drive(name)) else {
        return Err(with_listing(UNLOCKED_NOT_MOUNTED, Some(&opened)));
    };
    if row.mounted { return Ok(opened.value()); }
    if row.mount.is_none() { return Err(with_listing(UNLOCKED_NOT_MOUNTED, Some(&opened))); }
    let (name, identity) = (row.device.clone(), row.identity.clone());
    let mounted = |listing: &Listing| listing.drive(&name).is_some_and(|row| row.identity == identity && row.mounted);
    // An automounter may have mounted it first; the listing decides either way.
    let after = match filesystem_call(&name, "Mount") {
        Ok(()) => settle(&mounted),
        Err(_) => external().ok().filter(|listing| mounted(listing)),
    };
    after.map(|after| after.value()).ok_or_else(|| with_listing(UNLOCKED_NOT_MOUNTED, external().ok().as_ref()))
}

/// Lock the container of a filesystem that was just unmounted. A failure
/// returns the listing, where the volume can be locked again by hand.
fn relock(after: Listing, backing: &str) -> Reply<Value> {
    let Ok((drive, crypt)) = container(&after, backing) else { return Err(with_listing(RELOCK_FAILED, Some(&after))) };
    if crypt.locked == Some(true) { return Ok(after.value()); }
    let identity = drive.identity.clone();
    let locked = match udisks_call(format!("{BLOCKS}{backing}"), ENCRYPTED, "Lock", None, Instant::now() + INTERACTIVE_LIMIT) {
        Ok(()) | Err(Failure::Refused("already-locked")) => settle(|listing| crypt_state(listing, backing, &identity, true)),
        Err(_) => None,
    };
    locked.map(|locked| locked.value()).ok_or_else(|| with_listing(RELOCK_FAILED, external().ok().as_ref()))
}

pub(super) fn lock(device: &str, token: &str) -> Reply<Value> {
    check_request(device, token)?;
    let before = external()?;
    let (drive, crypt) = container(&before, device)?;
    if crypt.lock.as_deref() != Some(token) {
        return Err(if crypt.locked == Some(true) { with_listing(ALREADY_LOCKED, Some(&before)) } else { CHANGED_DEVICE });
    }
    let identity = drive.identity.clone();
    // Both calls share one deadline.
    let until = Instant::now() + INTERACTIVE_LIMIT;
    // Unmount first, without force: open files keep the volume unlocked.
    if crypt.cleartext_mounted == Some(true) {
        let cleartext = crypt.cleartext.as_deref().ok_or(CHANGED_DEVICE)?;
        match udisks_call(format!("{BLOCKS}{cleartext}"), FILESYSTEM, "Unmount", None, until) {
            Ok(()) | Err(Failure::Refused("not-mounted")) => (),
            Err(Failure::Refused(kind)) => return Err(refused(kind, LOCK_FAILED)),
            Err(Failure::TimedOut) => return Err(TIMED_OUT),
            Err(Failure::Unknown) => return Err(LOCK_UNCONFIRMED),
        }
    }
    let call = udisks_call(format!("{BLOCKS}{device}"), ENCRYPTED, "Lock", None, until);
    finish(call, LOCK_FAILED, LOCK_UNCONFIRMED, |after| crypt_state(after, device, &identity, true))
}

/// Power off a whole drive once UDisks reports nothing of it in use. Nothing
/// is unmounted or locked here: the shell asks for each step first.
pub(super) fn power_off(device: &str, token: &str) -> Reply<Value> {
    check_request(device, token)?;
    let before = external()?;
    let drive = before.drive(device).ok_or(CHANGED_DEVICE)?;
    if drive.removal.power_off.as_deref() != Some(token) {
        let same = drive.identity.as_deref().is_some_and(|identity| row_token(identity, &["power-off", &drive.removal.key]) == token);
        return Err(if same && !drive.removal.ready { with_listing(NOT_READY, Some(&before)) } else { CHANGED_DEVICE });
    }
    let key = drive.removal.key.clone();
    let call = udisks_call(drive.removal.path.clone(), DRIVE, "PowerOff", None, Instant::now() + INTERACTIVE_LIMIT);
    if call == Err(Failure::Refused("unsupported")) { return Err(POWER_OFF_UNSUPPORTED); }
    // A powered-off drive leaves UDisks' objects or stops reporting media.
    let mut value = finish(call, POWER_OFF_FAILED, POWER_OFF_UNCONFIRMED, |after| after.drives.iter().all(|row| row.removal.key != key))?;
    // Only this confirmed reply lets the shell say that the drive may be unplugged.
    value["poweredOff"] = json!(true);
    Ok(value)
}

#[cfg(test)]
#[path = "storage_tests.rs"]
mod tests;
