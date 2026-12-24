// SPDX-License-Identifier: MIT
//! Startup apps and default apps, matching bridge.py. Desktop entries are read
//! here by GLib's rules. GLib owns Exec launches and mimeapps.list;
//! login sends org.freedesktop.Application.Activate directly for bus apps.
use super::{session_actions::{control, managed}, shell_helpers::{hidden, home, on_bus, refusal, tool, which, Refusal, Reply}};
use crate::capture::{wait_child, Waited};
use caseless::default_case_fold_str;
use serde_json::{json, Value};
use std::{collections::{HashMap, HashSet}, env, ffi::CString, fs::{self, File, OpenOptions}, io::{self, Read, Write},
          os::{fd::AsRawFd, unix::{ffi::OsStrExt, fs::{MetadataExt, OpenOptionsExt}}},
          path::{Path, PathBuf}, process::{Command, Stdio}, time::{Duration, Instant}};

const MAX_ENTRY: u64 = 1 << 20;
const MAX_DEPTH: usize = 8;
const STARTUP_LIMIT: usize = 20;
const STARTUP_FILE: &str = "marshmallow-startup-apps.json";

fn text_var(name: &str) -> String { env::var(name).unwrap_or_default() }

pub(super) fn valid_id(id: &str) -> bool {
    let Some(stem) = id.strip_suffix(".desktop") else { return false };
    (1..=248).contains(&stem.len()) && !stem.starts_with(['.', '+', '-'])
        && stem.bytes().all(|b| b.is_ascii_alphanumeric() || b"_.+-".contains(&b))
}

// ---- desktop entries -------------------------------------------------------------

fn split(line: &[u8], at: u8) -> Option<(&[u8], &[u8])> {
    let index = line.iter().position(|byte| *byte == at)?;
    Some((&line[..index], &line[index + 1..]))
}

/// `Name` or `Name[locale]`.
fn key_name(key: &[u8]) -> bool {
    let (name, locale) = match split(key, b'[') {
        None => (key, ""),
        Some((name, rest)) => match rest.strip_suffix(b"]").and_then(|rest| std::str::from_utf8(rest).ok()) {
            Some(locale) => (name, locale),
            None => return false,
        },
    };
    !name.is_empty() && !name.starts_with(b" ") && !name.ends_with(b" ") && !name.contains(&b']')
        && locale.chars().all(|c| c.is_alphanumeric() || "-_.@".contains(c))
}

/// The `[Desktop Entry]` group of a key file; None where GLib refuses the file.
fn entry_keys(data: &[u8]) -> Option<HashMap<Vec<u8>, Vec<u8>>> {
    let (mut keys, mut group, mut started) = (HashMap::new(), false, false);
    for line in data.split_inclusive(|byte| *byte == b'\n') {
        let line = trim_start(line.strip_suffix(b"\r\n").or_else(|| line.strip_suffix(b"\n")).unwrap_or(line));
        if line.is_empty() || line[0] == b'#' { continue; }
        let header = line.strip_prefix(b"[").and_then(|line| split(line, b']'))
            .filter(|(_, rest)| rest.iter().all(|byte| b" \t".contains(byte)));
        if let Some((name, _)) = header {
            if name.is_empty() || name.iter().any(|byte| *byte == b'[' || byte.is_ascii_control()) { return None; }
            group = name == b"Desktop Entry";
            if !started && !group { return None; }
            started = true;
            continue;
        }
        let (key, value) = split(line, b'=')?;
        let (key, value) = (trim_end(key), trim_start(value));
        if !started || !key_name(key) { return None; }
        if !group { continue; }
        if key == b"Encoding" && !value.eq_ignore_ascii_case(b"UTF-8") { return None; }
        keys.insert(key.to_vec(), value.to_vec());
    }
    started.then_some(keys)
}

fn trim_start(text: &[u8]) -> &[u8] {
    &text[text.iter().position(|byte| !byte.is_ascii_whitespace()).unwrap_or(text.len())..]
}

fn trim_end(text: &[u8]) -> &[u8] {
    &text[..text.iter().rposition(|byte| !byte.is_ascii_whitespace()).map_or(0, |last| last + 1)]
}

/// A string value with its escapes resolved; None for an invalid one.
fn unescape(raw: &[u8]) -> Option<String> { unescape_list(raw, None)?.pop() }

