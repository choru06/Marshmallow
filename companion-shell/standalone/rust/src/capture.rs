// SPDX-License-Identifier: MIT
//! `--capture`: screenshots, result opening, clipboard copy and private edits.
//!
//! Replaces the non-portal actions of `companion-shell/capture.py` with the same
//! arguments, JSON replies and exit codes. Every invocation belongs to an
//! explicit shell gesture: nothing is persisted besides the requested file.
//! The external tool writes only into a private stage directory; the verified
//! inode is then published under a new name without replacing anything.
use crate::output_control::sha256_hex;
use serde_json::{json, Value};
use std::{
    env,
    ffi::{CString, OsStr},
    fs::{self, File},
    io::{self, BufReader, BufWriter, Read, Write},
    os::{
        fd::{AsRawFd, FromRawFd, OwnedFd, RawFd},
        unix::{ffi::OsStrExt, fs::PermissionsExt, process::CommandExt},
    },
    path::{Component, Path, PathBuf},
    process::{Child, Command, Stdio},
    sync::atomic::{AtomicBool, Ordering},
    thread,
    time::{Duration, Instant},
};

pub(crate) const MODES: [(&str, &str); 4] =
    [("full", "--fullscreen"), ("current", "--current"), ("region", "--region"), ("window", "--activewindow")];
const PNG_SIGNATURE: &[u8; 8] = b"\x89PNG\r\n\x1a\n";
/// A region selection waits for the user's confirmation.
const CAPTURE_TIMEOUT: Duration = Duration::from_secs(120);
/// Observe immediate errors, not the viewer's lifetime.
const OPEN_HANDOFF_GRACE: Duration = Duration::from_millis(300);
const COPY_TIMEOUT: Duration = Duration::from_secs(5);
pub(crate) const EDIT_MAX_PIXELS: u64 = 16_000_000;
const EDIT_MAX_BYTES: i64 = 64 * 1024 * 1024;
const PREVIEW_MAX_BYTES: usize = 512 * 1024;
const PREVIEW_SIDE: u32 = 320;
const EDIT_KINDS: [&str; 6] = ["rotate-left", "rotate-right", "crop-square", "redact", "outline", "mark-preview"];

const CHANGED: &str = "저장된 이미지가 변경되었습니다.";
const EDIT_FAILED: &str = "이미지를 편집하지 못했습니다. 파일과 저장 공간을 확인하세요.";
const TOO_LARGE: &str = "이미지가 너무 큽니다. 외부 편집기를 이용하세요.";

