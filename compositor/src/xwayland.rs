// SPDX-License-Identifier: GPL-3.0-or-later
//! `xwayland-satellite` supervisor (prototype).
//!
//! X11 clients are served by an external `xwayland-satellite` process that
//! connects back to this compositor as an ordinary Wayland client. This
//! module only supervises that process: it picks a free X display number,
//! launches the child, and restarts it with exponential backoff when it dies.
//!
//! Nothing here blocks the compositor's event loop. [`XWaylandSupervisor::poll`]
//! only calls `try_wait()`, and the child's stdio is `/dev/null`, so there is
//! no pipe that could fill up and stall it.

use std::{
    ffi::{OsStr, OsString},
    fs,
    path::Path,
    process::{Child, Command, Stdio},
    time::{Duration, Instant},
};

use tracing::{info, warn};

/// Highest display number accepted (`:65535`).
pub const MAX_DISPLAY: u32 = 65535;
/// Upper bound for [`XWaylandConfig::max_restarts`].
pub const MAX_RESTARTS_LIMIT: u32 = 20;
/// Default for [`XWaylandConfig::max_restarts`].
pub const DEFAULT_MAX_RESTARTS: u32 = 5;
/// First restart delay; doubles per attempt.
pub const BASE_BACKOFF: Duration = Duration::from_secs(1);
/// Longest restart delay.
pub const MAX_BACKOFF: Duration = Duration::from_secs(16);
/// A child alive at least this long resets the restart counter.
pub const STABLE_DURATION: Duration = Duration::from_secs(30);

const X11_SOCKET_DIR: &str = "/tmp/.X11-unix";
const X11_LOCK_DIR: &str = "/tmp";

/// User-facing XWayland settings.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct XWaylandConfig {
    /// Opt-in: when false the supervisor must not be started.
    pub enabled: bool,
    /// Executable launched as `<binary> :<display>`.
    pub binary: String,
    /// Fixed display number; `None` picks the first free one from `1`.
    pub display: Option<u32>,
    /// Restart attempts before giving up (clamped to `0..=20`).
    pub max_restarts: u32,
}

impl Default for XWaylandConfig {
    fn default() -> Self {
        Self {
            enabled: false,
            binary: "xwayland-satellite".into(),
            display: None,
            max_restarts: DEFAULT_MAX_RESTARTS,
        }
    }
}

impl XWaylandConfig {
    /// Rejects values that could never launch a child.
    pub fn validate(&self) -> Result<(), String> {
        if self.binary.trim().is_empty() {
            return Err("xwayland binary must not be empty".into());
        }
        if self.binary.contains('\0') {
            return Err("xwayland binary must not contain NUL bytes".into());
        }
        if let Some(display) = self.display {
            if display > MAX_DISPLAY {
                return Err(format!("xwayland display {display} exceeds {MAX_DISPLAY}"));
            }
        }
        Ok(())
    }

    /// `max_restarts` clamped to [`MAX_RESTARTS_LIMIT`].
    pub fn effective_max_restarts(&self) -> u32 {
        self.max_restarts.min(MAX_RESTARTS_LIMIT)
    }
}

/// Accepts exactly `:<digits>` with the number in `0..=65535`.
///
/// Anything else (hostnames, screen suffixes, whitespace, control characters)
/// is refused so the value is safe to put into `DISPLAY`.
pub fn is_valid_display_name(value: &str) -> bool {
    let Some(digits) = value.strip_prefix(':') else {
        return false;
    };
    !digits.is_empty()
        && digits.bytes().all(|b| b.is_ascii_digit())
        && digits.parse::<u32>().is_ok_and(|n| n <= MAX_DISPLAY)
}

/// Extracts the first valid `:N` token from a readiness line such as
/// `:12`, `DISPLAY=:12` or `Connected to Xwayland on :12`.
#[cfg(test)]
pub fn parse_display_line(line: &str) -> Option<String> {
    line.split(|c: char| c.is_whitespace() || matches!(c, '=' | '"' | '\'' | ',' | ';'))
        .map(|token| token.trim_end_matches(['.', ')', ']']))
        .find(|token| is_valid_display_name(token))
        .map(str::to_owned)
}

