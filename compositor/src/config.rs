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
    fs::File,
    io::Read,
    os::unix::fs::OpenOptionsExt,
    path::{Path, PathBuf},
};

use serde::Deserialize;
use smithay::input::keyboard::{
    xkb::{self, KEYSYM_CASE_INSENSITIVE},
    Keysym, ModifiersState,
};

use crate::wm::{batch_layout::BatchLayout, focus::FocusDirection, geometry::{FloatingAnchor, SnapSide, SnapZone}, keyboard_geometry::{Nudge, SizePreset}, stack::{WorkspaceTarget, WORKSPACE_COUNT}};

const MAX_ZONE_PROFILE_BYTES: usize = 8192;

/// Window actions scoped to the focused toplevel's nonempty app ID.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum AppWindowAction {
    Cycle { reverse: bool },
    SwitchOther,
    MinimizePeers,
    RestoreRecent,
    RestoreAll,
}

/// Window actions that create or operate on a snap group.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum SnapGroupAction {
    Next,
    Minimize,
    Restore,
    Dissolve,
    Create,
    MoveToWorkspace(u8),
}

use crate::group_session;

/// Something a keybinding can do.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Action {
    CloseWindow,
    Screenshot,
    ConfirmRecording,
    Quit,
    ReleasePointer,
    ReloadConfig,
    Spawn(Vec<String>),
    Minimize,
    RestoreMinimized,
    ToggleMaximize,
    ToggleFullscreen,
    CycleWindows { reverse: bool },
    FocusDirection(FocusDirection),
    AppWindow(AppWindowAction),
    ToggleDesktop,
    ToggleFocusIsolation,
    ToggleOverview,
    // Internal modal commands; only ToggleOverview is a configurable action.
    OverviewStep { reverse: bool, page: bool },
    OverviewConfirm,
    OverviewWorkspace(u8),
    OverviewMove(u8),
    OverviewDirection(crate::overview::Direction),
    OverviewCancel,
    OverviewSearch,
    OverviewManage(crate::overview::Manage),
    OverviewSearchEdit(crate::overview::SearchEdit),
    Snap(SnapSide),
    SnapAssistNext,
    SnapAssistAccept,
    SnapAssistCancel,
    SnapGroup(SnapGroupAction),
    SnapGroupSaveSession,
    SnapGroupRestoreSession,
    SnapGroupSaveProfile(String),
    SnapGroupRestoreProfile(String),
    SnapGroupLaunchProfile(String),
    RestoreFloating,
    PlaceFloating(FloatingAnchor),
    NudgeFloating { direction: Nudge, fine: bool },
    PresetFloating(SizePreset),
    ArrangeWindows(BatchLayout),
    RestoreArrangedWindows,
    SwitchWorkspace(u8),
    MoveToWorkspace(u8),
    NavigateWorkspace { target: WorkspaceTarget, follow: bool },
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

impl KeyboardConfig {
    /// Repeat-only changes do not need to rebuild the keymap or reset its locks.
    pub fn same_keymap(&self, other: &Self) -> bool {
        self.rules == other.rules && self.model == other.model
            && self.layout == other.layout && self.variant == other.variant
            && self.options == other.options
    }

