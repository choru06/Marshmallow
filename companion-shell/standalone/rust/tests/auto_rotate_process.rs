// SPDX-License-Identifier: MIT
//! The real `--auto-rotate` process against a fake iio-sensor-proxy on a
//! private bus, a fake session supervisor and a fake `wlr-randr` that keeps
//! the output state in a file. No real sensor, system bus or display is used.
use serde_json::{json, Value};
use std::{
    collections::HashMap,
    env, fs,
    future::Future,
    io::{BufRead, BufReader, Write},
    os::{
        fd::{AsRawFd, OwnedFd},
        unix::{
            fs::{OpenOptionsExt, PermissionsExt},
            net::{UnixListener, UnixStream},
        },
    },
    path::PathBuf,
    process::{Child, ChildStdin, Command, Stdio},
    sync::{
        atomic::{AtomicUsize, Ordering},
        Arc, Mutex,
    },
    time::Duration,
};
use tokio::time::{sleep, timeout, Instant};
use zbus::zvariant;

const SENSOR: &str = "net.hadess.SensorProxy";
const SENSOR_PATH: &str = "/net/hadess/SensorProxy";
const LIMIT: Duration = Duration::from_secs(15);
const POLL: Duration = Duration::from_millis(20);

/// Keeps `$XDG_RUNTIME_DIR/outputs` (`name transform` lines) and prints it in
/// wlr-randr's format; `--output N --scale S --transform T` changes N.
const WLR_RANDR: &str = r#"#!/bin/sh
state="$XDG_RUNTIME_DIR/outputs"
echo "$*" >> "$XDG_RUNTIME_DIR/wlr-calls"
if [ "$#" -eq 0 ]; then
    while read -r name transform; do
        printf '%s "Fake panel"\n  Enabled: yes\n  Transform: %s\n  Scale: 1.000000\n' "$name" "$transform"
    done < "$state"
    exit 0
fi
[ "$#" -eq 6 ] && [ "$1" = --output ] && [ "$3" = --scale ] && [ "$5" = --transform ] || exit 2
while read -r name transform; do
    if [ "$name" = "$2" ]; then echo "$name $6"; else echo "$name $transform"; fi
done < "$state" > "$state.new"
mv "$state.new" "$state"
"#;

struct Session(PathBuf);

impl Session {
    fn new(name: &str) -> Self {
        let root = env::temp_dir().join(format!("mm-rotate-{name}-{}", std::process::id()));
        let _ = fs::remove_dir_all(&root);
        fs::create_dir(&root).unwrap();
        fs::set_permissions(&root, fs::Permissions::from_mode(0o700)).unwrap();
        let tool = root.join("wlr-randr");
        fs::write(&tool, WLR_RANDR).unwrap();
        fs::set_permissions(&tool, fs::Permissions::from_mode(0o700)).unwrap();
        Self(root)
    }

    fn outputs(&self, rows: &str) {
        fs::write(self.0.join("outputs"), rows).unwrap();
    }

    fn rotation(&self, output: &str) -> String {
        let rows = fs::read_to_string(self.0.join("outputs")).unwrap();
        rows.lines()
            .find_map(|line| line.strip_prefix(output).and_then(|rest| rest.strip_prefix(' ')))
            .unwrap_or_else(|| panic!("{output} missing from {rows:?}"))
            .to_owned()
    }

    /// `wlr-randr` invocations that change an output.
    fn writes(&self) -> usize {
        fs::read_to_string(self.0.join("wlr-calls"))
            .unwrap_or_default()
            .lines()
            .filter(|line| line.starts_with("--output"))
            .count()
    }

    fn daemon(&self, bus: &str) -> Command {
        let mut cmd = Command::new(env!("CARGO_BIN_EXE_marshmallow-daemon"));
        cmd.env_clear()
            .env("PATH", format!("{}:/usr/bin:/bin", self.0.display()))
            .env("XDG_RUNTIME_DIR", &self.0)
            .env("DBUS_SYSTEM_BUS_ADDRESS", bus)
            .env("WAYLAND_DISPLAY", "wayland-fixture")
            .env("MARSHMALLOW_COMPOSITOR", "marshmallow")
            .env("MARSHMALLOW_STANDALONE", "1")
            .arg("--auto-rotate");
        cmd
    }

