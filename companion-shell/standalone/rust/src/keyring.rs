// SPDX-License-Identifier: MIT
//! `--helper keyring-status` and `--helper keyring-lock ID --confirm`: whether
//! a Secret Service answers on the session bus, its collections and which of
//! them are locked. No item, attribute or secret is read for these two, and no
//! collection is created, deleted or unlocked by them.
//!
//! `keyring-items`, `keyring-store` and `keyring-delete` work only on
//! Marshmallow's own items (keyring_items.rs decides; `Bus` below only asks).
//! A secret comes from stdin and goes on stdin to libsecret's `secret-tool`,
//! which talks to the service over an encrypted session; it never crosses the
//! bus from here and is never read back. A locked collection is opened only by
//! the service's own prompt.
use super::{accounts::activatable, shell_helpers::{hidden, on_bus, refusal, run_tool, Refusal, Reply}, storage::Patient, unique_owner};
use futures_util::StreamExt;
use items::{Answer, Details, Fault, Found, ItemId, PromptEnd, Secret, Target, ToolEnd, ToolPlan, Vault};
use serde_json::{json, Value};
use std::{collections::{HashMap, HashSet}, fs::File, future::Future, io::{self, Write},
          os::{fd::{AsFd, AsRawFd, FromRawFd, OwnedFd}, unix::{fs::MetadataExt, process::CommandExt}},
          path::Path, process::{Command, Stdio}, time::{Duration, Instant}};
use tokio::{runtime::Runtime, time::timeout};
use zbus::{message::Type, Connection, MatchRule, MessageStream, Proxy, zvariant::{OwnedObjectPath, OwnedValue}};

#[path = "keyring_items.rs"]
mod items;

const SECRETS: &str = "org.freedesktop.secrets";
const SECRETS_PATH: &str = "/org/freedesktop/secrets";
const SERVICE: &str = "org.freedesktop.Secret.Service";
const COLLECTION: &str = "org.freedesktop.Secret.Collection";
const PROMPT: &str = "org.freedesktop.Secret.Prompt";
const ITEM_INTERFACE: &str = "org.freedesktop.Secret.Item";
const PROPERTIES: &str = "org.freedesktop.DBus.Properties";
const PREFIX: &str = "/org/freedesktop/secrets/collection/";
const MAX_COLLECTIONS: usize = 64;
const ABSENT: Refusal = refusal("keyring-unavailable", "키 저장소 서비스가 실행 중이 아닙니다.");
const UNCONFIRMED: Refusal = refusal("keyring-unconfirmed", "키 저장소 상태를 확인하지 못했습니다. 다시 확인하세요.");
const CALL_LIMIT: Duration = Duration::from_secs(4);
const WRITE_LIMIT: Duration = Duration::from_secs(10);
/// Long enough to type a keyring password into the service's own prompt.
const PROMPT_LIMIT: Duration = Duration::from_secs(120);
/// All calls of one request between prompts; a hung service cannot hold it longer.
const REQUEST_BUDGET: Duration = Duration::from_secs(30);
const SECRET_WAIT: Duration = Duration::from_secs(10);
/// The store tool may wait on the service's own prompt meanwhile; killed after this.
const TOOL_LIMIT: Duration = PROMPT_LIMIT;
/// Output beyond this is not a message worth reading.
const TOOL_OUTPUT: usize = 64 * 1024;
const LOCK_UNCONFIRMED: Refusal = refusal("keyring-lock-unconfirmed", "잠금 결과를 확인하지 못했습니다. 다시 확인하세요.");

#[derive(Clone, Debug, PartialEq)]
struct Collection { id: String, label: String, locked: bool }

type Observed = (Vec<Collection>, Option<String>);

/// One object path segment: ASCII letters, digits and underscores.
fn valid_id(id: &str) -> bool { (1..=255).contains(&id.len()) && id.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'_') }

