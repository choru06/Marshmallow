// SPDX-License-Identifier: MIT
//! Printers and scanners through the distribution's own tools: CUPS queues
//! and jobs from `lpstat`/`lpq`, cancelling the user's own job with `cancel`,
//! the CUPS test page with `lp`, and a SANE device list from `scanimage`.
//! CUPS has no stable D-Bus API for queues. Every tool runs with a fixed
//! argument vector, `LC_ALL=C` and a deadline; nothing goes through a shell.
//! Adding a device stays with the distribution's tool, which owns the
//! administrator prompt. Job titles are user data: returned, never logged.
use super::{shell_helpers::{hidden, refusal, run_tool, which, Refusal, Reply}, storage::user_name};
use crate::capture::hand_off;
use serde_json::{json, Value};
use std::{collections::{BTreeMap, BTreeSet}, env, net::{SocketAddr, TcpStream}, path::{Path, PathBuf},
          process::{Command, Stdio}, thread, time::Duration};

const SCHEMA: u32 = 1;
const LIMIT: Duration = Duration::from_secs(5);
const SCAN_LIMIT: Duration = Duration::from_secs(20);
const MAX_OUTPUT: usize = 1 << 20;
const MAX_QUEUES: usize = 64;
const MAX_JOBS: usize = 100;
const MAX_SCANNERS: usize = 32;
const MAX_TEXT: usize = 256;

// ---- parsing (pure) ----------------------------------------------------------------

/// A queue as `lpstat -l -p` describes it.
#[derive(Debug, PartialEq)]
struct Queue { name: String, state: &'static str, active: Option<u64>, description: String, location: String, reasons: Vec<&'static str> }

/// A not-completed job as `lpstat -l -o` describes it; `reasons` are IPP job-state-reasons.
#[derive(Debug, PartialEq)]
struct Job { printer: String, id: u64, user: String, bytes: Option<u64>, reasons: Vec<String> }

/// A job title from `lpq -l`, which keeps at most 39 bytes of it.
#[derive(Debug, PartialEq)]
struct Title { text: String, cut: bool }

#[derive(Debug, PartialEq)]
struct Scanner { device: String, vendor: String, model: String, kind: String }

/// A CUPS queue name: what lpadmin accepts, without leading `-` or hidden characters.
fn printer_name(name: &str) -> bool {
    (1..=127).contains(&name.len()) && !name.starts_with('-')
        && !name.chars().any(|c| c.is_whitespace() || hidden(c) || "/\\?'\"#@".contains(c))
}

/// A CUPS job ID: a positive decimal without a leading zero.
fn job_id(text: &str) -> Option<u64> {
    if text.is_empty() || text.len() > 10 || text.starts_with('0') || !text.bytes().all(|b| b.is_ascii_digit()) { return None; }
    text.parse().ok().filter(|id| *id > 0 && *id <= i32::MAX as u64)
}

/// Visible text only, bounded.
fn clean(text: &str) -> String { text.trim().chars().filter(|c| !hidden(*c)).take(MAX_TEXT).collect() }

/// `lpstat -r`: whether the scheduler answers.
fn parse_scheduler(text: &str) -> Option<bool> {
    match text.trim().trim_end_matches('.') {
        "scheduler is running" => Some(true),
        "scheduler is not running" => Some(false),
        _ => None,
    }
}

/// `lpstat -d`: the default queue, without an lpoptions instance.
fn parse_default(text: &str) -> Option<String> {
    let name = text.lines().find_map(|line| line.strip_prefix("system default destination: "))?;
    let name = name.split_once('/').map_or(name, |(name, _)| name).trim_end();
    printer_name(name).then(|| name.to_owned())
}

/// `lpstat -a`: whether each queue accepts jobs. None for an unknown line.
fn parse_accepting(text: &str) -> Option<BTreeMap<String, bool>> {
    let mut found = BTreeMap::new();
    for line in text.lines() {
        if line.is_empty() || line.starts_with(char::is_whitespace) { continue; }
        let (name, rest) = line.split_once(' ')?;
        let accepting = if rest.starts_with("accepting requests") { true }
            else if rest.starts_with("not accepting requests") { false } else { return None };
        if !printer_name(name) || found.insert(name.to_owned(), accepting).is_some() { return None; }
    }
    Some(found)
}

