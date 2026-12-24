// SPDX-License-Identifier: GPL-3.0-or-later
//! Key monitoring and grabbing for screen readers.
//!
//! Orca and the AT-SPI `a11y-manager` device backend use the
//! `org.freedesktop.a11y.KeyboardMonitor` D-Bus interface on Wayland. The
//! D-Bus side lives in [`crate::a11y_dbus`]; this module holds everything that
//! decides *which* key event is reported to *which* client and whether the
//! focused Wayland client still receives it. It is written from the interface
//! description (method and signal signatures) and Orca's documented behaviour,
//! not from another compositor's code.
//!
//! Security rules enforced here, independent of who is allowed to register:
//! - Every `KeyEvent` is addressed to one registered client (never broadcast).
//! - While the session is locked nothing is reported and nothing is grabbed,
//!   so lock-screen passwords never reach a monitor.
//! - Emergency keys (VT switch, quit, the screen-reader toggle) are never
//!   grabbed, so a misbehaving monitor cannot trap the keyboard.

use std::{
    collections::{BTreeMap, BTreeSet, HashMap},
    sync::{Arc, Mutex, MutexGuard},
};

/// One key transition as seen by the compositor's keyboard filter.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct KeyInput {
    /// xkb keycode (evdev code + 8), as Smithay reports it.
    pub keycode: u32,
    /// Keysym after the current modifiers were applied.
    pub keysym: u32,
    /// Level-one keysyms of the key in the active layout (Shift not applied).
    pub raw_keysyms: Vec<u32>,
    /// UTF-32 of `keysym`, 0 when it has none.
    pub unichar: u32,
    /// Effective xkb modifier mask (depressed | latched | locked).
    pub modifiers: u32,
    pub pressed: bool,
    /// Event time in milliseconds.
    pub time: u32,
}

/// Arguments of the `KeyEvent(b released, u state, u keysym, u unichar, q keycode)` signal.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct KeyEventArgs {
    pub released: bool,
    pub state: u32,
    pub keysym: u32,
    pub unichar: u32,
    pub keycode: u16,
}

impl KeyEventArgs {
    fn from_input(key: &KeyInput) -> Self {
        Self {
            released: !key.pressed,
            state: key.modifiers,
            keysym: key.keysym,
            unichar: key.unichar,
            keycode: u16::try_from(key.keycode).unwrap_or(u16::MAX),
        }
    }
}

/// A signal that must be sent to exactly one bus client.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Delivery {
    /// Unique bus name (`:1.42`) of the receiving client.
    pub client: String,
    pub event: KeyEventArgs,
}

/// Facts about the session that the monitor cannot see by itself.
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq)]
pub struct KeyContext {
    /// The session lock is engaged (or pending).
    pub locked: bool,
    /// The key triggers a compositor emergency action and must not be grabbed.
    pub exempt: bool,
    /// Keyboard repeat delay in milliseconds; a second press of a grabbed
    /// modifier within it is passed through (double-tap Caps Lock toggles it).
    pub repeat_delay: u32,
}

/// Outcome of [`KeyMonitor::process`].
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Decision {
    /// The focused client must not receive this key event.
    pub block: bool,
    pub deliveries: Vec<Delivery>,
}

#[derive(Debug, Clone, Default, PartialEq, Eq)]
struct Client {
    watched: bool,
    grab_all: bool,
    /// Keysyms that act as screen-reader modifiers (e.g. Insert, Caps_Lock).
    modifiers: BTreeSet<u32>,
    /// `(keysym, modifier mask)` pairs that are consumed when pressed.
    keystrokes: BTreeSet<(u32, u32)>,
    /// Keycodes of this client's modifiers that are currently held and grabbed.
    held_modifiers: BTreeSet<u32>,
}

impl Client {
    fn is_empty(&self) -> bool {
        !self.watched && !self.grab_all && self.modifiers.is_empty() && self.keystrokes.is_empty()
    }

