// SPDX-License-Identifier: GPL-3.0-or-later
//! A touchpad through a real evdev device, udev and libinput in the
//! two-screen guest.
//!
//! The gesture tests elsewhere hand the compositor ready-made swipe events.
//! Here a uinput fake made by `tests/uinput-devices.py` only lands fingers on
//! a pad and moves them. libinput has to make pointer motion, scrolling and
//! swipes of that, and the compositor has to act on them: one finger moves
//! the pointer, two fingers scroll the surface under it, and three- and
//! four-finger swipes change the workspace and open and close the overview.
//!
//! The module is a child of `keyboard_pointer` so that it can use that
//! test's client, rig and helper process as they are. Unlike that test it
//! runs with the default settings, so the checks are about direction and
//! order, not about exact distances.

use super::*;

/// The workspace changes the compositor reports to an IPC subscriber, in
/// order. It reports a change when it happens, so `seen` is the whole
/// history since the subscription.
struct WorkspaceChanges {
    lines: Receiver<String>,
    seen: Vec<u32>,
}

impl WorkspaceChanges {
    fn subscribe(compositor: &Compositor) -> Self {
        let path = compositor
            .runtime_dir
            .join(format!("marshmallow-compositor-{SOCKET}.sock"));
        let mut stream = UnixStream::connect(&path).expect("connect to compositor IPC");
        std::io::Write::write_all(&mut stream, b"subscribe\n").expect("subscribe to IPC events");
        let (sender, lines) = mpsc::channel();
        thread::spawn(move || {
            for line in std::io::BufRead::lines(BufReader::new(stream)) {
                let Ok(line) = line else { break };
                eprintln!("ipc: {line}");
                if sender.send(line).is_err() {
                    break;
                }
            }
        });
        let reply = lines
            .recv_timeout(TIMEOUT)
            .expect("the subscription's reply");
        assert!(
            reply.contains("\"subscribed\":true"),
            "unexpected subscription reply: {reply}"
        );
        Self {
            lines,
            seen: Vec::new(),
        }
    }

    /// Waits for the next workspace change and returns the new workspace.
    fn next(&mut self, what: &str) -> u32 {
        let deadline = Instant::now() + TIMEOUT;
        loop {
            let left = deadline.saturating_duration_since(Instant::now());
            let line = self.lines.recv_timeout(left).unwrap_or_else(|err| {
                panic!(
                    "no workspace change after {what}: {err}; changes so far: {:?}",
                    self.seen
                )
            });
            let Some(rest) = line.strip_prefix("{\"event\":\"workspace\",\"workspace\":") else {
                continue;
            };
            let workspace = rest
                .trim_end_matches('}')
                .parse()
                .unwrap_or_else(|_| panic!("unexpected workspace event {line}"));
            self.seen.push(workspace);
            return workspace;
        }
    }
}

/// The sign of the first vertical scroll in `events` that is not zero.
fn scroll_sign(events: &[Ptr]) -> Option<f64> {
    events.iter().find_map(|event| match event {
        Ptr::Scroll(value) if *value != 0.0 => Some(value.signum()),
        _ => None,
    })
}

