// SPDX-License-Identifier: MIT
//! The folders the user registered (`--helper folders ...`): checking them and
//! finding, previewing and opening what is inside, as in favorite_folders.py.
//! Nothing outside the registered folder is ever reached: links are not
//! followed, and what was shown is checked again before it is used.
//! `search-in` searches only folders chosen for that search inside the home
//! folder, and `recheck` says whether shown results are still what they were.
use super::{file_preview::{decode, document, kind, open_checked, preview, too_large}, file_search::{extension, fold, unsafe_char, Query},
            shell_helpers::{hidden, home, readable_dir, refusal, Refusal, Reply}, snap_zones::{stamp, Stamp}};
use crate::{auto_lock::boottime, capture::file_uri, output_control::sha256_hex};
use serde_json::{json, Value};
use std::{collections::{HashMap, VecDeque}, fs::{self, DirEntry, File, Metadata, OpenOptions, ReadDir}, io::{self, Read},
          os::{fd::AsRawFd, unix::fs::{DirEntryExt, FileExt, MetadataExt, OpenOptionsExt}}, path::{Path, PathBuf}, rc::Rc, time::{Duration, UNIX_EPOCH}};

/// Entries looked at by one search, over all folders together.
const SCAN: usize = 4096;
/// Leaves headroom in the shell's five-second request timeout.
const SEARCH_LIMIT: Duration = Duration::from_secs(3);
const RESULTS: usize = 40;
const DEPTH: usize = 16;
const ROOTS: usize = 20;

const fn fail(message: &'static str) -> Refusal { refusal("favorite-folders", message) }
const BAD_PATH: Refusal = fail("로컬 폴더의 절대 경로를 확인하세요.");
const TOO_LONG: Refusal = fail("폴더 경로가 너무 깁니다.");
const MOVED: Refusal = fail("폴더 경로가 변경되었습니다. 즐겨찾기를 다시 등록하세요.");
const SCOPE_CHANGED: Refusal = fail("검색 폴더가 변경되었습니다. 다시 검색하세요.");
const CHOOSE: Refusal = fail("검색 결과를 다시 선택하세요.");
const RESULT_CHANGED: Refusal = fail("검색 결과가 변경되었습니다. 다시 검색하세요.");
const FILE_CHANGED: Refusal = fail("파일 상태가 바뀌었습니다. 다시 검색하세요.");
const NO_PREVIEW: Refusal = fail("이 파일은 미리 볼 수 없습니다.");
const OUTSIDE: Refusal = fail("검색 폴더 밖의 경로입니다.");
const OUTSIDE_HOME: Refusal = fail("홈 폴더 안의 폴더만 검색할 수 있습니다.");
const CANNOT_OPEN: Refusal = fail("파일이 변경되었거나 지원하지 않는 형식입니다. 다시 검색하세요.");
fn unreadable(_: io::Error) -> Refusal { fail("폴더를 확인하지 못했습니다. 다시 검색하세요.") }
/// Nothing is there any more, or no longer the folder that was there.
fn gone(error: &io::Error) -> bool { matches!(error.raw_os_error(), Some(libc::ENOENT | libc::ENOTDIR | libc::ELOOP)) }

// ---- paths ---------------------------------------------------------------------

fn checked(value: &str) -> Reply<&str> {
    if !value.starts_with('/') || value.starts_with("//") || value.chars().any(unsafe_char) { return Err(BAD_PATH); }
    let path = match value.trim_end_matches('/') { "" => "/", path => path };
    if path.contains("//") || path.split('/').any(|part| part == "." || part == "..") { return Err(BAD_PATH); }
    if path.len() > 4096 { Err(TOO_LONG) } else { Ok(path) }
}

/// A path exactly as it was shown.
fn exact(value: &str, changed: Refusal) -> Reply<()> { if checked(value)? == value { Ok(()) } else { Err(changed) } }

fn directory(value: &str) -> Reply<String> {
    let path = fs::canonicalize(checked(value)?).map_err(|_| fail("폴더를 확인할 수 없습니다. 연결 상태나 경로를 확인하세요."))?;
    let text = path.to_str().ok_or(BAD_PATH)?;
    checked(text)?;
    if path.is_dir() && readable_dir(&path) { Ok(text.to_owned()) } else { Err(fail("읽을 수 있는 폴더를 선택하세요.")) }
}

type Id = (u64, u64);
fn id(info: &Metadata) -> Id { (info.dev(), info.ino()) }

/// `name` directly inside an open directory.
fn inside(parent: &File, name: &str) -> PathBuf { PathBuf::from(format!("/proc/self/fd/{}/{name}", parent.as_raw_fd())) }

fn open_directory(path: &Path) -> io::Result<File> {
    OpenOptions::new().read(true).custom_flags(libc::O_DIRECTORY | libc::O_NOFOLLOW).open(path)
}

/// The registered folder itself still is the one that was opened.
fn check_root(root: &str, opened: Id) -> Reply<()> {
    if fs::symlink_metadata(root).is_ok_and(|info| info.is_dir() && id(&info) == opened) { Ok(()) } else { Err(SCOPE_CHANGED) }
}

/// Open a registered folder one component at a time, following no link.
fn scope(value: &str) -> Reply<(File, Id)> {
    if directory(value)? != value { return Err(MOVED); }
    let mut folder = open_directory(Path::new("/")).map_err(unreadable)?;
    for part in value.split('/').filter(|part| !part.is_empty()) {
        folder = open_directory(&inside(&folder, part)).map_err(unreadable)?;
    }
    let opened = id(&folder.metadata().map_err(unreadable)?);
    check_root(value, opened)?;
    Ok((folder, opened))
}

/// The folders from a registered one down to a file, with their identities.
type Chain = Vec<(String, Id)>;

/// Open a folder below `root` again; None unless every one on the way is still the same.
fn walk(root: &File, chain: &[(String, Id)]) -> io::Result<Option<File>> {
    let mut folder = root.try_clone()?;
    for (name, expected) in chain {
        folder = open_directory(&inside(&folder, name))?;
        if id(&folder.metadata()?) != *expected { return Ok(None); }
    }
    Ok(Some(folder))
}

fn descend(root: &File, chain: &[(String, Id)]) -> Reply<File> { walk(root, chain).map_err(unreadable)?.ok_or(SCOPE_CHANGED) }

/// The parts of a shown path below its registered folder: no hidden or empty one.
fn parts<'a>(root: &str, path: &'a str) -> Reply<Vec<&'a str>> {
    exact(path, CHOOSE)?;
    let relative = path.strip_prefix(root.trim_end_matches('/')).and_then(|rest| rest.strip_prefix('/')).ok_or(OUTSIDE)?;
    let parts: Vec<&str> = relative.split('/').collect();
    if parts.len() > DEPTH + 1 || parts.iter().any(|part| part.is_empty() || part.starts_with('.')) { return Err(CHOOSE); }
    Ok(parts)
}