/// A stable code for an IPP printer-state-reasons keyword; None for "none".
fn reason_code(keyword: &str) -> Option<&'static str> {
    if keyword == "none" { return None; }
    if keyword.is_empty() || !keyword.bytes().all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'-') { return Some("other"); }
    let base = ["-error", "-warning", "-report"].iter().find_map(|end| keyword.strip_suffix(end)).unwrap_or(keyword);
    Some(match base {
        "media-empty" | "media-needed" => "paper-out",
        "media-low" => "paper-low",
        "media-jam" => "paper-jam",
        "toner-low" | "marker-supply-low" | "developer-low" => "toner-low",
        "toner-empty" | "marker-supply-empty" | "developer-empty" => "toner-empty",
        "door-open" | "cover-open" | "interlock-open" => "door-open",
        "offline" | "shutdown" | "timed-out" => "offline",
        "connecting-to-device" => "connecting",
        "paused" | "moving-to-paused" | "hold-new-jobs" => "paused",
        "cups-missing-filter" => "driver-missing",
        _ => "other",
    })
}

/// `lpstat -l -p`. A repeated field keeps its last value: a printer's own
/// status message comes first and cannot replace the fields after it.
fn parse_queues(text: &str) -> Option<Vec<Queue>> {
    let mut queues: Vec<Queue> = Vec::new();
    for line in text.lines() {
        if line.is_empty() { continue; }
        if let Some(field) = line.strip_prefix('\t') {
            let queue = queues.last_mut()?;
            if let Some(value) = field.strip_prefix("Description:") { queue.description = clean(value); }
            else if let Some(value) = field.strip_prefix("Location:") { queue.location = clean(value); }
            else if let Some(value) = field.strip_prefix("Alerts:") {
                queue.reasons.clear();
                for code in value.split_whitespace().filter_map(reason_code) {
                    if !queue.reasons.contains(&code) { queue.reasons.push(code); }
                }
            }
            continue;
        }
        let (name, rest) = line.strip_prefix("printer ")?.split_once(' ')?;
        if !printer_name(name) || queues.iter().any(|queue| queue.name == name) { return None; }
        let (state, active) = if rest.starts_with("is idle.") || rest.starts_with("is holding new jobs.") { ("idle", None) }
            else if rest.starts_with("disabled since") { ("stopped", None) }
            else {
                let job = rest.strip_prefix("now printing ")?.split_whitespace().next().unwrap_or("").trim_end_matches('.');
                ("printing", job.rsplit_once('-').filter(|(queue, _)| *queue == name).and_then(|(_, id)| job_id(id)))
            };
        queues.push(Queue { name: name.to_owned(), state, active, description: String::new(), location: String::new(), reasons: Vec::new() });
    }
    Some(queues)
}

/// `lpstat -l -o`: every user's not-completed jobs.
fn parse_jobs(text: &str) -> Option<Vec<Job>> {
    let mut jobs: Vec<Job> = Vec::new();
    for line in text.lines() {
        if line.is_empty() { continue; }
        if let Some(field) = line.strip_prefix('\t') {
            let job = jobs.last_mut()?;
            if let Some(value) = field.strip_prefix("Alerts:") {
                job.reasons = value.split_whitespace().take(32).map(str::to_owned).collect();
            }
            continue;
        }
        let mut words = line.split_whitespace();
        let (printer, id) = words.next()?.rsplit_once('-')?;
        let id = job_id(id).filter(|id| printer_name(printer) && !jobs.iter().any(|job| job.id == *id))?;
        let user = words.next().unwrap_or("").to_owned();
        let bytes = words.next().and_then(|size| size.parse().ok());
        jobs.push(Job { printer: printer.to_owned(), id, user, bytes, reasons: Vec::new() });
    }
    Some(jobs)
}

/// `lpq -a -l`: the titles of `user`'s jobs, by job ID.
fn parse_titles(text: &str, user: &str) -> BTreeMap<u64, Title> {
    let mut titles = BTreeMap::new();
    let mut lines = text.lines();
    while let Some(line) = lines.next() {
        let Some((front, id)) = line.strip_suffix(" localhost]").and_then(|head| head.rsplit_once(" [job ")) else { continue };
        let (Some((owner, _rank)), Some(id)) = (front.split_once(": "), job_id(id)) else { continue };
        let Some(body) = lines.next().and_then(|next| next.strip_prefix("        ")) else { break };
        if owner != user { continue; }
        let Some((field, size)) = body.strip_suffix(" bytes").and_then(|body| body.rsplit_once(' ')) else { continue };
        if size.is_empty() || !size.bytes().all(|b| b.is_ascii_digit()) { continue; }
        // `%-39.39s`: a field that fills all 39 bytes may have been cut.
        let cut = field.len() >= 39 && !field.ends_with(' ');
        let text = clean(field.trim_end_matches('\u{fffd}'));
        if !text.is_empty() { titles.insert(id, Title { text, cut }); }
    }
    titles
}

