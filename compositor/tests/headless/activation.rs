// SPDX-License-Identifier: GPL-3.0-or-later
//! A focus-enter or guessed newer serial is not evidence of user input.

use super::*;
pub(super) use wayland_protocols::xdg::activation::v1::client::xdg_activation_v1::XdgActivationV1;
use wayland_protocols::xdg::activation::v1::client::xdg_activation_token_v1::{
    self, XdgActivationTokenV1,
};

delegate_noop!(Client: ignore XdgActivationV1);

impl Dispatch<XdgActivationTokenV1, ()> for Client {
    fn event(
        state: &mut Self,
        _: &XdgActivationTokenV1,
        event: xdg_activation_token_v1::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        if let xdg_activation_token_v1::Event::Done { token } = event {
            state.activation_tokens.push(token);
        }
    }
}

fn rejected_activation_with_serial_offset(offset: u32) {
    let compositor = Compositor::start(&[]);
    let (_connection, mut queue, mut client) = compositor.connect();
    let qh = queue.handle();
    let target = create_toplevel(&client, &qh, "must stay in background");
    map_toplevel(&mut queue, &mut client, &target, (300, 200), 0xff_ff_00_00);
    wait_until(&mut queue, &mut client, "target focus", |c| {
        c.keyboard_focus.as_ref() == Some(&target.surface)
    });
    let foreground = create_toplevel(&client, &qh, "foreground");
    map_toplevel(&mut queue, &mut client, &foreground, (300, 200), 0xff_00_ff_00);
    wait_until(&mut queue, &mut client, "foreground focus", |c| {
        c.keyboard_focus.as_ref() == Some(&foreground.surface)
    });

    let manager = Client::global(&client.activation, "xdg_activation_v1");
    let token = manager.get_activation_token(&qh, ());
    let serial = client.keyboard_enter_serial.expect("keyboard enter").wrapping_add(offset);
    token.set_serial(serial, &Client::global(&client.seat, "wl_seat"));
    token.set_surface(&foreground.surface);
    token.commit();
    wait_until(&mut queue, &mut client, "activation token", |c| !c.activation_tokens.is_empty());
    let value = client.activation_tokens.pop().expect("token string");
    token.destroy();
    manager.activate(value.clone(), &target.surface);
    queue.roundtrip(&mut client).expect("activation request");
    assert_eq!(client.keyboard_focus.as_ref(), Some(&foreground.surface));
    // Even repeated use of the opaque string must never turn rejected
    // evidence into activation authority.
    manager.activate(value, &target.surface);
    queue.roundtrip(&mut client).expect("replayed activation request");
    assert_eq!(client.keyboard_focus.as_ref(), Some(&foreground.surface));
}

#[test]
fn keyboard_enter_serial_cannot_activate_a_background_window() {
    rejected_activation_with_serial_offset(0);
}

#[test]
fn guessed_future_serial_cannot_activate_a_background_window() {
    rejected_activation_with_serial_offset(100);
}