/// Sets `DISPLAY` for a child when `xwayland_display` is a valid display name,
/// otherwise removes any inherited host `DISPLAY`.
pub fn configure_child_display(command: &mut Command, xwayland_display: Option<&str>) {
    match xwayland_display {
        Some(display) if is_valid_display_name(display) => {
            command.env("DISPLAY", display);
        }
        _ => {
            command.env_remove("DISPLAY");
        }
    }
}

fn display_in_use(socket_dir: &Path, lock_dir: &Path, number: u32) -> bool {
    // symlink_metadata: a dangling symlink still occupies the name.
    fs::symlink_metadata(socket_dir.join(format!("X{number}"))).is_ok()
        || fs::symlink_metadata(lock_dir.join(format!(".X{number}-lock"))).is_ok()
}

/// First display number `>= 1` without an X11 socket or lock file in the
/// given directories. Read-only: nothing is created or deleted.
pub fn find_free_display_in(socket_dir: &Path, lock_dir: &Path) -> Option<u32> {
    (1..=MAX_DISPLAY).find(|&n| !display_in_use(socket_dir, lock_dir, n))
}

/// Explains a failed launch. A missing binary is the common case on a fresh
/// install, so it names the package and the consequence instead of a bare
/// `No such file or directory`.
pub fn launch_error(binary: &str, err: &std::io::Error) -> String {
    if err.kind() == std::io::ErrorKind::NotFound {
        format!(
            "{binary} not found; X11-only apps will not open until the \
             xwayland-satellite package is installed"
        )
    } else {
        format!("cannot launch {binary}: {err}")
    }
}

/// Pure restart bookkeeping; callers supply all durations.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct RestartPolicy {
    max_restarts: u32,
    attempts: u32,
}

impl RestartPolicy {
    pub fn new(max_restarts: u32) -> Self {
        Self { max_restarts: max_restarts.min(MAX_RESTARTS_LIMIT), attempts: 0 }
    }

    /// Restarts scheduled since the last stable run.
    pub fn attempts(&self) -> u32 {
        self.attempts
    }

    /// Delay before restart number `attempt` (0-based): 1s, 2s, 4s, 8s, 16s, 16s...
    pub fn backoff_for(attempt: u32) -> Duration {
        BASE_BACKOFF
            .checked_mul(1u32 << attempt.min(4))
            .map_or(MAX_BACKOFF, |delay| delay.min(MAX_BACKOFF))
    }

    /// Records an exit after the child ran for `ran_for`.
    ///
    /// Returns the delay before the next start, or `None` once the attempt
    /// budget is spent. A run of at least [`STABLE_DURATION`] resets the budget.
    pub fn on_exit(&mut self, ran_for: Duration) -> Option<Duration> {
        if ran_for >= STABLE_DURATION {
            self.attempts = 0;
        }
        if self.attempts >= self.max_restarts {
            return None;
        }
        let delay = Self::backoff_for(self.attempts);
        self.attempts += 1;
        Some(delay)
    }
}

/// What [`XWaylandSupervisor::poll`] observed.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Event {
    /// A child is running and serves this display (`":N"`).
    Started(String),
    /// The child exited (or could not be started).
    Exited { code: Option<i32>, will_restart: bool },
    /// The restart budget is spent; the supervisor is now idle.
    GaveUp,
}

enum State {
    Running { child: Child, display: String, started_at: Instant },
    Waiting { restart_at: Instant },
    Stopped,
}

/// Owns a single `xwayland-satellite` child.
pub struct XWaylandSupervisor {
    config: XWaylandConfig,
    socket_name: OsString,
    policy: RestartPolicy,
    // Existing shell and activation services retain the first DISPLAY.
    initial_display: u32,
    state: State,
    pending: Option<Event>,
    /// Replaces the `:N` argument; used by tests to run `/bin/sh -c ...`.
    arg_override: Option<Vec<OsString>>,
}

