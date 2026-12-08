// SPDX-License-Identifier: MIT
use std::{ffi::OsString, io, path::{Path, PathBuf}, process::{Command, Stdio}, sync::mpsc, thread, time::{Duration, Instant}};
use tokio::sync::oneshot;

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

const QUEUE_CAPACITY: usize = 8;
const REQUEST_TIMEOUT: Duration = Duration::from_secs(3);
const CHILD_POLL: Duration = Duration::from_millis(10);

struct Request {
    args: Vec<OsString>,
    deadline: Instant,
    reply: oneshot::Sender<io::Result<()>>,
}

fn timed_out() -> io::Error {
    io::Error::new(io::ErrorKind::TimedOut, "shell IPC deadline exceeded; outcome may be unconfirmed")
}

// One worker owns every child. In particular, never retry a toggle after an
// uncertain exit: the shell may already have handled the command.
fn run_command(command: &mut Command, deadline: Instant) -> io::Result<()> {
    if Instant::now() >= deadline {
        return Err(timed_out());
    }
    let mut child = command.stdin(Stdio::null()).spawn()?;
    let result = loop {
        match child.try_wait() {
            Ok(Some(status)) if status.success() => return Ok(()),
            Ok(Some(status)) => return Err(io::Error::other(format!("shell IPC exited with {status}"))),
            Ok(None) => {}
            Err(error) => break error,
        }
        let remaining = deadline.saturating_duration_since(Instant::now());
        if remaining.is_zero() {
            break timed_out();
        }
        thread::sleep(remaining.min(CHILD_POLL));
    };
    // Reap even if the process exited between try_wait and kill. Don't start
    // another command while the previous direct child is still alive.
    let _ = child.kill();
    child.wait()?;
    Err(result)
}

fn start_worker(
    capacity: usize,
    mut execute: impl FnMut(Vec<OsString>, Instant) -> io::Result<()> + Send + 'static,
) -> io::Result<(mpsc::SyncSender<Request>, thread::JoinHandle<()>)> {
    let (sender, receiver) = mpsc::sync_channel::<Request>(capacity);
    let worker = thread::Builder::new().name("shell-ipc".into()).spawn(move || {
        while let Ok(request) = receiver.recv() {
            let result = if Instant::now() >= request.deadline {
                Err(timed_out())
            } else {
                execute(request.args, request.deadline)
            };
            let _ = request.reply.send(result);
        }
    })?;
    Ok((sender, worker))
}

fn submit(
    sender: &mpsc::SyncSender<Request>,
    args: Vec<OsString>,
    deadline: Instant,
) -> zbus::fdo::Result<oneshot::Receiver<io::Result<()>>> {
    let (reply, receiver) = oneshot::channel();
    match sender.try_send(Request { args, deadline, reply }) {
        Ok(()) => Ok(receiver),
        Err(mpsc::TrySendError::Full(_)) =>
            Err(zbus::fdo::Error::LimitsExceeded("shell IPC queue is full".into())),
        Err(mpsc::TrySendError::Disconnected(_)) =>
            Err(zbus::fdo::Error::Failed("shell IPC worker unavailable".into())),
    }
}

struct ShellBus {
    path: PathBuf,
    sender: mpsc::SyncSender<Request>,
}