/// The same, in parts.
fn unescape_list(raw: &[u8], separator: Option<char>) -> Option<Vec<String>> {
    let mut chars = std::str::from_utf8(raw).ok()?.chars();
    let mut parts = vec![String::new()];
    while let Some(c) = chars.next() {
        if Some(c) == separator { parts.push(String::new()); continue; }
        let c = if c != '\\' { c } else {
            match chars.next()? {
                's' => ' ', 'n' => '\n', 't' => '\t', 'r' => '\r', '\\' => '\\',
                c if Some(c) == separator => c,
                _ => return None,
            }
        };
        parts.last_mut()?.push(c);
    }
    Some(parts)
}

/// The first word of a command line; None where a shell could not split it.
fn program(exec: &str) -> Option<String> { words(exec)?.into_iter().next() }

fn words(exec: &str) -> Option<Vec<String>> {
    let (mut words, mut word): (Vec<String>, Option<String>) = (Vec::new(), None);
    let mut chars = exec.chars().peekable();
    let mut before = None;
    while let Some(c) = chars.next() {
        match c {
            '\n' | ' ' | '\t' => words.extend(word.take()),
            '\'' => {
                let text = word.get_or_insert_with(String::new);
                loop { match chars.next()? { '\'' => break, c => text.push(c) } }
            }
            '"' => {
                let text = word.get_or_insert_with(String::new);
                loop {
                    match chars.next()? {
                        '"' => break,
                        '\\' => match chars.next()? {
                            '\n' => (),
                            c @ ('"' | '\\' | '`' | '$') => text.push(c),
                            c => text.extend(['\\', c]),
                        },
                        c => text.push(c),
                    }
                }
            }
            '\\' => match chars.next()? { '\n' => (), c => word.get_or_insert_with(String::new).push(c) },
            '#' if matches!(before, None | Some(' ' | '\n')) => while chars.peek().is_some_and(|c| *c != '\n') { chars.next(); },
            c => word.get_or_insert_with(String::new).push(c),
        }
        before = Some(c);
    }
    words.extend(word);
    Some(words)
}

fn executable(path: &Path) -> bool {
    CString::new(path.as_os_str().as_bytes()).is_ok_and(|name| {
        // SAFETY: a valid C string.
        !path.is_dir() && unsafe { libc::access(name.as_ptr(), libc::X_OK) } == 0
    })
}

/// Where a desktop entry would look, starting in its working directory.
fn installed(program: &str, folder: &str) -> bool {
    if program.is_empty() { return false; }
    let base = Path::new(folder);
    if program.contains('/') || !folder.is_empty() {
        if executable(&base.join(program)) { return true; }
        if program.contains('/') { return false; }
    }
    let path = env::var_os("PATH").unwrap_or_else(|| "/bin:/usr/bin:.".into());
    let found = env::split_paths(&path).any(|dir| executable(&dir.join(program)));
    found
}

pub(super) struct App {
    pub(super) path: PathBuf, pub(super) label: String, pub(super) hidden: bool, pub(super) shown: bool,
    pub(super) runs: bool, pub(super) uris: bool,
    /// Separate from Exec eligibility: both login and folder opening support bus activation.
    pub(super) dbus: bool, pub(super) ambiguous: bool,
    /// `MimeType`, in lowercase.
    pub(super) types: Vec<String>,
    // The exact installed entry seen by the one-file chooser.
    revision: super::snap_zones::Stamp, terminal: bool, exec: String,
}

/// The installed filename, not a flattened XDG ID or a symlink target.
pub(super) fn bus_name(app: &App) -> Option<&str> {
    let name = app.path.file_name()?.to_str()?.strip_suffix(".desktop")?;
    if name.ends_with('.') { return None; }
    zbus::names::WellKnownName::try_from(name).ok()?;
    Some(name)
}

/// What decides how an entry is shown.
pub(super) struct Place { languages: Vec<String>, desktops: Vec<String> }

impl Place {
    pub(super) fn new(languages: &str, desktops: &str) -> Self {
        let mut names = Vec::new();
        for locale in languages.split(':').filter(|locale| !locale.is_empty()) {
            let (rest, modifier) = locale.find('@').map_or((locale, ""), |at| locale.split_at(at));
            let (rest, codeset) = rest.find('.').map_or((rest, ""), |at| rest.split_at(at));
            let (language, territory) = rest.find('_').map_or((rest, ""), |at| rest.split_at(at));
            for modifier in [modifier, ""] { for territory in [territory, ""] { for codeset in [codeset, ""] {
                let name = format!("{language}{territory}{codeset}{modifier}");
                if !names.contains(&name) { names.push(name); }
            } } }
        }
        let desktops = desktops.split(':')
            .filter(|name| !name.is_empty() && name.bytes().all(|b| b.is_ascii_alphanumeric() || b"-_".contains(&b)));
        Self { languages: names, desktops: desktops.map(str::to_owned).collect() }
    }

