// SPDX-License-Identifier: GPL-3.0-or-later
//! Each virtual output switches only its own windows: real xdg-shell windows
//! on two headless outputs of the compositor binary, workspaces switched
//! through ext-workspace-v1. A window counts as shown on an output while its
//! surface has entered that output (`wl_surface.enter`/`leave`); a shown
//! window must also still be presented after the other output switched.

use std::{
    collections::BTreeSet,
    sync::{Arc, Mutex},
};

use wayland_client::protocol::wl_surface;

use super::*;

const WINDOW_SIZE: (i32, i32) = (320, 240);

/// What one window's surface saw, filled in by the dispatch impls below.
#[derive(Default)]
struct Seen {
    outputs: BTreeSet<String>,
    leaves: usize,
    configure: Option<u32>,
    presented: usize,
}

/// Per-window user data shared by its surface, xdg_surface, frame callbacks
/// and presentation feedback, so events never mix between windows.
#[derive(Clone, Default)]
struct Track(Arc<Mutex<Seen>>);

impl Track {
    fn with<T>(&self, f: impl FnOnce(&mut Seen) -> T) -> T {
        f(&mut self.0.lock().unwrap())
    }

    fn outputs(&self) -> Vec<String> {
        self.with(|seen| seen.outputs.iter().cloned().collect())
    }

    fn leaves(&self) -> usize {
        self.with(|seen| seen.leaves)
    }
}

impl Dispatch<WlSurface, Track> for Client {
    fn event(
        state: &mut Self,
        _: &WlSurface,
        event: wl_surface::Event,
        track: &Track,
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        let name = |output: &WlOutput| {
            let id = output.id().protocol_id();
            state
                .output_names
                .get(&id)
                .cloned()
                .unwrap_or_else(|| format!("unnamed output {id}"))
        };
        match event {
            wl_surface::Event::Enter { output } => {
                let name = name(&output);
                track.with(|seen| seen.outputs.insert(name));
            }
            wl_surface::Event::Leave { output } => {
                let name = name(&output);
                track.with(|seen| {
                    seen.outputs.remove(&name);
                    seen.leaves += 1;
                });
            }
            _ => {}
        }
    }
}

impl Dispatch<XdgSurface, Track> for Client {
    fn event(
        _: &mut Self,
        surface: &XdgSurface,
        event: xdg_surface::Event,
        track: &Track,
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        if let xdg_surface::Event::Configure { serial } = event {
            // Acknowledge at once; the next commit of this window applies it.
            surface.ack_configure(serial);
            track.with(|seen| seen.configure = Some(serial));
        }
    }
}

impl Dispatch<WpPresentationFeedback, Track> for Client {
    fn event(
        _: &mut Self,
        _: &WpPresentationFeedback,
        event: wp_presentation_feedback::Event,
        track: &Track,
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        if let wp_presentation_feedback::Event::Presented { .. } = event {
            track.with(|seen| seen.presented += 1);
        }
    }
}

struct TestWindow {
    surface: WlSurface,
    _xdg_surface: XdgSurface,
    toplevel: XdgToplevel,
    track: Track,
}

fn create_window(client: &Client, qh: &QueueHandle<Client>, title: &str) -> TestWindow {
    let track = Track::default();
    let surface =
        Client::global(&client.compositor, "wl_compositor").create_surface(qh, track.clone());
    let xdg_surface =
        Client::global(&client.wm_base, "xdg_wm_base").get_xdg_surface(&surface, qh, track.clone());
    let toplevel = xdg_surface.get_toplevel(qh, ());
    toplevel.set_title(title.to_owned());
    TestWindow {
        surface,
        _xdg_surface: xdg_surface,
        toplevel,
        track,
    }
}

/// Initial commit, then the first buffer once the configure arrived.
fn map_window(queue: &mut EventQueue<Client>, client: &mut Client, window: &TestWindow, argb: u32) {
    window.surface.commit();
    let track = window.track.clone();
    wait_until(queue, client, "initial xdg configure", move |_| {
        track.with(|seen| seen.configure.is_some())
    });
    draw(queue, client, window, argb, "the first buffer");
}

