// SPDX-License-Identifier: GPL-3.0-or-later
//! `org.freedesktop.a11y.KeyboardMonitor` on the session bus.
//!
//! Orca (through AT-SPI's `a11y-manager` device backend) calls this interface
//! on the well-known name `org.freedesktop.a11y.Manager`, object
//! `/org/freedesktop/a11y/Manager`, to watch and grab keys on Wayland. Written
//! from the published method/signal signatures; the decision logic and the
//! security rules are in [`crate::a11y_keyboard`].
//!
//! The service runs on its own thread with a private single-threaded tokio
//! runtime, the same zbus 4.4 + tokio stack as the standalone daemon
//! (`companion-shell/standalone/rust`). The compositor thread never waits for
//! D-Bus: it decides synchronously from [`Shared`] and hands finished signals
//! to this thread through an unbounded channel.

use std::{sync::Arc, thread};

use futures_util::StreamExt;
use tokio::sync::mpsc;
use tracing::{debug, info, warn};
use zbus::{
    fdo,
    message::Header,
    names::{BusName, UniqueName},
    Connection,
};

use crate::a11y_keyboard::{Delivery, RegisterError, Shared, TrustMode};

pub const BUS_NAME: &str = "org.freedesktop.a11y.Manager";
pub const OBJECT_PATH: &str = "/org/freedesktop/a11y/Manager";
pub const INTERFACE: &str = "org.freedesktop.a11y.KeyboardMonitor";
const READY_TIMEOUT: std::time::Duration = std::time::Duration::from_secs(2);

/// Handle owned by the compositor. Dropping it stops the service thread.
#[derive(Debug)]
pub struct A11yBus {
    events: mpsc::UnboundedSender<Vec<Delivery>>,
}

impl A11yBus {
    /// Starts the service on `address`, or on the session bus when `None`.
    /// Failures (no session bus, name already owned) are logged on the
    /// service thread; the compositor keeps running without the interface.
    pub fn start(shared: Arc<Shared>, address: Option<String>) -> std::io::Result<Self> {
        let (events, receiver) = mpsc::unbounded_channel();
        let (ready_sender, ready) = std::sync::mpsc::sync_channel(1);
        thread::Builder::new().name("a11y-dbus".into()).spawn(move || {
            let runtime = match tokio::runtime::Builder::new_current_thread().enable_all().build() {
                Ok(runtime) => runtime,
                Err(err) => {
                    warn!(%err, "cannot start the accessibility D-Bus runtime");
                    return;
                }
            };
            runtime.block_on(async move {
                if let Err(err) = serve(shared, address, receiver, ready_sender).await {
                    warn!(%err, "screen-reader keyboard monitor is unavailable");
                }
            });
        })?;
        // A screen reader started right after this looks for the service
        // once; give the bus a moment so it is already there.
        let _ = ready.recv_timeout(READY_TIMEOUT);
        Ok(Self { events })
    }

    /// A handle whose signals go to the returned receiver instead of a bus.
    #[cfg(test)]
    pub fn capture() -> (Self, mpsc::UnboundedReceiver<Vec<Delivery>>) {
        let (events, receiver) = mpsc::unbounded_channel();
        (Self { events }, receiver)
    }

    /// Queues signals for sending. Never blocks the compositor.
    pub fn send(&self, deliveries: Vec<Delivery>) {
        if !deliveries.is_empty() {
            let _ = self.events.send(deliveries);
        }
    }
}

