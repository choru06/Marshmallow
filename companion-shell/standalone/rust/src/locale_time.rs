// SPDX-License-Identifier: MIT
//! Date, time, language and region for `--helper`: `time-status`, `timezones`,
//! `set-timezone ZONE --confirm`, `set-ntp on|off --confirm`, `locale-status` and
//! `set-system-locale LANG=.. [LC_TIME=..] --confirm`.
//! Reads timedate1 and only the `Locale` property of locale1: keyboard layouts and
//! input methods are neither read nor changed here. A write needs `--confirm`, is
//! handed to the system service with interactive authorization so that polkit
//! decides, and is reported only after the setting is read back. Nothing under /etc
//! is written directly.
use super::shell_helpers::{home, on_bus, refusal, runtime_lock, tool, valid_zone, Refusal, Reply, TIMEDATE, TIMEDATE_PATH, TIME_LOCK};
use serde_json::{json, Map, Value};
use std::{collections::HashMap, env, future::Future, path::PathBuf, time::Duration};
use tokio::time::{sleep, timeout};
use zbus::{proxy::{CacheProperties, MethodFlags}, zvariant::OwnedValue, Connection, Proxy};

const PROPERTIES: &str = "org.freedesktop.DBus.Properties";
const LOCALE: &str = "org.freedesktop.locale1";
const LOCALE_PATH: &str = "/org/freedesktop/locale1";
const LOCALE_LOCK: &str = "marshmallow-locale-settings.lock";
const CONFIRM: &str = "--confirm";
/// The variables that locale1 keeps, in its order: LANG, LANGUAGE, then the categories.
const LOCALE_KEYS: [&str; 14] = ["LANG", "LANGUAGE", "LC_CTYPE", "LC_NUMERIC", "LC_TIME", "LC_COLLATE", "LC_MONETARY",
    "LC_MESSAGES", "LC_PAPER", "LC_NAME", "LC_ADDRESS", "LC_TELEPHONE", "LC_MEASUREMENT", "LC_IDENTIFICATION"];
const READ: Duration = Duration::from_secs(4);
/// How long the user may take to answer the polkit agent before the result is unknown.
const PROMPT: Duration = Duration::from_secs(120);
/// Reads before and after a write, the prompt and the read-back together.
const WRITE_LIMIT: Duration = Duration::from_secs(180);
/// The largest integer JavaScript represents exactly.
const SAFE_INTEGER: u64 = (1 << 53) - 1;
const MAX_ZONES: usize = 1024;
const MAX_LOCALES: usize = 4096;

const NOT_CONFIRMED: Refusal = refusal("confirm-required", "설정을 바꾸려면 변경을 확인한 뒤 다시 요청하세요.");
const NO_TIME: Refusal = refusal("time-unavailable", "시간 설정을 확인하지 못했습니다. 시스템 서비스와 권한을 확인한 뒤 새로 고침하세요.");
const TIME_BUSY: Refusal = refusal("time-busy", "다른 시간 설정 변경이 진행 중입니다. 잠시 뒤 다시 시도하세요.");
const ZONE_CHOICE: Refusal = refusal("time-choice", "목록에 있는 표준 시간대를 선택하세요.");
const NTP_CHOICE: Refusal = refusal("time-choice", "이 기기에서는 자동 시간 동기화를 바꿀 수 없습니다.");
const TIME_REFUSALS: [Refusal; 3] = [
    refusal("time-denied", "시간 설정을 바꿀 권한을 받지 못했습니다. 인증을 취소했거나 권한이 없습니다."),
    refusal("time-write", "시간 설정을 변경하지 못했습니다. 시스템 권한과 서비스 상태를 확인하세요."),
    refusal("time-unconfirmed", "변경 결과를 확인하지 못했습니다. 새로 고침하세요."),
];
const NO_LOCALE: Refusal = refusal("locale-unavailable", "언어·지역 설정을 확인하지 못했습니다. 시스템 서비스를 확인한 뒤 새로 고침하세요.");
const LOCALE_BUSY: Refusal = refusal("locale-busy", "다른 언어·지역 설정 변경이 진행 중입니다. 잠시 뒤 다시 시도하세요.");
const LOCALE_CHOICE: Refusal = refusal("locale-choice", "설치된 언어·지역 형식 중에서 선택하세요.");
const LOCALE_REFUSALS: [Refusal; 3] = [
    refusal("locale-denied", "언어·지역 설정을 바꿀 권한을 받지 못했습니다. 인증을 취소했거나 권한이 없습니다."),
    refusal("locale-write", "언어·지역 설정을 변경하지 못했습니다. 시스템 권한과 서비스 상태를 확인하세요."),
    refusal("locale-unconfirmed", "변경 결과를 확인하지 못했습니다. 새로 고침하세요."),
];