/// Open the folders on the way by name, following no link; None once one is on
/// another file system than `device`.
fn open_parents(mut parent: File, device: u64, folders: &[&str]) -> io::Result<Option<(File, Chain)>> {
    let mut chain = Chain::new();
    for part in folders {
        parent = open_directory(&inside(&parent, part))?;
        let opened = id(&parent.metadata()?);
        if opened.0 != device { return Ok(None); }
        chain.push(((*part).to_owned(), opened));
    }
    Ok(Some((parent, chain)))
}

/// One shown result inside a registered folder.
struct Found<'a> { root: &'a str, root_id: Id, path: &'a str, name: &'a str, chain: Chain, parent: File }

impl<'a> Found<'a> {
    fn locate(root: &'a str, path: &'a str) -> Reply<Self> {
        let parts = parts(root, path)?;
        let (folder, root_id) = scope(root)?;
        let (name, folders) = parts.split_last().ok_or(CHOOSE)?;
        let (parent, chain) = open_parents(folder, root_id.0, folders).map_err(unreadable)?
            .ok_or(fail("검색 폴더의 파일 시스템이 변경되었습니다."))?;
        Ok(Self { root, root_id, path, name, chain, parent })
    }
    /// The entry itself, never what a link points at.
    fn info(&self) -> Reply<Metadata> { self.look(&self.parent) }
    fn look(&self, parent: &File) -> Reply<Metadata> { fs::symlink_metadata(inside(parent, self.name)).map_err(unreadable) }
    /// The same, reached from the registered folder once more.
    fn info_again(&self) -> Reply<Metadata> {
        let (root, root_id) = scope(self.root)?;
        if root_id != self.root_id { return Err(SCOPE_CHANGED); }
        self.look(&descend(&root, &self.chain)?)
    }
    fn token(&self, info: &Metadata) -> Option<String> { token(self.root, self.root_id, &self.chain, self.path, self.name, info) }
}

// ---- searching -----------------------------------------------------------------

/// What to look for: words in the name or folder and one `ext:` filter.
fn search_terms(text: &str) -> Reply<(Option<Query>, Option<String>)> {
    let private = |c: char| matches!(c as u32, 0xe000..=0xf8ff | 0xf0000..);
    if text.chars().count() > 120 || text.chars().any(|c| hidden(c) || private(c)) { return Err(fail("검색어를 확인하세요.")); }
    let (mut words, mut filter) = (Vec::new(), None);
    for term in fold(text).split_whitespace() {
        let Some(suffix) = term.strip_prefix("ext:") else { words.push(term.to_owned()); continue };
        let suffix = suffix.strip_prefix('.').unwrap_or(suffix);
        let valid = (1..=16).contains(&suffix.len()) && suffix.starts_with(|c: char| c.is_ascii_alphanumeric())
            && suffix.bytes().all(|b| b.is_ascii_alphanumeric() || b"_+-".contains(&b));
        if filter.is_some() || !valid { return Err(fail("확장자는 ext:blend처럼 하나만 입력하세요.")); }
        filter = Some(format!(".{suffix}"));
    }
    if words.is_empty() && filter.is_none() { return Err(fail("검색어를 입력하세요.")); }
    Ok((Query::new(words), filter))
}

