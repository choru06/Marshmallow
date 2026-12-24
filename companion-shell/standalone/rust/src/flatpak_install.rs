// SPDX-License-Identifier: MIT
//! Installing and removing Flatpak apps:
//! `--helper flatpak-install-plan REF|APP_ID [--remote NAME] [--user|--system]` (read only),
//! `--helper flatpak-install REF --remote NAME [--user|--system] --confirm` and
//! `--helper flatpak-remove APP_ID [--user|--system] [--delete-data] --confirm`.
//! Only remotes that are already configured are used: never a URL, a
//! `.flatpakref` file or a new remote. A system installation is changed by
//! flatpak's own system helper, which asks polkit; nothing here goes around it.
//! Runtimes are never removed, and an app's data stays unless asked otherwise.
use super::{app_id, approx_bytes, installation, label, parse_permissions, parse_remotes, remote_name, table, Remote, BAD_APP,
            BAD_OPTION, FAILED, INFO_LIMIT, LIST_LIMIT, MAX_APPS, MAX_OUTPUT, MISSING, REMOTES_LIMIT, REMOTE_COLUMNS, SAFE_INTEGER,
            SCHEMA, TIMEOUT};
use super::super::shell_helpers::{home, refusal, runtime_lock, which, Refusal, Reply};
use crate::capture::{stop_child, wait_child, Waited};
use serde_json::{json, Value};
use std::{fs, io::{self, Read}, os::unix::process::CommandExt, path::{Path, PathBuf}, process::{Command, Stdio},
          sync::{atomic::{AtomicBool, Ordering}, mpsc}, thread, time::{Duration, Instant}};

/// Each `remote-info` may download the remote's summary.
const REMOTE_INFO_LIMIT: Duration = Duration::from_secs(20);
/// An install or removal, downloads included.
const CHANGE_LIMIT: Duration = Duration::from_secs(60 * 60);
/// The end of flatpak's error output is kept to tell failures apart.
const MAX_ERROR: usize = 16 << 10;
const MAX_DATA_ENTRIES: usize = 200_000;
const LOCK: &str = "marshmallow-flatpak.lock";
const LIST_COLUMNS: &str = "--columns=application,ref,installation,runtime";

const BAD_REF: Refusal = refusal("flatpak-ref-invalid", "앱 ref가 올바르지 않습니다.");
const NO_CONFIRM: Refusal = refusal("flatpak-confirm", "앱 설치와 제거는 확인한 요청에서만 실행합니다.");
const BUSY: Refusal = refusal("flatpak-busy", "다른 앱 설치나 제거가 진행 중입니다. 끝난 뒤 다시 시도하세요.");
const NO_REMOTE: Refusal = refusal("flatpak-no-remote", "이 설치 위치에 등록된 원격 저장소가 아닙니다. 등록된 원격 저장소를 고르세요.");
const REMOTE_DISABLED: Refusal = refusal("flatpak-remote-disabled", "꺼져 있는 원격 저장소입니다. 다른 원격 저장소를 고르세요.");
const CHOOSE: Refusal = refusal("flatpak-source-ambiguous", "원격 저장소와 설치 위치(사용자·시스템)를 하나로 골라 주세요.");
const NOT_FOUND: Refusal = refusal("flatpak-not-found", "원격 저장소에서 이 앱을 찾지 못했습니다.");
const NETWORK: Refusal = refusal("flatpak-network", "원격 저장소에 연결하지 못했습니다. 네트워크를 확인하고 다시 시도하세요.");
const NO_SPACE: Refusal = refusal("flatpak-no-space", "저장 공간이 부족합니다. 공간을 확보한 뒤 다시 시도하세요.");
const AUTH_DENIED: Refusal = refusal("flatpak-auth-denied", "관리자 인증이 거부되었거나 취소되었습니다.");
const CANCELLED: Refusal = refusal("flatpak-cancelled", "작업을 취소했습니다. 현재 설치 상태를 확인하세요.");
const ALREADY: Refusal = refusal("flatpak-already-installed", "이미 설치된 앱입니다.");
const NOT_INSTALLED: Refusal = refusal("flatpak-not-installed", "이 설치 위치에 설치되어 있지 않은 앱입니다.");
const PLACE_REQUIRED: Refusal = refusal("flatpak-installation-required", "사용자와 시스템에 모두 설치되어 있습니다. 설치 위치를 고르세요.");
const DATA_IN_USE: Refusal = refusal("flatpak-data-in-use", "다른 설치 위치에 같은 앱이 남아 있어 앱 데이터를 지우지 않습니다.");
const UNCONFIRMED: Refusal = refusal("flatpak-unconfirmed", "작업 결과를 확인하지 못했습니다. 새로 고침하세요.");
const CHANGE_FAILED: Refusal = refusal("flatpak-failed", "Flatpak 작업에 실패했습니다. 잠시 후 다시 시도하세요.");