async fn serve(
    shared: Arc<Shared>,
    address: Option<String>,
    mut events: mpsc::UnboundedReceiver<Vec<Delivery>>,
    ready: std::sync::mpsc::SyncSender<()>,
) -> zbus::Result<()> {
    let builder = match address {
        Some(address) => zbus::connection::Builder::address(address.as_str())?,
        None => zbus::connection::Builder::session()?,
    };
    let connection = builder
        .serve_at(OBJECT_PATH, KeyboardMonitor { shared: shared.clone() })?
        .name(BUS_NAME)?
        .build()
        .await?;
    let bus = fdo::DBusProxy::new(&connection).await?;
    let mut owners = bus.receive_name_owner_changed().await?;
    info!(name = BUS_NAME, "screen-reader keyboard monitor ready");
    let _ = ready.try_send(());
    loop {
        tokio::select! {
            batch = events.recv() => {
                let Some(batch) = batch else { break };
                for delivery in batch {
                    let event = delivery.event;
                    let body = (event.released, event.state, event.keysym, event.unichar, event.keycode);
                    if let Err(err) = connection
                        .emit_signal(Some(delivery.client.as_str()), OBJECT_PATH, INTERFACE, "KeyEvent", &body)
                        .await
                    {
                        debug!(%err, client = %delivery.client, "cannot send KeyEvent");
                    }
                }
            }
            change = owners.next() => {
                let Some(change) = change else { break };
                let Ok(args) = change.args() else { continue };
                let name = args.name().to_string();
                let old = args.old_owner().as_ref().map(ToString::to_string);
                let new = args.new_owner().as_ref().map(ToString::to_string);
                if let Some(old) = old {
                    revoke_on_owner_change(&shared, &name, &old, new.as_deref());
                }
            }
        }
    }
    Ok(())
}

/// Ends a registration when its connection closes, or (bus-name policy) when
/// it gives up the name that authorized it.
fn revoke_on_owner_change(shared: &Shared, name: &str, old_owner: &str, new_owner: Option<&str>) {
    let disconnected = name == old_owner && new_owner.is_none();
    let lost_authority = match shared.trust() {
        TrustMode::BusName(names) => names.iter().any(|allowed| allowed == name),
        TrustMode::Launched | TrustMode::Off => false,
    };
    if (disconnected || lost_authority) && shared.monitor().remove(old_owner) {
        info!(client = old_owner, "screen-reader keyboard monitor client removed");
    }
}

struct KeyboardMonitor {
    shared: Arc<Shared>,
}

impl KeyboardMonitor {
    /// Returns the caller's unique name if the current policy trusts it.
    async fn authorize(&self, header: &Header<'_>, connection: &Connection) -> fdo::Result<String> {
        let Some(sender) = header.sender() else {
            return Err(fdo::Error::AccessDenied("no sender".into()));
        };
        let allowed = authorized(&self.shared.trust(), &self.shared, connection, sender).await;
        if allowed {
            Ok(sender.to_string())
        } else {
            info!(client = %sender, "refused a keyboard monitor request");
            Err(fdo::Error::AccessDenied("only the screen reader trusted by the compositor may use this interface".into()))
        }
    }
}

async fn authorized(trust: &TrustMode, shared: &Shared, connection: &Connection, sender: &UniqueName<'_>) -> bool {
    let Ok(bus) = fdo::DBusProxy::new(connection).await else { return false };
    match trust {
        TrustMode::Off => false,
        TrustMode::Launched => bus
            .get_connection_unix_process_id(BusName::from(sender.clone()))
            .await
            .is_ok_and(|pid| shared.is_trusted_process(pid, crate::a11y_keyboard::proc_parent)),
        TrustMode::BusName(names) => {
            for name in names {
                let Ok(name) = BusName::try_from(name.as_str()) else { continue };
                if bus.get_name_owner(name).await.is_ok_and(|owner| owner.as_str() == sender.as_str()) {
                    return true;
                }
            }
            false
        }
    }
}

fn register_error(err: RegisterError) -> fdo::Error {
    fdo::Error::LimitsExceeded(match err {
        RegisterError::TooManyClients => "too many keyboard monitor clients".into(),
        RegisterError::TooManyGrabs => "too many key grabs".into(),
    })
}

#[zbus::interface(name = "org.freedesktop.a11y.KeyboardMonitor")]
impl KeyboardMonitor {
    /// Withholds every key from applications and reports it to the caller.
    async fn grab_keyboard(
        &self,
        #[zbus(header)] header: Header<'_>,
        #[zbus(connection)] connection: &Connection,
    ) -> fdo::Result<()> {
        let client = self.authorize(&header, connection).await?;
        self.shared.monitor().set_grab_all(&client, true).map_err(register_error)?;
        info!(%client, "screen reader grabbed the keyboard");
        Ok(())
    }

    async fn ungrab_keyboard(&self, #[zbus(header)] header: Header<'_>) -> fdo::Result<()> {
        if let Some(sender) = header.sender() {
            self.shared.monitor().set_grab_all(sender.as_str(), false).map_err(register_error)?;
        }
        Ok(())
    }