impl ShellBus {
    async fn dispatch(&self, method: &str) -> zbus::fdo::Result<()> {
        let args = ipc_args(&self.path, method)
            .ok_or_else(|| zbus::fdo::Error::Failed("unsupported shell IPC method".into()))?;
        let deadline = Instant::now() + REQUEST_TIMEOUT;
        let reply = submit(&self.sender, args, deadline)?;
        // Do not block the D-Bus executor while the worker is busy. The same
        // deadline covers queueing and execution, including delayed replies.
        match tokio::time::timeout_at(tokio::time::Instant::from_std(deadline), reply).await {
            Ok(Ok(result)) => result.map_err(|error| zbus::fdo::Error::Failed(error.to_string())),
            Ok(Err(_)) => Err(zbus::fdo::Error::Failed("shell IPC worker unavailable".into())),
            Err(_) => Err(zbus::fdo::Error::Failed(timed_out().to_string())),
        }
    }
}
#[zbus::interface(name = "org.marshmallow.Shell")]
impl ShellBus {
    async fn toggle_apps(&self) -> zbus::fdo::Result<()> { self.dispatch("ToggleApps").await }
    async fn toggle_controls(&self) -> zbus::fdo::Result<()> { self.dispatch("ToggleControls").await }
    async fn toggle_windows(&self) -> zbus::fdo::Result<()> { self.dispatch("ToggleWindows").await }
    async fn toggle_notifications(&self) -> zbus::fdo::Result<()> { self.dispatch("ToggleNotifications").await }
    async fn toggle_island(&self) -> zbus::fdo::Result<()> { self.dispatch("ToggleIsland").await }
    async fn toggle_dock(&self) -> zbus::fdo::Result<()> { self.dispatch("ToggleDock").await }
    async fn lock_screen(&self) -> zbus::fdo::Result<()> { self.dispatch("LockScreen").await }
}

