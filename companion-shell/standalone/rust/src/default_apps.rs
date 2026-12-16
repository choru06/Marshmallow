// SPDX-License-Identifier: MIT
//! Default apps by category, read by the XDG MIME Applications Associations
//! rules (mimeapps.list), and opening a folder when its default cannot be used.
use super::{desktop_apps::{bus_name, effective_apps, label, lock, private, sorted, valid_id, App, Catalog},
            shell_helpers::{hidden, home, readable_dir, refusal, run_tool_in, which, Refusal, Reply, NO_FILE_MANAGER}};
use crate::capture::hand_off;
use serde_json::{json, Value};
use std::{collections::{HashMap, HashSet}, env, fs::{self, File, OpenOptions}, io::{self, Read, Write},
          os::unix::fs::{DirBuilderExt, MetadataExt, OpenOptionsExt, PermissionsExt}, path::{Path, PathBuf},
          process::{Command, Stdio}, time::Duration};

const MAX_LIST: u64 = 1 << 20;
const LIST: &str = "mimeapps.list";
const GROUP: &str = "Default Applications";
const FOLDER: &str = "inode/directory";

/// (name, label, types). Every type of a category is set together.
type Category = (&'static str, &'static str, &'static [&'static str]);
const CATEGORIES: [Category; 8] = [
    ("web", "웹 브라우저", &["x-scheme-handler/http", "x-scheme-handler/https"]),
    ("mail", "메일", &["x-scheme-handler/mailto"]),
    ("folder", "폴더", &[FOLDER]),
    ("pdf", "PDF", &["application/pdf"]),
    ("image", "이미지", &["image/jpeg", "image/png"]),
    ("music", "음악", &["audio/mpeg"]),
    ("video", "동영상", &["video/mp4"]),
    ("text", "텍스트", &["text/plain"]),
];

const NO_CATEGORY: Refusal = refusal("association-category", "기본 앱 범주를 다시 선택하세요.");
const BAD_ID: Refusal = refusal("association-id", "연결 프로그램을 다시 선택하세요.");
const NO_CONFIRM: Refusal = refusal("association-confirm", "기본 앱 변경을 확인한 뒤 다시 시도하세요.");
const NO_CONFIG: Refusal = refusal("association-unavailable", "사용자 설정 폴더를 확인하지 못했습니다.");
const BUSY: Refusal = refusal("association-unavailable", "기본 앱 설정을 안전하게 변경할 수 없습니다. 다시 시도하세요.");
const UNSAFE: Refusal = refusal("association-config", "기본 앱 설정 파일(mimeapps.list)을 안전하게 변경할 수 없습니다. 파일 종류와 권한을 확인하세요.");
const CHANGED: Refusal = refusal("association-changed", "기본 앱 설정이 바뀌었습니다. 새로 고침한 뒤 다시 선택하세요.");
const NOT_WRITTEN: Refusal = refusal("association-write", "기본 앱을 변경하지 못했습니다.");
const SHADOWED: Refusal = refusal("association-shadowed", "데스크톱 전용 설정이 우선하므로 변경해도 적용되지 않습니다. 해당 설정 파일을 확인하세요.");
const UNCONFIRMED: Refusal = refusal("association-unconfirmed", "변경 결과를 확인하지 못했습니다. 새로 고침하세요.");
const NO_FOLDER: Refusal = refusal("folder-invalid", "열 수 있는 폴더의 절대 경로를 입력하세요.");
const OPEN_FAILED: Refusal = refusal("file-manager-open-failed", "파일 관리자를 열지 못했습니다. 기본 파일 관리자를 확인하세요.");
const OPEN_UNKNOWN: Refusal = refusal("file-manager-open-unknown", "파일 관리자가 폴더 열기 요청을 받았는지 확인하지 못했습니다. 열린 창을 확인하세요.");

// ---- mimeapps.list ---------------------------------------------------------------