fn collection_id(path: &str) -> Option<&str> { path.strip_prefix(PREFIX).filter(|id| valid_id(id)) }

/// Display text only; an empty or invisible label shows the id.
fn label(text: &str, id: &str) -> String {
    let text: String = text.chars().map(|c| if hidden(c) { ' ' } else { c }).collect();
    let text: String = text.trim().chars().take(128).collect();
    if text.is_empty() { id.to_owned() } else { text }
}

/// "locked" or "unlocked" follow the default collection; "no-default" when
/// no collection is the default one. "absent" comes from `absent`.
fn status(collections: &[Collection], default: Option<&str>) -> Value {
    let chosen = default.and_then(|id| collections.iter().find(|row| row.id == id));
    let state = match chosen { Some(row) if row.locked => "locked", Some(_) => "unlocked", None => "no-default" };
    let rows: Vec<Value> = collections.iter().map(|row| json!({
        "id": row.id, "label": row.label, "locked": row.locked, "default": chosen.is_some_and(|chosen| chosen.id == row.id),
    })).collect();
    json!({"state": state, "default": chosen.map(|row| row.id.as_str()), "collections": rows})
}

fn absent(activatable: bool) -> Value {
    json!({"state": "absent", "default": null, "collections": [], "activatable": activatable})
}

// Plain calls, never cached properties: each reply is a fresh observation.
async fn get(conn: &Connection, owner: &str, path: &str, interface: &str, name: &str) -> zbus::Result<OwnedValue> {
    Proxy::new(conn, owner, path, PROPERTIES).await?.call("Get", &(interface, name)).await
}

/// Every collection's label and lock state and the default alias; None for anything unexpected.
async fn read(conn: &Connection, owner: &str) -> zbus::Result<Option<Observed>> {
    let Ok(paths) = Vec::<OwnedObjectPath>::try_from(get(conn, owner, SECRETS_PATH, SERVICE, "Collections").await?) else { return Ok(None) };
    if paths.len() > MAX_COLLECTIONS { return Ok(None); }
    let (mut collections, mut seen) = (Vec::new(), HashSet::new());
    for path in &paths {
        let Some(id) = collection_id(path.as_str()).filter(|id| seen.insert(*id)) else { return Ok(None) };
        let text = String::try_from(get(conn, owner, path.as_str(), COLLECTION, "Label").await?);
        let locked = bool::try_from(get(conn, owner, path.as_str(), COLLECTION, "Locked").await?);
        let (Ok(text), Ok(locked)) = (text, locked) else { return Ok(None) };
        collections.push(Collection { label: label(&text, id), id: id.to_owned(), locked });
    }
    let service = Proxy::new(conn, owner, SECRETS_PATH, SERVICE).await?;
    let alias: OwnedObjectPath = service.call("ReadAlias", &("default",)).await?;
    let default = match alias.as_str() {
        "/" => None,
        path => match collection_id(path) { Some(id) => Some(id.to_owned()), None => return Ok(None) },
    };
    collections.sort_by(|a, b| a.id.cmp(&b.id));
    Ok(Some((collections, default)))
}

async fn observe(conn: &Connection, owner: &str) -> Option<Observed> {
    timeout(Duration::from_secs(4), read(conn, owner)).await.ok()?.ok()?
}

pub(super) fn keyring_status() -> Reply<Value> {
    on_bus(Duration::from_secs(8), async {
        let conn = Connection::session().await?;
        let Some(owner) = unique_owner(&conn, SECRETS).await? else {
            // Never started just to look: a new service may create a keyring or ask for a password.
            return Ok(Some(absent(activatable(&conn, SECRETS).await.unwrap_or(false))));
        };
        Ok(observe(&conn, &owner).await.map(|(collections, default)| status(&collections, default.as_deref())))
    }).flatten().ok_or(UNCONFIRMED)
}