/// pending, held, printing or stopped.
fn job_state(job: &Job, queue: Option<&Queue>) -> &'static str {
    let has = |test: fn(&str) -> bool| job.reasons.iter().any(|reason| test(reason));
    if queue.is_some_and(|queue| queue.active == Some(job.id)) || has(|r| matches!(r, "job-printing" | "job-transforming")) { "printing" }
    else if has(|r| r.starts_with("job-hold-until") || r.starts_with("job-held") || r == "cups-held-for-authentication") { "held" }
    else if queue.is_some_and(|queue| queue.state == "stopped") || has(|r| r == "printer-stopped") { "stopped" }
    else { "pending" }
}

/// `lp`: "request id is NAME-ID (1 file(s))".
fn parse_request_id(text: &str, name: &str) -> Option<u64> {
    let request = text.lines().find_map(|line| line.strip_prefix("request id is "))?.split_whitespace().next()?;
    request.rsplit_once('-').filter(|(queue, _)| *queue == name).and_then(|(_, id)| job_id(id))
}

/// The four tab-separated fields of `SCAN_FORMAT`; other lines are skipped.
fn parse_scanners(text: &str) -> Vec<Scanner> {
    let mut seen = BTreeSet::new();
    let mut found = Vec::new();
    for line in text.lines() {
        let fields: Vec<&str> = line.split('\t').collect();
        let [device, vendor, model, kind] = fields[..] else { continue };
        let visible = |text: &str| text.len() <= MAX_TEXT && !text.chars().any(hidden);
        if device.is_empty() || ![device, vendor, model, kind].into_iter().all(visible) || !seen.insert(device) { continue; }
        found.push(Scanner { device: device.into(), vendor: vendor.trim().into(), model: model.trim().into(), kind: kind.trim().into() });
        if found.len() == MAX_SCANNERS { break; }
    }
    found
}

// ---- running the tools --------------------------------------------------------------

const CUPS_MISSING: Refusal = refusal("cups-missing", "CUPS 인쇄 도구가 설치되어 있지 않습니다. 배포판의 CUPS 패키지를 확인하세요.");
const CUPS_STOPPED: Refusal = refusal("cups-service-missing", "인쇄 서비스(CUPS)가 실행 중이 아닙니다. 시스템 서비스를 확인하세요.");
const CUPS_TIMEOUT: Refusal = refusal("cups-timeout", "인쇄 서비스가 제때 응답하지 않았습니다. 잠시 후 다시 확인하세요.");
const CUPS_UNREADABLE: Refusal = refusal("cups-unreadable", "프린터 상태를 읽지 못했습니다. 다시 확인하세요.");

enum Ran { Missing, Unfinished, Exited(i32, String) }

fn run(name: &str, args: &[&str], limit: Duration) -> Ran {
    let Some(path) = which(name) else { return Ran::Missing };
    let mut command = Command::new(path);
    // Jobs belong to the login account: never a name taken from the environment.
    command.args(args).env_remove("CUPS_USER").stdin(Stdio::null());
    match run_tool(command, limit, MAX_OUTPUT) {
        None => Ran::Unfinished,
        Some((code, raw)) => Ran::Exited(code, String::from_utf8_lossy(&raw).into_owned()),
    }
}

/// The scheduler answers; checked first, so that a later empty listing means no queues.
fn scheduler() -> Reply<()> {
    match run("lpstat", &["-r"], LIMIT) {
        Ran::Missing => Err(CUPS_MISSING),
        Ran::Unfinished => Err(CUPS_TIMEOUT),
        Ran::Exited(_, text) => match parse_scheduler(&text) {
            Some(true) => Ok(()),
            Some(false) => Err(CUPS_STOPPED),
            None => Err(CUPS_UNREADABLE),
        },
    }
}

