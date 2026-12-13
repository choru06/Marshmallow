// SPDX-License-Identifier: MIT
//! Printers in the control center: CUPS queues and this user's pending jobs,
//! read with cups-client's `lpstat` (fixed argv, short limit, bounded output).
//! Nothing is added, configured or printed. The only write is `cancel` for one
//! job that the user saw, re-checked to be still pending and their own just
//! before; another user's job is never cancelled and there is no "cancel all".
use super::{desktop_apps, shell_helpers::{hidden, refusal, run_tool_in, which, Refusal, Reply}, storage::user_name};
use crate::{capture::hand_off, output_control::sha256_hex};
use serde_json::{json, Value};
use std::{process::{Command, Stdio}, thread, time::Duration};

// ---- parsing (pure) ------------------------------------------------------------

pub(super) const MAX_PRINTERS: usize = 64;
pub(super) const MAX_JOBS: usize = 50;
const MAX_REASONS: usize = 16;

#[derive(Clone, Copy, Debug, PartialEq)]
pub(super) enum State { Idle, Printing, Stopped, Unknown }

impl State {
    fn name(self) -> &'static str {
        match self { Self::Idle => "idle", Self::Printing => "printing", Self::Stopped => "stopped", Self::Unknown => "unknown" }
    }
}

#[derive(Clone, Debug, PartialEq)]
pub(super) struct Printer {
    pub(super) name: String,
    pub(super) state: State,
    /// printer-state-message, or empty.
    pub(super) message: String,
    /// printer-state-reasons keywords, without "none".
    pub(super) reasons: Vec<String>,
    pub(super) description: String,
    pub(super) location: String,
}

#[derive(Clone, Debug, PartialEq)]
pub(super) struct Job {
    pub(super) printer: String,
    pub(super) id: u32,
    pub(super) user: String,
    pub(super) size: u64,
    /// (month, day, hour, minute) when the C-locale date could be read.
    pub(super) submitted: Option<(u32, u32, u32, u32)>,
    /// The submitted text exactly as listed, part of the job's identity.
    pub(super) stamp: String,
}

#[derive(Debug, Default, PartialEq)]
pub(super) struct Printers { pub(super) printers: Vec<Printer>, pub(super) truncated: bool, pub(super) skipped: usize }

/// Text from the scheduler, shown as plain text: no control, format or bidi characters.
fn plain(text: &str, most: usize) -> String {
    let text: String = text.chars().map(|c| if hidden(c) { ' ' } else { c }).collect();
    text.split_whitespace().collect::<Vec<_>>().join(" ").chars().take(most).collect()
}

/// A CUPS queue name: no space, control, '/', '#' or quote (cupsd refuses those), and not an option.
pub(super) fn queue_name(name: &str) -> bool {
    (1..=127).contains(&name.len()) && !name.starts_with('-')
        && !name.chars().any(|c| c.is_whitespace() || hidden(c) || matches!(c, '/' | '\\' | '#' | '?' | '\'' | '"'))
}

fn reason(word: &str) -> bool {
    (1..=64).contains(&word.len()) && word.bytes().next().is_some_and(|b| b.is_ascii_lowercase() || b.is_ascii_digit())
        && word.bytes().all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'-')
}

/// The state words of one `printer NAME ...` line in the C locale.
fn header(rest: &str) -> Option<(&str, State)> {
    let (name, words) = rest.split_once(' ')?;
    let state = if words.starts_with("is idle.") || words.starts_with("is holding new jobs.") { State::Idle }
        else if words.starts_with("now printing ") || words.starts_with("is now printing ") { State::Printing }
        else if words.starts_with("disabled since") { State::Stopped }
        else { State::Unknown };
    Some((name, state))
}