#[derive(Debug)]
pub(crate) enum Fail {
    /// A known refusal: `{"ok":false,"error":code,"message":message}`, exit 1.
    Refused(&'static str, String),
    /// The user or the shell cancelled: exit 0.
    Cancelled,
    /// Any other file or process error; kept for test diagnostics.
    #[allow(dead_code)]
    Io(io::Error),
}

impl From<io::Error> for Fail {
    fn from(error: io::Error) -> Self {
        Self::Io(error)
    }
}

pub(crate) type Outcome<T> = Result<T, Fail>;

pub(crate) fn refuse(code: &'static str, message: &str) -> Fail {
    Fail::Refused(code, message.into())
}

/// Moments at which tests can interfere with a capture or an edit.
/// Only test doubles read the paths.
#[allow(dead_code)]
#[derive(Debug)]
pub(crate) enum Checkpoint<'a> {
    /// The staged capture passed validation; its path inside the stage.
    Validated(&'a Path),
    /// About to publish under this public path.
    Publishing(&'a Path),
    /// About to encode an edit result.
    Encoding,
    /// The edit result is written and synced; the source path.
    EditWritten(&'a Path),
    /// The portal result passed validation; nothing exists in the folder yet.
    PortalOpened,
    /// The portal copy is complete and synced under this private stage path.
    PortalCopied(&'a Path),
}

/// Everything outside the file checks: replaced in tests.
pub(crate) trait Tools {
    fn which(&self, name: &str) -> Option<PathBuf>;
    /// `$(xdg-user-dir PICTURES)/Screenshots`, resolved.
    fn folder(&mut self) -> PathBuf;
    fn cancelled(&self) -> bool;
    /// Local time as `%Y%m%d-%H%M%S`.
    fn now(&self) -> String;
    /// Run the capture tool in its own session until it exits: its exit code.
    fn capture_tool(&mut self, argv: &[String]) -> Outcome<i32>;
    /// Run the region selector: its stdout, or `None` when it did not succeed.
    fn select_region(&mut self, selector: &Path) -> Outcome<Option<Vec<u8>>>;
    /// Hand an opener to its own session; fail only on an immediate rejection.
    fn hand_off(&mut self, argv: &[String]) -> io::Result<()>;
    /// Run the clipboard tool with `stdin` as its input.
    fn copy(&mut self, argv: &[String], stdin: RawFd) -> io::Result<()>;
    fn env(&self, name: &str) -> Option<String>;
    /// The standalone session selected the portal backend.
    fn portal_enabled(&self) -> bool {
        self.env("MARSHMALLOW_STANDALONE").as_deref() == Some("1")
            && self.env("MARSHMALLOW_CAPTURE_BACKEND").as_deref() == Some("portal")
    }
    /// A running portal offers interactive screenshots; nothing is started.
    fn portal_available(&mut self) -> bool;
    /// One interactive portal screenshot: the portal-owned result path.
    fn portal_screenshot(&mut self) -> Outcome<PathBuf>;
    fn checkpoint(&mut self, _at: Checkpoint<'_>) -> io::Result<()> {
        Ok(())
    }
}

// ---- small file-system primitives ----------------------------------------------

fn c_path(path: &Path) -> io::Result<CString> {
    CString::new(path.as_os_str().as_bytes()).map_err(|_| io::Error::from(io::ErrorKind::InvalidInput))
}

fn check(result: libc::c_int) -> io::Result<libc::c_int> {
    if result < 0 {
        Err(io::Error::last_os_error())
    } else {
        Ok(result)
    }
}

fn open_at(directory: RawFd, name: &Path, flags: libc::c_int, mode: libc::mode_t) -> io::Result<OwnedFd> {
    let name = c_path(name)?;
    // SAFETY: a valid C string; the new descriptor is owned by the result.
    let fd = check(unsafe { libc::openat(directory, name.as_ptr(), flags | libc::O_CLOEXEC, mode as libc::c_uint) })?;
    // SAFETY: `fd` was just returned by openat.
    Ok(unsafe { OwnedFd::from_raw_fd(fd) })
}

fn open_directory(path: &Path) -> io::Result<OwnedFd> {
    open_at(libc::AT_FDCWD, path, libc::O_RDONLY | libc::O_DIRECTORY | libc::O_NOFOLLOW, 0)
}

fn fstat(fd: RawFd) -> io::Result<libc::stat> {
    // SAFETY: zeroed stat is a valid out-parameter.
    let mut info: libc::stat = unsafe { std::mem::zeroed() };
    // SAFETY: `info` is writable for the call.
    check(unsafe { libc::fstat(fd, &mut info) })?;
    Ok(info)
}

fn stat_at(directory: RawFd, name: &Path, flags: libc::c_int) -> io::Result<libc::stat> {
    let name = c_path(name)?;
    // SAFETY: zeroed stat is a valid out-parameter.
    let mut info: libc::stat = unsafe { std::mem::zeroed() };
    // SAFETY: a valid C string and a writable stat.
    check(unsafe { libc::fstatat(directory, name.as_ptr(), &mut info, flags) })?;
    Ok(info)
}

fn unlink_at(directory: RawFd, name: &Path, flags: libc::c_int) -> io::Result<()> {
    let name = c_path(name)?;
    // SAFETY: a valid C string.
    check(unsafe { libc::unlinkat(directory, name.as_ptr(), flags) }).map(drop)
}

fn link_at(from_dir: RawFd, from: &Path, to_dir: RawFd, to: &Path, flags: libc::c_int) -> io::Result<()> {
    let (from, to) = (c_path(from)?, c_path(to)?);
    // SAFETY: valid C strings.
    check(unsafe { libc::linkat(from_dir, from.as_ptr(), to_dir, to.as_ptr(), flags) }).map(drop)
}

fn sync(fd: RawFd) -> io::Result<()> {
    // SAFETY: fsync only flushes the descriptor.
    check(unsafe { libc::fsync(fd) }).map(drop)
}

fn same_file(left: &libc::stat, right: &libc::stat) -> bool {
    (left.st_dev, left.st_ino) == (right.st_dev, right.st_ino)
}

fn random_text(length: usize, alphabet: &[u8]) -> String {
    let mut bytes = vec![0u8; length];
    let mut filled = 0;
    while filled < length {
        // SAFETY: the remaining part of `bytes` is writable.
        let count = unsafe { libc::getrandom(bytes[filled..].as_mut_ptr().cast(), length - filled, 0) };
        if count > 0 {
            filled += count as usize;
        }
    }
    bytes.iter().map(|byte| alphabet[*byte as usize % alphabet.len()] as char).collect()
}

/// `os.stat_result` fields compared by the Python helper, in its order.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) struct Signature {
    dev: u64,
    ino: u64,
    mode: u32,
    uid: u32,
    nlink: u64,
    size: i64,
    mtime: i128,
    ctime: i128,
}

impl Signature {
    #[allow(clippy::unnecessary_cast)]
    fn of(info: &libc::stat) -> Self {
        Self {
            dev: info.st_dev as u64,
            ino: info.st_ino as u64,
            mode: info.st_mode as u32,
            uid: info.st_uid as u32,
            nlink: info.st_nlink as u64,
            size: info.st_size as i64,
            mtime: i128::from(info.st_mtime) * 1_000_000_000 + i128::from(info.st_mtime_nsec),
            ctime: i128::from(info.st_ctime) * 1_000_000_000 + i128::from(info.st_ctime_nsec),
        }
    }
    /// chmod may change mode and ctime, never the contents.
    fn contents(&self) -> (u64, u64, u32, u64, i64, i128) {
        (self.dev, self.ino, self.uid, self.nlink, self.size, self.mtime)
    }
    /// Linking changes the link count and ctime only.
    fn stable(&self) -> (u64, u64, u32, u32, i64, i128) {
        (self.dev, self.ino, self.mode, self.uid, self.size, self.mtime)
    }
    /// The edit lease: also binds ctime, so any change invalidates a preview.
    fn edit(&self) -> String {
        format!("({}, {}, {}, {}, {}, {})", self.dev, self.ino, self.mode, self.size, self.mtime, self.ctime)
    }
}

pub(crate) fn validate_image(fd: RawFd) -> Outcome<libc::stat> {
    let info = fstat(fd)?;
    // SAFETY: getuid has no preconditions.
    let uid = unsafe { libc::getuid() };
    if info.st_mode & libc::S_IFMT != libc::S_IFREG || info.st_uid != uid || info.st_nlink as u64 != 1 || info.st_size < 24 {
        return Err(refuse("invalid-image", "저장된 이미지를 확인하지 못했습니다."));
    }
    let mut header = [0u8; 24];
    // SAFETY: `header` is writable for 24 bytes.
    let count = unsafe { libc::pread(fd, header.as_mut_ptr().cast(), 24, 0) };
    let dimension = |range: std::ops::Range<usize>| u32::from_be_bytes(header[range].try_into().unwrap_or_default());
    if count != 24 || &header[..8] != PNG_SIGNATURE || &header[12..16] != b"IHDR" || dimension(16..20) == 0 || dimension(20..24) == 0 {
        return Err(refuse("invalid-image", "저장된 이미지가 PNG 형식이 아닙니다."));
    }
    Ok(info)
}

/// Read only the PNG header, without following a replacement symlink or FIFO.
fn image_info(path: &Path) -> Outcome<libc::stat> {
    let fd = open_at(libc::AT_FDCWD, path, libc::O_RDONLY | libc::O_NOFOLLOW | libc::O_NONBLOCK, 0)?;
    validate_image(fd.as_raw_fd())
}

// ---- names and URIs ------------------------------------------------------------

/// `marshmallow-YYYYmmdd-HHMMSS-<suffix>.png`
pub(crate) fn valid_filename(name: &str) -> bool {
    let Some(rest) = name.strip_prefix("marshmallow-") else { return false };
    let Some(rest) = rest.strip_suffix(".png") else { return false };
    let bytes = rest.as_bytes();
    bytes.len() > 16
        && bytes[..8].iter().all(u8::is_ascii_digit)
        && bytes[8] == b'-'
        && bytes[9..15].iter().all(u8::is_ascii_digit)
        && bytes[15] == b'-'
        && bytes[16..].iter().all(|byte| byte.is_ascii_alphanumeric() || matches!(byte, b'_' | b'-'))
}

/// `pathlib.PurePosixPath.as_uri()`.
pub(crate) fn file_uri(path: &Path) -> String {
    let mut uri = String::from("file://");
    for byte in path.as_os_str().as_bytes() {
        if byte.is_ascii_alphanumeric() || matches!(byte, b'_' | b'.' | b'-' | b'~' | b'/') {
            uri.push(*byte as char);
        } else {
            uri.push_str(&format!("%{byte:02X}"));
        }
    }
    uri
}

fn result_value(folder: &Path, name: &str) -> Value {
    let path = folder.join(name);
    json!({"file": name, "path": path.to_string_lossy(), "folder": folder.to_string_lossy(), "url": file_uri(&path)})
}

/// Python `Path` equality: `..` is kept, `.` and repeated separators are not.
fn same_path(left: &Path, right: &Path) -> bool {
    fn parts(path: &Path) -> Vec<Component<'_>> {
        path.components().filter(|part| *part != Component::CurDir).collect()
    }
    parts(left) == parts(right)
}

fn parent(path: &Path) -> PathBuf {
    match path.parent() {
        Some(parent) if !parent.as_os_str().is_empty() => parent.to_path_buf(),
        _ => PathBuf::from("."),
    }
}

fn name_of(path: &Path) -> String {
    path.file_name().map(|name| name.to_string_lossy().into_owned()).unwrap_or_default()
}

/// `xdg-user-dir PICTURES` prints `$HOME` for a missing entry; Qt and
/// Spectacle use `~/Pictures` then, not `~/Screenshots`.
pub(crate) fn folder_from(reply: &str, home: &Path) -> PathBuf {
    let pictures = Path::new(reply.trim());
    let unset = pictures.as_os_str().is_empty() || !pictures.is_absolute() || same_path(pictures, home);
    let base = if unset { home.join("Pictures") } else { pictures.to_path_buf() };
    resolve(&base.join("Screenshots"))
}

/// `Path.resolve()`: follow symlinks in the existing part of the path.
pub(crate) fn resolve(path: &Path) -> PathBuf {
    let mut existing = path.to_path_buf();
    let mut rest = Vec::new();
    loop {
        if let Ok(real) = existing.canonicalize() {
            return rest.iter().rev().fold(real, |path, part: &std::ffi::OsString| path.join(part));
        }
        match (existing.file_name(), existing.parent()) {
            (Some(name), Some(parent)) => {
                rest.push(name.to_os_string());
                existing = parent.to_path_buf();
            }
            _ => return path.to_path_buf(),
        }
    }
}

// ---- capture -------------------------------------------------------------------

fn mode_flag(mode: &str) -> Option<&'static str> {
    MODES.iter().find(|(name, _)| *name == mode).map(|(_, flag)| *flag)
}

/// A private stage directory inside the screenshot folder. Dropping it removes
/// only the tool-owned basename and the stage itself, never a public result.
struct Stage {
    directory: OwnedFd,
    stage: Option<OwnedFd>,
    stage_name: PathBuf,
}

impl Stage {
    fn create(folder: &Path) -> io::Result<Self> {
        let directory = open_directory(folder)?;
        let mut attempts = 0;
        let stage_name = loop {
            let name = PathBuf::from(format!(".capture-{}", random_text(8, b"abcdefghijklmnopqrstuvwxyz0123456789_")));
            let c_name = c_path(&name)?;
            // SAFETY: a valid C string.
            match check(unsafe { libc::mkdirat(directory.as_raw_fd(), c_name.as_ptr(), 0o700) }) {
                Ok(_) => break name,
                Err(error) if error.kind() == io::ErrorKind::AlreadyExists && attempts < 100 => attempts += 1,
                Err(error) => return Err(error),
            }
        };
        let mut stage = Self { directory, stage: None, stage_name };
        let flags = libc::O_RDONLY | libc::O_DIRECTORY | libc::O_NOFOLLOW;
        stage.stage = Some(open_at(stage.directory.as_raw_fd(), &stage.stage_name, flags, 0)?);
        drop(open_at(stage.fd(), Path::new("capture.png"), libc::O_WRONLY | libc::O_CREAT | libc::O_EXCL, 0o600)?);
        Ok(stage)
    }
    fn fd(&self) -> RawFd {
        self.stage.as_ref().map_or(-1, AsRawFd::as_raw_fd)
    }
    fn suffix(&self) -> String {
        name_of(&self.stage_name)[".capture-".len()..].to_owned()
    }
}

impl Drop for Stage {
    fn drop(&mut self) {
        let Some(stage) = self.stage.take() else {
            let _ = unlink_at(self.directory.as_raw_fd(), &self.stage_name, libc::AT_REMOVEDIR);
            return;
        };
        let _ = unlink_at(stage.as_raw_fd(), Path::new("capture.png"), 0);
        if let (Ok(current), Ok(opened)) =
            (stat_at(self.directory.as_raw_fd(), &self.stage_name, libc::AT_SYMLINK_NOFOLLOW), fstat(stage.as_raw_fd()))
        {
            if same_file(&current, &opened) {
                let _ = unlink_at(self.directory.as_raw_fd(), &self.stage_name, libc::AT_REMOVEDIR);
            }
        }
    }
}

fn check_capture_directory(folder: &Path, directory: RawFd) -> Outcome<()> {
    let opened = fstat(directory)?;
    match fs::symlink_metadata(folder) {
        Ok(current) if std::os::unix::fs::MetadataExt::dev(&current) == opened.st_dev as u64
            && std::os::unix::fs::MetadataExt::ino(&current) == opened.st_ino as u64 => Ok(()),
        Ok(_) => Err(refuse("invalid-image", "캡처 저장 폴더가 변경되었습니다.")),
        Err(error) => Err(error.into()),
    }
}

fn valid_geometry(geometry: &str) -> bool {
    let number = |text: &str, signed: bool, positive: bool| {
        let digits = if signed { text.strip_prefix('-').unwrap_or(text) } else { text };
        (1..=6).contains(&digits.len())
            && digits.bytes().all(|byte| byte.is_ascii_digit())
            && (!positive || !digits.starts_with('0'))
    };
    let Some((position, size)) = geometry.split_once(' ') else { return false };
    let (Some((x, y)), Some((width, height))) = (position.split_once(','), size.split_once('x')) else { return false };
    number(x, true, false) && number(y, true, false) && number(width, false, true) && number(height, false, true)
}

/// Read slurp's rectangle only; never interpolate it into a shell command.
fn select_region(tools: &mut dyn Tools, selector: &Path) -> Outcome<String> {
    let Some(data) = tools.select_region(selector)? else { return Err(Fail::Cancelled) };
    let invalid = || refuse("invalid-region", "선택한 영역을 확인하지 못했습니다.");
    let text = std::str::from_utf8(&data).ok().filter(|text| text.is_ascii()).ok_or_else(invalid)?;
    let geometry = text.trim_matches(|c: char| c.is_ascii_whitespace() || c == '\x0b' || c == '\x0c');
    if !valid_geometry(geometry) {
        return Err(invalid());
    }
    Ok(geometry.to_owned())
}

fn capture_to_stage(tools: &mut dyn Tools, mode: &str, pointer: bool, standalone: Option<(&Path, Option<&Path>, &str)>, executable: &Path, target: &Path) -> Outcome<()> {
    let text = |path: &Path| path.to_string_lossy().into_owned();
    let command = match standalone {
        Some((grim, selector, output)) => {
            let mut command = vec![text(grim)];
            if pointer {
                command.push("-c".into());
            }
            if mode == "current" {
                command.extend(["-o".into(), output.to_owned()]);
            } else if mode == "region" {
                let selector = selector.ok_or_else(|| refuse("unavailable", "grim과 slurp를 설치한 뒤 다시 시도하세요."))?;
                command.extend(["-g".into(), select_region(tools, selector)?]);
            }
            command.push(text(target));
            command
        }
        None => {
            // --new-instance keeps this job independent of an already-open
            // Spectacle; a forwarded request could exit before the file exists.
            let mut command = vec![text(executable), "--new-instance".into(), "--background".into(), "--nonotify".into()];
            command.push(mode_flag(mode).unwrap_or_default().into());
            if pointer {
                command.push("--pointer".into());
            }
            command.extend(["--output".into(), text(target)]);
            command
        }
    };
    if tools.cancelled() {
        return Err(Fail::Cancelled);
    }
    let code = tools.capture_tool(&command)?;
    // A cancellation may arrive during the final successful wait.
    if tools.cancelled() {
        return Err(Fail::Cancelled);
    }
    if code != 0 {
        return Err(refuse("capture-failed", "캡처하지 못했습니다. 캡처 도구와 화면 연결을 확인하세요."));
    }
    // Escape in Spectacle's region selector exits normally without an image.
    if mode == "region" && fs::symlink_metadata(target).is_ok_and(|info| info.is_file() && info.len() == 0) {
        return Err(Fail::Cancelled);
    }
    Ok(())
}

pub(crate) fn capture(tools: &mut dyn Tools, mode: &str, pointer: &str, standalone: bool, output: &str) -> Outcome<Value> {
    // Validate before looking up commands, creating folders, or allocating files.
    if mode_flag(mode).is_none() || !matches!(pointer, "true" | "false") {
        return Err(refuse("invalid-options", "캡처 범위와 포인터 설정을 다시 선택하세요."));
    }
    if tools.cancelled() {
        return Err(Fail::Cancelled);
    }
    let (executable, selector) = if standalone {
        let control = |c: char| (c as u32) < 32 || c as u32 == 127;
        if mode == "window" || (mode == "current" && (output.is_empty() || output.chars().count() > 128 || output.chars().any(control))) {
            return Err(refuse("invalid-options", "독립 세션의 캡처 범위를 확인하세요."));
        }
        let grim = tools.which("grim");
        let selector = if mode == "region" { tools.which("slurp") } else { None };
        match grim {
            Some(grim) if mode != "region" || selector.is_some() => (grim, selector),
            _ => return Err(refuse("unavailable", "grim과 slurp를 설치한 뒤 다시 시도하세요.")),
        }
    } else {
        (tools.which("spectacle").ok_or_else(|| refuse("unavailable", "Spectacle을 설치한 뒤 다시 시도하세요."))?, None)
    };
    let folder = tools.folder();
    fs::create_dir_all(&folder)?;
    let stage = Stage::create(&folder)?;
    let name = format!("marshmallow-{}-{}.png", tools.now(), stage.suffix());
    check_capture_directory(&folder, stage.directory.as_raw_fd())?;
    let target = folder.join(&stage.stage_name).join("capture.png");
    let standalone = standalone.then_some((executable.as_path(), selector.as_deref(), output));
    capture_to_stage(tools, mode, pointer == "true", standalone, &executable, &target)?;

    let image = open_at(stage.fd(), Path::new("capture.png"), libc::O_RDONLY | libc::O_NOFOLLOW | libc::O_NONBLOCK, 0)?;
    let image_fd = image.as_raw_fd();
    let changed = || refuse("invalid-image", CHANGED);
    let info = Signature::of(&validate_image(image_fd)?);
    tools.checkpoint(Checkpoint::Validated(&target))?;
    let current = Signature::of(&stat_at(stage.fd(), Path::new("capture.png"), libc::AT_SYMLINK_NOFOLLOW)?);
    if info != current || info != Signature::of(&fstat(image_fd)?) {
        return Err(changed());
    }
    // SAFETY: fchmod on our own open descriptor.
    check(unsafe { libc::fchmod(image_fd, 0o600) })?;
    let written = Signature::of(&fstat(image_fd)?);
    if written.contents() != info.contents() {
        return Err(changed());
    }
    sync(image_fd)?;
    if tools.cancelled() {
        return Err(Fail::Cancelled);
    }
    check_capture_directory(&folder, stage.directory.as_raw_fd())?;
    let current = Signature::of(&stat_at(stage.fd(), Path::new("capture.png"), libc::AT_SYMLINK_NOFOLLOW)?);
    if current != written || Signature::of(&fstat(image_fd)?) != written {
        return Err(changed());
    }
    // Publish the verified inode without replacing any existing screenshot.
    // The external tool never receives this public path.
    tools.checkpoint(Checkpoint::Publishing(&folder.join(&name)))?;
    let source = PathBuf::from(format!("/proc/self/fd/{image_fd}"));
    link_at(libc::AT_FDCWD, &source, stage.directory.as_raw_fd(), Path::new(&name), libc::AT_SYMLINK_FOLLOW)?;
    unlink_at(stage.fd(), Path::new("capture.png"), 0)?;
    let linked = Signature::of(&fstat(image_fd)?);
    if linked.stable() != written.stable() || linked.nlink != 1 {
        return Err(changed());
    }
    sync(stage.directory.as_raw_fd())?;
    check_capture_directory(&folder, stage.directory.as_raw_fd())?;
    if Signature::of(&stat_at(stage.directory.as_raw_fd(), Path::new(&name), libc::AT_SYMLINK_NOFOLLOW)?) != linked {
        return Err(changed());
    }
    Ok(result_value(&folder, &name))
}

// ---- open and copy -------------------------------------------------------------

fn open_target(tools: &mut dyn Tools, kind: &str, target: &Path) -> Outcome<Value> {
    if kind == "file" {
        if image_info(target).is_err() {
            return Err(refuse("missing-file", "캡처 파일이 이동되었거나 삭제되었습니다."));
        }
    } else if !parent(target).is_dir() {
        return Err(refuse("missing-folder", "캡처 저장 폴더가 이동되었거나 삭제되었습니다."));
    }
    let opener = tools.which("xdg-open").ok_or_else(|| refuse("open-unavailable", "파일을 열려면 xdg-open이 필요합니다. 경로를 복사해 주세요."))?;
    let destination = if kind == "file" { target.to_path_buf() } else { parent(target) };
    // xdg-open may stay alive for as long as the application it launches.
    // Success means the request was handed off, not that a viewer finished.
    tools
        .hand_off(&[opener.to_string_lossy().into_owned(), file_uri(&destination)])
        .map_err(|_| refuse("open-failed", "열지 못했습니다. 경로를 복사해 파일 관리자에서 열어 주세요."))?;
    Ok(Value::Null)
}

fn open_result(tools: &mut dyn Tools, kind: &str, filename: &str) -> Outcome<Value> {
    if !matches!(kind, "file" | "folder") || !valid_filename(filename) {
        return Err(refuse("invalid-file", "캡처 결과를 다시 선택하세요."));
    }
    let target = tools.folder().join(filename);
    open_target(tools, kind, &target)
}

/// Refuse a stale folder rather than opening a same-named file elsewhere.
fn open_result_path(tools: &mut dyn Tools, kind: &str, filename: &str) -> Outcome<Value> {
    let target = Path::new(filename);
    if !matches!(kind, "file" | "folder") || !valid_filename(&name_of(target)) {
        return Err(refuse("invalid-file", "캡처 결과를 다시 선택하세요."));
    }
    if !same_path(&parent(target), &tools.folder()) {
        return Err(refuse("folder-changed", "캡처 저장 폴더가 바뀌었습니다. 경로를 복사해 파일 관리자에서 열어 주세요."));
    }
    open_target(tools, kind, target)
}

/// Open the selected result inside the current screenshot folder.
fn open_selected(tools: &mut dyn Tools, filename: &str, missing: (&'static str, &'static str)) -> Outcome<(PathBuf, String, OwnedFd, OwnedFd)> {
    let target = Path::new(filename);
    let folder = tools.folder();
    let name = name_of(target);
    if !same_path(&parent(target), &folder) || !valid_filename(&name) {
        return Err(refuse("invalid-file", "캡처 결과를 다시 선택하세요."));
    }
    let directory = open_directory(&folder).map_err(|_| refuse(missing.0, missing.1))?;
    let fd = open_at(directory.as_raw_fd(), Path::new(&name), libc::O_RDONLY | libc::O_NOFOLLOW | libc::O_NONBLOCK, 0)
        .map_err(|_| refuse("missing-file", if missing.0 == "missing-file" { missing.1 } else { "캡처 파일을 확인하세요." }))?;
    Ok((folder, name, directory, fd))
}

fn copy_image(tools: &mut dyn Tools, filename: &str) -> Outcome<Value> {
    let (_, _, _, fd) = open_selected(tools, filename, ("missing-file", "캡처 파일이 이동되었거나 삭제되었습니다."))?;
    validate_image(fd.as_raw_fd())?;
    let copier = tools.which("wl-copy").ok_or_else(|| refuse("copy-unavailable", "이미지를 복사하려면 wl-copy를 설치하세요."))?;
    // Pass the validated descriptor so a path replacement cannot change what is copied.
    tools
        .copy(&[copier.to_string_lossy().into_owned(), "--type".into(), "image/png".into()], fd.as_raw_fd())
        .map_err(|_| refuse("copy-failed", "이미지를 복사하지 못했습니다. 화면 연결을 확인한 뒤 다시 시도하세요."))?;
    Ok(Value::Null)
}

// ---- edits ---------------------------------------------------------------------

/// Straight (not premultiplied) 8-bit RGBA without any metadata.
#[derive(Clone, Debug, PartialEq)]
pub(crate) struct Rgba {
    pub width: u32,
    pub height: u32,
    pub pixels: Vec<u8>,
}

impl Rgba {
    fn at(&self, x: u32, y: u32) -> usize {
        (y as usize * self.width as usize + x as usize) * 4
    }
    fn map(&self, width: u32, height: u32, source: impl Fn(u32, u32) -> (u32, u32)) -> Self {
        let mut pixels = Vec::with_capacity(width as usize * height as usize * 4);
        for y in 0..height {
            for x in 0..width {
                let (sx, sy) = source(x, y);
                let at = self.at(sx, sy);
                pixels.extend_from_slice(&self.pixels[at..at + 4]);
            }
        }
        Self { width, height, pixels }
    }
    /// PIL `Transpose.ROTATE_90`: counterclockwise.
    pub(crate) fn rotate_left(&self) -> Self {
        let width = self.width;
        self.map(self.height, self.width, |x, y| (width - 1 - y, x))
    }
    /// PIL `Transpose.ROTATE_270`: clockwise.
    pub(crate) fn rotate_right(&self) -> Self {
        let height = self.height;
        self.map(self.height, self.width, |x, y| (y, height - 1 - x))
    }
    pub(crate) fn crop_square(&self) -> Self {
        let side = self.width.min(self.height);
        let (left, top) = ((self.width - side) / 2, (self.height - side) / 2);
        self.map(side, side, |x, y| (x + left, y + top))
    }
    fn fill(&mut self, (left, top, right, bottom): (u32, u32, u32, u32), inside: impl Fn(u32, u32) -> bool, color: [u8; 4]) {
        for y in top..bottom {
            for x in left..right {
                if inside(x, y) {
                    let at = self.at(x, y);
                    self.pixels[at..at + 4].copy_from_slice(&color);
                }
            }
        }
    }
    /// Replace RGB and alpha, not a translucent overlay.
    pub(crate) fn redact(&mut self, area: (u32, u32, u32, u32)) {
        self.fill(area, |_, _| true, [0, 0, 0, 255]);
    }
    /// PIL `ImageDraw.rectangle(..., outline=(255, 213, 0, 255), width=w)`.
    pub(crate) fn outline(&mut self, area: (u32, u32, u32, u32)) {
        let (left, top, right, bottom) = area;
        let thickness = (self.width.min(self.height) / 200).max(1).min(((right - left).min(bottom - top) / 2).max(1));
        let inside = move |x: u32, y: u32| x < left + thickness || x + thickness >= right || y < top + thickness || y + thickness >= bottom;
        self.fill(area, inside, [255, 213, 0, 255]);
    }
    /// Area average over premultiplied alpha.
    pub(crate) fn resize(&self, width: u32, height: u32) -> Self {
        fn weights(source: u32, target: u32) -> Vec<Vec<(usize, f64)>> {
            let scale = f64::from(source) / f64::from(target);
            (0..target)
                .map(|index| {
                    let (start, end) = (f64::from(index) * scale, f64::from(index + 1) * scale);
                    let mut row = Vec::new();
                    let mut cell = start.floor() as u32;
                    while f64::from(cell) < end && cell < source {
                        let overlap = (end.min(f64::from(cell + 1)) - start.max(f64::from(cell))).max(0.0);
                        if overlap > 0.0 {
                            row.push((cell as usize, overlap / scale));
                        }
                        cell += 1;
                    }
                    row
                })
                .collect()
        }
        let (columns, rows) = (weights(self.width, width), weights(self.height, height));
        let mut by_source: Vec<Vec<(usize, f64)>> = vec![Vec::new(); self.height as usize];
        for (target, row) in rows.iter().enumerate() {
            for &(source, weight) in row {
                by_source[source].push((target, weight));
            }
        }
        let stride = width as usize * 4;
        let mut sums = vec![0f64; stride * height as usize];
        let mut line = vec![0f64; stride];
        for (y, targets) in by_source.iter().enumerate() {
            if targets.is_empty() {
                continue;
            }
            line.iter_mut().for_each(|value| *value = 0.0);
            for (x, sources) in columns.iter().enumerate() {
                for &(sx, weight) in sources {
                    let at = (y * self.width as usize + sx) * 4;
                    let alpha = f64::from(self.pixels[at + 3]);
                    for channel in 0..3 {
                        line[x * 4 + channel] += weight * f64::from(self.pixels[at + channel]) * alpha / 255.0;
                    }
                    line[x * 4 + 3] += weight * alpha;
                }
            }
            for &(target, weight) in targets {
                for (sum, value) in sums[target * stride..(target + 1) * stride].iter_mut().zip(&line) {
                    *sum += weight * value;
                }
            }
        }
        let mut pixels = Vec::with_capacity(sums.len());
        for pixel in sums.chunks_exact(4) {
            let alpha = pixel[3];
            for value in &pixel[..3] {
                let value = if alpha > 0.0 { value * 255.0 / alpha } else { 0.0 };
                pixels.push(value.round().clamp(0.0, 255.0) as u8);
            }
            pixels.push(alpha.round().clamp(0.0, 255.0) as u8);
        }
        Self { width, height, pixels }
    }
}

/// PIL `Image.thumbnail((side, side))`: keep the aspect ratio, never enlarge.
pub(crate) fn thumbnail_size(width: u32, height: u32, side: u32) -> (u32, u32) {
    if width <= side && height <= side {
        return (width, height);
    }
    let aspect = f64::from(width) / f64::from(height);
    let (x, y) = (f64::from(side), f64::from(side));
    let round = |number: f64, key: &dyn Fn(f64) -> f64| {
        let (low, high) = (number.floor(), number.ceil());
        let chosen = if key(high) < key(low) { high } else { low };
        chosen.max(1.0) as u32
    };
    if x / y >= aspect {
        (round(y * aspect, &|n| (aspect - n / y).abs()), side)
    } else {
        (side, round(x / aspect, &|n| if n == 0.0 { 0.0 } else { (aspect - x / n).abs() }))
    }
}

pub(crate) fn decode_png(reader: impl io::BufRead + io::Seek, max_pixels: u64) -> Outcome<Rgba> {
    let failed = || refuse("edit-failed", EDIT_FAILED);
    let mut decoder = png::Decoder::new_with_limits(reader, png::Limits { bytes: 512 * 1024 * 1024 });
    decoder.set_transformations(png::Transformations::normalize_to_color8());
    let mut reader = decoder.read_info().map_err(|_| failed())?;
    let info = reader.info();
    if u64::from(info.width) * u64::from(info.height) > max_pixels {
        return Err(refuse("edit-too-large", TOO_LARGE));
    }
    if info.animation_control.map_or(1, |control| control.num_frames) != 1 {
        return Err(refuse("invalid-image", "일반 PNG 캡처만 편집할 수 있습니다."));
    }
    let mut buffer = vec![0; reader.output_buffer_size().ok_or_else(failed)?];
    let frame = reader.next_frame(&mut buffer).map_err(|_| failed())?;
    // Text chunks may follow the pixels; read to IEND, then drop them.
    reader.finish().map_err(|_| failed())?;
    let channels = match (frame.color_type, frame.bit_depth) {
        (png::ColorType::Grayscale, png::BitDepth::Eight) => 1,
        (png::ColorType::GrayscaleAlpha, png::BitDepth::Eight) => 2,
        (png::ColorType::Rgb, png::BitDepth::Eight) => 3,
        (png::ColorType::Rgba, png::BitDepth::Eight) => 4,
        _ => return Err(failed()),
    };
    let (width, height) = (frame.width, frame.height);
    let mut pixels = Vec::with_capacity(width as usize * height as usize * 4);
    for row in buffer.chunks(frame.line_size).take(height as usize) {
        for pixel in row[..width as usize * channels].chunks_exact(channels) {
            pixels.extend_from_slice(&match channels {
                1 => [pixel[0], pixel[0], pixel[0], 255],
                2 => [pixel[0], pixel[0], pixel[0], pixel[1]],
                3 => [pixel[0], pixel[1], pixel[2], 255],
                _ => [pixel[0], pixel[1], pixel[2], pixel[3]],
            });
        }
    }
    Ok(Rgba { width, height, pixels })
}

pub(crate) fn encode_png(output: impl Write, image: &Rgba) -> Result<(), png::EncodingError> {
    let mut encoder = png::Encoder::new(output, image.width, image.height);
    encoder.set_color(png::ColorType::Rgba);
    encoder.set_depth(png::BitDepth::Eight);
    let mut writer = encoder.write_header()?;
    writer.write_image_data(&image.pixels)?;
    writer.finish()
}

pub(crate) fn base64(data: &[u8]) -> String {
    const TABLE: &[u8; 64] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    let mut text = String::with_capacity(data.len().div_ceil(3) * 4);
    for chunk in data.chunks(3) {
        let value = (u32::from(chunk[0]) << 16) | (u32::from(*chunk.get(1).unwrap_or(&0)) << 8) | u32::from(*chunk.get(2).unwrap_or(&0));
        for index in 0..4 {
            if index <= chunk.len() {
                text.push(TABLE[(value >> (18 - 6 * index) & 63) as usize] as char);
            } else {
                text.push('=');
            }
        }
    }
    text
}

fn mark_token(info: &Signature) -> String {
    sha256_hex(info.edit().as_bytes())
}

pub(crate) fn mark_rectangle(value: &str, width: u32, height: u32) -> Outcome<(u32, u32, u32, u32)> {
    let number = |text: &str| -> Option<u32> {
        let valid = text == "0" || ((1..=8).contains(&text.len()) && !text.starts_with('0') && text.bytes().all(|byte| byte.is_ascii_digit()));
        valid.then(|| text.parse().ok()).flatten()
    };
    let parts: Option<Vec<u32>> = value.split(',').map(number).collect();
    let Some([left, top, right, bottom]) = parts.and_then(|parts| <[u32; 4]>::try_from(parts).ok()) else {
        return Err(refuse("invalid-region", "가릴 영역을 다시 선택하세요."));
    };
    if !(left < right && right <= width && top < bottom && bottom <= height) {
        return Err(refuse("invalid-region", "이미지 안에서 영역을 선택하세요."));
    }
    Ok((left, top, right, bottom))
}

/// A private temporary file in the screenshot folder, removed on drop.
struct Temporary<'a> {
    directory: &'a OwnedFd,
    name: PathBuf,
}

