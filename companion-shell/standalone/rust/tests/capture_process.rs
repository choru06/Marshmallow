// SPDX-License-Identifier: MIT
//! The real `--capture` process: a disposable capture tool, then a real SIGTERM.
use serde_json::Value;
use std::{env, fs, os::unix::fs::PermissionsExt, path::{Path, PathBuf}, process::{Command, Stdio},
          thread, time::{Duration, Instant}};

struct TestDir(PathBuf);
impl Drop for TestDir {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

fn script(path: &Path, body: &str) {
    fs::write(path, format!("#!/bin/sh\n{body}")).unwrap();
    fs::set_permissions(path, fs::Permissions::from_mode(0o700)).unwrap();
}

fn setup(name: &str) -> (TestDir, PathBuf, PathBuf, String) {
    let root = TestDir(env::temp_dir().join(format!("mm-capture-process-{name}-{}", std::process::id())));
    let _ = fs::remove_dir_all(&root.0);
    let (bin, pictures) = (root.0.join("bin"), root.0.join("한글 사진"));
    fs::create_dir_all(&bin).unwrap();
    fs::create_dir_all(&pictures).unwrap();
    script(&bin.join("xdg-user-dir"), &format!("echo '{}'\n", pictures.display()));
    let path = format!("{}:{}", bin.display(), env::var("PATH").unwrap_or_default());
    (root, bin, pictures, path)
}

#[test]
fn sigterm_reaps_the_capture_tool_and_removes_the_reservation() {
    let (root, bin, pictures, path) = setup("cancel");
    let marker = root.0.join("child.pid");
    script(&bin.join("spectacle"), &format!("echo $$ > '{}'\nexec sleep 30\n", marker.display()));
    let child = Command::new(env!("CARGO_BIN_EXE_marshmallow-daemon"))
        .args(["--capture", "capture", "region", "false"])
        .env("PATH", &path)
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .unwrap();
    let deadline = Instant::now() + Duration::from_secs(5);
    while fs::read_to_string(&marker).map_or(true, |text| text.trim().is_empty()) {
        assert!(Instant::now() < deadline, "the fake capture tool did not start");
        thread::sleep(Duration::from_millis(20));
    }
    // SAFETY: signals our own child process.
    unsafe { libc::kill(child.id() as libc::pid_t, libc::SIGTERM) };
    let output = child.wait_with_output().unwrap();
    assert_eq!(String::from_utf8_lossy(&output.stderr), "");
    assert_eq!(output.status.code(), Some(0));
    let reply: Value = serde_json::from_slice(&output.stdout).unwrap();
    assert_eq!(reply["cancelled"], true);
    assert_eq!(fs::read_dir(pictures.join("Screenshots")).unwrap().count(), 0);
    let pid: libc::pid_t = fs::read_to_string(&marker).unwrap().trim().parse().unwrap();
    // SAFETY: probes whether the tool still exists.
    assert_ne!(unsafe { libc::kill(pid, 0) }, 0, "the capture tool survived cancellation");
}

#[test]
fn a_real_capture_is_published_with_its_reply() {
    let (_root, bin, pictures, path) = setup("publish");
    // A 1x1 PNG from the Python tests; the fake grim copies it to its last argument.
    const PNG: [u8; 68] = [137, 80, 78, 71, 13, 10, 26, 10, 0, 0, 0, 13, 73, 72, 68, 82, 0, 0, 0, 1, 0, 0, 0, 1, 8, 4, 0, 0, 0,
        181, 28, 12, 2, 0, 0, 0, 11, 73, 68, 65, 84, 120, 218, 99, 252, 255, 31, 0, 3, 3, 2, 0, 239, 163, 89, 153, 0, 0, 0, 0,
        73, 69, 78, 68, 174, 66, 96, 130];
    let source = bin.join("source.png");
    fs::write(&source, PNG).unwrap();
    script(&bin.join("grim"), &format!("eval \"last=\\${{$#}}\"\ncat '{}' > \"$last\"\n", source.display()));
    let output = Command::new(env!("CARGO_BIN_EXE_marshmallow-daemon"))
        .args(["--capture", "capture-wayland", "full", "false", "DP-1"])
        .env("PATH", &path)
        .output()
        .unwrap();
    assert_eq!(output.status.code(), Some(0), "{}", String::from_utf8_lossy(&output.stdout));
    let reply: Value = serde_json::from_slice(&output.stdout).unwrap();
    assert_eq!(reply["ok"], true, "{reply}");
    let saved = PathBuf::from(reply["value"]["path"].as_str().unwrap());
    assert_eq!(saved.parent().unwrap(), pictures.join("Screenshots").canonicalize().unwrap());
    assert!(fs::read(&saved).unwrap().starts_with(b"\x89PNG\r\n\x1a\n"));
    assert_eq!(fs::read_dir(pictures.join("Screenshots")).unwrap().count(), 1);
}

// ---- the portal: a real daemon process against a fake portal on a private bus ----

mod portal {
    use super::*;
    use std::{collections::HashMap, io::{BufRead, BufReader}, sync::{mpsc, Arc, Mutex}};
    use zbus::{message::Header, zvariant::{OwnedObjectPath, OwnedValue, Value as Variant}, Connection};

