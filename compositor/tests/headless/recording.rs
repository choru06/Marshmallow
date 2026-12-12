// SPDX-License-Identifier: GPL-3.0-or-later
//! Recording and locked-session capture integration tests.

use super::*;
use std::io::{BufRead as _, BufReader};

#[test]
fn screenshot_of_locked_session_does_not_expose_desktop() {
    let dir = std::env::temp_dir().join(format!("mm-compositor-locked-shot-{}-{}", std::process::id(), NEXT_ID.fetch_add(1, Ordering::SeqCst)));
    fs::create_dir(&dir).expect("private screenshot dir");
    fs::set_permissions(&dir, fs::Permissions::from_mode(0o700)).expect("chmod");
    let path = dir.join("shot.png");
    let path_arg = path.to_string_lossy().into_owned();
    let mut compositor = Compositor::start(&["--screenshot", &path_arg, "--screenshot-after", "3", "--exit-after", "4"]);
    let (_connection, mut queue, mut client) = compositor.connect();
    let qh = queue.handle();
    let _lock = Client::global(&client.lock_manager, "ext_session_lock_manager_v1").lock(&qh, ());
    wait_until(&mut queue, &mut client, "locked event", |c| c.locked);
    assert!(!path.exists(), "lock must precede capture");
    let deadline = Instant::now() + TIMEOUT;
    loop {
        if let Some(status) = compositor.child.try_wait().expect("wait for compositor") {
            assert!(status.success(), "compositor must exit normally");
            break;
        }
        assert!(Instant::now() < deadline, "compositor did not exit");
        thread::sleep(Duration::from_millis(50));
    }
    let image = read_png(&path);
    assert_eq!(image.pixel(image.width / 2, image.height / 2), [0, 0, 0, 255]);
    assert_eq!(image.pixel(10, 10), [0, 0, 0, 255]);
    fs::remove_dir_all(&dir).expect("cleanup");
}

#[test]
fn record_control_rearms_after_silent_peer_timeout_and_disconnect() {
    let compositor = Compositor::start(&["--record-control"]);
    let path = compositor.runtime_dir.join("marshmallow-record-wayland-test.sock");
    let deadline = Instant::now() + TIMEOUT;
    while !path.exists() {
        assert!(Instant::now() < deadline);
        thread::sleep(Duration::from_millis(10));
    }
    let connect = || {
        let stream = UnixStream::connect(&path).unwrap();
        stream.set_read_timeout(Some(Duration::from_secs(5))).unwrap();
        BufReader::new(stream)
    };
    let mut silent = connect();
    let mut queued = connect();
    queued.get_mut().write_all(b"R").unwrap();
    let mut line = String::new();
    silent.read_line(&mut line).unwrap();
    assert_eq!(line, "cancelled\n");
    line.clear();
    queued.read_line(&mut line).unwrap();
    assert_eq!(line, "selecting\n");
    drop(queued);
    let mut next = connect();
    next.get_mut().write_all(b"R").unwrap();
    line.clear();
    next.read_line(&mut line).unwrap();
    assert_eq!(line, "selecting\n");
    next.get_mut().write_all(b"A").unwrap();
    line.clear();
    next.read_line(&mut line).unwrap();
    assert_eq!(line, "cancelled\n");
}

#[test]
#[ignore = "manual Linux idle measurement with /proc, no other clients"]
fn record_control_does_not_poll_an_idle_session() {
    let compositor = Compositor::start(&["--record-control"]);
    let path = compositor.runtime_dir.join("marshmallow-record-wayland-test.sock");
    let status = format!("/proc/{}/status", compositor.child.id());
    let switches = || fs::read_to_string(&status).unwrap().lines()
        .find_map(|line| line.strip_prefix("voluntary_ctxt_switches:"))
        .unwrap().trim().parse::<u64>().unwrap();
    let check = || {
        thread::sleep(Duration::from_millis(250));
        let before = switches();
        thread::sleep(Duration::from_secs(1));
        let delta = switches() - before;
        assert!(delta < 25, "idle compositor slept {delta} times in one second");
    };
    check();
    let mut peer = BufReader::new(UnixStream::connect(path).unwrap());
    peer.get_mut().set_read_timeout(Some(Duration::from_secs(3))).unwrap();
    peer.get_mut().write_all(b"R").unwrap();
    let mut line = String::new();
    peer.read_line(&mut line).unwrap();
    assert_eq!(line, "selecting\n");
    check();
    drop(peer);
    check();
}