    fn matches_keystroke(&self, key: &KeyInput) -> bool {
        self.keystrokes.iter().any(|&(keysym, mask)| {
            mask == key.modifiers && (keysym == key.keysym || key.raw_keysyms.contains(&keysym))
        })
    }
}

/// Upper bounds so a client cannot make every key press expensive.
pub const MAX_GRABBED_MODIFIERS: usize = 16;
pub const MAX_GRABBED_KEYSTROKES: usize = 4096;
/// More registered clients than this are refused.
pub const MAX_CLIENTS: usize = 8;

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum RegisterError {
    TooManyClients,
    TooManyGrabs,
}

/// Per-client watch and grab state plus the keys currently held back.
#[derive(Debug, Default)]
pub struct KeyMonitor {
    clients: BTreeMap<String, Client>,
    /// Pressed keycodes that were withheld from the focused client, with the
    /// clients that grabbed them. Their releases are withheld too.
    suppressed: HashMap<u32, BTreeSet<String>>,
    /// Last press time of each grabbed modifier keysym.
    last_modifier_press: HashMap<u32, u32>,
}

impl KeyMonitor {
    pub fn is_active(&self) -> bool {
        !self.clients.is_empty() || !self.suppressed.is_empty()
    }

    #[cfg(test)]
    pub fn clients(&self) -> impl Iterator<Item = &str> {
        self.clients.keys().map(String::as_str)
    }

    fn client_mut(&mut self, name: &str) -> Result<&mut Client, RegisterError> {
        if !self.clients.contains_key(name) && self.clients.len() >= MAX_CLIENTS {
            return Err(RegisterError::TooManyClients);
        }
        Ok(self.clients.entry(name.to_owned()).or_default())
    }

    fn prune(&mut self, name: &str) {
        if self.clients.get(name).is_some_and(Client::is_empty) {
            self.clients.remove(name);
        }
    }

    pub fn set_watched(&mut self, name: &str, watched: bool) -> Result<(), RegisterError> {
        if watched {
            self.client_mut(name)?.watched = true;
        } else if let Some(client) = self.clients.get_mut(name) {
            client.watched = false;
        }
        self.prune(name);
        Ok(())
    }

    pub fn set_grab_all(&mut self, name: &str, grab: bool) -> Result<(), RegisterError> {
        if grab {
            self.client_mut(name)?.grab_all = true;
        } else if let Some(client) = self.clients.get_mut(name) {
            client.grab_all = false;
        }
        self.prune(name);
        Ok(())
    }

    /// Replaces the client's modifier and keystroke grabs.
    pub fn set_key_grabs(
        &mut self,
        name: &str,
        modifiers: &[u32],
        keystrokes: &[(u32, u32)],
    ) -> Result<(), RegisterError> {
        if modifiers.len() > MAX_GRABBED_MODIFIERS || keystrokes.len() > MAX_GRABBED_KEYSTROKES {
            return Err(RegisterError::TooManyGrabs);
        }
        if modifiers.is_empty() && keystrokes.is_empty() && !self.clients.contains_key(name) {
            return Ok(());
        }
        let client = self.client_mut(name)?;
        client.modifiers = modifiers.iter().copied().collect();
        client.keystrokes = keystrokes.iter().copied().collect();
        self.prune(name);
        Ok(())
    }

    /// Forgets a client (bus disconnect, revoked trust). Keys it still holds
    /// stay withheld until released, because their presses never reached the
    /// focused client either.
    pub fn remove(&mut self, name: &str) -> bool {
        self.clients.remove(name).is_some()
    }

    pub fn clear(&mut self) {
        self.clients.clear();
    }

    /// Decides what happens to one key transition.
    pub fn process(&mut self, key: &KeyInput, context: KeyContext) -> Decision {
        if key.pressed {
            self.process_press(key, context)
        } else {
            self.process_release(key, context)
        }
    }

