// SPDX-License-Identifier: MIT
//! What the compositor offers: `--lock-capability` once for the lock screen and
//! `--blur-watch` for background blur. Nothing is locked, read or drawn.
use crate::clipboard::guard_parent;
use serde_json::{json, Value};
use std::{env, fs, io::{self, Write}, path::Path, sync::mpsc, thread, time::Duration};
use wayland_client::{globals::{registry_queue_init, GlobalListContents}, protocol::wl_registry, Connection, Dispatch, QueueHandle, WEnum};
use wayland_protocols::ext::background_effect::v1::client::ext_background_effect_manager_v1::{self as effect, ExtBackgroundEffectManagerV1};

// ---- the lock screen -----------------------------------------------------------

struct Globals;
impl Dispatch<wl_registry::WlRegistry, GlobalListContents> for Globals {
    fn event(_: &mut Self, _: &wl_registry::WlRegistry, _: wl_registry::Event, _: &GlobalListContents, _: &Connection, _: &QueueHandle<Self>) {}
}

fn session_lock() -> bool {
    let (sender, receiver) = mpsc::channel();
    // A stuck compositor only leaves this thread behind until the process ends.
    thread::spawn(move || {
        let advertised = || {
            let conn = Connection::connect_to_env().ok()?;
            let (globals, _queue) = registry_queue_init::<Globals>(&conn).ok()?;
            Some(globals.contents().with_list(|list| list.iter().any(|global| global.interface == "ext_session_lock_manager_v1")))
        };
        let _ = sender.send(advertised() == Some(true));
    });
    receiver.recv_timeout(Duration::from_secs(2)).unwrap_or(false)
}

/// In the order of StandaloneLogic.lockPamServices.
fn pam_service(directory: &Path) -> &'static str {
    ["swaylock", "login"].into_iter().find(|service| {
        let path = directory.join(service);
        // A FIFO must not be opened: check the type first.
        fs::metadata(&path).is_ok_and(|info| info.is_file()) && fs::File::open(&path).is_ok()
    }).unwrap_or("")
}

pub fn run_lock(emit: fn(&Value) -> io::Result<()>) -> io::Result<u8> {
    // KWin keeps its own screen locker.
    let kwin = env::var("MARSHMALLOW_COMPOSITOR").is_ok_and(|name| name == "kwin");
    emit(&json!({"sessionLock": !kwin && session_lock(), "pamService": pam_service(Path::new("/etc/pam.d"))}))?;
    Ok(0)
}

// ---- background blur -----------------------------------------------------------

#[derive(Default)]
struct Blur { manager: Option<(u32, ExtBackgroundEffectManagerV1)>, waiting: Vec<u32>, available: bool }

impl Blur {
    fn bind(&mut self, registry: &wl_registry::WlRegistry, queue: &QueueHandle<Self>) {
        if self.manager.is_none() && !self.waiting.is_empty() {
            let name = self.waiting.remove(0);
            self.manager = Some((name, registry.bind(name, 1, queue, ())));
        }
    }
}

impl Dispatch<wl_registry::WlRegistry, ()> for Blur {
    fn event(state: &mut Self, registry: &wl_registry::WlRegistry, event: wl_registry::Event, _: &(), _: &Connection, queue: &QueueHandle<Self>) {
        match event {
            wl_registry::Event::Global { name, interface, .. } if interface == "ext_background_effect_manager_v1" => state.waiting.push(name),
            wl_registry::Event::GlobalRemove { name } => {
                state.waiting.retain(|other| *other != name);
                if state.manager.as_ref().is_some_and(|(bound, _)| *bound == name) {
                    if let Some((_, manager)) = state.manager.take() { manager.destroy(); }
                    state.available = false;
                }
            }
            _ => return,
        }
        state.bind(registry, queue);
    }
}

impl Dispatch<ExtBackgroundEffectManagerV1, ()> for Blur {
    fn event(state: &mut Self, manager: &ExtBackgroundEffectManagerV1, event: effect::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        // In-flight events of a removed manager have no current authority.
        if !state.manager.as_ref().is_some_and(|(_, current)| current == manager) { return; }
        if let effect::Event::Capabilities { flags } = event {
            state.available = match flags {
                WEnum::Value(flags) => flags.contains(effect::Capability::Blur),
                WEnum::Unknown(bits) => bits & 1 != 0,
            };
        }
    }
}

/// Prints 0 or 1 at each change, until the compositor or the shell goes away.
pub fn run_blur() -> io::Result<u8> {
    let mut reported = None;
    let mut report = |available: bool| -> io::Result<()> {
        if reported == Some(available) { return Ok(()); }
        reported = Some(available);
        let mut output = io::stdout().lock();
        output.write_all(if available { b"1\n" } else { b"0\n" })?;
        output.flush()
    };
    report(false)?;
    if !guard_parent()? { return Ok(0); }
    let Ok(conn) = Connection::connect_to_env() else { return Ok(0) };
    let mut queue = conn.new_event_queue();
    let mut state = Blur::default();
    let _registry = conn.display().get_registry(&queue.handle(), ());
    while queue.blocking_dispatch(&mut state).is_ok() { report(state.available)?; }
    report(false)?;
    Ok(0)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_first_readable_regular_pam_service_wins() {
        let root = env::temp_dir().join(format!("mm-pam-{}", std::process::id()));
        let _ = fs::remove_dir_all(&root);
        fs::create_dir_all(root.join("swaylock")).unwrap();
        assert_eq!(pam_service(&root), "");
        fs::write(root.join("login"), "").unwrap();
        assert_eq!(pam_service(&root), "login");
        fs::remove_dir(root.join("swaylock")).unwrap();
        fs::write(root.join("swaylock"), "").unwrap();
        assert_eq!(pam_service(&root), "swaylock");
        fs::remove_dir_all(&root).unwrap();
    }
}
