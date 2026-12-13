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
#[path = "printers_tests.rs"]
mod tests;
