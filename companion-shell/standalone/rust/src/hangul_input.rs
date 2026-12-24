// SPDX-License-Identifier: MIT
//! `--helper hangul-input status|add|restore|start`: whether Korean can be
//! typed in this session, and the changes the guide offers.
//!
//! `status` only reads. `add EXPECTED` appends the `hangul` engine to fcitx5's
//! current group through fcitx5's own controller, and `restore EXPECTED` takes
//! that one row back out. EXPECTED is `{"group": name, "ids": [id, ...]}` as
//! `status` reported it: a group that changed since is left alone. Existing
//! rows are never removed or reordered. `start` runs the installed
//! `fcitx5 -d` for this session when fcitx5 is not running and no other input
//! method is in charge, and waits for it to answer; it changes nothing that
//! lasts beyond the session. Nothing else is started and no package is
//! installed. The group name is the user's own text; it is returned to the
//! shell for that comparison only and belongs in no log or report.
use super::{shell_helpers::{home, refusal, which, Refusal, Reply}, unique_owner};
use serde_json::{json, Value};
use std::{env, fs::{self, File}, io::Read, os::unix::process::CommandExt, path::PathBuf, process::{Command, Stdio},
    time::{Duration, Instant}};
use tokio::time::{sleep, timeout};
use zbus::{zvariant::DynamicType, Connection, Message};

#[path = "hangul_plan.rs"]
mod plan;
use plan::{can_add, configured, decide, ids, other_framework, same_ids, trigger_keys, unique_ids, valid_entries, valid_group,
           valid_layout, with_engine, without_engine, Entry, Framework, Group, Seen, Undo, ENGINE};

const FCITX: &str = "org.fcitx.Fcitx5";
const IBUS: &str = "org.freedesktop.IBus";
const CONTROLLER_PATH: &str = "/controller";
const CONTROLLER: &str = "org.fcitx.Fcitx.Controller1";
const ANSWER: Duration = Duration::from_secs(3);
/// Within the shell's own limit for one request, even if every call stalls.
const TOTAL: Duration = Duration::from_secs(10);
/// How long a started fcitx5 gets until its list can be read, and how often
/// that is looked at. Well inside `TOTAL`.
const START_WAIT: Duration = Duration::from_secs(5);
const START_POLL: Duration = Duration::from_millis(250);
const MAX_REQUEST: usize = 32 * 1024;
const MAX_CONFIG: u64 = 64 * 1024;

const UNSUPPORTED: Refusal = refusal("unsupported", "독립 세션에서만 확인할 수 있어요.");
const BAD_REQUEST: Refusal = refusal("hangul-request", "요청을 처리하지 못했어요. 다시 확인해 주세요.");
const NO_BUS: Refusal = refusal("hangul-bus", "세션 버스에 연결하지 못했어요. 잠시 뒤 다시 확인해 주세요.");
const NOT_RUNNING: Refusal = refusal("hangul-framework", "Fcitx5가 실행되고 있지 않아요. 다시 확인해 주세요.");
const UNREAD: Refusal = refusal("hangul-unread", "입력기 목록을 읽지 못했어요. 다시 확인해 주세요.");
const CHANGED: Refusal = refusal("hangul-changed", "그 사이 입력기 목록이 바뀌었어요. 다시 확인해 주세요.");
const NO_ENGINE: Refusal = refusal("hangul-engine-missing", "한글 엔진(fcitx5-hangul)을 찾지 못했어요. 패키지를 설치한 뒤 다시 로그인해 주세요.");
const NOT_ADDABLE: Refusal = refusal("hangul-not-addable", "이 입력기 목록에는 자동으로 추가할 수 없어요. Fcitx5 설정에서 직접 추가해 주세요.");
const NOT_WRITTEN: Refusal = refusal("hangul-write", "입력기 목록을 바꾸지 못했어요. Fcitx5 설정에서 직접 바꿔 주세요.");
const UNCONFIRMED: Refusal = refusal("hangul-unconfirmed", "바뀐 결과를 확인하지 못했어요. 다시 확인해 주세요.");
const OTHER: Refusal = refusal("hangul-other-framework", "다른 입력기를 쓰고 있어서 Fcitx5를 켜지 않았어요.");
const NOT_INSTALLED: Refusal = refusal("hangul-not-installed", "Fcitx5가 설치되어 있지 않아요. 설치한 뒤 다시 확인해 주세요.");
const NOT_STARTED: Refusal = refusal("hangul-start", "Fcitx5를 켜지 못했어요. 로그아웃했다가 다시 로그인해 보세요.");

/// The group the shell showed when the user tapped.
#[derive(Clone, Debug, PartialEq, Eq)]
struct Expected { group: String, ids: Vec<String> }