// ---- date and time -------------------------------------------------------------

#[derive(Clone, Debug, PartialEq)]
struct TimeStatus { timezone: Option<String>, ntp: bool, synchronized: bool, can_ntp: bool, local_rtc: bool, time_usec: Option<u64> }

impl TimeStatus {
    fn value(&self) -> Value {
        json!({"timezone": self.timezone, "ntp": self.ntp, "ntpSynchronized": self.synchronized, "canNtp": self.can_ntp,
               "localRtc": self.local_rtc, "timeUsec": self.time_usec,
               "sync": sync_state(self.can_ntp, self.ntp, self.synchronized)})
    }
}

/// Whether the clock is synchronized and, if not, why: no NTP service, NTP turned
/// off by the user, or NTP on but not synchronized yet.
fn sync_state(can_ntp: bool, ntp: bool, synchronized: bool) -> &'static str {
    if synchronized { "synchronized" } else if !can_ntp { "unavailable" } else if ntp { "waiting" } else { "manual" }
}

/// The zones the service offers, sorted and without repeats; None for a list that cannot be trusted.
fn zone_catalog(mut zones: Vec<String>) -> Option<Vec<String>> {
    if zones.is_empty() || zones.len() > MAX_ZONES || !zones.iter().all(|zone| valid_zone(zone)) { return None; }
    zones.sort();
    zones.dedup();
    Some(zones)
}

/// Only a zone that the service itself lists may be chosen.
fn offered_zone(zone: &str, catalog: &[String]) -> bool {
    valid_zone(zone) && catalog.iter().any(|known| known == zone)
}

#[derive(Clone, Copy, Debug, PartialEq)]
enum TimeChange<'a> { Zone(&'a str), Ntp(bool) }

impl TimeChange<'_> {
    fn done(&self, status: &TimeStatus) -> bool {
        match *self {
            TimeChange::Zone(zone) => status.timezone.as_deref() == Some(zone),
            TimeChange::Ntp(on) => status.ntp == on,
        }
    }
    fn choice(&self) -> Refusal {
        match self { TimeChange::Zone(_) => ZONE_CHOICE, TimeChange::Ntp(_) => NTP_CHOICE }
    }
}

// ---- language and region -------------------------------------------------------

