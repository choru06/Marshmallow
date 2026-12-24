// SPDX-License-Identifier: MIT
//! `--capture capture-portal`: one interactive XDG Screenshot request, then a
//! private copy published like any other capture. The same request also lets
//! the user choose one picture (`request_image`).
//!
//! Replaces `companion-shell/portal_capture.py` and the screenshot part of
//! `portal_picker.py`. No service activation, never a retried request; the
//! connection and Request handle belong to this invocation only. The portal
//! owns its result: it is never modified or unlinked.
use super::*;
use futures_util::StreamExt;
use std::collections::HashMap;
use zbus::{
    message::Type,
    proxy::{CacheProperties, MethodFlags},
    zvariant::{OwnedObjectPath, OwnedValue, Value as Variant},
    Connection, MatchRule, MessageStream, Proxy,
};

const PORTAL: &str = "org.freedesktop.portal.Desktop";
const DESKTOP: &str = "/org/freedesktop/portal/desktop";
const SCREENSHOT: &str = "org.freedesktop.portal.Screenshot";
const CHOOSER: &str = "org.freedesktop.portal.FileChooser";
const REQUEST: &str = "org.freedesktop.portal.Request";
const BUS: &str = "org.freedesktop.DBus";
const BUS_PATH: &str = "/org/freedesktop/DBus";
pub(crate) const REQUEST_TIMEOUT: Duration = Duration::from_secs(90);
const CALL_TIMEOUT: Duration = Duration::from_secs(2);
const MAX_SCREENSHOT_BYTES: i64 = 256 * 1024 * 1024;
const UNAVAILABLE: &str = "실행 중인 Screenshot Portal을 확인하세요.";
const FAILED: &str = "Portal 캡처를 완료하지 못했습니다.";

fn failed() -> Fail {
    refuse("capture-failed", FAILED)
}

pub(super) fn unavailable() -> Fail {
    refuse("unavailable", UNAVAILABLE)
}

pub(super) fn capture_portal(tools: &mut dyn Tools) -> Outcome<Value> {
    if !tools.portal_enabled() {
        return Err(refuse("invalid-options", "독립 세션의 Portal 캡처 모드를 먼저 선택하세요."));
    }
    // A known refusal (invalid-image) or cancellation passes through; any other
    // file error is a failed portal capture, as in the Python helper.
    save_screenshot(tools).map_err(|error| if matches!(error, Fail::Io(_)) { failed() } else { error })
}

// ---- the private copy ----------------------------------------------------------

fn save_screenshot(tools: &mut dyn Tools) -> Outcome<Value> {
    if tools.cancelled() {
        return Err(Fail::Cancelled);
    }
    let source = tools.portal_screenshot()?;
    if tools.cancelled() {
        return Err(Fail::Cancelled);
    }
    // As in native file previews, pin the inode before opening its contents.
    let pinned = open_at(libc::AT_FDCWD, &source, libc::O_PATH | libc::O_NOFOLLOW, 0)?;
    let info = fstat(pinned.as_raw_fd())?;
    // SAFETY: getuid has no preconditions.
    let uid = unsafe { libc::getuid() };
    #[allow(clippy::unnecessary_cast)]
    if info.st_mode & libc::S_IFMT != libc::S_IFREG || info.st_uid != uid || info.st_nlink as u64 != 1
        || !(1..=MAX_SCREENSHOT_BYTES).contains(&(info.st_size as i64))
    {
        return Err(failed());
    }
    let reopened = PathBuf::from(format!("/proc/self/fd/{}", pinned.as_raw_fd()));
    let stream = File::from(open_at(libc::AT_FDCWD, &reopened, libc::O_RDONLY | libc::O_NONBLOCK, 0)?);
    let source = Signature::of(&info);
    if Signature::of(&fstat(stream.as_raw_fd())?) != source {
        return Err(failed());
    }
    validate_image(stream.as_raw_fd())?;
    tools.checkpoint(Checkpoint::PortalOpened)?;
    if tools.cancelled() {
        return Err(Fail::Cancelled);
    }
    let destination = tools.folder();
    let mut missing = Vec::new();
    let mut parent = destination.as_path();
    while !parent.exists() {
        missing.push(parent.to_path_buf());
        match parent.parent() {
            Some(next) => parent = next,
            None => break,
        }
    }
    fs::create_dir_all(&destination)?;
    // Pin the destination and stage under a non-PNG name. Readers never see a
    // partially copied screenshot under its final filename.
    let directory = open_directory(&destination)?;
    let (output, stage, target) = create_stage(&*tools, directory.as_raw_fd())?;
    let mut copy = Transfer { tools, stream: &stream, output: &output, directory: &directory, destination: &destination, stage: &stage, source };
    let copied = copy.copy_and_link(&target);
    let removed = remove_stage(directory.as_raw_fd(), &stage, output.as_raw_fd());
    let written = copied?;
    // Published: never delete the complete file on a later failure.
    let checked = (|| -> Outcome<Signature> {
        let linked = Signature::of(&fstat(output.as_raw_fd())?);
        // Linking and unlinking change ctime and the link count only.
        if !removed? || linked.stable() != written.stable() || linked.nlink != 1 {
            return Err(failed());
        }
        Ok(linked)
    })();
    // Persist publication and stage removal together.
    let synced = sync(directory.as_raw_fd()).and_then(|()| {
        missing.iter().try_for_each(|created| sync(open_directory(&parent_of(created))?.as_raw_fd()))
    });
    let linked = checked?;
    synced?;
    check_capture_directory(&destination, directory.as_raw_fd()).map_err(|_| failed())?;
    let current = Signature::of(&stat_at(directory.as_raw_fd(), Path::new(&target), libc::AT_SYMLINK_NOFOLLOW)?);
    if current != linked || Signature::of(&fstat(output.as_raw_fd())?) != linked {
        return Err(failed());
    }
    Ok(result_value(&destination, &target))
}