    /// A supervisor that answers every readiness probe, counting them.
    fn supervisor(&self) -> (PathBuf, Arc<AtomicUsize>) {
        let dir = self.0.join("mm-session-test");
        fs::create_dir(&dir).unwrap();
        fs::set_permissions(&dir, fs::Permissions::from_mode(0o700)).unwrap();
        let control = dir.join("control");
        let listener = UnixListener::bind(&control).unwrap();
        fs::set_permissions(&control, fs::Permissions::from_mode(0o600)).unwrap();
        listener.set_nonblocking(true).unwrap();
        let listener = tokio::net::UnixListener::from_std(listener).unwrap();
        let probes = Arc::new(AtomicUsize::new(0));
        let counter = probes.clone();
        tokio::spawn(async move {
            use tokio::io::{AsyncReadExt, AsyncWriteExt};
            while let Ok((mut socket, _)) = listener.accept().await {
                let mut probe = [0; 6];
                if socket.read_exact(&mut probe).await.is_ok() && &probe == b"probe\n" {
                    counter.fetch_add(1, Ordering::SeqCst);
                    let _ = socket.write_all(b"ready\n").await;
                }
            }
        });
        (control, probes)
    }
}

impl Drop for Session {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

struct Process(Child);

impl Drop for Process {
    fn drop(&mut self) {
        let _ = self.0.kill();
        let _ = self.0.wait();
    }
}

#[derive(Default)]
struct Sensor {
    has: bool,
    orientation: String,
    /// Claims minus releases, as iio-sensor-proxy counts them per client.
    claims: i32,
    /// `HasAccelerometer` reads: the daemon reads it after every event it handles.
    has_reads: usize,
}

struct Proxy(Arc<Mutex<Sensor>>);

#[zbus::interface(name = "net.hadess.SensorProxy")]
impl Proxy {
    #[zbus(property)]
    fn has_accelerometer(&self) -> bool {
        let mut sensor = self.0.lock().unwrap();
        sensor.has_reads += 1;
        sensor.has
    }
    #[zbus(property)]
    fn accelerometer_orientation(&self) -> String {
        self.0.lock().unwrap().orientation.clone()
    }
    fn claim_accelerometer(&self) {
        self.0.lock().unwrap().claims += 1;
    }
    fn release_accelerometer(&self) {
        self.0.lock().unwrap().claims -= 1;
    }
}

struct Bus {
    _daemon: Process,
    address: String,
    server: zbus::Connection,
    sensor: Arc<Mutex<Sensor>>,
}

impl Bus {
    async fn start(has: bool, orientation: &str) -> Self {
        let mut daemon = Process(
            Command::new("dbus-daemon")
                .args(["--session", "--nofork", "--nopidfile", "--address=unix:tmpdir=/tmp", "--print-address=1"])
                .stdout(Stdio::piped())
                .spawn()
                .expect("dbus-daemon"),
        );
        let mut address = String::new();
        BufReader::new(daemon.0.stdout.take().unwrap()).read_line(&mut address).unwrap();
        let address = address.trim().to_owned();
        assert!(address.starts_with("unix:"), "{address}");
        let sensor = Arc::new(Mutex::new(Sensor { has, orientation: orientation.into(), ..Sensor::default() }));
        let server = zbus::connection::Builder::address(address.as_str())
            .unwrap()
            .name(SENSOR)
            .unwrap()
            .serve_at(SENSOR_PATH, Proxy(sensor.clone()))
            .unwrap()
            .build()
            .await
            .unwrap();
        Self { _daemon: daemon, address, server, sensor }
    }

    fn claims(&self) -> i32 {
        self.sensor.lock().unwrap().claims
    }

    fn has_reads(&self) -> usize {
        self.sensor.lock().unwrap().has_reads
    }

    /// Change a property as iio-sensor-proxy does and return the read count
    /// to wait past, so the caller knows when the daemon has handled it.
    async fn change(&self, has: bool, orientation: &str) -> usize {
        let reads = {
            let mut sensor = self.sensor.lock().unwrap();
            sensor.has = has;
            sensor.orientation = orientation.into();
            sensor.has_reads
        };
        let changed = HashMap::from([
            ("HasAccelerometer", zvariant::Value::from(has)),
            ("AccelerometerOrientation", zvariant::Value::from(orientation)),
        ]);
        self.server
            .emit_signal(None::<&str>, SENSOR_PATH, "org.freedesktop.DBus.Properties", "PropertiesChanged",
                         &(SENSOR, changed, Vec::<&str>::new()))
            .await
            .unwrap();
        reads
    }

