// SPDX-License-Identifier: GPL-3.0-or-later
//! System sleep cases beyond the plain wake in
//! `native_session_survives_vt_switches_lock_hotplug_and_sleep`: a display
//! unplugged and plugged back while the system sleeps (no hotplug event,
//! only the wake), a sleep that happens while the session's VT is away,
//! and a real kernel freeze of user space between the two logind signals.
//!
//! CI runs it in the QEMU guest of `tests/native-session-vm.sh`, which
//! exports the DRM debugfs state of the device as `MM_VM_STATE`. logind is
//! the fake on a private bus; the kernel freeze is the `pm_test=freezer`
//! step (processes only, no device suspends), and only where the guest
//! kernel offers it.
#![cfg(feature = "native-session")]

use super::*;

const SLEEPING: &str = "system is going to sleep";
const REFRESHED: &str = "outputs refreshed after system sleep";
const REFRESHED_ONE: &str = "outputs refreshed after system sleep outputs=1";
const REFRESHED_NONE: &str = "outputs refreshed after system sleep outputs=0";
const DISCONNECTED: &str = "primary display disconnected";
const RECONNECTED: &str = "primary display reconnected";
const REFRESH_FAILED: &str = "after system sleep failed";
const SUSPENDED: &str = "native session suspended";
const RESUMED: &str = "native session resumed with fresh KMS buffers";

/// The exit status of the guest's `freeze` action when the kernel offers no
/// freezer test (`/sys/power/state` without `freeze`, or no `pm_test`).
const FREEZE_UNAVAILABLE: i32 = 77;

fn log_count(log: &Path, needle: &str) -> usize {
    fs::read_to_string(log)
        .unwrap_or_default()
        .matches(needle)
        .count()
}

/// Keeps the connection serviced for `duration` and asserts that the log
/// did not gain `needle` meanwhile.
fn assert_log_stays(
    queue: &mut EventQueue<Client>,
    client: &mut Client,
    log: &Path,
    needle: &str,
    duration: Duration,
    why: &str,
) {
    let before = log_count(log, needle);
    let deadline = Instant::now() + duration;
    while Instant::now() < deadline {
        queue.roundtrip(client).expect("compositor connection");
        thread::sleep(Duration::from_millis(20));
    }
    assert_eq!(log_count(log, needle), before, "{why}");
}

/// What the DRM debugfs state says about the device's CRTCs and planes.
#[derive(Debug, Default)]
struct Scanout {
    /// Some CRTC is active.
    active: bool,
    /// A plane bound to a CRTC shows a framebuffer the compositor made.
    compositor_framebuffer: bool,
    /// A plane bound to a CRTC shows a framebuffer someone else made (the
    /// console's).
    foreign_framebuffer: bool,
}

/// Reads the device's atomic state from debugfs. Unlike the shared helper,
/// this test is only meaningful with the state at hand, so it insists on it.
fn scanout() -> Scanout {
    let path = std::env::var("MM_VM_STATE").expect("MM_VM_STATE names the DRM debugfs state file");
    let state = fs::read_to_string(&path).expect("read the DRM debugfs state");
    let mut scanout = Scanout::default();
    // Blocks start at an unindented `kind[id]: name` line.
    let mut kind = "";
    let mut plane_bound = false;
    for line in state.lines() {
        if !line.starts_with(char::is_whitespace) {
            kind = line.split('[').next().unwrap_or("");
            plane_bound = false;
            continue;
        }
        let line = line.trim();
        match kind {
            "crtc" if line == "active=1" => scanout.active = true,
            "plane" if line.starts_with("crtc=") => plane_bound = line != "crtc=(null)",
            "plane" if plane_bound && line.starts_with("allocated by") => {
                if line.contains("marshmallow") {
                    scanout.compositor_framebuffer = true;
                } else {
                    scanout.foreign_framebuffer = true;
                }
            }
            _ => {}
        }
    }
    scanout
}

/// The compositor lit the CRTC with its own frame (and nothing else).
fn assert_compositor_scanout(why: &str) {
    let scanout = scanout();
    assert!(
        scanout.active && scanout.compositor_framebuffer && !scanout.foreign_framebuffer,
        "{why}: {scanout:?}"
    );
}

/// Presents one frame with a frame callback and waits for both, so a stuck
/// frame timer shows up as well as a stuck page flip.
fn present_and_wait(
    queue: &mut EventQueue<Client>,
    client: &mut Client,
    surface: &WlSurface,
    argb: u32,
    what: &str,
) {
    let qh = queue.handle();
    let presented = client.presentation_sequences.len();
    let callbacks = client.frame_callbacks;
    let _callback = surface.frame(&qh, ());
    present_color(queue, client, surface, (320, 240), argb);
    wait_until(queue, client, what, |c| {
        c.presentation_sequences.len() > presented && c.frame_callbacks > callbacks
    });
}