impl Drop for Temporary<'_> {
    fn drop(&mut self) {
        let _ = unlink_at(self.directory.as_raw_fd(), &self.name, 0);
    }
}

/// Preview, or create a new private PNG; never replace the selected capture.
pub(crate) fn edit_copy(tools: &mut dyn Tools, filename: &str, kind: &str, rectangle: Option<&str>, expected: Option<&str>, max_pixels: u64) -> Outcome<Value> {
    let marked = matches!(kind, "redact" | "outline");
    if !EDIT_KINDS.contains(&kind) || marked != (rectangle.is_some() && expected.is_some()) || (!marked && (rectangle.is_some() || expected.is_some())) {
        return Err(refuse("invalid-options", "편집 방법을 다시 선택하세요."));
    }
    let target = Path::new(filename);
    if !valid_filename(&name_of(target)) || !same_path(&parent(target), &tools.folder()) {
        return Err(refuse("invalid-file", "캡처 결과를 다시 선택하세요."));
    }
    if tools.cancelled() {
        return Err(Fail::Cancelled);
    }
    let (folder, name, directory, fd) = open_selected(tools, filename, ("missing-folder", "캡처 저장 폴더를 확인하세요."))?;
    let before = Signature::of(&validate_image(fd.as_raw_fd())?);
    if before.size > EDIT_MAX_BYTES {
        return Err(refuse("edit-too-large", TOO_LARGE));
    }
    if marked && expected != Some(mark_token(&before).as_str()) {
        return Err(refuse("invalid-image", "캡처 파일이 변경되었습니다. 미리보기를 다시 열어 주세요."));
    }
    // SAFETY: duplicates our descriptor for a File that reads from offset 0.
    let source = unsafe { File::from_raw_fd(check(libc::fcntl(fd.as_raw_fd(), libc::F_DUPFD_CLOEXEC, 0))?) };
    let image = decode_png(BufReader::new(&source), max_pixels)?;
    let mut temporary = None;
    let preview = if kind == "mark-preview" {
        let original = (image.width, image.height);
        let (width, height) = thumbnail_size(image.width, image.height, PREVIEW_SIDE);
        let small = if (width, height) == (image.width, image.height) { image } else { image.resize(width, height) };
        let mut data = Vec::new();
        encode_png(&mut data, &small).map_err(|_| refuse("edit-failed", EDIT_FAILED))?;
        if data.len() > PREVIEW_MAX_BYTES {
            return Err(refuse("edit-too-large", "미리보기가 너무 큽니다."));
        }
        Some(json!({"width": original.0, "height": original.1, "png": base64(&data), "token": mark_token(&before)}))
    } else {
        let mut edited = match kind {
            "rotate-left" => image.rotate_left(),
            "rotate-right" => image.rotate_right(),
            "crop-square" => image.crop_square(),
            _ => image,
        };
        if marked {
            let area = mark_rectangle(rectangle.unwrap_or_default(), edited.width, edited.height)?;
            if kind == "redact" { edited.redact(area) } else { edited.outline(area) }
        }
        let token = random_text(32, b"0123456789abcdef");
        let output_name = format!("marshmallow-{}-{kind}-{token}.png", tools.now());
        let file = open_at(directory.as_raw_fd(), Path::new(&format!(".marshmallow-edit-{token}.tmp")),
                           libc::O_WRONLY | libc::O_CREAT | libc::O_EXCL | libc::O_NOFOLLOW, 0o600)
            .map_err(|_| refuse("edit-failed", EDIT_FAILED))?;
        temporary = Some((Temporary { directory: &directory, name: PathBuf::from(format!(".marshmallow-edit-{token}.tmp")) }, output_name));
        let file = File::from(file);
        tools.checkpoint(Checkpoint::Encoding).map_err(|_| refuse("edit-failed", EDIT_FAILED))?;
        let mut writer = BufWriter::new(&file);
        encode_png(&mut writer, &edited).map_err(|_| refuse("edit-failed", EDIT_FAILED))?;
        writer.flush().and_then(|()| file.sync_all()).map_err(|_| refuse("edit-failed", EDIT_FAILED))?;
        drop(writer);
        if file.metadata().map_err(|_| refuse("edit-failed", EDIT_FAILED))?.len() > EDIT_MAX_BYTES as u64 {
            return Err(refuse("edit-too-large", "편집 결과가 너무 큽니다."));
        }
        tools.checkpoint(Checkpoint::EditWritten(target))?;
        None
    };
    if tools.cancelled() {
        return Err(Fail::Cancelled);
    }
    let current = Signature::of(&stat_at(directory.as_raw_fd(), Path::new(&name), libc::AT_SYMLINK_NOFOLLOW)?);
    let opened = Signature::of(&fstat(fd.as_raw_fd())?);
    if before.edit() != opened.edit() || before.edit() != current.edit() {
        return Err(refuse("invalid-image", "캡처 파일이 변경되었습니다. 다시 선택하세요."));
    }
    let (opened, now) = (fstat(directory.as_raw_fd())?, fs::metadata(&folder)?);
    // `st_dev` and `st_ino` are not u64 on every target.
    #[allow(clippy::unnecessary_cast)]
    if (opened.st_dev as u64, opened.st_ino as u64) != (std::os::unix::fs::MetadataExt::dev(&now), std::os::unix::fs::MetadataExt::ino(&now)) {
        return Err(refuse("folder-changed", "캡처 저장 폴더가 바뀌었습니다."));
    }
    if let Some(preview) = preview {
        return Ok(preview);
    }
    let (stage, output_name) = temporary.as_ref().ok_or_else(|| refuse("edit-failed", EDIT_FAILED))?;
    // Publish complete pixels without overwriting an existing name.
    link_at(directory.as_raw_fd(), &stage.name, directory.as_raw_fd(), Path::new(output_name), 0)?;
    Ok(result_value(&folder, output_name))
}