    fn current() -> Self {
        let languages = ["LANGUAGE", "LC_ALL", "LC_MESSAGES", "LANG"].into_iter().map(text_var).find(|value| !value.is_empty());
        Self::new(&languages.unwrap_or_default(), &text_var("XDG_CURRENT_DESKTOP"))
    }

    /// An installed application, or None where GLib would not load it.
    fn app(&self, path: &Path, ambiguous: bool) -> Option<App> {
        let file = OpenOptions::new().read(true).custom_flags(libc::O_NONBLOCK).open(path).ok()?;
        let info = file.metadata().ok()?;
        if !info.is_file() { return None; }
        let mut raw = Vec::new();
        file.take(MAX_ENTRY + 1).read_to_end(&mut raw).ok()?;
        if raw.len() as u64 > MAX_ENTRY { return None; }
        let keys = entry_keys(&raw)?;
        let text = |key: &str| keys.get(key.as_bytes()).and_then(|raw| unescape(raw));
        let flag = |key: &str| keys.get(key.as_bytes()).is_some_and(|raw| [&b"true"[..], b"1"].contains(&trim_end(raw)));
        let local = |key: &str| self.languages.iter().find_map(|name| text(&format!("{key}[{name}]"))).or_else(|| text(key));
        if text("Type")? != "Application" { return None; }
        let folder = text("Path").unwrap_or_default();
        let exec = text("Exec").unwrap_or_default();
        if text("TryExec").is_some_and(|name| !name.is_empty() && !installed(&name, &folder)) { return None; }
        if !exec.is_empty() && !installed(&program(&exec)?, &folder) { return None; }
        // The first of this session's desktops that a list names.
        let named = |key: &str| {
            let list = unescape_list(keys.get(key.as_bytes())?, Some(';'))?;
            Some(self.desktops.iter().position(|desktop| list.contains(desktop)))
        };
        let shown = match (named("OnlyShowIn"), named("NotShowIn").flatten()) {
            (Some(Some(only)), not) => not.map_or(true, |not| only <= not),
            (Some(None), _) => false,
            (None, not) => not.is_none(),
        };
        let label = local("X-GNOME-FullName").or_else(|| local("Name")).unwrap_or_else(|| "Unnamed".into());
        let types = keys.get(&b"MimeType"[..]).and_then(|raw| unescape_list(raw, Some(';'))).unwrap_or_default();
        let types = types.into_iter().filter(|name| !name.is_empty()).map(|name| name.to_ascii_lowercase()).collect();
        Some(App { path: path.to_owned(), label, hidden: flag("Hidden"), shown: shown && !flag("NoDisplay"),
            dbus: flag("DBusActivatable"), ambiguous,
            runs: !exec.is_empty(), uris: exec.contains("%u") || exec.contains("%U"), types,
            revision: super::snap_zones::stamp(&info), terminal: flag("Terminal"), exec })
    }
}

/// Plain text only, for a label.
pub(super) fn label(app: &App, id: &str) -> String {
    let name = if app.label.is_empty() { id } else { &app.label };
    let name: String = name.chars().filter(|c| !hidden(*c)).collect();
    let name: String = name.trim().chars().take(160).collect();
    if name.is_empty() { id.to_owned() } else { name }
}

/// Keep the existing last path per ID, but remember when a flattened ID
/// has no unique basename within this data root.
struct Entry { path: PathBuf, ambiguous: bool }

/// Every desktop entry below each applications folder, most important first.
pub(super) struct Catalog { roots: Vec<HashMap<String, Entry>>, place: Place }

