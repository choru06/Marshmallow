// SPDX-License-Identifier: GPL-3.0-or-later
//! Follows system sleep through logind's `PrepareForSleep` signal.
//!
//! libseat tells the compositor about VT switches, but a system suspend
//! leaves the session active: the DRM device is only frozen and thawed by
//! the kernel. After resume the firmware, the GPU or the display may have
//! lost the state the kernel restored (a dock that came back with another
//! mode, a panel left dark, a page flip whose completion never arrived).
//! The native backend therefore wants to know when the system wakes, so it
//! can commit every output's mode again.
//!
//! The watcher runs on its own thread with a private single-threaded tokio
//! runtime, like [`crate::a11y_dbus`]. It never blocks the compositor: each
//! signal becomes a [`SleepEvent`] on a calloop channel. Only signals sent
//! by the current owner of `org.freedesktop.login1` count, so another peer
//! on the system bus cannot make the compositor modeset at will.
#![cfg_attr(not(feature = "native-session"), allow(dead_code))]

use std::thread;

use futures_util::StreamExt;
use smithay::reexports::calloop::channel::{self, Channel, Sender};
use tracing::{debug, info, warn};
use zbus::{fdo, names::BusName, Connection};

pub const LOGIN1: &str = "org.freedesktop.login1";
pub const LOGIN1_PATH: &str = "/org/freedesktop/login1";
pub const LOGIN1_MANAGER: &str = "org.freedesktop.login1.Manager";
pub const PREPARE_FOR_SLEEP: &str = "PrepareForSleep";
/// Bus to watch instead of the system bus. Only the native-session tests
/// set it, to stand in a fake logind on a private bus.
pub const BUS_ADDRESS_ENV: &str = "MARSHMALLOW_LOGIND_BUS_ADDRESS";

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum SleepEvent {
    /// `PrepareForSleep(true)`: the system is about to suspend or hibernate.
    Entering,
    /// `PrepareForSleep(false)`: the system has resumed.
    Woke,
}

impl SleepEvent {
    pub fn from_signal(start: bool) -> Self {
        if start { Self::Entering } else { Self::Woke }
    }
}

/// Starts watching the bus at `address`, or the system bus when `None`.
/// Without a bus or without logind the channel simply never delivers: the
/// compositor keeps running and only loses the wake-up refresh.
pub fn start(address: Option<String>) -> std::io::Result<Channel<SleepEvent>> {
    let (sender, receiver) = channel::channel();
    thread::Builder::new().name("sleep-watch".into()).spawn(move || {
        let runtime = match tokio::runtime::Builder::new_current_thread().enable_all().build() {
            Ok(runtime) => runtime,
            Err(err) => {
                warn!(%err, "cannot start the sleep watcher runtime");
                return;
            }
        };
        runtime.block_on(async move {
            if let Err(err) = watch(address, sender).await {
                warn!(%err, "system sleep is not followed; outputs are not refreshed after resume");
            }
        });
    })?;
    Ok(receiver)
}

async fn connect(address: Option<&str>) -> zbus::Result<Connection> {
    match address {
        Some(address) => zbus::connection::Builder::address(address)?.build().await,
        None => Connection::system().await,
    }
}

async fn login1_owner(bus: &fdo::DBusProxy<'_>) -> Option<String> {
    let name = BusName::try_from(LOGIN1).ok()?;
    bus.get_name_owner(name).await.ok().map(|owner| owner.to_string())
}