/// `KEY=value` pairs in the order of LOCALE_KEYS.
type Settings = Vec<(&'static str, String)>;

/// A locale name as `locale -a` and locale.conf spell it: `ko_KR.UTF-8`, `C.utf8`, `sr_RS@latin`.
fn valid_locale(name: &str) -> bool {
    (1..=64).contains(&name.len()) && name.bytes().next().is_some_and(|byte| byte.is_ascii_alphanumeric())
        && name.bytes().all(|byte| byte.is_ascii_alphanumeric() || b"_.@-".contains(&byte))
}

/// LANGUAGE is a priority list such as `ko:en`; every other value is one locale name.
fn valid_value(key: &str, value: &str) -> bool {
    if key == "LANGUAGE" { value.len() <= 256 && value.split(':').all(valid_locale) } else { valid_locale(value) }
}

/// glibc's spelling: the codeset in lower case without punctuation, so `UTF-8` and `utf8` match.
fn normalize_locale(name: &str) -> String {
    let (base, modifier) = match name.split_once('@') { Some((base, modifier)) => (base, Some(modifier)), None => (name, None) };
    let mut normal = match base.split_once('.') {
        Some((language, codeset)) => {
            let codeset: String = codeset.chars().filter(char::is_ascii_alphanumeric).map(|c| c.to_ascii_lowercase()).collect();
            format!("{language}.{codeset}")
        }
        None => base.to_owned(),
    };
    if let Some(modifier) = modifier {
        normal.push('@');
        normal.push_str(modifier);
    }
    normal
}

fn same_value(key: &str, a: &str, b: &str) -> bool {
    if key == "LANGUAGE" { a == b } else { normalize_locale(a) == normalize_locale(b) }
}

/// `locale -a`: a name that is not plain ASCII is skipped, never guessed at.
fn parse_available(text: &str) -> Option<Vec<String>> {
    let mut names: Vec<String> = text.lines().map(str::trim).filter(|name| valid_locale(name)).map(str::to_owned).collect();
    if names.is_empty() || names.len() > MAX_LOCALES { return None; }
    names.sort();
    names.dedup();
    Some(names)
}

/// Whether `locale -a` lists the name, in either spelling of its codeset.
fn installed(name: &str, available: &[String]) -> bool {
    let wanted = normalize_locale(name);
    valid_locale(name) && available.iter().any(|known| normalize_locale(known) == wanted)
}

/// locale1's `Locale`; None for an unknown key, a repeat or an unsafe value.
fn parse_assignments(entries: &[String]) -> Option<Settings> {
    if entries.len() > LOCALE_KEYS.len() { return None; }
    let mut found: Settings = Vec::new();
    for entry in entries {
        let (key, value) = entry.split_once('=')?;
        let key = LOCALE_KEYS.iter().copied().find(|known| *known == key)?;
        if found.iter().any(|(seen, _)| *seen == key) || !valid_value(key, value) { return None; }
        found.push((key, value.to_owned()));
    }
    found.sort_by_key(|(key, _)| LOCALE_KEYS.iter().position(|known| known == key));
    Some(found)
}

/// The session's own variables, with LC_ALL apart. An unset, empty or unsafe value counts as unset.
fn session_settings(var: impl Fn(&str) -> Option<String>) -> (Settings, Option<String>) {
    let settings: Settings = LOCALE_KEYS.iter()
        .filter_map(|key| var(key).filter(|value| valid_value(key, value)).map(|value| (*key, value))).collect();
    (settings, var("LC_ALL").filter(|value| valid_locale(value)))
}

fn get<'a>(settings: &'a Settings, key: &str) -> Option<&'a str> {
    settings.iter().find(|(known, _)| *known == key).map(|(_, value)| value.as_str())
}

/// What a program uses for one category: LC_ALL, then the category, then LANG.
fn effective(settings: &Settings, all: Option<&str>, category: &str) -> Option<String> {
    all.or_else(|| get(settings, category)).or_else(|| get(settings, "LANG")).map(str::to_owned)
}

/// What differs in effect between the system setting and the session: LANGUAGE as
/// written, and each category as a program resolves it (LC_ALL, the category, LANG),
/// so that a variable spelled out on one side only but resolving alike is no difference.
fn differences(system: &Settings, session: &Settings, all: Option<&str>) -> Vec<&'static str> {
    LOCALE_KEYS.iter().copied().filter(|&key| key != "LANG").filter(|&key| {
        let (a, b) = if key == "LANGUAGE" {
            (get(system, key).map(str::to_owned), get(session, key).map(str::to_owned))
        } else {
            (effective(system, None, key), effective(session, all, key))
        };
        match (a, b) {
            (None, None) => false,
            (Some(a), Some(b)) => !same_value(key, &a, &b),
            _ => true,
        }
    }).collect()
}