    const DESKTOP: &str = "/org/freedesktop/portal/desktop";

    struct Fake {
        answers: Mutex<Vec<u32>>,
        uri: String,
        requests: Arc<Mutex<Vec<(String, bool)>>>,
    }

    #[zbus::interface(name = "org.freedesktop.portal.Screenshot")]
    impl Fake {
        async fn screenshot(&self, #[zbus(header)] header: Header<'_>, #[zbus(connection)] conn: &Connection,
                            parent: String, options: HashMap<String, OwnedValue>) -> zbus::fdo::Result<OwnedObjectPath> {
            let interactive = options.get("interactive").and_then(|value| bool::try_from(&**value).ok()) == Some(true);
            let token = match options.get("handle_token").map(|value| &**value) {
                Some(Variant::Str(token)) => token.as_str().to_owned(),
                _ => String::new(),
            };
            self.requests.lock().unwrap().push((parent, interactive));
            let sender = header.sender().map(|sender| sender.to_string()).unwrap_or_default();
            let path = format!("{DESKTOP}/request/{}/{token}", sender.trim_start_matches(':').replace('.', "_"));
            let code = self.answers.lock().unwrap().remove(0);
            let results = if code == 0 { HashMap::from([("uri", Variant::from(self.uri.as_str()))]) } else { HashMap::new() };
            conn.emit_signal(Some(sender.as_str()), path.as_str(), "org.freedesktop.portal.Request", "Response", &(code, results)).await?;
            Ok(OwnedObjectPath::try_from(path).map_err(zbus::Error::from)?)
        }

        #[zbus(property, name = "version")]
        async fn version(&self) -> u32 {
            2
        }
    }

    #[test]
    fn capture_portal_copies_the_result_then_reports_cancellation() {
        let Ok(mut bus) = Command::new("dbus-daemon")
            .args(["--session", "--nofork", "--nopidfile", "--address=unix:tmpdir=/tmp", "--print-address=1"])
            .stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::null()).spawn()
        else {
            eprintln!("SKIP: dbus-daemon is unavailable");
            return;
        };
        let mut address = String::new();
        BufReader::new(bus.stdout.take().unwrap()).read_line(&mut address).unwrap();
        let address = address.trim().to_owned();
        let (root, _bin, pictures, path) = setup("portal");
        let source = root.0.join("portal image.png");
        let png = [137u8, 80, 78, 71, 13, 10, 26, 10, 0, 0, 0, 13, 73, 72, 68, 82, 0, 0, 0, 1, 0, 0, 0, 1, 8, 4, 0, 0, 0,
            181, 28, 12, 2, 0, 0, 0, 11, 73, 68, 65, 84, 120, 218, 99, 252, 255, 31, 0, 3, 3, 2, 0, 239, 163, 89, 153, 0, 0, 0, 0,
            73, 69, 78, 68, 174, 66, 96, 130];
        fs::write(&source, png).unwrap();
        let requests = Arc::new(Mutex::new(Vec::new()));
        let fake = Fake { answers: Mutex::new(vec![0, 1]), uri: format!("file://{}", source.display()).replace(' ', "%20"), requests: requests.clone() };
        let (ready, started) = mpsc::channel();
        let (stop, stopped) = tokio::sync::oneshot::channel::<()>();
        let server_address = address.clone();
        let server = thread::spawn(move || {
            tokio::runtime::Builder::new_current_thread().enable_all().build().unwrap().block_on(async move {
                let conn = zbus::connection::Builder::address(server_address.as_str()).unwrap()
                    .name("org.freedesktop.portal.Desktop").unwrap().serve_at(DESKTOP, fake).unwrap().build().await.unwrap();
                ready.send(()).unwrap();
                let _ = stopped.await;
                drop(conn);
            });
        });
        started.recv_timeout(Duration::from_secs(5)).unwrap();
        let run = || {
            let output = Command::new(env!("CARGO_BIN_EXE_marshmallow-daemon"))
                .args(["--capture", "capture-portal"])
                .env("PATH", &path).env("DBUS_SESSION_BUS_ADDRESS", &address)
                .env("MARSHMALLOW_STANDALONE", "1").env("MARSHMALLOW_CAPTURE_BACKEND", "portal")
                .output().unwrap();
            assert_eq!(output.status.code(), Some(0), "{}", String::from_utf8_lossy(&output.stdout));
            serde_json::from_slice::<Value>(&output.stdout).unwrap()
        };
        let saved = run();
        assert_eq!(saved["ok"], true, "{saved}");
        let saved = PathBuf::from(saved["value"]["path"].as_str().unwrap());
        assert_eq!(fs::read(&saved).unwrap(), png);
        assert_eq!(fs::metadata(&saved).unwrap().permissions().mode() & 0o777, 0o600);
        assert_eq!(run()["cancelled"], true);
        assert_eq!(fs::read(&source).unwrap(), png, "the portal's own file is untouched");
        assert_eq!(fs::read_dir(pictures.join("Screenshots")).unwrap().count(), 1);
        assert_eq!(*requests.lock().unwrap(), vec![(String::new(), true); 2]);
        stop.send(()).unwrap();
        server.join().unwrap();
        let _ = bus.kill();
        let _ = bus.wait();
    }
}
