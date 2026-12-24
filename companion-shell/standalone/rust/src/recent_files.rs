// SPDX-License-Identifier: MIT
//! The desktop's own recent files (`--helper recent ...`), read on request from
//! its local XBEL record, as in recent_files.py. Private entries stay hidden, and
//! a record or file that changed meanwhile is refused.
use super::{file_preview::{document, kind, open_checked, preview, too_large}, file_search::{extension, fold, unsafe_char, Query},
            shell_helpers::{home, on_bus, refusal, Refusal, Reply}, snap_zones::{stamp, Stamp}};
use crate::{capture::file_uri, output_control::sha256_hex};
use serde_json::{json, Value};
use std::{collections::{HashMap, HashSet}, env, fs::{self, OpenOptions}, io::{self, Read}, os::unix::{ffi::OsStrExt, fs::{MetadataExt, OpenOptionsExt}},
          path::{Path, PathBuf}, time::Duration};

const MAX_BYTES: u64 = 2 * 1024 * 1024;
const LIMIT: usize = 20;
const UNSAFE_SUFFIXES: [&str; 18] = [".desktop", ".appimage", ".sh", ".bash", ".zsh", ".fish", ".run", ".exe", ".bat", ".cmd", ".com",
                                     ".msi", ".lnk", ".url", ".service", ".py", ".pl", ".jar"];
const BOOKMARK: &str = "http://www.freedesktop.org/standards/desktop-bookmarks";

