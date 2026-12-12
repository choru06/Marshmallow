// SPDX-License-Identifier: MIT
use super::*;
use std::{fs, os::unix::{fs::{symlink, PermissionsExt}, net::UnixListener},
          sync::atomic::{AtomicU64, Ordering}, thread};

static NEXT: AtomicU64 = AtomicU64::new(0);

struct TestDir(PathBuf);
impl TestDir {
    fn new() -> Self {
        let dir = env::temp_dir().join(format!("mallow-auto-lock-{}-{}", std::process::id(), NEXT.fetch_add(1, Ordering::Relaxed)));
        fs::create_dir(&dir).unwrap();
        fs::set_permissions(&dir, fs::Permissions::from_mode(0o700)).unwrap();
        Self(dir)
    }
}
impl Drop for TestDir {
    fn drop(&mut self) { let _ = fs::remove_dir_all(&self.0); }
}

fn context(owner: &str) -> Context {
    Context { owner: owner.into(), session: "/org/freedesktop/login1/session/_1".into() }
}

const TOKEN: &str = "auto-fixture-1";

struct Fake {
    standalone: bool,
    managed: bool,
    observations: Vec<Result<Observation, Failure>>,
    clocks: Vec<Duration>,
    dir: PathBuf,
    locks: Vec<(Locker, Context)>,
    lock_result: Result<(), Failure>,
    authorization: bool,
    asked: Vec<String>,
}

impl Fake {
    fn new(dir: &Path) -> Self {
        Self { standalone: true, managed: true, observations: Vec::new(),
               clocks: vec![Duration::from_secs(100), Duration::from_secs(101), Duration::from_secs(102)],
               dir: dir.to_path_buf(), locks: Vec::new(), lock_result: Ok(()),
               authorization: true, asked: Vec::new() }
    }
    fn seen(mut self, locked: bool) -> Self {
        let observation = Observation { context: context(":1.2"),
            locker: Locker::Swaylock("/usr/bin/swaylock".into()), locked };
        self.observations = vec![Ok(observation.clone()), Ok(observation)];
        self
    }
}

impl Host for Fake {
    fn standalone(&self) -> bool { self.standalone }
    fn managed(&mut self) -> bool { self.managed }
    fn observe(&mut self) -> Result<Observation, Failure> { self.observations.remove(0) }
    fn clock(&mut self) -> Duration { self.clocks.remove(0) }
    fn guard_dir(&self) -> Option<PathBuf> { Some(self.dir.clone()) }
    fn authorize(&mut self, token: &str, _limit: Duration) -> bool {
        self.asked.push(token.into());
        self.authorization
    }
    fn lock(&mut self, locker: &Locker, context: &Context, token: &str, deadline: Duration) -> Result<(), Failure> {
        authorize_dispatch(self, token, deadline)?;
        self.locks.push((locker.clone(), context.clone()));
        self.lock_result
    }
}

#[test]
fn check_does_not_lock_and_apply_reuses_verified_locker() {
    let dir = TestDir::new();
    let mut host = Fake::new(&dir.0).seen(false);
    assert_eq!(request(Mode::Check, &mut host), Ok(json!({"available": true})));
    assert!(host.locks.is_empty());
    let mut host = Fake::new(&dir.0).seen(false);
    assert_eq!(request(Mode::Lock(TOKEN), &mut host), Ok(json!({"requested": true, "alreadyLocked": false})));
    assert_eq!(host.locks, vec![(Locker::Swaylock("/usr/bin/swaylock".into()), context(":1.2"))]);
}

#[test]
fn locked_hint_only_suppresses_duplicate() {
    let dir = TestDir::new();
    let mut host = Fake::new(&dir.0).seen(true);
    assert_eq!(request(Mode::Lock(TOKEN), &mut host), Ok(json!({"requested": false, "alreadyLocked": true})));
    assert!(host.locks.is_empty());
}

