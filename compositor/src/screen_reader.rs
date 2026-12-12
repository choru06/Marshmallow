// SPDX-License-Identifier: GPL-3.0-or-later
//! The screen reader the compositor starts and stops (`toggle-screen-reader`).
//!
//! Under the default `keyboard_monitor = "launched"` policy, only this process
//! (and processes it starts) may use the keyboard monitor, so the compositor
//! must know its process id from the moment it exists until it is reaped.

use std::{
    io,
    process::{Child, Command},
    sync::{
        atomic::{AtomicBool, Ordering},
        Arc, Mutex,
    },
    thread,
    time::{Duration, Instant},
};

use tracing::{info, warn};

use crate::a11y_keyboard::Shared;

const POLL: Duration = Duration::from_millis(250);
/// Time between a polite stop request and a forced kill.
const STOP_GRACE: Duration = Duration::from_secs(3);

#[derive(Debug)]
struct Running {
    pid: u32,
    child: Arc<Mutex<Child>>,
    exited: Arc<AtomicBool>,
    stop_requested: Arc<Mutex<Option<Instant>>>,
}

#[derive(Debug, Default)]
pub struct ScreenReader {
    running: Option<Running>,
}

impl ScreenReader {
    pub fn is_running(&self) -> bool {
        self.running.as_ref().is_some_and(|running| !running.exited.load(Ordering::Acquire))
    }

    /// Starts `command` and trusts its process until it is reaped.
    pub fn start(&mut self, mut command: Command, shared: &Arc<Shared>) -> io::Result<u32> {
        if self.is_running() {
            return Err(io::Error::new(io::ErrorKind::AlreadyExists, "screen reader already running"));
        }
        let child = command.spawn()?;
        let pid = child.id();
        // Registered before the reader can reach the bus: it is still starting.
        shared.add_launched(pid);
        let child = Arc::new(Mutex::new(child));
        let exited = Arc::new(AtomicBool::new(false));
        let stop_requested = Arc::new(Mutex::new(None));
        let watcher = {
            let (child, exited, stop_requested, shared) =
                (child.clone(), exited.clone(), stop_requested.clone(), shared.clone());
            move || watch(pid, &child, &exited, &stop_requested, &shared)
        };
        if let Err(err) = thread::Builder::new().name("screen-reader".into()).spawn(watcher) {
            // Never leave an untracked, trusted process behind.
            if let Ok(mut child) = child.lock() {
                let _ = child.kill();
                let _ = child.wait();
            }
            shared.remove_launched(pid);
            return Err(err);
        }
        info!(pid, "screen reader started");
        self.running = Some(Running { pid, child, exited, stop_requested });
        Ok(pid)
    }

    /// Asks the screen reader to exit and revokes its trust at once; the
    /// watcher kills it if it is still running after a grace period.
    pub fn stop(&mut self, shared: &Shared) {
        let Some(running) = self.running.take() else { return };
        shared.remove_launched(running.pid);
        if running.exited.load(Ordering::Acquire) {
            return;
        }
        if let Ok(mut requested) = running.stop_requested.lock() {
            requested.get_or_insert_with(Instant::now);
        }
        if let Ok(mut child) = running.child.lock() {
            // Not reaped yet (the watcher reaps under this lock), so the pid
            // still names our child and cannot have been reused.
            if matches!(child.try_wait(), Ok(None)) {
                if terminate(running.pid).is_err() {
                    let _ = child.kill();
                }
            }
        }
        info!(pid = running.pid, "screen reader stopped");
    }
}

/// Whether to offer `org.freedesktop.a11y.Manager`. On a native session the
/// compositor owns the keyboard, so it is on; nested and headless runs leave
/// the host desktop's service alone. `MARSHMALLOW_A11Y_BUS=1` or `0` overrides.
pub fn bus_wanted(native_session: bool, override_value: Option<&str>) -> bool {
    match override_value {
        Some("1") => true,
        Some("0") => false,
        _ => native_session,
    }
}