fn parent_of(path: &Path) -> PathBuf {
    path.parent().map_or_else(|| PathBuf::from("/"), Path::to_path_buf)
}

/// `.marshmallow-<time>-<random>.tmp`, published as `marshmallow-<time>-<random>.png`.
fn create_stage(tools: &dyn Tools, directory: RawFd) -> io::Result<(File, PathBuf, String)> {
    let mut attempts = 0;
    loop {
        let name = format!("marshmallow-{}-{}", tools.now(), random_text(8, b"abcdefghijklmnopqrstuvwxyz0123456789_"));
        let stage = PathBuf::from(format!(".{name}.tmp"));
        let flags = libc::O_RDWR | libc::O_CREAT | libc::O_EXCL | libc::O_NOFOLLOW;
        match open_at(directory, &stage, flags, 0o600) {
            Ok(fd) => return Ok((File::from(fd), stage, format!("{name}.png"))),
            Err(error) if error.kind() == io::ErrorKind::AlreadyExists && attempts < 100 => attempts += 1,
            Err(error) => return Err(error),
        }
    }
}

/// A name check and unlink are not an atomic compare-and-swap. Refuse an
/// observed replacement; never follow a link or hunt for a moved file.
fn remove_stage(directory: RawFd, stage: &Path, fd: RawFd) -> Outcome<bool> {
    let current = match stat_at(directory, stage, libc::AT_SYMLINK_NOFOLLOW) {
        Ok(current) => current,
        Err(error) if error.kind() == io::ErrorKind::NotFound => return Ok(false),
        Err(error) => return Err(error.into()),
    };
    if !same_file(&fstat(fd)?, &current) {
        return Ok(false);
    }
    unlink_at(directory, stage, 0)?;
    Ok(true)
}

struct Transfer<'a> {
    tools: &'a mut dyn Tools,
    stream: &'a File,
    output: &'a File,
    directory: &'a OwnedFd,
    destination: &'a Path,
    stage: &'a Path,
    source: Signature,
}