/// One mimeapps.list: each group's desktop IDs by lowercase type. A later key wins.
#[derive(Debug, Default, PartialEq)]
struct MimeApps { defaults: HashMap<String, Vec<String>>, added: HashMap<String, Vec<String>>, removed: HashMap<String, Vec<String>> }

fn header(line: &str) -> Option<&str> { line.strip_prefix('[')?.strip_suffix(']') }

fn parse_list(text: &str) -> MimeApps {
    let (mut apps, mut group) = (MimeApps::default(), None);
    for line in text.lines().map(str::trim) {
        if line.is_empty() || line.starts_with('#') { continue; }
        if let Some(name) = header(line) {
            group = match name { GROUP => Some(0), "Added Associations" => Some(1), "Removed Associations" => Some(2), _ => None };
            continue;
        }
        let (Some(group), Some((key, value))) = (group, line.split_once('=')) else { continue };
        let ids = value.split(';').map(str::trim).filter(|id| valid_id(id)).map(str::to_owned).collect();
        let map = match group { 0 => &mut apps.defaults, 1 => &mut apps.added, _ => &mut apps.removed };
        map.insert(key.trim().to_ascii_lowercase(), ids);
    }
    apps
}

/// XDG_CURRENT_DESKTOP's names, in lowercase.
fn desktops(value: &str) -> Vec<String> {
    value.split(':').filter(|name| !name.is_empty() && name.bytes().all(|b| b.is_ascii_alphanumeric() || b"-_".contains(&b)))
        .map(str::to_ascii_lowercase).collect()
}

/// Every mimeapps.list, most important first: each folder's desktop lists, then its own.
fn list_paths(config: &[PathBuf], data: &[PathBuf], desktops: &[String]) -> Vec<PathBuf> {
    let names: Vec<String> = desktops.iter().map(|name| format!("{name}-{LIST}")).chain([LIST.to_owned()]).collect();
    let folders = config.iter().cloned().chain(data.iter().map(|dir| dir.join("applications")));
    folders.filter(|dir| dir.is_absolute()).flat_map(|dir| names.iter().map(move |name| dir.join(name))).collect()
}

/// The user's configuration folder and every list.
struct Places { config: PathBuf, lists: Vec<PathBuf> }

fn var_path(name: &str) -> Option<PathBuf> { env::var_os(name).map(PathBuf::from).filter(|path| path.is_absolute()) }

fn var_dirs(name: &str, default: &str) -> Vec<PathBuf> {
    let value = env::var(name).ok().filter(|value| !value.is_empty()).unwrap_or_else(|| default.into());
    value.split(':').map(PathBuf::from).filter(|path| path.is_absolute()).collect()
}

fn places() -> Option<Places> {
    let config = var_path("XDG_CONFIG_HOME").or_else(|| home().map(|home| home.join(".config")))?;
    let data = var_path("XDG_DATA_HOME").or_else(|| home().map(|home| home.join(".local/share")));
    let configs: Vec<PathBuf> = std::iter::once(config.clone()).chain(var_dirs("XDG_CONFIG_DIRS", "/etc/xdg")).collect();
    let datas: Vec<PathBuf> = data.into_iter().chain(var_dirs("XDG_DATA_DIRS", "/usr/local/share:/usr/share")).collect();
    let lists = list_paths(&configs, &datas, &desktops(&env::var("XDG_CURRENT_DESKTOP").unwrap_or_default()));
    Some(Places { config, lists })
}

fn read_text(path: &Path) -> Option<String> {
    let file = OpenOptions::new().read(true).custom_flags(libc::O_NONBLOCK).open(path).ok()?;
    if !file.metadata().ok()?.is_file() { return None; }
    let mut raw = Vec::new();
    file.take(MAX_LIST + 1).read_to_end(&mut raw).ok()?;
    if raw.len() as u64 > MAX_LIST { return None; }
    String::from_utf8(raw).ok()
}