// ---- command line --------------------------------------------------------------

/// Whether the selected backend can capture, without running its tools: the
/// control center rechecks this after an install.
pub(crate) fn capture_check(tools: &mut dyn Tools) -> Value {
    let standalone = tools.env("MARSHMALLOW_STANDALONE").as_deref() == Some("1");
    let available = if tools.portal_enabled() {
        tools.portal_available()
    } else if standalone && tools.env("MARSHMALLOW_COMPOSITOR").as_deref() != Some("kwin") {
        tools.which("grim").is_some() && tools.which("slurp").is_some()
    } else {
        tools.which("spectacle").is_some()
    };
    json!({"capture": available})
}

/// The same answer for the control center's capability list.
pub(crate) fn available() -> bool {
    capture_check(&mut Live { folder: None })["capture"] == true
}

pub(crate) fn dispatch(tools: &mut dyn Tools, args: &[String]) -> Outcome<Value> {
    let args: Vec<&str> = args.iter().map(String::as_str).collect();
    match args.as_slice() {
        ["capture-check"] => Ok(capture_check(tools)),
        ["capture-portal"] => portal::capture_portal(tools),
        ["capture-wayland", mode, pointer, output] => capture(tools, mode, pointer, true, output),
        ["capture", mode, pointer] => capture(tools, mode, pointer, false, ""),
        ["open", kind, filename] => open_result(tools, kind, filename),
        ["open-path", kind, filename] => open_result_path(tools, kind, filename),
        ["edit-copy", filename, kind] => edit_copy(tools, filename, kind, None, None, EDIT_MAX_PIXELS),
        ["edit-copy", filename, kind @ ("redact" | "outline"), rectangle, token] => {
            edit_copy(tools, filename, kind, Some(*rectangle), Some(*token), EDIT_MAX_PIXELS)
        }
        ["copy-image", filename] => copy_image(tools, filename),
        _ => Err(refuse("invalid-options", "알 수 없는 캡처 요청입니다.")),
    }
}