/// Commit a new buffer and wait until the compositor presented it, which
/// it does only for a window shown on an output.
fn draw(
    queue: &mut EventQueue<Client>,
    client: &mut Client,
    window: &TestWindow,
    argb: u32,
    why: &str,
) {
    let qh = queue.handle();
    let before = window.track.with(|seen| seen.presented);
    let buffer = client.buffer(&qh, WINDOW_SIZE.0, WINDOW_SIZE.1, argb);
    window.surface.attach(Some(&buffer), 0, 0);
    window
        .surface
        .damage_buffer(0, 0, WINDOW_SIZE.0, WINDOW_SIZE.1);
    let _feedback = Client::global(&client.presentation, "wp_presentation").feedback(
        &window.surface,
        &qh,
        window.track.clone(),
    );
    window.surface.commit();
    let track = window.track.clone();
    let what = format!("the window to be presented after {why}");
    wait_until(queue, client, &what, move |_| {
        track.with(|seen| seen.presented > before)
    });
}

fn wait_outputs(
    queue: &mut EventQueue<Client>,
    client: &mut Client,
    window: &TestWindow,
    what: &str,
    expected: &[&str],
) {
    let track = window.track.clone();
    let expected: Vec<String> = expected.iter().map(|name| (*name).to_owned()).collect();
    wait_until(queue, client, what, move |_| track.outputs() == expected);
}

/// Activate a workspace by its ext-workspace id and wait until the active
/// workspace of each output is `expected`.
fn switch(queue: &mut EventQueue<Client>, client: &mut Client, id: &str, expected: [&str; 2]) {
    let key = *client
        .workspace_ids
        .iter()
        .find(|(_, other)| other.as_str() == id)
        .unwrap_or_else(|| panic!("no workspace {id}"))
        .0;
    client.workspace_handles[&key].activate();
    Client::global(&client.workspace_manager, "ext_workspace_manager_v1").commit();
    wait_active(queue, client, &format!("{id} to become active"), expected);
}

fn wait_active(
    queue: &mut EventQueue<Client>,
    client: &mut Client,
    what: &str,
    expected: [&str; 2],
) {
    wait_until(queue, client, what, |c| {
        let mut active = c.workspace_committed.clone();
        active.sort();
        active == expected
    });
}

/// `window` is shown on exactly `output` and was not hidden since `leaves`.
fn assert_still_shown(
    queue: &mut EventQueue<Client>,
    client: &mut Client,
    window: &TestWindow,
    argb: u32,
    output: &str,
    leaves: usize,
    why: &str,
) {
    // Presentation doubles as a barrier: a wrongful leave would have been
    // sent before the compositor presented this later commit.
    draw(queue, client, window, argb, why);
    assert_eq!(window.track.outputs(), [output], "{why}");
    assert_eq!(
        window.track.leaves(),
        leaves,
        "{why}: the window was hidden meanwhile"
    );
}