#[derive(Clone, Debug, PartialEq, Eq)]
enum Request { Status, Add(Expected), Restore(Expected), Start }

/// Exactly `{"group": name, "ids": [id, ...]}`, each part as `status` would report it.
fn expected(raw: &str) -> Option<Expected> {
    if raw.len() > MAX_REQUEST { return None; }
    let value: Value = serde_json::from_str(raw).ok()?;
    let fields = value.as_object().filter(|fields| fields.len() == 2)?;
    let group = fields.get("group")?.as_str().filter(|name| valid_group(name))?;
    let ids: Vec<String> = fields.get("ids")?.as_array()?.iter().map(|id| id.as_str().map(str::to_owned)).collect::<Option<_>>()?;
    unique_ids(&ids).then(|| Expected { group: group.to_owned(), ids })
}

/// None for anything that is not one of the four requests.
fn parse(args: &[&str]) -> Option<Reply<Request>> {
    Some(match *args {
        ["hangul-input", "status"] => Ok(Request::Status),
        ["hangul-input", "start"] => Ok(Request::Start),
        ["hangul-input", "add", raw] => expected(raw).map(Request::Add).ok_or(BAD_REQUEST),
        ["hangul-input", "restore", raw] => expected(raw).map(Request::Restore).ok_or(BAD_REQUEST),
        _ => return None,
    })
}

/// What this process itself can see, without the bus.
struct Local { installed: bool, modules: [String; 3], keys: Option<Vec<String>> }

impl Local {
    fn read() -> Self {
        let modules = ["GTK_IM_MODULE", "QT_IM_MODULE", "XMODIFIERS"].map(|name| env::var(name).unwrap_or_default());
        Self { installed: which("fcitx5").is_some(), modules, keys: toggle_keys() }
    }
}

/// The switch keys in the user's own fcitx5 settings, if the file lists them.
fn toggle_keys() -> Option<Vec<String>> {
    let config = env::var_os("XDG_CONFIG_HOME").map(PathBuf::from).filter(|path| path.is_absolute())
        .or_else(|| home().map(|home| home.join(".config")))?.join("fcitx5/config");
    // A pipe or device with this name is never opened.
    if !fs::metadata(&config).is_ok_and(|info| info.is_file() && info.len() <= MAX_CONFIG) { return None; }
    let mut text = String::new();
    File::open(&config).ok()?.take(MAX_CONFIG + 1).read_to_string(&mut text).ok()?;
    if text.len() as u64 > MAX_CONFIG { return None; }
    trigger_keys(&text)
}

/// Why a call gave nothing.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Fault { Unanswered, Refused, Malformed }

/// fcitx5's controller at the one unique bus name that owned it when asked,
/// so a service that restarts meanwhile is never activated or mixed in.
struct Controller<'a> { conn: &'a Connection, owner: &'a str }

impl Controller<'_> {
    async fn request(&self, method: &str, body: &(impl serde::Serialize + DynamicType)) -> Result<Message, Fault> {
        match timeout(ANSWER, self.conn.call_method(Some(self.owner), CONTROLLER_PATH, Some(CONTROLLER), method, body)).await {
            Err(_) => Err(Fault::Unanswered),
            Ok(Err(_)) => Err(Fault::Refused),
            Ok(Ok(reply)) => Ok(reply),
        }
    }

    async fn call<T>(&self, method: &str, body: &(impl serde::Serialize + DynamicType)) -> Result<T, Fault>
    where T: serde::de::DeserializeOwned + zbus::zvariant::Type {
        let reply = self.request(method, body).await?;
        let body = reply.body();
        body.deserialize().map_err(|_| Fault::Malformed)
    }

    async fn group(&self) -> Result<Group, Fault> {
        let name: String = self.call("CurrentInputMethodGroup", &()).await?;
        if !valid_group(&name) { return Err(Fault::Malformed); }
        let (layout, entries): (String, Vec<Entry>) = self.call("InputMethodGroupInfo", &(&name,)).await?;
        if !valid_layout(&layout) || !valid_entries(&entries) { return Err(Fault::Malformed); }
        // One group's rows are never reported under another group's name.
        if self.call::<String>("CurrentInputMethodGroup", &()).await? != name { return Err(Fault::Malformed); }
        Ok(Group { name, layout, entries })
    }

    /// Whether fcitx5 itself lists the engine as installed.
    async fn available(&self) -> Result<bool, Fault> {
        let rows: Vec<(String, String, String, String, String, String, bool)> = self.call("AvailableInputMethods", &()).await?;
        Ok(rows.iter().any(|row| row.0 == ENGINE))
    }

    /// Replace the group's rows, keeping its name and default layout.
    async fn write(&self, group: &Group, entries: &Vec<Entry>) -> Result<(), Fault> {
        self.request("SetInputMethodGroupInfo", &(group.name.as_str(), group.layout.as_str(), entries)).await.map(|_| ())
    }
}