/// The lists that can be read, in order.
fn read_lists(paths: &[PathBuf]) -> Vec<(PathBuf, MimeApps)> {
    paths.iter().filter_map(|path| Some((path.clone(), parse_list(&read_text(path)?)))).collect()
}

// ---- resolution ------------------------------------------------------------------

/// Installed and able to take the type; GLib skips a default that cannot open an address.
fn usable(app: &App, mime: &str) -> bool {
    if app.hidden { return false; }
    if mime == FOLDER {
        // A flat/nested collision can mix Exec and D-Bus entries. Neither
        // should win just because the directory happened to list it last.
        if app.ambiguous { return false; }
        if app.dbus { return bus_name(app).is_some(); }
    }
    app.runs && (app.uris || !mime.starts_with("x-scheme-handler/"))
}

/// An app chosen for a type, and the list that named it: None for an associated fallback.
#[derive(Debug, PartialEq)]
struct Choice { id: String, file: Option<PathBuf> }

#[derive(Debug, Default, PartialEq)]
struct Resolved {
    current: Option<Choice>,
    /// The first default any list names, installed or not.
    configured: Option<String>,
    /// Usable apps associated with the type, most preferred first.
    associated: Vec<String>,
}

fn resolve(lists: &[(PathBuf, MimeApps)], apps: &HashMap<String, App>, mime: &str) -> Resolved {
    let fits = |id: &str| apps.get(id).is_some_and(|app| usable(app, mime));
    let mut resolved = Resolved::default();
    // Removals apply to their own list and less important ones, and to every entry's MimeType.
    let mut removed: HashSet<String> = HashSet::new();
    for (_, list) in lists {
        removed.extend(list.removed.get(mime).into_iter().flatten().cloned());
        for id in list.added.get(mime).into_iter().flatten() {
            if !removed.contains(id) && !resolved.associated.contains(id) && fits(id) { resolved.associated.push(id.clone()); }
        }
    }
    let mut declared: Vec<&String> = apps.iter()
        .filter(|(id, app)| app.types.iter().any(|name| name == mime) && !removed.contains(*id) && fits(id)).map(|(id, _)| id).collect();
    declared.sort();
    for id in declared { if !resolved.associated.contains(id) { resolved.associated.push(id.clone()); } }
    // The first installed default of the most important list that names one.
    for (path, list) in lists {
        for id in list.defaults.get(mime).into_iter().flatten() {
            if resolved.configured.is_none() { resolved.configured = Some(id.clone()); }
            if resolved.current.is_none() && fits(id) { resolved.current = Some(Choice { id: id.clone(), file: Some(path.clone()) }); }
        }
    }
    if resolved.current.is_none() {
        resolved.current = resolved.associated.first().map(|id| Choice { id: id.clone(), file: None });
    }
    resolved
}

fn app_row(apps: &HashMap<String, App>, id: &str) -> Value {
    json!({"id": id, "label": apps.get(id).map_or_else(|| id.to_owned(), |app| label(app, id))})
}

fn choice_row(apps: &HashMap<String, App>, choice: Option<&Choice>) -> Value {
    let Some(choice) = choice else { return Value::Null };
    let mut row = app_row(apps, &choice.id);
    row["source"] = json!(if choice.file.is_some() { "default" } else { "fallback" });
    row["file"] = json!(choice.file.as_ref().map(|file| file.to_string_lossy()));
    row
}

/// Apps that may be shown and are associated with every type of a category, by name.
fn candidates(resolved: &[Resolved], apps: &HashMap<String, App>) -> Vec<(String, String)> {
    let Some((first, rest)) = resolved.split_first() else { return Vec::new() };
    sorted(first.associated.iter().filter(|id| rest.iter().all(|other| other.associated.contains(id)))
        .filter_map(|id| apps.get(id).filter(|app| app.shown).map(|app| (id.clone(), label(app, id)))).collect())
}