impl Catalog {
    pub(super) fn new(data: impl IntoIterator<Item = PathBuf>, place: Place) -> Self {
        fn scan(folder: &Path, prefix: &str, depth: usize, found: &mut HashMap<String, Entry>) {
            let Ok(entries) = fs::read_dir(folder) else { return };
            for entry in entries.flatten() {
                let Ok(name) = entry.file_name().into_string() else { continue };
                let path = entry.path();
                if name.ends_with(".desktop") {
                    let id = format!("{prefix}{name}");
                    let ambiguous = found.contains_key(&id);
                    found.insert(id, Entry { path, ambiguous });
                } else if depth < MAX_DEPTH && path.is_dir() { scan(&path, &format!("{prefix}{name}-"), depth + 1, found); }
            }
        }
        let roots = data.into_iter().filter(|path| path.is_absolute()).map(|path| {
            let mut found = HashMap::new();
            scan(&path.join("applications"), "", 0, &mut found);
            found
        }).collect();
        Self { roots, place }
    }

    pub(super) fn current() -> Self {
        let own = Some(text_var("XDG_DATA_HOME")).filter(|path| !path.is_empty()).map(PathBuf::from)
            .or_else(|| home().map(|home| home.join(".local/share")));
        let shared = Some(text_var("XDG_DATA_DIRS")).filter(|dirs| !dirs.is_empty()).unwrap_or_else(|| "/usr/local/share:/usr/share".into());
        Self::new(own.into_iter().chain(shared.split(':').map(PathBuf::from)), Place::current())
    }

    /// By ID; a broken entry gives way to the next folder's.
    pub(super) fn find(&self, id: &str) -> Option<App> {
        self.roots.iter().filter_map(|root| root.get(id)).find_map(|entry| self.place.app(&entry.path, entry.ambiguous))
    }

    /// Every entry that `find` would load, by ID.
    pub(super) fn apps(&self) -> HashMap<String, App> {
        let mut apps = HashMap::new();
        for id in self.roots.iter().flat_map(HashMap::keys) {
            if apps.contains_key(id) || !valid_id(id) { continue; }
            if let Some(app) = self.find(id) { apps.insert(id.clone(), app); }
        }
        apps
    }

    /// Those that may be started at login. A broken entry hides others here.
    fn startup(&self, wanted: Option<&[String]>) -> HashMap<String, App> {
        let (mut seen, mut apps) = (HashSet::new(), HashMap::new());
        for (id, entry) in self.roots.iter().flatten() {
            if !seen.insert(id) || !valid_id(id) || wanted.is_some_and(|wanted| !wanted.contains(id)) { continue; }
            if let Some(app) = self.place.app(&entry.path, entry.ambiguous).filter(|app| startup_target(app, false).is_some()) {
                apps.insert(id.clone(), app);
            }
        }
        apps
    }
}

/// (ID, label) rows in the order they are listed.
pub(super) fn sorted(mut rows: Vec<(String, String)>) -> Vec<(String, String)> {
    rows.sort_by_cached_key(|(id, label)| (default_case_fold_str(label), id.clone()));
    rows
}

// ---- private files ---------------------------------------------------------------

pub(super) fn private(info: &fs::Metadata) -> bool {
    // SAFETY: no arguments.
    info.uid() == unsafe { libc::getuid() } && info.mode() & 0o077 == 0
}

/// An exclusive lock that ends with the returned file.
pub(super) fn lock(path: &Path) -> Option<File> {
    let file = OpenOptions::new().read(true).write(true).create(true).truncate(false).mode(0o600)
        .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK).open(path).ok()?;
    let info = file.metadata().ok()?;
    if !info.is_file() || info.nlink() != 1 || !private(&info) { return None; }
    // SAFETY: an open descriptor.
    (unsafe { libc::flock(file.as_raw_fd(), libc::LOCK_EX | libc::LOCK_NB) } == 0).then_some(file)
}

// ---- default apps ----------------------------------------------------------------

const TYPES: [&str; 10] = ["x-scheme-handler/https", "x-scheme-handler/http", "x-scheme-handler/mailto", "inode/directory",
    "application/pdf", "text/plain", "image/jpeg", "image/png", "audio/mpeg", "video/mp4"];
const NO_TYPE: Refusal = refusal("association-type", "지원하는 파일 형식을 선택하세요.");
const NO_GIO: Refusal = refusal("association-unavailable", "기본 앱 설정에는 GIO 도구(gio)가 필요합니다.");
const UNREAD: Refusal = refusal("association-unavailable", "기본 앱을 확인하지 못했습니다. 다시 시도하세요.");
const UNSAFE: Refusal = refusal("association-unavailable", "기본 앱 설정을 안전하게 변경할 수 없습니다. 다시 시도하세요.");
const BAD_CHOICE: Refusal = refusal("association-id", "연결 프로그램을 다시 선택하세요.");