const fn fail(message: &'static str) -> Refusal { refusal("recent-files", message) }
const UNREADABLE: Refusal = fail("최근 파일 기록을 읽지 못했습니다.");
const CHANGED: Refusal = fail("최근 파일 기록이 변경되었습니다. 다시 시도하세요.");
const CHOOSE: Refusal = fail("최근 파일을 다시 선택하세요.");
const GONE: Refusal = fail("파일이나 기록이 바뀌었습니다. 목록을 새로 고치세요.");
const FILE_CHANGED: Refusal = fail("파일 상태가 바뀌었습니다. 다시 확인하세요.");
const NO_PREVIEW: Refusal = fail("파일을 미리 볼 수 없습니다. 파일을 직접 여세요.");

fn database() -> Option<PathBuf> {
    env::var_os("XDG_DATA_HOME").map(PathBuf::from).filter(|path| path.is_absolute())
        .or_else(|| home().map(|home| home.join(".local/share"))).map(|data| data.join("recently-used.xbel"))
}

/// The plain local path of a `file:` URI.
fn local_path(uri: &str) -> Option<PathBuf> {
    if uri.chars().count() > 8192 { return None; }
    let path = crate::capture::local_uri(uri.trim_start_matches(' '))?;
    let text = path.to_str()?;
    if text.starts_with("//") || text.split('/').any(|part| part == "..") || text.chars().any(unsafe_char) { return None; }
    Some(path.components().collect())
}

/// Seconds since 1970 of an ISO date and time with its zone.
pub(super) fn timestamp(text: &str) -> Option<f64> {
    let number = |range: std::ops::Range<usize>| {
        let digits = text.get(range)?;
        if !digits.is_empty() && digits.bytes().all(|b| b.is_ascii_digit()) { digits.parse::<i64>().ok() } else { None }
    };
    let byte = |at: usize| text.as_bytes().get(at).copied();
    if (byte(4)?, byte(7)?, byte(13)?, byte(16)?) != (b'-', b'-', b':', b':') || !matches!(byte(10)?, b'T' | b' ') { return None; }
    let (year, month, day) = (number(0..4)?, number(5..7)?, number(8..10)?);
    let (hour, minute, second) = (number(11..13)?, number(14..16)?, number(17..19)?);
    let leap = year % 4 == 0 && (year % 100 != 0 || year % 400 == 0);
    let days = match month { 2 => 28 + i64::from(leap), 4 | 6 | 9 | 11 => 30, 1..=12 => 31, _ => return None };
    if year == 0 || !(1..=days).contains(&day) || hour > 23 || minute > 59 || second > 59 { return None; }
    let rest = text.get(19..)?;
    let at = rest.find(['Z', '+', '-'])?;
    let (fraction, zone) = rest.split_at(at);
    let fraction = match fraction.strip_prefix('.') {
        Some(digits) if !digits.is_empty() && digits.bytes().all(|b| b.is_ascii_digit()) => format!("0.{digits}").parse().ok()?,
        None if fraction.is_empty() => 0.0,
        _ => return None,
    };
    let offset = if zone == "Z" { 0 } else {
        let (hours, minutes) = zone.get(1..)?.split_once(':').or_else(|| Some((zone.get(1..3)?, zone.get(3..)?)))?;
        let part = |text: &str, limit: i64| text.parse::<i64>().ok().filter(|value| text.len() == 2 && (0..limit).contains(value));
        (part(hours, 24)? * 60 + part(minutes, 60)?) * if zone.starts_with('-') { -60 } else { 60 }
    };
    // Days since 1970 in the proleptic Gregorian calendar, with years from March.
    let (year, month) = if month > 2 { (year, month - 3) } else { (year - 1, month + 9) };
    let days = year * 365 + year.div_euclid(4) - year.div_euclid(100) + year.div_euclid(400) + (month * 153 + 2) / 5 + day - 1 - 719_468;
    Some((days * 86_400 + hour * 3600 + minute * 60 + second - offset) as f64 + fraction)
}

fn provider(path: &Path) -> Reply<Option<Stamp>> {
    match fs::symlink_metadata(path) {
        Ok(info) => Ok(Some(stamp(&info))),
        Err(error) if error.kind() == io::ErrorKind::NotFound => Ok(None),
        Err(_) => Err(fail("최근 파일 기록을 확인하지 못했습니다.")),
    }
}

fn verify(path: &Path, expected: &Option<Stamp>) -> Reply<()> {
    if provider(path)? == *expected { Ok(()) } else { Err(CHANGED) }
}

fn read(path: &Path) -> Reply<(String, Option<Stamp>)> {
    let file = match OpenOptions::new().read(true).custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK).open(path) {
        Err(error) if error.kind() == io::ErrorKind::NotFound => return Ok((String::new(), None)),
        opened => opened.map_err(|_| UNREADABLE)?,
    };
    let info = file.metadata().map_err(|_| UNREADABLE)?;
    // SAFETY: no arguments.
    if !info.is_file() || info.uid() != unsafe { libc::getuid() } { return Err(fail("최근 파일 기록을 확인할 수 없습니다.")); }
    let mut raw = Vec::new();
    (&file).take(MAX_BYTES + 1).read_to_end(&mut raw).map_err(|_| UNREADABLE)?;
    let before = stamp(&info);
    // A replaced record can stay readable: never publish its older privacy choices.
    if stamp(&file.metadata().map_err(|_| UNREADABLE)?) != before { return Err(CHANGED); }
    verify(path, &Some(before))?;
    if raw.len() as u64 > MAX_BYTES || raw.contains(&0) { return Err(fail("최근 파일 기록의 크기나 형식을 확인하세요.")); }
    Ok((String::from_utf8(raw).map_err(|_| UNREADABLE)?, Some(before)))
}