    fn process_press(&mut self, key: &KeyInput, context: KeyContext) -> Decision {
        if self.suppressed.contains_key(&key.keycode) {
            // A press without an intervening release (e.g. device glitch):
            // keep the earlier owner and never leak half a key to the client.
            return Decision { block: true, deliveries: Vec::new() };
        }
        if context.locked || self.clients.is_empty() {
            return Decision::default();
        }
        let is_modifier = self.clients.values().any(|client| client.modifiers.contains(&key.keysym));
        let mut modifier_first_press = false;
        if is_modifier {
            let previous = self.last_modifier_press.insert(key.keysym, key.time);
            let double = previous.is_some_and(|previous| key.time.wrapping_sub(previous) <= context.repeat_delay);
            if double {
                // Second tap: hand the key to the focused client so the
                // modifier keeps its normal meaning (e.g. Caps Lock toggles).
                self.last_modifier_press.remove(&key.keysym);
            } else {
                modifier_first_press = true;
            }
        }
        let mut grabbers = BTreeSet::new();
        let mut deliveries = Vec::new();
        let event = KeyEventArgs::from_input(key);
        for (name, client) in &mut self.clients {
            let grabs = !context.exempt
                && (client.grab_all
                    || !client.held_modifiers.is_empty()
                    || (modifier_first_press && client.modifiers.contains(&key.keysym))
                    || (!client.modifiers.contains(&key.keysym) && client.matches_keystroke(key)));
            if grabs {
                grabbers.insert(name.clone());
                if modifier_first_press && client.modifiers.contains(&key.keysym) {
                    client.held_modifiers.insert(key.keycode);
                }
            }
            if grabs || client.watched {
                deliveries.push(Delivery { client: name.clone(), event });
            }
        }
        let block = !grabbers.is_empty();
        if block {
            self.suppressed.insert(key.keycode, grabbers);
        }
        Decision { block, deliveries }
    }

    fn process_release(&mut self, key: &KeyInput, context: KeyContext) -> Decision {
        let owners = self.suppressed.remove(&key.keycode);
        for client in self.clients.values_mut() {
            client.held_modifiers.remove(&key.keycode);
        }
        let block = owners.is_some();
        if context.locked {
            return Decision { block, deliveries: Vec::new() };
        }
        let owners = owners.unwrap_or_default();
        let event = KeyEventArgs::from_input(key);
        let deliveries = self.clients.iter()
            .filter(|(name, client)| client.watched || owners.contains(*name))
            .map(|(name, _)| Delivery { client: name.clone(), event })
            .collect();
        Decision { block, deliveries }
    }
}

/// Who may register with the keyboard monitor.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum TrustMode {
    /// Only the screen reader process started by the compositor
    /// (`toggle-screen-reader` or `screen_reader_autostart`), by PID.
    Launched,
    /// Any connection that owns one of these well-known bus names. This is
    /// what GNOME (Mutter) and KDE (KWin) do; any unsandboxed program of the
    /// same user can claim such a name, so it is weaker.
    BusName(Vec<String>),
    /// The interface is not offered.
    Off,
}

/// The name Orca (through AT-SPI's a11y-manager backend) requests before it
/// calls the keyboard monitor.
pub const ORCA_MONITOR_NAME: &str = "org.gnome.Orca.KeyboardMonitor";

/// State shared between the compositor thread and the D-Bus thread.
#[derive(Debug)]
pub struct Shared {
    monitor: Mutex<KeyMonitor>,
    trust: Mutex<TrustMode>,
    launched: Mutex<BTreeSet<u32>>,
}

impl Shared {
    pub fn new(trust: TrustMode) -> Arc<Self> {
        Arc::new(Self {
            monitor: Mutex::new(KeyMonitor::default()),
            trust: Mutex::new(trust),
            launched: Mutex::new(BTreeSet::new()),
        })
    }