pub(super) fn dispatch(args: &[&str]) -> Option<Reply<Value>> {
    Some(match args {
        ["flatpak-install-plan", target, rest @ ..] => plan_request(target, rest).and_then(|request| plan(&mut Live, &request)),
        ["flatpak-install", target, rest @ ..] =>
            install_request(target, rest).and_then(|request| changing(|| install(&mut Live, &request))),
        ["flatpak-remove", app, rest @ ..] => remove_request(app, rest).and_then(|request| {
            let data = home().map(|home| home.join(".var/app"));
            changing(|| remove(&mut Live, &request, data.as_deref()))
        }),
        _ => return None,
    })
}

/// One change at a time, and from here on a termination signal stops flatpak
/// instead of this helper, so the outcome is still reported.
fn changing(work: impl FnOnce() -> Reply<Value>) -> Reply<Value> {
    let _lock = runtime_lock(LOCK).ok_or(BUSY)?;
    catch_cancel();
    work()
}

// ---- requests ------------------------------------------------------------------

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Place { User, System }

impl Place {
    fn flag(self) -> &'static str { match self { Self::User => "--user", Self::System => "--system" } }
    fn name(self) -> &'static str { match self { Self::User => "user", Self::System => "system" } }
}

/// `KIND/ID/ARCH/BRANCH`, each part as flatpak allows it.
#[derive(Clone, Debug, PartialEq, Eq)]
struct Ref { kind: &'static str, id: String, arch: String, branch: String }

impl Ref {
    fn text(&self) -> String { format!("{}/{}/{}/{}", self.kind, self.id, self.arch, self.branch) }
}

fn parse_ref(text: &str) -> Option<Ref> {
    let mut parts = text.split('/');
    let kind = match parts.next()? { "app" => "app", "runtime" => "runtime", _ => return None };
    let (id, arch, branch) = (parts.next()?, parts.next()?, parts.next()?);
    let arch_ok = (1..=32).contains(&arch.len()) && arch.bytes().all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'_');
    let branch_ok = (1..=128).contains(&branch.len()) && !branch.starts_with(['-', '.'])
        && branch.bytes().all(|b| b.is_ascii_alphanumeric() || b"._-".contains(&b));
    (parts.next().is_none() && app_id(id) && arch_ok && branch_ok)
        .then(|| Ref { kind, id: id.to_string(), arch: arch.to_string(), branch: branch.to_string() })
}

#[derive(Debug, Default, PartialEq, Eq)]
struct Options<'a> { remote: Option<&'a str>, place: Option<Place>, delete_data: bool, confirm: bool }

/// Only the allowed options, each at most once. None for anything else.
fn options<'a>(words: &[&'a str], allowed: &[&str]) -> Option<Options<'a>> {
    let (mut found, mut seen, mut words) = (Options::default(), Vec::new(), words.iter().copied());
    while let Some(word) = words.next() {
        if !allowed.contains(&word) || seen.contains(&word) { return None; }
        seen.push(word);
        match word {
            "--remote" => found.remote = Some(words.next()?),
            "--user" | "--system" if found.place.is_some() => return None,
            "--user" => found.place = Some(Place::User),
            "--system" => found.place = Some(Place::System),
            "--delete-data" => found.delete_data = true,
            "--confirm" => found.confirm = true,
            _ => return None,
        }
    }
    Some(found)
}