#[test]
fn unmanaged_unsupported_or_unobservable_sessions_never_lock() {
    let dir = TestDir::new();
    for failure in [NO_SESSION, POWER_STATE, LOCKED_UNKNOWN, NO_LOCKER] {
        let mut host = Fake::new(&dir.0);
        host.observations = vec![Err(failure)];
        assert_eq!(request(Mode::Lock(TOKEN), &mut host), Err(failure));
        assert!(host.locks.is_empty());
    }
    let mut host = Fake::new(&dir.0).seen(false);
    host.managed = false;
    assert_eq!(request(Mode::Lock(TOKEN), &mut host), Err(MANAGED_REQUIRED));
    let mut host = Fake::new(&dir.0).seen(false);
    host.standalone = false;
    assert_eq!(request(Mode::Check, &mut host), Err(MANAGED_REQUIRED));
    assert!(host.locks.is_empty());
}

#[test]
fn context_or_locker_change_never_locks() {
    let dir = TestDir::new();
    let mut host = Fake::new(&dir.0).seen(false);
    host.observations[1].as_mut().unwrap().context = context(":1.3");
    assert_eq!(request(Mode::Lock(TOKEN), &mut host), Err(CHANGED));
    let mut host = Fake::new(&dir.0).seen(false);
    host.observations[1].as_mut().unwrap().locker = Locker::Kwin(":1.9".into());
    assert_eq!(request(Mode::Lock(TOKEN), &mut host), Err(CHANGED));
    // A lock that appeared while waiting for the guard is not requested again.
    let mut host = Fake::new(&dir.0).seen(false);
    host.observations[1].as_mut().unwrap().locked = true;
    assert_eq!(request(Mode::Lock(TOKEN), &mut host), Ok(json!({"requested": false, "alreadyLocked": true})));
    assert!(host.locks.is_empty());
}

#[test]
fn deadline_includes_suspend_and_has_exact_boundary() {
    let dir = TestDir::new();
    for (end, locks) in [(Duration::from_millis(104_999), true), (Duration::from_secs(105), false),
                         (Duration::from_secs(135), false)] {
        let mut host = Fake::new(&dir.0).seen(false);
        host.clocks = vec![Duration::from_secs(100), end];
        if locks { host.clocks.push(end); }
        let result = request(Mode::Lock(TOKEN), &mut host);
        if locks {
            assert_eq!(result, Ok(json!({"requested": true, "alreadyLocked": false})));
            assert_eq!(host.locks.len(), 1);
        } else {
            assert_eq!(result, Err(EXPIRED));
            assert!(host.locks.is_empty());
        }
        assert!(host.clocks.is_empty(), "every clock read is accounted for");
    }
}

#[test]
fn missing_or_invalid_token_never_probes_or_locks() {
    let dir = TestDir::new();
    let long = format!("auto-{}", "a".repeat(124));
    for token in ["", "--", "other-1", "auto-", "auto-!", "auto-A", "auto-1\n", long.as_str()] {
        let mut host = Fake::new(&dir.0).seen(false);
        assert_eq!(request(Mode::Lock(token), &mut host), Err(RETIRED), "{token:?}");
        assert_eq!(host.observations.len(), 2, "never probes");
        assert!(host.locks.is_empty() && host.asked.is_empty());
    }
}

#[test]
fn retired_or_late_authorization_cannot_lock() {
    let dir = TestDir::new();
    let mut host = Fake::new(&dir.0).seen(false);
    host.authorization = false;
    assert_eq!(request(Mode::Lock(TOKEN), &mut host), Err(RETIRED));
    assert_eq!(host.asked, [TOKEN]);
    assert!(host.locks.is_empty());
    // An approval that arrives after the deadline, even across suspend, is void.
    let mut host = Fake::new(&dir.0).seen(false);
    host.clocks = [100, 104, 135].map(Duration::from_secs).to_vec();
    assert_eq!(request(Mode::Lock(TOKEN), &mut host), Err(EXPIRED));
    assert_eq!(host.asked, [TOKEN]);
    assert!(host.locks.is_empty());
}