/// The unique owner of a bus name: Ok(None) when it has none, Err when unknown.
async fn owner_of(conn: &Connection, name: &str) -> Result<Option<String>, ()> {
    match timeout(ANSWER, unique_owner(conn, name)).await {
        Ok(Ok(owner)) => Ok(owner),
        _ => Err(()),
    }
}

/// One consistent read, and the owner it was read from while fcitx5 runs.
async fn observe(conn: &Connection, local: &Local) -> (Seen, Option<String>) {
    let owner = match owner_of(conn, FCITX).await {
        Err(()) => return (Seen::unknown(), None),
        Ok(None) => {
            let ibus = matches!(owner_of(conn, IBUS).await, Ok(Some(_)));
            let modules = [local.modules[0].as_str(), local.modules[1].as_str(), local.modules[2].as_str()];
            return (Seen { framework: Framework::NotRunning, other: other_framework(&modules, ibus), ..Seen::unknown() }, None);
        }
        Ok(Some(owner)) => owner,
    };
    let controller = Controller { conn, owner: &owner };
    let group = controller.group().await.ok();
    let available = match group { Some(_) => controller.available().await.ok(), None => None };
    // Rows read from a service that was replaced meanwhile describe nothing.
    if owner_of(conn, FCITX).await != Ok(Some(owner.clone())) { return (Seen::unknown(), None); }
    (Seen { framework: Framework::Running, other: false, group, available }, Some(owner))
}

fn report(seen: &Seen, local: &Local) -> Value {
    let group = seen.group.as_ref();
    let framework = match seen.framework { Framework::Running => "running", Framework::NotRunning => "not-running", Framework::Unknown => "unknown" };
    json!({"schema": 1, "state": decide(seen).name(), "framework": framework, "installed": local.installed,
        "configured": group.map(|group| configured(&group.entries)), "available": seen.available, "canAdd": can_add(seen),
        "group": group.map(|group| group.name.as_str()), "ids": group.map(|group| ids(&group.entries)),
        "toggleKeys": local.keys})
}

/// A refusal that also carries what is true now, so the shell can show it.
fn with_status(refusal: Refusal, seen: &Seen, local: &Local) -> Refusal {
    Refusal { value: Some(json!({"status": report(seen, local)})), ..refusal }
}

/// The running controller and its group, or why nothing may be written.
fn writable<'a>(seen: &'a Seen, owner: Option<&'a str>) -> Reply<(&'a str, &'a Group)> {
    match (seen.framework, owner, seen.group.as_ref()) {
        (Framework::Running, Some(owner), Some(group)) => Ok((owner, group)),
        (Framework::NotRunning, ..) => Err(NOT_RUNNING),
        _ => Err(UNREAD),
    }
}

/// Write `next` and look again: the answer may be lost after the change was made.
async fn replace(conn: &Connection, owner: &str, group: &Group, next: &Vec<Entry>, wanted: &[String], local: &Local) -> Reply<Seen> {
    let written = Controller { conn, owner }.write(group, next).await;
    let (after, _) = observe(conn, local).await;
    if after.group.as_ref().is_some_and(|now| now.name == group.name && same_ids(&now.entries, wanted)) { return Ok(after); }
    Err(with_status(if written == Err(Fault::Refused) { NOT_WRITTEN } else { UNCONFIRMED }, &after, local))
}

async fn add(conn: &Connection, expected: &Expected, local: &Local) -> Reply<Value> {
    let (seen, owner) = observe(conn, local).await;
    let (owner, group) = writable(&seen, owner.as_deref())?;
    if group.name != expected.group || !same_ids(&group.entries, &expected.ids) { return Err(with_status(CHANGED, &seen, local)); }
    if configured(&group.entries) { return Ok(json!({"added": false, "undo": null, "status": report(&seen, local)})); }
    match seen.available {
        Some(true) => (),
        Some(false) => return Err(with_status(NO_ENGINE, &seen, local)),
        None => return Err(UNREAD),
    }
    let next = with_engine(&group.entries).ok_or(NOT_ADDABLE)?;
    let wanted: Vec<String> = next.iter().map(|(id, _)| id.clone()).collect();
    let after = replace(conn, owner, group, &next, &wanted, local).await?;
    Ok(json!({"added": true, "undo": {"group": expected.group, "ids": expected.ids}, "status": report(&after, local)}))
}