pub(crate) fn reply(result: Outcome<Value>) -> (Value, u8) {
    match result {
        Ok(value) => (json!({"ok": true, "value": value}), 0),
        Err(Fail::Cancelled) => (json!({"ok": false, "cancelled": true, "error": "cancelled", "message": "캡처를 취소했습니다."}), 0),
        Err(Fail::Refused(code, message)) => (json!({"ok": false, "error": code, "message": message}), 1),
        Err(Fail::Io(_)) => (json!({"ok": false, "error": "io-error", "message": "저장 폴더와 권한을 확인한 뒤 다시 시도하세요."}), 1),
    }
}

// ---- the live process ----------------------------------------------------------

static CANCEL: AtomicBool = AtomicBool::new(false);

extern "C" fn on_cancel(_: libc::c_int) {
    CANCEL.store(true, Ordering::SeqCst);
}

/// SIGTERM and SIGINT only set a flag, and interrupt blocking waits (no
/// SA_RESTART), so a child and the private stage are always cleaned up.
fn install_cancel() {
    for signal in [libc::SIGTERM, libc::SIGINT] {
        // SAFETY: zeroed sigaction is valid; the handler only stores an atomic.
        unsafe {
            let mut action: libc::sigaction = std::mem::zeroed();
            action.sa_sigaction = on_cancel as extern "C" fn(libc::c_int) as libc::sighandler_t;
            libc::sigemptyset(&mut action.sa_mask);
            libc::sigaction(signal, &action, std::ptr::null_mut());
        }
    }
}

