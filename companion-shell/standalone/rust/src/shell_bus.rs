// SPDX-License-Identifier: MIT
use std::{ffi::OsString, io, path::{Path, PathBuf}, process::Command, thread};

fn ipc_args(path: &Path, method: &str) -> Option<Vec<OsString>> {
    let action = match method {
        "ToggleApps" => "toggleApps", "ToggleControls" => "toggleControls",
        "ToggleWindows" => "toggleWindows", "ToggleNotifications" => "toggleNotifications",
        "ToggleIsland" => "toggleIsland", "ToggleDock" => "toggleDock",
        "LockScreen" => "lockScreen", _ => return None,
    };
    Some(vec!["ipc".into(), "--path".into(), path.as_os_str().to_owned(),
              "call".into(), "marshmallow".into(), action.into()])
}

struct ShellBus { path: PathBuf }
impl ShellBus {
    fn dispatch(&self, method: &str) {
        if let Some(args) = ipc_args(&self.path, method) {
            thread::spawn(move || {
                if let Err(error) = Command::new("qs").args(args).status() {
                    eprintln!("shell IPC failed: {error}");
                }
            });
        }
    }
}
#[zbus::interface(name = "org.marshmallow.Shell")]
impl ShellBus {
    fn toggle_apps(&self) { self.dispatch("ToggleApps"); }
    fn toggle_controls(&self) { self.dispatch("ToggleControls"); }
    fn toggle_windows(&self) { self.dispatch("ToggleWindows"); }
    fn toggle_notifications(&self) { self.dispatch("ToggleNotifications"); }
    fn toggle_island(&self) { self.dispatch("ToggleIsland"); }
    fn toggle_dock(&self) { self.dispatch("ToggleDock"); }
    fn lock_screen(&self) { self.dispatch("LockScreen"); }
}

pub fn run(path: &str) -> io::Result<u8> {
    let path = PathBuf::from(path);
    // Option::is_none_or needs Rust 1.82; keep to the declared rust-version.
    if path.file_name() != Some(std::ffi::OsStr::new("shell.qml")) || !path.is_file() {
        return Err(io::Error::new(io::ErrorKind::InvalidInput, "expected an existing shell.qml file"));
    }
    let path = path.canonicalize()?;
    let runtime = tokio::runtime::Builder::new_current_thread().enable_all().build()?;
    runtime.block_on(async move {
        let _connection = zbus::connection::Builder::session()
            .map_err(io::Error::other)?
            .name("org.marshmallow.Shell").map_err(io::Error::other)?
            .serve_at("/Shell", ShellBus { path }).map_err(io::Error::other)?
            .build().await.map_err(io::Error::other)?;
        std::future::pending::<()>().await;
        Ok(0)
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn dispatch_allowlist_and_arguments() {
        for (method, action) in [("ToggleApps", "toggleApps"), ("ToggleControls", "toggleControls"),
            ("ToggleWindows", "toggleWindows"), ("ToggleNotifications", "toggleNotifications"),
            ("ToggleIsland", "toggleIsland"), ("ToggleDock", "toggleDock"), ("LockScreen", "lockScreen")] {
            assert_eq!(ipc_args(Path::new("/tmp/a b/shell.qml"), method).unwrap(),
                ["ipc", "--path", "/tmp/a b/shell.qml", "call", "marshmallow", action].map(OsString::from));
        }
        assert!(ipc_args(Path::new("shell.qml"), "toggleApps").is_none());
        assert!(ipc_args(Path::new("shell.qml"), "Shutdown").is_none());
    }
    #[test]
    fn run_refuses_anything_but_an_existing_shell_qml_before_touching_the_bus() {
        let dir = std::env::temp_dir().join(format!("mm-shell-bus-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        std::fs::write(dir.join("other.qml"), "").unwrap();
        for path in [dir.join("other.qml"), dir.join("shell.qml"), dir.clone(), PathBuf::from("/")] {
            assert_eq!(run(path.to_str().unwrap()).unwrap_err().kind(), io::ErrorKind::InvalidInput, "{path:?}");
        }
        std::fs::remove_dir_all(dir).unwrap();
    }
}
