// SPDX-License-Identifier: GPL-3.0-or-later
//! Starting child processes (keybindings, autostart, `--spawn`).

use std::{
    ffi::OsStr,
    io,
    process::{Child, Command, Stdio},
    sync::mpsc,
    thread,
};

use tracing::{info, warn};

/// Builds the command for `argv` with this compositor's Wayland socket and
/// optional XWayland `DISPLAY`.
///
/// When `xwayland_display` is `None`, `DISPLAY` is removed so X11-capable
/// toolkits do not open windows on the host's X server.
#[cfg(test)]
pub fn command_with_display(
    argv: &[String],
    socket_name: &OsStr,
    xwayland_display: Option<&str>,
) -> Option<Command> {
    command_with_env(argv, socket_name, xwayland_display, None)
}

/// Builds the command with compositor Wayland socket, optional XWayland
/// `DISPLAY`, and optional `[cursor]` theme/size environment variables.
pub fn command_with_env(
    argv: &[String],
    socket_name: &OsStr,
    xwayland_display: Option<&str>,
    cursor: Option<&crate::cursor_config::CursorConfig>,
) -> Option<Command> {
    let (program, args) = argv.split_first()?;
    let mut command = Command::new(program);
    command
        .args(args)
        .env("WAYLAND_DISPLAY", socket_name)
        .env("XDG_SESSION_TYPE", "wayland")
        // libwayland prefers WAYLAND_SOCKET (an inherited connected fd) over
        // WAYLAND_DISPLAY. Never let host-provided fds redirect child clients.
        .env_remove("WAYLAND_SOCKET")
        // Activation credentials belong to the launching display/session.
        // This launch path has not issued a token for the nested client.
        .env_remove("XDG_ACTIVATION_TOKEN")
        .env_remove("DESKTOP_STARTUP_ID")
        .stdin(Stdio::null());
    if let Some(cursor) = cursor {
        cursor.apply_env(&mut command);
    }
    crate::xwayland::configure_child_display(&mut command, xwayland_display);
    Some(command)
}

/// Builds the command for `argv` with this compositor's Wayland socket and no X11 display.
#[cfg(test)]
pub fn command(argv: &[String], socket_name: &OsStr) -> Option<Command> {
    command_with_display(argv, socket_name, None)
}

// The worker owns the command before any child exists. If creating the
// worker fails (e.g. the process/thread limit is reached), no untracked child
// can be launched. Keep the launch acknowledgement synchronous to preserve
// autostart ordering; waiting for the child to exit stays off the event loop.
type ReaperJob = Box<dyn FnOnce() + Send + 'static>;

fn spawn_reaped(
    launch: impl FnOnce() -> io::Result<Child> + Send + 'static,
    start_worker: impl FnOnce(ReaperJob) -> io::Result<()>,
) -> io::Result<u32> {
    let (sender, receiver) = mpsc::sync_channel(1);
    start_worker(Box::new(move || match launch() {
        Ok(mut child) => {
            let pid = child.id();
            // Arguments may contain credentials or private file names.
            info!(pid, "spawned");
            let _ = sender.send(Ok(pid));
            // A dropped acknowledgement receiver must not skip reaping.
            match child.wait() {
                Ok(status) if !status.success() => info!(pid, %status, "child exited"),
                Ok(_) => {}
                Err(err) => warn!(pid, %err, "cannot wait for child"),
            }
        }
        Err(err) => { let _ = sender.send(Err(err)); }
    }))?;
    receiver.recv().map_err(|_| io::Error::new(
        io::ErrorKind::BrokenPipe, "child worker stopped before launch acknowledgement"
    ))?
}

/// Spawns `argv` with an owner already available to wait for it.
pub fn spawn(argv: &[String], socket_name: &OsStr) {
    spawn_with_display(argv, socket_name, None);
}

/// Spawns `argv` with optional XWayland `DISPLAY`.
pub fn spawn_with_display(argv: &[String], socket_name: &OsStr, xwayland_display: Option<&str>) {
    spawn_with_env(argv, socket_name, xwayland_display, None);
}