struct Associations { current: Option<String>, ids: Vec<String>, value: Value }

/// The default and the recommended IDs, from `gio mime TYPE` in the C locale.
fn parse_mime(text: &str) -> (Option<&str>, Vec<&str>) {
    let first = text.lines().next().unwrap_or("");
    let current = if first.starts_with("Default ") { first.rsplit(": ").next() } else { None };
    let listed = text.lines().skip_while(|line| !line.starts_with("Recommended ")).skip(1);
    (current, listed.map_while(|line| line.strip_prefix('\t')).collect())
}

fn gio_mime(args: &[&str]) -> Option<String> {
    let (0, raw) = tool("gio", &[&["mime"], args].concat(), Duration::from_secs(4), 1 << 20)? else { return None };
    String::from_utf8(raw).ok()
}

fn associations(catalog: &Catalog, mime: &str) -> Reply<Associations> {
    let text = gio_mime(&[mime]).ok_or(UNREAD)?;
    // Empty or malformed output is not evidence that no default exists.
    if !text.starts_with("Default ") && !text.starts_with("No default ") { return Err(UNREAD); }
    let (mut current, listed) = parse_mime(&text);
    let scheme = mime.starts_with("x-scheme-handler/");
    // GLib skips a default that cannot open an address.
    let opens = |id: &str| catalog.find(id).is_some_and(|app| app.uris);
    if scheme && current.is_some_and(|id| !opens(id)) { current = listed.iter().copied().find(|id| opens(id)); }
    let current_row = match current {
        None => Value::Null,
        Some(id) if !valid_id(id) => return Err(refusal("association-id", "기본 앱의 식별자를 확인하지 못했습니다.")),
        Some(id) => json!({"id": id, "label": catalog.find(id).map_or_else(|| id.to_owned(), |app| label(&app, id))}),
    };
    let mut seen = HashSet::new();
    let mut rows = sorted(listed.into_iter().filter(|id| valid_id(id) && seen.insert(*id)).filter_map(|id| {
        let app = catalog.find(id).filter(|app| !app.hidden && app.shown && (app.uris || !scheme))?;
        Some((id.to_owned(), label(&app, id)))
    }).collect());
    let ids = rows.iter().map(|(id, _)| id.clone()).collect();
    rows.truncate(100);
    let apps: Vec<Value> = rows.iter().map(|(id, label)| json!({"id": id, "label": label})).collect();
    Ok(Associations { current: current.map(str::to_owned), ids, value: json!({"mime": mime, "current": current_row, "apps": apps}) })
}

/// Same effective handler and untruncated recommendations as the per-type editor.
pub(super) fn effective_apps(catalog: &Catalog, mime: &str) -> Reply<(Option<String>, Vec<String>)> {
    let found = associations(catalog, mime)?;
    Ok((found.current, found.ids))
}

fn default_app(mime: &str) -> Reply<Value> {
    if !TYPES.contains(&mime) { return Err(NO_TYPE); }
    which("gio").ok_or(NO_GIO)?;
    associations(&Catalog::current(), mime).map(|found| found.value)
}

/// One explicitly chosen association; GLib writes the user's mimeapps.list.
fn set_default_app(mime: &str, choice: &str, expected: &str) -> Reply<Value> {
    if !TYPES.contains(&mime) { return Err(NO_TYPE); }
    which("gio").ok_or(NO_GIO)?;
    if !valid_id(choice) || !(expected.is_empty() || valid_id(expected)) { return Err(BAD_CHOICE); }
    let runtime = PathBuf::from(text_var("XDG_RUNTIME_DIR"));
    let safe = runtime.is_absolute() && fs::symlink_metadata(&runtime).is_ok_and(|info| info.is_dir() && private(&info));
    let _lock = safe.then(|| lock(&runtime.join("marshmallow-default-apps.lock"))).flatten().ok_or(UNSAFE)?;
    let catalog = Catalog::current();
    let found = associations(&catalog, mime)?;
    if found.current.as_deref().unwrap_or("") != expected || !found.ids.iter().any(|id| id == choice) {
        return Err(refusal("association-changed", "기본 앱 또는 후보가 바뀌었습니다. 새로 고침한 뒤 다시 선택하세요."));
    }
    if choice != expected && gio_mime(&[mime, choice]).is_none() {
        return Err(refusal("association-write", "기본 앱을 변경하지 못했습니다."));
    }
    let result = associations(&catalog, mime)?;
    if result.current.as_deref() != Some(choice) {
        return Err(refusal("association-unconfirmed", "변경 결과를 확인하지 못했습니다. 새로 고침하세요."));
    }
    Ok(result.value)
}