    pub fn monitor(&self) -> MutexGuard<'_, KeyMonitor> {
        self.monitor.lock().unwrap_or_else(|poison| poison.into_inner())
    }

    pub fn trust(&self) -> TrustMode {
        self.trust.lock().unwrap_or_else(|poison| poison.into_inner()).clone()
    }

    /// Changes the policy. Registrations made under the old policy end.
    pub fn set_trust(&self, trust: TrustMode) {
        let mut current = self.trust.lock().unwrap_or_else(|poison| poison.into_inner());
        if *current != trust {
            *current = trust;
            drop(current);
            self.monitor().clear();
        }
    }

    pub fn add_launched(&self, pid: u32) {
        self.launched.lock().unwrap_or_else(|poison| poison.into_inner()).insert(pid);
    }

    pub fn remove_launched(&self, pid: u32) {
        self.launched.lock().unwrap_or_else(|poison| poison.into_inner()).remove(&pid);
    }

    pub fn is_launched(&self, pid: u32) -> bool {
        self.launched.lock().unwrap_or_else(|poison| poison.into_inner()).contains(&pid)
    }

    /// True for a screen reader the compositor started, or a process it
    /// started in turn (a launcher script that forks the real reader).
    /// `parent_of` returns a process's parent; [`proc_parent`] in production.
    pub fn is_trusted_process(&self, pid: u32, parent_of: impl Fn(u32) -> Option<u32>) -> bool {
        let mut current = pid;
        for _ in 0..MAX_ANCESTRY {
            if current <= 1 {
                return false;
            }
            if self.is_launched(current) {
                return true;
            }
            match parent_of(current) {
                Some(parent) => current = parent,
                None => return false,
            }
        }
        false
    }
}

/// How many parent links [`Shared::is_trusted_process`] follows.
const MAX_ANCESTRY: usize = 8;

/// Parent process id from `/proc/<pid>/stat`.
pub fn proc_parent(pid: u32) -> Option<u32> {
    let stat = std::fs::read_to_string(format!("/proc/{pid}/stat")).ok()?;
    parse_stat_parent(&stat)
}

/// `pid (comm) state ppid ...`; `comm` may itself contain spaces and `)`.
fn parse_stat_parent(stat: &str) -> Option<u32> {
    let rest = &stat[stat.rfind(')')? + 1..];
    let mut fields = rest.split_whitespace();
    fields.next()?;
    fields.next()?.parse().ok()
}

/// `[accessibility]` settings.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct AccessibilityConfig {
    /// Who may use the keyboard monitor.
    pub keyboard_monitor: TrustMode,
    /// Command for the `toggle-screen-reader` action and autostart.
    pub screen_reader: Vec<String>,
    /// Start the screen reader with the session.
    pub screen_reader_autostart: bool,
    /// Sticky keys and bounce keys.
    pub keys: crate::a11y_keys::Settings,
    /// Slow keys: how long a key has to be held, in milliseconds; 0 is off.
    pub slow_keys_ms: u32,
    /// Mouse keys: the numeric keypad moves the pointer and clicks.
    pub mouse_keys: bool,
}

impl Default for AccessibilityConfig {
    fn default() -> Self {
        Self {
            keyboard_monitor: TrustMode::Launched,
            screen_reader: vec!["orca".to_owned()],
            screen_reader_autostart: false,
            keys: crate::a11y_keys::Settings::default(),
            slow_keys_ms: 0,
            mouse_keys: false,
        }
    }
}

/// Parses `[accessibility] keyboard_monitor`.
pub fn parse_trust(mode: Option<&str>, names: Option<Vec<String>>) -> Result<TrustMode, String> {
    let names = names.unwrap_or_else(|| vec![ORCA_MONITOR_NAME.to_owned()]);
    for name in &names {
        if !valid_well_known_name(name) {
            return Err(format!("accessibility.allowed_bus_names: {name:?} is not a well-known bus name"));
        }
    }
    match mode.unwrap_or("launched") {
        "launched" => Ok(TrustMode::Launched),
        "bus-name" if names.is_empty() => Err("accessibility.allowed_bus_names must not be empty for bus-name".into()),
        "bus-name" => Ok(TrustMode::BusName(names)),
        "off" => Ok(TrustMode::Off),
        other => Err(format!("accessibility.keyboard_monitor: unknown value {other:?} (launched, bus-name or off)")),
    }
}