/// `same`; `relogin` when a new login would pick up the system setting; or
/// `session-override` when LC_ALL or a per-user locale.conf wins over the system
/// setting, so that a new login alone would not change what the session shows.
fn relogin_state(system: &Settings, session: &Settings, all: Option<&str>, user_file: bool) -> &'static str {
    if differences(system, session, all).is_empty() { "same" }
    else if all.is_some() || user_file { "session-override" }
    else { "relogin" }
}

/// `LANG=..` and an optional `LC_TIME=..`, in that order.
fn locale_request(values: &[&str]) -> Option<Settings> {
    let (lang, time) = match values { [lang] => (lang, None), [lang, time] => (lang, Some(time)), _ => return None };
    let lang = lang.strip_prefix("LANG=").filter(|value| valid_locale(value))?;
    let mut request: Settings = vec![("LANG", lang.to_owned())];
    if let Some(time) = time {
        request.push(("LC_TIME", time.strip_prefix("LC_TIME=").filter(|value| valid_locale(value))?.to_owned()));
    }
    Some(request)
}

/// Whether the setting already holds every requested value.
fn satisfies(settings: &Settings, request: &Settings) -> bool {
    request.iter().all(|(key, value)| get(settings, key).is_some_and(|current| same_value(key, current, value)))
}

/// What a write sends, and what becomes of the variables that the request does not name.
#[derive(Debug, PartialEq)]
struct Plan { settings: Settings, kept: Vec<&'static str>, cleared: Vec<&'static str> }

/// The request over the current setting. locale1 unsets every variable it is not
/// given, so the others are sent again as they are, except LANGUAGE when LANG
/// changes: that priority list belongs to the previous language and would otherwise
/// keep the messages in it.
fn locale_plan(current: &Settings, request: &Settings) -> Plan {
    let lang_changes = match (get(current, "LANG"), get(request, "LANG")) {
        (Some(before), Some(after)) => !same_value("LANG", before, after),
        (_, after) => after.is_some(),
    };
    let (mut settings, mut kept, mut cleared) = (Settings::new(), Vec::new(), Vec::new());
    for (key, value) in current {
        if get(request, key).is_some() { continue; }
        if *key == "LANGUAGE" && lang_changes { cleared.push(*key); }
        else { kept.push(*key); settings.push((*key, value.clone())); }
    }
    settings.extend(request.iter().cloned());
    settings.sort_by_key(|(key, _)| LOCALE_KEYS.iter().position(|known| known == key));
    Plan { settings, kept, cleared }
}

fn object(settings: &Settings) -> Value {
    Value::Object(settings.iter().map(|(key, value)| (key.to_string(), json!(value))).collect::<Map<String, Value>>())
}

// ---- writing through the services ----------------------------------------------

#[derive(Clone, Copy, Debug, PartialEq)]
enum Written { Done, Denied, Failed, Unknown }

/// polkit's refusal, the user's cancel included, as opposed to a failed write.
fn denied_name(name: &str) -> bool {
    matches!(name, "org.freedesktop.DBus.Error.AccessDenied" | "org.freedesktop.DBus.Error.InteractiveAuthorizationRequired")
}

/// A timed-out call is unknown: the prompt may still be open.
fn outcome<T, E>(result: Result<zbus::Result<T>, E>) -> Written {
    match result {
        Ok(Ok(_)) => Written::Done,
        Ok(Err(zbus::Error::MethodError(name, _, _))) if denied_name(name.as_str()) => Written::Denied,
        Ok(Err(_)) => Written::Failed,
        Err(_) => Written::Unknown,
    }
}