    /// Reports every key to the caller while applications still receive it.
    async fn watch_keyboard(
        &self,
        #[zbus(header)] header: Header<'_>,
        #[zbus(connection)] connection: &Connection,
    ) -> fdo::Result<()> {
        let client = self.authorize(&header, connection).await?;
        self.shared.monitor().set_watched(&client, true).map_err(register_error)?;
        info!(%client, "screen reader is watching the keyboard");
        Ok(())
    }

    async fn unwatch_keyboard(&self, #[zbus(header)] header: Header<'_>) -> fdo::Result<()> {
        if let Some(sender) = header.sender() {
            self.shared.monitor().set_watched(sender.as_str(), false).map_err(register_error)?;
        }
        Ok(())
    }

    /// Replaces the caller's screen-reader modifiers and key combinations.
    async fn set_key_grabs(
        &self,
        modifiers: Vec<u32>,
        keystrokes: Vec<(u32, u32)>,
        #[zbus(header)] header: Header<'_>,
        #[zbus(connection)] connection: &Connection,
    ) -> fdo::Result<()> {
        if modifiers.is_empty() && keystrokes.is_empty() {
            // Clearing never needs authority.
            if let Some(sender) = header.sender() {
                self.shared.monitor().set_key_grabs(sender.as_str(), &[], &[]).map_err(register_error)?;
            }
            return Ok(());
        }
        let client = self.authorize(&header, connection).await?;
        self.shared.monitor().set_key_grabs(&client, &modifiers, &keystrokes).map_err(register_error)?;
        debug!(%client, modifiers = modifiers.len(), keystrokes = keystrokes.len(), "screen reader key grabs set");
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    //! These run against a private `dbus-daemon` when one is installed; they
    //! never touch the developer's session bus.
    use super::*;
    use crate::a11y_keyboard::{KeyContext, KeyInput, ORCA_MONITOR_NAME};
    use std::{
        io::{BufRead, BufReader},
        process::{Child, Command, Stdio},
        time::Duration,
    };

    struct PrivateBus {
        child: Child,
        address: String,
    }

    impl Drop for PrivateBus {
        fn drop(&mut self) {
            let _ = self.child.kill();
            let _ = self.child.wait();
        }
    }

    fn private_bus() -> Option<PrivateBus> {
        let mut child = Command::new("dbus-daemon")
            .args(["--session", "--nofork", "--print-address=1"])
            .stdout(Stdio::piped())
            .stderr(Stdio::null())
            .spawn()
            .map_err(|err| {
                // CI runners ship dbus-daemon; never let these tests pass by skipping there.
                assert!(std::env::var_os("CI").is_none(), "dbus-daemon unavailable in CI: {err}");
                eprintln!("skipping: dbus-daemon unavailable ({err})");
            })
            .ok()?;
        let stdout = child.stdout.take()?;
        let mut line = String::new();
        BufReader::new(stdout).read_line(&mut line).ok()?;
        let address = line.trim().to_owned();
        if address.is_empty() {
            let _ = child.kill();
            return None;
        }
        Some(PrivateBus { child, address })
    }

    fn press(keycode: u32, keysym: u32) -> KeyInput {
        KeyInput { keycode, keysym, raw_keysyms: vec![keysym], unichar: keysym, modifiers: 0, pressed: true, time: 1 }
    }

    async fn connect(address: &str) -> Connection {
        zbus::connection::Builder::address(address).unwrap().build().await.unwrap()
    }

    async fn monitor_proxy(connection: &Connection) -> zbus::Proxy<'static> {
        zbus::Proxy::new(connection, BUS_NAME, OBJECT_PATH, INTERFACE).await.unwrap()
    }

    async fn wait_for_service(address: &str) {
        let probe = connect(address).await;
        let bus = fdo::DBusProxy::new(&probe).await.unwrap();
        for _ in 0..200 {
            if bus.name_has_owner(BusName::try_from(BUS_NAME).unwrap()).await.unwrap_or(false) {
                return;
            }
            tokio::time::sleep(Duration::from_millis(10)).await;
        }
        panic!("service never took {BUS_NAME}");
    }

    fn run<F: std::future::Future<Output = ()>>(future: F) {
        tokio::runtime::Builder::new_current_thread().enable_all().build().unwrap().block_on(future);
    }

