// SPDX-License-Identifier: GPL-3.0-or-later
//! Explicit config reloads: bounded background reads and atomic application.

use std::{
    path::PathBuf,
    sync::mpsc::{self, Receiver, TryRecvError},
};

use smithay::reexports::calloop::LoopSignal;
use tracing::{debug, info, warn};

use crate::{
    config::{self, Config, ConfigError},
    state::State,
    zone_profile::{Monitor, Source},
};

struct ReloadedConfig {
    config: Config,
    zone_source: Option<Source>,
}

/// Only one read/parse job may exist at a time. Repeated shortcuts coalesce;
/// a slow file system cannot create unbounded workers or stall input dispatch.
#[derive(Default)]
pub struct ReloadTask {
    receiver: Option<Receiver<Result<ReloadedConfig, ConfigError>>>,
    queued: Option<(PathBuf, Option<PathBuf>)>,
    wakeup: Option<LoopSignal>,
}

impl ReloadTask {
    pub fn with_wakeup(wakeup: LoopSignal) -> Self {
        Self { wakeup: Some(wakeup), ..Self::default() }
    }

    pub fn is_pending(&self) -> bool {
        self.receiver.is_some()
    }

    pub fn request(&mut self, path: PathBuf, profile: Option<PathBuf>) -> std::io::Result<bool> {
        if self.receiver.is_some() {
            // Keep one newest request, not one worker per shortcut. Reading
            // again after this job also observes an editor's atomic replacement.
            self.queued = Some((path, profile));
            return Ok(false);
        }
        let (sender, receiver) = mpsc::sync_channel(1);
        let wakeup = self.wakeup.clone();
        let _worker = std::thread::Builder::new().name("mm-config-read".into()).spawn(move || {
            let result = config::load_existing(&path).and_then(|mut config| {
                let source = Source::for_config(profile.as_deref(), &config);
                if let Some(source) = &source {
                    source.load(&mut config)?;
                }
                let zone_source = source.filter(|_| config.drag_snap);
                Ok(ReloadedConfig { config, zone_source })
            });
            if sender.send(result).is_ok() {
                if let Some(wakeup) = wakeup {
                    // Publish first: the next dispatch can consume the result
                    // immediately, without waiting for housekeeping or input.
                    wakeup.wakeup();
                }
            }
        })?;
        self.receiver = Some(receiver);
        Ok(true)
    }

    fn poll(&mut self) -> Option<Result<ReloadedConfig, ConfigError>> {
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
        // A latched or locked sticky modifier counts as a held key and would
        // postpone the reload until the user happens to let go of it.
        self.reset_a11y_keys();
        match self.config_reload.request(path, self.zone_profile_path.clone()) {
            Ok(true) => info!("config reload requested"),
            Ok(false) => debug!("config reload already pending"),
            Err(err) => warn!(%err, "cannot start config reload; keeping current config"),
        }
    }

    /// Configuration changes must not split either a Smithay-owned grab or
    /// a compositor-owned press. Modal picks do not install a Smithay grab;
    /// cancelled client touch streams may still have physical contacts.
    pub(crate) fn configuration_grabs_idle(&self) -> bool {
        self.drag_snap.is_none() && self.can_toggle_desktop()
            && !self.seat.get_touch().is_some_and(|touch| touch.is_grabbed())
            && !self.touch_input.has_contacts()
            && self.viewport_swipe.is_none() && self.strip_reorder_drag.is_none()
            && !self.assist_pointer.active() && !self.assist_touch.active()
            && self.overview_buttons.is_empty() && self.overview_touches.is_empty()
    }