    /// Wait until the daemon read `HasAccelerometer` after `reads`.
    async fn handled(&self, reads: usize) {
        until("the daemon to handle the sensor change", || self.has_reads() > reads).await;
    }
}

async fn until(what: &str, mut done: impl FnMut() -> bool) {
    let deadline = Instant::now() + LIMIT;
    while !done() {
        assert!(Instant::now() < deadline, "timed out waiting for {what}");
        sleep(POLL).await;
    }
}

struct Helper {
    _process: Process,
    stdin: Option<ChildStdin>,
    lines: tokio::io::Lines<tokio::io::BufReader<tokio::net::UnixStream>>,
}

impl Helper {
    fn spawn(mut cmd: Command) -> Self {
        let (reader, writer) = UnixStream::pair().unwrap();
        reader.set_nonblocking(true).unwrap();
        let mut child = cmd.stdin(Stdio::piped()).stdout(OwnedFd::from(writer)).stderr(Stdio::inherit()).spawn().unwrap();
        let stdin = child.stdin.take();
        use tokio::io::AsyncBufReadExt;
        let lines = tokio::io::BufReader::new(tokio::net::UnixStream::from_std(reader).unwrap()).lines();
        Self { _process: Process(child), stdin, lines }
    }

    fn send(&mut self, line: &str) {
        let stdin = self.stdin.as_mut().unwrap();
        stdin.write_all(format!("{line}\n").as_bytes()).unwrap();
        stdin.flush().unwrap();
    }

    async fn record(&mut self) -> Value {
        let line = timeout(LIMIT, self.lines.next_line())
            .await
            .expect("timed out waiting for an auto-rotate record")
            .unwrap()
            .expect("auto-rotate helper closed its output");
        let mut record: Value = serde_json::from_str(&line).unwrap();
        let object = record.as_object_mut().unwrap();
        assert_eq!(object.remove("version"), Some(json!(1)), "{line}");
        assert_eq!(object.remove("kind"), Some(json!("auto-rotate")), "{line}");
        record
    }

