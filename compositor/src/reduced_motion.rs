// SPDX-License-Identifier: GPL-3.0-or-later
//! Applies the runtime reduced-motion override (`wm::reduced_motion`) to the
//! live compositor.
//!
//! Every animation reads its duration from `State::config`, so the override
//! rewrites the motion fields there and keeps the configured values aside.
//! A zero duration is already a valid configured value, which is why no
//! animation code needs to know about the override.

use tracing::info;

use crate::{
    config::Config,
    state::State,
    wm::reduced_motion::{MotionSettings, Request},
};

fn motion_settings(config: &Config) -> MotionSettings {
    MotionSettings {
        viewport_animation_ms: config.viewport_animation_ms,
        window_animation_ms: config.window_animation_ms,
        workspace_animation_ms: config.workspace_animation_ms,
        overview_animations: config.overview_animations,
    }
}

fn write_motion_settings(config: &mut Config, settings: MotionSettings) {
    config.viewport_animation_ms = settings.viewport_animation_ms;
    config.window_animation_ms = settings.window_animation_ms;
    config.workspace_animation_ms = settings.workspace_animation_ms;
    config.overview_animations = settings.overview_animations;
}

impl State {
    /// `reduced-motion-on`, `reduced-motion-off` and `toggle-reduced-motion`.
    /// A request for the state the override is already in does nothing.
    pub(crate) fn request_reduced_motion(&mut self, request: Request) {
        let mut settings = motion_settings(&self.config);
        if !self.reduced_motion.apply(request, &mut settings) {
            return;
        }
        write_motion_settings(&mut self.config, settings);
        info!(on = self.reduced_motion.is_on(), "reduced motion override");
        // Turning motion off also ends the transitions already on screen.
        self.settle_disabled_motion();
        // A config reload lets a running workspace glide finish by itself;
        // an explicit request for less motion should not.
        if self.reduced_motion.is_on() && self.workspace_transition.take().is_some() {
            self.needs_redraw = true;
        }
    }