/// Freezes user space through the kernel's freezer test. Returns whether
/// the freeze really ran; `false` means this kernel does not offer it.
fn kernel_freeze() -> bool {
    let helper =
        std::env::var("MARSHMALLOW_TEST_NATIVE_CONTROL").expect("set native control helper");
    let status = Command::new(&helper)
        .arg("freeze")
        .status()
        .expect("run native control helper");
    match status.code() {
        Some(0) => true,
        Some(FREEZE_UNAVAILABLE) => false,
        _ => panic!("native control freeze failed: {status}"),
    }
}

/// Wake handling for what can happen while the system sleeps: displays
/// unplugged or plugged back without a hotplug event, a sleep while the VT
/// is away, and user space really frozen between the two signals.
#[test]
#[ignore = "requires a seat daemon on an active VT, a test DRM device, its debugfs state and MARSHMALLOW_TEST_NATIVE_CONTROL"]
fn native_session_wake_handles_quiet_hotplug_vt_switch_and_freeze() {
    let device = std::env::var("MARSHMALLOW_TEST_NATIVE_DEVICE").expect("set DRM primary node");
    let connector =
        std::env::var("MARSHMALLOW_TEST_NATIVE_CONNECTOR").expect("set native connector");
    let render = std::env::var("MARSHMALLOW_TEST_RENDER_NODE").expect("set render node");
    let log =
        std::env::temp_dir().join(format!("mm-native-sleep-extras-{}.log", std::process::id()));
    let _dump = LogOnPanic(log.clone());
    let logind = FakeLogind::start();
    let compositor = Compositor::start_logged(
        &[
            "--native-output",
            &device,
            &connector,
            "--headless-gles",
            "--render-node",
            &render,
            "--native-resume",
            "--exit-after",
            "300",
        ],
        &log,
    );
    let (_connection, mut queue, mut client) = compositor.connect();
    let qh = queue.handle();
    let window = create_toplevel(&client, &qh, "native sleep");
    map_toplevel(&mut queue, &mut client, &window, (320, 240), 0xff_ff_00_00);
    present_and_wait(
        &mut queue,
        &mut client,
        &window.surface,
        0xff_00_ff_00,
        "start-up presentation",
    );
    assert_compositor_scanout("the compositor does not scan out after start-up");
    // Every wake below is counted, so a duplicate or a lost one shows up.
    let mut sleeps = 0;
    let mut wakes = 0;

    // 1. The display is unplugged while the system sleeps. Nothing sends a
    //    hotplug event (the connector is forced off without one), so only
    //    the probe after the wake can notice: the output is turned off and
    //    the session stays.
    settle_feedback(&mut queue, &mut client);
    logind.prepare_for_sleep(true);
    sleeps += 1;
    wait_for_log(&mut queue, &mut client, &log, SLEEPING, sleeps);
    native_control("unplug-quiet");
    assert_log_stays(
        &mut queue,
        &mut client,
        &log,
        DISCONNECTED,
        Duration::from_millis(800),
        "the unplug was noticed before the wake: the harness must not send a hotplug event",
    );
    logind.prepare_for_sleep(false);
    wakes += 1;
    wait_for_log(&mut queue, &mut client, &log, REFRESHED, wakes);
    wait_for_log(&mut queue, &mut client, &log, DISCONNECTED, 1);
    present_color(
        &mut queue,
        &mut client,
        &window.surface,
        (320, 240),
        0xff_ff_00_ff,
    );
    assert_nothing_presented(
        &mut queue,
        &mut client,
        Duration::from_millis(800),
        "presented after waking without a display",
    );
    let dark = scanout();
    assert!(
        !dark.active,
        "the CRTC stayed lit after waking without a display: {dark:?}"
    );

    // 2. The display comes back during the next sleep, again without a
    //    hotplug event. The wake leaves the dark output alone (no modeset
    //    for a parked output) and the probe lights it again. The frame
    //    committed while dark may still wait for the display, so the
    //    feedback is not settled here.
    logind.prepare_for_sleep(true);
    sleeps += 1;
    wait_for_log(&mut queue, &mut client, &log, SLEEPING, sleeps);
    native_control("replug-quiet");
    assert_log_stays(
        &mut queue,
        &mut client,
        &log,
        RECONNECTED,
        Duration::from_millis(800),
        "the replug was noticed before the wake: the harness must not send a hotplug event",
    );
    let still_dark = scanout();
    assert!(
        !still_dark.active,
        "the CRTC was lit before the wake: {still_dark:?}"
    );
    logind.prepare_for_sleep(false);
    wakes += 1;
    wait_for_log(&mut queue, &mut client, &log, REFRESHED_NONE, 1);
    wait_for_log(&mut queue, &mut client, &log, RECONNECTED, 1);
    present_and_wait(
        &mut queue,
        &mut client,
        &window.surface,
        0xff_00_00_ff,
        "presentation after a quiet replug",
    );
    // The CRTC was dark until the wake and no one but the compositor got a
    // hotplug event, so an active CRTC with the compositor's frame means the
    // wake lit it again.
    assert_compositor_scanout("the compositor does not scan out after a quiet replug");

    // 3. The system sleeps while the session's VT is away. The wake must not
    //    touch the device (the session is not the DRM master then); the
    //    return to the VT rebuilds the outputs as usual.
    settle_feedback(&mut queue, &mut client);
    native_control("vt-away");
    wait_for_log(&mut queue, &mut client, &log, SUSPENDED, 1);
    logind.prepare_for_sleep(true);
    logind.prepare_for_sleep(false);
    present_color(
        &mut queue,
        &mut client,
        &window.surface,
        (320, 240),
        0xff_ff_ff_00,
    );
    assert_nothing_presented(
        &mut queue,
        &mut client,
        Duration::from_millis(800),
        "presented while the VT was away",
    );
    let away = scanout();
    assert!(
        away.foreign_framebuffer && !away.compositor_framebuffer,
        "the compositor touched the CRTC during a sleep while the VT was away: {away:?}"
    );
    native_control("vt-back");
    wait_for_log(&mut queue, &mut client, &log, RESUMED, 1);
    present_and_wait(
        &mut queue,
        &mut client,
        &window.surface,
        0xff_00_ff_ff,
        "presentation after VT return",
    );
    assert_compositor_scanout("the compositor does not scan out after the VT return");
    // A sleep after the return is handled once and normally. Signals are
    // handled in order, so once its lines are there, the two sent while
    // away were handled too: they must not have counted.
    settle_feedback(&mut queue, &mut client);
    let refreshed_one = log_count(&log, REFRESHED_ONE);
    logind.prepare_for_sleep(true);
    sleeps += 1;
    wait_for_log(&mut queue, &mut client, &log, SLEEPING, sleeps);
    logind.prepare_for_sleep(false);
    wakes += 1;
    wait_for_log(&mut queue, &mut client, &log, REFRESHED, wakes);
    assert_eq!(
        log_count(&log, SLEEPING),
        sleeps,
        "a sleep while the VT was away was handled"
    );
    assert_eq!(
        log_count(&log, REFRESHED),
        wakes,
        "a wake while the VT was away refreshed the outputs"
    );
    assert_eq!(
        log_count(&log, REFRESHED_ONE),
        refreshed_one + 1,
        "the wake after the VT return did not refresh the output"
    );
    present_and_wait(
        &mut queue,
        &mut client,
        &window.surface,
        0xff_80_40_20,
        "presentation after a sleep",
    );
    assert_compositor_scanout("the compositor does not scan out after a sleep");

    // 4. User space really frozen between the two signals, where the guest
    //    kernel offers the freezer test: the compositor, the seat daemon and
    //    the client stop for seconds and carry on after the thaw.
    settle_feedback(&mut queue, &mut client);
    let refreshed_one = log_count(&log, REFRESHED_ONE);
    logind.prepare_for_sleep(true);
    sleeps += 1;
    wait_for_log(&mut queue, &mut client, &log, SLEEPING, sleeps);
    let froze = kernel_freeze();
    if froze {
        eprintln!(
            "sleep-extras: the kernel froze user space between the sleep signals (pm_test=freezer)"
        );
    } else {
        eprintln!(
            "sleep-extras: NOT VERIFIED on this kernel: no freezer test (freeze state or pm_test missing); only the signals were sent"
        );
    }
    logind.prepare_for_sleep(false);
    wakes += 1;
    wait_for_log(
        &mut queue,
        &mut client,
        &log,
        REFRESHED_ONE,
        refreshed_one + 1,
    );
    for (index, color) in [0xff_10_20_30, 0xff_30_20_10, 0xff_20_30_10]
        .into_iter()
        .enumerate()
    {
        present_and_wait(
            &mut queue,
            &mut client,
            &window.surface,
            color,
            &format!("presentation {} after the freeze", index + 1),
        );
    }
    assert_compositor_scanout("the compositor does not scan out after the freeze");

    settle_feedback(&mut queue, &mut client);
    assert_eq!(
        log_count(&log, SLEEPING),
        sleeps,
        "a sleep was handled twice"
    );
    assert_eq!(
        log_count(&log, REFRESHED),
        wakes,
        "a wake was handled twice or lost"
    );
    assert_eq!(
        log_count(&log, DISCONNECTED),
        1,
        "the display was lost again"
    );
    assert_eq!(
        log_count(&log, REFRESH_FAILED),
        0,
        "refreshing an output after a wake failed"
    );
    // Not asserted yet: a wake should not cost a KMS fault. Today the first
    // page flip after the wake's non-blocking modeset can meet that commit
    // still in flight; the kernel answers EBUSY, `rendering failed` is
    // logged and the output goes through one fault retry (50 ms, another
    // modeset) before it presents again. The frame still arrives, which is
    // what the waits above check.
    assert!(
        client
            .presentation_sequences
            .windows(2)
            .all(|pair| pair[0] < pair[1]),
        "presentation sequence went backwards"
    );
    eprintln!(
        "sleep-extras: done; real freeze {}",
        if froze { "ran" } else { "unavailable" }
    );
    drop(compositor);
    drop(logind);
    let _ = fs::remove_file(&log);
}