/// A write counts as done only when the setting read back shows it.
fn finish<T>(written: Written, after: Option<T>, done: impl Fn(&T) -> bool, value: impl Fn(&T) -> Value,
             refusals: [Refusal; 3]) -> Reply<Value> {
    match (written, after) {
        (Written::Done | Written::Unknown, Some(after)) if done(&after) => Ok(value(&after)),
        (written, after) => {
            let [denied, failed, unconfirmed] = refusals;
            let refusal = match written { Written::Denied => denied, Written::Failed => failed, _ => unconfirmed };
            Err(Refusal { value: after.as_ref().map(|after| value(after)), ..refusal })
        }
    }
}

async fn uncached<'a>(conn: &Connection, name: &'a str, path: &'a str, interface: &'a str) -> zbus::Result<Proxy<'a>> {
    zbus::proxy::Builder::<Proxy>::new(conn).destination(name)?.path(path)?.interface(interface)?
        .cache_properties(CacheProperties::No).build().await
}

async fn soon<T>(work: impl Future<Output = zbus::Result<T>>) -> Option<T> { timeout(READ, work).await.ok()?.ok() }

/// Read again until `done` holds: a service may report its new state a moment after replying.
async fn confirm<T, F: Future<Output = Option<T>>>(attempts: u32, read: impl Fn() -> F, done: impl Fn(&T) -> bool) -> Option<T> {
    let mut last = None;
    for attempt in 0..attempts {
        if attempt > 0 { sleep(Duration::from_millis(500)).await; }
        last = read().await;
        if last.as_ref().is_some_and(|value| done(value)) { break; }
    }
    last
}

fn attempts(written: Written) -> u32 { if matches!(written, Written::Done | Written::Unknown) { 6 } else { 1 } }

async fn read_time(conn: &Connection) -> zbus::Result<TimeStatus> {
    // Plain calls, never cached properties: each answer is a fresh observation.
    let properties = uncached(conn, TIMEDATE, TIMEDATE_PATH, PROPERTIES).await?;
    let mut fields: HashMap<String, OwnedValue> = properties.call("GetAll", &(TIMEDATE,)).await?;
    let invalid = || zbus::Error::Failure("invalid timedate state".into());
    // The clock reading is informative only: a missing or oversized one is reported as unknown.
    let time_usec = fields.remove("TimeUSec").and_then(|value| u64::try_from(value).ok()).filter(|time| *time <= SAFE_INTEGER);
    let mut flag = |key: &str| fields.remove(key).and_then(|value| bool::try_from(value).ok()).ok_or_else(invalid);
    let (can_ntp, ntp, synchronized, local_rtc) = (flag("CanNTP")?, flag("NTP")?, flag("NTPSynchronized")?, flag("LocalRTC")?);
    // An unset zone is reported as such; anything else must be a plain zone name.
    let timezone = fields.remove("Timezone").and_then(|value| String::try_from(value).ok()).ok_or_else(invalid)?;
    let timezone = match timezone.as_str() { "" => None, zone if valid_zone(zone) => Some(timezone), _ => return Err(invalid()) };
    Ok(TimeStatus { timezone, ntp, synchronized, can_ntp, local_rtc, time_usec })
}

async fn read_zones(conn: &Connection) -> zbus::Result<Vec<String>> {
    let service = uncached(conn, TIMEDATE, TIMEDATE_PATH, TIMEDATE).await?;
    let zones: Vec<String> = service.call("ListTimezones", &()).await?;
    zone_catalog(zones).ok_or_else(|| zbus::Error::Failure("invalid zone list".into()))
}

