// SPDX-License-Identifier: GPL-3.0-or-later
//! Runtime "reduced motion" override for the compositor's own animations.
//!
//! The shell mirrors its accessibility setting with the `reduced-motion-on`,
//! `reduced-motion-off` and `toggle-reduced-motion` actions. While the
//! override is on, every motion knob reads as "no motion"; the values the
//! user configured are kept aside and come back when it is turned off.
//! Nothing is written to disk. Plain data in, plain data out.

/// What a reduced-motion action asks for.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Request {
    On,
    Off,
    Toggle,
}

impl Request {
    /// The action identifier used by bindings and IPC `action <name>`.
    pub fn action_name(self) -> &'static str {
        match self {
            Self::On => "reduced-motion-on",
            Self::Off => "reduced-motion-off",
            Self::Toggle => "toggle-reduced-motion",
        }
    }
}

/// The compositor's motion knobs: a copy of the matching config fields.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct MotionSettings {
    pub viewport_animation_ms: u16,
    pub window_animation_ms: u16,
    pub workspace_animation_ms: u64,
    pub overview_animations: bool,
}

impl MotionSettings {
    /// Every knob at "no motion". Each value is also a valid configured one,
    /// so readers need no special case for the override.
    pub const REDUCED: Self = Self {
        viewport_animation_ms: 0,
        window_animation_ms: 0,
        workspace_animation_ms: 0,
        overview_animations: false,
    };
}

/// The override itself. While it is on it holds the configured settings that
/// the live ones currently hide.
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq)]
pub struct ReducedMotion {
    configured: Option<MotionSettings>,
}

impl ReducedMotion {
    pub fn is_on(&self) -> bool {
        self.configured.is_some()
    }

    /// Apply `request` to the live settings. Returns false, leaving `live`
    /// untouched, when the override is already in the requested state: a
    /// repeated "on" must not save the reduced values as the configured ones.
    pub fn apply(&mut self, request: Request, live: &mut MotionSettings) -> bool {
        let on = match request {
            Request::On => true,
            Request::Off => false,
            Request::Toggle => !self.is_on(),
        };
        if on == self.is_on() {
            return false;
        }
        if on {
            self.configured = Some(*live);
            *live = MotionSettings::REDUCED;
        } else if let Some(configured) = self.configured.take() {
            *live = configured;
        }
        true
    }

    /// A freshly loaded config carries the user's values again. While the
    /// override is on, remember those instead of the older ones and hide
    /// them; returns whether `loaded` was rewritten.
    pub fn reapply(&mut self, loaded: &mut MotionSettings) -> bool {
        if !self.is_on() {
            return false;
        }
        self.configured = Some(*loaded);
        *loaded = MotionSettings::REDUCED;
        true
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const CONFIGURED: MotionSettings = MotionSettings {
        viewport_animation_ms: 180,
        window_animation_ms: 160,
        workspace_animation_ms: 220,
        overview_animations: true,
    };

    #[test]
    fn on_hides_the_configured_values_and_off_restores_them() {
        let mut state = ReducedMotion::default();
        let mut live = CONFIGURED;
        assert!(!state.is_on());

        assert!(state.apply(Request::On, &mut live));
        assert!(state.is_on());
        assert_eq!(live, MotionSettings::REDUCED);

        assert!(state.apply(Request::Off, &mut live));
        assert!(!state.is_on());
        assert_eq!(live, CONFIGURED);
    }

    #[test]
    fn repeated_requests_change_nothing_and_keep_the_saved_values() {
        let mut state = ReducedMotion::default();
        let mut live = CONFIGURED;
        assert!(!state.apply(Request::Off, &mut live));
        assert_eq!(live, CONFIGURED);

        assert!(state.apply(Request::On, &mut live));
        // A second "on" sees the reduced values; they must not become the
        // values that "off" restores.
        assert!(!state.apply(Request::On, &mut live));
        assert_eq!(live, MotionSettings::REDUCED);
        assert!(state.apply(Request::Off, &mut live));
        assert_eq!(live, CONFIGURED);
        assert!(!state.apply(Request::Off, &mut live));
        assert_eq!(live, CONFIGURED);
    }

    #[test]
    fn toggle_flips_between_both_states() {
        let mut state = ReducedMotion::default();
        let mut live = CONFIGURED;
        for round in 0..3 {
            assert!(state.apply(Request::Toggle, &mut live), "round {round}");
            assert!(state.is_on());
            assert_eq!(live, MotionSettings::REDUCED);
            assert!(state.apply(Request::Toggle, &mut live), "round {round}");
            assert!(!state.is_on());
            assert_eq!(live, CONFIGURED);
        }
    }

    #[test]
    fn reload_keeps_the_override_and_off_restores_the_reloaded_values() {
        let mut state = ReducedMotion::default();
        let mut live = CONFIGURED;
        assert!(state.apply(Request::On, &mut live));

        let edited = MotionSettings {
            viewport_animation_ms: 300,
            window_animation_ms: 90,
            workspace_animation_ms: 600,
            overview_animations: true,
        };
        let mut loaded = edited;
        assert!(state.reapply(&mut loaded));
        assert!(state.is_on());
        assert_eq!(loaded, MotionSettings::REDUCED);

        // A second reload of the same file is just as harmless.
        let mut again = edited;
        assert!(state.reapply(&mut again));
        assert_eq!(again, MotionSettings::REDUCED);

        live = again;
        assert!(state.apply(Request::Off, &mut live));
        assert_eq!(live, edited);
    }

    #[test]
    fn reload_without_the_override_leaves_the_loaded_values_alone() {
        let mut state = ReducedMotion::default();
        let mut loaded = CONFIGURED;
        assert!(!state.reapply(&mut loaded));
        assert!(!state.is_on());
        assert_eq!(loaded, CONFIGURED);

        // Also after the override was used and turned off again.
        let mut live = CONFIGURED;
        assert!(state.apply(Request::On, &mut live));
        assert!(state.apply(Request::Off, &mut live));
        assert!(!state.reapply(&mut loaded));
        assert_eq!(loaded, CONFIGURED);
    }

    #[test]
    fn values_the_user_already_configured_as_off_round_trip() {
        let partly_off = MotionSettings {
            viewport_animation_ms: 0,
            window_animation_ms: 160,
            workspace_animation_ms: 0,
            overview_animations: false,
        };
        let mut state = ReducedMotion::default();
        let mut live = partly_off;
        assert!(state.apply(Request::On, &mut live));
        assert_eq!(live, MotionSettings::REDUCED);
        assert!(state.apply(Request::Off, &mut live));
        assert_eq!(live, partly_off);

        // A config that is already fully reduced still tracks the override.
        let mut live = MotionSettings::REDUCED;
        assert!(state.apply(Request::On, &mut live));
        assert!(state.is_on());
        assert!(state.apply(Request::Off, &mut live));
        assert_eq!(live, MotionSettings::REDUCED);
    }

    #[test]
    fn action_names_are_distinct_lowercase_identifiers() {
        let names = [Request::On, Request::Off, Request::Toggle].map(Request::action_name);
        assert_eq!(
            names,
            [
                "reduced-motion-on",
                "reduced-motion-off",
                "toggle-reduced-motion"
            ]
        );
        for (index, name) in names.iter().enumerate() {
            assert!(!names[..index].contains(name));
            assert!(name
                .bytes()
                .all(|byte| byte.is_ascii_lowercase() || byte == b'-'));
        }
    }
}