/// A D-Bus well-known name: 2+ dot-separated elements of `[A-Za-z0-9_-]`,
/// not starting with a digit or `:`.
fn valid_well_known_name(name: &str) -> bool {
    if name.len() > 255 || name.starts_with(':') {
        return false;
    }
    let mut elements = 0;
    for element in name.split('.') {
        elements += 1;
        let mut chars = element.chars();
        let Some(first) = chars.next() else { return false };
        if first.is_ascii_digit() || !(first.is_ascii_alphanumeric() || first == '_' || first == '-') {
            return false;
        }
        if !chars.all(|c| c.is_ascii_alphanumeric() || c == '_' || c == '-') {
            return false;
        }
    }
    elements >= 2
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn launched_trust_covers_children_of_the_started_reader_only() {
        let shared = Shared::new(TrustMode::Launched);
        shared.add_launched(100);
        // 300 is a child of 200, a child of 100; 400 descends from init.
        let parent = |pid| match pid { 300 => Some(200), 200 => Some(100), 100 => Some(1), 400 => Some(1), _ => None };
        assert!(shared.is_trusted_process(100, parent));
        assert!(shared.is_trusted_process(300, parent));
        assert!(!shared.is_trusted_process(400, parent));
        assert!(!shared.is_trusted_process(1, parent));
        shared.remove_launched(100);
        assert!(!shared.is_trusted_process(300, parent));
        // A parent loop never hangs.
        assert!(!shared.is_trusted_process(7, |pid| Some(if pid == 7 { 8 } else { 7 })));
    }

    #[test]
    fn stat_parent_survives_odd_command_names() {
        assert_eq!(parse_stat_parent("42 (a b) c) S 17 42 42 0"), Some(17));
        assert_eq!(parse_stat_parent("garbage"), None);
        assert_eq!(proc_parent(std::process::id()).map(|ppid| ppid > 0), Some(true));
    }

    const INSERT: u32 = 0xff63;
    const CAPS: u32 = 0xffe5;
    const H: u32 = 0x68;
    const SHIFT_H: u32 = 0x48;
    const SHIFT_MASK: u32 = 1;
    const KEY_INSERT: u32 = 118;
    const KEY_H: u32 = 43;
    const KEY_A: u32 = 38;

    fn key(keycode: u32, keysym: u32, pressed: bool, time: u32) -> KeyInput {
        KeyInput { keycode, keysym, raw_keysyms: vec![keysym], unichar: 0, modifiers: 0, pressed, time }
    }

    fn ctx() -> KeyContext {
        KeyContext { repeat_delay: 200, ..KeyContext::default() }
    }

    fn names(decision: &Decision) -> Vec<&str> {
        decision.deliveries.iter().map(|d| d.client.as_str()).collect()
    }

    #[test]
    fn nobody_registered_passes_everything_and_reports_nothing() {
        let mut monitor = KeyMonitor::default();
        assert_eq!(monitor.process(&key(KEY_A, 0x61, true, 1), ctx()), Decision::default());
        assert!(!monitor.is_active());
    }

    #[test]
    fn watch_reports_presses_and_releases_only_to_the_watcher() {
        let mut monitor = KeyMonitor::default();
        monitor.set_watched(":1.5", true).unwrap();
        monitor.set_key_grabs(":1.9", &[], &[(0x7a, 0)]).unwrap();
        let press = monitor.process(&key(KEY_A, 0x61, true, 1), ctx());
        assert!(!press.block);
        assert_eq!(names(&press), [":1.5"]);
        assert_eq!(press.deliveries[0].event,
            KeyEventArgs { released: false, state: 0, keysym: 0x61, unichar: 0, keycode: KEY_A as u16 });
        let release = monitor.process(&key(KEY_A, 0x61, false, 2), ctx());
        assert!(!release.block);
        assert!(release.deliveries[0].event.released);
        monitor.set_watched(":1.5", false).unwrap();
        assert!(monitor.process(&key(KEY_A, 0x61, true, 3), ctx()).deliveries.is_empty());
    }

    #[test]
    fn grabbed_keystroke_is_withheld_with_its_release_and_goes_to_the_grabber() {
        let mut monitor = KeyMonitor::default();
        monitor.set_key_grabs(":1.5", &[], &[(H, SHIFT_MASK)]).unwrap();
        // Unshifted h is not the registered combination.
        assert!(!monitor.process(&key(KEY_H, H, true, 1), ctx()).block);
        assert!(!monitor.process(&key(KEY_H, H, false, 2), ctx()).block);
        // Shift+h matches via the level-one keysym even though xkb yields H.
        let mut shifted = KeyInput { modifiers: SHIFT_MASK, raw_keysyms: vec![H], ..key(KEY_H, SHIFT_H, true, 3) };
        let press = monitor.process(&shifted, ctx());
        assert!(press.block);
        assert_eq!(names(&press), [":1.5"]);
        shifted.pressed = false;
        // Shift was already released: the release still belongs to the grab.
        shifted.modifiers = 0;
        let release = monitor.process(&shifted, ctx());
        assert!(release.block);
        assert_eq!(names(&release), [":1.5"]);
        assert!(!monitor.process(&key(KEY_H, H, false, 5), ctx()).block, "stale release passes");
    }

    #[test]
    fn modifier_first_press_grabs_following_keys_and_double_tap_passes() {
        let mut monitor = KeyMonitor::default();
        monitor.set_key_grabs(":1.5", &[INSERT], &[]).unwrap();
        monitor.set_watched(":1.6", true).unwrap();
        let first = monitor.process(&key(KEY_INSERT, INSERT, true, 1000), ctx());
        assert!(first.block);
        assert_eq!(names(&first), [":1.5", ":1.6"]);
        // Insert+A belongs to the screen reader.
        let chord = monitor.process(&key(KEY_A, 0x61, true, 1050), ctx());
        assert!(chord.block);
        assert!(monitor.process(&key(KEY_A, 0x61, false, 1060), ctx()).block);
        assert!(monitor.process(&key(KEY_INSERT, INSERT, false, 1070), ctx()).block);
        // After the modifier is released, plain keys pass again.
        assert!(!monitor.process(&key(KEY_A, 0x61, true, 1100), ctx()).block);
        assert!(!monitor.process(&key(KEY_A, 0x61, false, 1110), ctx()).block);
        // A second tap within the repeat delay reaches the focused client.
        let second = monitor.process(&key(KEY_INSERT, INSERT, true, 1150), ctx());
        assert!(!second.block);
        assert!(!monitor.process(&key(KEY_INSERT, INSERT, false, 1160), ctx()).block);
        // A slow press is a new first press.
        assert!(monitor.process(&key(KEY_INSERT, INSERT, true, 5000), ctx()).block);
    }

    #[test]
    fn grab_all_takes_every_key_but_never_exempt_ones() {
        let mut monitor = KeyMonitor::default();
        monitor.set_grab_all(":1.5", true).unwrap();
        assert!(monitor.process(&key(KEY_A, 0x61, true, 1), ctx()).block);
        assert!(monitor.process(&key(KEY_A, 0x61, false, 2), ctx()).block);
        let exempt = KeyContext { exempt: true, ..ctx() };
        let vt = monitor.process(&key(67, 0x1008fe01, true, 3), exempt);
        assert!(!vt.block);
        assert!(vt.deliveries.is_empty(), "a grab without watch reports only grabbed keys");
        monitor.set_grab_all(":1.5", false).unwrap();
        assert!(!monitor.is_active());
    }

    #[test]
    fn locked_session_reports_and_grabs_nothing() {
        let mut monitor = KeyMonitor::default();
        monitor.set_watched(":1.5", true).unwrap();
        monitor.set_grab_all(":1.5", true).unwrap();
        monitor.set_key_grabs(":1.5", &[CAPS], &[(0x61, 0)]).unwrap();
        let locked = KeyContext { locked: true, ..ctx() };
        for (code, sym) in [(KEY_A, 0x61), (66, CAPS)] {
            assert_eq!(monitor.process(&key(code, sym, true, 1), locked), Decision::default());
            assert_eq!(monitor.process(&key(code, sym, false, 2), locked), Decision::default());
        }
    }

    #[test]
    fn release_of_a_key_grabbed_before_the_lock_stays_withheld_but_unreported() {
        let mut monitor = KeyMonitor::default();
        monitor.set_grab_all(":1.5", true).unwrap();
        assert!(monitor.process(&key(KEY_A, 0x61, true, 1), ctx()).block);
        let locked = KeyContext { locked: true, ..ctx() };
        let release = monitor.process(&key(KEY_A, 0x61, false, 2), locked);
        assert!(release.block);
        assert!(release.deliveries.is_empty());
    }

    #[test]
    fn removed_client_stops_receiving_but_its_held_key_release_is_withheld() {
        let mut monitor = KeyMonitor::default();
        monitor.set_grab_all(":1.5", true).unwrap();
        assert!(monitor.process(&key(KEY_A, 0x61, true, 1), ctx()).block);
        assert!(monitor.remove(":1.5"));
        let release = monitor.process(&key(KEY_A, 0x61, false, 2), ctx());
        assert!(release.block);
        assert!(release.deliveries.is_empty());
        assert!(!monitor.is_active());
    }

    #[test]
    fn limits_refuse_oversized_registrations() {
        let mut monitor = KeyMonitor::default();
        let mods = vec![INSERT; MAX_GRABBED_MODIFIERS + 1];
        assert_eq!(monitor.set_key_grabs(":1.1", &mods, &[]), Err(RegisterError::TooManyGrabs));
        for index in 0..MAX_CLIENTS {
            monitor.set_watched(&format!(":1.{index}"), true).unwrap();
        }
        assert_eq!(monitor.set_watched(":1.99", true), Err(RegisterError::TooManyClients));
        // Turning things off never needs a slot.
        assert_eq!(monitor.set_grab_all(":1.99", false), Ok(()));
        assert_eq!(monitor.set_key_grabs(":1.99", &[], &[]), Ok(()));
    }

    #[test]
    fn trust_policy_parsing() {
        assert_eq!(parse_trust(None, None), Ok(TrustMode::Launched));
        assert_eq!(parse_trust(Some("off"), None), Ok(TrustMode::Off));
        assert_eq!(parse_trust(Some("bus-name"), None),
            Ok(TrustMode::BusName(vec![ORCA_MONITOR_NAME.to_owned()])));
        assert!(parse_trust(Some("bus-name"), Some(Vec::new())).is_err());
        assert!(parse_trust(Some("anyone"), None).is_err());
        for bad in [":1.5", "orca", "org..x", "org.9x", "org.x y"] {
            assert!(parse_trust(Some("bus-name"), Some(vec![bad.into()])).is_err(), "{bad}");
        }
        assert!(parse_trust(Some("bus-name"), Some(vec!["org.example.Reader-2.Monitor".into()])).is_ok());
    }

    #[test]
    fn changing_trust_ends_existing_registrations() {
        let shared = Shared::new(TrustMode::Launched);
        shared.monitor().set_watched(":1.5", true).unwrap();
        shared.set_trust(TrustMode::Launched);
        assert!(shared.monitor().is_active(), "unchanged policy keeps clients");
        shared.set_trust(TrustMode::Off);
        assert!(!shared.monitor().is_active());
        shared.add_launched(42);
        assert!(shared.is_launched(42));
        shared.remove_launched(42);
        assert!(!shared.is_launched(42));
    }
}
