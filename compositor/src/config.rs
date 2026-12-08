// SPDX-License-Identifier: GPL-3.0-or-later
//! Compositor configuration: keyboard layout, keybindings and autostart.
//!
//! Read from `$XDG_CONFIG_HOME/marshmallow/compositor.toml` (falling back to
//! `~/.config`). A missing file means defaults; an invalid file is reported
//! and also falls back to defaults so a typo never leaves the user without a
//! way to quit.

use std::{
    collections::{BTreeMap, BTreeSet},
    fmt,
    path::{Path, PathBuf},
};

use serde::Deserialize;
use smithay::input::keyboard::{
    xkb::{self, KEYSYM_CASE_INSENSITIVE},
    Keysym, ModifiersState,
};

use crate::{group_session, wm::{geometry::{SnapSide, SnapZone}, stack::WORKSPACE_COUNT}};

/// Something a keybinding can do.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Action {
    CloseWindow,
    Quit,
    Spawn(Vec<String>),
    Minimize,
    RestoreMinimized,
    ToggleMaximize,
    ToggleFullscreen,
    CycleWindows { reverse: bool },
    ToggleDesktop,
    Snap(SnapSide),
    SnapAssistNext,
    SnapAssistAccept,
    SnapAssistCancel,
    SnapGroupNext,
    SnapGroupMinimize,
    SnapGroupRestore,
    SnapGroupDissolve,
    SnapGroupCreate,
    SnapGroupSaveSession,
    SnapGroupRestoreSession,
    SnapGroupSaveProfile(String),
    SnapGroupRestoreProfile(String),
    SnapGroupLaunchProfile(String),
    SnapGroupMoveToWorkspace(u8),
    RestoreFloating,
    SwitchWorkspace(u8),
    MoveToWorkspace(u8),
}

/// Modifier set of a keybinding. Only these four are matched; lock keys are ignored.
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq)]
pub struct Modifiers {
    pub logo: bool,
    pub ctrl: bool,
    pub alt: bool,
    pub shift: bool,
}