async fn write_time(conn: &Connection, change: TimeChange<'_>) -> Reply<Value> {
    let before = soon(read_time(conn)).await.ok_or(NO_TIME)?;
    let offered = match change {
        TimeChange::Zone(zone) => offered_zone(zone, &soon(read_zones(conn)).await.ok_or(NO_TIME)?),
        TimeChange::Ntp(_) => before.can_ntp,
    };
    if !offered { return Err(Refusal { value: Some(before.value()), ..change.choice() }); }
    if change.done(&before) { return Ok(before.value()); }
    let service = uncached(conn, TIMEDATE, TIMEDATE_PATH, TIMEDATE).await.map_err(|_| NO_TIME)?;
    // The last argument and the message flag both allow the polkit agent to ask.
    let call = async {
        match change {
            TimeChange::Zone(zone) =>
                service.call_with_flags::<_, _, ()>("SetTimezone", MethodFlags::AllowInteractiveAuth.into(), &(zone, true)).await,
            TimeChange::Ntp(on) =>
                service.call_with_flags::<_, _, ()>("SetNTP", MethodFlags::AllowInteractiveAuth.into(), &(on, true)).await,
        }
    };
    let written = outcome(timeout(PROMPT, call).await);
    let after = confirm(attempts(written), || soon(read_time(conn)), |status: &TimeStatus| change.done(status)).await;
    finish(written, after, |status: &TimeStatus| change.done(status), TimeStatus::value, TIME_REFUSALS)
}

async fn read_locale(conn: &Connection) -> zbus::Result<Settings> {
    // Only this property: the keyboard properties beside it belong to another setting.
    let properties = uncached(conn, LOCALE, LOCALE_PATH, PROPERTIES).await?;
    let value: OwnedValue = properties.call("Get", &(LOCALE, "Locale")).await?;
    let invalid = || zbus::Error::Failure("invalid locale setting".into());
    let entries = Vec::<String>::try_from(value).map_err(|_| invalid())?;
    parse_assignments(&entries).ok_or_else(invalid)
}

async fn write_locale(conn: &Connection, request: &Settings, session: &Settings, all: Option<&str>, user_file: bool) -> Reply<Value> {
    let reply = |system: &Settings, plan: Option<&Plan>| {
        let state = relogin_state(system, session, all, user_file);
        // Changed only when this request wrote it and the setting read back shows it.
        let changed = plan.is_some() && satisfies(system, request);
        let (kept, cleared) = plan.map_or((Vec::new(), Vec::new()), |plan| (plan.kept.clone(), plan.cleared.clone()));
        // The running session keeps its environment: a changed system setting shows after a new login.
        json!({"system": object(system), "changed": changed, "kept": kept, "cleared": cleared,
               "state": state, "needsRelogin": changed || state == "relogin"})
    };
    let before = soon(read_locale(conn)).await.ok_or(NO_LOCALE)?;
    if satisfies(&before, request) { return Ok(reply(&before, None)); }
    let plan = locale_plan(&before, request);
    let entries: Vec<String> = plan.settings.iter().map(|(key, value)| format!("{key}={value}")).collect();
    let service = uncached(conn, LOCALE, LOCALE_PATH, LOCALE).await.map_err(|_| NO_LOCALE)?;
    // The arguments outlive the call future, which borrows them.
    let arguments = (entries, true);
    let call = service.call_with_flags::<_, _, ()>("SetLocale", MethodFlags::AllowInteractiveAuth.into(), &arguments);
    let written = outcome(timeout(PROMPT, call).await);
    let after = confirm(attempts(written), || soon(read_locale(conn)), |system: &Settings| satisfies(system, request)).await;
    finish(written, after, |system: &Settings| satisfies(system, request), |system: &Settings| reply(system, Some(&plan)), LOCALE_REFUSALS)
}

// ---- requests ------------------------------------------------------------------

fn time_status() -> Reply<Value> {
    on_bus(READ, async {
        let conn = Connection::system().await?;
        read_time(&conn).await
    }).map(|status| status.value()).ok_or(NO_TIME)
}

fn timezones() -> Reply<Value> {
    on_bus(READ, async {
        let conn = Connection::system().await?;
        let (status, zones) = tokio::try_join!(read_time(&conn), read_zones(&conn))?;
        Ok(json!({"zones": zones, "current": status.timezone}))
    }).ok_or(NO_TIME)
}