/// A result as it was shown, so that it can be checked again later. A folder's
/// own size and time change with what is inside it, so only files keep them.
/// The birth time, where the file system keeps one, tells a reused inode apart.
#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord)]
struct Seen { id: Id, kind: &'static str, size: u64, modified: (i64, i64), born: Option<(u64, u32)> }

impl Seen {
    fn of(info: &Metadata) -> Self {
        let kind = if info.is_dir() { "folder" } else if info.is_file() { "file" } else { "other" };
        let (size, modified) = if kind == "file" { (info.size(), (info.mtime(), info.mtime_nsec())) } else { (0, (0, 0)) };
        let born = info.created().ok().and_then(|time| time.duration_since(UNIX_EPOCH).ok()).map(|age| (age.as_secs(), age.subsec_nanos()));
        Self { id: id(info), kind, size, modified, born }
    }

    /// The `check` of a row: `1:dev:inode:kind:size:seconds:nanoseconds:born`,
    /// the birth time as `seconds:nanoseconds` or `-:-`.
    fn text(&self) -> String {
        let born = self.born.map_or_else(|| "-:-".to_owned(), |(seconds, nanoseconds)| format!("{seconds}:{nanoseconds}"));
        format!("1:{}:{}:{}:{}:{}:{}:{born}", self.id.0, self.id.1, self.kind, self.size, self.modified.0, self.modified.1)
    }

    fn parse(text: &str) -> Option<Self> {
        let parts: Vec<&str> = text.split(':').collect();
        let ["1", device, inode, kind, size, seconds, nanoseconds, born_seconds, born_nanoseconds] = parts[..] else { return None };
        let kind = match kind { "file" => "file", "folder" => "folder", _ => return None };
        let nanoseconds = nanoseconds.parse::<i64>().ok().filter(|value| (0..1_000_000_000).contains(value))?;
        let born = match (born_seconds, born_nanoseconds) {
            ("-", "-") => None,
            _ => Some((born_seconds.parse().ok()?, born_nanoseconds.parse::<u32>().ok().filter(|value| *value < 1_000_000_000)?)),
        };
        Some(Self { id: (device.parse().ok()?, inode.parse().ok()?), kind, size: size.parse().ok()?, modified: (seconds.parse().ok()?, nanoseconds), born })
    }

    /// One row: its kind, its `check` and, for a file, its size and modification time.
    fn row(&self, path: &str) -> Value {
        let mut row = json!({"path": path, "kind": self.kind, "check": self.text()});
        if self.kind == "file" {
            row["size"] = json!(self.size);
            row["modified"] = json!(self.modified.0);
        }
        row
    }
}

/// Ordered by how well it matches, then by name.
#[derive(PartialEq, Eq, PartialOrd, Ord)]
struct Match { rank: u8, name: String, path: String, seen: Seen, token: Option<String> }

impl Match {
    fn row(&self, root: Option<&str>) -> Value {
        let mut row = self.seen.row(&self.path);
        if let Some(root) = root { row["root"] = json!(root); }
        if let Some(token) = &self.token { row["openToken"] = json!(token); }
        row
    }
}

/// Folders a search did not look inside, by reason.
#[derive(Default)]
struct Skips { permission: u64, unreadable: u64, hidden: u64, depth: u64, other_file_system: u64, not_scanned: u64 }

impl Skips {
    fn add(&mut self, other: &Self) {
        self.permission += other.permission;
        self.unreadable += other.unreadable;
        self.hidden += other.hidden;
        self.depth += other.depth;
        self.other_file_system += other.other_file_system;
        self.not_scanned += other.not_scanned;
    }

    fn value(&self) -> Value {
        json!({"permission": self.permission, "unreadable": self.unreadable, "hidden": self.hidden, "depth": self.depth,
               "otherFileSystem": self.other_file_system, "notScanned": self.not_scanned})
    }
}

/// Why fewer results may have been shown than exist: too many matches, too many
/// entries to look at, or too little time.
fn truncation(results: bool, entries: bool, time: bool) -> Vec<&'static str> {
    [(results, "results"), (entries, "entries"), (time, "time")].into_iter().filter_map(|(hit, reason)| hit.then_some(reason)).collect()
}

struct Search<'a> { query: &'a Option<Query>, filter: &'a Option<String>, deadline: Duration, tokens: bool }

/// A resumable, nearest-first scan with at most one open subfolder.
struct Scan<'a> {
    search: &'a Search<'a>,
    root: &'a str,
    root_id: Id,
    folder: File,
    queue: VecDeque<Rc<Chain>>,
    current: Option<(ReadDir, Rc<Chain>)>,
    next: Option<DirEntry>,
    matches: Vec<Match>,
    limited: bool,
    skipped: u64,
    skips: Skips,
    timed_out: bool,
}

