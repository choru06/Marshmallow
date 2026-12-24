// SPDX-License-Identifier: MIT
//! Marshmallow's own Secret Service items behind `keyring-items`,
//! `keyring-store` and `keyring-delete`. Items are found only by Marshmallow's
//! schema attribute, so another application's items are never listed, counted
//! or touched. A secret value is never read back: a store is confirmed by
//! finding the item again, not by comparing values. A locked collection is
//! opened only through the service's own prompt and locked again afterwards;
//! no password passes through here. The bus side lives in keyring.rs behind
//! `Vault`, so every decision below is tested against a fake service.
//!
//! The secret itself is never put on the bus in a plain (unencrypted) transfer session:
//! it goes on stdin to libsecret's `secret-tool`, which negotiates an
//! encrypted session with the service. Without that tool nothing is stored.
use super::{hidden, label as display, refusal, valid_id, Refusal, Reply, PREFIX, UNCONFIRMED};
use serde_json::{json, Value};
use std::{collections::BTreeSet, ffi::OsString, fmt, io::{self, Read}, path::{Path, PathBuf}};

pub(super) const SCHEMA_KEY: &str = "xdg:schema";
pub(super) const SCHEMA: &str = "org.marshmallow.Secret";
pub(super) const PURPOSE_KEY: &str = "purpose";
/// Largest secret accepted on stdin, in bytes.
pub(super) const SECRET_MAX: usize = 4096;
/// Items shown by one listing.
const MAX_ITEMS: usize = 64;
/// Search results beyond this are not an answer this helper can check.
const MAX_FOUND: usize = 1024;

pub(super) const PURPOSE: Refusal = refusal("keyring-purpose", "지원하지 않는 용도 이름입니다.");
pub(super) const LABEL: Refusal = refusal("keyring-label", "표시 이름은 1~128자이고 보이지 않는 문자 없이 써야 합니다.");
pub(super) const ITEM: Refusal = refusal("keyring-item", "지원하지 않는 항목 ID입니다.");
pub(super) const SECRET_INPUT: Refusal = refusal("keyring-secret-input", "저장할 값을 받지 못했습니다. 비어 있거나 너무 깁니다.");
const NO_DEFAULT: Refusal = refusal("keyring-no-default", "기본 키 저장소가 없습니다. 키 저장소 앱에서 기본 보관함을 정하세요.");
const LOCKED: Refusal = refusal("keyring-locked", "키 저장소가 잠겨 있어 바꾸지 못했습니다.");
const UNLOCK_DISMISSED: Refusal = refusal("keyring-unlock-dismissed", "잠금 해제를 취소했습니다. 아무것도 바꾸지 않았습니다.");
const UNLOCK_UNCONFIRMED: Refusal = refusal("keyring-unlock-unconfirmed", "잠금 해제 결과를 확인하지 못했습니다. 아무것도 바꾸지 않았습니다.");
const EXISTS: Refusal = refusal("keyring-exists", "같은 용도의 항목이 이미 있습니다. 바꾸려면 덮어쓰기를 확인하세요.");
const AMBIGUOUS: Refusal = refusal("keyring-ambiguous", "같은 용도의 항목이 여러 개이거나 다른 보관함에 있습니다. 항목을 골라 지운 뒤 다시 하세요.");
const STORE_DISMISSED: Refusal = refusal("keyring-store-dismissed", "저장을 취소했습니다.");
const STORE_REFUSED: Refusal = refusal("keyring-store-refused", "키 저장소가 저장을 거절했습니다.");
const STORE_FAILED: Refusal = refusal("keyring-store-failed", "저장 도구가 실패했습니다. 키 저장소 앱에서 확인하세요.");
const TOOL_MISSING: Refusal = refusal("keyring-store-tool-missing",
    "저장 도구(secret-tool)가 없어 저장하지 않았습니다. 배포판의 libsecret-tools(libsecret) 패키지를 설치하세요.");