impl Transfer<'_> {
    /// Copy, verify and link under the public name: `Ok` means published.
    fn copy_and_link(&mut self, target: &str) -> Outcome<Signature> {
        let (output, directory) = (self.output.as_raw_fd(), self.directory.as_raw_fd());
        let mut remaining = self.source.size as u64;
        let mut block = vec![0u8; 1024 * 1024];
        let (mut reader, mut writer) = (self.stream, self.output);
        while remaining > 0 {
            if self.tools.cancelled() {
                return Err(Fail::Cancelled);
            }
            let wanted = remaining.min(block.len() as u64) as usize;
            let count = match reader.read(&mut block[..wanted]) {
                Ok(0) => return Err(failed()),
                Ok(count) => count,
                Err(error) if error.kind() == io::ErrorKind::Interrupted => continue,
                Err(error) => return Err(error.into()),
            };
            writer.write_all(&block[..count])?;
            remaining -= count as u64;
        }
        if Signature::of(&fstat(self.stream.as_raw_fd())?) != self.source {
            return Err(failed());
        }
        let saved = Signature::of(&validate_image(output)?);
        if Signature::of(&fstat(output)?) != saved {
            return Err(failed());
        }
        // SAFETY: fchmod on our own open descriptor.
        check(unsafe { libc::fchmod(output, 0o600) })?;
        let written = Signature::of(&fstat(output)?);
        if written.contents() != saved.contents() || written.size != self.source.size {
            return Err(failed());
        }
        sync(output)?;
        self.tools.checkpoint(Checkpoint::PortalCopied(&self.destination.join(self.stage)))?;
        if self.tools.cancelled() {
            return Err(Fail::Cancelled);
        }
        let current = Signature::of(&stat_at(directory, self.stage, libc::AT_SYMLINK_NOFOLLOW)?);
        if written != current || written != Signature::of(&fstat(output)?) || current.nlink != 1 {
            return Err(failed());
        }
        check_capture_directory(self.destination, directory).map_err(|_| failed())?;
        self.tools.checkpoint(Checkpoint::Publishing(&self.destination.join(target)))?;
        if self.tools.cancelled() {
            return Err(Fail::Cancelled);
        }
        // Publish the verified inode, not a potentially replaced name.
        let source = PathBuf::from(format!("/proc/self/fd/{output}"));
        link_at(libc::AT_FDCWD, &source, directory, Path::new(target), libc::AT_SYMLINK_FOLLOW)?;
        Ok(written)
    }
}

// ---- the request ---------------------------------------------------------------

/// `file:` URI of a single local file, as `portal_picker.selected_uri`.
pub(crate) fn local_uri(uri: &str) -> Option<PathBuf> {
    let control = |c: char| (c as u32) < 32 || c as u32 == 127;
    if !uri.get(..5).is_some_and(|scheme| scheme.eq_ignore_ascii_case("file:")) || uri.contains(['?', '#']) || uri.chars().any(control) {
        return None;
    }
    let rest = &uri[5..];
    let path = match rest.strip_prefix("//") {
        Some(authority) => {
            let end = authority.find('/').unwrap_or(authority.len());
            if !matches!(&authority[..end], "" | "localhost") {
                return None;
            }
            &authority[end..]
        }
        None => rest,
    };
    let bytes = path.as_bytes();
    let mut decoded = Vec::with_capacity(bytes.len());
    let mut at = 0;
    while at < bytes.len() {
        if bytes[at] == b'%' {
            let hex = std::str::from_utf8(bytes.get(at + 1..at + 3)?).ok()?;
            if !hex.bytes().all(|byte| byte.is_ascii_hexdigit()) {
                return None;
            }
            decoded.push(u8::from_str_radix(hex, 16).ok()?);
            at += 3;
        } else {
            decoded.push(bytes[at]);
            at += 1;
        }
    }
    let path = String::from_utf8(decoded).ok()?;
    (!path.is_empty() && path.starts_with('/') && !path.chars().any(control)).then(|| PathBuf::from(path))
}

fn unique_name(name: &str) -> bool {
    let Some((left, right)) = name.strip_prefix(':').and_then(|name| name.split_once('.')) else { return false };
    let digits = |part: &str| !part.is_empty() && part.bytes().all(|byte| byte.is_ascii_digit());
    digits(left) && digits(right)
}

#[derive(Debug)]
enum Stop {
    Unavailable,
    Cancelled,
    Failed,
}

impl From<zbus::Error> for Stop {
    fn from(_: zbus::Error) -> Self {
        Self::Failed
    }
}

async fn timed<T>(limit: Duration, future: impl std::future::Future<Output = zbus::Result<T>>) -> zbus::Result<T> {
    tokio::time::timeout(limit, future).await.unwrap_or_else(|_| Err(zbus::Error::Failure("D-Bus call timed out".into())))
}

async fn proxy<'a>(conn: &Connection, name: &'a str, path: &'a str, interface: &'a str) -> zbus::Result<Proxy<'a>> {
    zbus::proxy::Builder::<Proxy>::new(conn).destination(name)?.path(path)?.interface(interface)?
        .cache_properties(CacheProperties::No).build().await
}

