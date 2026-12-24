// SPDX-License-Identifier: GPL-3.0-or-later
//! The normal exit shortcut only offers a managed logout. The shell owns
//! the confirmation and the supervisor owns the action; there is no fallback.

use std::{
    env,
    ffi::OsStr,
    os::unix::fs::{FileTypeExt, MetadataExt},
    path::Path,
    process::Stdio,
    thread,
    time::Duration,
};

use crate::{config::{Action, Config}, state::State};
use rustix::time::{clock_gettime, ClockId};
use smithay::wayland::keyboard_shortcuts_inhibit::KeyboardShortcutsInhibitorSeat;

// Keep the shell's 15-second cancel deadline even across suspend. A fresh
// press may open the offer again after dismissal; repeats never confirm.
const LIMIT: Duration = Duration::from_secs(15);
const RETRY: Duration = Duration::from_millis(500);
const IPC_TIMEOUT: Duration = Duration::from_secs(2);

fn now() -> Duration {
    let boot = clock_gettime(ClockId::Boottime);
    Duration::new(boot.tv_sec as u64, boot.tv_nsec as u32)
}

fn session_tag<'a>(runtime: &Path, endpoint: &'a Path) -> Option<&'a str> {
    let dir = endpoint.parent()?;
    let tag = dir.file_name()?.to_str()?;
    let suffix = tag.strip_prefix("mm-session-")?;
    (runtime.is_absolute() && dir.parent() == Some(runtime)
        && endpoint.file_name()? == "control" && !suffix.is_empty()
        && suffix.bytes().all(|c| c.is_ascii_alphanumeric() || matches!(c, b'-' | b'_'))).then_some(tag)
}

// Profiles generated before the login wrapper exported a shell directory
// already name the exact shell in their app-menu binding. Never invoke an
// arbitrary command from the config or fall back to an unscoped qs target.
fn generated_shell(argv: &[String]) -> Option<&str> {
    let [program, ipc, flag, path, call, target, method] = argv else { return None };
    (program == "qs" && ipc == "ipc" && flag == "--path" && call == "call"
        && target == "marshmallow" && method == "toggleApps"
        && Path::new(path).is_absolute() && Path::new(path).file_name()? == "shell.qml")
        .then_some(path.as_str())
}

struct Target {
    shell: String,
    display: String,
    tag: String,
}

impl Target {
    fn for_session(socket: &OsStr, config: &Config) -> Option<Self> {
        if env::var_os("MARSHMALLOW_STANDALONE").as_deref() != Some(OsStr::new("1"))
            || env::var_os("MARSHMALLOW_COMPOSITOR").as_deref() != Some(OsStr::new("marshmallow")) {
            return None;
        }
        let runtime = env::var_os("XDG_RUNTIME_DIR")?;
        let control = env::var_os("MARSHMALLOW_SESSION_CONTROL")?;
        let endpoint = Path::new(&control);
        let tag = session_tag(Path::new(&runtime), endpoint)?;
        let dir = endpoint.parent()?.symlink_metadata().ok()?;
        let file = endpoint.symlink_metadata().ok()?;
        let uid = rustix::process::getuid().as_raw();
        if !dir.is_dir() || dir.mode() & 0o077 != 0 || dir.uid() != uid
            || !file.file_type().is_socket() || file.uid() != uid {
            return None;
        }
        let display = socket.to_str()?;
        crate::ipc::socket_path_for(Path::new(&runtime), display).ok()?;
        if display.starts_with('-') { return None; }
        let shell = if let Some(root) = env::var_os("MARSHMALLOW_SHELL_DIR") {
            Path::new(&root).join("shell.qml")
        } else {
            config.bindings.iter().find_map(|binding| match &binding.action {
                Action::Spawn(args) => generated_shell(args),
                _ => None,
            })?.into()
        };
        if !shell.is_absolute() || !shell.is_file() { return None; }
        Some(Self { shell: shell.into_os_string().into_string().ok()?, display: display.into(), tag: tag.into() })
    }
}

struct Offer {
    target: Target,
    started: Duration,
}

impl Offer {
    fn serial(&self) -> String { self.started.as_micros().to_string() }

    fn argv(&self, cancel: bool) -> Vec<String> {
        vec!["qs".into(), "ipc".into(), "--path".into(), self.target.shell.clone(),
            "call".into(), "marshmallow".into(),
            if cancel { "cancelLogout" } else { "requestLogout" }.into(),
            self.target.display.clone(), self.target.tag.clone(), self.serial()]
    }

    fn notify(&self, cancel: bool) {
        let Some(mut cmd) = crate::spawn::command_with_env(
            &self.argv(cancel), OsStr::new(&self.target.display), None, None,
        ) else { return };
        cmd.stdout(Stdio::null()).stderr(Stdio::null());
        // Neither a wedged shell nor its IPC client may stall input. Retire
        // only our short-lived IPC child; a missing reply is never consent.
        let deadline = now() + IPC_TIMEOUT;
        let _ = thread::Builder::new().name("logout-offer".into()).spawn(move || {
            if now() >= deadline { return; }
            let Ok(mut child) = cmd.spawn() else { return };
            while now() < deadline {
                match child.try_wait() {
                    Ok(Some(_)) => return,
                    Ok(None) => thread::sleep(Duration::from_millis(20)),
                    Err(_) => break,
                }
            }
            let _ = child.kill();
            let _ = child.wait();
        });
    }
}