/// `lpstat -l -p`. A printer whose name is not a plain queue name is left out and counted.
pub(super) fn parse_printers(text: &str) -> Printers {
    let mut found = Printers::default();
    let mut current: Option<Printer> = None;
    let mut first_detail = false;
    let finish = |printer: Option<Printer>, found: &mut Printers| {
        let Some(printer) = printer else { return };
        if found.printers.iter().any(|seen| seen.name.eq_ignore_ascii_case(&printer.name)) { found.skipped += 1; return; }
        if found.printers.len() >= MAX_PRINTERS { found.truncated = true; return; }
        found.printers.push(printer);
    };
    for line in text.lines() {
        if let Some(rest) = line.strip_prefix("printer ") {
            finish(current.take(), &mut found);
            match header(rest) {
                Some((name, state)) if queue_name(name) => {
                    current = Some(Printer { name: name.to_owned(), state, message: String::new(), reasons: Vec::new(),
                        description: String::new(), location: String::new() });
                    first_detail = true;
                }
                _ => found.skipped += 1,
            }
            continue;
        }
        let Some(printer) = current.as_mut() else { continue };
        // Second-level lists (users and forms allowed) are not shown.
        if line.starts_with("\t\t") { continue; }
        let Some(detail) = line.strip_prefix('\t') else { continue };
        let first = std::mem::replace(&mut first_detail, false);
        if let Some(value) = detail.strip_prefix("Description: ").or_else(|| (detail == "Description:").then_some("")) {
            printer.description = plain(value, 120);
        } else if let Some(value) = detail.strip_prefix("Location: ").or_else(|| (detail == "Location:").then_some("")) {
            printer.location = plain(value, 120);
        } else if let Some(value) = detail.strip_prefix("Alerts:") {
            printer.reasons = value.split_whitespace().filter(|word| *word != "none" && reason(word))
                .take(MAX_REASONS).map(str::to_owned).collect();
        } else if first && !detail.starts_with("Form mounted:") && !detail.starts_with("Content types:") {
            // The state message comes right after the header, before the long details.
            printer.message = if detail == "reason unknown" { String::new() } else { plain(detail, 160) };
        }
    }
    finish(current.take(), &mut found);
    found
}

/// `lpstat -d`: the queue part of `NAME` or `NAME/INSTANCE`.
pub(super) fn parse_default(text: &str) -> Option<String> {
    let line = text.lines().find_map(|line| line.strip_prefix("system default destination: "))?;
    let name = line.split('/').next().unwrap_or("").trim();
    queue_name(name).then(|| name.to_owned())
}

/// `lpstat -r`.
pub(super) fn parse_scheduler(text: &str) -> Option<bool> {
    match text.lines().next()?.trim() {
        "scheduler is running" => Some(true),
        "scheduler is not running" => Some(false),
        _ => None,
    }
}

/// `%c` in the C locale: `Sat Dec 13 10:00:00 2026`.
fn submitted(words: &[&str]) -> Option<(u32, u32, u32, u32)> {
    let [_, month, day, time, year] = words else { return None };
    const MONTHS: [&str; 12] = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
    let month = MONTHS.iter().position(|name| name == month)? as u32 + 1;
    let day: u32 = day.parse().ok().filter(|day| (1..=31).contains(day))?;
    let mut clock = time.split(':').map(|part| part.parse::<u32>().ok());
    let (Some(Some(hour)), Some(Some(minute)), Some(Some(_)), None) = (clock.next(), clock.next(), clock.next(), clock.next()) else { return None };
    if hour > 23 || minute > 59 || year.len() != 4 || !year.bytes().all(|b| b.is_ascii_digit()) { return None; }
    Some((month, day, hour, minute))
}

/// `lpstat -o`: `QUEUE-ID USER SIZE DATE`. A line that does not read exactly is left out.
pub(super) fn parse_jobs(text: &str) -> Vec<Job> {
    let mut jobs: Vec<Job> = Vec::new();
    for line in text.lines() {
        if line.starts_with(char::is_whitespace) { continue; }
        let words: Vec<&str> = line.split_whitespace().collect();
        let [label, user, size, date @ ..] = &words[..] else { continue };
        if date.is_empty() { continue; }
        let Some((printer, id)) = label.rsplit_once('-') else { continue };
        let Some(id) = job_id(id) else { continue };
        let (Ok(size), true) = (size.parse::<u64>(), queue_name(printer)) else { continue };
        if user.is_empty() || user.len() > 256 || user.chars().any(hidden) { continue; }
        if jobs.iter().any(|job| job.id == id) { continue; }
        jobs.push(Job { printer: printer.to_owned(), id, user: (*user).to_owned(), size, submitted: submitted(date),
            stamp: plain(&date.join(" "), 64) });
    }
    jobs
}

/// A job is cancelled only by the token of the row the user saw.
pub(super) fn job_token(job: &Job) -> String {
    sha256_hex(json!(["print-job", job.printer, job.id, job.user, job.size, job.stamp]).to_string().as_bytes())
}

pub(super) fn is_token(token: &str) -> bool {
    token.len() == 64 && token.bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
}

/// A decimal job ID, without sign or leading zero.
pub(super) fn job_id(text: &str) -> Option<u32> {
    if text.is_empty() || text.len() > 10 || text.starts_with('0') || !text.bytes().all(|b| b.is_ascii_digit()) { return None; }
    text.parse().ok().filter(|id| *id > 0)
}