#[derive(Debug, PartialEq, Eq)]
struct PlanRequest<'a> { target: &'a str, exact: Option<Ref>, remote: Option<&'a str>, place: Option<Place> }

/// An app's full ref, or its ID for the remote's default branch.
fn plan_request<'a>(target: &'a str, words: &[&'a str]) -> Reply<PlanRequest<'a>> {
    let exact = parse_ref(target);
    if !(exact.as_ref().is_some_and(|found| found.kind == "app") || (exact.is_none() && app_id(target))) { return Err(BAD_REF); }
    let found = options(words, &["--remote", "--user", "--system"]).ok_or(BAD_OPTION)?;
    if found.remote.is_some_and(|name| !remote_name(name)) { return Err(BAD_OPTION); }
    Ok(PlanRequest { target, exact, remote: found.remote, place: found.place })
}

#[derive(Debug, PartialEq, Eq)]
struct InstallRequest<'a> { reference: Ref, remote: &'a str, place: Option<Place> }

/// Exactly what a plan resolved: a full app ref and its remote.
fn install_request<'a>(target: &str, words: &[&'a str]) -> Reply<InstallRequest<'a>> {
    let reference = parse_ref(target).filter(|found| found.kind == "app").ok_or(BAD_REF)?;
    let found = options(words, &["--remote", "--user", "--system", "--confirm"]).ok_or(BAD_OPTION)?;
    let remote = found.remote.filter(|name| remote_name(name)).ok_or(BAD_OPTION)?;
    if !found.confirm { return Err(NO_CONFIRM); }
    Ok(InstallRequest { reference, remote, place: found.place })
}

#[derive(Debug, PartialEq, Eq)]
struct RemoveRequest<'a> { app: &'a str, place: Option<Place>, delete_data: bool }

fn remove_request<'a>(app: &'a str, words: &[&str]) -> Reply<RemoveRequest<'a>> {
    if !app_id(app) { return Err(BAD_APP); }
    let found = options(words, &["--user", "--system", "--delete-data", "--confirm"]).ok_or(BAD_OPTION)?;
    if !found.confirm { return Err(NO_CONFIRM); }
    Ok(RemoveRequest { app, place: found.place, delete_data: found.delete_data })
}

// ---- running flatpak -----------------------------------------------------------

/// How one flatpak run ended.
#[derive(Debug)]
enum Ran { Exited { code: i32, out: Vec<u8>, err: String }, Missing, Timeout, Cancelled, Failed }

trait Flatpak {
    /// Run flatpak with a fixed argv. A `change` does not read stdout and is
    /// stopped by SIGTERM, SIGINT or SIGHUP once `catch_cancel` has run.
    fn run(&mut self, args: &[&str], limit: Duration, change: bool) -> Ran;
}

static CANCELLED_BY_SIGNAL: AtomicBool = AtomicBool::new(false);

extern "C" fn on_cancel(_: libc::c_int) {
    CANCELLED_BY_SIGNAL.store(true, Ordering::SeqCst);
}

/// SIGTERM, SIGINT and SIGHUP only set a flag from here on.
fn catch_cancel() {
    for signal in [libc::SIGTERM, libc::SIGINT, libc::SIGHUP] {
        // SAFETY: zeroed sigaction is valid; the handler only stores an atomic.
        unsafe {
            let mut action: libc::sigaction = std::mem::zeroed();
            action.sa_sigaction = on_cancel as extern "C" fn(libc::c_int) as libc::sighandler_t;
            libc::sigemptyset(&mut action.sa_mask);
            libc::sigaction(signal, &action, std::ptr::null_mut());
        }
    }
}

/// Read a pipe to its end on its own thread: the first MAX_OUTPUT bytes of
/// stdout (more is an overflow) or the last MAX_ERROR bytes of stderr.
fn drain(mut pipe: impl Read + Send + 'static, stderr: bool, sender: mpsc::Sender<(bool, Vec<u8>, bool)>) {
    let max = if stderr { MAX_ERROR } else { MAX_OUTPUT };
    thread::spawn(move || {
        let (mut kept, mut chunk, mut over) = (Vec::new(), [0_u8; 8192], false);
        loop {
            match pipe.read(&mut chunk) {
                Ok(0) => break,
                Ok(count) => {
                    kept.extend_from_slice(&chunk[..count]);
                    if kept.len() > max {
                        over = true;
                        if stderr { kept = kept.split_off(kept.len() - max); } else { kept.truncate(max); }
                    }
                }
                Err(error) if error.kind() == io::ErrorKind::Interrupted => (),
                Err(_) => break,
            }
        }
        let _ = sender.send((stderr, kept, over));
    });
}