#[test]
#[ignore = "requires a seat daemon on an active VT, a DRM device with two connected displays, /dev/uinput and udev"]
fn native_touchpad_moves_scrolls_and_swipes() {
    let device = std::env::var("MARSHMALLOW_TEST_NATIVE_DEVICE").expect("set DRM primary node");
    let render = std::env::var("MARSHMALLOW_TEST_RENDER_NODE").expect("set render node");
    let dir = std::env::temp_dir().join(format!("mm-touchpad-files-{}", std::process::id()));
    let _ = fs::remove_dir_all(&dir);
    fs::create_dir_all(&dir).expect("test directory");
    let log = dir.join("compositor.log");
    let _dump = LogOnPanic(log.clone());
    let config = dir.join("compositor.toml");
    // An empty file: every setting, the input ones too, is the default a
    // session without a config file has.
    fs::write(&config, "").expect("write config");
    let config_arg = config.to_string_lossy().into_owned();
    let compositor = Compositor::start(
        &[
            "--native-output",
            &device,
            "auto",
            "--headless-gles",
            "--render-node",
            &render,
            "--input-auto",
            "--native-resume",
            "--config",
            &config_arg,
            "--exit-after",
            "300",
        ],
        &log,
    );
    let stream =
        UnixStream::connect(compositor.runtime_dir.join(SOCKET)).expect("connect to compositor");
    let connection = Connection::from_socket(stream).expect("wayland connection");
    let queue = connection.new_event_queue();
    let qh = queue.handle();
    connection.display().get_registry(&qh, ());
    let mut rig = Rig {
        queue,
        client: SeatClient {
            shm_dir: compositor.runtime_dir.clone(),
            ..SeatClient::default()
        },
        log: log.clone(),
    };
    rig.wait("two named wl_outputs with modes and a pointer", |c| {
        c.output_names.len() == 2 && c.output_modes.len() == 2 && c.pointer.is_some()
    });
    rig.wait_for_log_line(CONNECTED);

    // A window. The compositor opens its overview only when there is one.
    let window = rig
        .client
        .compositor
        .as_ref()
        .expect("wl_compositor")
        .create_surface(&qh, ());
    let xdg_surface = rig
        .client
        .wm_base
        .as_ref()
        .expect("xdg_wm_base")
        .get_xdg_surface(&window, &qh, ());
    let toplevel = xdg_surface.get_toplevel(&qh, ());
    toplevel.set_title("touchpad".into());
    window.commit();
    rig.wait("the window's first configure", |c| c.xdg_configured);
    let buffer = rig.client.buffer(&qh, 320, 240);
    window.attach(Some(&buffer), 0, 0);
    window.damage_buffer(0, 0, 320, 240);
    window.commit();
    let window_id = window.id().protocol_id();
    rig.wait("the window on one display", |c| {
        c.on_outputs(window_id).len() == 1
    });

    // Both displays are covered, so wherever the pointer is, it is over a
    // surface of this client.
    let names: Vec<String> = rig.client.output_names.values().cloned().collect();
    let covers: Vec<Screen> = names.iter().map(|name| rig.screen(name)).collect();
    let cover_ids: BTreeSet<u32> = covers.iter().map(|screen| screen.cover.id()).collect();

    // The helper refuses a pad that udev did not tag as a touchpad, and the
    // compositor has to announce it.
    let mut pad = rig.plug(&["pad=touchpad"]);

    // One finger moves the pointer and two fingers scroll. The scroll is
    // also the sign that the motion before it has arrived: one device's
    // events reach the client in order.
    rig.client.pointer_events.clear();
    pad.run("pad stroke 1 0.10 0.05");
    pad.run("pad stroke 2 0 0.2");
    rig.wait("a scroll after two fingers moved down the pad", |c| {
        scroll_sign(&c.pointer_events).is_some()
    });
    let down = scroll_sign(&rig.client.pointer_events).expect("a scroll event");
    assert_eq!(
        down, 1.0,
        "fingers moving down the pad must scroll down: natural scrolling is off by default"
    );
    let (first_surface, first_x, _) = rig
        .client
        .pointer_at
        .expect("one finger moving on the pad puts the pointer over a cover");
    assert!(
        cover_ids.contains(&first_surface),
        "the pointer is over surface {first_surface}, not a cover"
    );

    // The finger now moves left, twice as far, and the fingers scroll the
    // other way. A scroll with the other sign can only come from this
    // second stroke.
    pad.run("pad stroke 1 -0.20 0");
    pad.run("pad stroke 2 0 -0.2");
    rig.wait("a scroll the other way after two fingers moved up the pad", |c| {
        c.pointer_events
            .iter()
            .any(|event| matches!(event, Ptr::Scroll(value) if *value != 0.0 && value.signum() == -down))
    });
    let (second_surface, second_x, _) = rig
        .client
        .pointer_at
        .expect("the pointer is still over a cover");
    assert!(
        cover_ids.contains(&second_surface),
        "the pointer is over surface {second_surface}, not a cover"
    );
    assert!(
        second_surface != first_surface || second_x < first_x - 1.0,
        "a finger moving left must move the pointer left: x {first_x} -> {second_x}"
    );

    // Three- and four-finger swipes. A swipe to the left goes to the next
    // workspace, a swipe to the right to the one before.
    let workspaces = compositor.ipc("workspaces");
    assert!(
        workspaces.contains("{\"number\":1,\"active\":true"),
        "the session does not start on workspace 1: {workspaces}"
    );
    let mut changes = WorkspaceChanges::subscribe(&compositor);
    pad.run("pad stroke 4 -0.25 0");
    assert_eq!(changes.next("a four-finger swipe left"), 2);
    pad.run("pad stroke 4 -0.25 0");
    assert_eq!(changes.next("a second four-finger swipe left"), 3);
    pad.run("pad stroke 4 0.25 0");
    assert_eq!(changes.next("a four-finger swipe right"), 2);
    pad.run("pad stroke 4 0.25 0");
    assert_eq!(changes.next("a second four-finger swipe right"), 1);
    // There is no workspace before the first one. This swipe must change
    // nothing, which the next change shows: it has to be 1 to 2.
    pad.run("pad stroke 4 0.25 0");
    pad.run("pad stroke 3 -0.25 0");
    assert_eq!(
        changes.next("a swipe right on the first workspace and a three-finger swipe left"),
        2
    );
    pad.run("pad stroke 3 0.25 0");
    assert_eq!(changes.next("a three-finger swipe right"), 1);
    pad.run("pad stroke 4 -0.25 0");
    assert_eq!(changes.next("a four-finger swipe left"), 2);

    // The overview. A swipe up opens it, and while it is open a swipe to
    // the side changes no workspace; a swipe down closes it again. The IPC
    // does not say whether the overview is open, so the next change shows
    // it: from workspace 2, the swipe left inside the overview is ignored
    // and the swipe right after closing it goes to 1. Without the overview
    // the swipe left would have gone to 3 first, and with the overview
    // still open no change would come at all.
    pad.run("pad stroke 4 0 -0.3");
    pad.run("pad stroke 4 -0.25 0");
    pad.run("pad stroke 4 0 0.3");
    pad.run("pad stroke 4 0.25 0");
    assert_eq!(
        changes.next("opening the overview, a swipe left in it, closing it and a swipe right"),
        1
    );
    // One more change closes the history: nothing else happened in between.
    pad.run("pad stroke 4 -0.25 0");
    assert_eq!(changes.next("a last four-finger swipe left"), 2);
    assert_eq!(changes.seen, [2, 3, 2, 1, 2, 1, 2, 1, 2]);
    let workspaces = compositor.ipc("workspaces");
    assert!(
        workspaces.contains("{\"number\":2,\"active\":true"),
        "workspace 2 is not the active one at the end: {workspaces}"
    );

    let status = pad.finish().expect("the uinput helper exits");
    assert!(status.success(), "uinput helper: {status}");
    for screen in covers {
        screen.cover.destroy();
    }
    toplevel.destroy();
    xdg_surface.destroy();
    window.destroy();
    rig.queue
        .roundtrip(&mut rig.client)
        .expect("final roundtrip");
    drop(compositor);
    let _ = fs::remove_dir_all(&dir);
}