/// Lock one collection the user saw; the result is read back, never assumed.
async fn lock_collection(conn: &Connection, owner: &str, id: &str) -> Reply<Value> {
    let (before, default) = observe(conn, owner).await.ok_or(UNCONFIRMED)?;
    let target = before.iter().find(|row| row.id == id)
        .ok_or(refusal("keyring-changed", "키 저장소 목록이 바뀌었습니다. 다시 확인하세요."))?;
    if target.locked { return Ok(status(&before, default.as_deref())); }
    let path = OwnedObjectPath::try_from(format!("{PREFIX}{id}")).map_err(|_| UNCONFIRMED)?;
    let request = async {
        let service = Proxy::new(conn, owner, SECRETS_PATH, SERVICE).await?;
        service.call::<_, _, (Vec<OwnedObjectPath>, OwnedObjectPath)>("Lock", &(vec![path],)).await
    };
    let answered = timeout(Duration::from_secs(8), request).await.ok().and_then(Result::ok);
    if let Some((_, prompt)) = answered.as_ref().filter(|(_, prompt)| prompt.as_str() != "/") {
        // A lock that needs the service's prompt is not carried out from here.
        let dismiss = async { Proxy::new(conn, owner, prompt.as_str(), PROMPT).await?.call::<_, _, ()>("Dismiss", &()).await };
        let _ = timeout(Duration::from_secs(2), dismiss).await;
        return Err(refusal("keyring-lock-prompt", "키 저장소가 잠그기 전에 확인을 요구합니다. 키 저장소 앱에서 잠그세요."));
    }
    let after = observe(conn, owner).await;
    // A restarted service is a different one: its answer says nothing about this request.
    let now = timeout(Duration::from_secs(4), unique_owner(conn, SECRETS)).await.ok().and_then(Result::ok).flatten();
    let Some((after, default)) = after.filter(|_| now.as_deref() == Some(owner)) else { return Err(LOCK_UNCONFIRMED) };
    let value = status(&after, default.as_deref());
    if after.iter().any(|row| row.id == id && row.locked) { return Ok(value); }
    // The service accepted the request but the collection still reads as open.
    let failed = if answered.is_some() { LOCK_UNCONFIRMED }
        else { refusal("keyring-lock-failed", "키 저장소를 잠그지 못했습니다. 키 저장소 앱에서 확인하세요.") };
    Err(Refusal { value: Some(value), ..failed })
}

pub(super) fn keyring_lock(id: &str) -> Reply<Value> {
    if !valid_id(id) { return Err(refusal("keyring-collection", "지원하지 않는 키 저장소 항목입니다.")); }
    on_bus(Duration::from_secs(25), async {
        let conn = Connection::session().await?;
        let Some(owner) = unique_owner(&conn, SECRETS).await? else { return Ok(Err(ABSENT)) };
        Ok(lock_collection(&conn, &owner, id).await)
    }).unwrap_or(Err(UNCONFIRMED))
}

// ---- Marshmallow's own items -------------------------------------------------------

/// The running Secret Service, pinned to the owner that answered first.
struct Bus { runtime: Runtime, conn: Connection, owner: String, until: Instant }

impl Bus {
    /// Some(None) when no service runs (it is never started here); None when
    /// the session bus could not be asked.
    fn connect() -> Option<Option<Bus>> {
        let runtime = tokio::runtime::Builder::new_current_thread().enable_all().build().ok()?;
        let (conn, owner) = runtime.block_on(async {
            let conn = timeout(CALL_LIMIT, Connection::session()).await.ok()?.ok()?;
            let owner = timeout(CALL_LIMIT, unique_owner(&conn, SECRETS)).await.ok()?.ok()?;
            Some((conn, owner))
        })?;
        Some(owner.map(|owner| Bus { runtime, conn, owner, until: Instant::now() + REQUEST_BUDGET }))
    }

