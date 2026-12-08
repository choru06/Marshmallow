// SPDX-License-Identifier: GPL-3.0-or-later
//! Explicit config reloads: bounded background reads and atomic application.

use std::{
    path::PathBuf,
    sync::mpsc::{self, Receiver, TryRecvError},
};

use tracing::{debug, info, warn};

use crate::{config::{self, Config, ConfigError}, state::State};

/// Only one read/parse job may exist at a time. Repeated shortcuts coalesce;
/// a slow file system cannot create unbounded workers or stall input dispatch.
#[derive(Default)]
pub struct ReloadTask {
    receiver: Option<Receiver<Result<Config, ConfigError>>>,
    queued: Option<(PathBuf, Option<PathBuf>)>,
}

impl ReloadTask {
    pub fn request(&mut self, path: PathBuf, profile: Option<PathBuf>) -> std::io::Result<bool> {
        if self.receiver.is_some() {
            // Keep one newest request, not one worker per shortcut. Reading
            // again after this job also observes an editor's atomic replacement.
            self.queued = Some((path, profile));
            return Ok(false);
        }
        let (sender, receiver) = mpsc::sync_channel(1);
        let _worker = std::thread::Builder::new().name("mm-config-read".into()).spawn(move || {
            let result = config::load_existing(&path).and_then(|mut loaded| {
                if let Some(profile) = profile {
                    config::load_zone_profile(&mut loaded, &profile)?;
                }
                Ok(loaded)
            });
            let _ = sender.send(result);
        })?;
        self.receiver = Some(receiver);
        Ok(true)
    }

    fn poll(&mut self) -> Option<Result<Config, ConfigError>> {
        let result = match self.receiver.as_ref()?.try_recv() {
            Ok(result) => result,
            Err(TryRecvError::Empty) => return None,
            Err(TryRecvError::Disconnected) => Err(ConfigError::Read("reload worker stopped".into())),
        };
        self.receiver = None;
        if let Some((path, profile)) = self.queued.take() {
            // Do not publish a result superseded while the worker was running.
            return match self.request(path, profile) {
                Ok(_) => None,
                Err(err) => Some(Err(ConfigError::Read(err.to_string()))),
            };
        }
        Some(result)
    }
}

impl State {
    pub fn request_config_reload(&mut self) {
        if self.lock.is_locked() {
            return;
        }
        let Some(path) = self.config_path.clone() else {
            warn!("cannot reload config: no config path is available");
            return;
        };
        match self.config_reload.request(path, self.zone_profile_path.clone()) {
            Ok(true) => info!("config reload requested"),
            Ok(false) => debug!("config reload already pending"),
            Err(err) => warn!(%err, "cannot start config reload; keeping current config"),
        }
    }

    /// Called after dispatch. A result waits until lock/grab/held-key activity
    /// is over so changing a keymap cannot split an input interaction.
    pub fn poll_config_reload(&mut self) {
        if self.lock.is_locked()
            || self.seat.get_keyboard().is_some_and(|keyboard|
                keyboard.is_grabbed() || !keyboard.pressed_keys().is_empty())
            || self.seat.get_pointer().is_some_and(|pointer| pointer.is_grabbed())
            || self.seat.get_touch().is_some_and(|touch| touch.is_grabbed())
        {
            return;
        }
        let Some(result) = self.config_reload.poll() else {
            return;
        };
        match result.and_then(|config| self.apply_config(config)) {
            Ok(()) => info!("config reloaded; autostart remains startup-only"),
            Err(err) => warn!(%err, "config reload rejected; keeping current config"),
        }
    }