    /// Simulates the compositor thread: decide, then hand signals over.
    fn feed(shared: &Shared, bus: &A11yBus, key: &KeyInput) -> bool {
        let decision = shared.monitor().process(key, KeyContext { repeat_delay: 200, ..KeyContext::default() });
        bus.send(decision.deliveries);
        decision.block
    }

    async fn match_key_events(connection: &Connection) -> zbus::MessageStream {
        let rule = zbus::MatchRule::builder()
            .msg_type(zbus::message::Type::Signal)
            .interface(INTERFACE).unwrap()
            .member("KeyEvent").unwrap()
            .build();
        zbus::MessageStream::for_match_rule(rule, connection, None).await.unwrap()
    }

    async fn next_key_event(stream: &mut zbus::MessageStream) -> Option<(bool, u32, u32, u32, u16)> {
        let message = tokio::time::timeout(Duration::from_millis(500), stream.next()).await.ok()??.ok()?;
        message.body().deserialize().ok()
    }

    #[test]
    fn bus_name_policy_needs_the_orca_name_and_signals_are_unicast() {
        let Some(daemon) = private_bus() else { return };
        let shared = Shared::new(TrustMode::BusName(vec![ORCA_MONITOR_NAME.into()]));
        let service = A11yBus::start(shared.clone(), Some(daemon.address.clone())).unwrap();
        run(async {
            wait_for_service(&daemon.address).await;
            let reader = connect(&daemon.address).await;
            let proxy = monitor_proxy(&reader).await;
            let denied = proxy.call_method("WatchKeyboard", &()).await;
            assert!(matches!(denied, Err(zbus::Error::MethodError(ref name, _, _)) if name.as_str() == "org.freedesktop.DBus.Error.AccessDenied"),
                "{denied:?}");
            assert!(!shared.monitor().is_active());

            reader.request_name(ORCA_MONITOR_NAME).await.unwrap();
            let mut events = match_key_events(&reader).await;
            proxy.call_method("WatchKeyboard", &()).await.unwrap();
            proxy.call_method("SetKeyGrabs", &(vec![0xff63_u32], Vec::<(u32, u32)>::new())).await.unwrap();

            // A bystander that asks the bus for every KeyEvent gets nothing.
            let bystander = connect(&daemon.address).await;
            let mut eavesdrop = match_key_events(&bystander).await;

            assert!(!feed(&shared, &service, &press(38, 0x61)));
            assert_eq!(next_key_event(&mut events).await, Some((false, 0, 0x61, 0x61, 38)));
            assert!(feed(&shared, &service, &press(118, 0xff63)), "the screen-reader modifier is grabbed");
            assert_eq!(next_key_event(&mut events).await, Some((false, 0, 0xff63, 0xff63, 118)));
            assert_eq!(next_key_event(&mut eavesdrop).await, None);

            // Giving up the name ends the registration.
            reader.release_name(ORCA_MONITOR_NAME).await.unwrap();
            for _ in 0..200 {
                if !shared.monitor().clients().any(|_| true) { break; }
                tokio::time::sleep(Duration::from_millis(10)).await;
            }
            assert!(shared.monitor().clients().next().is_none());
        });
    }

    #[test]
    fn launched_policy_accepts_only_the_compositor_started_process() {
        let Some(daemon) = private_bus() else { return };
        let shared = Shared::new(TrustMode::Launched);
        let _service = A11yBus::start(shared.clone(), Some(daemon.address.clone())).unwrap();
        run(async {
            wait_for_service(&daemon.address).await;
            let reader = connect(&daemon.address).await;
            // Owning Orca's name proves nothing under this policy.
            reader.request_name(ORCA_MONITOR_NAME).await.unwrap();
            let proxy = monitor_proxy(&reader).await;
            assert!(proxy.call_method("GrabKeyboard", &()).await.is_err());
            shared.add_launched(std::process::id());
            proxy.call_method("GrabKeyboard", &()).await.unwrap();
            assert!(shared.monitor().is_active());
            proxy.call_method("UngrabKeyboard", &()).await.unwrap();
            assert!(!shared.monitor().is_active());
            shared.remove_launched(std::process::id());
            assert!(proxy.call_method("WatchKeyboard", &()).await.is_err());

            shared.set_trust(TrustMode::Off);
            shared.add_launched(std::process::id());
            assert!(proxy.call_method("WatchKeyboard", &()).await.is_err(), "off refuses everyone");
        });
    }
}