    fn run<T>(&self, limit: Duration, work: impl Future<Output = zbus::Result<T>>) -> Result<T, Fault> {
        let limit = limit.min(self.until.saturating_duration_since(Instant::now()));
        if limit.is_zero() { return Err(Fault::Unanswered); }
        match self.runtime.block_on(timeout(limit, work)) {
            Ok(Ok(value)) => Ok(value),
            Ok(Err(zbus::Error::MethodError(name, _, _))) => Err(items::fault(name.as_str())),
            _ => Err(Fault::Unanswered),
        }
    }

    /// One plain method call on the pinned owner; nothing is cached.
    fn call<B, R>(&self, path: &str, interface: &str, method: &str, body: &B, limit: Duration) -> Result<R, Fault>
    where
        B: serde::Serialize + zbus::zvariant::DynamicType,
        R: for<'d> zbus::zvariant::DynamicDeserialize<'d>,
    {
        let (conn, owner) = (&self.conn, self.owner.as_str());
        self.run(limit, async move { Proxy::new(conn, owner, path, interface).await?.call(method, body).await })
    }

    fn lock_call(&self, method: &str, collection: &str) -> Result<Answer, Fault> {
        let path = OwnedObjectPath::try_from(format!("{PREFIX}{collection}")).map_err(|_| Fault::Unanswered)?;
        let (_, prompt): (Vec<OwnedObjectPath>, OwnedObjectPath) = self.call(SECRETS_PATH, SERVICE, method, &(vec![path],), CALL_LIMIT)?;
        Ok(items::answer(prompt.as_str()))
    }
}

/// A regular executable file that only root can change.
fn trusted(path: &Path) -> bool {
    path.metadata().is_ok_and(|info| info.is_file() && info.uid() == 0 && info.mode() & 0o111 != 0 && info.mode() & 0o022 == 0)
}

/// A pipe that already holds the whole secret and is closed for writing, so
/// nothing here waits on the child. A pipe holds at least one page, which
/// SECRET_MAX fits; a write that would block fails instead.
fn filled_pipe(bytes: &[u8]) -> io::Result<OwnedFd> {
    let mut fds: [libc::c_int; 2] = [-1; 2];
    // SAFETY: room for the two descriptors pipe2 writes.
    if unsafe { libc::pipe2(fds.as_mut_ptr(), libc::O_CLOEXEC) } != 0 { return Err(io::Error::last_os_error()); }
    // SAFETY: both descriptors are new and owned only here.
    let (read, write) = unsafe { (OwnedFd::from_raw_fd(fds[0]), OwnedFd::from_raw_fd(fds[1])) };
    // SAFETY: F_SETFL takes integer status flags for this live descriptor.
    if unsafe { libc::fcntl(write.as_raw_fd(), libc::F_SETFL, libc::O_NONBLOCK) } != 0 { return Err(io::Error::last_os_error()); }
    File::from(write).write_all(bytes)?;
    Ok(read)
}

/// The one program this helper runs: the plan's fixed program and arguments,
/// only the plan's environment, the secret on stdin alone, its messages on the
/// pipe run_tool reads, and a kill at the deadline.
fn run_store_tool(plan: &ToolPlan, secret: &Secret, limit: Duration) -> Option<(i32, Vec<u8>)> {
    let input = filled_pipe(secret.bytes()).ok()?;
    let mut command = Command::new(&plan.program);
    command.args(&plan.args).env_clear().envs(plan.env.iter().map(|(name, value)| (*name, value))).stdin(Stdio::from(input));
    // SAFETY: dup2 is async-signal-safe. Pre-exec hooks run after stdio is
    // set up, so stderr joins the stdout pipe.
    unsafe {
        command.pre_exec(|| if libc::dup2(libc::STDOUT_FILENO, libc::STDERR_FILENO) == -1 { Err(io::Error::last_os_error()) } else { Ok(()) });
    }
    run_tool(command, limit, TOOL_OUTPUT)
}