/// `cancel`'s one argument. CUPS reads an argument that names a destination as
/// "that queue's current job", and a queue may be named like a job ("12" or
/// "Office-12"). No queue name contains '/', so `/-ID` is only ever job ID.
pub(super) fn cancel_argument(id: u32) -> String { format!("/-{id}") }

// ---- the listing ---------------------------------------------------------------

#[derive(Debug, PartialEq)]
pub(super) struct Snapshot {
    pub(super) running: bool,
    pub(super) printers: Printers,
    pub(super) default: Option<String>,
    pub(super) jobs: Vec<Job>,
    pub(super) user: String,
}

impl Snapshot {
    pub(super) fn assemble(running: bool, printers: Printers, default: Option<String>, jobs: Vec<Job>, user: &str) -> Self {
        Self { running, printers, default, jobs, user: user.to_owned() }
    }

    pub(super) fn own_jobs(&self) -> impl Iterator<Item = &Job> { self.jobs.iter().filter(move |job| job.user == self.user) }

    pub(super) fn value(&self, can_cancel: bool) -> Value {
        let default = self.default.as_deref().unwrap_or("");
        let printers: Vec<Value> = self.printers.printers.iter().map(|printer| json!({
            "name": printer.name, "description": printer.description, "location": printer.location,
            "state": printer.state.name(), "message": printer.message, "reasons": printer.reasons,
            "isDefault": printer.name.eq_ignore_ascii_case(default),
        })).collect();
        let own: Vec<&Job> = self.own_jobs().collect();
        let jobs: Vec<Value> = own.iter().take(MAX_JOBS).map(|job| {
            let submitted = job.submitted.map_or(Value::Null, |(month, day, hour, minute)|
                json!({"month": month, "day": day, "hour": hour, "minute": minute}));
            let mut row = json!({"id": job.id, "printer": job.printer, "size": job.size, "submitted": submitted});
            if can_cancel { row["cancelToken"] = json!(job_token(job)); }
            row
        }).collect();
        json!({"scheduler": if self.running { "running" } else { "stopped" }, "printers": printers,
               "printersTruncated": self.printers.truncated, "skippedPrinters": self.printers.skipped,
               "jobs": jobs, "jobsTruncated": own.len() > MAX_JOBS, "otherJobs": self.jobs.len() - own.len(),
               "canCancel": can_cancel})
    }
}

/// Guard for one cancel: the exact row the user saw, still pending, and theirs.
pub(super) fn cancellable<'a>(snapshot: &'a Snapshot, id: u32, token: &str) -> Option<&'a Job> {
    snapshot.own_jobs().find(|job| job.id == id && job_token(job) == token)
}

// ---- tools ---------------------------------------------------------------------

const LIMIT: Duration = Duration::from_secs(3);
const MAX_OUTPUT: usize = 256 * 1024;
const NO_TOOLS: Refusal = refusal("printers-unavailable", "CUPS 인쇄 도구(lpstat)가 없어 프린터를 확인할 수 없습니다.");
const UNCONFIRMED: Refusal = refusal("printers-unconfirmed", "프린터 상태를 확인하지 못했습니다. 다시 확인하세요.");
const CHANGED: Refusal = refusal("print-job-changed", "인쇄 작업이 이미 끝났거나 바뀌었습니다. 다시 확인하세요.");

/// C messages with UTF-8 text: in plain "C", CUPS turns non-ASCII descriptions into '?'.
fn lpstat(args: &[&str]) -> Option<(i32, String)> {
    let mut command = Command::new(which("lpstat")?);
    command.args(args).stdin(Stdio::null());
    let (code, raw) = run_tool_in(command, LIMIT, MAX_OUTPUT, "C.UTF-8")?;
    Some((code, String::from_utf8_lossy(&raw).into_owned()))
}

fn snapshot() -> Reply<Snapshot> {
    which("lpstat").ok_or(NO_TOOLS)?;
    let user = user_name().ok_or(UNCONFIRMED)?;
    let (_, scheduler) = lpstat(&["-r"]).ok_or(UNCONFIRMED)?;
    if !parse_scheduler(&scheduler).ok_or(UNCONFIRMED)? {
        return Ok(Snapshot::assemble(false, Printers::default(), None, Vec::new(), &user));
    }
    thread::scope(|scope| {
        let default = scope.spawn(|| lpstat(&["-d"]));
        let jobs = scope.spawn(|| lpstat(&["-o"]));
        // No queue at all is an error exit with nothing listed, not a failure to read.
        let printers = lpstat(&["-l", "-p"]).ok_or(UNCONFIRMED)?;
        let default = default.join().ok().flatten().ok_or(UNCONFIRMED)?;
        let (code, jobs) = jobs.join().ok().flatten().ok_or(UNCONFIRMED)?;
        if code != 0 && !jobs.trim().is_empty() { return Err(UNCONFIRMED); }
        Ok(Snapshot::assemble(true, parse_printers(&printers.1), parse_default(&default.1), parse_jobs(&jobs), &user))
    })
}