struct Live;

impl Flatpak for Live {
    fn run(&mut self, args: &[&str], limit: Duration, change: bool) -> Ran {
        if change && CANCELLED_BY_SIGNAL.load(Ordering::SeqCst) { return Ran::Cancelled; }
        let Some(path) = which("flatpak") else { return Ran::Missing };
        let mut command = Command::new(path);
        // Untranslated messages, UTF-8 names and never the fancy table.
        command.args(args).stdin(Stdio::null()).stdout(if change { Stdio::null() } else { Stdio::piped() }).stderr(Stdio::piped())
            .env("LC_ALL", "C.UTF-8").env("FLATPAK_FANCY_OUTPUT", "0").process_group(0);
        // SAFETY: prctl is async-signal-safe; flatpak ends with this helper.
        unsafe {
            command.pre_exec(|| {
                libc::prctl(libc::PR_SET_PDEATHSIG, libc::SIGTERM as libc::c_ulong);
                Ok(())
            });
        }
        let Ok(mut child) = command.spawn() else { return Ran::Failed };
        let (sender, receiver) = mpsc::channel();
        if let Some(pipe) = child.stdout.take() { drain(pipe, false, sender.clone()); }
        if let Some(pipe) = child.stderr.take() { drain(pipe, true, sender.clone()); }
        drop(sender);
        let deadline = Instant::now() + limit;
        let ended = loop {
            if change && CANCELLED_BY_SIGNAL.load(Ordering::SeqCst) { break Err(Ran::Cancelled); }
            let now = Instant::now();
            if now >= deadline { break Err(Ran::Timeout); }
            match wait_child(&mut child, now + deadline.saturating_duration_since(now).min(Duration::from_millis(250)), false) {
                Ok(Waited::Exited(code)) => break Ok(code),
                Ok(_) => (),
                Err(_) => break Err(Ran::Failed),
            }
        };
        let code = match ended {
            Ok(code) => code,
            Err(ran) => {
                // flatpak leads its own process group: stop all of it.
                stop_child(&mut child);
                return ran;
            }
        };
        // A process flatpak started may keep a pipe open: never wait long.
        let (mut out, mut err, mut over) = (Vec::new(), Vec::new(), false);
        let until = Instant::now() + Duration::from_secs(2);
        while let Ok((stderr, bytes, overflowed)) = receiver.recv_timeout(until.saturating_duration_since(Instant::now())) {
            if stderr { err = bytes; } else { (out, over) = (bytes, overflowed); }
        }
        if over { return Ran::Failed; }
        Ran::Exited { code, out, err: String::from_utf8_lossy(&err).into_owned() }
    }
}

fn contains_any(text: &str, needles: &[&str]) -> bool { needles.iter().any(|needle| text.contains(needle)) }

/// What flatpak's untranslated error text says went wrong, if it says.
fn cause(text: &str) -> Option<Refusal> {
    let text = text.to_lowercase();
    Some(if contains_any(&text, &["no space left", "not enough disk space", "not enough space"]) {
        NO_SPACE
    } else if contains_any(&text, &["not allowed for user", "not authorized", "accessdenied", "authentication is required"]) {
        AUTH_DENIED
    } else if contains_any(&text, &["could not resolve", "couldn't resolve", "temporary failure in name resolution", "timeout was reached",
                                    "could not connect", "couldn't connect", "failed to connect", "network is unreachable",
                                    "connection refused"]) {
        NETWORK
    } else if text.contains("already installed") {
        ALREADY
    } else if text.contains("not installed") {
        NOT_INSTALLED
    } else if contains_any(&text, &["nothing matches", "no remote refs found", "no such ref", "can't find ref", "unable to find"]) {
        NOT_FOUND
    } else if text.contains("remote") && contains_any(&text, &["not found", "no remote"]) {
        NO_REMOTE
    } else {
        return None;
    })
}