/// Show the service's own prompt and wait for its Completed signal:
/// Some(dismissed), or None when nobody answered in time.
async fn wait_prompt(conn: &Connection, owner: &str, prompt: &str) -> zbus::Result<Option<bool>> {
    // Subscribe before asking, so a quick answer cannot be missed.
    let rule = MatchRule::builder().msg_type(Type::Signal).sender(owner)?.path(prompt)?
        .interface(PROMPT)?.member("Completed")?.build();
    let mut completed = MessageStream::for_match_rule(rule, conn, Some(4)).await?;
    Proxy::new(conn, owner, prompt, PROMPT).await?.call::<_, _, ()>("Prompt", &("",)).await?;
    let Ok(Some(message)) = timeout(PROMPT_LIMIT, completed.next()).await else { return Ok(None) };
    let (dismissed, _) = message?.body().deserialize::<(bool, OwnedValue)>()?;
    Ok(Some(dismissed))
}

impl Vault for Bus {
    fn default_collection(&mut self) -> Result<Option<String>, Fault> {
        let alias: OwnedObjectPath = self.call(SECRETS_PATH, SERVICE, "ReadAlias", &("default",), CALL_LIMIT)?;
        match alias.as_str() {
            "/" => Ok(None),
            path => collection_id(path).map(|id| Some(id.to_owned())).ok_or(Fault::Unanswered),
        }
    }

    fn locked(&mut self, collection: &str) -> Result<bool, Fault> {
        let value: OwnedValue = self.call(&format!("{PREFIX}{collection}"), PROPERTIES, "Get", &(COLLECTION, "Locked"), CALL_LIMIT)?;
        bool::try_from(value).map_err(|_| Fault::Unanswered)
    }

    fn search(&mut self, attributes: &[(&str, &str)]) -> Result<Found, Fault> {
        let query: HashMap<&str, &str> = attributes.iter().copied().collect();
        let (unlocked, locked): (Vec<OwnedObjectPath>, Vec<OwnedObjectPath>) =
            self.call(SECRETS_PATH, SERVICE, "SearchItems", &(query,), CALL_LIMIT)?;
        fn paths(list: &[OwnedObjectPath]) -> Vec<&str> { list.iter().map(|path| path.as_str()).collect() }
        items::found(&paths(&unlocked), &paths(&locked))
    }

    /// Never the secret value: only the label, two attributes and the creation time.
    fn describe(&mut self, item: &ItemId) -> Details {
        let path = item.path();
        let read = |name: &str| self.call::<_, OwnedValue>(&path, PROPERTIES, "Get", &(ITEM_INTERFACE, name), CALL_LIMIT).ok();
        let mut attributes = read("Attributes").and_then(|value| HashMap::<String, String>::try_from(value).ok());
        let mut take = |key: &str| attributes.as_mut().and_then(|pairs| pairs.remove(key));
        Details {
            label: read("Label").and_then(|value| String::try_from(value).ok()),
            created: read("Created").and_then(|value| u64::try_from(value).ok()),
            schema: take(items::SCHEMA_KEY),
            purpose: take(items::PURPOSE_KEY),
        }
    }

    fn unlock(&mut self, collection: &str) -> Result<Answer, Fault> { self.lock_call("Unlock", collection) }

    fn lock(&mut self, collection: &str) -> Result<Answer, Fault> { self.lock_call("Lock", collection) }

    fn can_write(&mut self) -> bool { items::find_tool(&items::TOOL_DIRS, trusted).is_some() }

    fn write(&mut self, label: &str, attributes: &[(&str, &str)], secret: &Secret) -> ToolEnd {
        let Some(program) = items::find_tool(&items::TOOL_DIRS, trusted) else { return ToolEnd::Failed };
        // Only the bus names in TOOL_ENV are read, and only to be passed on.
        let plan = items::tool_plan(&program, label, attributes, |name| std::env::var_os(name));
        let ran = run_store_tool(&plan, secret, TOOL_LIMIT);
        // Time the user spent in a prompt the tool waited on does not count against the calls after it.
        self.until = Instant::now() + REQUEST_BUDGET;
        items::tool_end(ran.as_ref().map(|(code, output)| (*code, output.as_slice())), secret)
    }