fn tools() -> Value {
    let lpstat = which("lpstat").is_some();
    json!({"available": lpstat, "canCancel": lpstat && which("cancel").is_some(),
           "managerApp": desktop_apps::find_known(MANAGERS).is_some()})
}

fn list() -> Reply<Value> {
    let snapshot = snapshot()?;
    Ok(snapshot.value(which("cancel").is_some()))
}

fn cancel(id: &str, token: &str) -> Reply<Value> {
    let (Some(id), true) = (job_id(id), is_token(token)) else {
        return Err(refusal("print-job-invalid", "지원하지 않는 인쇄 작업 정보입니다."));
    };
    let cancel = which("cancel").ok_or(refusal("print-cancel-unavailable", "CUPS 취소 도구(cancel)가 없습니다."))?;
    let before = snapshot()?;
    if !before.running { return Err(Refusal { value: Some(before.value(true)), ..CHANGED }); }
    if cancellable(&before, id, token).is_none() { return Err(Refusal { value: Some(before.value(true)), ..CHANGED }); }
    let mut command = Command::new(cancel);
    command.arg(cancel_argument(id)).stdin(Stdio::null());
    let finished = run_tool_in(command, Duration::from_secs(8), 16 * 1024, "C.UTF-8");
    let after = snapshot().ok();
    let value = after.as_ref().map(|after| after.value(true));
    if !matches!(finished, Some((0, _))) {
        return Err(Refusal { value, ..refusal("print-cancel-failed", "인쇄 작업을 취소하지 못했습니다. 인쇄 서비스 상태를 확인하세요.") });
    }
    // The command's exit alone is not proof that the job left the queue.
    match after {
        Some(after) if !after.jobs.iter().any(|job| job.id == id) => Ok(after.value(true)),
        _ => Err(Refusal { value, ..refusal("print-cancel-unconfirmed", "취소 결과를 확인하지 못했습니다. 다시 확인하세요.") }),
    }
}

/// Installed printer tools, most specific first. Adding queues and drivers is theirs.
const MANAGERS: &[&str] = &["system-config-printer.desktop", "kcm_printer_manager.desktop"];
const WEB_UI: &str = "http://localhost:631/printers/";

/// `lpstat -H`: a local socket or loopback scheduler, never a remote one.
pub(super) fn local_server(text: &str) -> bool {
    let server = text.lines().next().unwrap_or("").trim();
    if server.starts_with('/') { return true; }
    let host = server.rsplit_once(':').map_or(server, |(host, port)| if port.bytes().all(|b| b.is_ascii_digit()) { host } else { server });
    matches!(host, "localhost" | "127.0.0.1" | "[::1]" | "::1")
}

fn manage() -> Reply<Value> {
    const FAILED: Refusal = refusal("printer-manager-failed", "프린터 관리 도구를 열지 못했습니다. 다시 시도하세요.");
    if let Some(app) = desktop_apps::find_known(MANAGERS) {
        return if desktop_apps::launch_known(&app) { Ok(json!({"opened": "app", "label": desktop_apps::known_label(&app)})) } else { Err(FAILED) };
    }
    which("lpstat").ok_or(NO_TOOLS)?;
    let local = lpstat(&["-H"]).is_some_and(|(code, text)| code == 0 && local_server(&text));
    if !local {
        return Err(refusal("printer-manager-unavailable", "프린터 관리 도구가 없습니다. 배포판의 프린터 설정 도구를 설치하세요."));
    }
    let opener = which("xdg-open").map(|path| vec![path.to_string_lossy().into_owned(), WEB_UI.to_owned()])
        .or_else(|| which("gio").map(|path| vec![path.to_string_lossy().into_owned(), "open".into(), WEB_UI.to_owned()]))
        .ok_or(refusal("printer-manager-unavailable", "CUPS 웹 관리 화면을 열 브라우저가 없습니다."))?;
    hand_off(&opener).map_err(|_| FAILED)?;
    Ok(json!({"opened": "web", "label": "CUPS"}))
}

/// None for anything that is not exactly one known request.
pub(super) fn dispatch(args: &[&str]) -> Option<Reply<Value>> {
    Some(match *args {
        ["tools"] => Ok(tools()),
        ["list"] => list(),
        ["cancel", id, token] => cancel(id, token),
        ["manage"] => manage(),
        _ => return None,
    })
}

#[cfg(test)]
#[path = "printer_control_tests.rs"]
mod tests;