/// A category's row and every candidate ID.
fn category_row(lists: &[(PathBuf, MimeApps)], apps: &HashMap<String, App>, category: &Category) -> (Value, Vec<String>) {
    let resolved: Vec<_> = category.2.iter().map(|mime| resolve(lists, apps, mime)).collect();
    render_category(&resolved, apps, category)
}

fn render_category(resolved: &[Resolved], apps: &HashMap<String, App>, category: &Category) -> (Value, Vec<String>) {
    let (name, title, types) = *category;
    let current = |i: usize| resolved[i].current.as_ref().map(|choice| &choice.id);
    let mismatch = (1..resolved.len()).any(|i| current(i) != current(0));
    let rows = candidates(resolved, apps);
    let listed: Vec<Value> = rows.iter().take(100).map(|(id, label)| json!({"id": id, "label": label})).collect();
    let by_type: Vec<Value> = types.iter().zip(resolved).map(|(mime, found)| {
        json!({"mime": mime, "current": choice_row(apps, found.current.as_ref()), "configured": found.configured})
    }).collect();
    let row = json!({"category": name, "label": title, "types": types, "current": choice_row(apps, resolved[0].current.as_ref()),
        "mismatch": mismatch, "byType": by_type, "apps": listed, "truncated": rows.len() > 100});
    (row, rows.into_iter().map(|(id, _)| id).collect())
}

fn default_apps() -> Reply<Value> {
    let places = places().ok_or(NO_CONFIG)?;
    let (lists, apps) = (read_lists(&places.lists), Catalog::current().apps());
    let rows: Vec<Value> = CATEGORIES.iter().map(|category| category_row(&lists, &apps, category).0).collect();
    Ok(json!({"categories": rows, "file": places.config.join(LIST).to_string_lossy()}))
}

// Settings offers two pairs in addition to the original per-type editor.
// Its effective defaults must agree with that editor, even when GIO's
// implicit handler differs from the first desktop ID in alphabetical order.
struct Snapshot {
    row: Value,
    candidates: Vec<String>,
    current: Vec<Option<Choice>>,
    shadowed: Option<PathBuf>,
}

fn snapshot(places: &Places, category: &Category, use_gio: bool) -> Reply<Snapshot> {
    let lists = read_lists(&places.lists);
    let catalog = Catalog::current();
    let apps = catalog.apps();
    let mut resolved = Vec::new();
    for &mime in category.2 {
        let mut found = resolve(&lists, &apps, mime);
        if use_gio {
            let (current, recommended) = effective_apps(&catalog, mime)?;
            if found.current.as_ref().map(|choice| &choice.id) != current.as_ref() {
                found.current = current.map(|id| Choice { id, file: None });
            }
            let recommended: HashSet<_> = recommended.into_iter().collect();
            found.associated.retain(|id| recommended.contains(id) && apps.get(id).is_some_and(|app| !app.ambiguous));
        }
        resolved.push(found);
    }
    let (row, candidates) = render_category(&resolved, &apps, category);
    let shadowed = shadowing(&lists, &places.lists, &places.config.join(LIST), &apps, category.2).map(Path::to_owned);
    Ok(Snapshot { row, candidates, current: resolved.into_iter().map(|found| found.current).collect(), shadowed })
}

fn pair(name: &str) -> Option<&'static Category> {
    CATEGORIES.iter().find(|category| category.0 == name && category.2.len() == 2)
}

// ---- setting a default -----------------------------------------------------------