    fn delete(&mut self, item: &ItemId) -> Result<Answer, Fault> {
        let prompt: OwnedObjectPath = self.call(&item.path(), ITEM_INTERFACE, "Delete", &(), WRITE_LIMIT)?;
        Ok(items::answer(prompt.as_str()))
    }

    fn prompt(&mut self, prompt: &str) -> PromptEnd {
        let waited = self.runtime.block_on(timeout(PROMPT_LIMIT + CALL_LIMIT * 2, wait_prompt(&self.conn, &self.owner, prompt)));
        // The user's time in the prompt does not count against the calls around it.
        self.until = Instant::now() + REQUEST_BUDGET;
        match waited {
            Ok(Ok(Some(false))) => PromptEnd::Completed,
            Ok(Ok(Some(true))) => PromptEnd::Dismissed,
            // Unanswered or never shown: withdraw it so it cannot act later.
            _ => { self.dismiss(prompt); PromptEnd::Failed }
        }
    }

    fn dismiss(&mut self, prompt: &str) {
        let _ = self.call::<_, ()>(prompt, PROMPT, "Dismiss", &(), Duration::from_secs(2));
    }

    fn same_service(&mut self) -> bool {
        matches!(self.run(CALL_LIMIT, unique_owner(&self.conn, SECRETS)), Ok(Some(owner)) if owner == self.owner)
    }
}

/// The secret arrives on the shell's private stdin pipe, never in argv
/// (visible in /proc) or the environment, and never from a terminal.
fn stdin_secret() -> Option<Secret> {
    // SAFETY: isatty only inspects the descriptor.
    if unsafe { libc::isatty(libc::STDIN_FILENO) } == 1 { return None; }
    // A private unbuffered handle: std's stdin would keep a buffered copy.
    let file = File::from(io::stdin().as_fd().try_clone_to_owned().ok()?);
    items::read_secret(&mut Patient { file, until: Instant::now() + SECRET_WAIT })
}

/// One request against the running service; `absent` answers when none runs.
fn on_vault(absent: Reply<Value>, work: impl FnOnce(&mut Bus) -> Reply<Value>) -> Reply<Value> {
    match Bus::connect() {
        Some(Some(mut bus)) => work(&mut bus),
        Some(None) => absent,
        None => Err(UNCONFIRMED),
    }
}

/// Marshmallow's items only: label, purpose, creation time and lock state.
pub(super) fn keyring_items(purpose: Option<&str>) -> Reply<Value> {
    if purpose.is_some_and(|purpose| !items::valid_purpose(purpose)) { return Err(items::PURPOSE); }
    // Never started just to look: a new service may create a keyring or ask for a password.
    on_vault(Ok(items::absent()), |bus| items::list(bus, purpose))
}

pub(super) fn keyring_store(purpose: &str, label: &str, replace: bool) -> Reply<Value> {
    if !items::valid_purpose(purpose) { return Err(items::PURPOSE); }
    if !items::valid_label(label) { return Err(items::LABEL); }
    let secret = stdin_secret().ok_or(items::SECRET_INPUT)?;
    on_vault(Err(ABSENT), |bus| items::store(bus, purpose, label, secret, replace))
}

pub(super) fn keyring_delete(item: &str) -> Reply<Value> {
    let item = ItemId::parse(item).ok_or(items::ITEM)?;
    on_vault(Err(ABSENT), |bus| items::delete(bus, &Target::Item(item)))
}

pub(super) fn keyring_delete_purpose(purpose: &str) -> Reply<Value> {
    if !items::valid_purpose(purpose) { return Err(items::PURPOSE); }
    on_vault(Err(ABSENT), |bus| items::delete(bus, &Target::Purpose(purpose)))
}

#[cfg(test)]
#[path = "keyring_tests.rs"]
mod tests;
