// SPDX-License-Identifier: MIT
//! Application icons the drawer and window list can show, indexed once per
//! start (`--helper icons …`). The reply matches app-icons/originals.py.
use super::shell_helpers::home;
use crate::capture::file_uri;
use serde_json::{json, Map, Value};
use std::{cmp::Ordering, collections::{BTreeSet, HashMap, HashSet}, env, fs::{self, OpenOptions}, io::Read,
          os::unix::fs::OpenOptionsExt, path::{Component, Path, PathBuf}};

const INDEX_LIMIT: u64 = 512 * 1024;
const DESKTOP_LIMIT: u64 = 128 * 1024;
const MAX_PACKS: usize = 128;
const MAX_PACK_ANCESTORS: usize = 16;
const MAX_PACK_DIRECTORIES: usize = 256;
const MAX_PACK_ICONS: usize = 4096;
const MAX_PACK_REPLY: usize = 2 * 1024 * 1024;
const MAX_PACK_ENTRIES: usize = 20_000;

type Icons = Map<String, Value>;
/// A pack is too large to load.
struct TooLarge;

fn unique(paths: impl IntoIterator<Item = PathBuf>) -> Vec<PathBuf> {
    let mut seen = HashSet::new();
    paths.into_iter().filter(|path| path.is_absolute() && seen.insert(path.clone())).collect()
}

fn text_var(name: &str) -> Option<String> { env::var(name).ok().filter(|value| !value.is_empty()) }

fn data_dirs(home: &Path, own: Option<String>, shared: Option<String>) -> Vec<PathBuf> {
    let own = own.map(PathBuf::from).filter(|path| path.is_absolute()).unwrap_or_else(|| home.join(".local/share"));
    let shared = shared.unwrap_or_else(|| "/usr/local/share:/usr/share".into());
    unique([own.clone()].into_iter().chain(shared.split(':').map(PathBuf::from)).chain([
        own.join("flatpak/exports/share"), home.join(".local/share/flatpak/exports/share"),
        "/var/lib/flatpak/exports/share".into()]))
}

/// A bounded UTF-8 file, even if the path is replaced by a FIFO.
fn read_text(path: &Path, limit: u64) -> Option<String> {
    let file = OpenOptions::new().read(true).custom_flags(libc::O_NONBLOCK).open(path).ok()?;
    let info = file.metadata().ok()?;
    if !info.is_file() || info.len() > limit { return None; }
    let mut raw = Vec::new();
    file.take(limit + 1).read_to_end(&mut raw).ok()?;
    if raw.len() as u64 > limit { return None; }
    String::from_utf8(raw).ok()
}

// ---- icon themes ---------------------------------------------------------------

/// index.theme, read as Python's RawConfigParser does.
#[derive(Default)]
struct Index { sections: HashMap<String, HashMap<String, String>>, defaults: HashMap<String, String> }