// ---- startup apps ----------------------------------------------------------------

const FAILED: Refusal = refusal("startup-error", "자동 시작 목록을 확인하거나 저장하지 못했습니다. 새로 고침하세요.");
const UNMANAGED: Refusal = refusal("startup-unavailable", "자동 시작을 지원하는 관리형 로그인 프로필이 필요합니다.");
const BAD_ID: Refusal = refusal("startup-id", "자동 시작 앱을 다시 선택하세요.");
const NOT_LISTED: Refusal = refusal("startup-id", "앱이 목록에 없습니다.");
const NOT_ADDED: Refusal = refusal("startup-id", "앱을 추가할 수 없습니다. 목록을 확인하세요.");
const CHANGED: Refusal = refusal("startup-changed", "자동 시작 목록이 바뀌었습니다. 새로 고침하세요.");

fn startup_config(config: PathBuf) -> Reply<PathBuf> {
    if !config.is_absolute() || !config.canonicalize().is_ok_and(|path| path == config) {
        return Err(refusal("startup-config", "프로필 설정 경로를 확인할 수 없습니다."));
    }
    if !fs::symlink_metadata(&config).is_ok_and(|info| info.is_dir() && private(&info)) {
        return Err(refusal("startup-config", "개인 프로필 설정 경로가 필요합니다."));
    }
    Ok(config)
}

/// The profile's configuration and this login's private folder.
fn startup_context() -> Reply<(PathBuf, PathBuf)> {
    if text_var("MARSHMALLOW_STANDALONE") != "1" || text_var("MARSHMALLOW_STARTUP_APPS") != "1" || !managed() { return Err(UNMANAGED); }
    let config = startup_config(text_var("XDG_CONFIG_HOME").into())?;
    let session = control().1.parent().map(Path::to_owned).ok_or(UNMANAGED)?;
    Ok((config, session))
}

fn startup_read(config: &Path) -> Reply<Vec<String>> {
    let opened = OpenOptions::new().read(true).custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK).open(config.join(STARTUP_FILE));
    let file = match opened {
        Err(error) if error.kind() == io::ErrorKind::NotFound => return Ok(Vec::new()),
        opened => opened.map_err(|_| FAILED)?,
    };
    if !file.metadata().is_ok_and(|info| info.is_file() && info.nlink() == 1 && private(&info)) {
        return Err(refusal("startup-config", "자동 시작 목록의 권한을 확인하세요."));
    }
    let mut raw = Vec::new();
    file.take(16385).read_to_end(&mut raw).map_err(|_| FAILED)?;
    if raw.len() > 16384 { return Err(refusal("startup-config", "자동 시작 목록이 너무 큽니다.")); }
    let value: Value = serde_json::from_slice(&raw).map_err(|_| FAILED)?;
    serde_json::from_value(value).ok().filter(|ids: &Vec<String>| {
        ids.len() <= STARTUP_LIMIT && ids.iter().all(|id| valid_id(id)) && ids.iter().collect::<HashSet<_>>().len() == ids.len()
    }).ok_or(refusal("startup-config", "자동 시작 목록 형식을 확인하세요."))
}

fn startup_save(config: &Path, ids: &[String]) -> io::Result<()> {
    let staged = config.join(format!(".startup-{}", std::process::id()));
    let write = || {
        let mut file = OpenOptions::new().write(true).create_new(true).mode(0o600).custom_flags(libc::O_NOFOLLOW).open(&staged)?;
        file.write_all(json!(ids).to_string().as_bytes())?;
        file.sync_all()?;
        fs::rename(&staged, config.join(STARTUP_FILE))
    };
    // Left by an earlier process with this ID.
    let _ = fs::remove_file(&staged);
    let saved = write();
    if saved.is_err() { let _ = fs::remove_file(&staged); }
    saved
}