    pub fn xkb_config(&self) -> smithay::input::keyboard::XkbConfig<'_> {
        smithay::input::keyboard::XkbConfig {
            rules: &self.rules,
            model: &self.model,
            layout: &self.layout,
            variant: &self.variant,
            options: self.options.clone(),
        }
    }

    fn validate(&self) -> Result<(), ConfigError> {
        if self.repeat_rate.is_some_and(|value| !(0..=1000).contains(&value)) {
            return Err(ConfigError::Keyboard("repeat_rate must be between 0 and 1000".into()));
        }
        if self.repeat_delay.is_some_and(|value| !(0..=60_000).contains(&value)) {
            return Err(ConfigError::Keyboard("repeat_delay must be between 0 and 60000 milliseconds".into()));
        }
        if [&self.rules, &self.model, &self.layout, &self.variant]
            .into_iter().any(|value| value.contains('\0'))
            || self.options.as_ref().is_some_and(|value| value.contains('\0'))
        {
            return Err(ConfigError::Keyboard("XKB fields cannot contain NUL characters".into()));
        }
        Ok(())
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Config {
    pub keyboard: KeyboardConfig,
    pub bindings: Vec<Binding>,
    /// Snap windows when a move grab ends at an output edge.
    pub drag_snap: bool,
    /// Prefer empty desktop space and parent-centred transient dialogs on launch.
    pub smart_placement: bool,
    /// Magnetic alignment distance in logical pixels; zero disables it.
    pub window_magnet_distance: u8,
    /// Animate Overview thumbnail reveal; false provides reduced motion.
    pub overview_animations: bool,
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
    /// Exact, case-sensitive xdg app IDs assigned to initial workspaces.
    pub app_workspaces: BTreeMap<String, u8>,
    /// Commands started once the compositor socket is ready (argv form).
    pub autostart: Vec<Vec<String>>,
}

impl Default for Config {
    fn default() -> Self {
        Self {
            keyboard: KeyboardConfig::default(),
            bindings: default_bindings(),
            drag_snap: true,
            smart_placement: true,
            window_magnet_distance: 0,
            overview_animations: true,
            auto_snap_assist: false,
            snap_group_session: false,
            snap_group_control: false,
            snap_group_profiles: BTreeSet::new(),
            snap_group_launch: BTreeMap::new(),
            drag_snap_zones: false,
            snap_zones: BTreeMap::new(),
            workspace_window_control: false,
            app_workspaces: BTreeMap::new(),
            autostart: Vec::new(),
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum ConfigError {
    Read(String),
    Toml(String),
    Keyboard(String),
    Binding { keys: String, reason: String },
}

impl fmt::Display for ConfigError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Read(err) => write!(f, "cannot read config: {err}"),
            Self::Toml(err) => write!(f, "invalid config: {err}"),
            Self::Keyboard(err) => write!(f, "invalid keyboard config: {err}"),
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
    window_magnet_distance: u8,
    #[serde(default = "default_true")]
    smart_placement: bool,
    #[serde(default = "default_true")]
    overview_animations: bool,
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
    app_workspaces: BTreeMap<String, u8>,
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
    match read_config(path) {
        Ok(text) => parse(&text),
        Err(err) if err.kind() == std::io::ErrorKind::NotFound => Ok(Config::default()),
        Err(err) => Err(ConfigError::Read(err.to_string())),
    }
}

/// Reloading a missing file must preserve the running config, not replace it
/// with defaults during an editor's temporary remove-and-rename interval.
pub fn load_existing(path: &Path) -> Result<Config, ConfigError> {
    let text = read_config(path).map_err(|err| ConfigError::Read(err.to_string()))?;
    parse(&text)
}

const MAX_CONFIG_BYTES: u64 = 1024 * 1024;
const MAX_USER_BINDINGS: usize = 1024;
const MAX_AUTOSTART_COMMANDS: usize = 128;

fn read_config(path: &Path) -> std::io::Result<String> {
    // Open nonblocking before inspecting the descriptor: a separate metadata
    // check would race a replacement with a FIFO. Regular-file symlinks remain
    // supported for declarative configuration managers.
    let file = std::fs::OpenOptions::new().read(true)
        .custom_flags(smithay::reexports::rustix::fs::OFlags::NONBLOCK.bits() as i32)
        .open(path)?;
    let metadata = file.metadata()?;
    if !metadata.is_file() || metadata.len() > MAX_CONFIG_BYTES {
        return Err(std::io::Error::new(std::io::ErrorKind::InvalidData,
            "config must be a regular file of at most 1 MiB"));
    }
    // The file can grow after fstat, so its reported size is not the read limit.
    let mut text = String::new();
    file.take(MAX_CONFIG_BYTES + 1).read_to_string(&mut text)?;
    if text.len() as u64 > MAX_CONFIG_BYTES {
        return Err(std::io::Error::new(std::io::ErrorKind::InvalidData,
            "config grew beyond the 1 MiB limit while reading"));
    }
    Ok(text)
}

pub fn parse(text: &str) -> Result<Config, ConfigError> {
    if text.len() as u64 > MAX_CONFIG_BYTES {
        return Err(ConfigError::Toml("config exceeds 1 MiB".into()));
    }
    let raw: RawConfig = toml::from_str(text).map_err(|err| ConfigError::Toml(err.to_string()))?;
    raw.keyboard.validate()?;
    if raw.window_magnet_distance > 32 {
        return Err(ConfigError::Toml("window_magnet_distance must be in 0..=32 logical pixels".into()));
    }
    if raw.app_workspaces.len() > 128 {
        return Err(ConfigError::Toml("app_workspaces accepts at most 128 entries".into()));
    }
    for (app_id, workspace) in &raw.app_workspaces {
        if app_id.is_empty() || app_id.len() > 256 || app_id.trim() != app_id
            || app_id.chars().any(char::is_control)
            || !(1..=WORKSPACE_COUNT).contains(workspace)
        {
            return Err(ConfigError::Toml(format!(
                "invalid app_workspaces entry {app_id:?}: expected a nonempty exact app ID (up to 256 bytes) and workspace 1..={WORKSPACE_COUNT}"
            )));
        }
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

    let zones = parse_snap_zones(raw.snap_zones)?;
    if raw.binding.len() > MAX_USER_BINDINGS {
        return Err(ConfigError::Toml(format!("at most {MAX_USER_BINDINGS} user bindings are supported")));
    }
    let defaults = if raw.default_bindings { default_bindings() } else { Vec::new() };
    // Validate every declaration, even if a later binding overrides it.
    let user = raw.binding.iter().map(|entry| {
        let binding = parse_binding(entry, &zones)?;
        if let Action::SnapGroupSaveProfile(name) | Action::SnapGroupRestoreProfile(name)
            | Action::SnapGroupLaunchProfile(name) = &binding.action {
            if !profiles.contains(name) {
                return Err(ConfigError::Binding {
                    keys: entry.keys.clone(),
                    reason: "undeclared group profile".into(),
                });
            }
        }
        Ok(binding)
    }).collect::<Result<Vec<_>, ConfigError>>()?;
    let bindings = merge_bindings(defaults.into_iter().chain(user));
    let autostart: Vec<_> = raw.autostart.into_iter().filter(|argv| !argv.is_empty()).collect();
    if autostart.len() > MAX_AUTOSTART_COMMANDS {
        return Err(ConfigError::Toml(format!("at most {MAX_AUTOSTART_COMMANDS} autostart commands are supported")));
    }
    for (index, argv) in autostart.iter().enumerate() {
        validate_command(argv).map_err(|reason| ConfigError::Toml(
            format!("invalid autostart command {}: {reason}", index + 1)
        ))?;
    }
    Ok(Config {
        keyboard: raw.keyboard,
        bindings,
        drag_snap: raw.drag_snap,
        smart_placement: raw.smart_placement,
        window_magnet_distance: raw.window_magnet_distance,
        overview_animations: raw.overview_animations,
        auto_snap_assist: raw.auto_snap_assist,
        snap_group_session: raw.snap_group_session,
        snap_group_control: raw.snap_group_control,
        snap_group_profiles: profiles,
        snap_group_launch: raw.snap_group_launch,
        drag_snap_zones: raw.drag_snap_zones,
        snap_zones: zones,
        workspace_window_control: raw.workspace_window_control,
        app_workspaces: raw.app_workspaces,
        autostart,
    })
}

// Use the canonical modifier/keysym identity, not the user's spelling.
// Last declaration wins and moves to the end, exactly as retain+push did.
// O(n log n) merge instead of scanning the growing vector for every binding.
fn merge_bindings(bindings: impl IntoIterator<Item = Binding>) -> Vec<Binding> {
    let mut latest = BTreeMap::new();
    for (index, binding) in bindings.into_iter().enumerate() {
        let m = binding.combo.modifiers;
        let key = (m.logo, m.ctrl, m.alt, m.shift, binding.combo.keysym.raw());
        latest.insert(key, (index, binding));
    }
    let mut ordered: Vec<_> = latest.into_values().collect();
    ordered.sort_unstable_by_key(|(index, _)| *index);
    ordered.into_iter().map(|(_, binding)| binding).collect()
}

// An empty argument after argv[0] is legitimate; never interpret argv as a
// shell string or check whether the executable happens to exist at reload.
fn validate_command(argv: &[String]) -> Result<(), &'static str> {
    if argv.first().map_or(true, String::is_empty) {
        return Err("command needs a non-empty executable");
    }
    if argv.iter().any(|arg| arg.contains('\0')) {
        return Err("command arguments cannot contain NUL characters");
    }
    Ok(())
}

fn parse_snap_zones(raw_zones: BTreeMap<String, Vec<u16>>) -> Result<BTreeMap<String, SnapZone>, ConfigError> {
    if raw_zones.len() > 32 {
        return Err(ConfigError::Toml("snap_zones accepts at most 32 named zones".into()));
    }
    let mut zones = BTreeMap::new();
    for (name, bounds) in raw_zones {
        if name.is_empty() || name.len() > 32
            || !name.bytes().all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'-' || b == b'_')
        {
            return Err(ConfigError::Toml(format!("invalid snap zone name {name:?}")));
        }
        let zone = bounds.try_into().ok().and_then(SnapZone::new).ok_or_else(|| {
            ConfigError::Toml(format!(
                "invalid snap zone {name:?}: expected exactly four coordinates [left, top, right, bottom] in 0..=10000 with positive area"
            ))
        })?;
        zones.insert(name, zone);
    }
    Ok(zones)
}

/// Editor-owned profile: independent of the main TOML and its keybindings.
#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
struct ZoneProfile {
    version: u8,
    snap_zones: BTreeMap<String, Vec<u16>>,
}

pub fn read_zone_profile(path: &Path) -> Result<BTreeMap<String, SnapZone>, ConfigError> {
    use smithay::reexports::rustix::{
        fs::{open, Mode, OFlags},
        io::Errno,
    };

    // Open without following symlinks or waiting for a FIFO writer, then inspect the descriptor.
    let fd = match open(path, OFlags::RDONLY | OFlags::NOFOLLOW | OFlags::NONBLOCK | OFlags::CLOEXEC, Mode::empty()) {
        Ok(fd) => fd,
        Err(Errno::NOENT) => return Ok(BTreeMap::new()),
        Err(err) => return Err(ConfigError::Read(err.to_string())),
    };
    let file = File::from(fd);
    let metadata = file.metadata().map_err(|err| ConfigError::Read(err.to_string()))?;
    if !metadata.is_file() || metadata.len() > MAX_ZONE_PROFILE_BYTES as u64 {
        return Err(ConfigError::Read("zone profile is not a regular file or exceeds 8192 bytes".into()));
    }
    let mut text = String::new();
    file.take(MAX_ZONE_PROFILE_BYTES as u64 + 1).read_to_string(&mut text)
        .map_err(|err| ConfigError::Read(err.to_string()))?;
    parse_zone_profile(&text)
}

pub fn parse_zone_profile(text: &str) -> Result<BTreeMap<String, SnapZone>, ConfigError> {
    if text.len() > MAX_ZONE_PROFILE_BYTES {
        return Err(ConfigError::Toml("zone profile exceeds 8192 bytes".into()));
    }
    let profile: ZoneProfile = toml::from_str(text).map_err(|err| ConfigError::Toml(err.to_string()))?;
    if profile.version != 1 {
        return Err(ConfigError::Toml("unsupported zone profile version".into()));
    }
    parse_snap_zones(profile.snap_zones)
}

impl Config {
    /// Parent placement takes precedence whenever routing is enabled. An
    /// unmapped/unknown parent falls back to the current workspace, never to
    /// the child's app rule. With no rules, preserve the previous behaviour.
    pub fn initial_workspace(&self, app_id: &str, parent_workspace: Option<Option<u8>>, current: u8) -> u8 {
        if self.app_workspaces.is_empty() {
            return current;
        }
        match parent_workspace {
            Some(parent) => parent.unwrap_or(current),
            None => self.app_workspaces.get(app_id).copied().unwrap_or(current),
        }
    }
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
        "screenshot" => Action::Screenshot,
        "confirm-recording" => Action::ConfirmRecording,
        "quit" => Action::Quit,
        "release-pointer" => Action::ReleasePointer,
        "reload-config" => Action::ReloadConfig,
        "minimize" => Action::Minimize,
        "restore-minimized" => Action::RestoreMinimized,
        "toggle-maximize" => Action::ToggleMaximize,
        "toggle-fullscreen" => Action::ToggleFullscreen,
        "cycle-windows" => Action::CycleWindows { reverse: false },
        "cycle-windows-reverse" => Action::CycleWindows { reverse: true },
        "focus-left" => Action::FocusDirection(FocusDirection::Left),
        "focus-right" => Action::FocusDirection(FocusDirection::Right),
        "focus-up" => Action::FocusDirection(FocusDirection::Up),
        "focus-down" => Action::FocusDirection(FocusDirection::Down),
        "cycle-app-windows" => Action::AppWindow(AppWindowAction::Cycle { reverse: false }),
        "cycle-app-windows-reverse" => Action::AppWindow(AppWindowAction::Cycle { reverse: true }),
        "switch-other-app" => Action::AppWindow(AppWindowAction::SwitchOther),
        "minimize-app-peers" => Action::AppWindow(AppWindowAction::MinimizePeers),
        "restore-app-recent" => Action::AppWindow(AppWindowAction::RestoreRecent),
        "restore-app-all" => Action::AppWindow(AppWindowAction::RestoreAll),
        "toggle-desktop" => Action::ToggleDesktop,
        "workspace-previous" => Action::NavigateWorkspace { target: WorkspaceTarget::Previous, follow: false },
        "workspace-next" => Action::NavigateWorkspace { target: WorkspaceTarget::Next, follow: false },
        "workspace-last" => Action::NavigateWorkspace { target: WorkspaceTarget::Last, follow: false },
        "workspace-previous-occupied" => Action::NavigateWorkspace { target: WorkspaceTarget::PreviousOccupied, follow: false },
        "workspace-next-occupied" => Action::NavigateWorkspace { target: WorkspaceTarget::NextOccupied, follow: false },
        "workspace-next-empty" => Action::NavigateWorkspace { target: WorkspaceTarget::NextEmpty, follow: false },
        "move-follow-previous" => Action::NavigateWorkspace { target: WorkspaceTarget::Previous, follow: true },
        "move-follow-next" => Action::NavigateWorkspace { target: WorkspaceTarget::Next, follow: true },
        "toggle-focus-isolation" => Action::ToggleFocusIsolation,
        "toggle-overview" => Action::ToggleOverview,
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
        "snap-group-save-session" => Action::SnapGroupSaveSession,
        "snap-group-restore-session" => Action::SnapGroupRestoreSession,
        "snap-group-next" => Action::SnapGroup(SnapGroupAction::Next),
        "snap-group-minimize" => Action::SnapGroup(SnapGroupAction::Minimize),
        "snap-group-restore" => Action::SnapGroup(SnapGroupAction::Restore),
        "snap-group-dissolve" => Action::SnapGroup(SnapGroupAction::Dissolve),
        "snap-group-create" => Action::SnapGroup(SnapGroupAction::Create),
        "place-floating-top-left" => Action::PlaceFloating(FloatingAnchor::TopLeft),
        "place-floating-top" => Action::PlaceFloating(FloatingAnchor::Top),
        "place-floating-top-right" => Action::PlaceFloating(FloatingAnchor::TopRight),
        "place-floating-left" => Action::PlaceFloating(FloatingAnchor::Left),
        "place-floating-center" => Action::PlaceFloating(FloatingAnchor::Center),
        "nudge-floating-left" => Action::NudgeFloating { direction: Nudge::Left, fine: false },
        "nudge-floating-left-fine" => Action::NudgeFloating { direction: Nudge::Left, fine: true },
        "nudge-floating-down" => Action::NudgeFloating { direction: Nudge::Down, fine: false },
        "nudge-floating-down-fine" => Action::NudgeFloating { direction: Nudge::Down, fine: true },
        "nudge-floating-up" => Action::NudgeFloating { direction: Nudge::Up, fine: false },
        "nudge-floating-up-fine" => Action::NudgeFloating { direction: Nudge::Up, fine: true },
        "nudge-floating-right" => Action::NudgeFloating { direction: Nudge::Right, fine: false },
        "nudge-floating-right-fine" => Action::NudgeFloating { direction: Nudge::Right, fine: true },
        "size-floating-half" => Action::PresetFloating(SizePreset::Half),
        "size-floating-three-quarters" => Action::PresetFloating(SizePreset::ThreeQuarters),
        "size-floating-large" => Action::PresetFloating(SizePreset::Large),
        "size-floating-width" => Action::PresetFloating(SizePreset::Width),
        "size-floating-height" => Action::PresetFloating(SizePreset::Height),
        "arrange-grid" => Action::ArrangeWindows(BatchLayout::Grid),
        "arrange-columns" => Action::ArrangeWindows(BatchLayout::Columns),
        "arrange-rows" => Action::ArrangeWindows(BatchLayout::Rows),
        "arrange-main-left" => Action::ArrangeWindows(BatchLayout::MainLeft),
        "arrange-main-right" => Action::ArrangeWindows(BatchLayout::MainRight),
        "restore-arranged-windows" => Action::RestoreArrangedWindows,
        "place-floating-right" => Action::PlaceFloating(FloatingAnchor::Right),
        "place-floating-bottom-left" => Action::PlaceFloating(FloatingAnchor::BottomLeft),
        "place-floating-bottom" => Action::PlaceFloating(FloatingAnchor::Bottom),
        "place-floating-bottom-right" => Action::PlaceFloating(FloatingAnchor::BottomRight),
        "spawn" => {
            validate_command(&raw.command).map_err(error)?;
            Action::Spawn(raw.command.clone())
        },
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
            } else if let Some(number) = other
                .strip_prefix("snap-group-move-to-workspace-")
                .and_then(target)
            {
                Action::SnapGroup(SnapGroupAction::MoveToWorkspace(number))
            } else if let Some(number) = other.strip_prefix("workspace-").and_then(target) {
                Action::SwitchWorkspace(number)
            } else if let Some(number) = other.strip_prefix("move-to-workspace-").and_then(target) {
                Action::MoveToWorkspace(number)
            } else if let Some(number) = other.strip_prefix("move-follow-workspace-").and_then(target) {
                Action::NavigateWorkspace { target: WorkspaceTarget::Number(number), follow: true }
            } else {
                return Err(error(&format!("unknown action {other:?}")));
            }
        }
    };
    Ok(Binding { combo, action })
}