impl<'a> Scan<'a> {
    fn start(search: &'a Search<'a>, root: &'a str) -> Reply<Self> {
        let (folder, root_id) = scope(root)?;
        let mut scan = Self { search, root, root_id, folder, queue: VecDeque::from([Rc::new(Chain::new())]), current: None, next: None,
                              matches: Vec::new(), limited: false, skipped: 0, skips: Skips::default(), timed_out: false };
        scan.advance();
        Ok(scan)
    }

    fn pending(&self) -> bool { self.next.is_some() }

    /// Look at the waiting entry and fetch the next one.
    fn advance(&mut self) {
        if boottime() >= self.search.deadline { return self.stop(); }
        if let Some(entry) = self.next.take() {
            let chain = self.current.as_ref().map(|(_, chain)| chain.clone()).unwrap_or_default();
            if entry.file_name().as_encoded_bytes().starts_with(b".") {
                if entry.file_type().is_ok_and(|kind| kind.is_dir()) { self.skips.hidden += 1; }
            } else if self.look(&entry, &chain).is_none() {
                self.skipped += 1;
            }
        }
        loop {
            match self.current.as_mut().map(|(reader, _)| reader.next()) {
                Some(Some(Ok(entry))) => { self.next = Some(entry); return; }
                Some(Some(Err(_))) => { self.skipped += 1; self.skips.unreadable += 1; self.current = None; }
                Some(None) => self.current = None,
                None => {
                    if boottime() >= self.search.deadline && !self.queue.is_empty() { return self.stop(); }
                    let Some(chain) = self.queue.pop_front() else { return };
                    let opened = walk(&self.folder, &chain).and_then(|folder| folder.map(|folder| fs::read_dir(inside(&folder, ""))).transpose());
                    self.skipped += u64::from(!matches!(opened, Ok(Some(_))));
                    match opened {
                        Ok(Some(reader)) => self.current = Some((reader, chain)),
                        Err(error) if error.kind() == io::ErrorKind::PermissionDenied => self.skips.permission += 1,
                        _ => self.skips.unreadable += 1,
                    }
                }
            }
        }
    }

    /// Out of time: what was not looked at yet is left.
    fn stop(&mut self) {
        self.limited = true;
        self.timed_out = true;
        self.skips.not_scanned += self.left();
        self.next = None;
        self.current = None;
        self.queue.clear();
    }

    /// Folders still to be read, the one being read included.
    fn left(&self) -> u64 { self.queue.len() as u64 + u64::from(self.current.is_some()) }

    /// Whether the scan ran out of entries to look at; what it left is counted.
    fn finish(&mut self) -> bool {
        let cut = self.pending();
        if cut { self.skips.not_scanned += self.left(); }
        cut
    }

    fn state(&self, cut: bool) -> &'static str { if cut || self.timed_out { "partial" } else { "searched" } }

    /// None if the entry could not be checked.
    fn look(&mut self, entry: &DirEntry, chain: &Rc<Chain>) -> Option<()> {
        let name = entry.file_name().into_string().ok().filter(|name| !name.chars().any(unsafe_char))?;
        let relative: String = chain.iter().flat_map(|(name, _)| [name, "/"]).chain([name.as_str()]).collect();
        let path = format!("{}/{relative}", self.root.trim_end_matches('/'));
        if path.len() > 4096 { return None; }
        let info = entry.metadata().ok()?;
        if info.dev() != self.root_id.0 {
            self.limited = true;
            if info.is_dir() { self.skips.other_file_system += 1; }
            return Some(());
        }
        let folder = info.is_dir();
        if !folder && !info.is_file() { return Some(()); }
        let wanted = self.search.filter.as_ref().map_or(true, |filter| !folder && fold(extension(&name)) == *filter);
        let rank = match self.search.query {
            _ if !wanted => None,
            Some(query) => query.rank(&name, || relative),
            None => Some(0),
        };
        if let Some(rank) = rank {
            let token = if self.search.tokens { token(self.root, self.root_id, chain, &path, &name, &info) } else { None };
            self.matches.push(Match { rank, name: fold(&name), path, seen: Seen::of(&info), token });
        }
        if folder {
            if chain.len() >= DEPTH { self.limited = true; self.skips.depth += 1; return Some(()); }
            let mut below = Chain::clone(chain);
            below.push((name, id(&info)));
            self.queue.push_back(Rc::new(below));
        }
        Some(())
    }
}

