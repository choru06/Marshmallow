// SPDX-License-Identifier: GPL-3.0-or-later
//! Drive the actual nested compositor using a private Xvfb host. Check the
//! host framebuffer so a preview change must have been rendered, and use
//! Wayland configure events to verify the final window size.

use super::*;

const RED: [u8; 3] = [255, 0, 0];
const WHITE: [u8; 3] = [255, 255, 255];
const BLUE: [u8; 3] = [0, 0, 255];
// Probe the white inset of each preview, away from the moving red window.
const CUSTOM_OUTLINE: (u32, u32) = (770, 250);
const EDGE_OUTLINE: (u32, u32) = (642, 80);

fn xdotool(args: &[&str]) -> String {
    let result = Command::new("xdotool")
        .args(args)
        .output()
        .expect("run xdotool");
    assert!(
        result.status.success(),
        "xdotool {args:?}: {}",
        String::from_utf8_lossy(&result.stderr)
    );
    String::from_utf8(result.stdout).unwrap()
}

fn pixel(host_window: &str, (x, y): (u32, u32)) -> [u8; 3] {
    let frame = Command::new("import")
        .args([
            "-window",
            host_window,
            "-crop",
            &format!("1x1+{x}+{y}"),
            "-depth",
            "8",
            "rgb:-",
        ])
        .output()
        .expect("read Xvfb framebuffer with ImageMagick");
    assert!(
        frame.status.success(),
        "read host frame: {:?}",
        frame.stderr
    );
    frame.stdout.try_into().expect("one RGB pixel")
}

fn wait_pixel(host_window: &str, point: (u32, u32), expected: [u8; 3], change: &str) {
    let deadline = Instant::now() + TIMEOUT;
    loop {
        let actual = pixel(host_window, point);
        if actual == expected {
            return;
        }
        assert!(
            Instant::now() < deadline,
            "{change} at {point:?}: expected {expected:?}, got {actual:?}"
        );
        thread::sleep(Duration::from_millis(20));
    }
}

// The default appearance clips floating client corners (12 logical px).
// The middle of each straight edge still identifies the exact rectangular
// footprint. Pair those probes with the adjacent outside pixels and check
// that the corners themselves really are clipped.
fn verify_rounded_footprint(
    host_window: &str,
    (x, y, width, height): (u32, u32, u32, u32),
    (output_width, output_height): (u32, u32),
    color: [u8; 3],
    change: &str,
) {
    let (right, bottom) = (x + width - 1, y + height - 1);
    let (cx, cy) = (x + width / 2, y + height / 2);
    for point in [(x, cy), (right, cy), (cx, y), (cx, bottom)] {
        wait_pixel(host_window, point, color, change);
    }
    let outside = [
        x.checked_sub(1).map(|px| (px, cy)),
        (right + 1 < output_width).then_some((right + 1, cy)),
        y.checked_sub(1).map(|py| (cx, py)),
        (bottom + 1 < output_height).then_some((cx, bottom + 1)),
    ];
    for point in outside.into_iter().flatten() {
        assert_ne!(pixel(host_window, point), color, "{change}: outside at {point:?}");
    }
    for point in [(x, y), (right, y), (x, bottom), (right, bottom)] {
        assert_ne!(pixel(host_window, point), color, "{change}: rounded corner at {point:?}");
    }
}

fn start_nested(setup: impl FnOnce(&Path, &mut Command)) -> (Compositor, String) {
    let compositor = Compositor::start_with(&["--backend", "winit"], |runtime, command| {
        command.env("LIBGL_ALWAYS_SOFTWARE", "1");
        setup(runtime, command);
    });
    let host_window = xdotool(&[
        "search",
        "--sync",
        "--onlyvisible",
        "--name",
        "^Marshmallow compositor \\(nested\\)$",
    ])
    .trim()
    .to_owned();
    assert!(
        !host_window.contains('\n'),
        "expected one nested window on the private display"
    );
    xdotool(&["windowfocus", "--sync", &host_window]);
    (compositor, host_window)
}

fn start_nested_with_manual_config() -> (Compositor, String) {
    start_nested(|runtime, command| {
        let config = runtime.join("compositor.toml");
        fs::write(
            &config,
            r#"
            drag_snap_zones = true
            [keyboard]
            layout = "us"
            [snap_zones]
            tools = [6000, 2500, 10000, 7500]
        "#,
        )
        .expect("write nested compositor configuration");
        command.arg("--config").arg(config);
    })
}