/// `text` with each type's default set to `id` in [Default Applications]; every other line is kept.
fn set_defaults(text: &str, types: &[&str], id: &str) -> String {
    let mut lines: Vec<String> = text.split_inclusive('\n').map(str::to_owned).collect();
    let (mut group, mut done, mut end) = (false, HashSet::new(), None);
    for (index, line) in lines.iter_mut().enumerate() {
        let trimmed = line.trim();
        if let Some(name) = header(trimmed) {
            group = name == GROUP;
            if group { end = Some(index); }
            continue;
        }
        if !group || trimmed.is_empty() { continue; }
        // New keys go after the last line of the last such group.
        end = Some(index);
        let Some((key, _)) = trimmed.split_once('=').filter(|_| !trimmed.starts_with('#')) else { continue };
        let key = key.trim().to_owned();
        let Some(mime) = types.iter().find(|mime| mime.eq_ignore_ascii_case(&key)) else { continue };
        let ending = if line.ends_with("\r\n") { "\r\n" } else if line.ends_with('\n') { "\n" } else { "" };
        *line = format!("{key}={id};{ending}");
        done.insert(*mime);
    }
    let missing: String = types.iter().filter(|mime| !done.contains(*mime)).map(|mime| format!("{mime}={id};\n")).collect();
    if missing.is_empty() { return lines.concat(); }
    match end {
        Some(index) => {
            if !lines[index].ends_with('\n') { lines[index].push('\n'); }
            lines.insert(index + 1, missing);
        }
        None => {
            if let Some(last) = lines.last_mut().filter(|last| !last.ends_with('\n')) { last.push('\n'); }
            if !lines.is_empty() { lines.push("\n".into()); }
            lines.push(format!("[{GROUP}]\n{missing}"));
        }
    }
    lines.concat()
}

type Signature = (u64, u64, u64, i64, i64, i64, i64);

fn signature(info: &fs::Metadata) -> Signature {
    (info.dev(), info.ino(), info.size(), info.mtime(), info.mtime_nsec(), info.ctime(), info.ctime_nsec())
}

fn list_signature(path: &Path) -> Reply<Option<Signature>> {
    match fs::symlink_metadata(path) {
        Ok(info) => Ok(Some(signature(&info))),
        Err(error) if error.kind() == io::ErrorKind::NotFound => Ok(None),
        Err(_) => Err(UNSAFE),
    }
}

/// Replace the user's own list atomically; never through a link or a shared file.
fn write_defaults(folder: &Path, types: &[&str], id: &str, expected: Option<Signature>) -> Reply<()> {
    // SAFETY: no arguments.
    let uid = unsafe { libc::getuid() };
    match fs::DirBuilder::new().mode(0o700).create(folder) {
        Err(error) if error.kind() != io::ErrorKind::AlreadyExists => return Err(UNSAFE),
        _ => (),
    }
    if !fs::metadata(folder).is_ok_and(|info| info.is_dir() && info.uid() == uid && info.mode() & 0o022 == 0) { return Err(UNSAFE); }
    let target = folder.join(LIST);
    let opened = OpenOptions::new().read(true).custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK).open(&target);
    let (text, before, mode) = match opened {
        Err(error) if error.kind() == io::ErrorKind::NotFound => (String::new(), None, 0o644),
        Err(_) => return Err(UNSAFE),
        Ok(file) => {
            let info = file.metadata().map_err(|_| UNSAFE)?;
            if !info.is_file() || info.uid() != uid || info.nlink() != 1 || info.mode() & 0o022 != 0 || info.size() > MAX_LIST {
                return Err(UNSAFE);
            }
            let mut raw = Vec::new();
            file.take(MAX_LIST + 1).read_to_end(&mut raw).map_err(|_| UNSAFE)?;
            let text = String::from_utf8(raw).ok().filter(|text| text.len() as u64 <= MAX_LIST).ok_or(UNSAFE)?;
            (text, Some(signature(&info)), info.mode() & 0o644)
        }
    };
    // The shared lock excludes other Marshmallow writers, not external
    // preference editors running while the two GIO lookups are in flight.
    if before != expected { return Err(CHANGED); }
    let updated = set_defaults(&text, types, id);
    if updated.len() as u64 > MAX_LIST { return Err(NOT_WRITTEN); }
    let staged = folder.join(format!(".{LIST}.marshmallow-{}", std::process::id()));
    let save = || -> io::Result<()> {
        let mut file = OpenOptions::new().write(true).create_new(true).mode(0o600).custom_flags(libc::O_NOFOLLOW).open(&staged)?;
        file.write_all(updated.as_bytes())?;
        file.set_permissions(fs::Permissions::from_mode(mode))?;
        file.sync_all()?;
        // Another program may have written the list since it was read.
        if !matches!(list_signature(&target), Ok(now) if now == before) {
            return Err(io::ErrorKind::WouldBlock.into());
        }
        fs::rename(&staged, &target)
    };
    // Left by an earlier process with this ID.
    let _ = fs::remove_file(&staged);
    let saved = save();
    if saved.is_err() { let _ = fs::remove_file(&staged); }
    match saved {
        Ok(()) => {
            let _ = File::open(folder).and_then(|dir| dir.sync_all());
            Ok(())
        }
        Err(error) if error.kind() == io::ErrorKind::WouldBlock => Err(CHANGED),
        Err(_) => Err(NOT_WRITTEN),
    }
}