#[test]
fn authorization_asks_the_shell_ipc_and_fails_closed() {
    let dir = TestDir::new();
    let qs = dir.0.join("qs");
    let log = dir.0.join("args");
    for (body, limit, expected) in [("echo authorized", 5000, true), ("echo retired", 5000, false),
            ("echo authorized; exit 1", 5000, false), ("echo authorized extra", 5000, false),
            ("exec sleep 5", 100, false)] {
        fs::write(&qs, format!("#!/bin/sh\nprintf '%s ' \"$@\" > '{}'\n{body}\n", log.display())).unwrap();
        fs::set_permissions(&qs, fs::Permissions::from_mode(0o700)).unwrap();
        assert_eq!(authorized(&qs, Path::new("/s/shell.qml"), TOKEN, Duration::from_millis(limit)), expected, "{body}");
    }
    assert_eq!(fs::read_to_string(&log).unwrap(), "ipc --path /s/shell.qml call marshmallow autoLockAuthorized auto-fixture-1 ");
    assert!(!authorized(&dir.0.join("missing"), Path::new("/s/shell.qml"), TOKEN, Duration::from_secs(1)));
}

#[test]
fn lock_failure_is_reported_as_is() {
    let dir = TestDir::new();
    let mut host = Fake::new(&dir.0).seen(false);
    host.lock_result = Err(LOCK_TOOL);
    assert_eq!(request(Mode::Lock(TOKEN), &mut host), Err(LOCK_TOOL));
}

#[test]
fn guard_contention_symlink_and_loose_mode_fail_closed() {
    let dir = TestDir::new();
    let held = Guard::acquire(&dir.0).unwrap();
    let mut host = Fake::new(&dir.0).seen(false);
    assert_eq!(request(Mode::Lock(TOKEN), &mut host), Err(UNCONFIRMED));
    assert!(host.locks.is_empty());
    drop(held);
    // Released on drop: a later idle period can lock.
    assert!(Guard::acquire(&dir.0).is_ok());

    let lock = dir.0.join("auto-lock.lock");
    fs::set_permissions(&lock, fs::Permissions::from_mode(0o644)).unwrap();
    assert!(Guard::acquire(&dir.0).is_err());
    fs::remove_file(&lock).unwrap();

    let sentinel = dir.0.join("sentinel");
    fs::write(&sentinel, "unchanged").unwrap();
    symlink(&sentinel, &lock).unwrap();
    let mut host = Fake::new(&dir.0).seen(false);
    assert_eq!(request(Mode::Lock(TOKEN), &mut host), Err(UNCONFIRMED));
    assert_eq!(fs::read_to_string(&sentinel).unwrap(), "unchanged");
    assert!(host.locks.is_empty());
}

#[test]
fn guard_drop_releases_lock_even_if_description_is_inherited() {
    let dir = TestDir::new();
    let guard = Guard::acquire(&dir.0).unwrap();
    let inherited = guard.0.try_clone().unwrap();
    assert!(Guard::acquire(&dir.0).is_err());
    drop(guard);
    let next = Guard::acquire(&dir.0).expect("drop must unlock, not merely close");
    drop(inherited);
    assert!(Guard::acquire(&dir.0).is_err(), "closing old duplicate cannot unlock new owner");
    drop(next);
    assert!(Guard::acquire(&dir.0).is_ok());
}

#[test]
fn authorization_rejects_incomplete_or_oversized_stdout() {
    let dir = TestDir::new();
    let qs = dir.0.join("qs");
    for body in [
        "printf 'authorized'; printf '%54s' ''; printf 'x'",
        "printf 'authorized'; sleep 3 & exit 0",
        "sleep 3 & exit 0",
    ] {
        fs::write(&qs, format!("#!/bin/sh\n{body}\n")).unwrap();
        fs::set_permissions(&qs, fs::Permissions::from_mode(0o700)).unwrap();
        let start = Instant::now();
        assert!(!authorized(&qs, Path::new("/s/shell.qml"), TOKEN, Duration::from_millis(200)), "{body}");
        assert!(start.elapsed() < Duration::from_secs(2), "inherited stdout blocked: {body}");
    }
}