/// `lpstat` output. With no queues it may fail without printing anything; the
/// scheduler has answered by then, so that reads as an empty listing.
fn listing(ran: Ran) -> Reply<String> {
    match ran {
        Ran::Missing => Err(CUPS_MISSING),
        Ran::Unfinished => Err(CUPS_TIMEOUT),
        Ran::Exited(0, text) => Ok(text),
        Ran::Exited(1, text) if text.trim().is_empty() => Ok(String::new()),
        Ran::Exited(..) => Err(CUPS_UNREADABLE),
    }
}

/// Strict: a cancel is confirmed only by a listing that succeeded.
fn jobs() -> Reply<Vec<Job>> {
    match run("lpstat", &["-l", "-o"], LIMIT) {
        Ran::Exited(0, text) => parse_jobs(&text).ok_or(CUPS_UNREADABLE),
        other => Err(listing(other).err().unwrap_or(CUPS_UNREADABLE)),
    }
}

const NO_USER: Refusal = refusal("printer-user-unknown", "현재 사용자 계정을 확인하지 못했습니다.");

fn printers() -> Reply<Value> {
    let me = user_name().ok_or(NO_USER)?;
    scheduler()?;
    let joined = |ran: thread::Result<Ran>| ran.unwrap_or(Ran::Unfinished);
    let (default, accepting, queues, jobs, titles) = thread::scope(|scope| {
        let default = scope.spawn(|| run("lpstat", &["-d"], LIMIT));
        let accepting = scope.spawn(|| run("lpstat", &["-a"], LIMIT));
        let jobs = scope.spawn(|| run("lpstat", &["-l", "-o"], LIMIT));
        // lpq is optional (cups-bsd on some distributions); titles are then unknown.
        let titles = scope.spawn(|| run("lpq", &["-a", "-l"], LIMIT));
        let queues = run("lpstat", &["-l", "-p"], LIMIT);
        (joined(default.join()), joined(accepting.join()), queues, joined(jobs.join()), joined(titles.join()))
    });
    let mut queues = parse_queues(&listing(queues)?).ok_or(CUPS_UNREADABLE)?;
    let accepting = parse_accepting(&listing(accepting)?).ok_or(CUPS_UNREADABLE)?;
    let jobs = parse_jobs(&listing(jobs)?).ok_or(CUPS_UNREADABLE)?;
    let default = match default { Ran::Exited(0, text) => parse_default(&text), _ => None };
    let titles = match titles { Ran::Exited(0, text) => parse_titles(&text, &me), _ => BTreeMap::new() };
    let truncated = queues.len() > MAX_QUEUES;
    queues.truncate(MAX_QUEUES);
    let rows: Vec<Value> = queues.iter().map(|queue| json!({
        "name": queue.name, "description": queue.description, "location": queue.location, "state": queue.state,
        "accepting": accepting.get(&queue.name), "default": default.as_deref() == Some(queue.name.as_str()),
        "reasons": queue.reasons, "jobs": jobs.iter().filter(|job| job.printer == queue.name).count(),
    })).collect();
    let own: Vec<Value> = jobs.iter().filter(|job| job.user == me).take(MAX_JOBS).map(|job| {
        let title = titles.get(&job.id);
        json!({"id": job.id, "printer": job.printer, "bytes": job.bytes,
               "state": job_state(job, queues.iter().find(|queue| queue.name == job.printer)),
               "title": title.map(|title| &title.text), "titleCut": title.is_some_and(|title| title.cut)})
    }).collect();
    Ok(json!({"schemaVersion": SCHEMA, "service": "running", "default": default, "printers": rows, "truncated": truncated, "jobs": own}))
}

const BAD_JOB: Refusal = refusal("printer-job-invalid", "인쇄 작업 번호가 올바르지 않습니다.");