fn startup_snapshot(ids: &[String], apps: &HashMap<String, App>) -> Value {
    let selected: Vec<Value> = ids.iter().map(|id| {
        let app = apps.get(id);
        json!({"id": id, "label": app.map_or_else(|| id.clone(), |app| label(app, id)), "available": app.is_some()})
    }).collect();
    let rows = sorted(apps.iter().filter(|(id, _)| !ids.contains(id)).map(|(id, app)| (id.clone(), label(app, id))).collect());
    let listed: Vec<Value> = rows.iter().take(300).map(|(id, label)| json!({"id": id, "label": label})).collect();
    json!({"selected": selected, "apps": listed, "truncated": rows.len() > 300})
}

fn startup_list() -> Reply<Value> {
    let (config, _) = startup_context()?;
    Ok(startup_snapshot(&startup_read(&config)?, &Catalog::current().startup(None)))
}

fn startup_edit(config: &Path, session: &Path, catalog: &Catalog, action: &str, id: &str, expected: &str) -> Reply<Value> {
    if !valid_id(id) || expected.chars().count() > 16384 { return Err(BAD_ID); }
    // No edits until this login has read its list: they apply from the next one.
    if !session.join("startup-apps.ready").is_file() {
        return Err(refusal("startup-not-ready", "로그인 준비 중입니다. 새로 고침한 뒤 다시 시도하세요."));
    }
    let mut ids = startup_read(config)?;
    let expected: Value = serde_json::from_str(expected).map_err(|_| FAILED)?;
    if expected != json!(ids) { return Err(CHANGED); }
    let apps = catalog.startup(None);
    match (action, ids.iter().position(|item| item == id)) {
        ("add", None) if apps.contains_key(id) && ids.len() < STARTUP_LIMIT => ids.push(id.to_owned()),
        ("add", _) => return Err(NOT_ADDED),
        (_, Some(index)) => { ids.remove(index); }
        (_, None) => return Err(NOT_LISTED),
    }
    startup_save(config, &ids).map_err(|_| FAILED)?;
    Ok(startup_snapshot(&ids, &apps))
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
enum StartupTarget<'a> { Activate(&'a str), Exec(&'a Path) }

/// The generated profile sets this only after its bus accepted the display.
fn bus_has_display() -> bool {
    let (display, bus) = (text_var("WAYLAND_DISPLAY"), text_var("DBUS_SESSION_BUS_ADDRESS"));
    !display.is_empty() && !bus.is_empty() && text_var("MARSHMALLOW_BUS_DISPLAY") == format!("{display}@{bus}")
}

/// Use the same rule for listing, editing and starting. A flat/nested
/// collision must not select a different launch route by directory order.
/// An activated app gets the bus's environment, so an entry with its own
/// command keeps using it unless the bus is known to have this display.
fn startup_target(app: &App, bus_has_display: bool) -> Option<StartupTarget<'_>> {
    if app.hidden || !app.shown || app.ambiguous { return None; }
    let name = if app.dbus { bus_name(app) } else { None };
    match name {
        Some(name) if bus_has_display || !app.runs => Some(StartupTarget::Activate(name)),
        _ => app.runs.then_some(StartupTarget::Exec(&app.path)),
    }
}

const LAUNCH_LIMIT: Duration = Duration::from_secs(10);

/// Share the remaining time so a slow app cannot starve later entries.
fn startup_budget(remaining: Duration, entries: usize) -> Duration {
    remaining.checked_div(entries as u32).unwrap_or_default().min(LAUNCH_LIMIT)
}