/// Spawns `argv` with optional XWayland `DISPLAY` and `[cursor]` environment.
pub fn spawn_with_env(
    argv: &[String],
    socket_name: &OsStr,
    xwayland_display: Option<&str>,
    cursor: Option<&crate::cursor_config::CursorConfig>,
) {
    let Some(mut command) = command_with_env(argv, socket_name, xwayland_display, cursor) else {
        return;
    };
    if let Err(err) = spawn_reaped(move || command.spawn(), |job| {
        thread::Builder::new().name("reaper".into()).spawn(job).map(|_| ())
    }) {
        warn!(%err, "cannot launch child");
    }
}

/// `--spawn` strings are run through `sh -c` for convenience.
pub fn shell_argv(command: &str) -> Vec<String> {
    vec!["/bin/sh".into(), "-c".into(), command.into()]
}

#[cfg(test)]
mod tests {
    use super::*;

    fn env_of(command: &Command, key: &str) -> Option<Option<String>> {
        command
            .get_envs()
            .find(|(name, _)| *name == key)
            .map(|(_, value)| value.map(|v| v.to_string_lossy().into_owned()))
    }

    #[test]
    fn empty_argv_gives_no_command() {
        assert!(command(&[], OsStr::new("wayland-9")).is_none());
    }

    #[test]
    fn child_gets_our_wayland_display() {
        let command = command(&["true".into()], OsStr::new("wayland-9"));
        assert_eq!(
            command.and_then(|c| env_of(&c, "WAYLAND_DISPLAY")),
            Some(Some("wayland-9".into()))
        );
    }

    #[test]
    fn child_does_not_inherit_x11_display() {
        let command = command(&["true".into()], OsStr::new("wayland-9"));
        assert_eq!(command.and_then(|c| env_of(&c, "DISPLAY")), Some(None));
    }

    #[test]
    fn child_does_not_inherit_wayland_socket_override() {
        let command = command(&["true".into()], OsStr::new("wayland-9"));
        assert_eq!(command.and_then(|c| env_of(&c, "WAYLAND_SOCKET")), Some(None));
    }

    #[test]
    fn child_does_not_inherit_host_activation_credentials() {
        let command = command(&["true".into()], OsStr::new("wayland-9")).unwrap();
        assert_eq!(env_of(&command, "XDG_ACTIVATION_TOKEN"), Some(None));
        assert_eq!(env_of(&command, "DESKTOP_STARTUP_ID"), Some(None));
    }

    #[test]
    fn failed_worker_creation_does_not_start_a_child() {
        use std::sync::{Arc, atomic::{AtomicBool, Ordering}};
        let launched = Arc::new(AtomicBool::new(false));
        let observed = launched.clone();
        let result = spawn_reaped(move || {
            observed.store(true, Ordering::Relaxed);
            Command::new("/bin/true").spawn()
        }, |_| Err(io::Error::new(
            io::ErrorKind::WouldBlock, "injected worker limit"
        )));
        assert_eq!(result.unwrap_err().kind(), io::ErrorKind::WouldBlock);
        assert!(!launched.load(Ordering::Relaxed));
    }

    #[test]
    fn worker_reports_spawn_failure_and_reaps_successful_child() {
        let mut worker = None;
        let result = spawn_reaped(|| Command::new("/bin/true").spawn(), |job| {
            worker = Some(thread::Builder::new().spawn(job)?);
            Ok(())
        });
        assert!(result.unwrap() > 0);
        worker.unwrap().join().unwrap();

        let mut worker = None;
        let result = spawn_reaped(|| Command::new("").spawn(), |job| {
            worker = Some(thread::Builder::new().spawn(job)?);
            Ok(())
        });
        assert!(result.is_err());
        worker.unwrap().join().unwrap();
    }

    #[test]
    fn shell_argv_wraps_in_sh() {
        assert_eq!(shell_argv("echo hi")[2], "echo hi");
    }
}