fn cancel_job(id: &str) -> Reply<Value> {
    let id = job_id(id).ok_or(BAD_JOB)?;
    let me = user_name().ok_or(NO_USER)?;
    scheduler()?;
    let job = jobs()?.into_iter().find(|job| job.id == id)
        .ok_or(refusal("printer-job-missing", "인쇄 작업을 찾지 못했습니다. 이미 끝났거나 취소되었을 수 있습니다."))?;
    // CUPS also checks the owner; members of its administrator group could otherwise cancel anyone's job.
    if job.user != me {
        return Err(refusal("printer-permission-denied", "다른 사용자의 인쇄 작업은 취소할 수 없습니다."));
    }
    let number = id.to_string();
    let ran = run("cancel", &[number.as_str()], LIMIT);
    // A job being printed may take a moment to leave the queue.
    for pause in [0, 200, 400, 800] {
        thread::sleep(Duration::from_millis(pause));
        match jobs() {
            Ok(jobs) if !jobs.iter().any(|job| job.id == id) => return Ok(json!({"schemaVersion": SCHEMA, "id": id, "cancelled": true})),
            Ok(_) => (),
            Err(_) => break,
        }
    }
    Err(match ran {
        Ran::Missing => CUPS_MISSING,
        Ran::Exited(code, _) if code != 0 => refusal("printer-cancel-failed", "인쇄 작업을 취소하지 못했습니다. 다시 시도하세요."),
        _ => refusal("printer-cancel-unconfirmed", "취소 결과를 확인하지 못했습니다. 새로 고침하세요."),
    })
}

/// CUPS's own test page, typed by its `#CUPS-BANNER` header.
const TEST_PAGES: [&str; 2] = ["/usr/share/cups/data/testprint", "/usr/local/share/cups/data/testprint"];

fn test_page(name: &str) -> Reply<Value> {
    if !printer_name(name) { return Err(refusal("printer-name-invalid", "프린터 이름이 올바르지 않습니다.")); }
    scheduler()?;
    let accepting = parse_accepting(&listing(run("lpstat", &["-a"], LIMIT))?).ok_or(CUPS_UNREADABLE)?;
    match accepting.get(name) {
        None => return Err(refusal("printer-missing", "프린터를 찾지 못했습니다. 목록을 새로 고치세요.")),
        Some(false) => return Err(refusal("printer-not-accepting", "이 프린터는 지금 인쇄 작업을 받지 않습니다.")),
        Some(true) => (),
    }
    let page = TEST_PAGES.into_iter().find(|path| Path::new(path).is_file())
        .ok_or(refusal("printer-test-page-unavailable", "CUPS 시험 인쇄 파일을 찾지 못했습니다."))?;
    match run("lp", &["-d", name, "-t", "Marshmallow test page", page], LIMIT) {
        Ran::Exited(0, text) => parse_request_id(&text, name)
            .map(|id| json!({"schemaVersion": SCHEMA, "printer": name, "id": id}))
            .ok_or(refusal("printer-test-page-unconfirmed", "시험 인쇄 요청 결과를 확인하지 못했습니다. 작업 목록을 확인하세요.")),
        Ran::Missing => Err(CUPS_MISSING),
        // lp may have queued the page before the deadline: never retry on its behalf.
        Ran::Unfinished => Err(refusal("printer-test-page-unconfirmed", "시험 인쇄 요청 결과를 확인하지 못했습니다. 작업 목록을 확인하세요.")),
        Ran::Exited(..) => Err(refusal("printer-test-page-failed", "시험 인쇄를 요청하지 못했습니다. 프린터 상태를 확인하세요.")),
    }
}

// ---- distribution tools -----------------------------------------------------------------