const STORE_UNCONFIRMED: Refusal = refusal("keyring-store-unconfirmed", "저장 결과를 확인하지 못했습니다. 목록을 다시 확인하세요.");
const MISSING: Refusal = refusal("keyring-item-missing", "Marshmallow가 저장한 항목 중에 없습니다. 목록을 다시 확인하세요.");
const DELETE_DISMISSED: Refusal = refusal("keyring-delete-dismissed", "삭제를 취소했습니다.");
const DELETE_REFUSED: Refusal = refusal("keyring-delete-refused", "키 저장소가 삭제를 거절했습니다.");
const DELETE_FAILED: Refusal = refusal("keyring-delete-failed", "항목이 아직 남아 있습니다. 키 저장소 앱에서 확인하세요.");
const DELETE_UNCONFIRMED: Refusal = refusal("keyring-delete-unconfirmed", "삭제 결과를 확인하지 못했습니다. 목록을 다시 확인하세요.");

/// A secret that cannot be printed and is overwritten, spare capacity
/// included, when dropped.
pub(super) struct Secret(Vec<u8>);
impl Secret {
    pub(super) fn bytes(&self) -> &[u8] { &self.0 }
}
impl fmt::Debug for Secret {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result { f.write_str("Secret(<redacted>)") }
}
impl Drop for Secret {
    fn drop(&mut self) {
        let capacity = self.0.capacity();
        self.0.iter_mut().for_each(|byte| *byte = 0);
        self.0.resize(capacity, 0);
        std::hint::black_box(&self.0);
    }
}

/// Everything up to the end of input: 1..=SECRET_MAX bytes of UTF-8 without
/// NUL; one final newline is not part of the secret. Read a byte at a time
/// into a buffer that never grows, so no stray copy is left. A longer input is
/// refused, never cut.
pub(super) fn read_secret(input: &mut impl Read) -> Option<Secret> {
    let mut secret = Secret(Vec::with_capacity(SECRET_MAX + 1));
    let mut byte = [0u8; 1];
    let complete = loop {
        match input.read(&mut byte) {
            Ok(0) => break true,
            Ok(_) if secret.0.len() == SECRET_MAX + 1 => break false,
            Ok(_) => secret.0.push(byte[0]),
            Err(error) if error.kind() == io::ErrorKind::Interrupted => (),
            Err(_) => break false,
        }
    };
    byte[0] = 0;
    std::hint::black_box(&byte);
    if let Some(end) = secret.0.len().checked_sub(1).filter(|end| secret.0[*end] == b'\n') {
        secret.0[end] = 0;
        secret.0.truncate(end);
    }
    let usable = (1..=SECRET_MAX).contains(&secret.0.len()) && !secret.0.contains(&0) && std::str::from_utf8(&secret.0).is_ok();
    (complete && usable).then_some(secret)
}

/// A lowercase ASCII letter, then lowercase letters, digits and single
/// dashes; 1..=64 bytes, no trailing dash. Never an option for a parser.
pub(super) fn valid_purpose(text: &str) -> bool {
    (1..=64).contains(&text.len()) && text.starts_with(|c: char| c.is_ascii_lowercase()) && !text.ends_with('-')
        && !text.contains("--") && text.bytes().all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'-')
}

/// What the keyring app will show: 1..=128 characters, no control, invisible
/// or bidi characters, no outer spaces and no leading dash.
pub(super) fn valid_label(text: &str) -> bool {
    (1..=128).contains(&text.chars().count()) && text.trim() == text && !text.starts_with('-') && !text.chars().any(hidden)
}

/// "COLLECTION/ITEM": each one object path segment under the service's collections.
#[derive(Clone, Debug, PartialEq, Eq, PartialOrd, Ord)]
pub(super) struct ItemId { pub(super) collection: String, pub(super) item: String }
impl ItemId {
    pub(super) fn parse(text: &str) -> Option<Self> {
        let (collection, item) = text.split_once('/')?;
        (valid_id(collection) && valid_id(item)).then(|| Self { collection: collection.to_owned(), item: item.to_owned() })
    }
    pub(super) fn from_path(path: &str) -> Option<Self> { Self::parse(path.strip_prefix(PREFIX)?) }
    pub(super) fn path(&self) -> String { format!("{PREFIX}{}/{}", self.collection, self.item) }
    fn text(&self) -> String { format!("{}/{}", self.collection, self.item) }
}

/// Why a service call did not do what was asked.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(super) enum Fault { Locked, Missing, Refused, Unanswered }