/// One registered folder.
fn search_one(root: &str, text: &str) -> Reply<Value> {
    let (query, filter) = search_terms(text)?;
    let search = Search { query: &query, filter: &filter, deadline: boottime() + SEARCH_LIMIT, tokens: false };
    let mut scan = Scan::start(&search, root)?;
    for _ in 0..SCAN {
        if !scan.pending() { break; }
        scan.advance();
    }
    check_root(root, scan.root_id)?;
    let cut = scan.finish();
    scan.matches.sort();
    let rows: Vec<Value> = scan.matches.iter().take(RESULTS).map(|row| row.row(None)).collect();
    let reasons = truncation(scan.matches.len() > RESULTS, cut, scan.timed_out);
    Ok(json!({"rows": rows, "limited": scan.limited || cut || scan.matches.len() > RESULTS, "skipped": scan.skipped,
              "scopes": [{"path": root, "state": scan.state(cut)}], "skippedFolders": scan.skips.value(),
              "truncated": !reasons.is_empty(), "truncatedBy": reasons}))
}

/// Every registered folder in turns, so that a large one hides no other.
fn search_all(roots: &[&str], text: &str, tokens: bool) -> Reply<Value> {
    const BAD_ROOTS: Refusal = fail("등록된 검색 폴더를 확인하세요.");
    let (query, filter) = search_terms(text)?;
    if !(1..=ROOTS).contains(&roots.len()) { return Err(BAD_ROOTS); }
    for (at, root) in roots.iter().enumerate() {
        exact(root, BAD_ROOTS)?;
        if roots[..at].contains(root) { return Err(BAD_ROOTS); }
    }
    Ok(search_roots(roots, &query, &filter, tokens))
}

/// Exact, distinct folders: each one's `scopes` entry says whether it was
/// searched, only in part, not at all for lack of time, or failed.
fn search_roots(roots: &[&str], query: &Option<Query>, filter: &Option<String>, tokens: bool) -> Value {
    let search = Search { query, filter, deadline: boottime() + SEARCH_LIMIT, tokens };
    let mut states = vec!["notSearched"; roots.len()];
    let mut budget = SCAN;
    let mut scans = Vec::new();
    for (at, root) in roots.iter().enumerate() {
        if boottime() >= search.deadline { break; }
        match Scan::start(&search, root) {
            Ok(mut scan) => {
                // A slow later folder must not discard what an earlier one offers.
                if scan.pending() && budget > 0 { budget -= 1; scan.advance(); }
                scans.push((at, scan));
            }
            Err(_) => states[at] = "failed",
        }
    }
    while budget > 0 && scans.iter().any(|(_, scan)| scan.pending()) {
        for (_, scan) in scans.iter_mut().filter(|(_, scan)| scan.pending()) {
            if budget == 0 { break; }
            budget -= 1;
            scan.advance();
        }
    }
    let (mut limited, mut cut, mut timed_out, mut skipped, mut skips) = (false, false, false, 0, Skips::default());
    // The best match of each path, from the narrowest folder that contains it.
    let mut best: HashMap<String, (Match, &str)> = HashMap::new();
    for (at, mut scan) in scans {
        let unfinished = scan.finish();
        limited |= scan.limited || unfinished;
        cut |= unfinished;
        timed_out |= scan.timed_out;
        skipped += scan.skipped;
        skips.add(&scan.skips);
        if check_root(scan.root, scan.root_id).is_err() { states[at] = "failed"; continue; }
        states[at] = scan.state(unfinished);
        for found in scan.matches {
            let order = |found: &Match, root: &str| (found.rank, std::cmp::Reverse(root.chars().count()));
            match best.get(&found.path) {
                Some((known, root)) if order(known, root) <= order(&found, scan.root) => (),
                _ => { best.insert(found.path.clone(), (found, scan.root)); }
            }
        }
    }
    let failed = states.iter().filter(|state| **state == "failed").count();
    let unsearched = states.contains(&"notSearched");
    let mut best: Vec<(Match, &str)> = best.into_values().collect();
    best.sort();
    let rows: Vec<Value> = best.iter().take(RESULTS).map(|(found, root)| found.row(Some(*root))).collect();
    let reasons = truncation(best.len() > RESULTS, cut, timed_out || unsearched);
    let scopes: Vec<Value> = roots.iter().zip(&states).map(|(root, state)| json!({"path": root, "state": state})).collect();
    json!({"rows": rows, "limited": limited || failed > 0 || unsearched || best.len() > RESULTS, "skipped": skipped, "failedRoots": failed,
           "scopes": scopes, "skippedFolders": skips.value(), "truncated": !reasons.is_empty(), "truncatedBy": reasons})
}

/// `--in DIR`, once for each folder chosen for this search.
fn chosen_folders<'a>(args: &[&'a str]) -> Reply<Vec<&'a str>> {
    const CHOOSE_FOLDERS: Refusal = fail("검색할 폴더를 1개에서 20개까지 선택하세요.");
    if args.is_empty() || args.len() % 2 != 0 || args.len() > 2 * ROOTS { return Err(CHOOSE_FOLDERS); }
    args.chunks(2).map(|pair| match pair { ["--in", folder] => Ok(*folder), _ => Err(CHOOSE_FOLDERS) }).collect()
}