/// A list read before `target` that already decides one of the types.
fn shadowing<'a>(lists: &'a [(PathBuf, MimeApps)], paths: &[PathBuf], target: &Path, apps: &HashMap<String, App>,
                 types: &[&str]) -> Option<&'a Path> {
    let earlier = &paths[..paths.iter().position(|path| path == target).unwrap_or(0)];
    lists.iter().filter(|(path, _)| earlier.contains(path)).find(|(_, list)| types.iter().any(|mime| {
        list.defaults.get(*mime).into_iter().flatten().any(|id| apps.get(id).is_some_and(|app| usable(app, mime)))
    })).map(|(path, _)| path.as_path())
}

fn runtime_lock() -> Option<File> {
    let runtime = var_path("XDG_RUNTIME_DIR")?;
    if !fs::symlink_metadata(&runtime).is_ok_and(|info| info.is_dir() && private(&info)) { return None; }
    // The same lock as the single-type `set-default-app`.
    lock(&runtime.join("marshmallow-default-apps.lock"))
}

fn set_default(name: &str, id: &str, expected: Option<[&str; 2]>) -> Reply<Value> {
    let category = if expected.is_some() { pair(name) } else {
        CATEGORIES.iter().find(|category| category.0 == name)
    }.ok_or(NO_CATEGORY)?;
    if !valid_id(id) || expected.is_some_and(|ids| ids.iter().any(|s| !s.is_empty() && !valid_id(s))) {
        return Err(BAD_ID);
    }
    let places = places().ok_or(NO_CONFIG)?;
    let _lock = runtime_lock().ok_or(BUSY)?;
    let target = places.config.join(LIST);
    let before = list_signature(&target)?;
    let state = snapshot(&places, category, expected.is_some())?;
    if !state.candidates.iter().any(|item| item == id) { return Err(BAD_ID); }
    if let Some(file) = state.shadowed {
        return Err(Refusal { value: Some(json!({"file": file.to_string_lossy()})), ..SHADOWED });
    }
    if let Some(ids) = expected {
        let current = state.current.iter().map(|choice| choice.as_ref().map_or("", |c| c.id.as_str()));
        if !current.eq(ids) { return Err(CHANGED); }
    }
    write_defaults(&places.config, category.2, id, before)?;
    // Both the explicit user file and both effective handlers must agree;
    // never call a write successful merely because a fallback has the same ID.
    let after = snapshot(&places, category, expected.is_some()).map_err(|_| UNCONFIRMED)?;
    let confirmed = after.current.iter().all(|item| item.as_ref()
        .is_some_and(|choice| choice.id == id && choice.file.as_deref() == Some(target.as_path())));
    if !confirmed { return Err(Refusal { value: Some(after.row), ..UNCONFIRMED }); }
    Ok(after.row)
}