#[derive(Default)]
pub(crate) struct QuitOffer {
    active: Option<Offer>,
    last_sent: Option<Duration>,
}

impl QuitOffer {
    pub(crate) fn pending(&self) -> bool { self.active.is_some() }

    fn begin(&mut self, target: Target, start: Duration) -> bool {
        // QML compares serials numerically to reject late, out-of-order IPC.
        if !(1..=(1u128 << 53) - 1).contains(&start.as_micros())
            || self.last_sent.is_some_and(|last| start.saturating_sub(last) < RETRY) {
            return false;
        }
        self.active = Some(Offer { target, started: start });
        self.last_sent = Some(start);
        true
    }

    fn expired(&self, at: Duration) -> bool {
        self.active.as_ref().is_some_and(|request| at.saturating_sub(request.started) >= LIMIT)
    }
}

impl State {
    pub(crate) fn request_quit(&mut self) {
        if self.lock.is_locked() || self.seat.keyboard_shortcuts_inhibited()
            || self.overview.is_some() || self.switcher.is_some() {
            return;
        }
        let Some(target) = Target::for_session(&self.socket_name, &self.config) else { return };
        if self.quit_offer.begin(target, now()) {
            if let Some(offer) = self.quit_offer.active.as_ref() { offer.notify(false); }
        }
    }

    pub(crate) fn cancel_quit(&mut self) {
        if let Some(offer) = self.quit_offer.active.take() { offer.notify(true); }
    }

    pub(crate) fn expire_quit(&mut self) {
        if self.quit_offer.pending() && self.quit_offer.expired(now()) { self.cancel_quit(); }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn target() -> Target {
        Target {
            display: "wayland-73".into(),
            tag: "mm-session-example".into(),
            shell: "/test/디렉터리 이름/shell.qml".into(),
        }
    }

    #[test]
    fn requests_are_scoped_and_cancellation_is_exactly_once() {
        let mut offer = QuitOffer::default();
        let start = Duration::from_secs(10);
        assert!(offer.begin(target(), start));
        let request = offer.active.as_ref().unwrap().argv(false);
        assert_eq!(request, ["qs", "ipc", "--path", "/test/디렉터리 이름/shell.qml", "call", "marshmallow",
            "requestLogout", "wayland-73", "mm-session-example", "10000000"]);
        assert!(!offer.begin(target(), start + Duration::from_millis(1)));
        let mut cancel = request;
        cancel[6] = "cancelLogout".into();
        assert_eq!(offer.active.take().unwrap().argv(true), cancel);
        assert!(!offer.pending());
        assert!(!offer.begin(target(), start));
        assert!(offer.begin(target(), start + RETRY));
        assert_eq!(offer.active.as_ref().unwrap().serial(), "10500000");
    }

    #[test]
    fn a_deadline_is_only_revocation_and_never_extends_on_repeat() {
        let mut offer = QuitOffer::default();
        let start = Duration::from_secs(10);
        assert!(!offer.expired(start));
        assert!(offer.begin(target(), start));
        assert!(!offer.begin(target(), start + RETRY / 2));
        assert!(!offer.expired(start + LIMIT - Duration::from_micros(1)));
        assert!(offer.expired(start + LIMIT));
        assert!(offer.expired(start + LIMIT * 10));
    }

    #[test]
    fn only_the_latest_offer_may_be_withdrawn_even_when_the_shell_ignored_a_retry() {
        let mut offer = QuitOffer::default();
        let start = Duration::from_secs(10);
        assert!(!offer.begin(target(), Duration::ZERO));
        assert!(offer.begin(target(), start));
        assert!(offer.begin(target(), start + RETRY));
        assert!(!offer.begin(target(), start));
        assert!(!offer.begin(target(), Duration::from_micros(1 << 53)));
        let latest = offer.active.take().unwrap();
        // The matching shell withdraws this or an older outstanding
        // shortcut prompt, but never a newer or manually opened one.
        assert_eq!(latest.argv(true)[9], "10500000");
    }

    #[test]
    fn only_a_private_session_basename_can_cross_to_the_shell() {
        let runtime = Path::new("/run/user/1");
        assert_eq!(session_tag(runtime, Path::new("/run/user/1/mm-session-first/control")), Some("mm-session-first"));
        for bad in ["/run/user/2/mm-session-x/control", "/run/user/1/mm-session-x/other",
            "/run/user/1/mm-session-/control", "/run/user/1/sub/mm-session-x/control",
            "/run/user/1/mm-session-evil name/control", "/run/user/1/mm-session-../control",
            "run/user/1/mm-session-x/control"] {
            assert_eq!(session_tag(runtime, Path::new(bad)), None, "{bad}");
        }
    }

    #[test]
    fn generated_profiles_need_their_own_exact_shell_path() {
        let argv = |file: &str| ["qs", "ipc", "--path", file, "call", "marshmallow", "toggleApps"].map(str::to_string);
        let valid = argv("/test/shell.qml");
        assert_eq!(generated_shell(&valid), Some("/test/shell.qml"));
        for bad in ["shell.qml", "/path/not-shell.qml", "/path/shell.qml/../wrong"] {
            assert_eq!(generated_shell(&argv(bad)), None);
        }
        assert_eq!(generated_shell(&valid[..6]), None);
        let mut foreign = valid;
        foreign[5] = "foreign".into();
        assert_eq!(generated_shell(&foreign), None);
    }
}