async fn call<B, R>(conn: &Connection, name: &str, path: &str, interface: &str, method: &str, body: &B, limit: Duration) -> zbus::Result<R>
where
    B: serde::Serialize + zbus::zvariant::DynamicType,
    R: for<'d> zbus::zvariant::DynamicDeserialize<'d>,
{
    let proxy = proxy(conn, name, path, interface).await?;
    timed(limit, proxy.call_with_flags::<_, B, R>(method, MethodFlags::NoAutoStart.into(), body)).await?
        .ok_or_else(|| zbus::Error::Failure("no reply".into()))
}

async fn portal_owner(conn: &Connection) -> zbus::Result<String> {
    call(conn, BUS, BUS_PATH, BUS, "GetNameOwner", &(PORTAL,), CALL_TIMEOUT).await
}

fn integer(value: &Variant<'_>) -> Option<i64> {
    match value {
        Variant::U8(value) => Some((*value).into()),
        Variant::I16(value) => Some((*value).into()),
        Variant::U16(value) => Some((*value).into()),
        Variant::I32(value) => Some((*value).into()),
        Variant::U32(value) => Some((*value).into()),
        Variant::I64(value) => Some(*value),
        Variant::U64(value) => i64::try_from(*value).ok(),
        _ => None,
    }
}

/// What the user is asked for.
#[derive(Clone, Copy)]
enum Ask<'a> {
    Screenshot,
    /// One picture: the window title, and whether SVG is a picture too.
    Image(&'a str, bool),
    /// One file: the window title, the filter's label and its globs.
    File(&'a str, &'a str, &'a [String]),
}

impl Ask<'_> {
    fn interface(self) -> &'static str {
        if matches!(self, Self::Screenshot) { SCREENSHOT } else { CHOOSER }
    }
    fn version(self) -> i64 {
        // Screenshot 2 added the interactive option; never fall back to a silent capture.
        if matches!(self, Self::Screenshot) { 2 } else { 1 }
    }
}

/// Literal upper and lower case globs: both portals and Zenity match case.
pub(crate) fn image_patterns(svg: bool) -> Vec<String> {
    let names: Vec<&str> = ["png", "jpg", "jpeg", "webp", "bmp", "gif", "svg"].into_iter().filter(|name| svg || *name != "svg").collect();
    case_patterns(&names)
}

/// `*.ext` in every mix of upper and lower case, for each extension.
pub(crate) fn case_patterns(extensions: &[&str]) -> Vec<String> {
    extensions.iter().copied().flat_map(|name| {
        (0..1u32 << name.len()).map(move |upper| {
            let cased = name.chars().enumerate().map(|(at, c)| if upper >> at & 1 == 1 { c.to_ascii_uppercase() } else { c });
            format!("*.{}", cased.collect::<String>())
        })
    }).collect()
}

/// Pin the running owner, not the well-known name that may be reassigned.
/// Probe the interface before asking the user for anything.
async fn probe(conn: &Connection, ask: Ask<'_>) -> Result<(String, String), Stop> {
    let owner = portal_owner(conn).await.map_err(|_| Stop::Unavailable)?;
    let sender = conn.unique_name().map(|name| name.to_string()).unwrap_or_default();
    if !unique_name(&owner) || !unique_name(&sender) {
        return Err(Stop::Unavailable);
    }
    let version: OwnedValue = call(conn, &owner, DESKTOP, "org.freedesktop.DBus.Properties", "Get", &(ask.interface(), "version"), CALL_TIMEOUT)
        .await.map_err(|_| Stop::Unavailable)?;
    if integer(&version).map_or(true, |version| version < ask.version()) {
        return Err(Stop::Unavailable);
    }
    Ok((owner, sender))
}

type Response = (u32, HashMap<String, OwnedValue>);

fn parse(ask: Ask<'_>, response: &Response) -> Result<PathBuf, Stop> {
    match response.0 {
        0 => {}
        1 => return Err(Stop::Cancelled),
        _ => return Err(Stop::Failed),
    }
    let text = |value: &Variant<'_>| match value {
        Variant::Str(uri) => Some(uri.as_str().to_owned()),
        _ => None,
    };
    let uri = match ask {
        Ask::Screenshot => response.1.get("uri").and_then(|value| text(value)),
        Ask::Image(..) | Ask::File(..) => response.1.get("uris").and_then(|value| match &**value {
            Variant::Array(uris) if uris.len() == 1 => text(uris.first()?),
            _ => None,
        }),
    };
    uri.as_deref().and_then(local_uri).ok_or(Stop::Failed)
}