#[test]
fn native_recording_control_excludes_portal_and_releases_on_cancel() {
    let compositor = Compositor::start(&["--record-control"]);
    let path = compositor.runtime_dir.join("marshmallow-record-wayland-test.sock");
    let lock_path = compositor.runtime_dir.join("marshmallow-record.lock");
    let deadline = Instant::now() + TIMEOUT;
    while !path.exists() {
        assert!(Instant::now() < deadline, "record control socket unavailable");
        thread::sleep(Duration::from_millis(20));
    }
    let mut lock = Command::new("flock")
        .args(["-x", lock_path.to_str().unwrap(), "sh", "-c", "echo locked; read release"])
        .stdin(Stdio::piped()).stdout(Stdio::piped()).spawn().expect("start portal lease");
    let mut ready = String::new();
    BufReader::new(lock.stdout.take().unwrap()).read_line(&mut ready).unwrap();
    assert_eq!(ready, "locked\n");
    fs::set_permissions(&lock_path, fs::Permissions::from_mode(0o600)).unwrap();
    let lease_available = || Command::new("flock")
        .args(["-n", "-x", lock_path.to_str().unwrap(), "true"])
        .status().expect("probe lease").success();
    let request = || {
        let mut stream = UnixStream::connect(&path).unwrap();
        stream.set_read_timeout(Some(Duration::from_secs(2))).unwrap();
        stream.write_all(b"R").unwrap();
        let mut reader = BufReader::new(stream.try_clone().unwrap());
        let mut line = String::new();
        reader.read_line(&mut line).unwrap();
        (stream, reader, line)
    };
    let (_, _, line) = request();
    assert_eq!(line, "error\n", "portal lease prevents pending consent");
    lock.stdin.take().unwrap().write_all(b"release\n").unwrap();
    assert!(lock.wait().unwrap().success());
    let (mut stream, mut reader, line) = request();
    assert_eq!(line, "selecting\n");
    assert!(!lease_available());
    stream.write_all(b"S").unwrap();
    let mut line = String::new();
    reader.read_line(&mut line).unwrap();
    assert_eq!(line, "cancelled\n");
    line.clear();
    assert_eq!(reader.read_line(&mut line).unwrap(), 0);
    // Socket EOF and dropping the lease descriptor are separate operations.
    let deadline = Instant::now() + TIMEOUT;
    while !lease_available() {
        assert!(Instant::now() < deadline, "cancelled request retained the lease");
        thread::sleep(Duration::from_millis(20));
    }
    assert!(lock_path.exists());
}

#[test]
fn native_recording_control_never_starts_without_keyboard_approval() {
    let compositor = Compositor::start(&["--record-control"]);
    let path = compositor.runtime_dir.join("marshmallow-record-wayland-test.sock");
    let deadline = Instant::now() + TIMEOUT;
    while !path.exists() {
        assert!(Instant::now() < deadline, "record control socket unavailable");
        thread::sleep(Duration::from_millis(20));
    }
    assert_eq!(fs::metadata(&path).unwrap().permissions().mode() & 0o777, 0o600);
    let mut stream = UnixStream::connect(&path).unwrap();
    stream.set_read_timeout(Some(Duration::from_secs(2))).unwrap();
    stream.write_all(b"R").unwrap();
    let mut reader = BufReader::new(stream.try_clone().unwrap());
    let mut line = String::new();
    reader.read_line(&mut line).unwrap();
    assert_eq!(line, "selecting\n");
    // R cannot confirm its own request; an invalid repeated request must
    // terminate the lease rather than start the encoder.
    stream.write_all(b"R").unwrap();
    line.clear();
    reader.read_line(&mut line).unwrap();
    assert_eq!(line, "error\n");

    let mut stream = UnixStream::connect(&path).unwrap();
    stream.set_read_timeout(Some(Duration::from_secs(2))).unwrap();
    stream.write_all(b"R").unwrap();
    let mut reader = BufReader::new(stream.try_clone().unwrap());
    line.clear();
    reader.read_line(&mut line).unwrap();
    assert_eq!(line, "selecting\n");
    let (_connection, mut queue, mut client) = compositor.connect();
    let qh = queue.handle();
    let lock = Client::global(&client.lock_manager, "ext_session_lock_manager_v1").lock(&qh, ());
    wait_until(&mut queue, &mut client, "locked event", |c| c.locked);
    line.clear();
    reader.read_line(&mut line).unwrap();
    assert_eq!(line, "cancelled\n");
    lock.unlock_and_destroy();
    queue.roundtrip(&mut client).expect("unlock");
    line.clear();
    assert_eq!(reader.read_line(&mut line).unwrap(), 0);
}