    /// Close stdin, as the shell does when it exits, and expect a clean end.
    async fn finish(mut self) {
        drop(self.stdin.take());
        let mut process = self._process.0.try_wait();
        let deadline = Instant::now() + LIMIT;
        while matches!(process, Ok(None)) {
            assert!(Instant::now() < deadline, "auto-rotate helper kept running after stdin closed");
            sleep(POLL).await;
            process = self._process.0.try_wait();
        }
        assert_eq!(process.unwrap().unwrap().code(), Some(0));
        assert_eq!(timeout(LIMIT, self.lines.next_line()).await.unwrap().unwrap(), None);
    }
}

/// Run a test body while the current-thread runtime keeps serving the fakes.
fn run(body: impl Future<Output = ()>) {
    tokio::runtime::Builder::new_current_thread().enable_all().build().unwrap().block_on(body);
}

#[test]
fn missing_system_bus_reports_unavailable() {
    let session = Session::new("nobus");
    let bus = format!("unix:path={}", session.0.join("no-bus").display());
    let output = session.daemon(&bus).stdin(Stdio::null()).output().unwrap();
    assert_eq!(output.status.code(), Some(1), "{output:?}");
    let stdout = String::from_utf8(output.stdout).unwrap();
    let lines: Vec<Value> = stdout.lines().map(|line| serde_json::from_str(line).unwrap()).collect();
    assert_eq!(lines, [json!({"version": 1, "kind": "auto-rotate", "state": "unavailable"})]);
    assert_eq!(session.writes(), 0);
}

#[test]
#[ignore = "requires a private dbus-daemon"]
fn private_bus_auto_rotate_turns_only_an_unlocked_builtin_panel() {
    run(async {
        let session = Session::new("panel");
        session.outputs("eDP-1 normal\n");
        let (control, probes) = session.supervisor();
        let bus = Bus::start(true, "normal").await;
        let mut cmd = session.daemon(&bus.address);
        cmd.env("MARSHMALLOW_SESSION_CONTROL", &control);
        let mut helper = Helper::spawn(cmd);

        // Starts locked: reports the sensor but never claims it.
        assert_eq!(helper.record().await, json!({"state": "locked"}));
        assert_eq!(bus.claims(), 0);

        helper.send("unlock");
        assert_eq!(helper.record().await, json!({"state": "watching"}));
        assert_eq!(bus.claims(), 1);

        bus.change(true, "left-up").await;
        assert_eq!(helper.record().await, json!({"state": "rotated", "output": "eDP-1", "rotation": "90"}));
        assert_eq!(session.rotation("eDP-1"), "90");
        assert_eq!(session.writes(), 1);

        // A manual output change holds the output lock: the helper waits and
        // retries, then rotates once the lock is free.
        let lock = fs::OpenOptions::new().read(true).write(true).create(true).mode(0o600)
            .open(control.parent().unwrap().join("output.lock")).unwrap();
        // SAFETY: a valid descriptor owned by `lock` for the call.
        assert_eq!(unsafe { libc::flock(lock.as_raw_fd(), libc::LOCK_EX | libc::LOCK_NB) }, 0);
        let before = probes.load(Ordering::SeqCst);
        bus.change(true, "bottom-up").await;
        until("a busy retry", || probes.load(Ordering::SeqCst) >= before + 2).await;
        assert_eq!(session.rotation("eDP-1"), "90");
        assert_eq!(session.writes(), 1);
        drop(lock);
        assert_eq!(helper.record().await, json!({"state": "rotated", "output": "eDP-1", "rotation": "180"}));
        assert_eq!(session.rotation("eDP-1"), "180");

        // Flat on a table: keep the current rotation.
        let reads = bus.change(true, "undefined").await;
        bus.handled(reads).await;
        assert_eq!(session.rotation("eDP-1"), "180");
        assert_eq!(session.writes(), 2);

        // Locked: the sensor is released and turning the device does nothing.
        helper.send("lock");
        assert_eq!(helper.record().await, json!({"state": "locked"}));
        assert_eq!(bus.claims(), 0);
        let reads = bus.change(true, "right-up").await;
        bus.handled(reads).await;
        assert_eq!(session.rotation("eDP-1"), "180");
        assert_eq!(session.writes(), 2);

        // Unlocked again: follow the orientation the device has now.
        helper.send("unlock");
        assert_eq!(helper.record().await, json!({"state": "watching"}));
        assert_eq!(helper.record().await, json!({"state": "rotated", "output": "eDP-1", "rotation": "270"}));
        assert_eq!(session.rotation("eDP-1"), "270");
        assert_eq!(bus.claims(), 1);

        // The sensor service goes away, then comes back without our claim.
        bus.server.release_name(SENSOR).await.unwrap();
        assert_eq!(helper.record().await, json!({"state": "unavailable"}));
        {
            let mut sensor = bus.sensor.lock().unwrap();
            sensor.claims = 0;
            sensor.orientation = "normal".into();
        }
        bus.server.request_name(SENSOR).await.unwrap();
        assert_eq!(helper.record().await, json!({"state": "watching"}));
        assert_eq!(helper.record().await, json!({"state": "rotated", "output": "eDP-1", "rotation": "normal"}));
        assert_eq!(session.rotation("eDP-1"), "normal");
        assert_eq!(bus.claims(), 1);

        helper.finish().await;
    });
}

#[test]
#[ignore = "requires a private dbus-daemon"]
fn private_bus_auto_rotate_leaves_external_screens_alone() {
    run(async {
        let session = Session::new("external");
        session.outputs("HDMI-A-1 normal\n");
        let (control, _probes) = session.supervisor();
        let bus = Bus::start(true, "left-up").await;
        let mut cmd = session.daemon(&bus.address);
        cmd.env("MARSHMALLOW_SESSION_CONTROL", &control);
        let mut helper = Helper::spawn(cmd);
        assert_eq!(helper.record().await, json!({"state": "locked"}));

        helper.send("unlock");
        assert_eq!(helper.record().await, json!({"state": "watching"}));
        assert_eq!(helper.record().await, json!({"state": "skipped", "reason": "external-output"}));

        // A built-in panel with an external screen attached is left alone too.
        session.outputs("eDP-1 normal\nHDMI-A-1 normal\n");
        bus.change(true, "bottom-up").await;
        assert_eq!(helper.record().await, json!({"state": "skipped", "reason": "several-outputs"}));
        assert_eq!(session.rotation("eDP-1"), "normal");
        assert_eq!(session.rotation("HDMI-A-1"), "normal");
        assert_eq!(session.writes(), 0);

        // A detached keyboard base can take the accelerometer away.
        bus.change(false, "undefined").await;
        assert_eq!(helper.record().await, json!({"state": "unavailable"}));
        assert_eq!(bus.claims(), 0);

        helper.finish().await;
    });
}

/// Passes the daemon's commands to the real wlr-randr, under the built-in
/// panel name the headless compositor cannot give its output.
const WLR_RANDR_RENAME: &str = r#"#!/bin/sh
echo "$*" >> "$XDG_RUNTIME_DIR/wlr-calls"
if [ "$#" -eq 0 ]; then
    rows=$("$MM_REAL_WLR_RANDR") || exit 1
    printf '%s\n' "$rows" | sed 's/^HEADLESS-1 /eDP-1 /'
    exit 0
fi
[ "$#" -eq 6 ] && [ "$1" = --output ] && [ "$2" = eDP-1 ] || exit 2
shift 2
exec "$MM_REAL_WLR_RANDR" --output HEADLESS-1 "$@"
"#;

fn real_transform(wlr_randr: &str, session: &Session, socket: &str) -> String {
    let output = Command::new(wlr_randr)
        .env("XDG_RUNTIME_DIR", &session.0)
        .env("WAYLAND_DISPLAY", socket)
        .output()
        .unwrap();
    assert!(output.status.success(), "{output:?}");
    let text = String::from_utf8(output.stdout).unwrap();
    let mut heads = text.split('\n').skip_while(|line| !line.starts_with("HEADLESS-1 "));
    assert!(heads.next().is_some(), "HEADLESS-1 missing from {text:?}");
    heads
        .take_while(|line| line.starts_with(char::is_whitespace))
        .find_map(|line| line.trim().strip_prefix("Transform: "))
        .unwrap_or_else(|| panic!("no transform in {text:?}"))
        .to_owned()
}

/// The headless compositor applies what the helper asks over
/// wlr-output-management. Its output is HEADLESS-1, so a wrapper presents it
/// to the helper as eDP-1; everything else is the real compositor.
#[test]
#[ignore = "requires dbus-daemon, wlr-randr and MARSHMALLOW_COMPOSITOR_BIN"]
fn headless_auto_rotate_turns_the_compositor_output() {
    let compositor = env::var("MARSHMALLOW_COMPOSITOR_BIN").expect("MARSHMALLOW_COMPOSITOR_BIN");
    let wlr_randr = ["/usr/bin/wlr-randr", "/usr/local/bin/wlr-randr"]
        .into_iter()
        .find(|path| fs::metadata(path).is_ok())
        .expect("wlr-randr is not installed");
    run(async {
        let session = Session::new("headless");
        let tool = session.0.join("wlr-randr");
        fs::write(&tool, WLR_RANDR_RENAME).unwrap();
        let socket = "wayland-rotate";
        fs::create_dir(session.0.join("marshmallow")).unwrap();
        let mut server = Process(
            Command::new(&compositor)
                .args(["--backend", "headless", "--no-autostart", "--socket", socket])
                .env("XDG_RUNTIME_DIR", &session.0)
                .env("XDG_CONFIG_HOME", &session.0)
                .env_remove("WAYLAND_DISPLAY")
                .env_remove("WAYLAND_SOCKET")
                .stdin(Stdio::null())
                .stdout(Stdio::null())
                .spawn()
                .unwrap(),
        );
        until("the compositor socket", || {
            assert!(matches!(server.0.try_wait(), Ok(None)), "compositor exited early");
            session.0.join(socket).exists()
        })
        .await;
        assert_eq!(real_transform(wlr_randr, &session, socket), "normal");

        let (control, _probes) = session.supervisor();
        let bus = Bus::start(true, "normal").await;
        let mut cmd = session.daemon(&bus.address);
        cmd.env("MARSHMALLOW_SESSION_CONTROL", &control)
            .env("WAYLAND_DISPLAY", socket)
            .env("MM_REAL_WLR_RANDR", wlr_randr);
        let mut helper = Helper::spawn(cmd);
        assert_eq!(helper.record().await, json!({"state": "locked"}));
        helper.send("unlock");
        assert_eq!(helper.record().await, json!({"state": "watching"}));

        bus.change(true, "left-up").await;
        assert_eq!(helper.record().await, json!({"state": "rotated", "output": "eDP-1", "rotation": "90"}));
        assert_eq!(real_transform(wlr_randr, &session, socket), "90");

        helper.send("lock");
        assert_eq!(helper.record().await, json!({"state": "locked"}));
        let reads = bus.change(true, "bottom-up").await;
        bus.handled(reads).await;
        assert_eq!(real_transform(wlr_randr, &session, socket), "90");

        helper.send("unlock");
        assert_eq!(helper.record().await, json!({"state": "watching"}));
        assert_eq!(helper.record().await, json!({"state": "rotated", "output": "eDP-1", "rotation": "180"}));
        assert_eq!(real_transform(wlr_randr, &session, socket), "180");
        assert_eq!(session.writes(), 2);

        helper.finish().await;
    });
}