fn build_command(
    binary: &str,
    args: &[OsString],
    socket_name: &OsStr,
) -> Command {
    let mut command = Command::new(binary);
    command
        .args(args)
        .env("WAYLAND_DISPLAY", socket_name)
        .env("XDG_SESSION_TYPE", "wayland")
        // The satellite is a Wayland client of *this* compositor; never let
        // host-provided display/fd/activation state redirect it.
        .env_remove("DISPLAY")
        .env_remove("WAYLAND_SOCKET")
        .env_remove("XDG_ACTIVATION_TOKEN")
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    command
}

impl XWaylandSupervisor {
    /// Validates `config` and launches the first child.
    pub fn start(config: XWaylandConfig, socket_name: OsString) -> Result<Self, String> {
        Self::start_inner(config, socket_name, None)
    }

    fn start_inner(
        config: XWaylandConfig,
        socket_name: OsString,
        arg_override: Option<Vec<OsString>>,
    ) -> Result<Self, String> {
        Self::start_in(
            config, socket_name, arg_override,
            Path::new(X11_SOCKET_DIR), Path::new(X11_LOCK_DIR),
        )
    }

    fn start_in(
        config: XWaylandConfig,
        socket_name: OsString,
        arg_override: Option<Vec<OsString>>,
        socket_dir: &Path,
        lock_dir: &Path,
    ) -> Result<Self, String> {
        config.validate()?;
        if !config.enabled {
            return Err("xwayland is disabled".into());
        }
        let (child, x11, number) = Self::spawn(
            &config, &socket_name, arg_override.as_deref(), None, socket_dir, lock_dir,
        )?;
        info!(pid = child.id(), x11 = x11.as_str(), "xwayland-satellite started");
        Ok(Self {
            policy: RestartPolicy::new(config.effective_max_restarts()),
            initial_display: number,
            state: State::Running { child, display: x11.clone(), started_at: Instant::now() },
            pending: Some(Event::Started(x11)),
            config,
            socket_name,
            arg_override,
        })
    }

    fn spawn(
        config: &XWaylandConfig,
        socket_name: &OsStr,
        arg_override: Option<&[OsString]>,
        preferred: Option<u32>,
        socket_dir: &Path,
        lock_dir: &Path,
    ) -> Result<(Child, String, u32), String> {
        let number = config.display.or_else(|| {
            preferred
                .filter(|&n| !display_in_use(socket_dir, lock_dir, n))
                .or_else(|| find_free_display_in(socket_dir, lock_dir))
        }).ok_or("no free X display number")?;
        let display = format!(":{number}");
        let args = match arg_override {
            Some(args) => args.to_vec(),
            None => vec![OsString::from(&display)],
        };
        let child = build_command(&config.binary, &args, socket_name)
            .spawn()
            .map_err(|err| launch_error(&config.binary, &err))?;
        Ok((child, display, number))
    }

    /// `Some(":N")` only while a child is running.
    pub fn display_name(&self) -> Option<&str> {
        match &self.state {
            State::Running { display, .. } => Some(display),
            _ => None,
        }
    }

    /// Pid of the running child, if any.
    #[cfg(test)]
    pub fn pid(&self) -> Option<u32> {
        match &self.state {
            State::Running { child, .. } => Some(child.id()),
            _ => None,
        }
    }

    /// Advances the state machine without ever blocking.
    pub fn poll(&mut self, now: Instant) -> Option<Event> {
        self.poll_in(now, Path::new(X11_SOCKET_DIR), Path::new(X11_LOCK_DIR))
    }