impl From<&ModifiersState> for Modifiers {
    fn from(state: &ModifiersState) -> Self {
        Self {
            logo: state.logo,
            ctrl: state.ctrl,
            alt: state.alt,
            shift: state.shift,
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct KeyCombo {
    pub modifiers: Modifiers,
    /// Lower-case keysym, compared against the key's unshifted keysyms.
    pub keysym: Keysym,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Binding {
    pub combo: KeyCombo,
    pub action: Action,
}

/// xkb keymap settings; empty strings mean the libxkbcommon defaults.
#[derive(Debug, Clone, Default, PartialEq, Eq, Deserialize)]
#[serde(default, deny_unknown_fields)]
pub struct KeyboardConfig {
    pub rules: String,
    pub model: String,
    pub layout: String,
    pub variant: String,
    pub options: Option<String>,
    pub repeat_delay: Option<i32>,
    pub repeat_rate: Option<i32>,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Config {
    pub keyboard: KeyboardConfig,
    pub bindings: Vec<Binding>,
    /// Snap windows when a move grab ends at an output edge.
    pub drag_snap: bool,
    /// Automatically offer a recommendation after a successful snap.
    pub auto_snap_assist: bool,
    /// Explicitly opt in to saving one app-ID-only snap group on disk.
    pub snap_group_session: bool,
    /// Permit explicit profile operations from non-sandboxed Wayland clients.
    pub snap_group_control: bool,
    pub snap_group_profiles: BTreeSet<String>,
    /// Trusted, profile-scoped application argv; never read from snapshots.
    pub snap_group_launch: BTreeMap<String, BTreeMap<String, Vec<String>>>,
    /// Hold Shift alone during a move to select a configured snap zone.
    pub drag_snap_zones: bool,
    pub snap_zones: BTreeMap<String, SnapZone>,
    /// Allow connected Wayland clients to request moves of other windows.
    pub workspace_window_control: bool,
    /// Commands started once the compositor socket is ready (argv form).
    pub autostart: Vec<Vec<String>>,
}

impl Default for Config {
    fn default() -> Self {
        Self {
            keyboard: KeyboardConfig::default(),
            bindings: default_bindings(),
            drag_snap: true,
            auto_snap_assist: false,
            snap_group_session: false,
            snap_group_control: false,
            snap_group_profiles: BTreeSet::new(),
            snap_group_launch: BTreeMap::new(),
            drag_snap_zones: false,
            snap_zones: BTreeMap::new(),
            workspace_window_control: false,
            autostart: Vec::new(),
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum ConfigError {
    Read(String),
    Toml(String),
    Binding { keys: String, reason: String },
}

impl fmt::Display for ConfigError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Read(err) => write!(f, "cannot read config: {err}"),
            Self::Toml(err) => write!(f, "invalid config: {err}"),
            Self::Binding { keys, reason } => write!(f, "invalid binding {keys:?}: {reason}"),
        }
    }
}

impl std::error::Error for ConfigError {}

#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
struct RawConfig {
    #[serde(default)]
    keyboard: KeyboardConfig,
    #[serde(default = "default_true")]
    default_bindings: bool,
    #[serde(default = "default_true")]
    drag_snap: bool,
    #[serde(default)]
    auto_snap_assist: bool,
    #[serde(default)]
    snap_group_session: bool,
    #[serde(default)]
    snap_group_control: bool,
    #[serde(default)]
    snap_group_profiles: Vec<String>,
    #[serde(default)]
    snap_group_launch: BTreeMap<String, BTreeMap<String, Vec<String>>>,
    #[serde(default)]
    drag_snap_zones: bool,
    #[serde(default)]
    workspace_window_control: bool,
    #[serde(default)]
    binding: Vec<RawBinding>,
    #[serde(default)]
    snap_zones: BTreeMap<String, Vec<u16>>,
    #[serde(default)]
    autostart: Vec<Vec<String>>,
}

#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
struct RawBinding {
    keys: String,
    action: String,
    #[serde(default)]
    command: Vec<String>,
}

fn default_true() -> bool {
    true
}

/// Default location of the config file.
pub fn default_path() -> Option<PathBuf> {
    let base = std::env::var_os("XDG_CONFIG_HOME")
        .filter(|value| Path::new(value).is_absolute())
        .map(PathBuf::from)
        .or_else(|| std::env::var_os("HOME").map(|home| PathBuf::from(home).join(".config")))?;
    Some(base.join("marshmallow").join("compositor.toml"))
}

/// Loads the config at `path`; a missing file yields the defaults.
pub fn load(path: &Path) -> Result<Config, ConfigError> {
    match std::fs::read_to_string(path) {
        Ok(text) => parse(&text),
        Err(err) if err.kind() == std::io::ErrorKind::NotFound => Ok(Config::default()),
        Err(err) => Err(ConfigError::Read(err.to_string())),
    }
}

pub fn parse(text: &str) -> Result<Config, ConfigError> {
    let raw: RawConfig = toml::from_str(text).map_err(|err| ConfigError::Toml(err.to_string()))?;
    if raw.snap_zones.len() > 32 {
        return Err(ConfigError::Toml("snap_zones accepts at most 32 named zones".into()));
    }
    let mut zones = BTreeMap::new();
    for (name, bounds) in raw.snap_zones {
        if name.is_empty() || name.len() > 32
            || !name.bytes().all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'-' || b == b'_')
        {
            return Err(ConfigError::Toml(format!("invalid snap zone name {name:?}")));
        }
        let zone = bounds.try_into().ok().and_then(SnapZone::new).ok_or_else(|| ConfigError::Toml(format!(
            "invalid snap zone {name:?}: expected [left, top, right, bottom] in 0..=10000 with positive area"
        )))?;
        zones.insert(name, zone);
    }
    let profiles: BTreeSet<_> = raw.snap_group_profiles.iter().cloned().collect();
    if profiles.len() != raw.snap_group_profiles.len() || profiles.len() > 16
        || profiles.iter().any(|name| !group_session::valid_profile_name(name)) {
        return Err(ConfigError::Toml("invalid or duplicate group profile names (max 16)".into()));
    }
    for (profile, commands) in &raw.snap_group_launch {
        if !profiles.contains(profile) || commands.len() > 32
            || commands.iter().any(|(id, argv)| !group_session::valid_id(id)
                || argv.is_empty() || argv.len()>32 || argv[0].trim().is_empty()
                || argv.iter().any(|arg| arg.len()>4096 || arg.contains('\0'))) {
            return Err(ConfigError::Toml("invalid group profile launch allowlist".into()));
        }
    }
    let mut bindings = if raw.default_bindings {
        default_bindings()
    } else {
        Vec::new()
    };
    for raw_binding in raw.binding {
        let binding = parse_binding(&raw_binding, &zones)?;
        if let Action::SnapGroupSaveProfile(name) | Action::SnapGroupRestoreProfile(name)
            | Action::SnapGroupLaunchProfile(name) = &binding.action {
            if !profiles.contains(name) {
                return Err(ConfigError::Binding { keys: raw_binding.keys, reason: "undeclared group profile".into() });
            }
        }
        // A user binding replaces any default on the same key combination.
        bindings.retain(|existing| existing.combo != binding.combo);
        bindings.push(binding);
    }
    let autostart = raw
        .autostart
        .into_iter()
        .filter(|argv| !argv.is_empty())
        .collect();
    Ok(Config {
        keyboard: raw.keyboard,
        bindings,
        drag_snap: raw.drag_snap,
        auto_snap_assist: raw.auto_snap_assist,
        snap_group_session: raw.snap_group_session,
        snap_group_control: raw.snap_group_control,
        snap_group_profiles: profiles,
        snap_group_launch: raw.snap_group_launch,
        drag_snap_zones: raw.drag_snap_zones,
        snap_zones: zones,
        workspace_window_control: raw.workspace_window_control,
        autostart,
    })
}

/// Editor-owned profile: independent of the main TOML and its keybindings.
#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
struct ZoneProfile {
    version: u8,
    snap_zones: BTreeMap<String, Vec<u16>>,
}

pub fn parse_zone_profile(text: &str) -> Result<BTreeMap<String, SnapZone>, ConfigError> {
    if text.len() > 8192 {
        return Err(ConfigError::Toml("zone profile exceeds 8192 bytes".into()));
    }
    let profile: ZoneProfile = toml::from_str(text).map_err(|err| ConfigError::Toml(err.to_string()))?;
    if profile.version != 1 || profile.snap_zones.len() > 32 {
        return Err(ConfigError::Toml("unsupported zone profile version or count".into()));
    }
    let mut zones = BTreeMap::new();
    for (name, bounds) in profile.snap_zones {
        if name.is_empty() || name.len() > 32
            || !name.bytes().all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'-' || b == b'_')
        {
            return Err(ConfigError::Toml(format!("invalid zone profile name {name:?}")));
        }
        let zone = bounds.try_into().ok().and_then(SnapZone::new).ok_or_else(|| ConfigError::Toml(format!("invalid zone profile bounds {name:?}")))?;
        zones.insert(name, zone);
    }
    Ok(zones)
}

/// The caller must have selected editor-owned mode at startup. The main TOML
/// and its keyboard bindings are not changed by a live profile update.
pub fn replace_editor_zones(config: &mut Config, zones: BTreeMap<String, SnapZone>) {
    config.drag_snap_zones = !zones.is_empty();
    config.snap_zones = zones;
}

fn parse_binding(raw: &RawBinding, zones: &BTreeMap<String, SnapZone>) -> Result<Binding, ConfigError> {
    let error = |reason: &str| ConfigError::Binding {
        keys: raw.keys.clone(),
        reason: reason.to_owned(),
    };
    let combo = parse_combo(&raw.keys).map_err(|reason| error(&reason))?;
    if raw.action != "spawn" && !raw.command.is_empty() {
        return Err(error("only spawn takes a command"));
    }
    let action = match raw.action.as_str() {
        "close" => Action::CloseWindow,
        "quit" => Action::Quit,
        "minimize" => Action::Minimize,
        "restore-minimized" => Action::RestoreMinimized,
        "toggle-maximize" => Action::ToggleMaximize,
        "toggle-fullscreen" => Action::ToggleFullscreen,
        "cycle-windows" => Action::CycleWindows { reverse: false },
        "cycle-windows-reverse" => Action::CycleWindows { reverse: true },
        "toggle-desktop" => Action::ToggleDesktop,
        "snap-left" => Action::Snap(SnapSide::Left),
        "snap-right" => Action::Snap(SnapSide::Right),
        "snap-top" => Action::Snap(SnapSide::Top),
        "snap-bottom" => Action::Snap(SnapSide::Bottom),
        "snap-top-left" => Action::Snap(SnapSide::TopLeft),
        "snap-top-right" => Action::Snap(SnapSide::TopRight),
        "snap-bottom-left" => Action::Snap(SnapSide::BottomLeft),
        "snap-bottom-right" => Action::Snap(SnapSide::BottomRight),
        "restore-floating" => Action::RestoreFloating,
        "snap-assist-next" => Action::SnapAssistNext,
        "snap-assist-accept" => Action::SnapAssistAccept,
        "snap-assist-cancel" => Action::SnapAssistCancel,
        "snap-group-next" => Action::SnapGroupNext,
        "snap-group-minimize" => Action::SnapGroupMinimize,
        "snap-group-restore" => Action::SnapGroupRestore,
        "snap-group-dissolve" => Action::SnapGroupDissolve,
        "snap-group-create" => Action::SnapGroupCreate,
        "snap-group-save-session" => Action::SnapGroupSaveSession,
        "snap-group-restore-session" => Action::SnapGroupRestoreSession,
        "spawn" if raw.command.is_empty() => return Err(error("spawn needs a non-empty command")),
        "spawn" => Action::Spawn(raw.command.clone()),
        other => {
            let target = |suffix: &str| suffix.parse::<u8>().ok()
                .filter(|number| (1..=WORKSPACE_COUNT).contains(number) && suffix == number.to_string());
            if let Some(name) = other.strip_prefix("snap-group-save-profile-").filter(|n| group_session::valid_profile_name(n)) {
                Action::SnapGroupSaveProfile(name.to_owned())
            } else if let Some(name) = other.strip_prefix("snap-group-restore-profile-").filter(|n| group_session::valid_profile_name(n)) {
                Action::SnapGroupRestoreProfile(name.to_owned())
            } else if let Some(name) = other.strip_prefix("snap-group-launch-profile-").filter(|n| group_session::valid_profile_name(n)) {
                Action::SnapGroupLaunchProfile(name.to_owned())
            } else if let Some(name) = other.strip_prefix("snap-zone-") {
                let zone = zones.get(name).copied()
                    .ok_or_else(|| error(&format!("unknown snap zone {name:?}")))?;
                Action::Snap(SnapSide::Zone(zone))
            } else if let Some(number) = other.strip_prefix("snap-group-move-to-workspace-").and_then(target) {
                Action::SnapGroupMoveToWorkspace(number)
            } else if let Some(number) = other.strip_prefix("workspace-").and_then(target) {
                Action::SwitchWorkspace(number)
            } else if let Some(number) = other.strip_prefix("move-to-workspace-").and_then(target) {
                Action::MoveToWorkspace(number)
            } else {
                return Err(error(&format!("unknown action {other:?}")));
            }
        }
    };
    Ok(Binding { combo, action })
}

/// Parses `"Super+Shift+Return"` style key combinations.
pub fn parse_combo(text: &str) -> Result<KeyCombo, String> {
    let parts: Vec<&str> = text.split('+').map(str::trim).collect();
    let Some((key, modifier_names)) = parts.split_last() else {
        return Err("empty key combination".into());
    };
    if key.is_empty() {
        return Err("missing key".into());
    }
    let mut modifiers = Modifiers::default();
    for name in modifier_names {
        let flag = match name.to_ascii_lowercase().as_str() {
            "super" | "logo" | "mod4" | "meta" | "win" => &mut modifiers.logo,
            "ctrl" | "control" => &mut modifiers.ctrl,
            "alt" | "mod1" => &mut modifiers.alt,
            "shift" => &mut modifiers.shift,
            _ => return Err(format!("unknown modifier {name:?}")),
        };
        if *flag {
            return Err(format!("modifier {name:?} given twice"));
        }
        *flag = true;
    }
    let keysym = xkb::keysym_from_name(key, KEYSYM_CASE_INSENSITIVE);
    if keysym.raw() == 0 {
        return Err(format!("unknown key {key:?}"));
    }
    Ok(KeyCombo {
        modifiers,
        keysym: lower(keysym),
    })
}

fn lower(keysym: Keysym) -> Keysym {
    let Some(ch) = keysym.key_char().filter(|ch| ch.is_uppercase()) else {
        return keysym;
    };
    let mut lowered = ch.to_lowercase();
    match (lowered.next(), lowered.next()) {
        (Some(single), None) => Keysym::from_char(single),
        _ => keysym,
    }
}

/// Returns the binding matching a key press, given the current modifiers and
/// the key's unshifted keysyms.
pub fn find_binding<'a>(
    bindings: &'a [Binding],
    modifiers: Modifiers,
    raw_syms: &[Keysym],
) -> Option<&'a Binding> {
    bindings.iter().find(|binding| {
        binding.combo.modifiers == modifiers
            && raw_syms.iter().any(|sym| lower(*sym) == binding.combo.keysym)
    })
}

fn default_bindings() -> Vec<Binding> {
    let table: [(&str, Action); 29] = [
        ("Super+Q", Action::CloseWindow),
        ("Super+Shift+E", Action::Quit),
        ("Super+Return", Action::Spawn(vec!["kitty".into()])),
        ("Super+M", Action::Minimize),
        ("Super+Shift+M", Action::RestoreMinimized),
        ("Super+Up", Action::ToggleMaximize),
        ("Super+F", Action::ToggleFullscreen),
        ("Alt+Tab", Action::CycleWindows { reverse: false }),
        ("Alt+Shift+Tab", Action::CycleWindows { reverse: true }),
        ("Super+D", Action::ToggleDesktop),
        ("Super+Left", Action::Snap(SnapSide::Left)),
        ("Super+Right", Action::Snap(SnapSide::Right)),
        ("Super+Alt+Up", Action::Snap(SnapSide::Top)),
        ("Super+Alt+Down", Action::Snap(SnapSide::Bottom)),
        ("Super+Shift+Left", Action::Snap(SnapSide::TopLeft)),
        ("Super+Shift+Right", Action::Snap(SnapSide::TopRight)),
        ("Super+Ctrl+Left", Action::Snap(SnapSide::BottomLeft)),
        ("Super+Ctrl+Right", Action::Snap(SnapSide::BottomRight)),
        ("Super+Down", Action::RestoreFloating),
        ("Super+Alt+A", Action::SnapAssistNext),
        ("Super+Alt+Return", Action::SnapAssistAccept),
        ("Super+Alt+Escape", Action::SnapAssistCancel),
        ("Super+Alt+G", Action::SnapGroupNext),
        ("Super+Alt+M", Action::SnapGroupMinimize),
        ("Super+Alt+R", Action::SnapGroupRestore),
        ("Super+Alt+Shift+G", Action::SnapGroupDissolve),
        ("Super+Alt+J", Action::SnapGroupCreate),
        ("Super+Alt+Shift+S", Action::SnapGroupSaveSession),
        ("Super+Alt+Shift+R", Action::SnapGroupRestoreSession),
    ];
    let mut bindings: Vec<_> = table
        .into_iter()
        .filter_map(|(keys, action)| {
            parse_combo(keys)
                .ok()
                .map(|combo| Binding { combo, action })
        })
        .collect();
    for number in 1..=WORKSPACE_COUNT {
        for (keys, action) in [
            (format!("Super+{number}"), Action::SwitchWorkspace(number)),
            (format!("Super+Shift+{number}"), Action::MoveToWorkspace(number)),
            (format!("Super+Alt+Shift+{number}"), Action::SnapGroupMoveToWorkspace(number)),
        ] {
            if let Ok(combo) = parse_combo(&keys) {
                bindings.push(Binding { combo, action });
            }
        }
    }
    bindings
}

#[cfg(test)]
mod tests {
    use super::*;