fn change_time(change: TimeChange<'_>) -> Reply<Value> {
    if let TimeChange::Zone(zone) = change {
        if !valid_zone(zone) { return Err(ZONE_CHOICE); }
    }
    // Shared with time-settings and bridge.py, so that two writes never overlap.
    let _lock = runtime_lock(TIME_LOCK).ok_or(TIME_BUSY)?;
    on_bus(WRITE_LIMIT, async {
        let conn = Connection::system().await?;
        Ok(write_time(&conn, change).await)
    }).unwrap_or(Err(NO_TIME))
}

fn available_locales() -> Option<Vec<String>> {
    let (0, raw) = tool("locale", &["-a"], READ, 1 << 20)? else { return None };
    parse_available(&String::from_utf8_lossy(&raw))
}

/// A per-user locale.conf, which some login scripts read after the system one. Only its presence is checked.
fn user_locale_file() -> bool {
    env::var_os("XDG_CONFIG_HOME").map(PathBuf::from).filter(|path| path.is_absolute())
        .or_else(|| home().map(|home| home.join(".config")))
        .is_some_and(|config| config.join("locale.conf").symlink_metadata().is_ok())
}

fn locale_status() -> Value {
    let system = on_bus(READ, async {
        let conn = Connection::system().await?;
        read_locale(&conn).await
    });
    let (session, all) = session_settings(|key| env::var(key).ok());
    let user_file = user_locale_file();
    let summary = |settings: &Settings, all: Option<&str>|
        json!({"language": effective(settings, all, "LC_MESSAGES"), "timeFormat": effective(settings, all, "LC_TIME")});
    let state = system.as_ref().map_or("unknown", |system| relogin_state(system, &session, all.as_deref(), user_file));
    json!({
        "system": system.as_ref().map(object),
        "systemEffective": system.as_ref().map(|system| summary(system, None)),
        "session": object(&session),
        "sessionLcAll": all,
        "sessionEffective": summary(&session, all.as_deref()),
        "userLocaleFile": user_file,
        "differences": system.as_ref().map(|system| differences(system, &session, all.as_deref())),
        "state": state,
        "needsRelogin": state == "relogin",
        "available": available_locales(),
    })
}

fn set_system_locale(values: &[&str]) -> Reply<Value> {
    let request = locale_request(values).ok_or(LOCALE_CHOICE)?;
    let available = available_locales().ok_or(NO_LOCALE)?;
    if !request.iter().all(|(_, value)| installed(value, &available)) { return Err(LOCALE_CHOICE); }
    let _lock = runtime_lock(LOCALE_LOCK).ok_or(LOCALE_BUSY)?;
    let (session, all) = session_settings(|key| env::var(key).ok());
    let user_file = user_locale_file();
    on_bus(WRITE_LIMIT, async {
        let conn = Connection::system().await?;
        Ok(write_locale(&conn, &request, &session, all.as_deref(), user_file).await)
    }).unwrap_or(Err(NO_LOCALE))
}

/// None for anything that is not exactly one known request.
pub(super) fn dispatch(args: &[&str]) -> Option<Reply<Value>> {
    Some(match args[..] {
        ["time-status"] => time_status(),
        ["timezones"] => timezones(),
        ["set-timezone", zone, CONFIRM] => change_time(TimeChange::Zone(zone)),
        ["set-ntp", state @ ("on" | "off"), CONFIRM] => change_time(TimeChange::Ntp(state == "on")),
        ["set-timezone", _] | ["set-ntp", "on" | "off"] => Err(NOT_CONFIRMED),
        ["locale-status"] => Ok(locale_status()),
        ["set-system-locale", ref rest @ ..] => match rest.split_last() {
            Some((&CONFIRM, values)) => set_system_locale(values),
            _ if locale_request(rest).is_some() => Err(NOT_CONFIRMED),
            _ => return None,
        },
        _ => return None,
    })
}

#[cfg(test)]
#[path = "locale_time_tests.rs"]
mod tests;