async fn watch(address: Option<String>, events: Sender<SleepEvent>) -> zbus::Result<()> {
    let connection = connect(address.as_deref()).await?;
    let bus = fdo::DBusProxy::new(&connection).await?;
    // The rule names no sender: a well-known sender in a match rule is
    // resolved by the bus, but not by every client library's local filter.
    // The owner is checked here instead.
    let rule = zbus::MatchRule::builder()
        .msg_type(zbus::message::Type::Signal)
        .path(LOGIN1_PATH)?
        .interface(LOGIN1_MANAGER)?
        .member(PREPARE_FOR_SLEEP)?
        .build();
    let mut stream = zbus::MessageStream::for_match_rule(rule, &connection, None).await?;
    info!(logind = login1_owner(&bus).await.is_some(), "following system sleep");
    while let Some(message) = stream.next().await {
        let Ok(message) = message else { continue };
        let header = message.header();
        let Some(sender) = header.sender().map(|name| name.to_string()) else { continue };
        // Signals come twice per sleep, so ask the bus every time instead of
        // remembering an owner that may have restarted or given the name up.
        if login1_owner(&bus).await.as_deref() != Some(sender.as_str()) {
            debug!(%sender, "ignoring PrepareForSleep from a peer that is not logind");
            continue;
        }
        let Ok(start) = message.body().deserialize::<bool>() else { continue };
        if events.send(SleepEvent::from_signal(start)).is_err() {
            // The compositor is gone.
            return Ok(());
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    //! These run against a private `dbus-daemon`; they never touch the
    //! system bus.
    use super::*;
    use smithay::reexports::calloop::{channel::Event, EventLoop};
    use std::{
        io::{BufRead, BufReader},
        process::{Child, Command, Stdio},
        time::{Duration, Instant},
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

    fn run<F: std::future::Future>(future: F) -> F::Output {
        tokio::runtime::Builder::new_current_thread().enable_all().build().unwrap().block_on(future)
    }

    async fn emit(connection: &Connection, start: bool) {
        connection.emit_signal(None::<&str>, LOGIN1_PATH, LOGIN1_MANAGER, PREPARE_FOR_SLEEP, &start)
            .await.unwrap();
    }

    async fn join(address: &str, name: Option<&str>) -> Connection {
        let mut builder = zbus::connection::Builder::address(address).unwrap();
        if let Some(name) = name {
            builder = builder.name(name).unwrap();
        }
        builder.build().await.unwrap()
    }

    /// Starts a watcher on its own thread, the way the compositor does, and
    /// collects what it delivers until `count` events arrived or two seconds
    /// passed.
    fn watcher(address: &str, count: usize) -> thread::JoinHandle<Vec<SleepEvent>> {
        let address = address.to_owned();
        thread::spawn(move || {
            let receiver = start(Some(address)).unwrap();
            let mut event_loop: EventLoop<'_, Vec<SleepEvent>> = EventLoop::try_new().unwrap();
            event_loop.handle().insert_source(receiver, |event, _, seen: &mut Vec<SleepEvent>| {
                if let Event::Msg(event) = event { seen.push(event); }
            }).unwrap();
            let mut seen = Vec::new();
            let deadline = Instant::now() + Duration::from_secs(2);
            while seen.len() < count && Instant::now() < deadline {
                event_loop.dispatch(Some(Duration::from_millis(20)), &mut seen).unwrap();
            }
            seen
        })
    }

    /// Long enough for the watcher thread to connect and add its match rule.
    const SUBSCRIBE: Duration = Duration::from_millis(500);

    #[test]
    fn signal_value_maps_to_entering_and_waking() {
        assert_eq!(SleepEvent::from_signal(true), SleepEvent::Entering);
        assert_eq!(SleepEvent::from_signal(false), SleepEvent::Woke);
    }

    #[test]
    fn only_logind_can_announce_sleep() {
        let Some(daemon) = private_bus() else { return };
        // Asks for one event more than logind sends, so an accepted
        // impostor signal would show up in the result.
        let watcher = watcher(&daemon.address, 3);
        run(async {
            let logind = join(&daemon.address, Some(LOGIN1)).await;
            let impostor = join(&daemon.address, None).await;
            tokio::time::sleep(SUBSCRIBE).await;
            emit(&impostor, true).await;
            emit(&logind, true).await;
            emit(&impostor, false).await;
            emit(&logind, false).await;
            emit(&impostor, true).await;
        });
        assert_eq!(watcher.join().unwrap(), [SleepEvent::Entering, SleepEvent::Woke]);
    }

    #[test]
    fn a_restarted_logind_is_followed() {
        let Some(daemon) = private_bus() else { return };
        let watcher = watcher(&daemon.address, 2);
        run(async {
            let first = join(&daemon.address, Some(LOGIN1)).await;
            tokio::time::sleep(SUBSCRIBE).await;
            emit(&first, true).await;
            // The owner is checked when the watcher reads the signal.
            tokio::time::sleep(SUBSCRIBE).await;
            first.release_name(LOGIN1).await.unwrap();
            let second = join(&daemon.address, Some(LOGIN1)).await;
            emit(&first, false).await;
            emit(&second, false).await;
        });
        assert_eq!(watcher.join().unwrap(), [SleepEvent::Entering, SleepEvent::Woke]);
    }

    #[test]
    fn no_bus_leaves_the_compositor_running() {
        let watcher = watcher("unix:path=/nonexistent/marshmallow-sleep-bus", 1);
        assert!(watcher.join().unwrap().is_empty());
    }
}