/// Why a run did not succeed, in the reply's terms.
fn failure(ran: Ran, otherwise: Refusal) -> Refusal {
    match ran {
        Ran::Exited { code: 0, .. } => UNCONFIRMED,
        Ran::Exited { err, .. } => cause(&err).unwrap_or(otherwise),
        Ran::Missing => MISSING,
        Ran::Timeout => TIMEOUT,
        Ran::Cancelled => CANCELLED,
        Ran::Failed => otherwise,
    }
}

/// A read that must succeed: its output as text.
fn read(flatpak: &mut dyn Flatpak, args: &[&str], limit: Duration) -> Reply<String> {
    match flatpak.run(args, limit, false) {
        Ran::Exited { code: 0, out, .. } => Ok(String::from_utf8_lossy(&out).into_owned()),
        other => Err(failure(other, FAILED)),
    }
}

/// Whether a ref is installed; with no installation, in any of them.
/// None when flatpak could not tell.
fn is_installed(flatpak: &mut dyn Flatpak, place: Option<Place>, reference: &str) -> Option<bool> {
    let args: Vec<&str> = ["info"].into_iter().chain(place.map(Place::flag)).chain(["--show-ref", reference]).collect();
    match flatpak.run(&args, INFO_LIMIT, false) {
        Ran::Exited { code: 0, .. } => Some(true),
        Ran::Exited { err, .. } => match cause(&err) {
            Some(found) if found.code != NOT_INSTALLED.code => None,
            _ => Some(false),
        },
        _ => None,
    }
}

/// `--noninteractive` also forbids flatpak's system helper from asking
/// polkit, so a system change only answers yes and leaves authentication to
/// the session's polkit agent. Standard input stays closed.
fn unattended(place: Place) -> &'static [&'static str] {
    match place { Place::User => &["--noninteractive", "-y"], Place::System => &["-y"] }
}

// ---- remotes -------------------------------------------------------------------

/// The remotes configured in each installation asked about.
fn remotes(flatpak: &mut dyn Flatpak, place: Option<Place>) -> Reply<Vec<(Place, Remote)>> {
    let (mut found, mut error) = (Vec::new(), None);
    for each in [Place::User, Place::System] {
        if place.is_some_and(|place| place != each) { continue; }
        match read(flatpak, &["remotes", each.flag(), "--show-disabled", REMOTE_COLUMNS], REMOTES_LIMIT) {
            Ok(text) => found.extend(parse_remotes(&text).rows.into_iter().map(|remote| (each, remote))),
            Err(refused) => error = Some(refused),
        }
    }
    match error {
        Some(refused) if found.is_empty() => Err(refused),
        _ => Ok(found),
    }
}

/// The configured remote to use: the one named, or the only enabled one.
/// More than one fits when the same name is in both installations.
fn choose<'a>(found: &'a [(Place, Remote)], name: Option<&str>, place: Option<Place>) -> Reply<&'a (Place, Remote)> {
    let matching: Vec<&(Place, Remote)> = found.iter()
        .filter(|(each, remote)| (place.is_none() || place == Some(*each)) && name.map_or(!remote.disabled, |name| remote.name == name))
        .collect();
    match matching[..] {
        [] => Err(NO_REMOTE),
        [only] if only.1.disabled => Err(REMOTE_DISABLED),
        [only] => Ok(only),
        _ => Err(Refusal {
            value: Some(json!({"candidates": matching.iter().map(|(each, remote)| json!({"remote": remote.name, "installation": each.name()}))
                .collect::<Vec<_>>()})),
            ..CHOOSE
        }),
    }
}

// ---- install plan --------------------------------------------------------------

#[derive(Clone, Debug, Default, PartialEq, Eq)]
struct RemoteInfo { reference: Option<Ref>, version: Option<String>, download: Option<u64>, installed: Option<u64>, runtime: Option<Ref> }