/// Every listed file and when it was last used, without private ones.
fn bookmarks(text: &str) -> Reply<HashMap<PathBuf, f64>> {
    const FORMAT: Refusal = fail("지원하지 않는 최근 파일 기록 형식입니다.");
    if text.contains("<!DOCTYPE") || text.contains("<!ENTITY") { return Err(FORMAT); }
    let document = roxmltree::Document::parse(text.strip_prefix('\u{feff}').unwrap_or(text)).map_err(|_| UNREADABLE)?;
    let named = |node: &roxmltree::Node, name: &str| node.tag_name().name() == name && node.tag_name().namespace().is_none();
    let root = document.root_element();
    if !named(&root, "xbel") { return Err(FORMAT); }
    let (mut records, mut private) = (HashMap::new(), HashSet::new());
    for item in root.children().filter(|node| named(node, "bookmark")) {
        let Some(target) = item.attribute("href").and_then(local_path) else { continue };
        let hidden = |node: roxmltree::Node| node.tag_name().name() == "private" && matches!(node.tag_name().namespace(), None | Some(BOOKMARK));
        if item.descendants().any(hidden) { private.insert(target); continue; }
        let used = ["visited", "modified", "added"].into_iter().find_map(|key| timestamp(item.attribute(key)?)).unwrap_or(0.0);
        let record: &mut f64 = records.entry(target).or_insert(used);
        *record = record.max(used);
    }
    // Only now: a later private duplicate hides every earlier one.
    records.retain(|target, _| !private.contains(target));
    Ok(records)
}

fn query(text: &str) -> Reply<Query> {
    if !(1..=120).contains(&text.chars().count()) || text.chars().any(char::is_control) { return Err(fail("최근 파일 검색어를 확인하세요.")); }
    Query::new(fold(text).split_whitespace().map(str::to_owned).collect()).ok_or(fail("파일 이름이나 폴더를 입력하세요."))
}

struct Row { id: String, name: String, target: PathBuf, can_open: bool, size: u64, modified: i64 }

impl Row {
    fn value(&self) -> Value {
        json!({"id": self.id, "name": self.name, "folder": self.folder(), "canOpen": self.can_open})
    }
    fn properties(&self) -> Value { json!({"id": self.id, "sizeBytes": self.size.to_string(), "modifiedMs": self.modified}) }
    fn folder(&self) -> &str { self.target.parent().and_then(Path::to_str).unwrap_or("/") }
}

fn row(target: &Path) -> Option<Row> {
    let info = fs::symlink_metadata(target).ok().filter(fs::Metadata::is_file)?;
    let path = std::ffi::CString::new(target.as_os_str().as_bytes()).ok()?;
    // SAFETY: a valid C string.
    if unsafe { libc::access(path.as_ptr(), libc::R_OK) } != 0 { return None; }
    let name = target.file_name()?.to_str()?.to_owned();
    Some(Row {
        id: sha256_hex(file_uri(target).as_bytes()), target: target.to_path_buf(), size: info.size(),
        can_open: document(&info) && !UNSAFE_SUFFIXES.contains(&fold(extension(&name)).as_str()),
        modified: info.mtime().saturating_mul(1000) + info.mtime_nsec() / 1_000_000, name,
    })
}

/// The rows to show; with `selected`, only that one of them (or none).
fn rows(path: &Path, search: Option<&Query>, selected: Option<&str>) -> Reply<(Vec<Row>, Option<Stamp>)> {
    let (text, stamp) = read(path)?;
    let records = if stamp.is_some() { bookmarks(&text)? } else { HashMap::new() };
    let mut found: Vec<(u8, f64, PathBuf)> = records.into_iter().filter_map(|(target, used)| {
        let rank = match search {
            Some(query) => query.rank(target.file_name()?.to_str()?, || target.to_string_lossy().into_owned())?,
            None => 0,
        };
        Some((rank, used, target))
    }).collect();
    found.sort_by(|a, b| a.0.cmp(&b.0).then(b.1.total_cmp(&a.1)).then_with(|| a.2.as_os_str().cmp(b.2.as_os_str())));
    let mut rows: Vec<Row> = found.iter().filter_map(|(_, _, target)| row(target)).take(LIMIT).collect();
    if let Some(id) = selected { rows.retain(|row| row.id == id); }
    verify(path, &stamp)?;
    Ok((rows, stamp))
}

fn select(path: &Path, search: Option<&Query>, id: &str) -> Reply<(Row, Option<Stamp>)> {
    if id.len() != 64 || !id.bytes().all(|b| matches!(b, b'0'..=b'9' | b'a'..=b'f')) { return Err(CHOOSE); }
    let (mut rows, stamp) = rows(path, search, Some(id))?;
    Ok((rows.pop().ok_or(GONE)?, stamp))
}