/// Only the folders chosen for this search. Each must be readable and, once its
/// links are resolved, inside the home folder; the real folder is searched.
fn search_in(home: Option<PathBuf>, text: &str, args: &[&str]) -> Reply<Value> {
    let (query, filter) = search_terms(text)?;
    let chosen = chosen_folders(args)?;
    let home = home.and_then(|home| fs::canonicalize(home).ok()).ok_or(fail("홈 폴더를 확인할 수 없습니다."))?;
    let mut roots: Vec<(String, Vec<&str>)> = Vec::new();
    for folder in chosen {
        let named = |refusal: Refusal| Refusal { code: "search-scope", value: Some(json!({"folder": folder})), ..refusal };
        let path = directory(folder).map_err(named)?;
        if !Path::new(&path).starts_with(&home) { return Err(named(OUTSIDE_HOME)); }
        match roots.iter_mut().find(|(root, _)| *root == path) {
            Some((_, requested)) => requested.push(folder),
            None => roots.push((path, vec![folder])),
        }
    }
    let paths: Vec<&str> = roots.iter().map(|(root, _)| root.as_str()).collect();
    let mut found = search_roots(&paths, &query, &filter, true);
    if let Some(scopes) = found["scopes"].as_array_mut() {
        for (scope, (_, requested)) in scopes.iter_mut().zip(&roots) { scope["requested"] = json!(requested); }
    }
    Ok(found)
}

// ---- results -------------------------------------------------------------------

/// The folder that holds a result, or the result if it is a folder.
fn resolve_result(root: &str, path: &str, kind: &str) -> Reply<Value> {
    let expected: fn(&Metadata) -> bool = match kind { "file" => Metadata::is_file, "folder" => Metadata::is_dir, _ => return Err(CHOOSE) };
    let found = Found::locate(root, path)?;
    let info = found.info()?;
    if info.dev() != found.root_id.0 || !expected(&info) { return Err(RESULT_CHANGED); }
    let current = found.info_again()?;
    if id(&current) != id(&info) || !expected(&current) { return Err(RESULT_CHANGED); }
    let target = Path::new(path);
    Ok(json!({"uri": file_uri(if kind == "folder" { target } else { target.parent().unwrap_or(target) })}))
}

const TEXT: [&str; 6] = [".txt", ".md", ".markdown", ".csv", ".log", ".obj"];
const ZIP: [&str; 6] = [".docx", ".xlsx", ".pptx", ".odt", ".ods", ".odp"];
const SIGNED: [(&str, &[u8]); 12] = [
    (".pdf", b"%PDF-"), (".png", b"\x89PNG\r\n\x1a\n"), (".jpg", b"\xff\xd8\xff"), (".jpeg", b"\xff\xd8\xff"), (".gif", b"GIF87a"),
    (".gif", b"GIF89a"), (".blend", b"BLENDER"), (".glb", b"glTF"), (".flac", b"fLaC"), (".ogg", b"OggS"),
    (".mkv", b"\x1a\x45\xdf\xa3"), (".webm", b"\x1a\x45\xdf\xa3"),
];

/// A document that may be opened with its app; its contents are checked later.
/// The same list as the file manager's (apps/native/files_open.py).
fn openable(suffix: &str) -> bool {
    TEXT.contains(&suffix) || ZIP.contains(&suffix) || SIGNED.iter().any(|(known, _)| *known == suffix)
        || [".webp", ".wav", ".mp4", ".mov"].contains(&suffix)
}

/// Everything that must stay the same between showing and opening a document.
fn token(root: &str, root_id: Id, chain: &[(String, Id)], path: &str, name: &str, info: &Metadata) -> Option<String> {
    if !document(info) || !openable(&fold(extension(name))) { return None; }
    Some(sha256_hex(format!("{:?}", (root, root_id, chain, path, stamp(info))).as_bytes()))
}

/// Whether the start of a file is what its name promises.
fn genuine(suffix: &str, data: &[u8], truncated: bool) -> bool {
    if TEXT.contains(&suffix) {
        let Some(text) = decode(data, truncated) else { return false };
        let folded = text.trim_start().to_lowercase();
        return !text.chars().any(|c| c.is_control() && !matches!(c, '\t' | '\n' | '\r'))
            && !["#!", "<html", "<!doctype html", "<?xml", "<svg"].iter().any(|start| folded.starts_with(start))
            && !folded.contains("[desktop entry]") && !folded.contains("[desktop action");
    }
    match suffix {
        _ if ZIP.contains(&suffix) => data.starts_with(b"PK\x03\x04"),
        ".wav" => data.starts_with(b"RIFF") && data.get(8..12) == Some(b"WAVE"),
        ".webp" => data.starts_with(b"RIFF") && data.get(8..12) == Some(b"WEBP"),
        ".mp4" | ".mov" => data.get(4..8) == Some(b"ftyp"),
        _ => SIGNED.iter().any(|(known, start)| *known == suffix && data.starts_with(start)),
    }
}