/// `flatpak remote-info REMOTE REF` without `--show-*`: aligned `Key: value`
/// lines. An AppStream name and summary before the `ID:` line is ignored, and
/// only the first value of each key counts (`--log` repeats commit keys).
fn parse_remote_info(text: &str) -> RemoteInfo {
    let (mut info, mut started, mut seen) = (RemoteInfo::default(), false, Vec::new());
    for line in text.lines() {
        let Some((key, value)) = line.split_once(':') else { continue };
        let (key, value) = (key.trim(), value.trim());
        started |= key == "ID";
        if !started || seen.contains(&key) { continue; }
        seen.push(key);
        match key {
            "Ref" => info.reference = parse_ref(value),
            "Version" => info.version = label(value, 128),
            "Download" | "Download size" => info.download = approx_bytes(value),
            "Installed" | "Installed size" => info.installed = approx_bytes(value),
            "Runtime" => info.runtime = parse_ref(&format!("runtime/{value}")),
            _ => (),
        }
    }
    info
}

/// The `runtime` key of the `[Application]` group of an app's metadata.
fn metadata_runtime(text: &str) -> Option<Ref> {
    let mut group = false;
    for line in text.lines().map(str::trim) {
        if line.starts_with('[') { group = line == "[Application]"; continue; }
        if let Some((key, value)) = line.split_once('=').filter(|_| group) {
            if key.trim() == "runtime" { return parse_ref(&format!("runtime/{}", value.trim())); }
        }
    }
    None
}

/// The runtime an app needs: whether this installation can already use it,
/// and if not its sizes in the app's remote, when that remote has it.
#[derive(Debug, PartialEq, Eq)]
struct Needed { reference: Ref, installed: Option<bool>, info: Option<RemoteInfo> }

impl Needed {
    fn value(&self) -> Value {
        let info = self.info.as_ref();
        json!({"ref": self.reference.text(), "installed": self.installed,
               "downloadBytes": info.and_then(|info| info.download), "installedBytes": info.and_then(|info| info.installed)})
    }
}

/// A user installation also uses the system installation's runtimes.
fn needed(flatpak: &mut dyn Flatpak, place: Place, remote: &str, reference: Ref) -> Needed {
    let full = reference.text();
    let installed = is_installed(flatpak, (place == Place::System).then_some(Place::System), &full);
    let info = match installed {
        Some(true) => None,
        _ => match flatpak.run(&["remote-info", place.flag(), remote, full.as_str()], REMOTE_INFO_LIMIT, false) {
            Ran::Exited { code: 0, out, .. } => Some(parse_remote_info(&String::from_utf8_lossy(&out)))
                .filter(|info| info.reference.as_ref() == Some(&reference)),
            _ => None,
        },
    };
    Needed { reference, installed, info }
}

/// The app and, if it is needed, its runtime. `partial` counts the app alone.
/// Locale, GL and other extensions flatpak adds are never counted.
fn sizes(app: &RemoteInfo, runtime: Option<&Needed>) -> Value {
    let extra = match runtime {
        None | Some(Needed { installed: Some(true), .. }) => Some((0, 0)),
        Some(Needed { installed: Some(false), info: Some(info), .. }) => info.download.zip(info.installed),
        Some(_) => None,
    };
    let total = |bytes: u64, more: u64| bytes.saturating_add(more).min(SAFE_INTEGER);
    let (state, download, installed) = match (app.download, app.installed, extra) {
        (Some(download), Some(installed), Some((more_download, more_installed))) =>
            ("ok", Some(total(download, more_download)), Some(total(installed, more_installed))),
        (Some(download), Some(installed), None) => ("partial", Some(download), Some(installed)),
        _ => ("unknown", None, None),
    };
    json!({"state": state, "downloadBytes": download, "installedBytes": installed, "extensionsCounted": false})
}