impl crate::state::State {
    pub fn toggle_screen_reader(&mut self) {
        if self.screen_reader.is_running() {
            self.screen_reader.stop(&self.a11y);
        } else {
            self.start_screen_reader();
        }
    }

    pub fn start_screen_reader(&mut self) {
        if self.a11y_bus.is_none() {
            info!("screen reader starting without the keyboard monitor; its key commands will not work");
        }
        let Some(command) = crate::spawn::command_with_env(
            &self.config.accessibility.screen_reader,
            &self.socket_name,
            self.xwayland_display(),
            Some(&self.config.cursor),
        ) else {
            return;
        };
        if let Err(err) = self.screen_reader.start(command, &self.a11y) {
            warn!(%err, "cannot start the screen reader");
        }
    }
}

fn terminate(pid: u32) -> io::Result<()> {
    let pid = i32::try_from(pid)
        .ok()
        .and_then(rustix::process::Pid::from_raw)
        .ok_or_else(|| io::Error::new(io::ErrorKind::InvalidInput, "invalid pid"))?;
    rustix::process::kill_process(pid, rustix::process::Signal::TERM).map_err(io::Error::from)
}

fn watch(
    pid: u32,
    child: &Mutex<Child>,
    exited: &AtomicBool,
    stop_requested: &Mutex<Option<Instant>>,
    shared: &Shared,
) {
    loop {
        let overdue = stop_requested
            .lock()
            .ok()
            .and_then(|requested| *requested)
            .is_some_and(|since| since.elapsed() >= STOP_GRACE);
        let status = match child.lock() {
            Ok(mut child) => {
                if overdue {
                    let _ = child.kill();
                }
                child.try_wait()
            }
            Err(_) => break,
        };
        match status {
            Ok(Some(status)) => {
                info!(pid, %status, "screen reader exited");
                break;
            }
            Ok(None) => thread::sleep(POLL),
            Err(err) => {
                warn!(pid, %err, "cannot wait for screen reader");
                break;
            }
        }
    }
    shared.remove_launched(pid);
    exited.store(true, Ordering::Release);
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::a11y_keyboard::TrustMode;

    fn wait_until(mut done: impl FnMut() -> bool) -> bool {
        let deadline = Instant::now() + Duration::from_secs(10);
        while Instant::now() < deadline {
            if done() {
                return true;
            }
            thread::sleep(Duration::from_millis(20));
        }
        false
    }

    #[test]
    fn keyboard_monitor_service_runs_on_native_sessions_unless_overridden() {
        assert!(bus_wanted(true, None));
        assert!(!bus_wanted(false, None));
        assert!(bus_wanted(false, Some("1")));
        assert!(!bus_wanted(true, Some("0")));
        assert!(bus_wanted(true, Some("yes")), "unknown values keep the default");
    }

    #[test]
    fn started_reader_is_trusted_until_it_exits() {
        let shared = Shared::new(TrustMode::Launched);
        let mut reader = ScreenReader::default();
        let mut command = Command::new("sleep");
        command.arg("0.2");
        let pid = reader.start(command, &shared).unwrap();
        assert!(shared.is_launched(pid));
        assert!(reader.is_running());
        assert!(wait_until(|| !reader.is_running()));
        assert!(!shared.is_launched(pid), "an exited reader's pid must not stay trusted");
    }

    #[test]
    fn stop_revokes_trust_immediately_and_ends_the_process() {
        let shared = Shared::new(TrustMode::Launched);
        let mut reader = ScreenReader::default();
        let mut command = Command::new("sleep");
        command.arg("30");
        let pid = reader.start(command, &shared).unwrap();
        let exited = reader.running.as_ref().unwrap().exited.clone();
        let mut again = Command::new("sleep");
        again.arg("30");
        assert!(reader.start(again, &shared).is_err(), "only one reader at a time");
        reader.stop(&shared);
        assert!(!shared.is_launched(pid));
        assert!(!reader.is_running());
        assert!(wait_until(|| exited.load(Ordering::Acquire)), "SIGTERM ends the process");
    }
}