/// Check the document header from a pinned file. Files also checks the
/// uncompressed Blender header in full (as in files_blend_preview.py).
pub(super) fn document_header(stream: &File, suffix: &str, size: u64) -> bool {
    if !openable(suffix) { return false; }
    let mut data = vec![0; size.min(4096) as usize];
    if stream.read_exact_at(&mut data, 0).is_err() { return false; }
    if suffix == ".blend" {
        blend_header(&data[..]).is_some() || compressed_blend(stream).is_some()
    } else { genuine(suffix, &data, size > data.len() as u64) }
}

/// The header inside a compressed Blender file.
fn compressed_blend(stream: &File) -> Option<()> {
    let mut magic = [0; 4];
    stream.read_exact_at(&mut magic, 0).ok()?;
    // The zstd decoder holds back a whole window, and Blender writes 1 MiB frames.
    let source = stream.take(4 * 1024 * 1024);
    let reader: Box<dyn Read> = match magic {
        [0x1f, 0x8b, ..] => Box::new(flate2::read::MultiGzDecoder::new(source)),
        [0x28, 0xb5, 0x2f, 0xfd] => Box::new(ruzstd::StreamingDecoder::new(source).ok()?),
        _ => return None,
    };
    blend_header(reader)
}

fn blend_header(mut reader: impl Read) -> Option<()> {
    let mut header = [0; 17];
    reader.read_exact(&mut header[..12]).ok()?;
    let digits = |range: std::ops::Range<usize>| header[range].iter().all(u8::is_ascii_digit);
    if !header.starts_with(b"BLENDER") { return None; }
    if header[7..12] != *b"17-01" {
        return (matches!(header[7], b'_' | b'-') && matches!(header[8], b'v' | b'V') && digits(9..12)).then_some(());
    }
    reader.read_exact(&mut header[12..]).ok()?;
    (header[12] == b'v' && header[13..].iter().all(u8::is_ascii_digit)).then_some(())
}

fn valid_token(token: &str) -> bool { token.len() == 64 && token.bytes().all(|b| matches!(b, b'0'..=b'9' | b'a'..=b'f')) }

/// Approve opening one shown document with its app.
fn open_result(root: &str, path: &str, token: &str) -> Reply<Value> {
    const UNCHECKED: Refusal = fail("파일 형식 또는 상태를 확인하지 못했습니다. 다시 검색하세요.");
    if !valid_token(token) { return Err(fail("기본 앱으로 열 수 없습니다. 다시 검색하세요.")); }
    let found = Found::locate(root, path)?;
    let info = found.info()?;
    if info.dev() != found.root_id.0 || found.token(&info).as_deref() != Some(token) { return Err(CANNOT_OPEN); }
    let before = stamp(&info);
    let stream = open_checked(&inside(&found.parent, found.name), &before).map_err(unreadable)?.ok_or(UNCHECKED)?;
    let mut data = vec![0; info.size().min(4096) as usize];
    stream.read_exact_at(&mut data, 0).map_err(|_| UNCHECKED)?;
    let suffix = fold(extension(found.name));
    let valid = genuine(&suffix, &data, info.size() > data.len() as u64) || (suffix == ".blend" && compressed_blend(&stream).is_some());
    if !valid || !stream.metadata().is_ok_and(|info| stamp(&info) == before) { return Err(UNCHECKED); }
    if found.token(&found.info_again()?).as_deref() != Some(token) { return Err(fail("파일이 변경되었습니다. 다시 검색하세요.")); }
    Ok(json!({"path": path, "uri": file_uri(Path::new(path)), "openToken": token}))
}

fn preview_result(root: &str, path: &str, token: Option<&str>) -> Reply<Value> {
    if token.is_some_and(|token| !valid_token(token)) { return Err(fail("파일을 다시 검색하세요.")); }
    let kind = kind(path.rsplit('/').next().unwrap_or_default()).ok_or(NO_PREVIEW)?;
    let found = Found::locate(root, path)?;
    let info = found.info()?;
    if !document(&info) || info.dev() != found.root_id.0 { return Err(NO_PREVIEW); }
    if token.is_some() && found.token(&info).as_deref() != token { return Err(FILE_CHANGED); }
    if too_large(kind, info.size()) { return Err(fail("파일이 너무 큽니다. 포함 폴더에서 확인하세요.")); }
    let before: Stamp = stamp(&info);
    let stream = open_checked(&inside(&found.parent, found.name), &before).map_err(unreadable)?.ok_or(FILE_CHANGED)?;
    let mut value = preview(&stream, kind).map_err(fail)?;
    // Through the folder's name again: an open parent alone would miss a renamed one.
    let unchanged = stamp(&found.info_again()?) == before && stream.metadata().is_ok_and(|info| stamp(&info) == before);
    if !unchanged { return Err(FILE_CHANGED); }
    value["path"] = json!(path);
    if let Some(token) = token { value["openToken"] = json!(token); }
    Ok(value)
}

// ---- checking shown results again ------------------------------------------------

/// Shown results of one folder, checked again before they are used.
struct Recheck<'a> { root: &'a str, root_id: Id, folder: File, deadline: Duration }