fn plan(flatpak: &mut dyn Flatpak, request: &PlanRequest) -> Reply<Value> {
    let found = remotes(flatpak, request.place)?;
    let (place, remote) = choose(&found, request.remote, request.place)?;
    let place = *place;
    let text = read(flatpak, &["remote-info", place.flag(), remote.name.as_str(), request.target], REMOTE_INFO_LIMIT)?;
    let info = parse_remote_info(&text);
    let reference = info.reference.clone().filter(|found| found.kind == "app" && match &request.exact {
        Some(exact) => found == exact,
        None => found.id == request.target,
    }).ok_or(FAILED)?;
    let full = reference.text();
    let metadata = read(flatpak, &["remote-info", place.flag(), "--show-metadata", remote.name.as_str(), full.as_str()], REMOTE_INFO_LIMIT)?;
    let permissions = parse_permissions(&metadata).ok_or(FAILED)?;
    let installed = is_installed(flatpak, Some(place), &full);
    let runtime = metadata_runtime(&metadata).or_else(|| info.runtime.clone()).map(|runtime| needed(flatpak, place, &remote.name, runtime));
    let mut warnings = Vec::new();
    if !remote.gpg_verify { warnings.push("unsigned-remote"); }
    if matches!(remote.transport, "http" | "oci+http") { warnings.push("insecure-transport"); }
    Ok(json!({
        "schemaVersion": SCHEMA, "ref": full, "appId": reference.id, "arch": reference.arch, "branch": reference.branch,
        "version": info.version, "installation": place.name(), "installed": installed,
        "remote": {"name": remote.name, "transport": remote.transport, "host": remote.host, "gpgVerify": remote.gpg_verify},
        "runtime": runtime.as_ref().map(Needed::value), "size": sizes(&info, runtime.as_ref()),
        "permissions": permissions.summary(), "warnings": warnings,
    }))
}

// ---- install -------------------------------------------------------------------

fn install(flatpak: &mut dyn Flatpak, request: &InstallRequest) -> Reply<Value> {
    let found = remotes(flatpak, request.place)?;
    let (place, remote) = choose(&found, Some(request.remote), request.place)?;
    let place = *place;
    let full = request.reference.text();
    if is_installed(flatpak, Some(place), &full) == Some(true) { return Err(ALREADY); }
    let mut args = vec!["install", place.flag()];
    args.extend_from_slice(unattended(place));
    args.extend([remote.name.as_str(), full.as_str()]);
    let ran = flatpak.run(&args, CHANGE_LIMIT, true);
    let installed = is_installed(flatpak, Some(place), &full);
    let state = json!({"schemaVersion": SCHEMA, "ref": full, "remote": remote.name, "installation": place.name(), "installed": installed});
    match ran {
        Ran::Exited { code: 0, .. } if installed == Some(true) => Ok(state),
        ran => Err(Refusal { value: Some(state), ..failure(ran, CHANGE_FAILED) }),
    }
}

// ---- remove --------------------------------------------------------------------

/// One installed copy of an app.
#[derive(Debug, PartialEq, Eq)]
struct Listed { reference: Ref, place: Option<Place>, runtime: Option<Ref> }

/// A `flatpak list --app` row of LIST_COLUMNS; refs may lack their kind.
fn listed(row: &[&str]) -> Option<Listed> {
    let [id, reference, place, runtime] = row else { return None };
    let reference = parse_ref(reference).or_else(|| parse_ref(&format!("app/{reference}")))
        .filter(|found| found.kind == "app" && found.id == *id)?;
    let place = match installation(place) { Some("user") => Some(Place::User), Some("system") => Some(Place::System), _ => None };
    Some(Listed { reference, place, runtime: parse_ref(&format!("runtime/{runtime}")) })
}

fn copies(flatpak: &mut dyn Flatpak, app: &str) -> Reply<Vec<Listed>> {
    let text = read(flatpak, &["list", "--app", LIST_COLUMNS], LIST_LIMIT)?;
    Ok(table(&text, 4, "Application ID", MAX_APPS, listed).rows.into_iter().filter(|copy| copy.reference.id == app).collect())
}

