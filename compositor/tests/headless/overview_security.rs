// SPDX-License-Identifier: GPL-3.0-or-later
//! Verify the compositor's privileged window inventory on a real sandbox listener.

use super::*;
use std::os::unix::net::UnixListener;
use wayland_protocols::wp::security_context::v1::client::wp_security_context_v1::WpSecurityContextV1;
pub(super) use wayland_protocols::wp::security_context::v1::client::wp_security_context_manager_v1::WpSecurityContextManagerV1;

delegate_noop!(Client: ignore WpSecurityContextManagerV1);
delegate_noop!(Client: ignore WpSecurityContextV1);

#[test]
fn overview_window_inventory_is_private_to_trusted_clients() {
    let compositor = Compositor::start_with(&[], |runtime, command| {
        let config = runtime.join("compositor.toml");
        fs::write(&config, "workspace_window_control = true\n").expect("test config");
        command.arg("--config").arg(config);
    });
    let (_connection, mut queue, mut trusted) = compositor.connect();
    assert!(trusted.membership_can_move, "the test must enable external window moves");
    assert!(trusted.toplevel_list.is_some());

    let address = compositor.runtime_dir.join("sandbox-wayland");
    let listener = UnixListener::bind(&address).expect("sandbox listening socket");
    let (close_fd, _keep_listening) = UnixStream::pair().expect("sandbox lifetime socket pair");
    let manager = Client::global(&trusted.security_context_manager, "wp_security_context_manager_v1");
    let context = manager.create_listener(listener.as_fd(), close_fd.as_fd(), &queue.handle(), ());
    context.set_sandbox_engine("org.marshmallow.TestSandbox".into());
    context.set_app_id("org.marshmallow.SandboxWindow".into());
    context.commit();
    queue.roundtrip(&mut trusted).expect("register sandbox listener");

    let (_connection, mut sandbox_queue, mut sandbox) = compositor.connect_at(&address);
    assert!(sandbox.security_context_manager.is_none());
    assert!(sandbox.toplevel_list.is_none());
    assert!(sandbox.lock_manager.is_none());
    assert!(sandbox.layer_shell.is_none());
    assert!(sandbox.membership_manager.is_none(), "sandbox saw other windows' membership/control global");

    let window = create_toplevel(&sandbox, &sandbox_queue.handle(), "Sandbox window");
    map_toplevel(&mut sandbox_queue, &mut sandbox, &window, (320, 240), 0xff_26_58_80);
    sandbox_queue.roundtrip(&mut sandbox).expect("map sandbox window");
    wait_until(&mut queue, &mut trusted, "sandbox window listed for trusted desktop", |c| {
        c.foreign_titles.iter().any(|title| title == "Sandbox window") && c.membership_rows.len() == 1
    });
}