pub(crate) enum Waited {
    Exited(i32),
    Expired,
    Cancelled,
}

/// Wait for `child` to exit, the deadline, or (if `cancellable`) cancellation.
/// Sleeps on a pidfd, so the exit is observed at once instead of by polling.
pub(crate) fn wait_child(child: &mut Child, deadline: Instant, cancellable: bool) -> io::Result<Waited> {
    // SAFETY: pidfd_open has no memory arguments.
    let pidfd = unsafe { libc::syscall(libc::SYS_pidfd_open, child.id() as libc::pid_t, 0) } as RawFd;
    // SAFETY: a valid pidfd is owned from here; -1 is not wrapped.
    let _owned = (pidfd >= 0).then(|| unsafe { OwnedFd::from_raw_fd(pidfd) });
    loop {
        if let Some(status) = child.try_wait()? {
            return Ok(Waited::Exited(status.code().unwrap_or(-1)));
        }
        if cancellable && CANCEL.load(Ordering::SeqCst) {
            return Ok(Waited::Cancelled);
        }
        let remaining = deadline.saturating_duration_since(Instant::now());
        if remaining.is_zero() {
            return Ok(Waited::Expired);
        }
        let millis = remaining.min(Duration::from_millis(250)).as_millis().max(1) as libc::c_int;
        if pidfd >= 0 {
            let mut poll = libc::pollfd { fd: pidfd, events: libc::POLLIN, revents: 0 };
            // SAFETY: one valid pollfd; EINTR from a cancel signal is expected.
            unsafe { libc::poll(&mut poll, 1, millis) };
        } else {
            thread::sleep(Duration::from_millis(5).min(remaining));
        }
    }
}

