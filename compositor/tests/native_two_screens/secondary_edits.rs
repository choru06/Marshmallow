// SPDX-License-Identifier: GPL-3.0-or-later
//! Same toplevel, same unsaved input, across retirement of the *secondary*
//! wl_output. No guest evdev keyboard or host input: both ends of this
//! keyboard live on the Wayland connection to the private test compositor.
use std::{
    os::fd::OwnedFd,
    sync::{atomic::AtomicBool, Arc},
};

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

impl Dispatch<XdgToplevel, ()> for Client {
    fn event(
        client: &mut Self,
        _: &XdgToplevel,
        event: xdg_toplevel::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        if let xdg_toplevel::Event::Configure {
            width,
            height,
            states,
        } = event
        {
            client.pending_fullscreen = fullscreen_size(width, height, &states);
        }
    }
}

fn fullscreen_size(width: i32, height: i32, states: &[u8]) -> Option<(i32, i32)> {
    let fullscreen = (xdg_toplevel::State::Fullscreen as u32).to_ne_bytes();
    (width > 0 && height > 0 && states.chunks_exact(4).any(|state| state == fullscreen))
        .then_some((width, height))
}

// This VM runs both outputs unscaled and unrotated. A different mode needs
// a matching configure; a same-size hotplug need not send another serial.
// Do not retry a discarded buffer or type a key to wake a stalled surface.
fn first_fullscreen_frame(
    queue: &mut EventQueue<Client>,
    client: &mut Client,
    surface: &WlSurface,
    target: u32,
    step: &str,
    probe: Option<&direct_scanout::Probe>,
) -> (i32, i32) {
    let (width, height, _) = client.output_modes[&target];
    let size = (width, height);
    wait_until(
        queue,
        client,
        "fullscreen configure matching the output",
        |c| c.configured_fullscreen == Some(size),
    );
    let configure = match client.xdg_configure.take() {
        Some((xdg, serial)) => {
            xdg.ack_configure(serial);
            "acked"
        }
        // configured_fullscreen is latched only with an xdg_surface serial.
        // No pending serial means the same size was already acknowledged.
        None => "unchanged",
    };
    if let Some(probe) = probe {
        probe.frame(
            queue,
            client,
            surface,
            target,
            step,
            direct_scanout::Phase::First,
        );
        return size;
    }
    let done = Arc::new(AtomicBool::new(false));
    let _callback = surface.frame(&queue.handle(), done.clone());
    present_on(queue, client, surface, size, 0xff_16_28_3b, target, step);
    wait_until(queue, client, "first fullscreen frame callback", |_| {
        done.load(Ordering::SeqCst)
    });
    assert_eq!(
        client.configured_fullscreen,
        Some(size),
        "{step}: left fullscreen"
    );
    eprintln!(
        "PASS {step}: first SHM commit, callback + presentation on output {target}, {width}x{height} configure {configure}"
    );
    size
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
    (surface, toplevel): (&WlSurface, &XdgToplevel),
    size: (i32, i32),
    (primary_connector, secondary_connector): (&str, &str),
    primary: u32,
    probe: Option<&direct_scanout::Probe>,
) {
    let qh = queue.handle();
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
    enum Phase {
        Start,
        Unplug,
        Replug,
        Fullscreen,
    }
    let mut secondary = client.output_named(secondary_connector);
    let mut fullscreen = false;
    for (phase, step, code, colour) in [
        (Phase::Start, "secondary", 30, 0xff_27_6a_9d),
        (Phase::Unplug, "survivor", 48, 0xff_63_b4_7c),
        (Phase::Replug, "reconnected", 46, 0xff_af_5c_26),
        (Phase::Fullscreen, "fullscreen secondary", 32, 0xff_29_74_b8),
        (Phase::Unplug, "fullscreen survivor", 18, 0xff_52_81_36),
        (Phase::Replug, "fullscreen reconnected", 33, 0xff_df_b6_88),
    ] {
        settle_feedback(queue, client);
        let target = match phase {
            Phase::Start => secondary,
            Phase::Fullscreen => {
                assert_eq!(client.configured_fullscreen, None);
                client.xdg_configure = None;
                toplevel.set_fullscreen(Some(&client.outputs[&secondary]));
                fullscreen = true;
                secondary
            }
            Phase::Unplug => {
                control(&["unplug", secondary_connector]);
                wait_until(queue, client, "only the surviving global", |c| {
                    c.output_globals.len() == 1
                        && c.output_globals.values().any(|id| *id == primary)
                });
                control(&["dark", secondary_connector]);
                primary
            }
            Phase::Replug => {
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
                secondary = client.output_named(secondary_connector);
                secondary
            }
        };
        control(&["scanout", primary_connector]);
        if target != primary {
            control(&["scanout", secondary_connector]);
        }
        wait_until(queue, client, "same visible focused toplevel", |c| {
            ready(c, surface, primary, target)
        });
        // No feedback from a previous commit can satisfy the first
        // fullscreen frame. The next key must also produce a fresh frame.
        let size = if fullscreen {
            first_fullscreen_frame(queue, client, surface, target, step, probe)
        } else {
            size
        };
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
        if let Some(probe) = probe.filter(|_| fullscreen) {
            probe.frame(
                queue,
                client,
                surface,
                target,
                step,
                direct_scanout::Phase::Replacement,
            );
        } else {
            present_on(queue, client, surface, size, colour, target, step);
        }
        assert!(
            ready(client, surface, primary, target),
            "{step}: input target changed after presentation"
        );
        assert_eq!(client.draft.keys, expected);
        if fullscreen {
            assert_eq!(
                client.configured_fullscreen,
                Some(size),
                "{step}: no longer fullscreen"
            );
        }
        eprintln!(
            "PASS secondary continuity: {step}; key={code}, same surface + fresh presentation"
        );
    }
    input.destroy();
}

#[test]
fn fullscreen_requires_role_state_and_positive_size() {
    let activated = (xdg_toplevel::State::Activated as u32).to_ne_bytes();
    let fullscreen = (xdg_toplevel::State::Fullscreen as u32).to_ne_bytes();
    let combined = [activated, fullscreen].concat();
    assert_eq!(fullscreen_size(1024, 768, &combined), Some((1024, 768)));
    assert_eq!(fullscreen_size(1024, 768, &activated), None);
    assert_eq!(fullscreen_size(0, 768, &combined), None);
    assert_eq!(fullscreen_size(1024, -1, &combined), None);
}