// ---- opening a folder --------------------------------------------------------------

/// Tried in this order when the folder default cannot be used, this desktop's own first.
const FILE_MANAGERS: [(&str, &str); 9] = [("nautilus", "gnome"), ("dolphin", "kde"), ("nemo", "x-cinnamon"), ("thunar", "xfce"),
    ("caja", "mate"), ("pcmanfm-qt", "lxqt"), ("pcmanfm", "lxde"), ("io.elementary.files", "pantheon"), ("cosmic-files", "cosmic")];
const MARSHMALLOW_FILES: &str = "org.marshmallow.files.desktop";
/// `$1` the bundle, `$2` Python, `$3` the folder: never part of the script.
const BUNDLE_FILES: &str = r#"cd -- "$1" && exec "$2" -E -s -B -m apps.native files -- "$3""#;

fn file_managers(desktops: &[String]) -> Vec<&'static str> {
    let mut names = FILE_MANAGERS.to_vec();
    names.sort_by_key(|(_, desktop)| !desktops.iter().any(|name| name == desktop));
    names.into_iter().map(|(name, _)| name).collect()
}

fn text(path: &Path) -> Option<String> { path.to_str().map(str::to_owned) }

/// An absolute or `~` path to a directory that can be read, resolved.
fn folder_path(value: &str) -> Option<String> {
    if value.is_empty() || value.chars().count() > 4096 || value.chars().any(hidden) { return None; }
    let path = match value.strip_prefix('~') {
        Some("") => home()?,
        Some(rest) => home()?.join(rest.strip_prefix('/')?),
        None if value.starts_with('/') => PathBuf::from(value),
        None => return None,
    };
    let path = path.canonicalize().ok().filter(|path| path.is_dir() && readable_dir(path))?;
    path.into_os_string().into_string().ok()
}