/// Stop a child that is still running: its whole session, politely first.
pub(crate) fn stop_child(child: &mut Child) {
    if !matches!(child.try_wait(), Ok(None)) {
        return;
    }
    let group = child.id() as libc::pid_t;
    // SAFETY: the child leads its own session and process group.
    unsafe { libc::killpg(group, libc::SIGTERM) };
    if !matches!(wait_child(child, Instant::now() + Duration::from_secs(1), false), Ok(Waited::Exited(_))) {
        // SAFETY: as above.
        unsafe { libc::killpg(group, libc::SIGKILL) };
        let _ = wait_child(child, Instant::now() + Duration::from_secs(2), false);
    }
}

fn session_command(argv: &[String]) -> io::Result<Command> {
    let program = argv.first().ok_or(io::ErrorKind::InvalidInput)?;
    let mut command = Command::new(program);
    command.args(&argv[1..]).stdin(Stdio::null()).stdout(Stdio::null()).stderr(Stdio::null());
    // SAFETY: setsid is async-signal-safe.
    unsafe {
        command.pre_exec(|| check(libc::setsid()).map(drop));
    }
    Ok(command)
}

pub(crate) fn run_capture_tool(argv: &[String], limit: Duration) -> Outcome<i32> {
    let mut child = session_command(argv)?.spawn()?;
    let waited = wait_child(&mut child, Instant::now() + limit, true);
    stop_child(&mut child);
    match waited? {
        Waited::Exited(code) => Ok(code),
        Waited::Expired => Err(refuse("timeout", "2분 안에 캡처를 마치지 못했습니다. 다시 시도하세요.")),
        Waited::Cancelled => Err(Fail::Cancelled),
    }
}

fn run_selector(selector: &Path) -> Outcome<Option<Vec<u8>>> {
    let mut child = session_command(&[selector.to_string_lossy().into_owned()])?.stdout(Stdio::piped()).spawn()?;
    let result = (|| -> Outcome<Option<Vec<u8>>> {
        let expires = Instant::now() + CAPTURE_TIMEOUT;
        let timeout = || refuse("timeout", "2분 안에 영역을 선택하지 못했습니다.");
        let mut stdout = child.stdout.take().ok_or_else(|| io::Error::from(io::ErrorKind::BrokenPipe))?;
        let fd = stdout.as_raw_fd();
        // SAFETY: sets O_NONBLOCK on our own pipe end.
        unsafe { libc::fcntl(fd, libc::F_SETFL, libc::fcntl(fd, libc::F_GETFL) | libc::O_NONBLOCK) };
        let mut data = Vec::new();
        let mut chunk = [0u8; 512];
        loop {
            if CANCEL.load(Ordering::SeqCst) {
                return Err(Fail::Cancelled);
            }
            let remaining = expires.saturating_duration_since(Instant::now());
            if remaining.is_zero() {
                return Err(timeout());
            }
            let mut poll = libc::pollfd { fd, events: libc::POLLIN, revents: 0 };
            let millis = remaining.min(Duration::from_millis(250)).as_millis().max(1) as libc::c_int;
            // SAFETY: one valid pollfd.
            if unsafe { libc::poll(&mut poll, 1, millis) } <= 0 {
                continue;
            }
            match stdout.read(&mut chunk) {
                Ok(0) => break,
                Ok(count) if data.len() + count <= 4096 => data.extend_from_slice(&chunk[..count]),
                Ok(_) => return Ok(Some(Vec::new())),
                Err(error) if matches!(error.kind(), io::ErrorKind::WouldBlock | io::ErrorKind::Interrupted) => {}
                Err(error) => return Err(error.into()),
            }
        }
        match wait_child(&mut child, expires, true)? {
            Waited::Exited(0) => Ok(Some(data)),
            Waited::Exited(_) => Ok(None),
            Waited::Expired => Err(timeout()),
            Waited::Cancelled => Err(Fail::Cancelled),
        }
    })();
    stop_child(&mut child);
    result
}