impl Index {
    fn parse(text: &str) -> Option<Self> {
        let mut index = Self::default();
        let (mut section, mut option): (Option<String>, Option<String>) = (None, None);
        let mut indent = 0;
        for line in text.split('\n') {
            let value = line.trim();
            if value.is_empty() { continue; }
            if value.starts_with(['#', ';']) { continue; }
            let depth = line.len() - line.trim_start().len();
            if let (Some(_), Some(key), true) = (&section, &option, depth > indent) {
                let held = index.group(section.as_deref()?).get_mut(key)?;
                held.push('\n');
                held.push_str(value);
                continue;
            }
            indent = depth;
            if let Some(name) = value.strip_prefix('[').and_then(|rest| rest.rfind(']').map(|end| &rest[..end])).filter(|name| !name.is_empty()) {
                index.group(name);
                section = Some(name.to_owned());
                option = None;
                continue;
            }
            let (key, held) = value.split_once(['=', ':']).filter(|(key, _)| !key.trim().is_empty())?;
            let key = key.trim().to_lowercase();
            index.group(section.as_deref()?).insert(key.clone(), held.trim().to_owned());
            option = Some(key);
        }
        Some(index)
    }
    fn group(&mut self, name: &str) -> &mut HashMap<String, String> {
        if name == "DEFAULT" { return &mut self.defaults; }
        self.sections.entry(name.to_owned()).or_default()
    }
    fn get(&self, section: &str, key: &str) -> Option<&str> {
        self.sections.get(section)?.get(key).or_else(|| self.defaults.get(key)).map(String::as_str)
    }
    fn read(theme: &Path) -> Option<Self> {
        let index = Self::parse(&read_text(&theme.join("index.theme"), INDEX_LIMIT)?)?;
        index.get("Icon Theme", "directories").is_some().then_some(index)
    }
    /// Directories holding application artwork, best first.
    fn directories(&self) -> Vec<PathBuf> {
        let listed = |key| self.get("Icon Theme", key).unwrap_or("");
        let mut seen = HashSet::new();
        let mut ranked = Vec::new();
        for name in listed("directories").split(',').chain(listed("scaleddirectories").split(',')).map(str::trim) {
            let path: PathBuf = Path::new(name).components().filter(|part| *part != Component::CurDir).collect();
            if name.is_empty() || !seen.insert(name) || path.is_absolute() || !self.sections.contains_key(name)
                || path.components().any(|part| part == Component::ParentDir) { continue; }
            // Keep application originals rather than a MIME or action icon of the same name.
            if !matches!(self.get(name, "context").unwrap_or(""), "" | "Applications") { continue; }
            let number = |key, missing: Option<i64>| self.get(name, key).map_or(missing, |text| text.parse().ok());
            let (Some(size), Some(scale)) = (number("size", None), number("scale", Some(1))) else { continue };
            if size <= 0 || scale <= 0 { continue; }
            let rank = if path.components().any(|part| part.as_os_str() == "symbolic") { (3, 0) } else {
                match self.get(name, "type").unwrap_or("Threshold") {
                    "Scalable" => (0, 0),
                    "Fixed" | "Threshold" => pixel_rank(size.saturating_mul(scale)),
                    _ => continue,
                }
            };
            ranked.push((rank, path));
        }
        ranked.sort();
        ranked.into_iter().map(|(_, path)| path).collect()
    }
}

/// Prefer scaling a larger picture down at high DPI.
fn pixel_rank(size: i64) -> (u8, i64) { if size >= 64 { (1, size - 64) } else { (2, 64 - size) } }

/// The conventional layout, for a theme without a readable index.
fn plain_dirs(theme: &Path) -> Vec<PathBuf> {
    fn rank(name: &str) -> Option<(u8, i64)> {
        match name { "scalable" => return Some((0, 0)), "symbolic" => return Some((3, 0)), _ => () }
        let number = |text: &str| text.bytes().all(|b| b.is_ascii_digit()).then(|| text.parse::<i64>().ok()).flatten();
        let (size, scale) = match name.split_once('@') { Some((size, scale)) => (size, number(scale)?), None => (name, 1) };
        let (wide, tall) = size.split_once('x')?;
        let size = number(wide)?.min(number(tall)?).saturating_mul(scale);
        (size > 0).then(|| pixel_rank(size))
    }
    let Ok(entries) = fs::read_dir(theme) else { return Vec::new() };
    let mut ranked: Vec<_> = entries.flatten()
        .filter_map(|entry| Some((rank(entry.file_name().to_str()?)?, entry.path().join("apps")))).collect();
    ranked.sort();
    ranked.into_iter().map(|(_, path)| path).collect()
}

/// Add each icon in a folder that has not been found yet.
fn collect(folder: &Path, icons: &mut Icons, limit: Option<usize>) -> Result<(), TooLarge> {
    let full = |icons: &Icons| limit.is_some_and(|limit| icons.len() >= limit);
    if full(icons) { return Ok(()); }
    let Ok(entries) = fs::read_dir(folder) else { return Ok(()) };
    let mut found = Vec::new();
    for entry in entries.flatten() {
        let Ok(name) = entry.file_name().into_string() else { continue };
        let Some((stem, suffix)) = name.rsplit_once('.').filter(|(stem, _)| !stem.is_empty()) else { continue };
        let rank = match suffix.to_ascii_lowercase().as_str() { "svg" => 0, "svgz" => 1, "png" => 2, "xpm" => 3, _ => continue };
        if icons.contains_key(stem) { continue; }
        if limit.is_some() && found.len() >= MAX_PACK_ENTRIES { return Err(TooLarge); }
        let stem = stem.to_owned();
        found.push((rank, name, stem, entry));
    }
    found.sort_by(|a, b| (a.0, &a.1).cmp(&(b.0, &b.1)));
    for (_, name, stem, entry) in found {
        if icons.contains_key(&stem) { continue; }
        // The listing already knows the type of everything but a link.
        let file = match entry.file_type() {
            Ok(kind) if kind.is_symlink() => fs::metadata(entry.path()).is_ok_and(|info| info.is_file()),
            Ok(kind) => kind.is_file(),
            Err(_) => false,
        };
        if !file { continue; }
        icons.insert(stem, file_uri(&folder.join(name)).into());
        if full(icons) { break; }
    }
    Ok(())
}