    /// Called right after a reloaded config is published: the file holds the
    /// user's own durations again, so hide them once more while the override
    /// is on. The reload's change detection never compares the motion fields.
    pub(crate) fn reapply_reduced_motion(&mut self) {
        let mut settings = motion_settings(&self.config);
        if self.reduced_motion.reapply(&mut settings) {
            write_motion_settings(&mut self.config, settings);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::{
        config::{self, Action},
        ipc::IpcRequest,
        test_support::TestServer,
    };
    use std::{
        collections::BTreeMap,
        fs,
        path::PathBuf,
        sync::atomic::{AtomicUsize, Ordering},
        time::{Duration, Instant},
    };

    static NEXT_FILE: AtomicUsize = AtomicUsize::new(0);

    struct ConfigFile {
        directory: PathBuf,
        path: PathBuf,
    }

    impl ConfigFile {
        fn new(text: &str) -> Self {
            let directory = std::env::temp_dir().join(format!(
                "mm-reduced-motion-{}-{}",
                std::process::id(),
                NEXT_FILE.fetch_add(1, Ordering::Relaxed)
            ));
            fs::create_dir(&directory).unwrap();
            let path = directory.join("config.toml");
            fs::write(&path, text).unwrap();
            Self { directory, path }
        }
    }

    impl Drop for ConfigFile {
        fn drop(&mut self) {
            let _ = fs::remove_dir_all(&self.directory);
        }
    }

    fn reload(server: &mut TestServer) {
        server.state.request_config_reload();
        let deadline = Instant::now() + Duration::from_secs(5);
        while server.state.config_reload.is_pending() {
            server.pump();
            assert!(Instant::now() < deadline, "reload did not complete");
        }
    }

    fn send(server: &mut TestServer, name: &str) {
        let reply = server
            .state
            .handle_ipc_request(IpcRequest::Action(name.into()));
        assert!(reply.contains("\"ok\":true"), "{name}: {reply}");
    }

    #[test]
    fn actions_parse_report_their_names_and_have_no_default_binding() {
        for request in [Request::On, Request::Off, Request::Toggle] {
            let name = request.action_name();
            assert_eq!(
                config::parse_action_name(name, &BTreeMap::new()),
                Ok(Action::ReducedMotion(request))
            );
            let custom = config::parse(&format!(
                "default_bindings = false\n[[binding]]\nkeys = \"Alt+F1\"\naction = \"{name}\""
            ))
            .unwrap();
            assert_eq!(custom.bindings.len(), 1);
            assert_eq!(custom.bindings[0].action, Action::ReducedMotion(request));
            assert_eq!(
                config::binding_report(&custom),
                format!("keys\taction\nAlt+F1\t{name}\n")
            );
        }
        assert!(config::parse_action_name("reduced-motion", &BTreeMap::new()).is_err());
        // The shell drives the override; no key is taken for it by default.
        assert!(!Config::default()
            .bindings
            .iter()
            .any(|binding| matches!(binding.action, Action::ReducedMotion(_))));
    }

    #[test]
    fn ipc_actions_turn_every_motion_knob_off_and_back_to_the_configured_values() {
        let mut server = TestServer::new();
        server.state.config.viewport_animation_ms = 300;
        server.state.config.window_animation_ms = 90;
        server.state.config.workspace_animation_ms = 400;
        let configured = motion_settings(&server.state.config);
        assert!(configured.overview_animations);

        send(&mut server, "reduced-motion-on");
        assert!(server.state.reduced_motion.is_on());
        assert_eq!(
            motion_settings(&server.state.config),
            MotionSettings::REDUCED
        );
        // The shell may repeat itself; the saved values must survive that.
        send(&mut server, "reduced-motion-on");
        assert_eq!(
            motion_settings(&server.state.config),
            MotionSettings::REDUCED
        );

        send(&mut server, "reduced-motion-off");
        assert!(!server.state.reduced_motion.is_on());
        assert_eq!(motion_settings(&server.state.config), configured);
        send(&mut server, "reduced-motion-off");
        assert_eq!(motion_settings(&server.state.config), configured);

        send(&mut server, "toggle-reduced-motion");
        assert!(server.state.reduced_motion.is_on());
        assert_eq!(
            motion_settings(&server.state.config),
            MotionSettings::REDUCED
        );
        send(&mut server, "toggle-reduced-motion");
        assert!(!server.state.reduced_motion.is_on());
        assert_eq!(motion_settings(&server.state.config), configured);
    }

    #[test]
    fn override_survives_a_config_reload_and_off_restores_the_reloaded_values() {
        let mut server = TestServer::new();
        let file = ConfigFile::new(concat!(
            "focus_follows_mouse = true\n",
            "viewport_animation_ms = 300\n",
            "window_animation_ms = 90\n",
            "workspace_animation_ms = 400\n",
        ));
        server.state.config_path = Some(file.path.clone());
        assert!(!server.state.config.focus_follows_mouse);

        server.state.request_reduced_motion(Request::On);
        reload(&mut server);
        // The rest of the file was applied; only motion stays overridden.
        assert!(server.state.config.focus_follows_mouse);
        assert!(server.state.reduced_motion.is_on());
        assert_eq!(
            motion_settings(&server.state.config),
            MotionSettings::REDUCED
        );

        server.state.request_reduced_motion(Request::Off);
        assert_eq!(
            motion_settings(&server.state.config),
            MotionSettings {
                viewport_animation_ms: 300,
                window_animation_ms: 90,
                workspace_animation_ms: 400,
                overview_animations: true,
            }
        );

        // Without the override a reload publishes the file's values as is.
        fs::write(
            &file.path,
            "window_animation_ms = 120\noverview_animations = false\n",
        )
        .unwrap();
        reload(&mut server);
        assert!(!server.state.reduced_motion.is_on());
        assert_eq!(server.state.config.window_animation_ms, 120);
        assert!(!server.state.config.overview_animations);
        assert!(!server.state.config.focus_follows_mouse);
    }

    #[test]
    fn turning_the_override_on_ends_window_fades_in_flight() {
        let mut server = TestServer::new();
        let mut client = server.connect();
        server.state.config.window_animation_ms = 500;
        let window = server.window(&mut client, 120, 80);
        // Map creates an incoming fade. Minimize starts a leaving fade.
        server.state.minimize(&window.window);
        assert!(!server.state.window_fades.is_empty());
        server.state.needs_redraw = false;

        server.state.request_reduced_motion(Request::On);
        assert!(server.state.window_fades.is_empty());
        assert!(server.state.stack.is_minimized(&window.window));
        assert!(server.state.needs_redraw);

        // Layout actions keep working without any transition.
        server.state.restore(&window.window);
        assert!(server.state.window_fades.is_empty());
        assert!(!server.state.stack.is_minimized(&window.window));
    }

    #[test]
    fn workspace_glide_stops_with_the_override_and_returns_after_it() {
        let mut server = TestServer::new();
        server.state.config.window_animation_ms = 0;
        let mut client = server.connect();
        let _window = server.window(&mut client, 160, 120);

        assert!(server.state.switch_workspace(2));
        assert!(server.state.workspace_transition.is_some());
        server.state.request_reduced_motion(Request::On);
        assert!(server.state.workspace_transition.is_none());

        assert!(server.state.switch_workspace(1));
        assert!(server.state.workspace_transition.is_none());

        server.state.request_reduced_motion(Request::Off);
        // The duration the user had set to zero is zero again, not a default.
        assert_eq!(server.state.config.window_animation_ms, 0);
        assert!(server.state.switch_workspace(2));
        assert!(server.state.workspace_transition.is_some());
    }
}