    fn poll_in(&mut self, now: Instant, socket_dir: &Path, lock_dir: &Path) -> Option<Event> {
        if let Some(event) = self.pending.take() {
            return Some(event);
        }
        match &mut self.state {
            State::Stopped => None,
            State::Running { child, started_at, .. } => {
                let code = match child.try_wait() {
                    Ok(None) => return None,
                    Ok(Some(status)) => status.code(),
                    Err(err) => {
                        warn!(%err, "cannot poll xwayland-satellite; discarding it");
                        let _ = child.kill();
                        let _ = child.wait();
                        None
                    }
                };
                let ran_for = now.saturating_duration_since(*started_at);
                info!(?code, ?ran_for, "xwayland-satellite exited");
                Some(self.schedule_restart(now, ran_for, code))
            }
            State::Waiting { restart_at } => {
                if now < *restart_at {
                    return None;
                }
                match Self::spawn(
                    &self.config, &self.socket_name, self.arg_override.as_deref(),
                    Some(self.initial_display), socket_dir, lock_dir,
                ) {
                    Ok((child, x11, _)) => {
                        info!(pid = child.id(), x11 = x11.as_str(), "xwayland-satellite restarted");
                        self.state = State::Running {
                            child,
                            display: x11.clone(),
                            started_at: now,
                        };
                        Some(Event::Started(x11))
                    }
                    Err(err) => {
                        warn!(%err, "cannot restart xwayland-satellite");
                        Some(self.schedule_restart(now, Duration::ZERO, None))
                    }
                }
            }
        }
    }

    fn schedule_restart(&mut self, now: Instant, ran_for: Duration, code: Option<i32>) -> Event {
        match self.policy.on_exit(ran_for) {
            Some(delay) => {
                self.state = State::Waiting { restart_at: now + delay };
                Event::Exited { code, will_restart: true }
            }
            None => {
                warn!(attempts = self.policy.attempts(), "xwayland-satellite restart budget spent");
                self.state = State::Stopped;
                self.pending = Some(Event::GaveUp);
                Event::Exited { code, will_restart: false }
            }
        }
    }

    /// Kills and reaps the child. Idempotent.
    pub fn shutdown(&mut self) {
        self.pending = None;
        if let State::Running { mut child, .. } = std::mem::replace(&mut self.state, State::Stopped) {
            let _ = child.kill();
            let _ = child.wait();
        }
    }
}

impl Drop for XWaylandSupervisor {
    fn drop(&mut self) {
        self.shutdown();
    }
}

#[cfg(test)]
#[path = "xwayland_restart_tests.rs"]
mod restart_tests;

#[cfg(test)]
mod tests {
    use super::*;
    use std::{
        path::PathBuf,
        sync::atomic::{AtomicU32, Ordering},
        thread,
    };

    fn env_of(command: &Command, key: &str) -> Option<Option<String>> {
        command
            .get_envs()
            .find(|(name, _)| *name == key)
            .map(|(_, value)| value.map(|v| v.to_string_lossy().into_owned()))
    }

    fn temp_dir(tag: &str) -> PathBuf {
        static NEXT: AtomicU32 = AtomicU32::new(0);
        let dir = std::env::temp_dir().join(format!(
            "marshmallow-xwayland-{tag}-{}-{}",
            std::process::id(),
            NEXT.fetch_add(1, Ordering::Relaxed)
        ));
        fs::create_dir_all(&dir).expect("create temp dir");
        dir
    }

    #[test]
    fn display_names_are_strict() {
        for ok in [":0", ":1", ":12", ":65535", ":007"] {
            assert!(is_valid_display_name(ok), "{ok}");
        }
        for bad in [
            "", ":", "1", "12", ":-1", ":+1", ":65536", ":99999999999999999999", "host:1",
            ":1.0", ":1\n", " :1", ":1 ", ":1\0", ":a", "::1", ":１",
        ] {
            assert!(!is_valid_display_name(bad), "{bad:?}");
        }
    }

    #[test]
    fn display_lines_are_parsed() {
        assert_eq!(parse_display_line(":12"), Some(":12".into()));
        assert_eq!(parse_display_line("DISPLAY=:12"), Some(":12".into()));
        assert_eq!(parse_display_line("DISPLAY=\":12\"\n"), Some(":12".into()));
        assert_eq!(parse_display_line("Connected to Xwayland on :12"), Some(":12".into()));
        assert_eq!(parse_display_line("listening on :3."), Some(":3".into()));
        assert_eq!(parse_display_line("listening on :1 and :2"), Some(":1".into()));
        assert_eq!(parse_display_line("no display here"), None);
        assert_eq!(parse_display_line("host:12"), None);
        assert_eq!(parse_display_line("on :70000"), None);
        assert_eq!(parse_display_line(""), None);
    }