#[test]
fn native_recording_produces_a_playable_video() {
    let dir = std::env::temp_dir().join(format!("mm-compositor-record-{}-{}", std::process::id(), NEXT_ID.fetch_add(1, Ordering::SeqCst)));
    fs::create_dir(&dir).expect("recording dir");
    fs::set_permissions(&dir, fs::Permissions::from_mode(0o700)).expect("chmod");
    let path = dir.join("shot.webm");
    let path_arg = path.to_string_lossy().into_owned();
    let compositor = Compositor::start(&["--record", &path_arg, "--record-for", "2", "--exit-after", "8"]);
    let (_connection, mut queue, mut client) = compositor.connect();
    let qh = queue.handle();
    let window = create_toplevel(&client, &qh, "recorded window");
    map_toplevel(&mut queue, &mut client, &window, (400, 300), 0xff_ff_00_00);
    queue.roundtrip(&mut client).expect("roundtrip");
    let deadline = Instant::now() + TIMEOUT;
    while !path.exists() {
        assert!(Instant::now() < deadline, "recording was not published");
        thread::sleep(Duration::from_millis(50));
    }
    let probe = Command::new("ffprobe").args([
        "-v", "error", "-select_streams", "v:0", "-count_frames",
        "-show_entries", "stream=codec_name,width,height,nb_read_frames",
        "-of", "default=noprint_wrappers=1", &path_arg,
    ]).output().expect("ffprobe");
    assert!(probe.status.success());
    let output = String::from_utf8(probe.stdout).expect("probe output");
    assert!(output.contains("codec_name=vp8"));
    assert!(output.contains("width=1280"));
    assert!(output.contains("height=800"));
    assert!(output.contains("nb_read_frames=30"));
    assert_eq!(fs::metadata(&path).unwrap().permissions().mode() & 0o777, 0o600);
    assert_eq!(fs::read_dir(&dir).unwrap().count(), 1);
    drop(compositor);
    fs::remove_dir_all(&dir).unwrap();
}

#[test]
fn native_recording_is_discarded_on_lock_even_after_unlock() {
    let dir = std::env::temp_dir().join(format!("mm-compositor-record-lock-{}-{}", std::process::id(), NEXT_ID.fetch_add(1, Ordering::SeqCst)));
    fs::create_dir(&dir).expect("recording dir");
    fs::set_permissions(&dir, fs::Permissions::from_mode(0o700)).expect("chmod");
    let path = dir.join("shot.webm");
    let path_arg = path.to_string_lossy().into_owned();
    let mut compositor = Compositor::start(&["--record", &path_arg, "--record-for", "4", "--exit-after", "6"]);
    let (_connection, mut queue, mut client) = compositor.connect();
    let qh = queue.handle();
    let lock = Client::global(&client.lock_manager, "ext_session_lock_manager_v1").lock(&qh, ());
    wait_until(&mut queue, &mut client, "locked event", |c| c.locked);
    lock.unlock_and_destroy();
    queue.roundtrip(&mut client).expect("unlock");
    let deadline = Instant::now() + TIMEOUT;
    loop {
        if let Some(status) = compositor.child.try_wait().expect("wait for compositor") {
            assert!(status.success());
            break;
        }
        assert!(Instant::now() < deadline, "compositor did not exit");
        thread::sleep(Duration::from_millis(50));
    }
    assert!(!path.exists());
    assert_eq!(fs::read_dir(&dir).unwrap().count(), 0);
    fs::remove_dir_all(&dir).unwrap();
}