/// Once per login: a restarted shell must not start everything again.
fn startup_run(config: &Path, session: &Path, catalog: impl FnOnce() -> Catalog, bus_has_display: bool,
               launch: impl Fn(StartupTarget<'_>, Duration) -> bool, alive: impl Fn() -> bool) -> Reply<Value> {
    // Leave headroom for the shell's 60-second bridge deadline.
    let deadline = Instant::now() + Duration::from_secs(50);
    let claim = |name: &str| OpenOptions::new().write(true).create_new(true).mode(0o600).custom_flags(libc::O_NOFOLLOW).open(session.join(name));
    match claim("startup-apps.started") {
        Err(error) if error.kind() == io::ErrorKind::AlreadyExists => return Ok(json!({"alreadyStarted": true, "failed": []})),
        claimed => claimed.map_err(|_| FAILED)?,
    };
    let ids = startup_read(config)?;
    claim("startup-apps.ready").map_err(|_| FAILED)?;
    let mut failed = Vec::new();
    if !ids.is_empty() {
        let apps = catalog().startup(Some(&ids));
        let mut activated = HashMap::new();
        for (index, id) in ids.iter().enumerate() {
            if !alive() { failed.extend_from_slice(&ids[index..]); break; }
            let budget = startup_budget(deadline.saturating_duration_since(Instant::now()), ids.len() - index);
            if budget.is_zero() { failed.extend_from_slice(&ids[index..]); break; }
            let started = match apps.get(id).and_then(|app| startup_target(app, bus_has_display)) {
                // Two distinct IDs can address the same service. An error or
                // missing reply is not permission to send another Activate.
                Some(target @ StartupTarget::Activate(name)) => *activated.entry(name).or_insert_with(|| launch(target, budget)),
                Some(target) => launch(target, budget),
                None => false,
            };
            if !started { failed.push(id.clone()); }
        }
    }
    Ok(json!({"alreadyStarted": false, "failed": failed}))
}

fn launch_startup(target: StartupTarget<'_>, budget: Duration) -> bool {
    match target {
        StartupTarget::Exec(path) => launch(path, budget),
        // gio launch loads a key file without its bus identity. Send one
        // Activate and wait for the reply, never falling back to Exec.
        StartupTarget::Activate(name) => on_bus(budget, async {
            let conn = zbus::Connection::session().await?;
            let path = format!("/{}", name.replace('.', "/").replace('-', "_"));
            let platform = HashMap::<&str, zbus::zvariant::Value<'_>>::new();
            conn.call_method(Some(name), path.as_str(), Some("org.freedesktop.Application"), "Activate", &platform).await
        }).is_some_and(|reply| reply.body().is_empty()),
    }
}

/// GLib starts the app, which must not inherit this helper's reply pipe.
fn launch(path: &Path, budget: Duration) -> bool {
    let Some(gio) = which("gio") else { return false };
    launch_request(Command::new(gio).arg("launch").arg(path), budget)
}

fn launch_request(command: &mut Command, budget: Duration) -> bool {
    let child = command.stdin(Stdio::null()).stdout(Stdio::null()).stderr(Stdio::null()).spawn();
    let Ok(mut child) = child else { return false };
    match wait_child(&mut child, Instant::now() + budget, false) {
        Ok(Waited::Exited(code)) => code == 0,
        _ => { let _ = child.kill(); false }
    }
}

/// A fixed, installed tool that another surface offers to open (such as the printer settings).
pub(super) struct KnownApp { path: PathBuf, label: String }

fn known_in(catalog: &Catalog, ids: &[&str]) -> Option<KnownApp> {
    ids.iter().filter(|id| valid_id(id)).find_map(|id| {
        let app = catalog.find(id).filter(|app| !app.hidden && app.runs)?;
        Some(KnownApp { label: label(&app, id), path: app.path })
    })
}

/// The first of these desktop IDs that is installed and can be started. A
/// settings module may be NoDisplay and still be the right tool to open.
pub(super) fn find_known(ids: &[&str]) -> Option<KnownApp> { known_in(&Catalog::current(), ids) }

pub(super) fn known_label(app: &KnownApp) -> &str { &app.label }

/// GLib's `gio launch` starts this installed tool.
pub(super) fn launch_known(app: &KnownApp) -> bool { launch(&app.path, LAUNCH_LIMIT) }

/// None for anything that is not exactly one known request.
pub(super) fn dispatch(args: &[&str]) -> Option<Reply<Value>> {
    Some(match *args {
        ["open-with-list" | "open-with", ..] => open_with::dispatch(args),
        ["default-app", mime] => default_app(mime),
        ["set-default-app", mime, choice, expected] => set_default_app(mime, choice, expected),
        ["startup-apps"] => startup_list(),
        ["startup-apps", action @ ("add" | "remove"), id, expected] => startup_context().and_then(|(config, session)| {
            let _lock = lock(&config.join("marshmallow-startup-apps.lock")).ok_or(FAILED)?;
            startup_edit(&config, &session, &Catalog::current(), action, id, expected)
        }),
        ["startup-apps-run"] =>
            startup_context().and_then(|(config, session)| startup_run(&config, &session, Catalog::current, bus_has_display(), launch_startup, managed)),
        _ => return None,
    })
}

#[path = "open_with.rs"]
mod open_with;

#[cfg(test)]
#[path = "desktop_apps_tests.rs"]
mod tests;