    /// Called after dispatch. A result waits until lock/grab/held-key activity
    /// is over so changing a keymap cannot split an input interaction.
    pub fn poll_config_reload(&mut self) {
        if !self.configuration_grabs_idle()
            || self.seat.get_keyboard().is_some_and(|keyboard| !keyboard.pressed_keys().is_empty())
        {
            return;
        }
        let Some(result) = self.config_reload.poll() else {
            return;
        };
        let outcome = result.and_then(|reloaded| {
            self.apply_config(reloaded.config)?;
            // Retire the old mailbox before any sample can replace the new settings.
            self.zone_profile_monitor = None;
            self.zone_profile_monitor = reloaded.zone_source.and_then(|source| {
                Monitor::start(source, None, Some(self.loop_signal.clone()))
            });
            Ok(())
        });
        match outcome {
            Ok(()) => {
                info!("config reloaded; autostart remains startup-only");
                self.emit_ipc_event(crate::ipc::IpcEvent::ConfigReloaded);
                self.show_osd(crate::osd::OsdKind::Reload);
            }
            Err(err) => {
                if let Some(monitor) = &mut self.zone_profile_monitor {
                    monitor.discard_observations();
                }
                warn!(%err, "config reload rejected; keeping current config");
            }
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
        // A device's own entry overrides [input], so either one changing
        // means the pointer settings have to be applied again.
        let input_changed = self.config.input != config.input
            || crate::input_mapping::input_overrides_differ(&self.config.input_devices, &config.input_devices);
        let mappings_changed = self.config.input_devices != config.input_devices;
        let outputs_changed = self.config.outputs != config.outputs;
        let appearance_changed = self.config.appearance != config.appearance;
        let cursor_changed = self.config.cursor != config.cursor;
        let decoration_changed = self.config.appearance.decoration_mode != config.appearance.decoration_mode
            || self.config.window_rules != config.window_rules;
        let rules_changed = self.config.window_rules != config.window_rules;
        let gaps_changed = self.config.appearance.inner_gap != config.appearance.inner_gap
            || self.config.appearance.outer_gap != config.appearance.outer_gap;
        self.wallpaper_paint.reload();
        if self.config.appearance.wallpaper.is_some() || config.appearance.wallpaper.is_some() {
            self.needs_redraw = true;
        }
        // A changed trust policy ends every keyboard-monitor registration.
        self.a11y.set_trust(config.accessibility.keyboard_monitor.clone());
        self.configure_a11y_keys(config.accessibility.keys);
        self.configure_slow_keys(config.accessibility.slow_keys_ms);
        self.configure_mouse_keys(config.accessibility.mouse_keys);
        self.config = config;
        self.reapply_reduced_motion();
        if cursor_changed {
            self.constraint_cursor_paint.clear_cache();
            self.update_pointer_cursor();
            self.needs_redraw = true;
        }
        self.sync_background_effects();
        if gaps_changed {
            self.auto_layout_dirty = true;
            self.needs_redraw = true;
            self.refit_tiling_gaps();
        }
        self.settle_disabled_motion();
        // No spawn call here: reloading autostart data never launches programs.
        if membership_changed {
            self.refresh_membership_subscribers();
        }
        if input_changed {
            self.reapply_input_config();
        }
        if outputs_changed {
            crate::output_config::apply_output_configs(self);
        }
        if mappings_changed {
            self.revalidate_direct_input();
        }
        if decoration_changed {
            self.refresh_decoration_modes();
        }
        if rules_changed {
            self.refresh_rule_blur();
        }
        if appearance_changed {
            self.needs_redraw = true;
        }
        Ok(())
    }

    /// The live motion preference applies to existing visual transitions,
    /// not just the next one. Called at the same idle-input boundary as
    /// the rest of the config transaction, after its last fallible step.
    pub(crate) fn settle_disabled_motion(&mut self) {
        if self.config.window_animation_ms == 0 {
            self.clear_window_fades();
        }
        if self.config.viewport_animation_ms == 0 {
            self.viewport_slide_requested = false;
            let slide = self.viewport_slide.take().is_some();
            let settle = self.strip_settle.take().is_some();
            if slide || settle {
                self.needs_redraw = true;
                // Render and hit-test must switch to committed geometry
                // in the same dispatch, including pointer enter/leave.
                self.refresh_workspace_pointer();
            }
        }
        if !self.config.overview_animations {
            self.cancel_overview_exit();
            if let Some(view) = self.overview.as_mut() {
                if view.reveal != 1.0 || view.entering {
                    view.start_reveal(false, std::time::Instant::now());
                    self.needs_redraw = true;
                }
            }
        }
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
    fn gap_reload_marks_layout_dirty_and_refits_existing_tiles() {
        let mut server = TestServer::new();
        let mut client = server.connect();
        let first = server.window(&mut client, 160, 120);
        let _second = server.window(&mut client, 160, 120);
        server.state.toggle_auto_layout();
        server.state.refresh_auto_layout();
        let mut config = server.state.config.clone();
        config.appearance.inner_gap = 12;
        config.appearance.outer_gap = 20;
        server.state.needs_redraw = false;
        server.state.apply_config(config).unwrap();
        assert!(server.state.auto_layout_dirty);
        assert!(server.state.needs_redraw);
        assert_eq!(server.state.space.element_location(&first.window).unwrap(), (20, 20).into());
        let mut config = server.state.config.clone();
        config.appearance.inner_gap = 0;
        config.appearance.outer_gap = 0;
        server.state.apply_config(config).unwrap();
        assert_eq!(server.state.space.element_location(&first.window).unwrap(), (0, 0).into());
    }

    #[test]
    fn a_changed_device_entry_reapplies_pointer_settings_like_a_changed_input_table() {
        use crate::{input_config::InputDeviceConfig, input_mapping::InputDeviceRule};
        use std::{cell::RefCell, rc::Rc};

        let mut server = TestServer::new();
        // What a device named "Mouse" would be given at each apply.
        let seen: Rc<RefCell<Vec<Option<bool>>>> = Rc::default();
        let record = seen.clone();
        server.state.input_reloader = Some(Box::new(move |global: &InputDeviceConfig, rules: &[InputDeviceRule]| {
            let effective = crate::input_mapping::effective_input_config(global, rules, "Mouse");
            record.borrow_mut().push(effective.natural_scroll);
        }));
        let entries = |text: &str| crate::config::parse(text).unwrap().input_devices;

        let mut next = server.state.config.clone();
        next.input.natural_scroll = Some(true);
        server.state.apply_config(next).unwrap();
        assert_eq!(*seen.borrow(), [Some(true)]);

        // The device's own entry wins over [input] from the reload on.
        let mut next = server.state.config.clone();
        next.input_devices = entries("[[input_device]]\nname = \"Mouse\"\nnatural_scroll = false\n");
        server.state.apply_config(next).unwrap();
        assert_eq!(*seen.borrow(), [Some(true), Some(false)]);

        // Output mapping alone, on this entry or a new one, is not a pointer setting.
        let mut next = server.state.config.clone();
        next.input_devices = entries(concat!(
            "[[input_device]]\nname = \"Mouse\"\nnatural_scroll = false\nmap_to_output = \"DP-9\"\n",
            "[[input_device]]\nname = \"Pen\"\nmap_to_output = \"DP-9\"\n",
        ));
        server.state.apply_config(next).unwrap();
        let same = server.state.config.clone();
        server.state.apply_config(same).unwrap();
        assert_eq!(seen.borrow().len(), 2);

        // Without its entry the device follows [input] again.
        let mut next = server.state.config.clone();
        next.input_devices.clear();
        server.state.apply_config(next).unwrap();
        assert_eq!(*seen.borrow(), [Some(true), Some(false), Some(true)]);
    }

    #[test]
    fn motion_reload_snaps_existing_visual_transitions_without_changing_layout() {
        let mut server = TestServer::new();
        let mut client = server.connect();
        server.state.config.window_animation_ms = 500;
        let window = server.window(&mut client, 120, 80);
        // Map creates an incoming fade. Minimize starts a leaving fade.
        server.state.minimize(&window.window);
        assert!(!server.state.window_fades.is_empty());
        assert!(server.state.stack.is_minimized(&window.window));
        server.state.needs_redraw = false;
        let mut next = server.state.config.clone();
        next.window_animation_ms = 0;
        server.state.apply_config(next).unwrap();
        assert!(server.state.window_fades.is_empty());
        assert!(server.state.closed_animations.is_empty());
        assert!(server.state.prepared_close.is_none());
        assert!(server.state.stack.is_minimized(&window.window));
        assert!(server.state.needs_redraw);

        server.state.restore(&window.window);
        server.state.viewport_slide = crate::wm::animation::ViewportSlide::new(80, 500);
        server.state.viewport_slide_requested = true;
        let location = server.state.space.element_location(&window.window);
        let workspace = server.state.stack.active_workspace();
        let mut next = server.state.config.clone();
        next.viewport_animation_ms = 0;
        server.state.apply_config(next).unwrap();
        assert_eq!(server.state.viewport_offset(), 0);
        assert!(server.state.viewport_slide.is_none());
        assert!(!server.state.viewport_slide_requested);
        assert_eq!(server.state.space.element_location(&window.window), location);
        assert_eq!(server.state.stack.active_workspace(), workspace);

        server.state.toggle_overview();
        let view = server.state.overview.as_ref().expect("overview opens");
        assert!(view.entering);
        let selected = view.selected;
        let mut next = server.state.config.clone();
        next.overview_animations = false;
        server.state.apply_config(next).unwrap();
        let view = server.state.overview.as_ref().expect("overview stays open");
        assert_eq!(view.reveal, 1.0);
        assert!(!view.entering);
        assert_eq!(view.selected, selected);
        assert!(!server.state.advance_overview_animation());
    }

    #[test]
    fn cursor_theme_and_size_reload_schedule_a_frame() {
        let mut server = TestServer::new();
        for theme in [Some("TestTheme".to_owned()), None] {
            let mut next = server.state.config.clone();
            next.cursor.theme = theme;
            next.cursor.size = if next.cursor.size == 48 { 24 } else { 48 };
            server.state.needs_redraw = false;
            server.state.apply_config(next.clone()).unwrap();
            assert_eq!(server.state.config.cursor, next.cursor);
            assert!(server.state.needs_redraw, "stationary cursor must update on reload");
        }
    }

    #[test]
    fn reload_waits_for_compositor_owned_viewport_swipe() {
        let mut server = TestServer::new();
        let file = ConfigFile::new("viewport_animation_ms = 0");
        server.state.config_path = Some(file.path.clone());
        server.state.viewport_swipe = crate::wm::gesture::ViewportSwipe::new(
            "test".into(), 800, 0, 1, 1);
        assert!(!server.state.configuration_grabs_idle());
        server.state.request_config_reload();
        let result = server.state.config_reload.receiver.take().unwrap()
            .recv_timeout(Duration::from_secs(5)).unwrap();
        let (send, recv) = mpsc::sync_channel(1);
        assert!(send.send(result).is_ok());
        server.state.config_reload.receiver = Some(recv);
        server.state.poll_config_reload();
        assert_ne!(server.state.config.viewport_animation_ms, 0);
        assert!(server.state.config_reload.is_pending());
        server.state.viewport_swipe = None;
        server.state.poll_config_reload();
        assert_eq!(server.state.config.viewport_animation_ms, 0);
        assert!(!server.state.config_reload.is_pending());
    }

    #[test]
    fn completed_read_wakes_the_event_loop_without_periodic_polling() {
        use smithay::reexports::calloop::{timer::{TimeoutAction, Timer}, EventLoop};

        let file = ConfigFile::new("drag_snap = false");
        let mut event_loop = EventLoop::<bool>::try_new().unwrap();
        let mut task = ReloadTask::with_wakeup(event_loop.get_signal());
        task.request(file.path.clone(), None).unwrap();
        // Wait for real I/O before starting the fallback timer, so this check
        // measures notification delivery rather than file-system performance.
        let result = task.receiver.as_ref().unwrap().recv_timeout(Duration::from_secs(5))
            .unwrap().unwrap();
        assert!(!result.config.drag_snap);
        event_loop.handle().insert_source(Timer::from_duration(Duration::from_millis(250)), |_, _, expired| {
            *expired = true;
            TimeoutAction::Drop
        }).unwrap();
        let mut expired = false;
        event_loop.dispatch(None, &mut expired).unwrap();
        assert!(!expired, "reload completion did not wake the sleeping compositor");
    }

    #[test]
    fn reload_preserves_the_editor_profile_and_rejects_an_invalid_update() {
        let file = ConfigFile::new("drag_snap = false");
        let profile = file.directory.join("marshmallow-snap-zones.toml");
        fs::write(&profile, "version = 1\n[snap_zones]\nwork = [0, 0, 6000, 10000]\n").unwrap();
        let mut server = TestServer::new();
        let source = Source::for_config(Some(&profile), &server.state.config).unwrap();
        source.load(&mut server.state.config).unwrap();
        server.state.config_path = Some(file.path.clone());
        server.state.zone_profile_path = Some(profile.clone());
        let original_zones = server.state.config.snap_zones.clone();

        server.state.run_action(Action::ReloadConfig);
        finish_reload(&mut server);
        assert!(!server.state.config.drag_snap);
        assert!(server.state.config.drag_snap_zones);
        assert_eq!(server.state.config.snap_zones, original_zones);
        assert!(server.state.zone_profile_monitor.is_none());

        fs::write(&file.path, "drag_snap = true").unwrap();
        fs::write(&profile, "version = 1\n[snap_zones]\nwork = [0, 0, 6000, 10000, 10000]\n").unwrap();
        server.state.run_action(Action::ReloadConfig);
        finish_reload(&mut server);
        assert!(!server.state.config.drag_snap);
        assert_eq!(server.state.config.snap_zones, original_zones);
    }

    #[test]
    fn reload_discards_old_samples_when_manual_zones_take_ownership() {
        let file = ConfigFile::new("drag_snap_zones = true\n[snap_zones]\nmanual = [0, 0, 10000, 10000]");
        let profile = file.directory.join("marshmallow-snap-zones.toml");
        fs::write(&profile, "invalid profile").unwrap();
        let mut server = TestServer::new();
        server.state.config_path = Some(file.path.clone());
        server.state.zone_profile_path = Some(profile.clone());
        server.state.zone_profile_monitor = Some(crate::zone_profile::Monitor::with_sample(
            "version = 1\n[snap_zones]\nstale = [0, 0, 6000, 10000]",
        ));

        server.state.run_action(Action::ReloadConfig);
        finish_reload(&mut server);
        server.state.refresh();

        assert_eq!(server.state.config.snap_zones.get("manual").copied(),
            crate::wm::geometry::SnapZone::new([0, 0, 10000, 10000]));
        assert_eq!(server.state.config.snap_zones.len(), 1);
        assert!(server.state.zone_profile_monitor.is_none());

        fs::write(&file.path, "drag_snap_zones = false").unwrap();
        fs::write(&profile, "version = 1\n[snap_zones]\nfresh = [0, 0, 7000, 10000]\n").unwrap();
        server.state.run_action(Action::ReloadConfig);
        finish_reload(&mut server);

        assert!(server.state.config.snap_zones.contains_key("fresh"));
        assert!(server.state.zone_profile_monitor.is_some());
    }

    #[test]
    fn rejected_reload_preserves_active_zones_and_ignores_older_observations() {
        let file = ConfigFile::new("workspace_window_control = true");
        let profile = file.directory.join("marshmallow-snap-zones.toml");
        fs::write(&profile, "invalid profile").unwrap();
        let mut server = TestServer::new();
        server.state.config_path = Some(file.path.clone());
        server.state.zone_profile_path = Some(profile);
        server.state.config.snap_zones = config::parse_zone_profile(
            "version = 1\n[snap_zones]\nactive = [0, 0, 7000, 10000]",
        ).unwrap();
        server.state.config.drag_snap_zones = true;
        let active = server.state.config.clone();
        server.state.zone_profile_monitor = Some(crate::zone_profile::Monitor::with_sample(
            "version = 1\n[snap_zones]\nstale = [0, 0, 6000, 10000]",
        ));

        server.state.run_action(Action::ReloadConfig);
        finish_reload(&mut server);
        server.state.refresh();

        assert!(server.state.config == active, "rejected reload altered the active config");
        assert!(server.state.zone_profile_monitor.is_some());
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

        let file = ConfigFile::new("drag_snap = false\n[keyboard]\nlayout = 'us'\n\
            repeat_rate = 37\nrepeat_delay = 450");
        let mut server = TestServer::new();
        // Start from a different keymap even when the system default is already US.
        let initial = config::parse("[keyboard]\nlayout = 'de'").unwrap();
        server.state.apply_config(initial).expect("install the initial German keymap");
        let mut client = server.connect();
        let window = server.window(&mut client, 120, 80);
        assert_eq!(client.data.keyboard_focus.as_ref(), Some(&window.surface));
        let previous = server.state.config.clone();
        let previous_repeat = client.data.keyboard_repeat;
        let previous_keymaps = client.data.keymap_events;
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
        assert_eq!(server.state.config.keyboard.layout, "us");
        assert_eq!(client.data.keyboard_repeat, Some((37, 450)));
        assert!(client.data.keymap_events > previous_keymaps);
    }

    #[test]
    fn ready_reload_waits_for_compositor_owned_pointer_and_touch_picks() {
        use crate::wm::{geometry::SnapSide, snap_assist::{Card, Rect, Suggestion}};
        for kind in 0..4 {
            let mut server = TestServer::new();
            let mut client = server.connect();
            let window = server.window(&mut client, 120, 80).window;
            let rect = Rect::new((0, 0).into(), (100, 100).into());
            let card = Card { choice: Suggestion { window, side: SnapSide::Left,
                target: rect, source: rect }, rect, selected: true };
            let slot = Some(0).into();
            match kind {
                0 => server.state.assist_pointer.begin(0x110, card, (10.0, 10.0).into()),
                1 => server.state.assist_touch.begin(slot, card, (10.0, 10.0).into()),
                2 => server.state.overview_buttons.push(0x110),
                _ => server.state.overview_touches.push(slot),
            }
            // A completed worker must be deferred, not merely a slow reader.
            let (sender, receiver) = mpsc::sync_channel(1);
            sender.send(Ok(ReloadedConfig {
                config: config::parse("drag_snap = false").unwrap(), zone_source: None,
            })).unwrap();
            server.state.config_reload.receiver = Some(receiver);
            server.state.poll_config_reload();
            assert!(server.state.config.drag_snap, "case {kind} published during a press");
            assert!(server.state.config_reload.is_pending());
            match kind {
                0 => { let _ = server.state.assist_pointer.release(0x110); }
                1 => { let _ = server.state.assist_touch.release(slot); }
                2 => server.state.overview_buttons.clear(),
                _ => server.state.overview_touches.clear(),
            }
            server.state.poll_config_reload();
            assert!(!server.state.config.drag_snap);
            assert!(!server.state.config_reload.is_pending());
        }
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
        // A launch returns only after the child has exec'd, so a wrongly
        // started `touch` is either still listed here or has already
        // created the marker. Neither check alone covers both moments.
        let running = processes_naming(&marker);
        assert!(running.is_empty(), "config reload started autostart process(es) {running:?}");
        assert!(!marker.exists(), "config reload must not start or restart processes");
    }

    /// Live processes whose command line contains `path`. An exited child
    /// keeps no command line, so callers check the path's effect afterwards.
    fn processes_naming(path: &std::path::Path) -> Vec<u32> {
        let needle = path.as_os_str().as_encoded_bytes();
        fs::read_dir("/proc").unwrap().filter_map(|entry| {
            let pid = entry.ok()?.file_name().to_str()?.parse::<u32>().ok()?;
            let cmdline = fs::read(format!("/proc/{pid}/cmdline")).ok()?;
            cmdline.windows(needle.len()).any(|part| part == needle).then_some(pid)
        }).collect()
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
        assert!(!result.unwrap().config.drag_snap);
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
        assert!(result.config.drag_snap, "an older result must not be applied after a newer request");
        assert!(result.config.workspace_window_control);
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