    #[test]
    fn config_defaults_are_opt_in() {
        let config = XWaylandConfig::default();
        assert!(!config.enabled);
        assert_eq!(config.binary, "xwayland-satellite");
        assert_eq!(config.display, None);
        assert_eq!(config.max_restarts, 5);
        assert_eq!(config.validate(), Ok(()));
    }

    #[test]
    fn config_validation_rejects_bad_values() {
        let base = XWaylandConfig::default();
        for binary in ["", "   ", "\t\n", "bad\0name"] {
            let config = XWaylandConfig { binary: binary.into(), ..base.clone() };
            assert!(config.validate().is_err(), "{binary:?}");
        }
        let config = XWaylandConfig { display: Some(65536), ..base.clone() };
        assert!(config.validate().is_err());
        let config = XWaylandConfig { display: Some(65535), ..base.clone() };
        assert_eq!(config.validate(), Ok(()));
        let config = XWaylandConfig { display: Some(0), ..base.clone() };
        assert_eq!(config.validate(), Ok(()));
    }

    #[test]
    fn max_restarts_is_clamped() {
        let config = XWaylandConfig { max_restarts: 1000, ..XWaylandConfig::default() };
        assert_eq!(config.effective_max_restarts(), 20);
        assert_eq!(RestartPolicy::new(1000).max_restarts, 20);
        assert_eq!(XWaylandConfig::default().effective_max_restarts(), 5);
    }

    #[test]
    fn backoff_doubles_and_caps() {
        let secs: Vec<u64> = (0..8).map(|n| RestartPolicy::backoff_for(n).as_secs()).collect();
        assert_eq!(secs, [1, 2, 4, 8, 16, 16, 16, 16]);
        assert_eq!(RestartPolicy::backoff_for(u32::MAX), MAX_BACKOFF);
    }

    #[test]
    fn policy_runs_out_of_attempts() {
        let mut policy = RestartPolicy::new(3);
        let quick = Duration::from_millis(10);
        assert_eq!(policy.on_exit(quick), Some(Duration::from_secs(1)));
        assert_eq!(policy.on_exit(quick), Some(Duration::from_secs(2)));
        assert_eq!(policy.on_exit(quick), Some(Duration::from_secs(4)));
        assert_eq!(policy.on_exit(quick), None);
        assert_eq!(policy.on_exit(quick), None);
        assert_eq!(policy.attempts(), 3);
    }

    #[test]
    fn zero_max_restarts_never_restarts() {
        assert_eq!(RestartPolicy::new(0).on_exit(Duration::ZERO), None);
    }

    #[test]
    fn stable_run_resets_the_budget() {
        let mut policy = RestartPolicy::new(2);
        let quick = Duration::ZERO;
        assert_eq!(policy.on_exit(quick), Some(Duration::from_secs(1)));
        assert_eq!(policy.on_exit(quick), Some(Duration::from_secs(2)));
        assert_eq!(policy.on_exit(quick), None);
        // Just under the threshold does not reset.
        assert_eq!(policy.on_exit(STABLE_DURATION - Duration::from_nanos(1)), None);
        // Exactly the threshold does.
        assert_eq!(policy.on_exit(STABLE_DURATION), Some(Duration::from_secs(1)));
        assert_eq!(policy.attempts(), 1);
    }

    #[test]
    fn child_display_is_set_or_removed() {
        let mut command = Command::new("true");
        configure_child_display(&mut command, Some(":5"));
        assert_eq!(env_of(&command, "DISPLAY"), Some(Some(":5".into())));

        for bad in [None, Some("host:5"), Some(":5\n"), Some("")] {
            let mut command = Command::new("true");
            command.env("DISPLAY", "leaked");
            configure_child_display(&mut command, bad);
            assert_eq!(env_of(&command, "DISPLAY"), Some(None), "{bad:?}");
        }
    }