struct Tool { id: &'static str, kind: &'static str, program: &'static str, args: &'static [&'static str] }

/// Tools that add and manage devices with the distribution's administrator prompt.
const TOOLS: [Tool; 8] = [
    Tool { id: "system-config-printer", kind: "printer", program: "system-config-printer", args: &[] },
    Tool { id: "gnome-printers", kind: "printer", program: "gnome-control-center", args: &["printers"] },
    Tool { id: "kde-printers", kind: "printer", program: "kcmshell6", args: &["kcm_printer_manager"] },
    Tool { id: "simple-scan", kind: "scanner", program: "simple-scan", args: &[] },
    Tool { id: "skanpage", kind: "scanner", program: "skanpage", args: &[] },
    Tool { id: "skanlite", kind: "scanner", program: "skanlite", args: &[] },
    Tool { id: "gscan2pdf", kind: "scanner", program: "gscan2pdf", args: &[] },
    Tool { id: "xsane", kind: "scanner", program: "xsane", args: &[] },
];
const CUPS_WEB: &str = "cups-web";
const CUPS_WEB_URL: &str = "http://localhost:631/";

/// An installed desktop entry, for a module of a program that is present anyway.
fn has_entry(file: &str) -> bool {
    let own = env::var_os("XDG_DATA_HOME").map(PathBuf::from).filter(|path| path.is_absolute())
        .or_else(|| env::var_os("HOME").map(|home| Path::new(&home).join(".local/share")));
    let shared = env::var("XDG_DATA_DIRS").ok().filter(|dirs| !dirs.is_empty()).unwrap_or_else(|| "/usr/local/share:/usr/share".into());
    own.into_iter().chain(shared.split(':').map(PathBuf::from).filter(|path| path.is_absolute()))
        .any(|root| root.join("applications").join(file).is_file())
}

fn installed(tool: &Tool) -> Option<PathBuf> {
    let path = which(tool.program)?;
    (tool.id != "kde-printers" || has_entry("kcm_printer_manager.desktop")).then_some(path)
}

/// The CUPS web interface answers on this machine only; nothing remote is tried.
fn cups_web() -> bool {
    which("xdg-open").is_some() && ["127.0.0.1:631", "[::1]:631"].into_iter().filter_map(|address| address.parse::<SocketAddr>().ok())
        .any(|address| TcpStream::connect_timeout(&address, Duration::from_millis(300)).is_ok())
}

fn tools() -> Value {
    let mut rows: Vec<Value> = TOOLS.iter().filter(|tool| installed(tool).is_some())
        .map(|tool| json!({"id": tool.id, "kind": tool.kind})).collect();
    if cups_web() { rows.push(json!({"id": CUPS_WEB, "kind": "printer", "url": CUPS_WEB_URL})); }
    json!({"schemaVersion": SCHEMA, "tools": rows})
}

fn open_tool(id: &str) -> Reply<Value> {
    const MISSING: Refusal = refusal("printer-tool-missing", "이 도구를 찾지 못했습니다. 목록을 새로 고치세요.");
    let argv: Vec<String> = if id == CUPS_WEB {
        let opener = which("xdg-open").filter(|_| cups_web()).ok_or(MISSING)?;
        vec![opener.to_string_lossy().into_owned(), CUPS_WEB_URL.into()]
    } else {
        let tool = TOOLS.iter().find(|tool| tool.id == id).ok_or(refusal("printer-tool-invalid", "지원하지 않는 도구입니다."))?;
        let path = installed(tool).ok_or(MISSING)?;
        std::iter::once(path.to_string_lossy().into_owned()).chain(tool.args.iter().map(|arg| (*arg).to_owned())).collect()
    };
    hand_off(&argv).map_err(|_| refusal("printer-tool-open-failed", "도구를 열지 못했습니다. 배포판 설정에서 직접 여세요."))?;
    Ok(json!({"requested": true}))
}

// ---- scanners ---------------------------------------------------------------------------

/// Device, vendor, model and type, tab-separated: unambiguous unlike `scanimage -L`.
const SCAN_FORMAT: &str = "%d\t%v\t%m\t%t%n";

fn scanners() -> Reply<Value> {
    match run("scanimage", &["-f", SCAN_FORMAT], SCAN_LIMIT) {
        Ran::Missing => Err(refusal("sane-missing", "스캐너 도구(SANE scanimage)가 설치되어 있지 않습니다.")),
        Ran::Unfinished => Err(refusal("scanners-timeout", "스캐너 찾기가 제때 끝나지 않았습니다. 다시 시도하세요.")),
        Ran::Exited(0, text) => Ok(json!({"schemaVersion": SCHEMA, "scanners": parse_scanners(&text).iter().map(|scanner| json!({
            "device": scanner.device, "vendor": scanner.vendor, "model": scanner.model, "type": scanner.kind,
        })).collect::<Vec<_>>()})),
        Ran::Exited(..) => Err(refusal("scanners-unreadable", "스캐너 목록을 읽지 못했습니다. 다시 시도하세요.")),
    }
}

// ---- dispatch -----------------------------------------------------------------------------

/// None for anything that is not exactly one known request.
pub(super) fn dispatch(args: &[&str]) -> Option<Reply<Value>> {
    Some(match *args {
        ["printers"] => printers(),
        ["printer-cancel-job", id] => cancel_job(id),
        ["printer-test-page", name] => test_page(name),
        ["printer-tool-open", id] => open_tool(id),
        ["printer-tools"] => Ok(tools()),
        ["scanners"] => scanners(),
        _ => return None,
    })
}

#[cfg(test)]
#[path = "printers_tests.rs"]
mod tests;