/// What a D-Bus error name means here; anything unknown proves nothing.
pub(super) fn fault(name: &str) -> Fault {
    match name {
        "org.freedesktop.Secret.Error.IsLocked" => Fault::Locked,
        "org.freedesktop.Secret.Error.NoSuchObject" | "org.freedesktop.DBus.Error.UnknownObject" => Fault::Missing,
        "org.freedesktop.DBus.Error.AccessDenied" | "org.freedesktop.DBus.Error.AuthFailed"
        | "org.freedesktop.DBus.Error.InteractiveAuthorizationRequired" | "org.freedesktop.DBus.Error.NotSupported" => Fault::Refused,
        _ => Fault::Unanswered,
    }
}

/// A finished call, or the service's own prompt that must be shown first.
#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) enum Answer { Done, Prompt(String) }

/// The Secret Service names "no prompt" with the root path.
pub(super) fn answer(prompt: &str) -> Answer {
    if prompt == "/" { Answer::Done } else { Answer::Prompt(prompt.to_owned()) }
}

/// How a prompt ended; Failed covers an unanswered or unshowable prompt.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(super) enum PromptEnd { Completed, Dismissed, Failed }

/// Item paths a search returned, split by lock state.
#[derive(Clone, Debug, Default, PartialEq)]
pub(super) struct Found { pub(super) unlocked: Vec<ItemId>, pub(super) locked: Vec<ItemId> }
impl Found {
    fn ids(&self) -> BTreeSet<&ItemId> { self.unlocked.iter().chain(&self.locked).collect() }
    fn contains(&self, id: &ItemId) -> bool { self.unlocked.contains(id) || self.locked.contains(id) }
}

/// A search reply; any path outside the service's collections makes it unusable.
pub(super) fn found(unlocked: &[&str], locked: &[&str]) -> Result<Found, Fault> {
    if unlocked.len() + locked.len() > MAX_FOUND { return Err(Fault::Unanswered); }
    let parse = |paths: &[&str]| paths.iter().map(|path| ItemId::from_path(path)).collect::<Option<Vec<_>>>();
    match (parse(unlocked), parse(locked)) {
        (Some(unlocked), Some(locked)) => Ok(Found { unlocked, locked }),
        _ => Err(Fault::Unanswered),
    }
}

/// What may be shown about one item: never its secret or other attributes.
#[derive(Clone, Debug, Default, PartialEq)]
pub(super) struct Details { pub(super) label: Option<String>, pub(super) schema: Option<String>,
                            pub(super) purpose: Option<String>, pub(super) created: Option<u64> }

// ---- the store tool ------------------------------------------------------------

/// Where libsecret's tool may live: fixed system directories, never a search path.
pub(super) const TOOL_DIRS: [&str; 2] = ["/usr/bin", "/bin"];
/// The names the tool inherits: how to reach the session bus, nothing else.
pub(super) const TOOL_ENV: [&str; 2] = ["DBUS_SESSION_BUS_ADDRESS", "XDG_RUNTIME_DIR"];
/// Bytes of the tool's messages read, from the end.
const TOOL_TAIL: usize = 512;

/// The first `secret-tool` in `dirs` that `usable` accepts.
pub(super) fn find_tool(dirs: &[&str], usable: impl Fn(&Path) -> bool) -> Option<PathBuf> {
    dirs.iter().map(|dir| Path::new(dir).join("secret-tool")).find(|path| usable(path))
}