/// Parses `"Super+Shift+Return"` style key combinations.
pub fn parse_combo(text: &str) -> Result<KeyCombo, String> {
    if text.contains('\0') {
        return Err("key combination cannot contain NUL characters".into());
    }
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
    let table = [
        ("Super+Q", Action::CloseWindow),
        ("Print", Action::Screenshot),
        ("Super+Ctrl+Alt+R", Action::ConfirmRecording),
        ("Super+Shift+E", Action::Quit),
        ("Super+Escape", Action::ReleasePointer),
        ("Super+Shift+R", Action::ReloadConfig),
        ("Super+Return", Action::Spawn(vec!["kitty".into()])),
        ("Super+M", Action::Minimize),
        ("Super+Shift+M", Action::RestoreMinimized),
        ("Super+Up", Action::ToggleMaximize),
        ("Super+F", Action::ToggleFullscreen),
        ("Alt+Tab", Action::CycleWindows { reverse: false }),
        ("Alt+Shift+Tab", Action::CycleWindows { reverse: true }),
        ("Super+Alt+H", Action::FocusDirection(FocusDirection::Left)),
        ("Super+Alt+J", Action::FocusDirection(FocusDirection::Down)),
        ("Super+Alt+K", Action::FocusDirection(FocusDirection::Up)),
        ("Super+Alt+L", Action::FocusDirection(FocusDirection::Right)),
        ("Alt+grave", Action::AppWindow(AppWindowAction::Cycle { reverse: false })),
        ("Alt+Shift+grave", Action::AppWindow(AppWindowAction::Cycle { reverse: true })),
        ("Super+Alt+Tab", Action::AppWindow(AppWindowAction::SwitchOther)),
        ("Super+Alt+Shift+M", Action::AppWindow(AppWindowAction::MinimizePeers)),
        ("Super+Alt+U", Action::AppWindow(AppWindowAction::RestoreRecent)),
        ("Super+Alt+Shift+U", Action::AppWindow(AppWindowAction::RestoreAll)),
        ("Super+D", Action::ToggleDesktop),
        ("Super+Page_Up", Action::NavigateWorkspace { target: WorkspaceTarget::Previous, follow: false }),
        ("Super+Page_Down", Action::NavigateWorkspace { target: WorkspaceTarget::Next, follow: false }),
        ("Super+grave", Action::NavigateWorkspace { target: WorkspaceTarget::Last, follow: false }),
        ("Super+Alt+Page_Up", Action::NavigateWorkspace { target: WorkspaceTarget::PreviousOccupied, follow: false }),
        ("Super+Alt+Page_Down", Action::NavigateWorkspace { target: WorkspaceTarget::NextOccupied, follow: false }),
        ("Super+Alt+N", Action::NavigateWorkspace { target: WorkspaceTarget::NextEmpty, follow: false }),
        ("Super+Shift+Page_Up", Action::NavigateWorkspace { target: WorkspaceTarget::Previous, follow: true }),
        ("Super+Shift+Page_Down", Action::NavigateWorkspace { target: WorkspaceTarget::Next, follow: true }),
        ("Super+Alt+M", Action::ToggleFocusIsolation),
        ("Super+Tab", Action::ToggleOverview),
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
        ("Super+Alt+G", Action::SnapGroup(SnapGroupAction::Next)),
        ("Super+Alt+R", Action::SnapGroup(SnapGroupAction::Restore)),
        ("Super+Alt+Shift+G", Action::SnapGroup(SnapGroupAction::Dissolve)),
        ("Super+Alt+Shift+J", Action::SnapGroup(SnapGroupAction::Create)),
        ("Super+Ctrl+C", Action::PlaceFloating(FloatingAnchor::Center)),
        ("Super+Shift+H", Action::NudgeFloating { direction: Nudge::Left, fine: false }),
        ("Super+Ctrl+Shift+H", Action::NudgeFloating { direction: Nudge::Left, fine: true }),
        ("Super+Shift+J", Action::NudgeFloating { direction: Nudge::Down, fine: false }),
        ("Super+Ctrl+Shift+J", Action::NudgeFloating { direction: Nudge::Down, fine: true }),
        ("Super+Shift+K", Action::NudgeFloating { direction: Nudge::Up, fine: false }),
        ("Super+Ctrl+Shift+K", Action::NudgeFloating { direction: Nudge::Up, fine: true }),
        ("Super+Shift+L", Action::NudgeFloating { direction: Nudge::Right, fine: false }),
        ("Super+Ctrl+Shift+L", Action::NudgeFloating { direction: Nudge::Right, fine: true }),
        ("Super+Ctrl+1", Action::PresetFloating(SizePreset::Half)),
        ("Super+Ctrl+2", Action::PresetFloating(SizePreset::ThreeQuarters)),
        ("Super+Ctrl+3", Action::PresetFloating(SizePreset::Large)),
        ("Super+Ctrl+W", Action::PresetFloating(SizePreset::Width)),
        ("Super+Ctrl+H", Action::PresetFloating(SizePreset::Height)),
        ("Super+Alt+F5", Action::ArrangeWindows(BatchLayout::Grid)),
        ("Super+Alt+F6", Action::ArrangeWindows(BatchLayout::Columns)),
        ("Super+Alt+F7", Action::ArrangeWindows(BatchLayout::Rows)),
        ("Super+Alt+F8", Action::ArrangeWindows(BatchLayout::MainLeft)),
        ("Super+Alt+F9", Action::ArrangeWindows(BatchLayout::MainRight)),
        ("Super+Alt+F10", Action::RestoreArrangedWindows),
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
            (
                format!("Super+Alt+Shift+{number}"),
                Action::SnapGroup(SnapGroupAction::MoveToWorkspace(number)),
            ),
            (format!("Super+Ctrl+Shift+{number}"), Action::NavigateWorkspace { target: WorkspaceTarget::Number(number), follow: true }),
        ] {
            if let Ok(combo) = parse_combo(&keys) {
                bindings.push(Binding { combo, action });
            }
        }
    }
    bindings
}