/// Apparent bytes of the regular files under a folder, never following a
/// link, and whether every entry was counted.
fn folder_bytes(folder: &Path, max_entries: usize) -> (u64, bool) {
    let (mut bytes, mut entries, mut complete, mut stack) = (0_u64, 0_usize, true, vec![folder.to_path_buf()]);
    while let Some(dir) = stack.pop() {
        let Ok(listing) = fs::read_dir(&dir) else { complete = false; continue };
        for entry in listing {
            entries += 1;
            if entries > max_entries { return (bytes.min(SAFE_INTEGER), false); }
            match entry.and_then(|entry| entry.metadata().map(|info| (entry.path(), info))) {
                Ok((path, info)) if info.is_dir() => stack.push(path),
                Ok((_, info)) if info.is_file() => bytes = bytes.saturating_add(info.len()),
                Ok(_) => (),
                Err(_) => complete = false,
            }
        }
    }
    (bytes.min(SAFE_INTEGER), complete)
}

/// The app's data folder after the change, and whether it is still there.
fn data_report(folder: Option<&Path>) -> (Value, Option<bool>) {
    let Some(folder) = folder else { return (json!({"path": null, "exists": null, "bytes": null, "complete": false}), None) };
    let path = folder.to_string_lossy();
    match fs::symlink_metadata(folder) {
        Ok(info) if info.is_dir() => {
            let (bytes, complete) = folder_bytes(folder, MAX_DATA_ENTRIES);
            (json!({"path": path, "exists": true, "bytes": bytes, "complete": complete}), Some(true))
        }
        // A link or a file in its place is reported, never followed.
        Ok(_) => (json!({"path": path, "exists": true, "bytes": null, "complete": false}), Some(true)),
        Err(error) if error.kind() == io::ErrorKind::NotFound =>
            (json!({"path": path, "exists": false, "bytes": 0, "complete": true}), Some(false)),
        Err(_) => (json!({"path": path, "exists": null, "bytes": null, "complete": false}), None),
    }
}

/// Every branch of the app in one installation; its runtimes stay, even when
/// nothing else uses them. `data` is the folder holding `~/.var/app/APP_ID`.
fn remove(flatpak: &mut dyn Flatpak, request: &RemoveRequest, data: Option<&Path>) -> Reply<Value> {
    let before = copies(flatpak, request.app)?;
    let has = |place: Place| before.iter().any(|copy| copy.place == Some(place));
    let place = match request.place {
        Some(place) if has(place) => place,
        Some(_) => return Err(NOT_INSTALLED),
        None => match (has(Place::User), has(Place::System)) {
            (true, false) => Place::User,
            (false, true) => Place::System,
            (true, true) => return Err(PLACE_REQUIRED),
            (false, false) => return Err(NOT_INSTALLED),
        },
    };
    let (removing, others): (Vec<&Listed>, Vec<&Listed>) = before.iter().partition(|copy| copy.place == Some(place));
    // Every copy of the app shares one data folder.
    if request.delete_data && !others.is_empty() { return Err(DATA_IN_USE); }
    let refs: Vec<String> = removing.iter().map(|copy| copy.reference.text()).collect();
    let mut runtimes: Vec<String> = removing.iter().filter_map(|copy| copy.runtime.as_ref().map(Ref::text)).collect();
    runtimes.sort();
    runtimes.dedup();
    let mut args = vec!["uninstall", place.flag()];
    args.extend_from_slice(unattended(place));
    if request.delete_data { args.push("--delete-data"); }
    args.extend(refs.iter().map(String::as_str));
    let ran = flatpak.run(&args, CHANGE_LIMIT, true);
    let removed = copies(flatpak, request.app).ok().map(|after| !after.iter().any(|copy| copy.place == Some(place)));
    let folder: Option<PathBuf> = data.map(|data| data.join(request.app));
    let (kept, left) = data_report(folder.as_deref());
    let state = json!({"schemaVersion": SCHEMA, "appId": request.app, "installation": place.name(), "refs": refs, "removed": removed,
                       "runtimesKept": runtimes, "deleteData": request.delete_data, "data": kept, "otherCopies": others.len()});
    let done = removed == Some(true) && (!request.delete_data || left == Some(false));
    match ran {
        Ran::Exited { code: 0, .. } if done => Ok(state),
        ran => Err(Refusal { value: Some(state), ..failure(ran, CHANGE_FAILED) }),
    }
}

#[cfg(test)]
#[path = "flatpak_install_tests.rs"]
mod tests;