fn resolve(path: &Path, search: Option<&Query>, id: &str, kind: &str) -> Reply<Value> {
    if !matches!(kind, "file" | "folder") { return Err(CHOOSE); }
    let (row, _) = select(path, search, id)?;
    if kind == "file" && !row.can_open { return Err(fail("이 파일은 파일 관리자에서 확인하세요.")); }
    Ok(json!({"uri": file_uri(if kind == "file" { &row.target } else { Path::new(row.folder()) })}))
}

fn show_preview(path: &Path, id: &str) -> Reply<Value> {
    let (row, authorized) = select(path, None, id)?;
    let kind = kind(&row.name).filter(|_| row.can_open).ok_or(fail("이 파일은 미리 볼 수 없습니다. 파일을 직접 여세요."))?;
    let before = fs::symlink_metadata(&row.target).map_err(|_| NO_PREVIEW)?;
    if !document(&before) { return Err(FILE_CHANGED); }
    if too_large(kind, before.size()) { return Err(fail("파일이 너무 큽니다. 파일을 직접 여세요.")); }
    let before = stamp(&before);
    let stream = open_checked(&row.target, &before).map_err(|_| NO_PREVIEW)?.ok_or(FILE_CHANGED)?;
    let mut value = preview(&stream, kind).map_err(fail)?;
    let unchanged = stream.metadata().is_ok_and(|info| stamp(&info) == before)
        && fs::symlink_metadata(&row.target).is_ok_and(|info| stamp(&info) == before);
    if !unchanged { return Err(FILE_CHANGED); }
    // Rendering can take seconds: the entry may have become private meanwhile.
    verify(path, &authorized)?;
    value["id"] = json!(id);
    Ok(value)
}

/// Ask the file manager to select a recent file; never open it.
fn reveal(path: &Path, id: &str) -> Reply<Value> {
    const NAME: &str = "org.freedesktop.FileManager1";
    let (row, _) = select(path, None, id)?;
    let uri = file_uri(&row.target);
    on_bus(Duration::from_secs(3), async {
        let conn = zbus::Connection::session().await?;
        conn.call_method(Some(NAME), "/org/freedesktop/FileManager1", Some(NAME), "ShowItems", &(vec![uri.as_str()], "")).await
    // A timeout does not prove that nothing was shown: never retry.
    }).ok_or(fail("파일 선택 요청을 확인하지 못했습니다. 폴더 열기를 이용하세요."))?;
    Ok(json!({"id": id, "requested": true}))
}

pub(super) fn dispatch(args: &[&str]) -> Option<Reply<Value>> {
    let Some(path) = database() else { return Some(Err(UNREADABLE)) };
    answer(&path, args)
}

fn answer(path: &Path, args: &[&str]) -> Option<Reply<Value>> {
    let list = |search: Option<&Query>, value: fn(&Row) -> Value|
        rows(path, search, None).map(|(rows, _)| json!({"rows": rows.iter().map(value).collect::<Vec<_>>()}));
    Some(match args {
        ["list"] => list(None, Row::value),
        ["list-properties"] => list(None, |row| {
            let mut value = row.value();
            for key in ["sizeBytes", "modifiedMs"] { value[key] = row.properties()[key].take(); }
            value
        }),
        ["search", text] => query(text).and_then(|query| list(Some(&query), Row::value)),
        ["preview", id] => show_preview(path, id),
        ["reveal", id] => reveal(path, id),
        ["properties", id] => select(path, None, id).map(|(row, _)| row.properties()),
        ["resolve", id, kind] => resolve(path, None, id, kind),
        ["resolve-search", id, kind, text] => query(text).and_then(|query| resolve(path, Some(&query), id, kind)),
        _ => return None,
    })
}

#[cfg(test)]
#[path = "recent_files_tests.rs"]
mod tests;
