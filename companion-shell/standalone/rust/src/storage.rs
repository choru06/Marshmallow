// SPDX-License-Identifier: MIT
//! Storage in the control center: the home filesystem, a bounded estimate per
//! home folder, and removable drives through UDisks. Nothing is deleted,
//! formatted, forced or run; a write needs the token of the row the user saw.
use super::{shell_helpers::{hidden, launch_file_manager, on_bus, refusal, Refusal, Reply, NO_FILE_MANAGER}, unique_owner};
use crate::{capture::file_uri, output_control::sha256_hex};
use serde_json::{json, Value};
use std::{collections::{HashMap, HashSet, VecDeque}, ffi::{CStr, CString, OsStr, OsString},
          fs::{self, File, Metadata, OpenOptions, ReadDir}, io,
          os::{fd::AsRawFd, unix::{ffi::OsStrExt, fs::{MetadataExt, OpenOptionsExt}}},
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
const FILESYSTEM: &str = "org.freedesktop.UDisks2.Filesystem";
const CHANGED_DEVICE: Refusal = refusal("storage-changed", "장치 상태가 바뀌었습니다. 다시 확인하세요.");
const UNREADABLE: Refusal = refusal("storage-unavailable", "외부 저장 장치를 확인하지 못했습니다. 파일 관리자에서 확인하세요.");

type Fields = HashMap<String, OwnedValue>;
type Objects = HashMap<OwnedObjectPath, HashMap<String, Fields>>;

#[derive(Debug, Default, PartialEq)]
struct Drive { device: String, label: String, mounted: bool, url: String, folder: Option<PathBuf>,
               identity: Option<String>, open: Option<String>, unmount: Option<String>, mount: Option<String> }

#[derive(Debug, PartialEq)]
pub(super) struct Listing { drives: Vec<Drive>, truncated: bool }

impl Listing {
    pub(super) fn value(&self) -> Value {
        let rows: Vec<Value> = self.drives.iter().map(|drive| {
            let mut row = json!({"device": drive.device, "label": drive.label, "mounted": drive.mounted, "url": drive.url});
            for (key, value) in [("storageIdentity", &drive.identity), ("openToken", &drive.open),
                                 ("unmountToken", &drive.unmount), ("mountToken", &drive.mount)] {
                if let Some(value) = value { row[key] = json!(value); }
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

fn list_drives(objects: &Objects, user: &str) -> Option<Listing> {
    if objects.len() > 4096 { return None; }
    let roots = [Path::new("/run/media").join(user), Path::new("/media").join(user)];
    let private = |c: char| matches!(c as u32, 0xe000..=0xf8ff | 0xf_0000..=0x10_ffff);
    let mut drives = Vec::new();
    for (path, interfaces) in objects {
        let Some(device) = path.as_str().strip_prefix(BLOCKS).filter(|device| device_id(device)) else { continue };
        let (Some(block), Some(filesystem)) = (interfaces.get(BLOCK), interfaces.get(FILESYSTEM)) else { continue };
        // An absent or mistyped property fails the whole listing: never guess about a device.
        if flag(block, "HintSystem")? || flag(block, "HintIgnore")? { continue; }
        let drive_path = block.get("Drive")?.downcast_ref::<ObjectPath>().ok()?;
        let Some(drive) = objects.iter().find(|(path, _)| path.as_str() == drive_path.as_str())
            .and_then(|(_, interfaces)| interfaces.get(DRIVE)) else { continue };
        if text(drive, "ConnectionBus")? != "usb" && !flag(drive, "Removable")? { continue; }
        if !flag(drive, "MediaAvailable")? { continue; }
        // No serial, UUID or raw path is ever part of the display text.
        let label: String = text(block, "IdLabel")?.chars().map(|c| if hidden(c) || private(c) { ' ' } else { c }).collect();
        let label: String = label.trim().chars().take(60).collect();
        let points: Vec<Vec<u8>> = filesystem.get("MountPoints")?.try_clone().ok()?.try_into().ok()?;
        let mut folder = None;
        for raw in &points {
            let mount = PathBuf::from(OsStr::from_bytes(CStr::from_bytes_with_nul(raw).ok()?.to_bytes()));
            if !mount.is_absolute() || mount.components().any(|part| part == Component::ParentDir) { return None; }
            // Only this user's automount roots, and never a name with invisible characters.
            let safe = mount.to_str().is_some_and(|text| !text.chars().any(|c| hidden(c) || private(c)));
            if folder.is_none() && safe && roots.iter().any(|root| mount != *root && mount.starts_with(root)) { folder = Some(mount); }
        }
        let url = folder.as_deref().map(file_uri).unwrap_or_default();
        let number = block.get("DeviceNumber").and_then(|value| value.downcast_ref::<u64>().ok()).filter(|number| *number > 0);
        let identity = match (identifier(block, "Id"), identifier(block, "IdUUID"), identifier(drive, "Id"), number) {
            (Some(block_id), Some(uuid), Some(drive_id), Some(number)) =>
                Some(digest(&json!([path.as_str(), drive_path.as_str(), block_id, uuid, drive_id, number]))),
            _ => None,
        };
        let token = |wanted: bool, parts: &[&str]| identity.as_ref().filter(|_| wanted).map(|identity| digest(&json!([identity, parts])));
        drives.push(Drive {
            open: token(!url.is_empty(), &["open", &url]),
            // Never unmount a multi-mount filesystem or another user's path.
            unmount: token(points.len() == 1 && !url.is_empty(), &["unmount", &url]),
            mount: token(points.is_empty(), &["mount"]),
            device: device.to_owned(), label: if label.is_empty() { device.to_owned() } else { label },
            mounted: !points.is_empty(), url, folder, identity,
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

/// UDisks defaults only: no options, force, prompt or retry.
fn filesystem_call(device: &str, method: &str) -> Option<()> {
    on_bus(Duration::from_secs(20), async {
        let conn = Connection::system().await?;
        let Some(owner) = unique_owner(&conn, UDISKS).await? else { return Err(zbus::Error::InterfaceNotFound) };
        let options = HashMap::from([("auth.no_user_interaction", Variant::from(true))]);
        let filesystem = Proxy::new(&conn, owner, format!("{BLOCKS}{device}"), FILESYSTEM).await?;
        filesystem.call_method(method, &(options,)).await.map(drop)
    })
}

pub(super) fn mount(device: &str, token: &str) -> Reply<Value> {
    const UNCONFIRMED: Refusal = refusal("storage-mount-unconfirmed", "장치 연결 상태를 확인하지 못했습니다. 다시 확인하세요.");
    check_request(device, token)?;
    let before = external()?;
    let identity = before.drive(device).filter(|drive| drive.mount.as_deref() == Some(token)).map(|drive| &drive.identity).ok_or(CHANGED_DEVICE)?;
    filesystem_call(device, "Mount").ok_or(refusal("storage-mount-failed", "장치를 연결하지 못했습니다. 파일 관리자에서 다시 확인하세요."))?;
    let after = external().map_err(|_| UNCONFIRMED)?;
    after.drive(device).filter(|drive| drive.identity == *identity && drive.unmount.is_some()).ok_or(UNCONFIRMED)?;
    Ok(after.value())
}

pub(super) fn unmount(device: &str, token: &str) -> Reply<Value> {
    const UNCONFIRMED: Refusal = refusal("storage-unmount-unconfirmed", "마운트 해제 상태를 확인하지 못했습니다. 장치를 빼지 말고 다시 확인하세요.");
    check_request(device, token)?;
    let before = external()?;
    let identity = before.drive(device).filter(|drive| drive.unmount.as_deref() == Some(token)).map(|drive| &drive.identity).ok_or(CHANGED_DEVICE)?;
    filesystem_call(device, "Unmount")
        .ok_or(refusal("storage-unmount-failed", "마운트를 해제하지 못했습니다. 사용 중인 파일을 닫고 장치 상태를 다시 확인하세요."))?;
    // A method reply alone is not proof that this filesystem is unmounted.
    let after = external().map_err(|_| UNCONFIRMED)?;
    after.drive(device).filter(|drive| drive.identity == *identity && !drive.mounted).ok_or(UNCONFIRMED)?;
    Ok(after.value())
}

#[cfg(test)]
#[path = "storage_tests.rs"]
mod tests;