    fn apply_config(&mut self, config: Config) -> Result<(), ConfigError> {
        let keyboard = self.seat.get_keyboard()
            .ok_or_else(|| ConfigError::Keyboard("seat has no keyboard".into()))?;
        if !self.config.keyboard.same_keymap(&config.keyboard) {
            // Smithay builds the new keymap before changing any keyboard
            // state. This is the last fallible step before config publication.
            keyboard.set_xkb_config(self, config.keyboard.xkb_config())
                .map_err(|err| ConfigError::Keyboard(err.to_string()))?;
        }
        let old_repeat = (self.config.keyboard.repeat_rate.unwrap_or(25),
            self.config.keyboard.repeat_delay.unwrap_or(200));
        let new_repeat = (config.keyboard.repeat_rate.unwrap_or(25),
            config.keyboard.repeat_delay.unwrap_or(200));
        if old_repeat != new_repeat {
            keyboard.change_repeat_info(new_repeat.0, new_repeat.1);
        }
        let membership_changed = self.config.workspace_window_control != config.workspace_window_control;
        self.config = config;
        // No spawn call here: reloading autostart data never launches programs.
        if membership_changed {
            self.refresh_membership_subscribers();
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::{config::Action, state::LockState, test_support::TestServer};
    use std::{fs, sync::atomic::{AtomicUsize, Ordering}, time::{Duration, Instant}};

    static NEXT_FILE: AtomicUsize = AtomicUsize::new(0);

    struct ConfigFile { directory: PathBuf, path: PathBuf }

    impl ConfigFile {
        fn new(text: &str) -> Self {
            let directory = std::env::temp_dir().join(format!("mm-reload-{}-{}",
                std::process::id(), NEXT_FILE.fetch_add(1, Ordering::Relaxed)));
            fs::create_dir(&directory).unwrap();
            let path = directory.join("config.toml");
            fs::write(&path, text).unwrap();
            Self { directory, path }
        }
    }

    impl Drop for ConfigFile {
        fn drop(&mut self) { let _ = fs::remove_dir_all(&self.directory); }
    }

    fn finish_reload(server: &mut TestServer) {
        let deadline = Instant::now() + Duration::from_secs(5);
        while server.state.config_reload.receiver.is_some() {
            server.pump();
            assert!(Instant::now() < deadline, "reload did not complete");
        }
    }

    #[test]
    fn reload_preserves_the_editor_profile_and_rejects_an_invalid_update() {
        let file = ConfigFile::new("drag_snap = false");
        let profile = file.directory.join("marshmallow-snap-zones.toml");
        fs::write(&profile, "version = 1\n[snap_zones]\nwork = [0, 0, 6000, 10000]\n").unwrap();
        let mut server = TestServer::new();
        config::load_zone_profile(&mut server.state.config, &profile).unwrap();
        server.state.config_path = Some(file.path.clone());
        server.state.zone_profile_path = Some(profile.clone());
        let original_zones = server.state.config.snap_zones.clone();

        server.state.run_action(Action::ReloadConfig);
        finish_reload(&mut server);
        assert!(!server.state.config.drag_snap);
        assert!(server.state.config.drag_snap_zones);
        assert_eq!(server.state.config.snap_zones, original_zones);

        fs::write(&file.path, "drag_snap = true").unwrap();
        fs::write(&profile, "version = 1\n[snap_zones]\nwork = [0, 0, 6000, 10000, 10000]\n").unwrap();
        server.state.run_action(Action::ReloadConfig);
        finish_reload(&mut server);
        assert!(!server.state.config.drag_snap);
        assert_eq!(server.state.config.snap_zones, original_zones);
    }

    #[test]
    fn reload_action_applies_bindings_and_repeat_without_replacing_the_keymap() {
        let file = ConfigFile::new("drag_snap = false\n[ keyboard ]\nrepeat_rate = 37\nrepeat_delay = 450\n\
            [[binding]]\nkeys = 'Alt+F5'\naction = 'reload-config'");
        let mut server = TestServer::new();
        let mut client = server.connect();
        let keymaps_before = client.data.keymap_events;
        server.state.config_path = Some(file.path.clone());
        server.state.run_action(Action::ReloadConfig);
        finish_reload(&mut server);
        server.roundtrip(&mut client);
        assert!(!server.state.config.drag_snap);
        assert_eq!(client.data.keyboard_repeat, Some((37, 450)));
        assert_eq!(client.data.keymap_events, keymaps_before);
        let combo = config::parse_combo("Alt+F5").unwrap();
        assert_eq!(config::find_binding(&server.state.config.bindings, combo.modifiers, &[combo.keysym])
            .map(|binding| &binding.action), Some(&Action::ReloadConfig));
    }

    #[test]
    fn a_ready_reload_waits_for_the_last_pressed_key_before_changing_client_keymaps() {
        use smithay::{
            backend::input::KeyState,
            input::keyboard::{FilterResult, Keycode},
            utils::SERIAL_COUNTER,
        };

        let file = ConfigFile::new("drag_snap = false\n[keyboard]\nlayout = 'de'\n\
            repeat_rate = 37\nrepeat_delay = 450");
        let mut server = TestServer::new();
        // Empty XKB layout defaults to US on many systems. Establish a
        // concrete starting layout so this test requires a real keymap change.
        let initial = config::parse("[keyboard]\nlayout = 'us'").unwrap();
        server.state.apply_config(initial).expect("initial US keymap");
        let mut client = server.connect();
        let window = server.window(&mut client, 120, 80);
        assert_eq!(client.data.keyboard_focus.as_ref(), Some(&window.surface));
        let previous = server.state.config.clone();
        let previous_repeat = client.data.keyboard_repeat;
        let previous_keymaps = client.data.keymap_events;
        assert!(previous_keymaps > 0, "client must receive the initial keymap");
        let keyboard = server.state.seat.get_keyboard().unwrap();
        let keycode = Keycode::new(38); // evdev KEY_A plus the XKB offset.
        let _ = keyboard.input(&mut server.state, keycode, KeyState::Pressed,
            SERIAL_COUNTER.next_serial(), 1, |_, _, _| FilterResult::<()>::Forward);
        assert!(keyboard.pressed_keys().contains(&keycode));
        server.state.config_path = Some(file.path.clone());
        server.state.run_action(Action::ReloadConfig);

        // Wait for the real file worker, then put its result back in a ready
        // channel. Otherwise a slow read could make the blocked-state
        // assertions pass without ever exercising held-key deferral.
        let result = server.state.config_reload.receiver.take().unwrap()
            .recv_timeout(Duration::from_secs(5)).expect("config reader must finish");
        assert!(result.is_ok());
        let (sender, receiver) = mpsc::sync_channel(1);
        sender.send(result).unwrap();
        drop(sender);
        server.state.config_reload.receiver = Some(receiver);

        server.roundtrip(&mut client);
        assert_eq!(client.data.keyboard_keys.len(), 1);
        assert_eq!(server.state.config, previous);
        assert_eq!(client.data.keyboard_repeat, previous_repeat);
        assert_eq!(client.data.keymap_events, previous_keymaps);
        assert!(server.state.config_reload.receiver.is_some());

        let _ = keyboard.input(&mut server.state, keycode, KeyState::Released,
            SERIAL_COUNTER.next_serial(), 2, |_, _, _| FilterResult::<()>::Forward);
        finish_reload(&mut server);
        server.roundtrip(&mut client);
        assert!(keyboard.pressed_keys().is_empty());
        assert_eq!(client.data.keyboard_keys.len(), 2);
        assert!(!server.state.config.drag_snap);
        assert_eq!(server.state.config.keyboard.layout, "de");
        assert_eq!(client.data.keyboard_repeat, Some((37, 450)));
        assert!(client.data.keymap_events > previous_keymaps);
    }

    #[test]
    fn invalid_xkb_keeps_the_entire_previous_config_and_keyboard() {
        let file = ConfigFile::new("drag_snap = false\nworkspace_window_control = true\n\
            [keyboard]\nlayout = 'mm_no_such_layout_03849'\nrepeat_rate = 99");
        let mut server = TestServer::new();
        let mut client = server.connect();
        let previous = server.state.config.clone();
        let previous_repeat = client.data.keyboard_repeat;
        let previous_keymaps = client.data.keymap_events;
        server.state.config_path = Some(file.path.clone());
        server.state.run_action(Action::ReloadConfig);
        finish_reload(&mut server);
        server.roundtrip(&mut client);
        assert_eq!(server.state.config, previous);
        assert_eq!(client.data.keyboard_repeat, previous_repeat);
        assert_eq!(client.data.keymap_events, previous_keymaps);
    }

    #[test]
    fn malformed_or_deleted_reload_file_preserves_active_settings() {
        let file = ConfigFile::new("drag_snap = false");
        let mut server = TestServer::new();
        server.state.config_path = Some(file.path.clone());
        server.state.run_action(Action::ReloadConfig);
        finish_reload(&mut server);
        let previous = server.state.config.clone();
        assert!(!previous.drag_snap);
        fs::write(&file.path, "[broken TOML").unwrap();
        server.state.run_action(Action::ReloadConfig);
        finish_reload(&mut server);
        assert_eq!(server.state.config, previous);
        fs::remove_file(&file.path).unwrap();
        server.state.run_action(Action::ReloadConfig);
        finish_reload(&mut server);
        assert_eq!(server.state.config, previous);
        assert_eq!(config::load(&file.path), Ok(Config::default()), "startup still permits a missing file");
    }

    #[test]
    fn successful_reload_never_runs_autostart_commands() {
        let file = ConfigFile::new("");
        let marker = file.directory.join("must-not-exist");
        fs::write(&file.path, format!("drag_snap = false\nautostart = [['touch', '{}']]", marker.display())).unwrap();
        let mut server = TestServer::new();
        server.state.config_path = Some(file.path.clone());
        server.state.run_action(Action::ReloadConfig);
        finish_reload(&mut server);
        assert!(!server.state.config.drag_snap);
        assert_eq!(server.state.config.autostart.len(), 1);
        assert!(!marker.exists(), "config reload must not start or restart processes");
    }

    #[test]
    fn repeated_requests_share_one_job_and_can_retry_after_completion() {
        let file = ConfigFile::new("drag_snap = false");
        let mut task = ReloadTask::default();
        assert!(task.request(file.path.clone(), None).unwrap());
        for _ in 0..20 { assert!(!task.request(file.path.clone(), None).unwrap()); }
        let deadline = Instant::now() + Duration::from_secs(5);
        let result = loop {
            if let Some(result) = task.poll() { break result; }
            assert!(Instant::now() < deadline);
            std::thread::sleep(Duration::from_millis(1));
        };
        assert!(!result.unwrap().drag_snap);
        assert!(task.request(file.path.clone(), None).unwrap());
    }

    #[test]
    fn a_newer_reload_request_supersedes_the_unpublished_result() {
        let old = ConfigFile::new("drag_snap = false");
        let latest = ConfigFile::new("drag_snap = true\nworkspace_window_control = true");
        let mut task = ReloadTask::default();
        assert!(task.request(old.path.clone(), None).unwrap());
        assert!(!task.request(latest.path.clone(), None).unwrap());
        let deadline = Instant::now() + Duration::from_secs(5);
        let result = loop {
            if let Some(result) = task.poll() { break result; }
            assert!(Instant::now() < deadline);
            std::thread::sleep(Duration::from_millis(1));
        }.unwrap();
        assert!(result.drag_snap, "an older result must not be applied after a newer request");
        assert!(result.workspace_window_control);
    }

    #[test]
    fn in_flight_reload_waits_for_unlock_and_keeps_consumed_key_releases() {
        let file = ConfigFile::new("drag_snap = false");
        let mut server = TestServer::new();
        let consumed_key = smithay::input::keyboard::Keycode::new(27);
        server.state.suppressed_keys.push(consumed_key);
        server.state.config_path = Some(file.path.clone());
        server.state.run_action(Action::ReloadConfig);
        server.state.lock = LockState::Locked;
        server.state.poll_config_reload();
        assert!(server.state.config.drag_snap);
        assert!(server.state.config_reload.receiver.is_some());
        server.state.lock = LockState::Unlocked;
        finish_reload(&mut server);
        assert!(!server.state.config.drag_snap);
        assert_eq!(server.state.suppressed_keys, vec![consumed_key]);
    }
}