struct Request<'a> {
    ask: Ask<'a>,
    conn: &'a Connection,
    owner: &'a str,
    path: &'a str,
    cancelled: &'a dyn Fn() -> bool,
    deadline: Duration,
}

impl Request<'_> {
    fn expired(&self) -> bool {
        crate::auto_lock::boottime() >= self.deadline
    }

    /// Submit once and wait for one valid `Response` from the pinned owner.
    async fn run(&self, token: &str, owners: &mut MessageStream, responses: &mut MessageStream, valid: &mut bool) -> Result<PathBuf, Stop> {
        let mut options = HashMap::from([("handle_token", Variant::from(token))]);
        let interface = self.ask.interface();
        let handle: OwnedObjectPath = match self.ask {
            Ask::Screenshot => {
                options.insert("interactive", Variant::from(true));
                call(self.conn, self.owner, DESKTOP, interface, "Screenshot", &("", options), CALL_TIMEOUT).await?
            }
            Ask::Image(title, svg) => {
                let globs: Vec<(u32, String)> = image_patterns(svg).into_iter().map(|glob| (0, glob)).collect();
                options.extend([("multiple", Variant::from(false)), ("modal", Variant::from(false)), ("filters", Variant::from(vec![("Images", globs)]))]);
                call(self.conn, self.owner, DESKTOP, interface, "OpenFile", &("", title, options), CALL_TIMEOUT * 2).await?
            }
            Ask::File(title, label, patterns) => {
                let globs: Vec<(u32, String)> = patterns.iter().map(|glob| (0, glob.clone())).collect();
                options.extend([("multiple", Variant::from(false)), ("modal", Variant::from(false)), ("filters", Variant::from(vec![(label, globs)]))]);
                call(self.conn, self.owner, DESKTOP, interface, "OpenFile", &("", title, options), CALL_TIMEOUT * 2).await?
            }
        };
        if (self.cancelled)() {
            return Err(Stop::Cancelled);
        }
        if handle.as_str() != self.path {
            return Err(Stop::Failed);
        }
        let mut response = None;
        let mut tick = tokio::time::interval(Duration::from_millis(100));
        // GLib and tokio relative timers exclude suspend; recheck a boottime
        // deadline even when nothing is delivered after resume.
        while response.is_none() && !self.expired() && !(self.cancelled)() {
            tokio::select! {
                biased;
                change = owners.next() => {
                    let lost = match change {
                        Some(Ok(message)) => match message.body().deserialize::<(String, String, String)>() {
                            Ok((service, old, new)) => service == PORTAL && old == self.owner && new != self.owner,
                            Err(_) => true,
                        },
                        _ => true,
                    };
                    if lost {
                        return Err(Stop::Failed);
                    }
                }
                message = responses.next() => {
                    let Some(Ok(message)) = message else { return Err(Stop::Failed) };
                    let from_owner = message.header().sender().is_some_and(|sender| sender.as_str() == self.owner);
                    // Reject an invalid terminal signal; a later one cannot turn
                    // this request into a success.
                    let parsed = message.body().deserialize::<Response>().ok().filter(|(code, _)| *code <= 2);
                    match parsed {
                        Some(parsed) if from_owner => response = Some(parsed),
                        _ => return Err(Stop::Failed),
                    }
                }
                _ = tick.tick() => {}
            }
        }
        if (self.cancelled)() {
            return Err(Stop::Cancelled);
        }
        let response = response.filter(|_| !self.expired()).ok_or(Stop::Failed)?;
        *valid = true;
        // A response and a name change can be queued together. Do not return
        // a selection from an owner that has already been replaced.
        while let Some(Some(change)) = futures_util::FutureExt::now_or_never(owners.next()) {
            let Ok(message) = change else { return Err(Stop::Failed) };
            match message.body().deserialize::<(String, String, String)>() {
                Ok((service, old, new)) if !(service == PORTAL && old == self.owner && new != self.owner) => {}
                _ => return Err(Stop::Failed),
            }
        }
        if portal_owner(self.conn).await? != self.owner {
            return Err(Stop::Failed);
        }
        if (self.cancelled)() {
            return Err(Stop::Cancelled);
        }
        if self.expired() {
            return Err(Stop::Failed);
        }
        parse(self.ask, &response)
    }
}