#[test]
fn locker_plan_matches_the_supported_sessions() {
    assert_eq!(locker_plan("", "", "niri"), None);
    assert_eq!(locker_plan("wayland-1", "", "niri"), Some(Plan::Swaylock));
    assert_eq!(locker_plan("wayland-1", "swaylock", "kwin"), Some(Plan::Swaylock));
    assert_eq!(locker_plan("wayland-1", "", "kwin"), Some(Plan::Kwin));
    assert_eq!(locker_plan("wayland-1", "kwin", "kwin"), Some(Plan::Kwin));
    // KWin is chosen only on KWin, and never falls back to a second locker.
    assert_eq!(locker_plan("wayland-1", "kwin", "niri"), None);
    assert_eq!(locker_plan("wayland-1", "", "unknown"), None);
    assert_eq!(locker_plan("wayland-1", "gtklock", "niri"), None);
}

#[test]
fn marshmallow_selects_only_swaylock_on_wayland() {
    for choice in ["", "swaylock"] {
        assert_eq!(locker_plan("wayland-1", choice, "marshmallow"), Some(Plan::Swaylock));
        assert_eq!(locker_plan("", choice, "marshmallow"), None);
    }
    for choice in ["kwin", "gtklock", "native", "/tmp/swaylock"] {
        assert_eq!(locker_plan("wayland-1", choice, "marshmallow"), None, "{choice}");
    }
}

fn bind_endpoint(dir: &TestDir) -> (PathBuf, UnixListener) {
    let session = dir.0.join("mm-session-test");
    fs::create_dir(&session).unwrap();
    fs::set_permissions(&session, fs::Permissions::from_mode(0o700)).unwrap();
    let endpoint = session.join("control");
    let listener = UnixListener::bind(&endpoint).unwrap();
    (endpoint, listener)
}

fn supervisor(dir: &TestDir, reply: &'static [u8]) -> (PathBuf, thread::JoinHandle<Vec<u8>>) {
    let (endpoint, listener) = bind_endpoint(dir);
    let server = thread::spawn(move || {
        let (mut stream, _) = listener.accept().unwrap();
        let mut request = [0u8; 6];
        stream.read_exact(&mut request).unwrap();
        stream.write_all(reply).unwrap();
        request.to_vec()
    });
    (endpoint, server)
}

#[test]
fn supervisor_probe_requires_ready_from_a_private_endpoint() {
    let dir = TestDir::new();
    let (endpoint, server) = supervisor(&dir, b"ready\n");
    assert!(managed_ready(&dir.0, &endpoint));
    assert_eq!(server.join().unwrap(), b"probe\n");

    let dir = TestDir::new();
    let (endpoint, server) = supervisor(&dir, b"denied\n");
    assert!(!managed_ready(&dir.0, &endpoint));
    server.join().unwrap();

    let dir = TestDir::new();
    let (endpoint, _listener) = bind_endpoint(&dir);
    fs::set_permissions(endpoint.parent().unwrap(), fs::Permissions::from_mode(0o750)).unwrap();
    assert_eq!(managed_endpoint(&dir.0, &endpoint), None);
    fs::set_permissions(endpoint.parent().unwrap(), fs::Permissions::from_mode(0o700)).unwrap();
    // Only the inherited layout: runtime/mm-session-*/control.
    assert_eq!(managed_endpoint(&dir.0.join("elsewhere"), &endpoint), None);
    assert_eq!(managed_endpoint(&dir.0, &endpoint.with_file_name("other")), None);
    assert_eq!(managed_endpoint(Path::new(""), &endpoint), None);
    assert_eq!(managed_endpoint(&dir.0, &endpoint), Some(endpoint.clone()));
}

#[test]
fn replies_use_the_bridge_envelope() {
    assert_eq!(reply(Ok(json!({"available": true}))), (json!({"ok": true, "value": {"available": true}}), 0));
    assert_eq!(reply(Err(EXPIRED)), (json!({"ok": false, "error": "auto-lock-expired",
        "message": "자동 잠금 확인 시간이 지났습니다. 다음 유휴 상태에서 다시 확인합니다."}), 1));
}