async fn restore(conn: &Connection, expected: &Expected, local: &Local) -> Reply<Value> {
    let (seen, owner) = observe(conn, local).await;
    let (owner, group) = writable(&seen, owner.as_deref())?;
    if group.name != expected.group { return Err(with_status(CHANGED, &seen, local)); }
    let rows = match without_engine(&group.entries, &expected.ids) {
        Undo::Rows(rows) => rows,
        Undo::Already => return Ok(json!({"restored": false, "status": report(&seen, local)})),
        Undo::Changed => return Err(with_status(CHANGED, &seen, local)),
    };
    let after = replace(conn, owner, group, &rows, &expected.ids, local).await?;
    Ok(json!({"restored": true, "status": report(&after, local)}))
}

/// Runs the installed `fcitx5 -d`, the command the session starts it with at
/// login, which puts itself in the background at once. It gets this
/// session's environment, without what belongs to one launch only, and a
/// process group of its own so that it outlives this helper. True when it
/// could be run at all; whether fcitx5 came up is seen on the bus.
fn launch_fcitx() -> bool {
    let Some(program) = which("fcitx5") else { return false; };
    Command::new(program).arg("-d")
        .env_remove("WAYLAND_SOCKET").env_remove("XDG_ACTIVATION_TOKEN").env_remove("DESKTOP_STARTUP_ID")
        .stdin(Stdio::null()).stdout(Stdio::null()).stderr(Stdio::null()).process_group(0).spawn().is_ok()
}

/// Switch fcitx5 on for this session and wait up to `wait` for its list.
/// `launch` is only called when fcitx5 is installed, is not running, and no
/// other input method is in charge: a second one beside it would take the
/// same keys.
async fn start(conn: &Connection, local: &Local, wait: Duration, launch: impl FnOnce() -> bool) -> Reply<Value> {
    let (seen, _) = observe(conn, local).await;
    match seen.framework {
        Framework::Running => return Ok(json!({"started": false, "status": report(&seen, local)})),
        Framework::Unknown => return Err(UNREAD),
        Framework::NotRunning => (),
    }
    if seen.other { return Err(with_status(OTHER, &seen, local)); }
    if !local.installed { return Err(with_status(NOT_INSTALLED, &seen, local)); }
    if !launch() { return Err(with_status(NOT_STARTED, &seen, local)); }
    let deadline = Instant::now() + wait;
    loop {
        let (after, _) = observe(conn, local).await;
        let running = matches!(after.framework, Framework::Running);
        // Its list can be read: it is up.
        if running && after.group.is_some() { return Ok(json!({"started": true, "status": report(&after, local)})); }
        if Instant::now() >= deadline {
            return match after.framework {
                // Its name alone means it started; the shell looks at the list again.
                Framework::Running => Ok(json!({"started": true, "status": report(&after, local)})),
                Framework::NotRunning => Err(with_status(NOT_STARTED, &after, local)),
                // The bus stopped answering: neither a start nor a failure was seen.
                Framework::Unknown => Err(UNCONFIRMED),
            };
        }
        sleep(START_POLL).await;
    }
}

async fn serve(conn: Option<&Connection>, request: &Request, local: &Local) -> Reply<Value> {
    let Some(conn) = conn else {
        // Without a bus nothing is known, and nothing is ever written or started.
        return match request { Request::Status => Ok(report(&Seen::unknown(), local)), _ => Err(NO_BUS) };
    };
    match request {
        Request::Status => Ok(report(&observe(conn, local).await.0, local)),
        Request::Add(expected) => add(conn, expected, local).await,
        Request::Restore(expected) => restore(conn, expected, local).await,
        Request::Start => start(conn, local, START_WAIT, launch_fcitx).await,
    }
}

fn run(request: Request) -> Reply<Value> {
    if env::var("MARSHMALLOW_STANDALONE").as_deref() != Ok("1") { return Err(UNSUPPORTED); }
    let runtime = tokio::runtime::Builder::new_current_thread().enable_all().build().map_err(|_| NO_BUS)?;
    let local = Local::read();
    runtime.block_on(async {
        let conn = timeout(ANSWER, Connection::session()).await.ok().and_then(Result::ok);
        match timeout(TOTAL, serve(conn.as_ref(), &request, &local)).await {
            Ok(reply) => reply,
            // A write may already be on its way: never call that a plain failure.
            Err(_) => Err(if request == Request::Status { UNREAD } else { UNCONFIRMED }),
        }
    })
}

pub(super) fn dispatch(args: &[&str]) -> Option<Reply<Value>> {
    Some(parse(args)?.and_then(run))
}

#[cfg(test)]
#[path = "hangul_input_tests.rs"]
mod tests;
