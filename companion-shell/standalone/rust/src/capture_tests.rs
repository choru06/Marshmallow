// SPDX-License-Identifier: MIT
//! Ported from tests/test_capture.py.
use super::*;
use std::{
    cell::{Cell, RefCell},
    collections::{BTreeSet, HashMap},
    os::unix::fs::{symlink, FileExt, MetadataExt},
    rc::Rc,
    sync::atomic::AtomicU64,
};

static NEXT: AtomicU64 = AtomicU64::new(0);

struct TestDir(PathBuf);
impl TestDir {
    fn new() -> Self {
        let dir = env::temp_dir().join(format!("mm-capture-{}-{}", std::process::id(), NEXT.fetch_add(1, Ordering::Relaxed)));
        fs::create_dir(&dir).unwrap();
        Self(dir)
    }
}
impl Drop for TestDir {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

// ---- PNG fixtures --------------------------------------------------------------

fn crc32(data: &[u8]) -> u32 {
    let mut crc = !0u32;
    for byte in data {
        crc ^= u32::from(*byte);
        for _ in 0..8 {
            crc = if crc & 1 != 0 { (crc >> 1) ^ 0xedb8_8320 } else { crc >> 1 };
        }
    }
    !crc
}

fn rgba(width: u32, height: u32, color: [u8; 4]) -> Rgba {
    Rgba { width, height, pixels: color.repeat(width as usize * height as usize) }
}

fn put(image: &mut Rgba, x: u32, y: u32, color: [u8; 4]) {
    let at = image.at(x, y);
    image.pixels[at..at + 4].copy_from_slice(&color);
}

fn get(image: &Rgba, x: u32, y: u32) -> [u8; 4] {
    let at = image.at(x, y);
    image.pixels[at..at + 4].try_into().unwrap()
}

fn png_of(image: &Rgba) -> Vec<u8> {
    let mut data = Vec::new();
    encode_png(&mut data, image).unwrap();
    data
}

fn png_raw(width: u32, height: u32, color: png::ColorType, data: &[u8], palette: Option<&[u8]>, trns: Option<&[u8]>) -> Vec<u8> {
    let mut out = Vec::new();
    {
        let mut encoder = png::Encoder::new(&mut out, width, height);
        encoder.set_color(color);
        encoder.set_depth(png::BitDepth::Eight);
        if let Some(palette) = palette {
            encoder.set_palette(palette.to_vec());
        }
        if let Some(trns) = trns {
            encoder.set_trns(trns.to_vec());
        }
        encoder.add_text_chunk("Comment".into(), "private".into()).unwrap();
        let mut writer = encoder.write_header().unwrap();
        writer.write_image_data(data).unwrap();
        writer.finish().unwrap();
    }
    out
}

/// Insert a chunk before the first chunk of type `before`.
fn insert_chunk(data: &[u8], before: &[u8; 4], kind: &[u8; 4], body: &[u8]) -> Vec<u8> {
    let mut at = 8;
    while &data[at + 4..at + 8] != before {
        at += 12 + u32::from_be_bytes(data[at..at + 4].try_into().unwrap()) as usize;
    }
    let mut chunk = (body.len() as u32).to_be_bytes().to_vec();
    let mut typed = kind.to_vec();
    typed.extend_from_slice(body);
    chunk.extend_from_slice(&typed);
    chunk.extend_from_slice(&crc32(&typed).to_be_bytes());
    [&data[..at], &chunk[..], &data[at..]].concat()
}

fn chunk_types(data: &[u8]) -> Vec<String> {
    let mut types = Vec::new();
    let mut at = 8;
    while at + 8 <= data.len() {
        let length = u32::from_be_bytes(data[at..at + 4].try_into().unwrap()) as usize;
        let kind = String::from_utf8_lossy(&data[at + 4..at + 8]).into_owned();
        if !types.contains(&kind) {
            types.push(kind);
        }
        at += 12 + length;
    }
    types
}

fn read_png(data: &[u8]) -> Rgba {
    decode_png(io::Cursor::new(data), u64::MAX).unwrap()
}

fn tiny_png() -> Vec<u8> {
    png_of(&rgba(1, 1, [9, 9, 9, 255]))
}

// ---- the tool double -----------------------------------------------------------

type Hook = Box<dyn FnMut(Checkpoint<'_>) -> io::Result<()>>;
type ToolRun = Box<dyn FnMut(&[String]) -> Outcome<i32>>;
type RegionRun = Box<dyn FnMut() -> Outcome<Option<Vec<u8>>>>;

struct Fake {
    folder: PathBuf,
    missing: Vec<&'static str>,
    executable: Option<PathBuf>,
    cancel: Rc<Cell<bool>>,
    commands: Rc<RefCell<Vec<Vec<String>>>>,
    tool: ToolRun,
    region: RegionRun,
    hook: Hook,
    opened: Vec<Vec<String>>,
    open_fails: bool,
    copied: Vec<(Vec<String>, Vec<u8>)>,
    copy_fails: bool,
    environment: HashMap<&'static str, &'static str>,
    portal_running: bool,
    portal_probes: usize,
    portal: Box<dyn FnMut() -> Outcome<PathBuf>>,
}

/// Writes `data` to the capture target, then exits with `code`.
fn writer(data: Vec<u8>, code: i32) -> ToolRun {
    Box::new(move |argv| {
        fs::write(argv.last().unwrap(), &data)?;
        Ok(code)
    })
}

impl Fake {
    fn new(dir: &TestDir) -> Self {
        Self {
            folder: dir.0.join("한글 사진").join("Screenshots"),
            missing: Vec::new(),
            executable: None,
            cancel: Rc::new(Cell::new(false)),
            commands: Rc::new(RefCell::new(Vec::new())),
            tool: writer(tiny_png(), 0),
            region: Box::new(|| Ok(Some(b"-20,10 400x300\n".to_vec()))),
            hook: Box::new(|_| Ok(())),
            opened: Vec::new(),
            open_fails: false,
            copied: Vec::new(),
            copy_fails: false,
            environment: HashMap::from([("MARSHMALLOW_STANDALONE", "1"), ("MARSHMALLOW_CAPTURE_BACKEND", "portal")]),
            portal_running: true,
            portal_probes: 0,
            portal: Box::new(|| Err(refuse("unavailable", "no portal"))),
        }
    }
    fn entries(&self) -> Vec<PathBuf> {
        let mut entries: Vec<PathBuf> = fs::read_dir(&self.folder).unwrap().map(|entry| entry.unwrap().path()).collect();
        entries.sort();
        entries
    }
    fn result(&self) -> PathBuf {
        fs::create_dir_all(&self.folder).unwrap();
        let target = self.folder.join("marshmallow-20261202-123456-Ab_123.png");
        fs::write(&target, tiny_png()).unwrap();
        target
    }
    fn source(&self, data: &[u8]) -> PathBuf {
        fs::create_dir_all(&self.folder).unwrap();
        let target = self.folder.join("marshmallow-20261206-123456-source.png");
        fs::write(&target, data).unwrap();
        target
    }
}

impl Tools for Fake {
    fn which(&self, name: &str) -> Option<PathBuf> {
        if self.missing.contains(&name) {
            return None;
        }
        Some(self.executable.clone().unwrap_or_else(|| PathBuf::from("/usr/bin").join(name)))
    }
    fn folder(&mut self) -> PathBuf {
        self.folder.clone()
    }
    fn cancelled(&self) -> bool {
        self.cancel.get()
    }
    fn now(&self) -> String {
        "20261210-101010".into()
    }
    fn capture_tool(&mut self, argv: &[String]) -> Outcome<i32> {
        self.commands.borrow_mut().push(argv.to_vec());
        (self.tool)(argv)
    }
    fn select_region(&mut self, _: &Path) -> Outcome<Option<Vec<u8>>> {
        (self.region)()
    }
    fn hand_off(&mut self, argv: &[String]) -> io::Result<()> {
        self.opened.push(argv.to_vec());
        if self.open_fails { Err(io::Error::other("rejected")) } else { Ok(()) }
    }
    fn copy(&mut self, argv: &[String], stdin: RawFd) -> io::Result<()> {
        let mut data = vec![0u8; 4096];
        // SAFETY: reads into our own buffer.
        let count = unsafe { libc::pread(stdin, data.as_mut_ptr().cast(), data.len(), 0) };
        data.truncate(count.max(0) as usize);
        self.copied.push((argv.to_vec(), data));
        if self.copy_fails { Err(io::Error::other("failed")) } else { Ok(()) }
    }
    fn env(&self, name: &str) -> Option<String> {
        self.environment.get(name).map(|value| (*value).to_owned())
    }
    fn portal_available(&mut self) -> bool {
        self.portal_probes += 1;
        self.portal_running
    }
    fn portal_screenshot(&mut self) -> Outcome<PathBuf> {
        (self.portal)()
    }
    fn checkpoint(&mut self, at: Checkpoint<'_>) -> io::Result<()> {
        (self.hook)(at)
    }
}

fn code<T: fmt::Debug>(result: Outcome<T>) -> &'static str {
    match result {
        Err(Fail::Refused(code, _)) => code,
        Err(Fail::Cancelled) => "cancelled",
        Err(Fail::Io(_)) => "io",
        Ok(value) => panic!("expected a failure, got {value:?}"),
    }
}

fn message<T: fmt::Debug>(result: Outcome<T>) -> String {
    match result {
        Err(Fail::Refused(_, message)) => message,
        other => panic!("expected a refusal, got {other:?}"),
    }
}

use std::fmt;

// ---- capture -------------------------------------------------------------------

#[test]
fn modes_pointer_and_private_unique_results() {
    let dir = TestDir::new();
    let mut fake = Fake::new(&dir);
    let mut files = BTreeSet::new();
    for (mode, flag) in MODES {
        let value = capture(&mut fake, mode, "true", false, "").unwrap();
        let command = fake.commands.borrow().last().unwrap().clone();
        assert!(command.contains(&flag.to_owned()) && command.contains(&"--pointer".into()) && command.contains(&"--new-instance".into()));
        let path = PathBuf::from(value["path"].as_str().unwrap());
        assert_eq!(value["url"], file_uri(&path));
        assert_eq!(fs::metadata(&path).unwrap().mode() & 0o777, 0o600);
        assert_eq!(fs::read(&path).unwrap(), tiny_png());
        files.insert(value["file"].as_str().unwrap().to_owned());
    }
    assert_eq!(files.len(), 4);
    assert_eq!(fake.entries().len(), 4);
    capture(&mut fake, "full", "false", false, "").unwrap();
    assert!(!fake.commands.borrow().last().unwrap().contains(&"--pointer".into()));
}

#[test]
fn standalone_full_current_and_region_use_grim_and_slurp() {
    let dir = TestDir::new();
    let mut fake = Fake::new(&dir);
    capture(&mut fake, "full", "true", true, "").unwrap();
    capture(&mut fake, "current", "false", true, "DP-1").unwrap();
    capture(&mut fake, "region", "false", true, "").unwrap();
    let commands = fake.commands.borrow().clone();
    let without_target = |command: &Vec<String>| command[..command.len() - 1].to_vec();
    assert_eq!(without_target(&commands[0]), ["/usr/bin/grim", "-c"]);
    assert_eq!(without_target(&commands[1]), ["/usr/bin/grim", "-o", "DP-1"]);
    assert_eq!(without_target(&commands[2]), ["/usr/bin/grim", "-g", "-20,10 400x300"]);
    for reply in [&b"invalid; command"[..], b"0,0 0x10", b"1,2 3x", b"\xff"] {
        let reply = reply.to_vec();
        fake.region = Box::new(move || Ok(Some(reply.clone())));
        assert_eq!(code(capture(&mut fake, "region", "false", true, "")), "invalid-region");
    }
    fake.region = Box::new(|| Ok(None));
    assert_eq!(code(capture(&mut fake, "region", "false", true, "")), "cancelled");
    assert_eq!(fake.commands.borrow().len(), 3);
    assert_eq!(fake.entries().len(), 3);
}

#[test]
fn standalone_unsupported_modes_never_spawn() {
    let dir = TestDir::new();
    let mut fake = Fake::new(&dir);
    for (mode, output) in [("window", ""), ("current", ""), ("current", "DP-1\nDP-2")] {
        assert_eq!(code(capture(&mut fake, mode, "false", true, output)), "invalid-options");
    }
    fake.missing = vec!["slurp"];
    assert_eq!(code(capture(&mut fake, "region", "false", true, "")), "unavailable");
    assert!(fake.commands.borrow().is_empty());
    assert!(!fake.folder.exists());
}

#[test]
fn invalid_options_and_unknown_arguments_have_no_side_effects() {
    let dir = TestDir::new();
    let mut fake = Fake::new(&dir);
    for (mode, pointer) in [("full;shutdown", "false"), ("full", "yes"), ("region", "1"), ("", "false")] {
        assert_eq!(code(capture(&mut fake, mode, pointer, false, "")), "invalid-options");
    }
    for args in [&[][..], &["capture"], &["capture", "full", "false", "extra"], &["delete", "/tmp/file"], &["edit-copy", "x", "redact"]] {
        let args: Vec<String> = args.iter().map(|arg| (*arg).to_owned()).collect();
        assert_eq!(code(dispatch(&mut fake, &args)), "invalid-options");
    }
    assert!(fake.commands.borrow().is_empty());
    assert!(!fake.folder.exists());
}

#[test]
fn unavailable_tool_does_not_create_folder() {
    let dir = TestDir::new();
    let mut fake = Fake::new(&dir);
    fake.missing = vec!["spectacle"];
    assert!(message(capture(&mut fake, "full", "false", false, "")).contains("Spectacle"));
    assert!(!fake.folder.exists());
}

#[test]
fn failed_empty_and_corrupt_captures_leave_nothing() {
    let dir = TestDir::new();
    let mut fake = Fake::new(&dir);
    fs::create_dir_all(&fake.folder).unwrap();
    let old = fake.folder.join("keep.png");
    fs::write(&old, tiny_png()).unwrap();
    fake.tool = writer(tiny_png(), 1);
    assert_eq!(code(capture(&mut fake, "full", "false", false, "")), "capture-failed");
    // Escape in the region selector: the tool exits normally without an image.
    fake.tool = Box::new(|_| Ok(0));
    assert_eq!(code(capture(&mut fake, "region", "false", false, "")), "cancelled");
    assert_eq!(code(capture(&mut fake, "full", "false", false, "")), "invalid-image");
    fake.tool = writer(b"not an image".repeat(8), 0);
    assert_eq!(code(capture(&mut fake, "window", "false", false, "")), "invalid-image");
    fake.tool = writer([&tiny_png()[..16], &[0; 8]].concat(), 0);
    assert_eq!(code(capture(&mut fake, "full", "false", false, "")), "invalid-image");
    assert_eq!(fake.entries(), vec![old.clone()]);
    assert_eq!(fs::read(&old).unwrap(), tiny_png());
}

#[test]
fn replaced_symlink_is_removed_without_changing_destination() {
    let dir = TestDir::new();
    let outside = dir.0.join("keep.txt");
    fs::write(&outside, "unchanged").unwrap();
    let mut fake = Fake::new(&dir);
    let link_target = outside.clone();
    fake.tool = Box::new(move |argv| {
        let target = Path::new(argv.last().unwrap());
        fs::remove_file(target)?;
        symlink(&link_target, target)?;
        Ok(0)
    });
    assert_eq!(code(capture(&mut fake, "full", "false", false, "")), "io");
    assert_eq!(fs::read_to_string(&outside).unwrap(), "unchanged");
    assert!(fake.entries().is_empty());
}

#[test]
fn cancellation_before_launch_during_wait_and_validation_discards_capture() {
    let dir = TestDir::new();
    let mut fake = Fake::new(&dir);
    fake.cancel.set(true);
    assert_eq!(code(capture(&mut fake, "full", "false", false, "")), "cancelled");
    assert!(fake.commands.borrow().is_empty());
    assert!(!fake.folder.exists());

    fake.cancel.set(false);
    let cancel = fake.cancel.clone();
    fake.tool = Box::new(move |argv| {
        fs::write(argv.last().unwrap(), tiny_png())?;
        cancel.set(true);
        Ok(0)
    });
    assert_eq!(code(capture(&mut fake, "full", "false", false, "")), "cancelled");
    assert!(fake.entries().is_empty());

    fake.cancel.set(false);
    fake.tool = writer(tiny_png(), 0);
    let cancel = fake.cancel.clone();
    fake.hook = Box::new(move |at| {
        if matches!(at, Checkpoint::Validated(_)) {
            cancel.set(true);
        }
        Ok(())
    });
    assert_eq!(code(capture(&mut fake, "full", "false", false, "")), "cancelled");
    assert!(fake.entries().is_empty());

    // The selector returned, then cancellation: the capture never launches.
    fake.cancel.set(false);
    fake.hook = Box::new(|_| Ok(()));
    let cancel = fake.cancel.clone();
    fake.region = Box::new(move || {
        cancel.set(true);
        Ok(Some(b"0,0 10x10".to_vec()))
    });
    let before = fake.commands.borrow().len();
    assert_eq!(code(capture(&mut fake, "region", "false", true, "")), "cancelled");
    assert_eq!(fake.commands.borrow().len(), before);
    assert!(fake.entries().is_empty());
}

#[test]
fn replacement_after_validation_never_chmods_or_publishes_foreign_data() {
    let dir = TestDir::new();
    let outside = dir.0.join("other.png");
    fs::write(&outside, tiny_png()).unwrap();
    fs::set_permissions(&outside, fs::Permissions::from_mode(0o644)).unwrap();
    let mut fake = Fake::new(&dir);
    let foreign = outside.clone();
    fake.hook = Box::new(move |at| {
        if let Checkpoint::Validated(target) = at {
            fs::remove_file(target)?;
            fs::hard_link(&foreign, target)?;
        }
        Ok(())
    });
    assert_eq!(code(capture(&mut fake, "full", "false", false, "")), "invalid-image");
    assert_eq!(fs::metadata(&outside).unwrap().mode() & 0o777, 0o644);
    assert_eq!(fs::read(&outside).unwrap(), tiny_png());
    assert!(fake.entries().is_empty());

    // Same inode, changed contents before chmod.
    fake.hook = Box::new(|at| {
        if let Checkpoint::Validated(target) = at {
            fs::write(target, [tiny_png(), b"modified".to_vec()].concat())?;
        }
        Ok(())
    });
    assert_eq!(code(capture(&mut fake, "full", "false", false, "")), "invalid-image");
    assert!(fake.entries().is_empty());
}

#[test]
fn external_writer_never_exposes_partial_public_png() {
    let dir = TestDir::new();
    let mut fake = Fake::new(&dir);
    let folder = fake.folder.clone();
    let public = move || fs::read_dir(&folder).unwrap().filter(|entry| entry.as_ref().unwrap().file_name().to_string_lossy().starts_with("marshmallow-")).count();
    fake.tool = Box::new(move |argv| {
        let target = Path::new(argv.last().unwrap());
        assert_eq!(fs::metadata(target.parent().unwrap())?.mode() & 0o777, 0o700);
        assert_eq!(public(), 0);
        fs::write(target, &tiny_png()[..12])?;
        assert_eq!(public(), 0);
        fs::write(target, tiny_png())?;
        Ok(0)
    });
    let value = capture(&mut fake, "full", "false", false, "").unwrap();
    let path = PathBuf::from(value["path"].as_str().unwrap());
    assert_eq!(fs::read(&path).unwrap(), tiny_png());
    assert_eq!(fake.entries(), vec![path]);
}

#[test]
fn existing_public_name_is_never_overwritten_or_removed() {
    let dir = TestDir::new();
    let mut fake = Fake::new(&dir);
    fake.hook = Box::new(|at| {
        if let Checkpoint::Publishing(public) = at {
            fs::write(public, b"existing")?;
        }
        Ok(())
    });
    assert_eq!(code(capture(&mut fake, "full", "false", false, "")), "io");
    let entries = fake.entries();
    assert_eq!(entries.len(), 1);
    assert_eq!(fs::read(&entries[0]).unwrap(), b"existing");
}

#[test]
fn destination_replacement_leaves_foreign_path_untouched() {
    let dir = TestDir::new();
    let mut fake = Fake::new(&dir);
    let (folder, moved) = (fake.folder.clone(), fake.folder.with_file_name("Moved"));
    let replacement = Rc::new(RefCell::new(None));
    let (seen, moved_to) = (replacement.clone(), moved.clone());
    fake.hook = Box::new(move |at| {
        if let Checkpoint::Validated(target) = at {
            fs::rename(&folder, &moved_to)?;
            fs::create_dir(&folder)?;
            fs::create_dir(target.parent().unwrap())?;
            fs::write(target, b"foreign")?;
            *seen.borrow_mut() = Some(target.to_path_buf());
        }
        Ok(())
    });
    assert_eq!(code(capture(&mut fake, "full", "false", false, "")), "invalid-image");
    let foreign = replacement.borrow().clone().unwrap();
    assert_eq!(fs::read(foreign).unwrap(), b"foreign");
    assert_eq!(fs::read_dir(&moved).unwrap().count(), 0);
}

#[test]
fn live_timeout_stops_the_whole_session_and_reports_it() {
    let dir = TestDir::new();
    let marker = dir.0.join("child.pid");
    let script = format!("sleep 30 & echo $! > '{}'; wait", marker.display());
    let started = Instant::now();
    let result = run_capture_tool(&["/bin/sh".into(), "-c".into(), script], Duration::from_millis(300));
    assert!(message(result).contains("2분"));
    assert!(started.elapsed() < Duration::from_secs(5));
    let pid: libc::pid_t = fs::read_to_string(&marker).unwrap().trim().parse().unwrap();
    // The grandchild in the tool's session is gone too (it may be a zombie
    // until its reaper runs; then kill(2) still succeeds, so check /proc).
    let deadline = Instant::now() + Duration::from_secs(3);
    while Instant::now() < deadline {
        let state = fs::read_to_string(format!("/proc/{pid}/stat")).unwrap_or_default();
        if state.is_empty() || state.contains(") Z ") {
            return;
        }
        thread::sleep(Duration::from_millis(20));
    }
    panic!("the capture tool's process group survived the timeout");
}

#[test]
fn live_tool_exit_code_is_observed_without_polling_delay() {
    let started = Instant::now();
    assert_eq!(run_capture_tool(&["/bin/sh".into(), "-c".into(), "exit 3".into()], CAPTURE_TIMEOUT).unwrap(), 3);
    assert!(started.elapsed() < Duration::from_millis(500));
}

// ---- open and copy -------------------------------------------------------------

#[test]
fn open_result_uses_validated_uri_and_preserves_spaces() {
    let dir = TestDir::new();
    let mut fake = Fake::new(&dir);
    let target = fake.result();
    for (kind, expected) in [("file", target.clone()), ("folder", fake.folder.clone())] {
        assert_eq!(open_result(&mut fake, kind, &name_of(&target)).unwrap(), Value::Null);
        assert_eq!(fake.opened.last().unwrap(), &vec!["/usr/bin/xdg-open".to_owned(), file_uri(&expected)]);
    }
    assert!(file_uri(&target).contains("%ED%95%9C%EA%B8%80%20%EC%82%AC%EC%A7%84"));
}

#[test]
fn open_rejects_paths_missing_files_and_symlinks() {
    let dir = TestDir::new();
    let mut fake = Fake::new(&dir);
    let target = fake.result();
    let name = name_of(&target);
    for bad in [format!("../{name}"), target.display().to_string(), "other.png".into(), "marshmallow-20261202-123456-missing.png".into()] {
        assert!(open_result(&mut fake, "file", &bad).is_err(), "{bad}");
    }
    fs::remove_file(&target).unwrap();
    symlink(dir.0.join("outside.png"), &target).unwrap();
    assert_eq!(code(open_result(&mut fake, "file", &name)), "missing-file");
    assert!(fake.opened.is_empty());
}

#[test]
fn open_path_refuses_same_basename_in_changed_folder() {
    let dir = TestDir::new();
    let mut fake = Fake::new(&dir);
    let target = fake.result();
    for (kind, expected) in [("file", target.clone()), ("folder", fake.folder.clone())] {
        dispatch(&mut fake, &["open-path".into(), kind.into(), target.display().to_string()]).unwrap();
        assert_eq!(fake.opened.last().unwrap()[1], file_uri(&expected));
    }
    fake.opened.clear();
    let name = name_of(&target);
    for kind in ["file", "folder"] {
        for wrong in [fake.folder.parent().unwrap().join(&name).display().to_string(), name.clone(), fake.folder.join("other.png").display().to_string()] {
            assert!(dispatch(&mut fake, &["open-path".into(), kind.into(), wrong.clone()]).is_err(), "{wrong}");
        }
    }
    assert!(fake.opened.is_empty());
}

#[test]
fn open_failures_are_reported_and_folder_opens_after_removal() {
    let dir = TestDir::new();
    let mut fake = Fake::new(&dir);
    let target = fake.result();
    let name = name_of(&target);
    fake.open_fails = true;
    assert!(message(open_result(&mut fake, "folder", &name)).contains("열지 못했습니다"));
    fake.open_fails = false;
    fake.missing = vec!["xdg-open"];
    assert_eq!(code(open_result(&mut fake, "file", &name)), "open-unavailable");
    fake.missing.clear();
    fs::remove_file(&target).unwrap();
    open_result(&mut fake, "folder", &name).unwrap();
    assert_eq!(fake.opened.last().unwrap()[1], file_uri(&fake.folder));
    assert_eq!(code(open_result(&mut fake, "file", &name)), "missing-file");
}

/// A real opener: detached into its own session with null streams, not waited for.
#[test]
fn live_opener_is_detached_and_immediate_failure_is_reported() {
    let dir = TestDir::new();
    let marker = dir.0.join("opener");
    let opener = dir.0.join("xdg-open");
    fs::write(&opener, format!(
        "#!/bin/sh\nprintf '%s %s %s %s %s\\n' $$ \"$(cut -d' ' -f6 /proc/$$/stat)\" \"$(readlink /proc/$$/fd/0)\" \"$(readlink /proc/$$/fd/1)\" \"$(readlink /proc/$$/fd/2)\" > '{}'\necho viewer output\nexec sleep 30\n",
        marker.display())).unwrap();
    fs::set_permissions(&opener, fs::Permissions::from_mode(0o700)).unwrap();
    let started = Instant::now();
    hand_off(&[opener.display().to_string(), "file:///x".into()]).unwrap();
    assert!(started.elapsed() < Duration::from_secs(2));
    let deadline = Instant::now() + Duration::from_secs(3);
    while !marker.exists() || fs::read_to_string(&marker).unwrap().lines().count() == 0 {
        assert!(Instant::now() < deadline, "test opener did not start");
        thread::sleep(Duration::from_millis(20));
    }
    let line = fs::read_to_string(&marker).unwrap();
    let fields: Vec<&str> = line.split_whitespace().collect();
    let pid: libc::pid_t = fields[0].parse().unwrap();
    assert_eq!(fields[1], fields[0], "the opener leads its own session");
    // SAFETY: getsid(0) queries this process.
    assert_ne!(fields[1].parse::<libc::pid_t>().unwrap(), unsafe { libc::getsid(0) });
    assert_eq!(&fields[2..], ["/dev/null"; 3]);
    // SAFETY: probing and then stopping our own disposable child.
    unsafe {
        assert_eq!(libc::kill(pid, 0), 0, "still alive after the hand-off");
        libc::kill(pid, libc::SIGTERM);
        libc::waitpid(pid, std::ptr::null_mut(), 0);
    }

    fs::write(&opener, "#!/bin/sh\nexit 4\n").unwrap();
    assert!(hand_off(&[opener.display().to_string(), "file:///x".into()]).is_err());
}

#[test]
fn copy_image_sends_only_validated_png_bytes() {
    let dir = TestDir::new();
    let mut fake = Fake::new(&dir);
    let target = fake.result();
    assert_eq!(dispatch(&mut fake, &["copy-image".into(), target.display().to_string()]).unwrap(), Value::Null);
    assert_eq!(fake.copied, vec![(vec!["/usr/bin/wl-copy".to_owned(), "--type".into(), "image/png".into()], tiny_png())]);
}

#[test]
fn copy_image_rejects_traversal_links_fifos_and_non_png_files() {
    let dir = TestDir::new();
    let mut fake = Fake::new(&dir);
    let target = fake.result();
    let outside = fake.folder.parent().unwrap().join(name_of(&target));
    fs::write(&outside, tiny_png()).unwrap();
    let link = fake.folder.join("marshmallow-20261202-123456-symlink.png");
    symlink(&outside, &link).unwrap();
    let hard = fake.folder.join("marshmallow-20261202-123456-hardlink.png");
    fs::hard_link(&outside, &hard).unwrap();
    let fifo = fake.folder.join("marshmallow-20261202-123456-fifo.png");
    let c_fifo = c_path(&fifo).unwrap();
    // SAFETY: a valid C string.
    assert_eq!(unsafe { libc::mkfifo(c_fifo.as_ptr(), 0o600) }, 0);
    fs::write(&target, b"not a PNG".repeat(8)).unwrap();
    let dotted = fake.folder.join("..").join("Screenshots").join(name_of(&target));
    for path in [&target, &outside, &link, &hard, &fifo, Path::new(&name_of(&target)), &dotted] {
        assert!(copy_image(&mut fake, &path.display().to_string()).is_err(), "{}", path.display());
    }
    assert!(fake.copied.is_empty());
}

#[test]
fn copy_image_reports_missing_clipboard_tool_and_failed_handoff() {
    let dir = TestDir::new();
    let mut fake = Fake::new(&dir);
    let target = fake.result().display().to_string();
    fake.missing = vec!["wl-copy"];
    assert_eq!(code(copy_image(&mut fake, &target)), "copy-unavailable");
    fake.missing.clear();
    fake.copy_fails = true;
    assert_eq!(code(copy_image(&mut fake, &target)), "copy-failed");
}

// ---- edits ---------------------------------------------------------------------

fn edit(fake: &mut Fake, path: &Path, kind: &str, marks: Option<(&str, &str)>) -> Outcome<Value> {
    edit_copy(fake, &path.display().to_string(), kind, marks.map(|marks| marks.0), marks.map(|marks| marks.1), EDIT_MAX_PIXELS)
}

fn decoded_preview(value: &Value) -> Vec<u8> {
    let text = value["png"].as_str().unwrap();
    let table = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    let mut bits = 0u32;
    let mut count = 0;
    let mut out = Vec::new();
    for byte in text.bytes().filter(|byte| *byte != b'=') {
        bits = bits << 6 | table.iter().position(|item| *item == byte).unwrap() as u32;
        count += 6;
        if count >= 8 {
            count -= 8;
            out.push((bits >> count) as u8);
        }
    }
    out
}

fn result_image(value: &Value) -> (PathBuf, Vec<u8>) {
    let path = PathBuf::from(value["path"].as_str().unwrap());
    let data = fs::read(&path).unwrap();
    (path, data)
}

#[test]
fn mark_preview_and_opaque_redaction_preserve_original() {
    let dir = TestDir::new();
    let mut fake = Fake::new(&dir);
    let source = rgba(17, 11, [7, 19, 231, 73]);
    let target = fake.source(&png_of(&source));
    let original = fs::read(&target).unwrap();
    let preview = edit(&mut fake, &target, "mark-preview", None).unwrap();
    assert_eq!((preview["width"].as_u64(), preview["height"].as_u64()), (Some(17), Some(11)));
    assert_eq!(read_png(&decoded_preview(&preview)), source);
    let token = preview["token"].as_str().unwrap().to_owned();
    let result = edit(&mut fake, &target, "redact", Some(("2,3,9,8", &token))).unwrap();
    let (path, data) = result_image(&result);
    let image = read_png(&data);
    for y in 0..11 {
        for x in 0..17 {
            let expected = if (2..9).contains(&x) && (3..8).contains(&y) { [0, 0, 0, 255] } else { [7, 19, 231, 73] };
            assert_eq!(get(&image, x, y), expected, "{x},{y}");
        }
    }
    assert_eq!(fs::read(&target).unwrap(), original);
    assert_eq!(fs::metadata(&path).unwrap().mode() & 0o777, 0o600);
    assert_eq!(result["url"], file_uri(&path));
    assert!(valid_filename(&name_of(&path)));
}

#[test]
fn mark_outline_leaves_interior_and_exterior_pixels() {
    let dir = TestDir::new();
    let mut fake = Fake::new(&dir);
    let target = fake.source(&png_of(&rgba(17, 11, [7, 19, 231, 73])));
    let preview = edit(&mut fake, &target, "mark-preview", None).unwrap();
    let token = preview["token"].as_str().unwrap().to_owned();
    let image = read_png(&result_image(&edit(&mut fake, &target, "outline", Some(("1,1,16,10", &token))).unwrap()).1);
    assert_eq!(get(&image, 1, 1), [255, 213, 0, 255]);
    assert_eq!(get(&image, 15, 9), [255, 213, 0, 255]);
    assert_eq!(get(&image, 8, 5), [7, 19, 231, 73]);
    assert_eq!(get(&image, 0, 0), [7, 19, 231, 73]);
    assert_eq!(get(&image, 16, 10), [7, 19, 231, 73]);
}

#[test]
fn mark_invalid_rectangle_and_stale_preview_never_save() {
    let dir = TestDir::new();
    let mut fake = Fake::new(&dir);
    let target = fake.source(&png_of(&rgba(17, 11, [0, 0, 255, 255])));
    let preview = edit(&mut fake, &target, "mark-preview", None).unwrap();
    let token = preview["token"].as_str().unwrap().to_owned();
    for rect in ["0,0,0,1", "1,1,18,4", "-1,0,2,3", "0,0,2,12", "00,0,1,1", "0,0,1,1;", "0,0,1", "0,0,1,1,1", ""] {
        assert_eq!(code(edit(&mut fake, &target, "redact", Some((rect, &token)))), "invalid-region", "{rect}");
    }
    assert_eq!(code(edit(&mut fake, &target, "redact", Some(("0,0,1,1", &"0".repeat(64))))), "invalid-image");
    thread::sleep(Duration::from_millis(10));
    fs::write(&target, png_of(&rgba(17, 11, [255, 0, 0, 255]))).unwrap();
    assert_eq!(code(edit(&mut fake, &target, "redact", Some(("0,0,1,1", &token)))), "invalid-image");
    assert_eq!(fake.entries(), vec![target]);
}

#[test]
fn mark_preview_is_bounded_and_full_edge_redaction_covers_everything() {
    let dir = TestDir::new();
    let mut fake = Fake::new(&dir);
    let target = fake.source(&png_of(&rgba(800, 400, [255, 0, 0, 255])));
    let preview = edit(&mut fake, &target, "mark-preview", None).unwrap();
    let small = read_png(&decoded_preview(&preview));
    assert_eq!((small.width, small.height), (320, 160));
    assert!(small.pixels.chunks_exact(4).all(|pixel| pixel == [255, 0, 0, 255]));
    let token = preview["token"].as_str().unwrap().to_owned();
    let image = read_png(&result_image(&edit(&mut fake, &target, "redact", Some(("0,0,800,400", &token))).unwrap()).1);
    assert!(image.pixels.chunks_exact(4).all(|pixel| pixel == [0, 0, 0, 255]));
}

#[test]
fn rotations_crop_and_marks_are_exact_and_preserve_the_original() {
    let dir = TestDir::new();
    let mut fake = Fake::new(&dir);
    let mut source = rgba(17, 11, [7, 19, 231, 73]);
    for (index, pixel) in source.pixels.chunks_exact_mut(4).enumerate() {
        pixel[0] = (index % 251) as u8;
    }
    put(&mut source, 0, 0, [255, 0, 0, 127]);
    let target = fake.source(&png_of(&source));
    let original = fs::read(&target).unwrap();
    let preview = edit(&mut fake, &target, "mark-preview", None).unwrap();
    assert_eq!(read_png(&decoded_preview(&preview)), source);
    let token = preview["token"].as_str().unwrap().to_owned();

    let mut redacted = source.clone();
    redacted.redact((2, 3, 9, 8));
    let mut outlined = source.clone();
    for y in 3..8 {
        for x in 2..9 {
            if x == 2 || x == 8 || y == 3 || y == 7 {
                put(&mut outlined, x, y, [255, 213, 0, 255]);
            }
        }
    }
    let (w, h) = (source.width, source.height);
    let expected = [
        ("rotate-left", source.map(h, w, |x, y| (w - 1 - y, x))),
        ("rotate-right", source.map(h, w, |x, y| (y, h - 1 - x))),
        ("crop-square", source.map(11, 11, |x, y| (x + 3, y))),
        ("redact", redacted),
        ("outline", outlined),
    ];
    assert_eq!(get(&expected[0].1, 0, 16), [255, 0, 0, 127]);
    assert_eq!(get(&expected[1].1, 10, 0), [255, 0, 0, 127]);
    let mut names = BTreeSet::new();
    for (kind, pixels) in expected {
        let marks = matches!(kind, "redact" | "outline").then_some(("2,3,9,8", token.as_str()));
        let value = edit(&mut fake, &target, kind, marks).unwrap();
        let (path, data) = result_image(&value);
        assert_eq!(read_png(&data), pixels, "{kind}");
        assert_eq!(chunk_types(&data), ["IHDR", "IDAT", "IEND"], "{kind}");
        assert_eq!(fs::metadata(&path).unwrap().mode() & 0o777, 0o600);
        assert_eq!(path.parent().unwrap(), fake.folder);
        assert!(name_of(&path).contains(kind));
        names.insert(path);
        assert_eq!(fs::read(&target).unwrap(), original);
    }
    assert_eq!(fake.entries().len(), 6);
}

#[test]
fn preview_and_edit_strip_metadata_and_keep_transparency() {
    let dir = TestDir::new();
    let mut fake = Fake::new(&dir);
    let red_green = [255, 0, 0, 0, 255, 0];
    let mut indexed = vec![0u8; 15];
    indexed[0] = 1;
    let mut rgb = vec![0u8; 45];
    rgb[0] = 255;
    let mut alpha = vec![0u8; 60];
    alpha[..4].copy_from_slice(&[255, 0, 0, 73]);
    let cases = [
        (png_raw(5, 3, png::ColorType::Indexed, &indexed, Some(&red_green), Some(&[0])), [0, 255, 0, 255], [255, 0, 0, 0]),
        (png_raw(5, 3, png::ColorType::Rgb, &rgb, None, Some(&[0, 0, 0, 0, 0, 0])), [255, 0, 0, 255], [0, 0, 0, 0]),
        (png_raw(5, 3, png::ColorType::Rgba, &alpha, None, None), [255, 0, 0, 73], [0, 0, 0, 0]),
    ];
    for (data, first, rest) in cases {
        let data = insert_chunk(&data, b"IDAT", b"iCCP", b"profile\0\0x\x9c\x03\0\0\0\0\x01");
        let data = insert_chunk(&data, b"IDAT", b"eXIf", b"MM\0*private description");
        let data = insert_chunk(&data, b"IDAT", b"pHYs", &[0, 0, 14, 196, 0, 0, 14, 196, 1]);
        // PNG permits text after IDAT, read only when decoding reaches it.
        let data = insert_chunk(&data, b"IEND", b"tEXt", b"Comment\0private after IDAT");
        let target = fake.source(&data);
        let original = fs::read(&target).unwrap();
        let mut expected = rgba(5, 3, rest);
        put(&mut expected, 0, 0, first);
        let preview = decoded_preview(&edit(&mut fake, &target, "mark-preview", None).unwrap());
        let rotated = result_image(&edit(&mut fake, &target, "rotate-right", None).unwrap()).1;
        for (output, pixels) in [(preview, expected.clone()), (rotated, expected.rotate_right())] {
            assert_eq!(read_png(&output), pixels);
            assert_eq!(chunk_types(&output), ["IHDR", "IDAT", "IEND"]);
        }
        assert_eq!(fs::read(&target).unwrap(), original);
    }
}

#[test]
fn edit_copy_rejects_invalid_and_oversize_sources() {
    let dir = TestDir::new();
    let mut fake = Fake::new(&dir);
    let target = fake.source(&png_of(&rgba(2, 2, [0, 0, 0, 255])));
    let link = fake.folder.join("marshmallow-20261202-123456-link.png");
    symlink(&target, &link).unwrap();
    let outside = fake.folder.parent().unwrap().join(name_of(&target));
    fs::copy(&target, &outside).unwrap();
    assert_eq!(code(edit(&mut fake, &target, "unknown", None)), "invalid-options");
    assert_eq!(code(edit(&mut fake, &target, "rotate-left", Some(("0,0,1,1", "x")))), "invalid-options");
    assert_eq!(code(edit(&mut fake, &link, "rotate-left", None)), "missing-file");
    assert_eq!(code(edit(&mut fake, &outside, "rotate-left", None)), "invalid-file");
    assert_eq!(code(edit_copy(&mut fake, &target.display().to_string(), "rotate-left", None, None, 3)), "edit-too-large");
    fs::write(&target, b"not a PNG").unwrap();
    assert_eq!(code(edit(&mut fake, &target, "rotate-left", None)), "invalid-image");
    fs::write(&target, [&png_of(&rgba(2, 2, [0, 0, 0, 255]))[..40], &[0; 40]].concat()).unwrap();
    assert_eq!(code(edit(&mut fake, &target, "rotate-left", None)), "edit-failed");
    assert_eq!(fake.entries().into_iter().collect::<BTreeSet<_>>(), [target, link].into_iter().collect());
}

#[test]
fn edit_copy_collision_and_failed_encoding_never_overwrite() {
    let dir = TestDir::new();
    let mut fake = Fake::new(&dir);
    let target = fake.source(&png_of(&rgba(2, 3, [0, 0, 0, 255])));
    let original = fs::read(&target).unwrap();
    fake.hook = Box::new(|_| Err(io::Error::other("disk full")));
    assert_eq!(code(edit(&mut fake, &target, "crop-square", None)), "edit-failed");
    assert_eq!(fake.entries(), vec![target.clone()]);
    assert_eq!(fs::read(&target).unwrap(), original);
}

#[test]
fn edit_copy_rejects_source_replacement_and_cancellation() {
    let dir = TestDir::new();
    let mut fake = Fake::new(&dir);
    let target = fake.source(&png_of(&rgba(3, 5, [0, 0, 0, 255])));
    fake.cancel.set(true);
    assert_eq!(code(edit(&mut fake, &target, "rotate-left", None)), "cancelled");
    fake.cancel.set(false);
    let replacement = fake.folder.parent().unwrap().join("replacement.png");
    fs::write(&replacement, png_of(&rgba(1, 2, [255, 0, 0, 255]))).unwrap();
    fake.hook = Box::new(move |at| {
        if let Checkpoint::EditWritten(source) = at {
            fs::rename(&replacement, source)?;
        }
        Ok(())
    });
    assert_eq!(code(edit(&mut fake, &target, "rotate-left", None)), "invalid-image");
    assert_eq!(fake.entries(), vec![target]);
}

// ---- helpers -------------------------------------------------------------------

#[test]
fn screenshot_folder_falls_back_to_pictures() {
    let dir = TestDir::new();
    let home = dir.0.canonicalize().unwrap();
    for (reply, expected) in [
        (home.display().to_string(), home.join("Pictures/Screenshots")),
        (format!("{}/", home.display()), home.join("Pictures/Screenshots")),
        ("relative".into(), home.join("Pictures/Screenshots")),
        (String::new(), home.join("Pictures/Screenshots")),
        (home.join("사진").display().to_string(), home.join("사진/Screenshots")),
    ] {
        assert_eq!(folder_from(&format!("{reply}\n"), &home), expected, "{reply}");
    }
    fs::create_dir(home.join("real")).unwrap();
    symlink(home.join("real"), home.join("link")).unwrap();
    assert_eq!(folder_from(&home.join("link").display().to_string(), &home), home.join("real/Screenshots"));
}

#[test]
fn names_uris_sizes_and_encodings() {
    for name in ["marshmallow-20261202-123456-Ab_123.png", "marshmallow-20261202-123456-rotate-left-0a.png"] {
        assert!(valid_filename(name), "{name}");
    }
    for name in ["marshmallow-2026120-123456-a.png", "marshmallow-20261202-123456-.png", "marshmallow-20261202-123456-a.png.txt",
                 "marshmallow-20261202-123456-a b.png", "../marshmallow-20261202-123456-a.png", "x-20261202-123456-a.png"] {
        assert!(!valid_filename(name), "{name}");
    }
    assert_eq!(file_uri(Path::new("/tmp/a b/한~.png")), "file:///tmp/a%20b/%ED%95%9C~.png");
    assert_eq!(thumbnail_size(800, 400, 320), (320, 160));
    assert_eq!(thumbnail_size(100, 1000, 320), (32, 320));
    assert_eq!(thumbnail_size(17, 11, 320), (17, 11));
    assert_eq!(thumbnail_size(1000, 3, 320), (320, 1));
    assert_eq!(base64(b""), "");
    assert_eq!(base64(b"f"), "Zg==");
    assert_eq!(base64(b"fo"), "Zm8=");
    assert_eq!(base64(b"foobar"), "Zm9vYmFy");
    assert!(valid_geometry("-20,10 400x300") && valid_geometry("0,-0 1x999999"));
    for geometry in ["0,0 0x1", "0,0 01x1", "0,0 1x1 ", "1234567,0 1x1", "0,0 1x", "a,0 1x1"] {
        assert!(!valid_geometry(geometry), "{geometry}");
    }
}

#[test]
fn replies_match_the_python_helper() {
    assert_eq!(reply(Ok(Value::Null)), (json!({"ok": true, "value": null}), 0));
    assert_eq!(reply(Err(Fail::Cancelled)).1, 0);
    assert_eq!(reply(Err(Fail::Cancelled)).0["cancelled"], true);
    assert_eq!(reply(Err(refuse("timeout", "x"))), (json!({"ok": false, "error": "timeout", "message": "x"}), 1));
    assert_eq!(reply(Err(Fail::Io(io::ErrorKind::NotFound.into()))).0["error"], "io-error");
}

// ---- portal copies (ported from tests/test_portal_capture.py) ------------------

/// A portal result outside the screenshot folder, owned by the portal.
fn portal_source(fake: &mut Fake, dir: &TestDir, data: &[u8]) -> PathBuf {
    let source = dir.0.join("portal").join("Screenshot from portal.png");
    fs::create_dir_all(source.parent().unwrap()).unwrap();
    fs::write(&source, data).unwrap();
    let path = source.clone();
    fake.portal = Box::new(move || Ok(path.clone()));
    source
}

fn public_pngs(fake: &Fake) -> Vec<PathBuf> {
    fs::read_dir(&fake.folder).map_or_else(|_| Vec::new(), |entries| {
        entries.map(|entry| entry.unwrap().path()).filter(|path| name_of(path).ends_with(".png")).collect()
    })
}

#[test]
fn portal_copy_is_private_unique_and_leaves_the_original() {
    let dir = TestDir::new();
    let mut fake = Fake::new(&dir);
    let source = portal_source(&mut fake, &dir, &tiny_png());
    let first = dispatch(&mut fake, &["capture-portal".into()]).unwrap();
    let second = dispatch(&mut fake, &["capture-portal".into()]).unwrap();
    assert_ne!(first["file"], second["file"]);
    for value in [&first, &second] {
        let path = PathBuf::from(value["path"].as_str().unwrap());
        assert!(valid_filename(&name_of(&path)), "{}", path.display());
        assert_eq!(path.parent().unwrap(), fake.folder);
        assert_eq!(fs::read(&path).unwrap(), tiny_png());
        assert_eq!(fs::metadata(&path).unwrap().mode() & 0o777, 0o600);
        assert_eq!(value["url"], file_uri(&path));
    }
    assert_eq!(fs::read(&source).unwrap(), tiny_png());
    assert_eq!(fake.entries().len(), 2, "no stage is left behind");
}

#[test]
fn portal_disabled_cancelled_or_unavailable_never_creates_folder() {
    let dir = TestDir::new();
    let mut fake = Fake::new(&dir);
    fake.environment.insert("MARSHMALLOW_CAPTURE_BACKEND", "");
    assert_eq!(code(dispatch(&mut fake, &["capture-portal".into()])), "invalid-options");
    fake.environment.insert("MARSHMALLOW_CAPTURE_BACKEND", "portal");
    fake.environment.insert("MARSHMALLOW_STANDALONE", "0");
    assert_eq!(code(dispatch(&mut fake, &["capture-portal".into()])), "invalid-options");
    fake.environment.insert("MARSHMALLOW_STANDALONE", "1");
    assert_eq!(code(dispatch(&mut fake, &["capture-portal".into()])), "unavailable");
    fake.portal = Box::new(|| Err(Fail::Cancelled));
    assert_eq!(code(dispatch(&mut fake, &["capture-portal".into()])), "cancelled");
    portal_source(&mut fake, &dir, &tiny_png());
    fake.cancel.set(true);
    assert_eq!(code(dispatch(&mut fake, &["capture-portal".into()])), "cancelled");
    fake.cancel.set(false);
    let cancel = fake.cancel.clone();
    fake.hook = Box::new(move |at| {
        if matches!(at, Checkpoint::PortalOpened) {
            cancel.set(true);
        }
        Ok(())
    });
    assert_eq!(code(dispatch(&mut fake, &["capture-portal".into()])), "cancelled");
    assert!(!fake.folder.exists());
}

#[test]
fn portal_rejects_links_fifos_shared_empty_oversize_and_non_png_results() {
    let dir = TestDir::new();
    let mut fake = Fake::new(&dir);
    let source = portal_source(&mut fake, &dir, &tiny_png());
    let portal = source.parent().unwrap().to_path_buf();
    let link = portal.join("link.png");
    symlink(&source, &link).unwrap();
    let hard = portal.join("hard.png");
    fs::write(&hard, tiny_png()).unwrap();
    fs::hard_link(&hard, portal.join("second-name.png")).unwrap();
    let fifo = portal.join("fifo.png");
    let c_fifo = c_path(&fifo).unwrap();
    // SAFETY: a valid C string.
    assert_eq!(unsafe { libc::mkfifo(c_fifo.as_ptr(), 0o600) }, 0);
    let empty = portal.join("empty.png");
    fs::write(&empty, b"").unwrap();
    let huge = portal.join("huge.png");
    let file = File::create(&huge).unwrap();
    file.write_all_at(&tiny_png(), 0).unwrap();
    file.set_len(256 * 1024 * 1024 + 1).unwrap();
    let text = portal.join("text.png");
    fs::write(&text, b"not an image".repeat(8)).unwrap();
    for (path, expected) in [(&link, "capture-failed"), (&hard, "capture-failed"), (&fifo, "capture-failed"),
                             (&empty, "capture-failed"), (&huge, "capture-failed"), (&text, "invalid-image")] {
        let returned = path.clone();
        fake.portal = Box::new(move || Ok(returned.clone()));
        assert_eq!(code(dispatch(&mut fake, &["capture-portal".into()])), expected, "{}", name_of(path));
    }
    assert!(!fake.folder.exists());
}

#[test]
fn portal_copy_never_exposes_a_partial_png_and_cancel_removes_only_its_stage() {
    let dir = TestDir::new();
    let mut fake = Fake::new(&dir);
    portal_source(&mut fake, &dir, &tiny_png());
    let (folder, cancel) = (fake.folder.clone(), fake.cancel.clone());
    let seen = Rc::new(Cell::new(false));
    let saw = seen.clone();
    fake.hook = Box::new(move |at| {
        if let Checkpoint::PortalCopied(stage) = at {
            assert!(stage.exists() && name_of(stage).ends_with(".tmp"));
            assert_eq!(fs::metadata(stage)?.mode() & 0o777, 0o600);
            let pngs = fs::read_dir(&folder)?.filter(|entry| entry.as_ref().unwrap().file_name().to_string_lossy().ends_with(".png")).count();
            assert_eq!(pngs, 0);
            saw.set(true);
            cancel.set(true);
        }
        Ok(())
    });
    assert_eq!(code(dispatch(&mut fake, &["capture-portal".into()])), "cancelled");
    assert!(seen.get());
    assert!(fake.entries().is_empty());
}

#[test]
fn portal_cancel_after_the_final_directory_check_prevents_publication() {
    let dir = TestDir::new();
    let mut fake = Fake::new(&dir);
    let source = portal_source(&mut fake, &dir, &tiny_png());
    let cancel = fake.cancel.clone();
    fake.hook = Box::new(move |at| {
        if matches!(at, Checkpoint::Publishing(_)) {
            cancel.set(true);
        }
        Ok(())
    });
    assert_eq!(code(dispatch(&mut fake, &["capture-portal".into()])), "cancelled");
    assert!(fake.entries().is_empty());
    assert_eq!(fs::read(&source).unwrap(), tiny_png());
}

#[test]
fn portal_stage_replacement_never_publishes_foreign_data() {
    let dir = TestDir::new();
    let mut fake = Fake::new(&dir);
    portal_source(&mut fake, &dir, &tiny_png());
    let foreign = dir.0.join("foreign.png");
    fs::write(&foreign, png_of(&rgba(2, 2, [255, 0, 0, 255]))).unwrap();
    fake.hook = Box::new(move |at| {
        if let Checkpoint::PortalCopied(stage) = at {
            fs::rename(&foreign, stage)?;
        }
        Ok(())
    });
    assert_eq!(code(dispatch(&mut fake, &["capture-portal".into()])), "capture-failed");
    assert!(public_pngs(&fake).is_empty());
    // The replacement is someone else's file: never unlinked by name.
    let left = fake.entries();
    assert_eq!(left.len(), 1);
    assert_eq!(fs::read(&left[0]).unwrap(), png_of(&rgba(2, 2, [255, 0, 0, 255])));
}

#[test]
fn portal_existing_public_name_is_never_overwritten() {
    let dir = TestDir::new();
    let mut fake = Fake::new(&dir);
    portal_source(&mut fake, &dir, &tiny_png());
    fake.hook = Box::new(|at| {
        if let Checkpoint::Publishing(public) = at {
            fs::write(public, b"existing")?;
        }
        Ok(())
    });
    assert_eq!(code(dispatch(&mut fake, &["capture-portal".into()])), "capture-failed");
    let entries = fake.entries();
    assert_eq!(entries.len(), 1, "the stage is removed");
    assert_eq!(fs::read(&entries[0]).unwrap(), b"existing");
}

#[test]
fn portal_moved_destination_is_rejected_and_replacement_untouched() {
    let dir = TestDir::new();
    let mut fake = Fake::new(&dir);
    portal_source(&mut fake, &dir, &tiny_png());
    let (folder, moved) = (fake.folder.clone(), fake.folder.with_file_name("Moved"));
    let moved_to = moved.clone();
    fake.hook = Box::new(move |at| {
        if matches!(at, Checkpoint::PortalCopied(_)) {
            fs::rename(&folder, &moved_to)?;
            fs::create_dir(&folder)?;
        }
        Ok(())
    });
    assert_eq!(code(dispatch(&mut fake, &["capture-portal".into()])), "capture-failed");
    assert_eq!(fs::read_dir(&moved).unwrap().count(), 0, "the stage is removed from the pinned folder");
    assert!(fake.entries().is_empty());
}

#[test]
fn portal_copy_creates_missing_parent_folders() {
    let dir = TestDir::new();
    let mut fake = Fake::new(&dir);
    fake.folder = dir.0.join("new").join("deeper").join("Screenshots");
    portal_source(&mut fake, &dir, &tiny_png());
    let value = dispatch(&mut fake, &["capture-portal".into()]).unwrap();
    assert_eq!(fs::read(value["path"].as_str().unwrap()).unwrap(), tiny_png());
}

// ---- availability (ported from tests/test_bridge_helpers.py capture-check) -----

#[test]
fn capture_check_reports_only_the_selected_backend_without_running_tools() {
    let dir = TestDir::new();
    let mut fake = Fake::new(&dir);
    let check = |fake: &mut Fake| dispatch(fake, &["capture-check".into()]).unwrap()["capture"].as_bool().unwrap();
    // Each row: session environment, missing tools, expected availability.
    type Row = (&'static [(&'static str, &'static str)], &'static [&'static str], bool);
    let rows: [Row; 7] = [
        (&[], &[], true),
        (&[], &["spectacle"], false),
        (&[("MARSHMALLOW_STANDALONE", "1")], &["spectacle"], true),
        (&[("MARSHMALLOW_STANDALONE", "1")], &["slurp"], false),
        (&[("MARSHMALLOW_STANDALONE", "1"), ("MARSHMALLOW_COMPOSITOR", "kwin")], &["grim", "slurp"], true),
        (&[("MARSHMALLOW_STANDALONE", "1"), ("MARSHMALLOW_COMPOSITOR", "kwin")], &["spectacle"], false),
        // Plasma never uses the portal backend, even when it is requested.
        (&[("MARSHMALLOW_CAPTURE_BACKEND", "portal")], &[], true),
    ];
    for (environment, missing, expected) in rows {
        fake.environment = environment.iter().copied().collect();
        fake.missing = missing.to_vec();
        assert_eq!(check(&mut fake), expected, "{environment:?} without {missing:?}");
    }
    assert_eq!(fake.portal_probes, 0);
    fake.environment = HashMap::from([("MARSHMALLOW_STANDALONE", "1"), ("MARSHMALLOW_CAPTURE_BACKEND", "portal")]);
    fake.missing = vec!["grim", "slurp", "spectacle"];
    assert!(check(&mut fake));
    fake.portal_running = false;
    fake.missing.clear();
    assert!(!check(&mut fake), "grim does not stand in for a missing portal");
    assert_eq!(fake.portal_probes, 2);
    assert!(fake.commands.borrow().is_empty() && !fake.folder.exists());
}