#[cfg(test)]
#[path = "config_reload_tests.rs"]
mod reload_tests;

#[cfg(test)]
mod tests {
    use super::*;

    fn action_for(config: &Config, keys: &str) -> Option<Action> {
        let combo = parse_combo(keys).ok()?;
        find_binding(&config.bindings, combo.modifiers, &[combo.keysym]).map(|b| b.action.clone())
    }

    #[test]
    fn editor_profile_parser_checks_version_geometry_and_exact_coordinate_count() {
        let text = "version = 1\n[snap_zones]\nmain = [0, 0, 7000, 10000]\n";
        assert_eq!(parse_zone_profile(text).unwrap().get("main").copied(), SnapZone::new([0, 0, 7000, 10000]));
        for bad in ["version = 2\n[snap_zones]", "version = 1\n[snap_zones]\nbad = [0,0,0,1]",
                    "version = 1\n[snap_zones]\nbad = [0,0,7000]",
                    "version = 1\n[snap_zones]\nbad = [0,0,7000,10000,0]",
                    "version = 1\nextra = true\n[snap_zones]"] {
            assert!(parse_zone_profile(bad).is_err(), "accepted {bad:?}");
        }
        assert!(parse_zone_profile("version = 1\n[snap_zones]\n").unwrap().is_empty());
    }