impl Recheck<'_> {
    fn status(path: &str, status: &str) -> Value { json!({"path": path, "status": status}) }

    /// `present` and `changed` keep their name, `moved` was renamed unchanged
    /// within its folder, `missing` is gone, and `unknown` could not be looked at.
    fn row(&self, path: &str, parts: &[&str], earlier: &Seen) -> Value {
        let Some((name, folders)) = parts.split_last() else { return Self::status(path, "unknown") };
        let parent = match self.folder.try_clone().and_then(|root| open_parents(root, self.root_id.0, folders)) {
            Ok(Some((parent, _))) => parent,
            // A folder on the way now belongs to another file system.
            Ok(None) => return Self::status(path, "missing"),
            Err(error) => return Self::status(path, if gone(&error) { "missing" } else { "unknown" }),
        };
        let now = match fs::symlink_metadata(inside(&parent, name)) {
            Ok(info) => Some(Seen::of(&info)),
            Err(error) if gone(&error) => None,
            Err(_) => return Self::status(path, "unknown"),
        };
        if let Some(now) = now.filter(|now| now.id == earlier.id) {
            return Self::with(now.row(path), if now == *earlier { "present" } else { "changed" });
        }
        match self.renamed(&parent, earlier) {
            Some(Some(renamed)) => {
                let folder = path.rsplit_once('/').map_or("", |(folder, _)| folder);
                let mut row = Self::with(earlier.row(path), "moved");
                row["movedTo"] = json!(format!("{folder}/{renamed}"));
                row
            }
            // Something else now has the name.
            Some(None) => match now {
                Some(now) => Self::with(now.row(path), "changed"),
                None => Self::status(path, "missing"),
            },
            None => Self::status(path, "unknown"),
        }
    }

    fn with(mut row: Value, status: &str) -> Value {
        row["status"] = json!(status);
        row
    }

    /// Another visible name in the same folder for exactly what was shown: the
    /// same inode alone may be a new file that reused it, and a file that was
    /// also changed is not told apart from one that was replaced. None if the
    /// folder could not be looked through in time.
    fn renamed(&self, parent: &File, earlier: &Seen) -> Option<Option<String>> {
        for (count, entry) in fs::read_dir(inside(parent, "")).ok()?.enumerate() {
            if count >= SCAN || boottime() >= self.deadline { return None; }
            let entry = entry.ok()?;
            if entry.ino() != earlier.id.1 { continue; }
            let Ok(name) = entry.file_name().into_string() else { continue };
            if name.starts_with('.') || name.chars().any(unsafe_char) { continue; }
            if entry.metadata().is_ok_and(|info| Seen::of(&info) == *earlier) { return Some(Some(name)); }
        }
        Some(None)
    }
}

/// `PATH CHECK` pairs of shown results below one folder.
fn recheck(root: &str, pairs: &[&str]) -> Reply<Value> {
    if pairs.is_empty() || pairs.len() % 2 != 0 || pairs.len() > 2 * RESULTS { return Err(CHOOSE); }
    let mut wanted = Vec::new();
    for pair in pairs.chunks(2) {
        wanted.push((pair[0], parts(root, pair[0])?, Seen::parse(pair[1]).ok_or(CHOOSE)?));
    }
    let (folder, root_id) = scope(root)?;
    let checking = Recheck { root, root_id, folder, deadline: boottime() + SEARCH_LIMIT };
    let rows: Vec<Value> = wanted.iter().map(|(path, parts, earlier)| checking.row(path, parts, earlier)).collect();
    check_root(checking.root, checking.root_id)?;
    Ok(json!({"root": root, "rows": rows}))
}

pub(super) fn dispatch(args: &[&str]) -> Option<Reply<Value>> {
    Some(match args {
        ["validate", path] => directory(path).map(|path| json!({"path": path})),
        ["resolve", path] => directory(path).and_then(|target|
            if target == *path { Ok(json!({"uri": file_uri(Path::new(path))})) } else { Err(MOVED) }),
        ["search", root, text] => search_one(root, text),
        ["search-all", text, roots @ ..] if !roots.is_empty() => search_all(roots, text, false),
        ["search-all-open", text, roots @ ..] if !roots.is_empty() => search_all(roots, text, true),
        ["resolve-result", root, path, kind] => resolve_result(root, path, kind),
        ["copy-result", root, path, kind] => resolve_result(root, path, kind).map(|_| json!({"path": path, "kind": kind})),
        ["open-result", root, path, token] => open_result(root, path, token),
        ["preview-result", root, path] => preview_result(root, path, None),
        ["preview-result", root, path, token] => preview_result(root, path, Some(token)),
        ["search-in", text, scopes @ ..] => search_in(home(), text, scopes),
        ["recheck", root, pairs @ ..] => recheck(root, pairs),
        _ => return None,
    })
}

#[cfg(test)]
#[path = "favorite_folders_tests.rs"]
mod tests;