    fn action_for(config: &Config, keys: &str) -> Option<Action> {
        let combo = parse_combo(keys).ok()?;
        find_binding(&config.bindings, combo.modifiers, &[combo.keysym]).map(|b| b.action.clone())
    }

    #[test]
    fn editor_profile_replacement_preserves_other_config_and_rejects_invalid_input() {
        let first = "version = 1\n[snap_zones]\nmain = [0, 0, 7000, 10000]\n";
        let second = "version = 1\n[snap_zones]\nother = [5000, 0, 10000, 10000]\n";
        let mut config = parse("drag_snap = false").unwrap();
        let original = config.bindings.clone();
        replace_editor_zones(&mut config, parse_zone_profile(first).unwrap());
        assert!(config.drag_snap_zones);
        assert!(!config.drag_snap);
        assert_eq!(config.snap_zones.get("main").copied(), SnapZone::new([0, 0, 7000, 10000]));
        replace_editor_zones(&mut config, parse_zone_profile(second).unwrap());
        assert!(!config.snap_zones.contains_key("main"));
        assert!(config.snap_zones.contains_key("other"));
        for bad in ["version = 2\n[snap_zones]", "version = 1\n[snap_zones]\nbad = [0,0,0,1]",
                    "version = 1\nextra = true\n[snap_zones]"] {
            assert!(parse_zone_profile(bad).is_err());
        }
        replace_editor_zones(&mut config, parse_zone_profile("version = 1\n[snap_zones]\n").unwrap());
        assert!(!config.drag_snap_zones);
        assert!(config.snap_zones.is_empty());
        assert!(!config.drag_snap);
        assert_eq!(config.bindings, original);
    }