/// One request: how, the program in a row and its full argument list.
struct Plan { route: &'static str, app: Value, argv: Vec<String>, dbus: bool }

/// The folder default, else an installed file manager, else Marshmallow's own Files app.
/// Also says why the default was passed over.
fn plan(folder: &str, resolved: &Resolved, apps: &HashMap<String, App>, desktops: &[String],
        find: impl Fn(&str) -> Option<PathBuf>, bundle: Option<&Path>) -> (Option<Plan>, Option<&'static str>) {
    let launch = |route, id: &str, app: &App| {
        // gio launch loads a key file without its bus identity. Passing one
        // path to gapplication selects Open (one URI), not Activate.
        let (tool, target) = if app.dbus { ("gapplication", bus_name(app)?.to_owned()) } else { ("gio", text(&app.path)?) };
        Some(Plan { route, app: app_row(apps, id), dbus: app.dbus,
            argv: vec![text(&find(tool)?)?, "launch".into(), target, folder.to_owned()] })
    };
    let skipped = match resolved.current.as_ref().and_then(|choice| Some((choice, apps.get(&choice.id)?))) {
        Some((choice, app)) => match launch("default", &choice.id, app) {
            Some(plan) => return (Some(plan), None),
            None => "launcher-unavailable",
        },
        None if resolved.configured.is_some() => "default-unavailable",
        None => "no-default",
    };
    for name in file_managers(desktops) {
        if let Some(program) = find(name).and_then(|program| text(&program)) {
            return (Some(Plan { route: "file-manager", dbus: false, app: json!({"program": name}), argv: vec![program, folder.to_owned()] }), Some(skipped));
        }
    }
    if let Some(plan) = apps.get(MARSHMALLOW_FILES).filter(|app| usable(app, FOLDER)).and_then(|app| launch("marshmallow", MARSHMALLOW_FILES, app)) {
        return (Some(plan), Some(skipped));
    }
    let bundled = || -> Option<Vec<String>> {
        Some(vec![text(&find("sh")?)?, "-c".into(), BUNDLE_FILES.into(), "marshmallow-files".into(),
            text(bundle?)?, text(&find("python3")?)?, folder.to_owned()])
    };
    let plan = bundled().map(|argv| Plan { route: "marshmallow", dbus: false, app: json!({"program": "apps.native files"}), argv });
    (plan, Some(skipped))
}

/// The source tree or installed bundle this helper came from, if it ships the Files app.
fn bundle() -> Option<PathBuf> {
    let program = env::current_exe().ok()?.canonicalize().ok()?;
    let ships = |dir: &Path| ["apps/native/__main__.py", "apps/native/files_launch.py", "apps/native/qml/Files.qml"]
        .iter().all(|name| dir.join(name).is_file());
    program.ancestors().skip(1).take(5).find(|dir| ships(dir)).map(Path::to_path_buf).or_else(|| {
        // install_compositor.py may install the daemon outside the session bundle.
        let shell = var_path("MARSHMALLOW_SHELL_DIR")?;
        let dir = shell.parent()?;
        (shell.is_dir() && ships(dir)).then(|| dir.to_path_buf())
    })
}

fn request_open(plan: &Plan) -> Reply<()> {
    if !plan.dbus { return hand_off(&plan.argv).map_err(|_| OPEN_FAILED); }
    // gapplication waits for the Open reply. Do not report success on a
    // short hand-off grace period; only the launcher, not the app, is timed out.
    let mut command = Command::new(&plan.argv[0]);
    command.args(&plan.argv[1..]).stdin(Stdio::null());
    match run_tool_in(command, Duration::from_secs(8), 4096, "C.UTF-8") {
        Some((0, _)) => Ok(()),
        Some((code, _)) if code > 0 => Err(OPEN_FAILED),
        _ => Err(OPEN_UNKNOWN),
    }
}

fn open_folder(value: &str) -> Reply<Value> {
    let folder = folder_path(value).ok_or(NO_FOLDER)?;
    let places = places().ok_or(NO_FILE_MANAGER)?;
    let (lists, apps) = (read_lists(&places.lists), Catalog::current().apps());
    let resolved = resolve(&lists, &apps, FOLDER);
    let desktops = desktops(&env::var("XDG_CURRENT_DESKTOP").unwrap_or_default());
    let (plan, skipped) = plan(&folder, &resolved, &apps, &desktops, which, bundle().as_deref());
    let default = json!({"current": choice_row(&apps, resolved.current.as_ref()), "configured": resolved.configured, "skipped": skipped});
    let Some(plan) = plan else { return Err(Refusal { value: Some(json!({"default": default})), ..NO_FILE_MANAGER }) };
    // One request only: a second opener could show the folder twice.
    request_open(&plan).map_err(|error| Refusal { value: Some(json!({"route": plan.route, "app": plan.app})), ..error })?;
    Ok(json!({"path": folder, "route": plan.route, "app": plan.app, "default": default, "requested": true}))
}

/// None for anything that is not exactly one known request.
pub(super) fn dispatch(args: &[&str]) -> Option<Reply<Value>> {
    Some(match *args {
        ["default-apps"] => default_apps(),
        ["default-apps", name] => {
            let category = pair(name)?;
            places().ok_or(NO_CONFIG).and_then(|places| snapshot(&places, category, true)).map(|state| state.row)
        }
        ["set-default-app", category, id, "--confirm", first, second] => set_default(category, id, Some([first, second])),
        ["set-default-app", category, id, "--confirm"] => set_default(category, id, None),
        ["set-default-app", category, _] if CATEGORIES.iter().any(|known| known.0 == category) => Err(NO_CONFIRM),
        ["open-folder", folder] => open_folder(folder),
        _ => return None,
    })
}

#[cfg(test)]
#[path = "default_apps_tests.rs"]
mod tests;