/// One run of the store tool: its program, arguments and whole environment.
/// The secret is in none of them; it goes on stdin only.
#[derive(Debug, PartialEq)]
pub(super) struct ToolPlan { pub(super) program: PathBuf, pub(super) args: Vec<String>, pub(super) env: Vec<(&'static str, OsString)> }

/// `secret-tool store --label=LABEL KEY VALUE...`: libsecret's own store with
/// replace semantics, in the default collection. `inherited` is asked only
/// for the names in TOOL_ENV.
pub(super) fn tool_plan(program: &Path, label: &str, attributes: &[(&str, &str)], inherited: impl Fn(&str) -> Option<OsString>) -> ToolPlan {
    let mut args = vec!["store".to_owned(), format!("--label={label}")];
    args.extend(attributes.iter().flat_map(|(key, value)| [key.to_string(), value.to_string()]));
    // Untranslated messages, and no program looked up through a caller's path.
    let mut env: Vec<(&'static str, OsString)> = vec![("LC_ALL", "C".into()), ("PATH", "/usr/bin:/bin".into())];
    env.extend(TOOL_ENV.iter().filter_map(|name| inherited(name).filter(|value| !value.is_empty()).map(|value| (*name, value))));
    ToolPlan { program: program.to_owned(), args, env }
}

/// How the store tool ended.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(super) enum ToolEnd { Done, Dismissed, Locked, Refused, Failed, Unfinished }

/// The exit code and the end of the tool's messages, or None when it did not
/// finish in time (it is killed then). The messages are only classified, never
/// shown; output that holds the secret is not read at all.
pub(super) fn tool_end(ran: Option<(i32, &[u8])>, secret: &Secret) -> ToolEnd {
    let Some((code, output)) = ran else { return ToolEnd::Unfinished };
    if code == 0 { return ToolEnd::Done; }
    let tail = &output[output.len().saturating_sub(TOOL_TAIL)..];
    let value = secret.bytes();
    if value.is_empty() || tail.windows(value.len()).any(|window| window == value) { return ToolEnd::Failed; }
    let text = String::from_utf8_lossy(tail).to_lowercase();
    let says = |words: &[&str]| words.iter().any(|word| text.contains(word));
    if says(&["dismissed", "cancelled", "canceled"]) {
        ToolEnd::Dismissed
    } else if says(&["locked"]) {
        ToolEnd::Locked
    } else if says(&["denied", "not allowed", "not authorized", "permission"]) {
        ToolEnd::Refused
    } else {
        ToolEnd::Failed
    }
}

/// The running Secret Service, one request at a time. Every method is a
/// fresh observation or one call; nothing is cached between them.
pub(super) trait Vault {
    /// The collection the "default" alias names; None without one.
    fn default_collection(&mut self) -> Result<Option<String>, Fault>;
    fn locked(&mut self, collection: &str) -> Result<bool, Fault>;
    /// Items whose attributes include every pair given.
    fn search(&mut self, attributes: &[(&str, &str)]) -> Result<Found, Fault>;
    /// Label, schema, purpose and creation time; None for anything unreadable.
    fn describe(&mut self, item: &ItemId) -> Details;
    fn unlock(&mut self, collection: &str) -> Result<Answer, Fault>;
    fn lock(&mut self, collection: &str) -> Result<Answer, Fault>;
    /// The store tool is installed where it may be run from.
    fn can_write(&mut self) -> bool;
    /// Hand the secret to the store tool on stdin; it writes to the default
    /// collection and replaces an item with the same attributes.
    fn write(&mut self, label: &str, attributes: &[(&str, &str)], secret: &Secret) -> ToolEnd;
    fn delete(&mut self, item: &ItemId) -> Result<Answer, Fault>;
    /// Show the service's own prompt and wait for the user.
    fn prompt(&mut self, prompt: &str) -> PromptEnd;
    /// Withdraw a prompt that will not be shown.
    fn dismiss(&mut self, prompt: &str);
    /// The service that answered first still owns the name.
    fn same_service(&mut self) -> bool;
}

/// Marshmallow's namespace, and one purpose within it.
fn attributes(purpose: Option<&str>) -> Vec<(&str, &str)> {
    let mut pairs = vec![(SCHEMA_KEY, SCHEMA)];
    pairs.extend(purpose.map(|purpose| (PURPOSE_KEY, purpose)));
    pairs
}

/// The id, purpose, display label and creation time of one item.
fn shown(id: &ItemId, details: &Details, wanted: Option<&str>) -> Value {
    let purpose = details.purpose.as_deref().filter(|purpose| valid_purpose(purpose)).or(wanted);
    let label = details.label.as_deref().map(|text| display(text, &id.text()));
    json!({"id": id.text(), "purpose": purpose, "label": label, "created": details.created})
}

fn row(id: &ItemId, locked: bool, details: &Details, wanted: Option<&str>) -> Value {
    let mut row = shown(id, details, wanted);
    row["locked"] = json!(locked);
    row
}

/// The items a search found, oldest path first. An item whose attributes read
/// as another schema is left out: the search alone is not trusted to show it.
fn listing(vault: &mut dyn Vault, found: &Found, wanted: Option<&str>) -> Value {
    let ids = found.ids();
    let mut rows = Vec::new();
    for id in ids.iter().take(MAX_ITEMS) {
        let details = vault.describe(id);
        if details.schema.as_deref().is_some_and(|schema| schema != SCHEMA) { continue; }
        rows.push(row(id, found.locked.contains(id), &details, wanted));
    }
    json!({"state": "available", "items": rows, "truncated": ids.len() > MAX_ITEMS})
}

/// No service answers; it is never started just to look.
pub(super) fn absent() -> Value { json!({"state": "absent", "items": [], "truncated": false}) }

pub(super) fn list(vault: &mut dyn Vault, purpose: Option<&str>) -> Reply<Value> {
    let found = vault.search(&attributes(purpose)).map_err(|_| UNCONFIRMED)?;
    Ok(listing(vault, &found, purpose))
}

/// Open a locked collection through the service's own prompt: Ok(true) when
/// this request unlocked it. Only the collection's own state counts afterwards.
fn open(vault: &mut dyn Vault, collection: &str) -> Reply<bool> {
    if !vault.locked(collection).map_err(|_| UNLOCK_UNCONFIRMED)? { return Ok(false); }
    match vault.unlock(collection) {
        Ok(Answer::Done) => (),
        Ok(Answer::Prompt(prompt)) => match vault.prompt(&prompt) {
            PromptEnd::Completed => (),
            PromptEnd::Dismissed => return Err(UNLOCK_DISMISSED),
            PromptEnd::Failed => return Err(UNLOCK_UNCONFIRMED),
        },
        Err(Fault::Refused) => return Err(LOCKED),
        Err(_) => return Err(UNLOCK_UNCONFIRMED),
    }
    match vault.locked(collection) {
        Ok(false) => Ok(true),
        Ok(true) => Err(LOCKED),
        // It may be open now: put the lock back before giving up.
        Err(_) => { relock(vault, collection); Err(UNLOCK_UNCONFIRMED) }
    }
}

/// Put back the lock this request lifted. A lock that wants a prompt of its
/// own is withdrawn, not shown; the reply then says it stayed open.
fn relock(vault: &mut dyn Vault, collection: &str) -> bool {
    match vault.lock(collection) {
        Ok(Answer::Done) => vault.locked(collection).unwrap_or(false),
        Ok(Answer::Prompt(prompt)) => { vault.dismiss(&prompt); false }
        Err(_) => false,
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Outcome { Done, Dismissed, Failed(Fault) }

/// Show a write's prompt when the service asks for one.
fn finish(vault: &mut dyn Vault, answer: Result<Answer, Fault>) -> Outcome {
    match answer {
        Ok(Answer::Done) => Outcome::Done,
        Ok(Answer::Prompt(prompt)) => match vault.prompt(&prompt) {
            PromptEnd::Completed => Outcome::Done,
            PromptEnd::Dismissed => Outcome::Dismissed,
            PromptEnd::Failed => Outcome::Failed(Fault::Unanswered),
        },
        Err(fault) => Outcome::Failed(fault),
    }
}

fn with_value(refusal: Refusal, value: Value) -> Refusal { Refusal { value: Some(value), ..refusal } }

/// Items of this purpose that a store must not write over: any without
/// `--replace`, and with it anything but one item in the default collection.
fn in_the_way(vault: &mut dyn Vault, found: &Found, collection: &str, purpose: &str, replace: bool) -> Reply<usize> {
    let ids = found.ids();
    if !ids.is_empty() && !replace { return Err(with_value(EXISTS, listing(vault, found, Some(purpose)))); }
    // A replace changes one known item in the default collection, never a guess among several.
    if ids.len() > 1 || ids.iter().any(|id| id.collection != collection) {
        return Err(with_value(AMBIGUOUS, listing(vault, found, Some(purpose))));
    }
    Ok(ids.len())
}

/// The last look before the tool runs, after any prompt: the same default
/// collection, open, and nothing in the way. The tool itself would replace an
/// item with the same attributes without asking.
fn ready(vault: &mut dyn Vault, collection: &str, wanted: &[(&str, &str)], purpose: &str, replace: bool) -> Reply<usize> {
    if vault.default_collection().map_err(|_| UNCONFIRMED)?.as_deref() != Some(collection) { return Err(UNCONFIRMED); }
    if vault.locked(collection).map_err(|_| UNLOCK_UNCONFIRMED)? { return Err(LOCKED); }
    let found = vault.search(wanted).map_err(|_| UNCONFIRMED)?;
    in_the_way(vault, &found, collection, purpose, replace)
}

/// Store one secret in the default collection under Marshmallow's schema and
/// `purpose`, through the store tool only. The secret is dropped (and
/// overwritten) right after the tool has read it.
pub(super) fn store(vault: &mut dyn Vault, purpose: &str, text: &str, secret: Secret, replace: bool) -> Reply<Value> {
    // Never a plain transfer instead; and no unlock prompt for a store that cannot happen.
    if !vault.can_write() { return Err(TOOL_MISSING); }
    let collection = vault.default_collection().map_err(|_| UNCONFIRMED)?.ok_or(NO_DEFAULT)?;
    let wanted = attributes(Some(purpose));
    let before = vault.search(&wanted).map_err(|_| UNCONFIRMED)?;
    in_the_way(vault, &before, &collection, purpose, replace)?;
    let opened = open(vault, &collection)?;
    let existing = match ready(vault, &collection, &wanted, purpose, replace) {
        Ok(existing) => existing,
        Err(refusal) => {
            if opened { relock(vault, &collection); }
            return Err(refusal);
        }
    };
    let ended = vault.write(text, &wanted, &secret);
    drop(secret);
    let after = vault.search(&wanted).ok().filter(|_| vault.same_service());
    let relocked = opened && relock(vault, &collection);
    // Nothing had this purpose right before a store without a replace, so one item now is the new one.
    let stored = after.as_ref().map(Found::ids).filter(|ids| ids.len() == 1)
        .and_then(|ids| ids.into_iter().next().cloned()).filter(|id| id.collection == collection);
    let proven = match ended { ToolEnd::Done => true, ToolEnd::Dismissed => false, _ => !replace };
    match (ended, stored) {
        (_, Some(id)) if proven => Ok(json!({
            "stored": {"id": id.text(), "purpose": purpose, "label": text, "locked": relocked},
            "replaced": existing > 0, "unlocked": opened, "relocked": relocked,
        })),
        (ToolEnd::Dismissed, _) => Err(STORE_DISMISSED),
        (ToolEnd::Locked, _) => Err(LOCKED),
        (ToolEnd::Refused, _) => Err(STORE_REFUSED),
        (ToolEnd::Failed, _) => Err(STORE_FAILED),
        _ => Err(STORE_UNCONFIRMED),
    }
}

/// What `keyring-delete` names: one listed item, or the only item of a purpose.
pub(super) enum Target<'a> { Item(ItemId), Purpose(&'a str) }

/// Delete one of Marshmallow's items. An item outside the namespace reads as
/// missing, exactly like one that does not exist, and is never touched.
pub(super) fn delete(vault: &mut dyn Vault, target: &Target) -> Reply<Value> {
    let purpose = match target { Target::Purpose(purpose) => Some(*purpose), Target::Item(_) => None };
    let wanted = attributes(purpose);
    let before = vault.search(&wanted).map_err(|_| UNCONFIRMED)?;
    let id = match target {
        Target::Item(id) if before.contains(id) => id.clone(),
        Target::Item(_) => return Err(MISSING),
        Target::Purpose(_) => {
            let ids = before.ids();
            match ids.len() {
                0 => return Err(MISSING),
                1 => ids.into_iter().next().cloned().ok_or(MISSING)?,
                _ => return Err(with_value(AMBIGUOUS, listing(vault, &before, purpose))),
            }
        }
    };
    let details = vault.describe(&id);
    let opened = if before.locked.contains(&id) { open(vault, &id.collection)? } else { false };
    let answer = vault.delete(&id);
    let outcome = finish(vault, answer);
    let after = vault.search(&attributes(None)).ok().filter(|_| vault.same_service());
    let relocked = opened && relock(vault, &id.collection);
    let gone = after.map(|found| !found.contains(&id));
    match (outcome, gone) {
        (_, Some(true)) => Ok(json!({
            "deleted": shown(&id, &details, purpose), "unlocked": opened, "relocked": relocked,
        })),
        (Outcome::Dismissed, _) => Err(DELETE_DISMISSED),
        (Outcome::Failed(Fault::Locked), Some(false)) => Err(LOCKED),
        (Outcome::Failed(Fault::Refused), Some(false)) => Err(DELETE_REFUSED),
        (Outcome::Done, Some(false)) => Err(DELETE_FAILED),
        _ => Err(DELETE_UNCONFIRMED),
    }
}

#[cfg(test)]
#[path = "keyring_items_tests.rs"]
mod tests;
