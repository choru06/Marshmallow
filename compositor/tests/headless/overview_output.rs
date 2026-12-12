// SPDX-License-Identifier: GPL-3.0-or-later
//! Verify Overview's output-change behavior through the real winit event source.

use super::*;
use wayland_client::protocol::wl_output;

impl Dispatch<WlOutput, ()> for Client {
    fn event(
        state: &mut Self,
        _: &WlOutput,
        event: wl_output::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        if let wl_output::Event::Mode {
            flags: WEnum::Value(flags),
            width,
            height,
            refresh,
        } = event
        {
            if flags.contains(wl_output::Mode::Current) {
                state.output_mode = Some((width, height));
                state.output_refresh = Some(refresh);
            }
        }
    }
}

#[test]
#[ignore = "requires private Xvfb, Mesa software GLES and xdotool"]
fn nested_overview_output_relayout_restores_focus_and_preserves_workspace() {
    assert_eq!(std::env::var("MM_NESTED_TEST").as_deref(), Ok("1"));
    assert!(std::env::var("DISPLAY")
        .expect("private Xvfb display")
        .starts_with(':'));
    assert!(std::env::var_os("WAYLAND_DISPLAY").is_none());
    assert!(std::env::var_os("WAYLAND_SOCKET").is_none());
    let compositor = Compositor::start(&["--backend", "winit"]);
    let (_connection, mut queue, mut client) = compositor.connect();
    let window = create_toplevel(&client, &queue.handle(), "Window across nested resize");
    map_toplevel(&mut queue, &mut client, &window, (400, 300), 0xff_24_6d_86);
    wait_until(&mut queue, &mut client, "window focus before resize", |c| {
        c.keyboard_focus.as_ref() == Some(&window.surface) && c.output_mode == Some(OUTPUT_SIZE)
    });

    let output = Command::new("xdotool")
        .args([
            "search",
            "--onlyvisible",
            "--name",
            r"^Marshmallow compositor \(nested\)$",
        ])
        .output()
        .expect("xdotool search");
    assert!(output.status.success());
    let ids = String::from_utf8(output.stdout).expect("window id");
    let mut ids = ids.lines();
    let id = ids.next().expect("nested host window");
    assert!(ids.next().is_none(), "test must use a private Xvfb display");
    let xdo = |args: &[&str]| {
        assert!(
            Command::new("xdotool")
                .args(args)
                .status()
                .expect("xdotool")
                .success(),
            "{args:?}"
        );
    };

    xdo(&["windowfocus", "--sync", id]);
    xdo(&["key", "Super_L+Tab", "2"]);
    wait_until(
        &mut queue,
        &mut client,
        "browsing Overview before resize",
        |c| c.keyboard_focus.is_none(),
    );
    assert_eq!(client.workspace_committed, ["marshmallow:winit:1"]);
    let membership = client.membership_rows.clone();
    xdo(&["windowsize", "--sync", id, "900", "600"]);
    wait_until(
        &mut queue,
        &mut client,
        "new output mode and desktop focus",
        |c| c.output_mode == Some((900, 600)) && c.keyboard_focus.as_ref() == Some(&window.surface),
    );
    assert_eq!(client.workspace_committed, ["marshmallow:winit:1"]);
    assert_eq!(client.membership_rows, membership);

    xdo(&["key", "Super_L+Tab"]);
    wait_until(
        &mut queue,
        &mut client,
        "reopen Overview on the resized output",
        |c| c.keyboard_focus.is_none(),
    );
    xdo(&["key", "Escape"]);
    wait_until(
        &mut queue,
        &mut client,
        "normal focus after second Overview",
        |c| c.keyboard_focus.as_ref() == Some(&window.surface),
    );
}