// ---- desktop entries -----------------------------------------------------------

fn unescape(value: &str) -> String {
    let (mut out, mut rest) = (String::new(), value.chars());
    while let Some(c) = rest.next() {
        let known = (c == '\\').then(|| rest.clone().next()).flatten().and_then(|next| match next {
            's' => Some(' '), 'n' => Some('\n'), 't' => Some('\t'), 'r' => Some('\r'), '\\' => Some('\\'), _ => None,
        });
        if known.is_some() { rest.next(); }
        out.push(known.unwrap_or(c));
    }
    out
}

fn direct(value: &str) -> bool { value.starts_with('/') || value.starts_with("file:///") }

/// Icon= values, in every language, that name a file rather than a theme icon.
fn direct_icons(text: &str) -> Vec<String> {
    let mut main = false;
    let mut names = Vec::new();
    for line in text.lines().map(str::trim) {
        if line.starts_with('[') { main = line == "[Desktop Entry]"; continue; }
        if !main || !line.starts_with("Icon") { continue; }
        let Some((key, value)) = line.split_once('=').map(|(key, value)| (key.trim(), value.trim())) else { continue };
        let localized = key.strip_prefix("Icon[").and_then(|rest| rest.strip_suffix(']'))
            .is_some_and(|locale| !locale.is_empty() && !locale.contains(']'));
        if (key == "Icon" || localized) && direct(value) { names.push(unescape(value)); }
    }
    names
}

fn unquote(text: &str) -> PathBuf {
    let (raw, mut out, mut at) = (text.as_bytes(), Vec::new(), 0);
    while at < raw.len() {
        let hex = |index: usize| raw.get(index).and_then(|byte| (*byte as char).to_digit(16));
        match (raw[at], hex(at + 1), hex(at + 2)) {
            (b'%', Some(high), Some(low)) => { out.push((high * 16 + low) as u8); at += 3; }
            (byte, ..) => { out.push(byte); at += 1; }
        }
    }
    PathBuf::from(String::from_utf8_lossy(&out).into_owned())
}

fn direct_path(name: &str) -> PathBuf {
    let path = match name.strip_prefix("file://") {
        Some(rest) => unquote(rest.split(['?', '#']).next().unwrap_or("")),
        None => PathBuf::from(name),
    };
    path.components().collect()
}

fn desktop_icons(folder: &Path, icons: &mut Icons) {
    let Ok(entries) = fs::read_dir(folder) else { return };
    for entry in entries.flatten() {
        // A linked folder is not followed.
        if entry.file_type().is_ok_and(|kind| kind.is_dir()) { desktop_icons(&entry.path(), icons); continue; }
        if !entry.file_name().as_encoded_bytes().ends_with(b".desktop") { continue; }
        let Some(text) = read_text(&entry.path(), DESKTOP_LIMIT) else { continue };
        for name in direct_icons(&text) {
            if !direct(&name) || icons.contains_key(&name) { continue; }
            let path = direct_path(&name);
            if path.is_file() { icons.insert(name, file_uri(&path).into()); }
        }
    }
}

// ---- replies -------------------------------------------------------------------

fn originals(home: &Path, data: &[PathBuf]) -> Icons {
    let themes = unique([home.join(".icons/hicolor")].into_iter().chain(data.iter().map(|root| root.join("icons/hicolor"))));
    // A theme may span roots: its first readable index governs all of them.
    let declared = themes.iter().find_map(|theme| Index::read(theme)).map(|index| index.directories());
    let mut icons = Icons::new();
    for theme in &themes {
        let folders = match &declared {
            Some(names) => names.iter().map(|name| theme.join(name)).collect(),
            None => plain_dirs(theme),
        };
        for folder in folders { let _ = collect(&folder, &mut icons, None); }
    }
    for root in data { let _ = collect(&root.join("pixmaps"), &mut icons, None); }
    for root in data { desktop_icons(&root.join("applications"), &mut icons); }
    icons
}