#[test]
fn switching_one_virtual_output_leaves_the_other_outputs_windows_alone() {
    const ONE: &str = "HEADLESS-1";
    const TWO: &str = "HEADLESS-2";
    let compositor = Compositor::start(&["--headless-output", "800x600@60000"]);
    let (_connection, mut queue, mut client) = compositor.connect();
    let qh = queue.handle();
    wait_until(
        &mut queue,
        &mut client,
        "two named outputs and their workspace groups",
        |c| c.output_names.len() == 2 && c.workspace_ids.len() == 18,
    );
    wait_active(
        &mut queue,
        &mut client,
        "workspace 1 on both outputs",
        ["marshmallow:HEADLESS-1:1", "marshmallow:HEADLESS-2:1"],
    );
    let second = *client
        .output_names
        .iter()
        .find(|(_, name)| name.as_str() == TWO)
        .expect("second output")
        .0;
    let second = client
        .outputs
        .iter()
        .find(|output| output.id().protocol_id() == second)
        .unwrap()
        .clone();

    // `left` opens where new windows open (the primary output). `right`
    // names the second output for fullscreen before its first commit, which
    // makes it open there, and drops fullscreen again before mapping.
    let left = create_window(&client, &qh, "left");
    map_window(&mut queue, &mut client, &left, 0xff_ff_00_00);
    wait_outputs(
        &mut queue,
        &mut client,
        &left,
        "left on the primary output",
        &[ONE],
    );
    let right = create_window(&client, &qh, "right");
    right.toplevel.set_fullscreen(Some(&second));
    right.toplevel.unset_fullscreen();
    map_window(&mut queue, &mut client, &right, 0xff_00_00_ff);
    wait_outputs(
        &mut queue,
        &mut client,
        &right,
        "right on the second output",
        &[TWO],
    );
    assert_still_shown(
        &mut queue,
        &mut client,
        &left,
        0xff_ff_00_00,
        ONE,
        0,
        "opening a window on the second output",
    );

    // Workspace 3 of the second output: only its window is hidden.
    switch(
        &mut queue,
        &mut client,
        "marshmallow:HEADLESS-2:3",
        ["marshmallow:HEADLESS-1:1", "marshmallow:HEADLESS-2:3"],
    );
    wait_outputs(
        &mut queue,
        &mut client,
        &right,
        "right hidden with its output's workspace",
        &[],
    );
    assert_still_shown(
        &mut queue,
        &mut client,
        &left,
        0xff_ff_00_00,
        ONE,
        0,
        "switching the second output",
    );

    // Switching the primary output hides its own window and does not bring
    // the second output's window back.
    switch(
        &mut queue,
        &mut client,
        "marshmallow:HEADLESS-1:2",
        ["marshmallow:HEADLESS-1:2", "marshmallow:HEADLESS-2:3"],
    );
    wait_outputs(
        &mut queue,
        &mut client,
        &left,
        "left hidden with its output's workspace",
        &[],
    );
    switch(
        &mut queue,
        &mut client,
        "marshmallow:HEADLESS-1:1",
        ["marshmallow:HEADLESS-1:1", "marshmallow:HEADLESS-2:3"],
    );
    wait_outputs(
        &mut queue,
        &mut client,
        &left,
        "left back with its workspace",
        &[ONE],
    );
    assert_eq!(
        right.track.outputs(),
        Vec::<String>::new(),
        "the primary output's switches showed the second output's window"
    );

    // Back to workspace 1 on the second output: its window returns there,
    // the primary output's window is untouched.
    let left_leaves = left.track.leaves();
    switch(
        &mut queue,
        &mut client,
        "marshmallow:HEADLESS-2:1",
        ["marshmallow:HEADLESS-1:1", "marshmallow:HEADLESS-2:1"],
    );
    wait_outputs(
        &mut queue,
        &mut client,
        &right,
        "right back on the second output",
        &[TWO],
    );
    draw(
        &mut queue,
        &mut client,
        &right,
        0xff_00_00_ff,
        "returning to workspace 1",
    );
    assert_still_shown(
        &mut queue,
        &mut client,
        &left,
        0xff_ff_00_00,
        ONE,
        left_leaves,
        "switching the second output back",
    );

    // A window moved to the second output joins the workspace it shows (4)
    // without switching anything, and then follows that output's switches.
    switch(
        &mut queue,
        &mut client,
        "marshmallow:HEADLESS-2:4",
        ["marshmallow:HEADLESS-1:1", "marshmallow:HEADLESS-2:4"],
    );
    wait_outputs(
        &mut queue,
        &mut client,
        &right,
        "right hidden on workspace 1",
        &[],
    );
    left.toplevel.set_fullscreen(Some(&second));
    wait_outputs(
        &mut queue,
        &mut client,
        &left,
        "left moved to the second output",
        &[TWO],
    );
    let left_leaves = left.track.leaves();
    assert_still_shown(
        &mut queue,
        &mut client,
        &left,
        0xff_ff_00_00,
        TWO,
        left_leaves,
        "moving to the second output",
    );
    wait_active(
        &mut queue,
        &mut client,
        "the move switched no workspace",
        ["marshmallow:HEADLESS-1:1", "marshmallow:HEADLESS-2:4"],
    );

    switch(
        &mut queue,
        &mut client,
        "marshmallow:HEADLESS-1:2",
        ["marshmallow:HEADLESS-1:2", "marshmallow:HEADLESS-2:4"],
    );
    assert_still_shown(
        &mut queue,
        &mut client,
        &left,
        0xff_ff_00_00,
        TWO,
        left_leaves,
        "switching the primary output after the move",
    );
    switch(
        &mut queue,
        &mut client,
        "marshmallow:HEADLESS-2:1",
        ["marshmallow:HEADLESS-1:2", "marshmallow:HEADLESS-2:1"],
    );
    wait_outputs(
        &mut queue,
        &mut client,
        &left,
        "the moved window stays on workspace 4",
        &[],
    );
    wait_outputs(
        &mut queue,
        &mut client,
        &right,
        "right back on workspace 1",
        &[TWO],
    );
}