// Exercise the host X11 -> winit -> compositor -> Wayland seat path, not
// just direct State::on_key calls. This runs in the existing private Xvfb job.
#[test]
#[ignore = "requires a private 1280x800x24 Xvfb, xdotool and ImageMagick import"]
fn directional_focus_preserves_geometry_and_respects_shortcut_inhibition() {
    const GREEN: [u8; 3] = [0, 255, 0];
    let (compositor, host_window) = start_nested(|runtime, command| {
        let config = runtime.join("compositor.toml");
        fs::write(&config, r#"
            [keyboard]
            layout = "us"
            [[binding]]
            keys = "Ctrl+Alt+Home"
            action = "place-floating-left"
            [[binding]]
            keys = "Ctrl+Alt+End"
            action = "place-floating-right"
        "#).expect("write spatial focus test configuration");
        command.arg("--config").arg(config);
    });
    let (_connection, mut queue, mut client) = compositor.connect();
    let qh = queue.handle();
    let left = create_toplevel(&client, &qh, "left reference");
    map_toplevel(&mut queue, &mut client, &left, (300, 200), 0xff_ff_00_00);
    wait_until(&mut queue, &mut client, "left window focused", |c| {
        c.keyboard_focus.as_ref() == Some(&left.surface)
    });
    xdotool(&["key", "ctrl+alt+Home"]);
    wait_pixel(&host_window, (10, 310), RED, "left window placed");

    queue.roundtrip(&mut client).expect("drain left window events");
    let right = create_toplevel(&client, &qh, "right editor");
    map_toplevel(&mut queue, &mut client, &right, (300, 200), 0xff_00_ff_00);
    wait_until(&mut queue, &mut client, "right window focused", |c| {
        c.keyboard_focus.as_ref() == Some(&right.surface)
    });
    xdotool(&["key", "ctrl+alt+End"]);
    wait_pixel(&host_window, (990, 310), GREEN, "right window placed");

    // A client with an active inhibitor owns the entire chord.
    let manager = Client::global(&client.shortcuts_inhibit_manager, "keyboard shortcuts inhibitor");
    let seat = Client::global(&client.seat, "wl_seat");
    let inhibitor = manager.inhibit_shortcuts(&right.surface, &seat, &qh, ());
    queue.roundtrip(&mut client).expect("activate shortcut inhibitor");
    client.keyboard_keys.clear();
    xdotool(&["key", "Super_L+Alt_L+h"]);
    wait_until(&mut queue, &mut client, "inhibited chord press and release", |c| {
        c.keyboard_keys.iter().filter(|key| **key == 35).count() >= 2
    });
    assert_eq!(client.keyboard_focus.as_ref(), Some(&right.surface));
    inhibitor.destroy();
    queue.roundtrip(&mut client).expect("remove shortcut inhibitor");

    // After inhibition is removed, both directions work and neither key
    // reaches the app. A later ordinary key is a barrier for queued releases.
    client.keyboard_keys.clear();
    xdotool(&["key", "Super_L+Alt_L+h"]);
    wait_until(&mut queue, &mut client, "directional left focus", |c| {
        c.keyboard_focus.as_ref() == Some(&left.surface)
    });
    xdotool(&["key", "Super_L+Alt_L+l"]);
    wait_until(&mut queue, &mut client, "directional right focus", |c| {
        c.keyboard_focus.as_ref() == Some(&right.surface)
    });
    xdotool(&["key", "a"]);
    wait_until(&mut queue, &mut client, "ordinary key after focus shortcuts", |c| {
        c.keyboard_keys.iter().filter(|key| **key == 30).count() >= 2
    });
    assert!(!client.keyboard_keys.iter().any(|key| [35, 38].contains(key)),
        "handled directional key press and release must not leak to clients");

    // No candidate to the right: do not wrap or steal the application's key.
    client.keyboard_keys.clear();
    xdotool(&["key", "Super_L+Alt_L+l"]);
    wait_until(&mut queue, &mut client, "unhandled edge chord", |c| {
        c.keyboard_keys.iter().filter(|key| **key == 38).count() >= 2
    });
    assert_eq!(client.keyboard_focus.as_ref(), Some(&right.surface));

    // Both original 300x200 footprints and the rounded clips are intact.
    verify_rounded_footprint(
        &host_window, (0, 300, 300, 200), (1280, 800), RED,
        "unchanged left directional focus geometry",
    );
    verify_rounded_footprint(
        &host_window, (980, 300, 300, 200), (1280, 800), GREEN,
        "unchanged right directional focus geometry",
    );
}

fn prepare_drag(
    queue: &mut EventQueue<Client>,
    client: &mut Client,
    host_window: &str,
) -> Toplevel {
    create_bar(queue, client, BAR_HEIGHT, 0xff_00_00_ff);
    let window = create_toplevel(client, &queue.handle(), "shift drag");
    map_toplevel(queue, client, &window, (300, 200), 0xff_ff_00_00);
    wait_until(queue, client, "window keyboard focus", |c| {
        c.keyboard_focus.as_ref() == Some(&window.surface)
    });

    wait_pixel(host_window, (640, 420), RED, "floating window mapped");
    wait_pixel(host_window, (10, 10), BLUE, "exclusive top bar mapped");
    window
}

fn begin_edge_drag(host_window: &str) {
    xdotool(&[
        "mousemove",
        "--window",
        host_window,
        "640",
        "420",
        "keydown",
        "Super_L",
        "mousedown",
        "1",
        "keyup",
        "Super_L",
        "mousemove",
        "--window",
        host_window,
        "1270",
        "420",
    ]);
    wait_pixel(host_window, EDGE_OUTLINE, WHITE, "ordinary edge preview");
}

#[test]
#[ignore = "requires a private 1280x800x24 Xvfb, xdotool and ImageMagick import"]
fn shift_drag_uses_the_saved_editor_profile_and_updates_on_the_next_drag() {
    let (compositor, host_window) = start_nested(|runtime, command| {
        command
            .env("RUST_LOG", "info")
            .stderr(File::create(runtime.join("compositor.log")).expect("capture nested compositor log"));
        let config_dir = runtime.join("marshmallow");
        fs::create_dir(&config_dir).expect("create user config directory");
        fs::write(config_dir.join("compositor.toml"), "[keyboard]\nlayout = \"us\"\n")
            .expect("write default compositor configuration");
        let writer = Path::new(env!("CARGO_MANIFEST_DIR"))
            .join("../companion-shell/snap_zone_profile.py");
        let result = Command::new("python3")
            .arg("-B")
            .arg(writer)
            .arg("save")
            .env("XDG_CONFIG_HOME", runtime)
            .env(
                "MARSHMALLOW_ZONE_DRAFT",
                r#"{"rows":[{"name":"tools","bounds":[6000,2500,10000,7500]}],"revision":"missing"}"#,
            )
            .output()
            .expect("save the snap zone with the shell helper");
        assert!(
            result.status.success() && runtime.join("marshmallow-snap-zones.toml").is_file(),
            "save profile: {result:?}"
        );
    });
    let (_connection, mut queue, mut client) = compositor.connect();
    let window = prepare_drag(&mut queue, &mut client, &host_window);
    begin_edge_drag(&host_window);
    // The custom border probe lies inside the ordinary preview's fill.
    let edge_fill = pixel(&host_window, CUSTOM_OUTLINE);

    xdotool(&["keydown", "Shift_L"]);
    wait_pixel(
        &host_window,
        CUSTOM_OUTLINE,
        WHITE,
        "Shift selects the custom zone",
    );
    xdotool(&["keydown", "Control_L"]);
    wait_pixel(
        &host_window,
        CUSTOM_OUTLINE,
        edge_fill,
        "Shift and Ctrl leave custom mode",
    );
    wait_pixel(
        &host_window,
        EDGE_OUTLINE,
        WHITE,
        "ordinary edge preview returns",
    );
    xdotool(&["keyup", "Control_L"]);
    wait_pixel(
        &host_window,
        CUSTOM_OUTLINE,
        WHITE,
        "Shift alone selects the custom zone again",
    );
    xdotool(&["keyup", "Shift_L"]);
    wait_pixel(
        &host_window,
        CUSTOM_OUTLINE,
        edge_fill,
        "Shift release clears the custom preview",
    );
    xdotool(&["keydown", "Shift_L"]);
    wait_pixel(
        &host_window,
        CUSTOM_OUTLINE,
        WHITE,
        "custom preview before drop",
    );

    client.xdg_configure = None;
    xdotool(&["mouseup", "1", "keyup", "Shift_L"]);
    wait_until(&mut queue, &mut client, "custom-zone drop configure", |c| {
        c.toplevel_size == Some((512, 380)) && c.xdg_configure.is_some()
    });
    commit_toplevel_buffer(
        &mut client,
        &queue.handle(),
        &window,
        (512, 380),
        0xff_ff_00_00,
    );
    queue.roundtrip(&mut client).expect("draw snapped window");
    wait_pixel(
        &host_window,
        (768, 230),
        RED,
        "window starts at its custom zone origin",
    );
    assert_ne!(pixel(&host_window, (767, 230)), RED);
    assert_ne!(pixel(&host_window, (768, 229)), RED);

    let replacement = compositor.runtime_dir.join(".new-profile");
    fs::write(&replacement, "version = 1\n[snap_zones]\ntools = [5500, 2000, 10000, 8500]\n")
        .expect("write replacement profile");
    fs::rename(replacement, compositor.runtime_dir.join("marshmallow-snap-zones.toml"))
        .expect("publish new profile atomically");
    let compositor_log = compositor.runtime_dir.join("compositor.log");
    wait_until(&mut queue, &mut client, "live profile apply", |_| {
        fs::read_to_string(&compositor_log).unwrap().contains("editor zone profile applied")
    });
    assert_eq!(pixel(&host_window, (768, 230)), RED);
    assert_ne!(pixel(&host_window, (705, 220)), RED);

    client.xdg_configure = None;
    xdotool(&["key", "Super_L+Down"]);
    wait_until(&mut queue, &mut client, "floating restore configure", |c| {
        c.toplevel_size == Some((300, 200)) && c.xdg_configure.is_some()
    });
    commit_toplevel_buffer(&mut client, &queue.handle(), &window, (300, 200), 0xff_ff_00_00);
    queue.roundtrip(&mut client).expect("draw restored window");
    wait_pixel(&host_window, (640, 420), RED, "floating window restored");
    begin_edge_drag(&host_window);
    xdotool(&["keydown", "Shift_L"]);
    wait_pixel(&host_window, (706, 220), WHITE, "updated custom zone preview");

    client.xdg_configure = None;
    xdotool(&["mouseup", "1", "keyup", "Shift_L"]);
    wait_until(&mut queue, &mut client, "updated custom-zone drop configure", |c| {
        c.toplevel_size == Some((576, 494)) && c.xdg_configure.is_some()
    });
}

#[test]
#[ignore = "requires a private 1280x800x24 Xvfb, xdotool and ImageMagick import"]
fn shift_drag_repaints_when_the_focused_client_toggles_shortcut_inhibition() {
    let (compositor, host_window) = start_nested_with_manual_config();
    let (_connection, mut queue, mut client) = compositor.connect();
    let window = prepare_drag(&mut queue, &mut client, &host_window);
    let background = pixel(&host_window, CUSTOM_OUTLINE);
    begin_edge_drag(&host_window);
    xdotool(&["keydown", "Shift_L"]);
    wait_pixel(
        &host_window,
        CUSTOM_OUTLINE,
        WHITE,
        "custom preview before inhibition",
    );

    let manager = Client::global(
        &client.shortcuts_inhibit_manager,
        "keyboard shortcuts inhibitor",
    );
    let seat = Client::global(&client.seat, "wl_seat");
    let inhibitor = manager.inhibit_shortcuts(&window.surface, &seat, &queue.handle(), ());
    queue
        .roundtrip(&mut client)
        .expect("activate the client shortcut inhibitor");
    wait_pixel(
        &host_window,
        CUSTOM_OUTLINE,
        background,
        "active inhibition hides the stationary preview",
    );
    inhibitor.destroy();
    queue
        .roundtrip(&mut client)
        .expect("destroy the client shortcut inhibitor");
    wait_pixel(
        &host_window,
        CUSTOM_OUTLINE,
        WHITE,
        "stationary preview returns after inhibition",
    );
    xdotool(&["keyup", "Shift_L", "mouseup", "1"]);
    wait_until(
        &mut queue,
        &mut client,
        "ordinary edge drop after Shift release",
        |c| c.toplevel_size == Some((640, 760)),
    );
}

#[test]
#[ignore = "requires a private 1280x800x24 Xvfb, xdotool and ImageMagick import"]
fn floating_anchor_centers_the_window_without_resizing_it() {
    let (compositor, host_window) = start_nested_with_manual_config();
    let (_connection, mut queue, mut client) = compositor.connect();
    prepare_drag(&mut queue, &mut client, &host_window);
    xdotool(&[
        "mousemove", "--window", &host_window, "640", "420", "keydown", "Super_L",
        "mousedown", "1", "keyup", "Super_L", "mousemove", "--window", &host_window,
        "400", "500", "mouseup", "1",
    ]);
    verify_rounded_footprint(
        &host_window, (250, 400, 300, 200), (1280, 800), RED,
        "window moved away from center",
    );
    assert_ne!(pixel(&host_window, (789, 420)), RED);
    queue.roundtrip(&mut client).expect("drain move events");
    client.xdg_configure = None;

    xdotool(&["key", "Super_L+Control_L+c"]);
    verify_rounded_footprint(
        &host_window, (490, 320, 300, 200), (1280, 800), RED,
        "window re-centered under the panel",
    );
    queue.roundtrip(&mut client).expect("check centering events");
    assert!(client.xdg_configure.is_none(), "centering must not configure a new size");
}

#[test]
#[ignore = "requires a private 1280x800x24 Xvfb, xdotool and ImageMagick import"]
fn transient_dialog_uses_its_parent_and_the_output_at_first_buffer() {
    const GREEN: [u8; 3] = [0, 255, 0];
    let (compositor, host_window) = start_nested(|runtime, command| {
        let config = runtime.join("compositor.toml");
        fs::write(
            &config,
            r#"
            [keyboard]
            layout = "us"
            [[binding]]
            keys = "Ctrl+Alt+End"
            action = "place-floating-bottom-right"
            "#,
        ).expect("write nested compositor configuration");
        command.arg("--config").arg(config);
    });
    let (_connection, mut queue, mut client) = compositor.connect();
    let qh = queue.handle();
    let _pointer = Client::global(&client.seat, "wl_seat").get_pointer(&qh, ());
    let (bar, _layer) = create_bar(&mut queue, &mut client, BAR_HEIGHT, 0xff_00_00_ff);
    let parent = create_toplevel(&client, &qh, "dialog parent");
    map_toplevel(&mut queue, &mut client, &parent, (300, 200), 0xff_ff_00_00);
    wait_until(&mut queue, &mut client, "parent focused", |c| {
        c.keyboard_focus.as_ref() == Some(&parent.surface)
    });
    client.xdg_configure = None;

    xdotool(&["key", "ctrl+alt+End"]);
    verify_rounded_footprint(
        &host_window, (980, 600, 300, 200), (1280, 800), RED,
        "manual bottom-right anchor",
    );
    queue.roundtrip(&mut client).expect("check anchor configure events");
    assert!(client.xdg_configure.is_none(), "manual placement must keep the size");

    let dialog = create_toplevel(&client, &qh, "transient dialog");
    dialog.toplevel.set_parent(Some(&parent.toplevel));
    client.toplevel_size = None;
    dialog.surface.commit();
    wait_until(&mut queue, &mut client, "dialog's initial configure", |c| {
        c.xdg_configure.as_ref().is_some_and(|(surface, _)| surface == &dialog.xdg_surface)
    });
    assert_eq!(client.toplevel_size, Some((0, 0)), "the dialog chooses its own size");
    assert_eq!(client.keyboard_focus.as_ref(), Some(&parent.surface));

    xdotool(&["windowsize", "--sync", &host_window, "900", "600"]);
    wait_until(&mut queue, &mut client, "nested output resized", |c| {
        c.output_mode == Some((900, 600))
    });
    // Only a 48x48 portion remains on-screen. Probe its two visible straight
    // edges rather than the clipped top-left corner of the full parent.
    wait_pixel(&host_window, (876, 552), RED, "resized parent top edge");
    wait_pixel(&host_window, (852, 576), RED, "resized parent left edge");
    assert_ne!(pixel(&host_window, (852, 552)), RED);
    xdotool(&["mousemove", "--window", &host_window, "870", "575"]);
    wait_until(&mut queue, &mut client, "pointer enters resized parent's visible corner", |c| {
        c.pointer_focus.as_ref() == Some(&parent.surface)
    });
    xdotool(&["mousemove", "--window", &host_window, "30", "20"]);
    wait_until(&mut queue, &mut client, "pointer reaches the panel before mapping", |c| {
        c.pointer_focus.as_ref() == Some(&bar)
    });

    commit_toplevel_buffer(&mut client, &qh, &dialog, (400, 280), 0xff_00_ff_00);
    wait_until(&mut queue, &mut client, "dialog maps and takes focus", |c| {
        c.keyboard_focus.as_ref() == Some(&dialog.surface)
    });
    // The visible parent is 48×48 in the bottom-right corner; the dialog is
    // centred on that portion and clamped to the resized work area.
    verify_rounded_footprint(
        &host_window, (500, 320, 400, 280), (900, 600), GREEN,
        "dialog clamped to resized output",
    );
    assert_eq!(pixel(&host_window, (30, 20)), BLUE);
    assert_eq!(client.toplevel_size, Some((0, 0)));
}
