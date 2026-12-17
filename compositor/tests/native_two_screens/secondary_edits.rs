// SPDX-License-Identifier: GPL-3.0-or-later
//! Same toplevel, same unsaved input, across retirement of the *secondary*
//! wl_output. No guest evdev keyboard or host input: both ends of this
//! keyboard live on the Wayland connection to the private test compositor.
use std::os::fd::OwnedFd;

use super::*;
use wayland_client::protocol::{
    wl_keyboard::{self, KeyState, WlKeyboard},
    wl_seat::WlSeat,
};
use wayland_protocols_misc::zwp_virtual_keyboard_v1::client::{
    zwp_virtual_keyboard_manager_v1::ZwpVirtualKeyboardManagerV1,
    zwp_virtual_keyboard_v1::ZwpVirtualKeyboardV1,
};

#[derive(Default)]
pub(super) struct Draft {
    pub(super) seat: Option<WlSeat>,
    pub(super) manager: Option<ZwpVirtualKeyboardManagerV1>,
    keymap: Option<(OwnedFd, u32)>,
    focus: Option<WlSurface>,
    keys: Vec<(WlSurface, u32, WEnum<KeyState>)>,
}

delegate_noop!(Client: ignore WlSeat);
delegate_noop!(Client: ignore ZwpVirtualKeyboardManagerV1);
delegate_noop!(Client: ignore ZwpVirtualKeyboardV1);

impl Dispatch<WlKeyboard, ()> for Client {
    fn event(
        client: &mut Self,
        _: &WlKeyboard,
        event: wl_keyboard::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        let draft = &mut client.draft;
        match event {
            wl_keyboard::Event::Keymap {
                format: WEnum::Value(wl_keyboard::KeymapFormat::XkbV1),
                fd,
                size,
            } => draft.keymap = Some((fd, size)),
            wl_keyboard::Event::Enter { surface, .. } => draft.focus = Some(surface),
            wl_keyboard::Event::Leave { .. } => draft.focus = None,
            wl_keyboard::Event::Key { key, state, .. } => {
                let target = draft
                    .focus
                    .clone()
                    .expect("key delivered without a focused surface");
                draft.keys.push((target, key, state));
            }
            _ => {}
        }
    }
}

// Keep old proxies alive while tracking advertised globals separately: a
// same-name replacement must not reuse a retired object's presentation receipt.
fn ready(client: &Client, surface: &WlSurface, primary: u32, target: u32) -> bool {
    let live: BTreeSet<_> = client.output_globals.values().copied().collect();
    live == BTreeSet::from([primary, target])
        && client
            .on_outputs(surface)
            .intersection(&live)
            .copied()
            .eq([target])
        && client.draft.focus.as_ref() == Some(surface)
}

pub(super) fn verify(
    queue: &mut EventQueue<Client>,
    client: &mut Client,
    surface: &WlSurface,
    size: (i32, i32),
    primary_connector: &str,
    secondary_connector: &str,
    primary: u32,
) {
    let qh = queue.handle();
    let secondary = client.output_named(secondary_connector);
    let seat = Client::global(&client.draft.seat, "wl_seat");
    let manager = Client::global(&client.draft.manager, "zwp_virtual_keyboard_manager_v1");
    let _keyboard = seat.get_keyboard(&qh, ());
    let input = manager.create_virtual_keyboard(&seat, &qh, ());
    wait_until(queue, client, "the current guest keyboard map", |c| {
        c.draft.keymap.is_some()
    });
    let (fd, size_bytes) = client.draft.keymap.take().unwrap();
    input.keymap(
        wl_keyboard::KeymapFormat::XkbV1 as u32,
        fd.as_fd(),
        size_bytes,
    );
    queue.roundtrip(client).expect("private keymap upload");

    // The per-surface event history is the client's in-memory draft. Only
    // received events append to it; no keystroke is retried or refocused.
    let mut expected = Vec::new();
    for (step, code, colour) in [
        ("secondary", 30, 0xff_27_6a_9d),
        ("survivor", 48, 0xff_63_b4_7c),
        ("reconnected", 46, 0xff_af_5c_26),
    ] {
        settle_feedback(queue, client);
        let target = match step {
            "secondary" => secondary,
            "survivor" => {
                control(&["unplug", secondary_connector]);
                wait_until(queue, client, "only the surviving global", |c| {
                    c.output_globals.len() == 1
                        && c.output_globals.values().any(|id| *id == primary)
                });
                control(&["dark", secondary_connector]);
                primary
            }
            _ => {
                control(&["replug", secondary_connector]);
                wait_until(queue, client, "fresh secondary output and mode", |c| {
                    c.output_globals.len() == 2
                        && c.output_globals.values().any(|id| {
                            *id != secondary
                                && c.output_names
                                    .get(id)
                                    .is_some_and(|n| n == secondary_connector)
                                && c.output_modes
                                    .get(id)
                                    .is_some_and(|&(w, h, hz)| w > 0 && h > 0 && hz > 0)
                        })
                });
                client.output_named(secondary_connector)
            }
        };
        control(&["scanout", primary_connector]);
        if target != primary {
            control(&["scanout", secondary_connector]);
        }
        wait_until(queue, client, "same visible focused toplevel", |c| {
            ready(c, surface, primary, target)
        });
        queue
            .roundtrip(client)
            .expect("confirm original target before typing");
        assert!(
            ready(client, surface, primary, target),
            "{step}: focus or output changed"
        );
        assert_eq!(client.draft.keys, expected, "{step}: unsaved input changed");
        let time = expected.len() as u32;
        input.key(time, code, KeyState::Pressed as u32);
        input.key(time + 1, code, KeyState::Released as u32);
        expected.push((surface.clone(), code, WEnum::Value(KeyState::Pressed)));
        expected.push((surface.clone(), code, WEnum::Value(KeyState::Released)));
        wait_until(queue, client, "one key press and release", |c| {
            c.draft.keys.len() >= expected.len()
        });
        assert_eq!(
            client.draft.keys, expected,
            "{step}: missing, repeated or misdirected keystroke"
        );
        present_on(queue, client, surface, size, colour, target, step);
        assert!(
            ready(client, surface, primary, target),
            "{step}: input target changed after presentation"
        );
        assert_eq!(client.draft.keys, expected);
        eprintln!(
            "PASS secondary continuity: {step}; key={code}, same surface + fresh presentation"
        );
    }
    input.destroy();
}