pub fn run(path: &str) -> io::Result<u8> {
    let path = PathBuf::from(path);
    // Option::is_none_or needs Rust 1.82; keep to the declared rust-version.
    if path.file_name() != Some(std::ffi::OsStr::new("shell.qml")) || !path.is_file() {
        return Err(io::Error::new(io::ErrorKind::InvalidInput, "expected an existing shell.qml file"));
    }
    let path = path.canonicalize()?;
    let runtime = tokio::runtime::Builder::new_current_thread().enable_all().build()?;
    let (sender, _worker) = start_worker(QUEUE_CAPACITY, |args, deadline| {
        run_command(Command::new("qs").args(args), deadline)
    })?;
    runtime.block_on(async move {
        let _connection = zbus::connection::Builder::session()
            .map_err(io::Error::other)?
            .name("org.marshmallow.Shell").map_err(io::Error::other)?
            .serve_at("/Shell", ShellBus { path, sender }).map_err(io::Error::other)?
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

    #[test]
    fn burst_is_bounded_fifo_and_worker_survives_failure() {
        let (started_tx, started_rx) = mpsc::channel();
        let (release_tx, release_rx) = mpsc::channel();
        let (sender, worker) = start_worker(2, move |args, _| {
            let action = args[0].to_string_lossy().into_owned();
            started_tx.send(action.clone()).unwrap();
            if action == "first" {
                release_rx.recv_timeout(Duration::from_secs(5)).unwrap();
                Err(io::Error::other("fixture failure"))
            } else {
                Ok(())
            }
        }).unwrap();
        let enqueue = |action: &str| submit(&sender, vec![action.into()], Instant::now() + Duration::from_secs(10));
        let first = enqueue("first").unwrap();
        assert_eq!(started_rx.recv_timeout(Duration::from_secs(2)).unwrap(), "first");
        let second = enqueue("second").unwrap();
        let third = enqueue("third").unwrap();
        for _ in 0..128 {
            assert!(matches!(enqueue("overflow"), Err(zbus::fdo::Error::LimitsExceeded(_))));
        }
        assert!(started_rx.try_recv().is_err());
        release_tx.send(()).unwrap();
        assert!(first.blocking_recv().unwrap().is_err());
        assert!(second.blocking_recv().unwrap().is_ok());
        assert!(third.blocking_recv().unwrap().is_ok());
        assert_eq!(started_rx.recv_timeout(Duration::from_secs(2)).unwrap(), "second");
        assert_eq!(started_rx.recv_timeout(Duration::from_secs(2)).unwrap(), "third");
        assert!(started_rx.try_recv().is_err());
        drop(sender);
        worker.join().unwrap();
    }

    #[test]
    fn expired_request_never_starts_and_closed_worker_returns_error() {
        let (sender, worker) = start_worker(2, |_, _| panic!("expired request executed")).unwrap();
        let result = submit(&sender, vec![], Instant::now() - Duration::from_secs(1)).unwrap();
        assert_eq!(result.blocking_recv().unwrap().unwrap_err().kind(), io::ErrorKind::TimedOut);
        drop(sender);
        worker.join().unwrap();

        let (sender, receiver) = mpsc::sync_channel(1);
        drop(receiver);
        assert!(matches!(submit(&sender, vec![], Instant::now()), Err(zbus::fdo::Error::Failed(_))));
    }

    #[test]
    fn child_failure_timeout_and_success_are_distinguished() {
        let mut fail = Command::new("sh");
        fail.args(["-c", "exit 7"]);
        assert!(run_command(&mut fail, Instant::now() + Duration::from_secs(2)).is_err());
        let mut slow = Command::new("sleep");
        slow.arg("30");
        let start = Instant::now();
        assert_eq!(run_command(&mut slow, start + Duration::from_millis(100)).unwrap_err().kind(), io::ErrorKind::TimedOut);
        assert!(start.elapsed() < Duration::from_secs(5));
        let mut success = Command::new("true");
        assert!(run_command(&mut success, Instant::now() + Duration::from_secs(2)).is_ok());
    }

    #[tokio::test(flavor = "current_thread")]
    async fn dispatch_waits_for_command_result_and_preserves_void_success() {
        let (sender, worker) = start_worker(2, |args, _| {
            if args.last().is_some_and(|arg| arg.as_os_str() == std::ffi::OsStr::new("toggleApps")) { Ok(()) }
            else { Err(io::Error::other("fixture failure")) }
        }).unwrap();
        let bus = ShellBus { path: "shell.qml".into(), sender };
        assert!(bus.toggle_apps().await.is_ok());
        assert!(bus.toggle_controls().await.is_err());
        drop(bus);
        worker.join().unwrap();
    }

    #[tokio::test(flavor = "current_thread")]
    #[ignore = "requires a private dbus-daemon executable; explicitly run in CI"]
    async fn private_bus_shell_methods_keep_signature_and_report_failure() {
        use std::io::BufReader;
        use std::io::BufRead;
        struct Bus(std::process::Child);
        impl Drop for Bus {
            fn drop(&mut self) {
                let _ = self.0.kill();
                let _ = self.0.wait();
            }
        }
        let mut dbus = Bus(Command::new("dbus-daemon")
            .args(["--session", "--nofork", "--nopidfile", "--address=unix:tmpdir=/tmp", "--print-address=1"])
            .stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::null())
            .spawn().unwrap());
        let mut address = String::new();
        BufReader::new(dbus.0.stdout.take().unwrap()).read_line(&mut address).unwrap();
        assert!(address.starts_with("unix:"));
        let address = address.trim();
        let (sender, worker) = start_worker(QUEUE_CAPACITY, |args, _| {
            if args.last().is_some_and(|arg| arg.as_os_str() == std::ffi::OsStr::new("toggleApps")) {
                Ok(())
            } else {
                Err(io::Error::other("fixture failure"))
            }
        }).unwrap();
        let server = zbus::connection::Builder::address(address).unwrap()
            .name("org.marshmallow.Shell").unwrap()
            .serve_at("/Shell", ShellBus { path: "shell.qml".into(), sender }).unwrap()
            .build().await.unwrap();
        let client = zbus::connection::Builder::address(address).unwrap().build().await.unwrap();
        let proxy = zbus::Proxy::new(&client, "org.marshmallow.Shell", "/Shell", "org.marshmallow.Shell").await.unwrap();
        let result: zbus::Result<()> = proxy.call("ToggleApps", &()).await;
        assert!(result.is_ok());
        let result: zbus::Result<()> = proxy.call("ToggleControls", &()).await;
        assert!(matches!(result, Err(zbus::Error::MethodError(name, _, _)) if name.as_str() == "org.freedesktop.DBus.Error.Failed"));
        drop(proxy);
        drop(client);
        drop(server);
        // zbus owns the interface and can release it asynchronously; do not
        // block this current-thread executor while its connection shuts down.
        drop(worker);
    }
}