    #[test]
    fn satellite_command_environment_is_scrubbed() {
        let command = build_command("sat", &[":4".into()], OsStr::new("wayland-9"));
        assert_eq!(env_of(&command, "WAYLAND_DISPLAY"), Some(Some("wayland-9".into())));
        assert_eq!(env_of(&command, "XDG_SESSION_TYPE"), Some(Some("wayland".into())));
        for key in ["DISPLAY", "WAYLAND_SOCKET", "XDG_ACTIVATION_TOKEN"] {
            assert_eq!(env_of(&command, key), Some(None), "{key}");
        }
        let args: Vec<_> = command.get_args().collect();
        assert_eq!(args, [OsStr::new(":4")]);
    }

    #[test]
    fn free_display_skips_sockets_and_locks() {
        let sockets = temp_dir("sockets");
        let locks = temp_dir("locks");
        assert_eq!(find_free_display_in(&sockets, &locks), Some(1));

        fs::write(sockets.join("X1"), b"").expect("socket stand-in");
        assert_eq!(find_free_display_in(&sockets, &locks), Some(2));

        fs::write(locks.join(".X2-lock"), b"").expect("lock stand-in");
        fs::write(locks.join(".X4-lock"), b"").expect("lock stand-in");
        assert_eq!(find_free_display_in(&sockets, &locks), Some(3));

        fs::write(sockets.join("X3"), b"").expect("socket stand-in");
        assert_eq!(find_free_display_in(&sockets, &locks), Some(5));

        // Nothing was deleted or created along the way.
        assert!(sockets.join("X1").exists() && locks.join(".X2-lock").exists());
        let _ = fs::remove_dir_all(&sockets);
        let _ = fs::remove_dir_all(&locks);
    }

    #[test]
    fn disabled_or_invalid_config_does_not_start() {
        let err = XWaylandSupervisor::start(XWaylandConfig::default(), "wayland-9".into());
        assert!(err.is_err());
        let config = XWaylandConfig { enabled: true, binary: " ".into(), ..Default::default() };
        assert!(XWaylandSupervisor::start(config, "wayland-9".into()).is_err());
    }

    #[test]
    fn missing_binary_fails_start() {
        let config = XWaylandConfig {
            enabled: true,
            binary: "/nonexistent/marshmallow-xwayland-satellite".into(),
            display: Some(9),
            max_restarts: 1,
        };
        let err = XWaylandSupervisor::start(config, "wayland-9".into()).err().unwrap_or_default();
        assert!(err.contains("not found"), "{err}");
        assert!(err.contains("X11-only apps will not open"), "{err}");
        assert!(err.contains("xwayland-satellite package"), "{err}");
    }

    #[test]
    fn launch_error_explains_missing_binary_only() {
        let missing = std::io::Error::from(std::io::ErrorKind::NotFound);
        assert!(launch_error("xwayland-satellite", &missing).contains("X11-only apps will not open"));
        let denied = std::io::Error::from(std::io::ErrorKind::PermissionDenied);
        let text = launch_error("xwayland-satellite", &denied);
        assert!(text.starts_with("cannot launch xwayland-satellite: "), "{text}");
        assert!(!text.contains("X11-only"), "{text}");
    }

    fn sh_supervisor(script: &str, max_restarts: u32) -> XWaylandSupervisor {
        let config = XWaylandConfig {
            enabled: true,
            binary: "/bin/sh".into(),
            display: Some(7),
            max_restarts,
        };
        XWaylandSupervisor::start_inner(
            config,
            "wayland-test".into(),
            Some(vec!["-c".into(), script.into()]),
        )
        .expect("start /bin/sh")
    }