fn pack_roots(home: &Path, data: &[PathBuf]) -> Vec<PathBuf> {
    unique([home.join(".icons")].into_iter().chain(data.iter().map(|root| root.join("icons"))))
}

fn pack_name(name: &str) -> bool {
    name != "hicolor" && name.len() <= 80 && name.starts_with(|c: char| c.is_ascii_alphanumeric())
        && name.bytes().all(|b| b.is_ascii_alphanumeric() || b"_.-".contains(&b))
}

fn pack_index(roots: &[PathBuf], name: &str) -> Option<Index> { roots.iter().find_map(|root| Index::read(&root.join(name))) }

fn packs(roots: &[PathBuf]) -> Vec<String> {
    let mut names = BTreeSet::new();
    for root in roots {
        let Ok(entries) = fs::read_dir(root) else { continue };
        for entry in entries.flatten() {
            if names.len() >= 4096 { break; }
            let Some(name) = entry.file_name().to_str().filter(|name| pack_name(name)).map(str::to_owned) else { continue };
            if entry.path().is_dir() { names.insert(name); }
        }
    }
    let mut names: Vec<_> = names.into_iter().collect();
    names.sort_by_cached_key(|name| (name.to_ascii_lowercase(), name.clone()));
    names.into_iter().filter(|name| pack_index(roots, name).is_some_and(|index| {
        let hidden = index.get("Icon Theme", "hidden").unwrap_or("false").to_lowercase();
        matches!(hidden.as_str(), "0" | "no" | "false" | "off")
    })).take(MAX_PACKS).collect()
}

/// One installed pack and the themes it inherits, in their declared order.
fn pack(roots: &[PathBuf], name: &str) -> Result<Option<Icons>, TooLarge> {
    fn visit(roots: &[PathBuf], name: &str, index: Option<Index>, seen: &mut HashSet<String>, icons: &mut Icons) -> Result<(), TooLarge> {
        if seen.contains(name) || seen.len() >= MAX_PACK_ANCESTORS { return Ok(()); }
        seen.insert(name.to_owned());
        let Some(index) = index else { return Ok(()) };
        let folders = index.directories();
        if folders.len() > MAX_PACK_DIRECTORIES { return Err(TooLarge); }
        for root in roots {
            for folder in &folders {
                collect(&root.join(name).join(folder), icons, Some(MAX_PACK_ICONS))?;
                if icons.len() >= MAX_PACK_ICONS { return Ok(()); }
            }
        }
        for parent in index.get("Icon Theme", "inherits").unwrap_or("").split(',').map(str::trim) {
            if seen.len() >= MAX_PACK_ANCESTORS || icons.len() >= MAX_PACK_ICONS { break; }
            if pack_name(parent) && !seen.contains(parent) { visit(roots, parent, pack_index(roots, parent), seen, icons)?; }
        }
        Ok(())
    }
    if !pack_name(name) { return Ok(None); }
    let Some(index) = pack_index(roots, name) else { return Ok(None) };
    let mut icons = Icons::new();
    visit(roots, name, Some(index), &mut HashSet::new(), &mut icons)?;
    // Counted as ASCII JSON, the form the Python helper replies in.
    let size = |text: &str| text.chars().map(|c| match c { '"' | '\\' => 2, ' '..='~' => 1, _ => 6 * c.len_utf16() }).sum::<usize>() + 4;
    let total: usize = icons.iter().map(|(key, value)| size(key) + size(value.as_str().unwrap_or(""))).sum();
    if total.cmp(&MAX_PACK_REPLY) == Ordering::Greater { return Err(TooLarge); }
    Ok(Some(icons))
}

pub(super) fn run(args: &[&str]) -> Option<Value> {
    let home = home().unwrap_or_default();
    let data = data_dirs(&home, text_var("XDG_DATA_HOME"), text_var("XDG_DATA_DIRS"));
    let roots = pack_roots(&home, &data);
    Some(match args {
        ["--bridge-catalogue"] => json!({"ok": true, "value": originals(&home, &data), "themes": packs(&roots)}),
        ["--bridge-pack", name] => match pack(&roots, name) {
            Ok(Some(icons)) => json!({"ok": true, "theme": name, "value": icons}),
            Ok(None) => json!({"ok": false, "theme": name, "error": "unavailable"}),
            Err(TooLarge) => json!({"ok": false, "theme": name, "error": "pack-scan"}),
        },
        _ => return None,
    })
}

#[cfg(test)]
#[path = "app_icons_tests.rs"]
mod tests;