    #[test]
    fn named_group_profiles_and_launch_argv_are_explicit_and_validated() {
        let config = parse(r#"
            snap_group_session = true
            snap_group_profiles = ["creative", "dev"]
            [snap_group_launch.creative]
            "org.blender.Blender" = ["blender", "--factory-startup"]
            [[binding]]
            keys = "Super+Ctrl+F1"
            action = "snap-group-save-profile-creative"
            [[binding]]
            keys = "Super+Ctrl+F2"
            action = "snap-group-restore-profile-dev"
            [[binding]]
            keys = "Super+Ctrl+F3"
            action = "snap-group-launch-profile-creative"
        "#).unwrap();
        assert_eq!(config.snap_group_profiles.len(),2);
        assert_eq!(action_for(&config,"Super+Ctrl+F1"),Some(Action::SnapGroupSaveProfile("creative".into())));
        assert_eq!(action_for(&config,"Super+Ctrl+F2"),Some(Action::SnapGroupRestoreProfile("dev".into())));
        assert_eq!(action_for(&config,"Super+Ctrl+F3"),Some(Action::SnapGroupLaunchProfile("creative".into())));
        assert_eq!(config.snap_group_launch["creative"]["org.blender.Blender"],vec!["blender","--factory-startup"]);
        assert!(Config::default().snap_group_profiles.is_empty());
        for bad in [
            "snap_group_profiles = [\"../x\"]",
            "snap_group_profiles = [\"dev\",\"dev\"]",
            "[snap_group_launch.dev]\napp = [\"run\"]",
            "snap_group_profiles = [\"dev\"]\n[snap_group_launch.dev]\napp = []",
            "[[binding]]\nkeys = \"Alt+F1\"\naction = \"snap-group-save-profile-dev\"",
            "snap_group_profiles = [\"dev\"]\n[[binding]]\nkeys = \"Alt+F1\"\naction = \"snap-group-launch-profile-dev\"\ncommand = [\"run\"]",
        ] { assert!(parse(bad).is_err(), "{bad}"); }
    }

    #[test]
    fn group_session_is_opt_in_and_actions_are_remappable() {
        let defaults=Config::default();
        assert!(!defaults.snap_group_session);
        assert_eq!(action_for(&defaults,"Super+Alt+Shift+S"),Some(Action::SnapGroupSaveSession));
        assert_eq!(action_for(&defaults,"Super+Alt+Shift+R"),Some(Action::SnapGroupRestoreSession));
        assert!(parse("snap_group_session = true").unwrap().snap_group_session);
        assert!(parse("snap_group_session = \"true\"").is_err());
        let custom=parse("default_bindings = false\n[[binding]]\nkeys = \"Alt+F1\"\naction = \"snap-group-restore-session\"").unwrap();
        assert_eq!(action_for(&custom,"Alt+F1"),Some(Action::SnapGroupRestoreSession));
    }

    #[test]
    fn manual_group_and_batch_move_actions_are_remappable() {
        let defaults=Config::default();
        assert_eq!(action_for(&defaults,"Super+Alt+J"),Some(Action::SnapGroupCreate));
        assert_eq!(action_for(&defaults,"Super+Alt+Shift+9"),Some(Action::SnapGroupMoveToWorkspace(9)));
        assert_eq!(action_for(&defaults,"Super+Shift+9"),Some(Action::MoveToWorkspace(9)));
        for suffix in ["0","10","01","-1","x"] {
            assert!(parse(&format!("[[binding]]\nkeys = \"Alt+F1\"\naction = \"snap-group-move-to-workspace-{suffix}\"")).is_err());
        }
        let custom=parse("default_bindings = false\n[[binding]]\nkeys = \"Alt+F1\"\naction = \"snap-group-create\"\n[[binding]]\nkeys = \"Alt+F2\"\naction = \"snap-group-move-to-workspace-3\"").unwrap();
        assert_eq!(action_for(&custom,"Alt+F1"),Some(Action::SnapGroupCreate));
        assert_eq!(action_for(&custom,"Alt+F2"),Some(Action::SnapGroupMoveToWorkspace(3)));
    }

    #[test]
    fn snap_group_actions_are_remappable() {
        let defaults = Config::default();
        for (keys, name, action) in [
            ("Super+Alt+G","snap-group-next",Action::SnapGroupNext),
            ("Super+Alt+M","snap-group-minimize",Action::SnapGroupMinimize),
            ("Super+Alt+R","snap-group-restore",Action::SnapGroupRestore),
            ("Super+Alt+Shift+G","snap-group-dissolve",Action::SnapGroupDissolve),
        ] {
            assert_eq!(action_for(&defaults,keys),Some(action.clone()));
            let cfg=parse(&format!("default_bindings = false\n[[binding]]\nkeys = \"Alt+F1\"\naction = \"{name}\"")).unwrap();
            assert_eq!(action_for(&cfg,"Alt+F1"),Some(action));
        }
    }

    #[test]
    fn snap_assist_shortcuts_and_optional_automatic_offer() {
        let defaults = Config::default();
        assert!(!defaults.auto_snap_assist);
        assert_eq!(action_for(&defaults, "Super+Alt+A"), Some(Action::SnapAssistNext));
        assert_eq!(action_for(&defaults, "Super+Alt+Return"), Some(Action::SnapAssistAccept));
        assert_eq!(action_for(&defaults, "Super+Alt+Escape"), Some(Action::SnapAssistCancel));
        let custom = parse("auto_snap_assist = true\ndefault_bindings = false\n[[binding]]\nkeys = \"Alt+F1\"\naction = \"snap-assist-next\"").unwrap();
        assert!(custom.auto_snap_assist);
        assert_eq!(action_for(&custom, "Alt+F1"), Some(Action::SnapAssistNext));
        assert_eq!(action_for(&custom, "Super+Alt+A"), None);
        assert!(parse("auto_snap_assist = \"true\"").is_err());
    }

    #[test]
    fn drag_zone_selection_is_opt_in_and_retains_unbound_zones() {
        let defaults = Config::default();
        assert!(!defaults.drag_snap_zones);
        assert!(defaults.snap_zones.is_empty());
        let config = parse(r#"
            drag_snap_zones = true
            [snap_zones]
            left = [0, 0, 4000, 10000]
            right = [4000, 0, 10000, 10000]
        "#).unwrap();
        assert!(config.drag_snap_zones);
        assert!(config.drag_snap);
        assert_eq!(config.snap_zones.len(), 2);
        assert_eq!(config.snap_zones.get("left").copied(), SnapZone::new([0, 0, 4000, 10000]));
        assert!(!parse("drag_snap_zones = false").unwrap().drag_snap_zones);
        assert!(parse("drag_snap_zones = \"true\"").is_err());
    }

    #[test]
    fn named_custom_zones_are_opt_in_and_keep_existing_bindings() {
        let config = parse(r#"
            [snap_zones]
            main = [0, 0, 7000, 10000]
            reference = [7000, 5000, 10000, 10000]
            [[binding]]
            keys = "Super+Alt+1"
            action = "snap-zone-main"
            [[binding]]
            keys = "Super+Alt+2"
            action = "snap-zone-reference"
        "#).unwrap();
        assert_eq!(action_for(&config, "Super+Alt+1"),
            Some(Action::Snap(SnapSide::Zone(SnapZone::new([0, 0, 7000, 10000]).unwrap()))));
        assert_eq!(action_for(&config, "Super+Alt+2"),
            Some(Action::Snap(SnapSide::Zone(SnapZone::new([7000, 5000, 10000, 10000]).unwrap()))));
        assert_eq!(action_for(&config, "Super+Left"), Some(Action::Snap(SnapSide::Left)));
        assert_eq!(action_for(&config, "Super+1"), Some(Action::SwitchWorkspace(1)));
        assert_eq!(action_for(&Config::default(), "Super+Alt+1"), None);
        assert!(parse("[[binding]]\nkeys = \"Super+Alt+1\"\naction = \"snap-zone-missing\"").is_err());
    }

    #[test]
    fn custom_zone_config_rejects_bad_or_oversized_tables() {
        for text in [
            "[snap_zones]\nmain = [0, 0, 0, 10000]",
            "[snap_zones]\nmain = [0, 0, 10001, 10000]",
            "[snap_zones]\nmain = [-1, 0, 10000, 10000]",
            "[snap_zones]\nmain = [0, 0, 10000]",
            "[snap_zones]\nmain = [0, 0, 10000, 10000, 0]",
            "[snap_zones]\nmain = [0, 0, 10000.0, 10000]",
            "[snap_zones]\n\"bad name\" = [0, 0, 10000, 10000]",
            "[snap_zones]\nmain = [0, 0, 10000, 10000]\nmain = [0, 0, 5000, 5000]",
        ] {
            assert!(parse(text).is_err(), "accepted {text:?}");
        }
        let oversized = (0..33).map(|i| format!("zone{i} = [0, 0, 10000, 10000]\n")).collect::<String>();
        assert!(parse(&format!("[snap_zones]\n{oversized}")).is_err());
    }

    #[test]
    fn defaults_include_close_quit_and_spawn() {
        let config = Config::default();
        assert_eq!(action_for(&config, "Super+Q"), Some(Action::CloseWindow));
        assert_eq!(action_for(&config, "Super+Shift+E"), Some(Action::Quit));
        assert!(matches!(action_for(&config, "Super+Return"), Some(Action::Spawn(_))));
    }

    #[test]
    fn window_cycle_bindings_are_directional_and_configurable() {
        let config = Config::default();
        assert_eq!(
            action_for(&config, "Alt+Tab"),
            Some(Action::CycleWindows { reverse: false })
        );
        assert_eq!(
            action_for(&config, "Alt+Shift+Tab"),
            Some(Action::CycleWindows { reverse: true })
        );
        assert_eq!(action_for(&config, "Alt+Ctrl+Tab"), None);

        let config = parse(
            r#"
            default_bindings = false
            [[binding]]
            keys = "Super+Tab"
            action = "cycle-windows"
            [[binding]]
            keys = "Super+Shift+Tab"
            action = "cycle-windows-reverse"
            "#,
        )
        .unwrap();
        assert_eq!(action_for(&config, "Alt+Tab"), None);
        assert_eq!(
            action_for(&config, "Super+Tab"),
            Some(Action::CycleWindows { reverse: false })
        );
        assert_eq!(
            action_for(&config, "Super+Shift+Tab"),
            Some(Action::CycleWindows { reverse: true })
        );
    }

    #[test]
    fn show_desktop_binding_can_be_reassigned_or_disabled() {
        assert_eq!(
            action_for(&Config::default(), "Super+D"),
            Some(Action::ToggleDesktop)
        );
        let config = parse(
            r#"
            default_bindings = false
            [[binding]]
            keys = "Ctrl+Alt+D"
            action = "toggle-desktop"
            "#,
        )
        .unwrap();
        assert_eq!(action_for(&config, "Super+D"), None);
        assert_eq!(
            action_for(&config, "Ctrl+Alt+D"),
            Some(Action::ToggleDesktop)
        );
    }

    #[test]
    fn snap_bindings_preserve_existing_maximize_and_minimize() {
        let config = Config::default();
        assert_eq!(action_for(&config, "Super+Left"), Some(Action::Snap(SnapSide::Left)));
        assert_eq!(action_for(&config, "Super+Right"), Some(Action::Snap(SnapSide::Right)));
        assert_eq!(action_for(&config, "Super+Down"), Some(Action::RestoreFloating));
        assert_eq!(action_for(&config, "Super+Up"), Some(Action::ToggleMaximize));
        assert_eq!(action_for(&config, "Super+M"), Some(Action::Minimize));
        let custom = parse(r#"
            default_bindings = false
            [[binding]]
            keys = "Ctrl+Alt+Left"
            action = "snap-left"
            [[binding]]
            keys = "Ctrl+Alt+Right"
            action = "snap-right"
            [[binding]]
            keys = "Ctrl+Alt+Down"
            action = "restore-floating"
            "#).unwrap();
        assert_eq!(action_for(&custom, "Super+Left"), None);
        assert_eq!(action_for(&custom, "Ctrl+Alt+Left"), Some(Action::Snap(SnapSide::Left)));
        assert_eq!(action_for(&custom, "Ctrl+Alt+Right"), Some(Action::Snap(SnapSide::Right)));
        assert_eq!(action_for(&custom, "Ctrl+Alt+Down"), Some(Action::RestoreFloating));
    }

    #[test]
    fn workspace_window_control_requires_explicit_boolean_opt_in() {
        assert!(!Config::default().workspace_window_control);
        assert!(!parse("").unwrap().workspace_window_control);
        assert!(parse("workspace_window_control = true").unwrap().workspace_window_control);
        assert!(parse("workspace_window_control = \"true\"").is_err());
        assert_eq!(action_for(&parse("").unwrap(),"Super+Shift+2"), Some(Action::MoveToWorkspace(2)));
    }

    #[test]
    fn edge_drop_can_be_disabled_without_disabling_keyboard_snap() {
        assert!(Config::default().drag_snap);
        assert!(parse("").unwrap().drag_snap);
        let config = parse("drag_snap = false").unwrap();
        assert!(!config.drag_snap);
        assert_eq!(action_for(&config, "Super+Left"), Some(Action::Snap(SnapSide::Left)));
        assert_eq!(action_for(&config, "Super+Shift+Right"), Some(Action::Snap(SnapSide::TopRight)));
        assert!(parse("drag_snap = \"false\"").is_err());
    }

    #[test]
    fn vertical_snap_bindings_are_distinct_configurable_and_keep_restore() {
        let config = Config::default();
        assert_eq!(action_for(&config, "Super+Alt+Up"), Some(Action::Snap(SnapSide::Top)));
        assert_eq!(action_for(&config, "Super+Alt+Down"), Some(Action::Snap(SnapSide::Bottom)));
        assert_eq!(action_for(&config, "Super+Up"), Some(Action::ToggleMaximize));
        assert_eq!(action_for(&config, "Super+Down"), Some(Action::RestoreFloating));
        for (action, side) in [("snap-top", SnapSide::Top), ("snap-bottom", SnapSide::Bottom)] {
            let custom = parse(&format!("default_bindings = false\n[[binding]]\nkeys = \"Alt+F1\"\naction = \"{action}\"")).unwrap();
            assert_eq!(action_for(&custom, "Alt+F1"), Some(Action::Snap(side)));
            assert_eq!(action_for(&custom, "Super+Alt+Up"), None);
            assert_eq!(action_for(&custom, "Super+Alt+Down"), None);
        }
        let config = parse("drag_snap = false").unwrap();
        assert_eq!(action_for(&config, "Super+Alt+Up"), Some(Action::Snap(SnapSide::Top)));
    }

    #[test]
    fn corner_snap_bindings_are_distinct_and_configurable() {
        let config = Config::default();
        for (keys, side) in [
            ("Super+Shift+Left", SnapSide::TopLeft),
            ("Super+Shift+Right", SnapSide::TopRight),
            ("Super+Ctrl+Left", SnapSide::BottomLeft),
            ("Super+Ctrl+Right", SnapSide::BottomRight),
        ] {
            assert_eq!(action_for(&config, keys), Some(Action::Snap(side)));
        }
        assert_eq!(action_for(&config, "Super+Left"), Some(Action::Snap(SnapSide::Left)));
        for (action, side) in [
            ("snap-top-left", SnapSide::TopLeft),
            ("snap-top-right", SnapSide::TopRight),
            ("snap-bottom-left", SnapSide::BottomLeft),
            ("snap-bottom-right", SnapSide::BottomRight),
        ] {
            let custom = parse(&format!("default_bindings = false\n[[binding]]\nkeys = \"Alt+F1\"\naction = \"{action}\"")).unwrap();
            assert_eq!(action_for(&custom, "Alt+F1"), Some(Action::Snap(side)));
            assert_eq!(action_for(&custom, "Super+Shift+Left"), None);
        }
    }

    #[test]
    fn workspace_bindings_are_numbered_validated_and_reassignable() {
        let config = Config::default();
        for number in 1..=WORKSPACE_COUNT {
            assert_eq!(action_for(&config, &format!("Super+{number}")), Some(Action::SwitchWorkspace(number)));
            assert_eq!(action_for(&config, &format!("Super+Shift+{number}")), Some(Action::MoveToWorkspace(number)));
        }
        assert_eq!(action_for(&config, "Super+0"), None);
        for action in ["workspace-0", "workspace-10", "workspace-01", "move-to-workspace-0", "move-to-workspace-10"] {
            assert!(parse(&format!("[[binding]]\nkeys = \"Alt+F1\"\naction = \"{action}\"")).is_err());
        }
        let custom = parse("default_bindings = false\n[[binding]]\nkeys = \"Alt+F1\"\naction = \"workspace-9\"\n[[binding]]\nkeys = \"Alt+F2\"\naction = \"move-to-workspace-3\"").unwrap();
        assert_eq!(action_for(&custom, "Alt+F1"), Some(Action::SwitchWorkspace(9)));
        assert_eq!(action_for(&custom, "Alt+F2"), Some(Action::MoveToWorkspace(3)));
        assert_eq!(action_for(&custom, "Super+9"), None);
    }

    #[test]
    fn empty_file_gives_defaults() {
        assert_eq!(parse(""), Ok(Config::default()));
    }

    #[test]
    fn combo_parsing_is_case_insensitive() {
        assert_eq!(parse_combo("super+shift+q"), parse_combo("Super+Shift+Q"));
    }

    #[test]
    fn combo_rejects_unknown_modifier() {
        assert!(parse_combo("Hyper+Q").is_err());
    }

    #[test]
    fn combo_rejects_unknown_key() {
        assert!(parse_combo("Super+NoSuchKey").is_err());
    }

    #[test]
    fn combo_rejects_duplicate_modifier() {
        assert!(parse_combo("Ctrl+Control+A").is_err());
    }

    #[test]
    fn modifiers_must_match_exactly() {
        let config = Config::default();
        assert_eq!(action_for(&config, "Super+Ctrl+Q"), None);
    }

    #[test]
    fn shifted_keysym_matches_lowercase_binding() {
        let config = Config::default();
        let modifiers = Modifiers {
            logo: true,
            shift: true,
            ..Modifiers::default()
        };
        let upper_e = xkb::keysym_from_name("E", 0);
        assert_eq!(
            find_binding(&config.bindings, modifiers, &[upper_e]).map(|b| &b.action),
            Some(&Action::Quit)
        );
    }

    #[test]
    fn user_binding_replaces_default_on_same_keys() {
        let config = parse(
            r#"
            [[binding]]
            keys = "Super+Return"
            action = "spawn"
            command = ["foot"]
            "#,
        );
        assert_eq!(
            config.ok().and_then(|c| action_for(&c, "Super+Return")),
            Some(Action::Spawn(vec!["foot".into()]))
        );
    }

    #[test]
    fn defaults_can_be_disabled() {
        let config = parse("default_bindings = false");
        assert_eq!(config.map(|c| c.bindings.len()), Ok(0));
    }

    #[test]
    fn spawn_without_command_is_rejected() {
        let result = parse(
            r#"
            [[binding]]
            keys = "Super+T"
            action = "spawn"
            "#,
        );
        assert!(matches!(result, Err(ConfigError::Binding { .. })));
    }

    #[test]
    fn command_on_non_spawn_action_is_rejected() {
        let result = parse(
            r#"
            [[binding]]
            keys = "Super+T"
            action = "close"
            command = ["x"]
            "#,
        );
        assert!(matches!(result, Err(ConfigError::Binding { .. })));
    }

    #[test]
    fn unknown_keys_are_rejected() {
        assert!(matches!(parse("bogus = 1"), Err(ConfigError::Toml(_))));
    }

    #[test]
    fn autostart_skips_empty_commands() {
        let config = parse(r#"autostart = [["qs", "-p", "shell.qml"], []]"#);
        assert_eq!(
            config.map(|c| c.autostart),
            Ok(vec![vec!["qs".to_owned(), "-p".into(), "shell.qml".into()]])
        );
    }

    #[test]
    fn shipped_example_config_parses() {
        let config = parse(include_str!("../compositor.example.toml"));
        assert_eq!(
            config.ok().and_then(|c| action_for(&c, "Ctrl+Alt+BackSpace")),
            Some(Action::Quit)
        );
    }

    #[test]
    fn keyboard_section_is_parsed() {
        let config = parse(
            r#"
            [keyboard]
            layout = "kr"
            options = "korean:ralt_hangul"
            "#,
        );
        assert_eq!(
            config.map(|c| (c.keyboard.layout, c.keyboard.options)),
            Ok(("kr".to_owned(), Some("korean:ralt_hangul".to_owned())))
        );
    }
}