    #[test]
    fn manual_group_actions_can_be_remapped() {
        let custom = parse(
            r#"default_bindings = false
[[binding]]
keys = "Alt+F1"
action = "snap-group-create"
[[binding]]
keys = "Alt+F2"
action = "snap-group-move-to-workspace-3""#,
        );
        let custom = custom.expect("manual group action names must parse");
        assert_eq!(
            action_for(&custom, "Alt+F1"),
            Some(Action::SnapGroup(SnapGroupAction::Create))
        );
        assert_eq!(
            action_for(&custom, "Alt+F2"),
            Some(Action::SnapGroup(SnapGroupAction::MoveToWorkspace(3)))
        );
        for suffix in ["0", "10", "01", "-1", "x"] {
            assert!(parse(&format!(
                "[[binding]]\nkeys = \"Alt+F2\"\naction = \"snap-group-move-to-workspace-{suffix}\""
            ))
            .is_err());
        }
    }

    #[test]
    fn manual_group_defaults_keep_directional_focus_and_single_window_moves() {
        let defaults = Config::default();
        assert_eq!(
            action_for(&defaults, "Super+Alt+J"),
            Some(Action::FocusDirection(FocusDirection::Down))
        );
        assert_eq!(
            action_for(&defaults, "Super+Alt+Shift+J"),
            Some(Action::SnapGroup(SnapGroupAction::Create))
        );
        for number in 1..=WORKSPACE_COUNT {
            assert_eq!(
                action_for(&defaults, &format!("Super+Alt+Shift+{number}")),
                Some(Action::SnapGroup(SnapGroupAction::MoveToWorkspace(number)))
            );
            assert_eq!(
                action_for(&defaults, &format!("Super+Shift+{number}")),
                Some(Action::MoveToWorkspace(number))
            );
        }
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
    fn profile_bindings_are_validated_before_later_overrides() {
        for action in ["save", "restore", "launch"] {
            let bindings = format!(r#"
                default_bindings = false
                [[binding]]
                keys = "Super+F1"
                action = "snap-group-{action}-profile-dev"
                [[binding]]
                keys = "Win+F1"
                action = "close"
            "#);
            assert!(matches!(parse(&bindings), Err(ConfigError::Binding { .. })));

            let declared = parse(&format!("snap_group_profiles = [\"dev\"]\n{bindings}")).unwrap();
            assert_eq!(declared.bindings.len(), 1);
            assert_eq!(action_for(&declared, "Super+F1"), Some(Action::CloseWindow));
        }
    }

    #[test]
    fn group_control_requires_explicit_boolean_opt_in() {
        assert!(!Config::default().snap_group_control);
        assert!(!parse("snap_group_session = true").unwrap().snap_group_control);
        assert!(parse("snap_group_control = true").unwrap().snap_group_control);
        assert!(parse("snap_group_control = \"true\"").is_err());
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
        assert_eq!(action_for(&defaults,"Super+Alt+Shift+J"),Some(Action::SnapGroup(SnapGroupAction::Create)));
        assert_eq!(action_for(&defaults,"Super+Alt+Shift+9"),Some(Action::SnapGroup(SnapGroupAction::MoveToWorkspace(9))));
        assert_eq!(action_for(&defaults,"Super+Shift+9"),Some(Action::MoveToWorkspace(9)));
        for suffix in ["0","10","01","-1","x"] {
            assert!(parse(&format!("[[binding]]\nkeys = \"Alt+F1\"\naction = \"snap-group-move-to-workspace-{suffix}\"")).is_err());
        }
    }

    #[test]
    fn snap_group_actions_are_remappable_and_keep_focus_isolation() {
        let defaults = Config::default();
        assert_eq!(
            action_for(&defaults, "Super+Alt+M"),
            Some(Action::ToggleFocusIsolation)
        );
        assert!(!defaults
            .bindings
            .iter()
            .any(|binding| binding.action == Action::SnapGroup(SnapGroupAction::Minimize)));

        for (keys, group_action) in [
            ("Super+Alt+G", SnapGroupAction::Next),
            ("Super+Alt+R", SnapGroupAction::Restore),
            ("Super+Alt+Shift+G", SnapGroupAction::Dissolve),
        ] {
            assert_eq!(
                action_for(&defaults, keys),
                Some(Action::SnapGroup(group_action))
            );
        }
        for (name, group_action) in [
            ("snap-group-next", SnapGroupAction::Next),
            ("snap-group-minimize", SnapGroupAction::Minimize),
            ("snap-group-restore", SnapGroupAction::Restore),
            ("snap-group-dissolve", SnapGroupAction::Dissolve),
        ] {
            let config = parse(&format!(
                "default_bindings = false\n[[binding]]\nkeys = \"Alt+F1\"\naction = \"{name}\""
            ))
            .unwrap();
            assert_eq!(
                action_for(&config, "Alt+F1"),
                Some(Action::SnapGroup(group_action))
            );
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
    fn smart_placement_defaults_on_and_can_be_disabled() {
        assert!(Config::default().smart_placement);
        assert!(parse("").unwrap().smart_placement);
        assert!(parse("smart_placement = true").unwrap().smart_placement);
        assert!(!parse("smart_placement = false").unwrap().smart_placement);
        assert!(parse("smart_placement = 'false'").is_err());
    }

    #[test]
    fn app_workspace_rules_are_opt_in_exact_and_parent_aware() {
        let default = Config::default();
        assert_eq!(default.initial_workspace("blender", Some(Some(3)), 1), 1);
        let config = parse(r#"
            [app_workspaces]
            "blender" = 3
            "org.example.Editor" = 2
            "#).unwrap();
        assert_eq!(config.initial_workspace("blender", None, 1), 3);
        assert_eq!(config.initial_workspace("org.example.Editor", None, 1), 2);
        assert_eq!(config.initial_workspace("Blender", None, 1), 1);
        assert_eq!(config.initial_workspace("", None, 4), 4);
        assert_eq!(config.initial_workspace("other", None, 4), 4);
        assert_eq!(config.initial_workspace("blender", Some(Some(6)), 1), 6);
        assert_eq!(config.initial_workspace("blender", Some(None), 1), 1);
        assert_eq!(config.initial_workspace("other", Some(Some(6)), 1), 6);
        assert!(!config.workspace_window_control);
    }

    #[test]
    fn app_workspace_rules_reject_invalid_entries_and_duplicates() {
        for text in [
            "[app_workspaces]\nblender = 0",
            "[app_workspaces]\nblender = 10",
            "[app_workspaces]\nblender = -1",
            "[app_workspaces]\nblender = \"3\"",
            "[app_workspaces]\nblender = 3.0",
            "[app_workspaces]\n\"\" = 3",
            "[app_workspaces]\n\" blender\" = 3",
            "[app_workspaces]\n\"bad\\nname\" = 3",
            "[app_workspaces]\nblender = 3\nblender = 4",
        ] {
            assert!(parse(text).is_err(), "accepted {text:?}");
        }
        assert!(parse(&format!("[app_workspaces]\n\"{}\" = 1", "a".repeat(257))).is_err());
        let oversized = (0..129).map(|i| format!("app{i} = 1\n")).collect::<String>();
        assert!(parse(&format!("[app_workspaces]\n{oversized}")).is_err());
    }

    #[test]
    fn named_custom_zones_are_opt_in_and_keep_existing_bindings() {
        let config = parse(r#"
            [app_workspaces]
            "org.example.Editor" = 3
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
        assert_eq!(config.initial_workspace("org.example.Editor", None, 1), 3);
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
    fn native_recording_approval_binding_is_configurable() {
        assert_eq!(action_for(&Config::default(), "Super+Ctrl+Alt+R"), Some(Action::ConfirmRecording));
        let custom = parse("default_bindings = false\n[[binding]]\nkeys = \"Ctrl+Alt+R\"\naction = \"confirm-recording\"").unwrap();
        assert_eq!(action_for(&custom, "Ctrl+Alt+R"), Some(Action::ConfirmRecording));
        assert_eq!(action_for(&custom, "Super+Ctrl+Alt+R"), None);
    }

    #[test]
    fn native_screenshot_binding_is_configurable() {
        assert_eq!(action_for(&Config::default(), "Print"), Some(Action::Screenshot));
        let custom = parse("default_bindings = false\n[[binding]]\nkeys = \"Ctrl+Alt+S\"\naction = \"screenshot\"").unwrap();
        assert_eq!(action_for(&custom, "Ctrl+Alt+S"), Some(Action::Screenshot));
        assert_eq!(action_for(&custom, "Print"), None);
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
    fn magnetic_distance_is_bounded_and_opt_in() {
        assert_eq!(Config::default().window_magnet_distance, 0);
        assert_eq!(parse("window_magnet_distance = 12").unwrap().window_magnet_distance, 12);
        assert_eq!(parse("window_magnet_distance = 32").unwrap().window_magnet_distance, 32);
        for invalid in ["-1", "33", "256", "true", "1.5"] {
            assert!(parse(&format!("window_magnet_distance = {invalid}")).is_err());
        }
    }

    #[test]
    fn app_window_bindings_can_be_reassigned_or_disabled() {
        for (key, name, action) in [
            ("Alt+grave", "cycle-app-windows", Action::AppWindow(AppWindowAction::Cycle { reverse: false })),
            ("Alt+Shift+grave", "cycle-app-windows-reverse", Action::AppWindow(AppWindowAction::Cycle { reverse: true })),
            ("Super+Alt+Tab", "switch-other-app", Action::AppWindow(AppWindowAction::SwitchOther)),
            ("Super+Alt+Shift+M", "minimize-app-peers", Action::AppWindow(AppWindowAction::MinimizePeers)),
            ("Super+Alt+U", "restore-app-recent", Action::AppWindow(AppWindowAction::RestoreRecent)),
            ("Super+Alt+Shift+U", "restore-app-all", Action::AppWindow(AppWindowAction::RestoreAll)),
        ] {
            assert_eq!(action_for(&Config::default(), key), Some(action.clone()));
            let custom = parse(&format!("default_bindings = false\n[[binding]]\nkeys = \"Alt+F1\"\naction = \"{name}\"")).unwrap();
            assert_eq!(action_for(&custom, "Alt+F1"), Some(action));
            assert_eq!(action_for(&custom, key), None);
        }
    }

    #[test]
    fn focus_isolation_binding_is_customizable() {
        assert_eq!(action_for(&Config::default(), "Super+Alt+M"), Some(Action::ToggleFocusIsolation));
        let custom = parse("default_bindings = false\n[[binding]]\nkeys = \"Ctrl+Alt+M\"\naction = \"toggle-focus-isolation\"").unwrap();
        assert_eq!(action_for(&custom, "Ctrl+Alt+M"), Some(Action::ToggleFocusIsolation));
        assert_eq!(action_for(&custom, "Super+Alt+M"), None);
        let overridden = parse("[[binding]]\nkeys = \"Super+Alt+M\"\naction = \"close\"").unwrap();
        assert_eq!(action_for(&overridden, "Super+Alt+M"), Some(Action::CloseWindow));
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
    fn floating_anchors_are_configurable_without_changing_snap_bindings() {
        let config = Config::default();
        assert_eq!(
            action_for(&config, "Super+Ctrl+C"),
            Some(Action::PlaceFloating(FloatingAnchor::Center))
        );
        assert_eq!(action_for(&config, "Super+Left"), Some(Action::Snap(SnapSide::Left)));
        for (name, anchor) in [
            ("place-floating-top-left", FloatingAnchor::TopLeft),
            ("place-floating-top", FloatingAnchor::Top),
            ("place-floating-top-right", FloatingAnchor::TopRight),
            ("place-floating-left", FloatingAnchor::Left),
            ("place-floating-center", FloatingAnchor::Center),
            ("place-floating-right", FloatingAnchor::Right),
            ("place-floating-bottom-left", FloatingAnchor::BottomLeft),
            ("place-floating-bottom", FloatingAnchor::Bottom),
            ("place-floating-bottom-right", FloatingAnchor::BottomRight),
        ] {
            let text = format!("default_bindings = false\n[[binding]]\nkeys = \"Alt+F1\"\naction = \"{name}\"\n");
            let custom = parse(&text).unwrap();
            assert_eq!(action_for(&custom, "Alt+F1"), Some(Action::PlaceFloating(anchor)));
            assert_eq!(action_for(&custom, "Super+Ctrl+C"), None);
        }
        let overridden = parse("[[binding]]\nkeys = \"Super+Ctrl+C\"\naction = \"close\"").unwrap();
        assert_eq!(action_for(&overridden, "Super+Ctrl+C"), Some(Action::CloseWindow));
        assert!(parse("[[binding]]\nkeys = \"Alt+F1\"\naction = \"place-floating-unknown\"").is_err());
    }

    #[test]
    fn directional_focus_bindings_can_be_remapped_or_disabled() {
        for (key, action, direction) in [
            ("Super+Alt+H", "focus-left", FocusDirection::Left),
            ("Super+Alt+J", "focus-down", FocusDirection::Down),
            ("Super+Alt+K", "focus-up", FocusDirection::Up),
            ("Super+Alt+L", "focus-right", FocusDirection::Right),
        ] {
            assert_eq!(action_for(&Config::default(), key), Some(Action::FocusDirection(direction)));
            let text = format!("default_bindings = false\n[[binding]]\nkeys = \"Alt+F1\"\naction = \"{action}\"\n");
            let custom = parse(&text).unwrap();
            assert_eq!(action_for(&custom, "Alt+F1"), Some(Action::FocusDirection(direction)));
            assert_eq!(action_for(&custom, key), None);
        }
        let overridden = parse("[[binding]]\nkeys = \"Super+Alt+H\"\naction = \"close\"").unwrap();
        assert_eq!(action_for(&overridden, "Super+Alt+H"), Some(Action::CloseWindow));
        assert!(parse("[[binding]]\nkeys = \"Alt+F1\"\naction = \"focus-diagonal\"").is_err());
    }

    #[test]
    fn keyboard_geometry_bindings_are_configurable_and_nonconflicting() {
        for (key, name, action) in [
            ("Super+Shift+H", "nudge-floating-left", Action::NudgeFloating { direction: Nudge::Left, fine: false }),
            ("Super+Ctrl+Shift+H", "nudge-floating-left-fine", Action::NudgeFloating { direction: Nudge::Left, fine: true }),
            ("Super+Shift+J", "nudge-floating-down", Action::NudgeFloating { direction: Nudge::Down, fine: false }),
            ("Super+Ctrl+Shift+J", "nudge-floating-down-fine", Action::NudgeFloating { direction: Nudge::Down, fine: true }),
            ("Super+Shift+K", "nudge-floating-up", Action::NudgeFloating { direction: Nudge::Up, fine: false }),
            ("Super+Ctrl+Shift+K", "nudge-floating-up-fine", Action::NudgeFloating { direction: Nudge::Up, fine: true }),
            ("Super+Shift+L", "nudge-floating-right", Action::NudgeFloating { direction: Nudge::Right, fine: false }),
            ("Super+Ctrl+Shift+L", "nudge-floating-right-fine", Action::NudgeFloating { direction: Nudge::Right, fine: true }),
            ("Super+Ctrl+1", "size-floating-half", Action::PresetFloating(SizePreset::Half)),
            ("Super+Ctrl+2", "size-floating-three-quarters", Action::PresetFloating(SizePreset::ThreeQuarters)),
            ("Super+Ctrl+3", "size-floating-large", Action::PresetFloating(SizePreset::Large)),
            ("Super+Ctrl+W", "size-floating-width", Action::PresetFloating(SizePreset::Width)),
            ("Super+Ctrl+H", "size-floating-height", Action::PresetFloating(SizePreset::Height)),
        ] {
            assert_eq!(action_for(&Config::default(), key), Some(action.clone()));
            let custom = parse(&format!("default_bindings = false\n[[binding]]\nkeys = \"Alt+F1\"\naction = \"{name}\"")).unwrap();
            assert_eq!(action_for(&custom, "Alt+F1"), Some(action));
            assert_eq!(action_for(&custom, key), None);
        }
    }

    #[test]
    fn batch_arrangement_bindings_can_be_reassigned_and_disabled() {
        for (key, name, action) in [
            ("Super+Alt+F5", "arrange-grid", Action::ArrangeWindows(BatchLayout::Grid)),
            ("Super+Alt+F6", "arrange-columns", Action::ArrangeWindows(BatchLayout::Columns)),
            ("Super+Alt+F7", "arrange-rows", Action::ArrangeWindows(BatchLayout::Rows)),
            ("Super+Alt+F8", "arrange-main-left", Action::ArrangeWindows(BatchLayout::MainLeft)),
            ("Super+Alt+F9", "arrange-main-right", Action::ArrangeWindows(BatchLayout::MainRight)),
            ("Super+Alt+F10", "restore-arranged-windows", Action::RestoreArrangedWindows),
        ] {
            assert_eq!(action_for(&Config::default(), key), Some(action.clone()));
            let custom = parse(&format!("default_bindings = false\n[[binding]]\nkeys = \"Alt+F1\"\naction = \"{name}\"")).unwrap();
            assert_eq!(action_for(&custom, "Alt+F1"), Some(action));
            assert_eq!(action_for(&custom, key), None);
        }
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
    fn workspace_navigation_bindings_are_configurable_and_distinct() {
        for (key, name, action) in [
            ("Super+Page_Up", "workspace-previous", Action::NavigateWorkspace { target: WorkspaceTarget::Previous, follow: false }),
            ("Super+Page_Down", "workspace-next", Action::NavigateWorkspace { target: WorkspaceTarget::Next, follow: false }),
            ("Super+grave", "workspace-last", Action::NavigateWorkspace { target: WorkspaceTarget::Last, follow: false }),
            ("Super+Alt+Page_Up", "workspace-previous-occupied", Action::NavigateWorkspace { target: WorkspaceTarget::PreviousOccupied, follow: false }),
            ("Super+Alt+Page_Down", "workspace-next-occupied", Action::NavigateWorkspace { target: WorkspaceTarget::NextOccupied, follow: false }),
            ("Super+Alt+N", "workspace-next-empty", Action::NavigateWorkspace { target: WorkspaceTarget::NextEmpty, follow: false }),
            ("Super+Shift+Page_Up", "move-follow-previous", Action::NavigateWorkspace { target: WorkspaceTarget::Previous, follow: true }),
            ("Super+Shift+Page_Down", "move-follow-next", Action::NavigateWorkspace { target: WorkspaceTarget::Next, follow: true }),
        ] {
            assert_eq!(action_for(&Config::default(), key), Some(action.clone()));
            let custom = parse(&format!("default_bindings = false\n[[binding]]\nkeys = \"Alt+F1\"\naction = \"{name}\"")).unwrap();
            assert_eq!(action_for(&custom, "Alt+F1"), Some(action));
            assert_eq!(action_for(&custom, key), None);
        }
        for number in 1..=WORKSPACE_COUNT {
            let action = Action::NavigateWorkspace { target: WorkspaceTarget::Number(number), follow: true };
            assert_eq!(action_for(&Config::default(), &format!("Super+Ctrl+Shift+{number}")), Some(action.clone()));
            let custom = parse(&format!("[[binding]]\nkeys = \"Alt+F1\"\naction = \"move-follow-workspace-{number}\"")).unwrap();
            assert_eq!(action_for(&custom, "Alt+F1"), Some(action));
        }
        for invalid in ["0", "10", "01", "-1"] {
            assert!(parse(&format!("[[binding]]\nkeys = \"Alt+F1\"\naction = \"move-follow-workspace-{invalid}\"")).is_err());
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
    fn overview_animation_can_be_disabled() {
        assert!(Config::default().overview_animations);
        assert!(parse("").unwrap().overview_animations);
        assert!(!parse("overview_animations = false").unwrap().overview_animations);
        assert!(parse("overview_animations = 123").is_err());
    }

    #[test]
    fn overview_binding_is_configurable() {
        assert_eq!(action_for(&Config::default(), "Super+Tab"), Some(Action::ToggleOverview));
        let custom = parse("default_bindings = false\n[[binding]]\nkeys = \"Alt+F1\"\naction = \"toggle-overview\"").unwrap();
        assert_eq!(action_for(&custom, "Alt+F1"), Some(Action::ToggleOverview));
        assert_eq!(action_for(&custom, "Super+Tab"), None);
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
    fn merge_preserves_last_declaration_order_and_modifier_aliases() {
        let config = parse(r#"
            default_bindings = false
            [[binding]]
            keys = "Super+Q"
            action = "close"
            [[binding]]
            keys = "Alt+Tab"
            action = "cycle-windows"
            [[binding]]
            keys = "Win+q"
            action = "quit"
            [[binding]]
            keys = "Super+Shift+Q"
            action = "minimize"
        "#).unwrap();
        assert_eq!(config.bindings.iter().map(|b| b.action.clone()).collect::<Vec<_>>(),
            vec![Action::CycleWindows { reverse: false }, Action::Quit, Action::Minimize]);
    }

    #[test]
    fn indexed_merge_matches_reference_at_scale() {
        let mut input = default_bindings();
        for i in 0..MAX_USER_BINDINGS {
            let keysym = Keysym::from_char(char::from_u32(0x4e00 + (i % 768) as u32).unwrap());
            input.push(Binding {
                combo: KeyCombo { modifiers: Modifiers::default(), keysym },
                action: if i % 2 == 0 { Action::Quit } else { Action::CloseWindow },
            });
        }
        let mut reference: Vec<Binding> = Vec::new();
        for binding in input.iter().cloned() {
            reference.retain(|existing| existing.combo != binding.combo);
            reference.push(binding);
        }
        assert_eq!(merge_bindings(input), reference);
    }

    #[test]
    fn parser_bounds_direct_input_and_declaration_counts() {
        assert!(parse(&" ".repeat(MAX_CONFIG_BYTES as usize + 1)).is_err());
        let row = "[[binding]]\nkeys = \"Super+Q\"\naction = \"close\"\n";
        assert!(parse(&row.repeat(MAX_USER_BINDINGS)).is_ok());
        assert!(parse(&row.repeat(MAX_USER_BINDINGS + 1)).is_err());
        let commands = |n| format!("autostart = [{}]", vec!["[\"true\"]"; n].join(","));
        assert!(parse(&commands(MAX_AUTOSTART_COMMANDS)).is_ok());
        assert!(parse(&commands(MAX_AUTOSTART_COMMANDS + 1)).is_err());
    }

    #[test]
    fn invalid_commands_fail_at_parse_time_without_reinterpreting_arguments() {
        for command in [r#"[""]"#, r#"["true", "\u0000"]"#, r#"["\u0000"]"#] {
            let binding = format!("[[binding]]\nkeys = \"Super+T\"\naction = \"spawn\"\ncommand = {command}");
            assert!(matches!(parse(&binding), Err(ConfigError::Binding { .. })));
            assert!(parse(&format!("autostart = [{command}]")).is_err());
        }
        let valid = parse(r#"autostart = [["not-installed-yet", "", "a b", "$HOME"], []]"#).unwrap();
        assert_eq!(valid.autostart, vec![vec!["not-installed-yet", "", "a b", "$HOME"]]);
        // An invalid declaration must still fail when a later one would replace it.
        assert!(parse(r#"
            [[binding]]
            keys = "Super+T"
            action = "spawn"
            command = [""]
            [[binding]]
            keys = "Super+T"
            action = "close"
        "#).is_err());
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