/// Hand an opener to its own session without owning its application lifetime.
/// Runs before any thread exists; the child only makes async-signal-safe calls.
pub(crate) fn hand_off(argv: &[String]) -> io::Result<()> {
    let arguments: Vec<CString> = argv
        .iter()
        .map(|arg| CString::new(arg.as_bytes()).map_err(|_| io::Error::from(io::ErrorKind::InvalidInput)))
        .collect::<io::Result<_>>()?;
    let mut pointers: Vec<*const libc::c_char> = arguments.iter().map(|arg| arg.as_ptr()).collect();
    pointers.push(std::ptr::null());
    let null = CString::new("/dev/null").map_err(|_| io::Error::from(io::ErrorKind::InvalidInput))?;
    // SAFETY: fork; the child below only calls async-signal-safe functions.
    let child = check(unsafe { libc::fork() })?;
    if child == 0 {
        // SAFETY: async-signal-safe calls on prepared, valid pointers; never returns.
        unsafe {
            libc::setsid();
            let stream = libc::open(null.as_ptr(), libc::O_RDWR);
            for descriptor in 0..3 {
                libc::dup2(stream, descriptor);
            }
            if stream > 2 {
                libc::close(stream);
            }
            libc::signal(libc::SIGPIPE, libc::SIG_DFL);
            libc::execv(pointers[0], pointers.as_ptr());
            libc::_exit(127);
        }
    }
    let expires = Instant::now() + OPEN_HANDOFF_GRACE;
    loop {
        let mut status = 0;
        // SAFETY: polls our own child.
        let finished = unsafe { libc::waitpid(child, &mut status, libc::WNOHANG) };
        if finished == child {
            return if libc::WIFEXITED(status) && libc::WEXITSTATUS(status) == 0 {
                Ok(())
            } else {
                Err(io::Error::other("the desktop opener rejected the request"))
            };
        }
        let remaining = expires.saturating_duration_since(Instant::now());
        if remaining.is_zero() {
            return Ok(());
        }
        thread::sleep(remaining.min(Duration::from_millis(20)));
    }
}

pub(crate) fn run_copy(argv: &[String], stdin: RawFd) -> io::Result<()> {
    // SAFETY: duplicates the validated descriptor for the child's stdin.
    let input = unsafe { OwnedFd::from_raw_fd(check(libc::fcntl(stdin, libc::F_DUPFD_CLOEXEC, 0))?) };
    let program = argv.first().ok_or(io::ErrorKind::InvalidInput)?;
    let mut child = Command::new(program).args(&argv[1..]).stdin(Stdio::from(input))
        .stdout(Stdio::null()).stderr(Stdio::null()).spawn()?;
    match wait_child(&mut child, Instant::now() + COPY_TIMEOUT, false)? {
        Waited::Exited(0) => Ok(()),
        Waited::Exited(_) => Err(io::Error::other("clipboard tool failed")),
        _ => {
            let _ = child.kill();
            let _ = child.wait();
            Err(io::ErrorKind::TimedOut.into())
        }
    }
}

/// `shutil.which`: the first executable regular file on `PATH`.
pub(crate) fn which_in(path: Option<&OsStr>, name: &str) -> Option<PathBuf> {
    env::split_paths(path?).filter(|dir| !dir.as_os_str().is_empty()).map(|dir| dir.join(name)).find(|candidate| {
        let Ok(c_name) = c_path(candidate) else { return false };
        // SAFETY: a valid C string.
        fs::metadata(candidate).is_ok_and(|info| info.is_file() && info.permissions().mode() & 0o111 != 0)
            && unsafe { libc::access(c_name.as_ptr(), libc::X_OK) } == 0
    })
}

fn local_time() -> String {
    // SAFETY: time and localtime_r write only into the provided tm.
    unsafe {
        let now = libc::time(std::ptr::null_mut());
        let mut tm: libc::tm = std::mem::zeroed();
        libc::localtime_r(&now, &mut tm);
        format!("{:04}{:02}{:02}-{:02}{:02}{:02}", tm.tm_year + 1900, tm.tm_mon + 1, tm.tm_mday, tm.tm_hour, tm.tm_min, tm.tm_sec)
    }
}

struct Live {
    folder: Option<PathBuf>,
}

impl Tools for Live {
    fn which(&self, name: &str) -> Option<PathBuf> {
        which_in(env::var_os("PATH").as_deref(), name)
    }
    fn folder(&mut self) -> PathBuf {
        if let Some(folder) = &self.folder {
            return folder.clone();
        }
        let home = PathBuf::from(env::var_os("HOME").unwrap_or_default());
        let mut reply = String::new();
        if let Some(tool) = self.which("xdg-user-dir") {
            if let Ok(mut child) = Command::new(tool).arg("PICTURES").stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::null()).spawn() {
                let mut stdout = child.stdout.take();
                if let Ok(Waited::Exited(0)) = wait_child(&mut child, Instant::now() + Duration::from_secs(4), false) {
                    if let Some(stdout) = stdout.as_mut() {
                        let _ = stdout.read_to_string(&mut reply);
                    }
                } else {
                    let _ = child.kill();
                    let _ = child.wait();
                }
            }
        }
        let folder = folder_from(&reply, &home);
        self.folder = Some(folder.clone());
        folder
    }
    fn cancelled(&self) -> bool {
        CANCEL.load(Ordering::SeqCst)
    }
    fn now(&self) -> String {
        local_time()
    }
    fn capture_tool(&mut self, argv: &[String]) -> Outcome<i32> {
        run_capture_tool(argv, CAPTURE_TIMEOUT)
    }
    fn select_region(&mut self, selector: &Path) -> Outcome<Option<Vec<u8>>> {
        run_selector(selector)
    }
    fn hand_off(&mut self, argv: &[String]) -> io::Result<()> {
        hand_off(argv)
    }
    fn copy(&mut self, argv: &[String], stdin: RawFd) -> io::Result<()> {
        run_copy(argv, stdin)
    }
    fn env(&self, name: &str) -> Option<String> {
        env::var(name).ok()
    }
    fn portal_available(&mut self) -> bool {
        portal::screenshot_available(env::var("DBUS_SESSION_BUS_ADDRESS").ok().as_deref())
    }
    fn portal_screenshot(&mut self) -> Outcome<PathBuf> {
        let address = env::var("DBUS_SESSION_BUS_ADDRESS").ok();
        portal::request_screenshot(address.as_deref(), &|| CANCEL.load(Ordering::SeqCst), portal::REQUEST_TIMEOUT)
    }
}

/// `marshmallow-daemon --capture ACTION ...`: one JSON reply on stdout.
/// Must run before any thread exists (`open` forks).
pub fn run(args: &[String]) -> io::Result<u8> {
    install_cancel();
    let (reply, code) = reply(dispatch(&mut Live { folder: None }, args));
    let mut out = io::stdout().lock();
    writeln!(out, "{reply}")?;
    out.flush()?;
    Ok(code)
}

#[path = "capture_portal.rs"]
mod portal;
pub(crate) use portal::{case_patterns, image_patterns, local_uri, request_file, request_image, REQUEST_TIMEOUT as PORTAL_TIMEOUT};

#[cfg(test)]
#[path = "capture_tests.rs"]
mod tests;
