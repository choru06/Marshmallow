// SPDX-License-Identifier: GPL-3.0-or-later
//! Starting child processes (keybindings, autostart, `--spawn`).

use std::{
    ffi::OsStr,
    process::{Command, Stdio},
    thread,
};

use tracing::{info, warn};

/// Builds the command for `argv` with this compositor's Wayland socket.
///
/// `DISPLAY` is removed so X11-capable toolkits do not open windows on the
/// host's X server; XWayland arrives in stage 3.
pub fn command(argv: &[String], socket_name: &OsStr) -> Option<Command> {
    let (program, args) = argv.split_first()?;
    let mut command = Command::new(program);
    command
        .args(args)
        .env("WAYLAND_DISPLAY", socket_name)
        .env("XDG_SESSION_TYPE", "wayland")
        .env_remove("DISPLAY")
        // libwayland prefers WAYLAND_SOCKET (an inherited connected fd) over
        // WAYLAND_DISPLAY. Never let host-provided fds redirect child clients.
        .env_remove("WAYLAND_SOCKET")
        .stdin(Stdio::null());
    Some(command)
}

/// Spawns `argv` and reaps it on a helper thread so it never becomes a zombie.
pub fn spawn(argv: &[String], socket_name: &OsStr) {
    let Some(mut command) = command(argv, socket_name) else {
        return;
    };
    match command.spawn() {
        Ok(mut child) => {
            info!(command = ?argv, pid = child.id(), "spawned");
            let name = argv.first().cloned().unwrap_or_default();
            let reaper = thread::Builder::new()
                .name("reaper".into())
                .spawn(move || match child.wait() {
                    Ok(status) if !status.success() => info!(command = name, %status, "child exited"),
                    Ok(_) => {}
                    Err(err) => warn!(command = name, %err, "cannot wait for child"),
                });
            if let Err(err) = reaper {
                warn!(%err, "cannot start reaper thread");
            }
        }
        Err(err) => warn!(command = ?argv, %err, "cannot spawn"),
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
    fn shell_argv_wraps_in_sh() {
        assert_eq!(shell_argv("echo hi")[2], "echo hi");
    }
}