async fn submit(address: &str, ask: Ask<'_>, cancelled: &dyn Fn() -> bool, timeout: Duration) -> Result<PathBuf, Stop> {
    let builder = zbus::connection::Builder::address(address).map_err(|_| Stop::Unavailable)?;
    let conn = timed(CALL_TIMEOUT, builder.build()).await.map_err(|_| Stop::Unavailable)?;
    let (owner, sender) = probe(&conn, ask).await?;
    if cancelled() {
        return Err(Stop::Cancelled);
    }
    let token = format!("mm_{}", random_text(32, b"0123456789abcdef"));
    let path = format!("{DESKTOP}/request/{}/{token}", sender[1..].replace('.', "_"));
    let rule = MatchRule::builder().msg_type(Type::Signal).sender(owner.as_str())?.path(path.as_str())?
        .interface(REQUEST)?.member("Response")?.build();
    let mut responses = MessageStream::for_match_rule(rule, &conn, Some(8)).await?;
    // Watch the well-known name before submitting, then recheck it so a
    // replacement during discovery cannot go unnoticed.
    let rule = MatchRule::builder().msg_type(Type::Signal).sender(BUS)?.path(BUS_PATH)?.interface(BUS)?
        .member("NameOwnerChanged")?.arg(0, PORTAL)?.build();
    let mut owners = MessageStream::for_match_rule(rule, &conn, Some(16)).await?;
    if portal_owner(&conn).await? != owner {
        return Err(Stop::Failed);
    }
    if cancelled() {
        return Err(Stop::Cancelled);
    }
    let deadline = crate::auto_lock::boottime() + timeout;
    let request = Request { ask, conn: &conn, owner: &owner, path: &path, cancelled, deadline };
    let mut valid = false;
    let result = request.run(&token, &mut owners, &mut responses, &mut valid).await;
    if !valid {
        // A request may already be displayed even if the call failed.
        let _: zbus::Result<()> = call(&conn, &owner, &path, REQUEST, "Close", &(), Duration::from_secs(1)).await;
    }
    result
}

/// Without starting a portal or asking the user: a running owner offers
/// Screenshot version 2 or later on `address`.
pub(crate) fn screenshot_available(address: Option<&str>) -> bool {
    let Some(address) = address.filter(|address| !address.is_empty()) else { return false };
    let Ok(runtime) = tokio::runtime::Builder::new_current_thread().enable_all().build() else { return false };
    runtime.block_on(async {
        let Ok(builder) = zbus::connection::Builder::address(address) else { return false };
        let Ok(conn) = timed(CALL_TIMEOUT, builder.build()).await else { return false };
        probe(&conn, Ask::Screenshot).await.is_ok()
    })
}

/// One interactive screenshot through the portal on `address`: the result path.
pub(crate) fn request_screenshot(address: Option<&str>, cancelled: &dyn Fn() -> bool, timeout: Duration) -> Outcome<PathBuf> {
    request(address, Ask::Screenshot, cancelled, timeout)
}

/// Let the user choose one picture through the portal on `address`.
pub(crate) fn request_image(address: Option<&str>, title: &str, svg: bool, timeout: Duration) -> Outcome<PathBuf> {
    request(address, Ask::Image(title, svg), &|| false, timeout)
}

/// Let the user choose one local file matching `patterns` through the portal on `address`.
pub(crate) fn request_file(address: Option<&str>, title: &str, label: &str, patterns: &[String], timeout: Duration) -> Outcome<PathBuf> {
    request(address, Ask::File(title, label, patterns), &|| false, timeout)
}

fn request(address: Option<&str>, ask: Ask<'_>, cancelled: &dyn Fn() -> bool, timeout: Duration) -> Outcome<PathBuf> {
    let address = address.filter(|address| !address.is_empty()).ok_or_else(unavailable)?;
    let runtime = tokio::runtime::Builder::new_current_thread().enable_all().build().map_err(|_| unavailable())?;
    match runtime.block_on(submit(address, ask, cancelled, timeout)) {
        Ok(path) => Ok(path),
        Err(Stop::Unavailable) => Err(unavailable()),
        Err(Stop::Cancelled) => Err(Fail::Cancelled),
        Err(Stop::Failed) => Err(failed()),
    }
}

#[cfg(test)]
#[path = "capture_portal_tests.rs"]
mod tests;