    /// Polls with a fixed `now` until an event arrives (or 5s pass).
    fn next_event(sup: &mut XWaylandSupervisor, now: Instant) -> Event {
        let deadline = Instant::now() + Duration::from_secs(5);
        loop {
            if let Some(event) = sup.poll(now) {
                return event;
            }
            assert!(Instant::now() < deadline, "no event within 5s");
            thread::sleep(Duration::from_millis(10));
        }
    }

    #[test]
    fn crashing_child_is_restarted_with_backoff_then_abandoned() {
        let began = Instant::now();
        let mut sup = sh_supervisor("exit 1", 2);
        assert_eq!(sup.poll(began), Some(Event::Started(":7".into())));

        // Exit #1 -> restart after 1s.
        let t0 = began;
        assert_eq!(
            next_event(&mut sup, t0),
            Event::Exited { code: Some(1), will_restart: true }
        );
        assert_eq!(sup.display_name(), None);
        assert_eq!(sup.poll(t0 + Duration::from_millis(999)), None, "backoff not elapsed");
        assert_eq!(sup.poll(t0 + Duration::from_secs(1)), Some(Event::Started(":7".into())));
        assert_eq!(sup.display_name(), Some(":7"));

        // Exit #2 -> restart after 2s.
        let t1 = t0 + Duration::from_secs(1);
        assert_eq!(
            next_event(&mut sup, t1),
            Event::Exited { code: Some(1), will_restart: true }
        );
        assert_eq!(sup.poll(t1 + Duration::from_millis(1999)), None);
        let t2 = t1 + Duration::from_secs(2);
        assert_eq!(sup.poll(t2), Some(Event::Started(":7".into())));

        // Exit #3 -> budget (2) spent.
        assert_eq!(
            next_event(&mut sup, t2),
            Event::Exited { code: Some(1), will_restart: false }
        );
        assert_eq!(sup.poll(t2), Some(Event::GaveUp));
        assert_eq!(sup.poll(t2 + Duration::from_secs(100)), None);
        assert_eq!(sup.display_name(), None);
    }

    #[test]
    fn poll_does_not_block_on_a_running_child() {
        let mut sup = sh_supervisor("sleep 5", 1);
        let began = Instant::now();
        assert_eq!(sup.poll(began), Some(Event::Started(":7".into())));
        let wall = Instant::now();
        for _ in 0..50 {
            assert_eq!(sup.poll(began), None);
        }
        assert!(wall.elapsed() < Duration::from_secs(2), "poll blocked");
        assert_eq!(sup.display_name(), Some(":7"));
        sup.shutdown();
        assert_eq!(sup.display_name(), None);
        assert_eq!(sup.poll(began), None);
        sup.shutdown(); // idempotent
    }

    #[test]
    fn drop_kills_and_reaps_the_child() {
        let sup = sh_supervisor("sleep 5", 1);
        let pid = sup.pid().expect("running child");
        let proc_dir = PathBuf::from(format!("/proc/{pid}"));
        assert!(proc_dir.exists());
        let wall = Instant::now();
        drop(sup);
        assert!(wall.elapsed() < Duration::from_secs(2), "drop waited for sleep");
        // Reaped: no zombie entry is left behind.
        assert!(!proc_dir.exists(), "child {pid} outlived the supervisor");
    }

    #[test]
    fn stable_child_resets_restart_budget() {
        let began = Instant::now();
        // max_restarts = 1: a second quick crash would give up, but a long
        // run in between must restore the budget.
        let mut sup = sh_supervisor("exit 3", 1);
        assert_eq!(sup.poll(began), Some(Event::Started(":7".into())));
        assert_eq!(
            next_event(&mut sup, began),
            Event::Exited { code: Some(3), will_restart: true }
        );
        let t1 = began + Duration::from_secs(1);
        assert_eq!(sup.poll(t1), Some(Event::Started(":7".into())));
        // Pretend the child ran for 31s before this poll observed its exit.
        let t2 = t1 + Duration::from_secs(31);
        assert_eq!(
            next_event(&mut sup, t2),
            Event::Exited { code: Some(3), will_restart: true }
        );
    }
}
