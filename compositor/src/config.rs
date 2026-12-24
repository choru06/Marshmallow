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

use crate::wm::{
    animation::{DEFAULT_VIEWPORT_ANIMATION_MS, MAX_VIEWPORT_ANIMATION_MS, DEFAULT_WINDOW_ANIMATION_MS, MAX_WINDOW_ANIMATION_MS, DEFAULT_WORKSPACE_ANIMATION_MS, MAX_WORKSPACE_ANIMATION_MS},
    batch_layout::BatchLayout,
    focus::FocusDirection,
    geometry::{FloatingAnchor, SnapSide, SnapZone, GridCell, ThirdSpan, TileMode, DEFAULT_VIEWPORT_COLUMNS, MAX_VIEWPORT_COLUMNS, ViewportWidth, ViewportWidthChange},
    keyboard_geometry::{Nudge, SizePreset},
    stack::{WorkspaceTarget, WORKSPACE_COUNT},
};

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
    /// Ask for confirmation; missing or unresponsive UI must leave the session running.
    ConfirmQuit,
    /// Immediate emergency exit, independent of the shell.
    Quit,
    ReleasePointer,
    SwitchVt(u8),
    SwitchKeyboardLayout,
    ReloadConfig,
    Spawn(Vec<String>),
    Minimize,
    RestoreMinimized,
    ToggleMaximize,
    ToggleFullscreen,
    CycleWindows { reverse: bool },
    FocusDirection(FocusDirection),
    AppWindow(AppWindowAction),
    SwapTile(FocusDirection),
    FocusTile { next: bool },
    FocusOutput { next: bool },
    MoveToOutput { next: bool },
    ToggleDesktop,
    ToggleFocusIsolation,
    ToggleOverview,
    /// Accessibility screen magnifier: step in, step out, back to 100%.
    ZoomIn,
    ZoomOut,
    ZoomReset,
    /// Runtime reduced-motion override for the compositor's own animations; never saved.
    ReducedMotion(crate::wm::reduced_motion::Request),
    /// Start or stop the configured screen reader (`[accessibility]`).
    ToggleScreenReader,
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
    ToggleFloating,
    /// Sticky always-on-top pin for the focused window.
    TogglePin,
    MoveToScratchpad,
    ToggleScratchpad,
    PlaceFloating(FloatingAnchor),
    NudgeFloating { direction: Nudge, fine: bool },
    PresetFloating(SizePreset),
    ArrangeWindows(BatchLayout),
    RestoreArrangedWindows,
    SwitchWorkspace(u8),
    MoveToWorkspace(u8),
    NavigateWorkspace { target: WorkspaceTarget, follow: bool },
    AdjacentWorkspace { next: bool, move_window: bool },
    LastWorkspace,
    TileVisible(TileMode),
    RestoreSnapped,
    ToggleAutoLayout,
    ToggleViewport,
    ToggleStrip,
    FocusPage { next: bool },
    CycleViewportColumns,
    AdjustViewportWidth(ViewportWidthChange),
    SetViewportWidth(ViewportWidth),
}

impl Action {
    /// The public TOML action identifier, never the spawn argv.
    pub(crate) fn name(&self) -> String {
        let name = match self {
            Action::Screenshot => "screenshot",
            Action::ConfirmRecording => "confirm-recording",
            Action::ReleasePointer => "release-pointer",
            Action::SwitchVt(_) => "internal-switch-vt",
            Action::SwitchKeyboardLayout => "switch-keyboard-layout",
            Action::ReloadConfig => "reload-config",
            Action::AppWindow(AppWindowAction::Cycle { reverse: false }) => "cycle-app-windows",
            Action::AppWindow(AppWindowAction::Cycle { reverse: true }) => "cycle-app-windows-reverse",
            Action::AppWindow(AppWindowAction::SwitchOther) => "switch-other-app",
            Action::AppWindow(AppWindowAction::MinimizePeers) => "minimize-app-peers",
            Action::AppWindow(AppWindowAction::RestoreRecent) => "restore-app-recent",
            Action::AppWindow(AppWindowAction::RestoreAll) => "restore-app-all",
            Action::ToggleFocusIsolation => "toggle-focus-isolation",
            Action::ToggleOverview => "toggle-overview",
            Action::ZoomIn => "zoom-in",
            Action::ZoomOut => "zoom-out",
            Action::ZoomReset => "zoom-reset",
            Action::ReducedMotion(request) => request.action_name(),
            Action::ToggleScreenReader => "toggle-screen-reader",
            Action::OverviewStep { .. } | Action::OverviewConfirm | Action::OverviewWorkspace(_)
                | Action::OverviewMove(_) | Action::OverviewDirection(_) | Action::OverviewCancel
                | Action::OverviewSearch | Action::OverviewManage(_) | Action::OverviewSearchEdit(_) => "internal-overview",
            Action::SnapAssistNext => "snap-assist-next",
            Action::SnapAssistAccept => "snap-assist-accept",
            Action::SnapAssistCancel => "snap-assist-cancel",
            Action::SnapGroup(SnapGroupAction::Next) => "snap-group-next",
            Action::SnapGroup(SnapGroupAction::Minimize) => "snap-group-minimize",
            Action::SnapGroup(SnapGroupAction::Restore) => "snap-group-restore",
            Action::SnapGroup(SnapGroupAction::Dissolve) => "snap-group-dissolve",
            Action::SnapGroup(SnapGroupAction::Create) => "snap-group-create",
            Action::SnapGroup(SnapGroupAction::MoveToWorkspace(number)) => return format!("snap-group-move-to-workspace-{number}"),
            Action::SnapGroupSaveSession => "snap-group-save-session",
            Action::SnapGroupRestoreSession => "snap-group-restore-session",
            Action::SnapGroupSaveProfile(name) => return format!("snap-group-save-profile-{name}"),
            Action::SnapGroupRestoreProfile(name) => return format!("snap-group-restore-profile-{name}"),
            Action::SnapGroupLaunchProfile(name) => return format!("snap-group-launch-profile-{name}"),
            Action::Snap(SnapSide::Zone(_)) => "internal-zone",
            Action::PlaceFloating(anchor) => match anchor {
                FloatingAnchor::TopLeft => "place-floating-top-left", FloatingAnchor::Top => "place-floating-top",
                FloatingAnchor::TopRight => "place-floating-top-right", FloatingAnchor::Left => "place-floating-left",
                FloatingAnchor::Center => "place-floating-center", FloatingAnchor::Right => "place-floating-right",
                FloatingAnchor::BottomLeft => "place-floating-bottom-left", FloatingAnchor::Bottom => "place-floating-bottom",
                FloatingAnchor::BottomRight => "place-floating-bottom-right",
            },
            Action::NudgeFloating { direction, fine } => {
                let direction = match direction { Nudge::Left => "left", Nudge::Right => "right", Nudge::Up => "up", Nudge::Down => "down" };
                return format!("nudge-floating-{direction}{}", if *fine { "-fine" } else { "" });
            }
            Action::PresetFloating(preset) => match preset {
                SizePreset::Half => "size-floating-half", SizePreset::ThreeQuarters => "size-floating-three-quarters",
                SizePreset::Large => "size-floating-large", SizePreset::Width => "size-floating-width", SizePreset::Height => "size-floating-height",
            },
            Action::ArrangeWindows(layout) => match layout {
                BatchLayout::Grid => "arrange-grid", BatchLayout::Columns => "arrange-columns", BatchLayout::Rows => "arrange-rows",
                BatchLayout::MainLeft => "arrange-main-left", BatchLayout::MainRight => "arrange-main-right",
            },
            Action::RestoreArrangedWindows => "restore-arranged-windows",
            Action::NavigateWorkspace { target, follow } => {
                let target = match target {
                    WorkspaceTarget::Number(number) => return format!("move-follow-workspace-{number}"),
                    WorkspaceTarget::Previous => "previous", WorkspaceTarget::Next => "next",
                    WorkspaceTarget::Last => "last", WorkspaceTarget::PreviousOccupied => "previous-occupied",
                    WorkspaceTarget::NextOccupied => "next-occupied", WorkspaceTarget::NextEmpty => "next-empty",
                };
                return format!("{}{target}", if *follow { "move-follow-" } else { "workspace-" });
            }
            Action::SetViewportWidth(ViewportWidth::Narrow) => "viewport-width-narrow",
            Action::SetViewportWidth(ViewportWidth::Normal) => "viewport-width-normal",
            Action::SetViewportWidth(ViewportWidth::Wide) => "viewport-width-wide",
            Action::CloseWindow => "close",
            Action::ConfirmQuit => "confirm-quit",
            Action::Quit => "quit",
            Action::Minimize => "minimize",
            Action::RestoreMinimized => "restore-minimized",
            Action::ToggleMaximize => "toggle-maximize",
            Action::ToggleFullscreen => "toggle-fullscreen",
            Action::CycleWindows { reverse: false } => "cycle-windows",
            Action::CycleWindows { reverse: true } => "cycle-windows-reverse",
            Action::FocusDirection(FocusDirection::Left) => "focus-left",
            Action::FocusDirection(FocusDirection::Right) => "focus-right",
            Action::FocusDirection(FocusDirection::Up) => "focus-up",
            Action::FocusDirection(FocusDirection::Down) => "focus-down",
            Action::SwapTile(FocusDirection::Left) => "swap-tile-left",
            Action::SwapTile(FocusDirection::Right) => "swap-tile-right",
            Action::SwapTile(FocusDirection::Up) => "swap-tile-up",
            Action::SwapTile(FocusDirection::Down) => "swap-tile-down",
            Action::FocusTile { next: false } => "focus-tile-previous",
            Action::FocusTile { next: true } => "focus-tile-next",
            Action::FocusOutput { next: false } => "focus-output-previous",
            Action::FocusOutput { next: true } => "focus-output-next",
            Action::MoveToOutput { next: false } => "move-to-output-previous",
            Action::MoveToOutput { next: true } => "move-to-output-next",
            Action::ToggleDesktop => "toggle-desktop",
            Action::Snap(SnapSide::Left) => "snap-left",
            Action::Snap(SnapSide::Right) => "snap-right",
            Action::Snap(SnapSide::Top) => "snap-top",
            Action::Snap(SnapSide::Bottom) => "snap-bottom",
            Action::Snap(SnapSide::TopLeft) => "snap-top-left",
            Action::Snap(SnapSide::TopRight) => "snap-top-right",
            Action::Snap(SnapSide::BottomLeft) => "snap-bottom-left",
            Action::Snap(SnapSide::BottomRight) => "snap-bottom-right",
            Action::Snap(SnapSide::Columns(ThirdSpan::First)) => "snap-column-first",
            Action::Snap(SnapSide::Columns(ThirdSpan::Middle)) => "snap-column-middle",
            Action::Snap(SnapSide::Columns(ThirdSpan::Last)) => "snap-column-last",
            Action::Snap(SnapSide::Columns(ThirdSpan::FirstTwo)) => "snap-column-first-two",
            Action::Snap(SnapSide::Columns(ThirdSpan::LastTwo)) => "snap-column-last-two",
            Action::Snap(SnapSide::Rows(ThirdSpan::First)) => "snap-row-first",
            Action::Snap(SnapSide::Rows(ThirdSpan::Middle)) => "snap-row-middle",
            Action::Snap(SnapSide::Rows(ThirdSpan::Last)) => "snap-row-last",
            Action::Snap(SnapSide::Rows(ThirdSpan::FirstTwo)) => "snap-row-first-two",
            Action::Snap(SnapSide::Rows(ThirdSpan::LastTwo)) => "snap-row-last-two",
            Action::AdjacentWorkspace { next: false, move_window: false } => "workspace-adjacent-previous",
            Action::AdjacentWorkspace { next: true, move_window: false } => "workspace-adjacent-next",
            Action::AdjacentWorkspace { next: false, move_window: true } => "move-to-workspace-previous",
            Action::AdjacentWorkspace { next: true, move_window: true } => "move-to-workspace-next",
            Action::LastWorkspace => "workspace-last-visited",
            Action::TileVisible(TileMode::Balanced) => "tile-visible",
            Action::TileVisible(TileMode::MainStack) => "tile-main-stack",
            Action::RestoreSnapped => "restore-snapped",
            Action::ToggleAutoLayout => "toggle-auto-layout",
            Action::ToggleViewport => "toggle-viewport",
            Action::ToggleStrip => "toggle-strip",
            Action::FocusPage { next: false } => "focus-page-previous",
            Action::FocusPage { next: true } => "focus-page-next",
            Action::CycleViewportColumns => "cycle-viewport-columns",
            Action::AdjustViewportWidth(ViewportWidthChange::Grow) => "viewport-width-grow",
            Action::AdjustViewportWidth(ViewportWidthChange::Shrink) => "viewport-width-shrink",
            Action::AdjustViewportWidth(ViewportWidthChange::Reset) => "viewport-width-reset",
            Action::Snap(SnapSide::Viewport(_)) => "internal-viewport",
            Action::Snap(SnapSide::Fill) => "snap-fill",
            Action::Snap(SnapSide::Grid(cell)) => return cell.action_name(),
            Action::RestoreFloating => "restore-floating",
            Action::ToggleFloating => "toggle-floating",
            Action::TogglePin => "toggle-pin",
            Action::MoveToScratchpad => "move-to-scratchpad",
            Action::ToggleScratchpad => "toggle-scratchpad",
            Action::Spawn(_) => "spawn",
            Action::SwitchWorkspace(number) => return format!("workspace-{number}"),
            Action::MoveToWorkspace(number) => return format!("move-to-workspace-{number}"),
        };
        name.to_owned()
    }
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
    pub allow_when_locked: bool,
}

/// The xkb option `[keyboard] right_alt_hangul` stands for.
pub const RIGHT_ALT_HANGUL: &str = "korean:ralt_hangul";

/// xkb keymap settings; empty strings mean the libxkbcommon defaults.
#[derive(Debug, Clone, Default, PartialEq, Eq, Deserialize)]
#[serde(default, deny_unknown_fields)]
pub struct KeyboardConfig {
    pub rules: String,
    pub model: String,
    pub layout: String,
    pub variant: String,
    pub options: Option<String>,
    /// Makes Right Alt the Hangul key by adding [`RIGHT_ALT_HANGUL`] to the
    /// xkb options, for keyboards whose 한/영 key is a Right Alt.
    pub right_alt_hangul: bool,
    pub repeat_delay: Option<i32>,
    pub repeat_rate: Option<i32>,
}

impl KeyboardConfig {
    /// Repeat-only changes do not need to rebuild the keymap or reset its locks.
    pub fn same_keymap(&self, other: &Self) -> bool {
        self.rules == other.rules && self.model == other.model
            && self.layout == other.layout && self.variant == other.variant
            && self.options == other.options
            && self.right_alt_hangul == other.right_alt_hangul
    }

    /// `options` as xkb gets them: the user's own, with [`RIGHT_ALT_HANGUL`]
    /// added once at the end while `right_alt_hangul` is set.
    pub fn xkb_options(&self) -> Option<String> {
        if !self.right_alt_hangul {
            return self.options.clone();
        }
        match self.options.as_deref() {
            Some(options) if options.split(',').any(|option| option.trim() == RIGHT_ALT_HANGUL) => Some(options.to_owned()),
            Some(options) if !options.trim().is_empty() => Some(format!("{options},{RIGHT_ALT_HANGUL}")),
            _ => Some(RIGHT_ALT_HANGUL.to_owned()),
        }
    }

    pub fn xkb_config(&self) -> smithay::input::keyboard::XkbConfig<'_> {
        smithay::input::keyboard::XkbConfig {
            rules: &self.rules,
            model: &self.model,
            layout: &self.layout,
            variant: &self.variant,
            options: self.xkb_options(),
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
    /// Explicit startup opt-in per numbered workspace.
    pub auto_layout_workspaces: [bool; WORKSPACE_COUNT as usize],
    pub viewport_workspaces: [bool; WORKSPACE_COUNT as usize],
    pub strip_workspaces: [bool; WORKSPACE_COUNT as usize],
    pub viewport_columns: u8,
    pub viewport_animation_ms: u16,
    pub window_animation_ms: u16,
    /// Directional workspace-switch glide; clamped to `0..=MAX_WORKSPACE_ANIMATION_MS`, 0 is instant.
    pub workspace_animation_ms: u64,
    pub viewport_swipe: bool,
    /// Three/four-finger touchpad swipes switch workspaces and toggle Overview.
    pub touchpad_gestures: bool,
    pub viewport_boundary_resize: bool,
    pub strip_pointer_reorder: bool,
    /// Commands started once the compositor socket is ready (argv form).
    pub autostart: Vec<Vec<String>>,
    /// Per-device libinput preferences applied on native sessions.
    pub input: crate::input_config::InputDeviceConfig,
    /// Per-device output mapping for touchscreens, pens and absolute pointers.
    pub input_devices: Vec<crate::input_mapping::InputDeviceRule>,
    /// Primary output transform (rotation / flip).
    pub output_transform: smithay::utils::Transform,
    /// Opt-in xwayland-satellite supervision settings.
    pub xwayland: crate::xwayland::XWaylandConfig,
    /// Active/inactive focus border appearance settings.
    pub appearance: crate::focus_ring::AppearanceConfig,
    /// Per-window matching rules evaluated on window creation/map.
    pub window_rules: Vec<crate::window_rules::WindowRule>,
    /// Per-output persistent configuration (scale, transform, position, mode).
    pub outputs: Vec<crate::output_config::OutputConfig>,
    /// Optional command spawned when Super_L/Super_R is tapped alone.
    pub super_tap_command: Option<Vec<String>>,
    /// Cursor theme and logical size propagated to clients and software cursors.
    pub cursor: crate::cursor_config::CursorConfig,
    /// When true, hovering over a window moves keyboard focus to it without raising.
    pub focus_follows_mouse: bool,
    /// Pushing the pointer into the top-left corner toggles the overview.
    pub hot_corner_overview: bool,
    /// Screen reader command and keyboard-monitor trust policy.
    pub accessibility: crate::a11y_keyboard::AccessibilityConfig,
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
            auto_layout_workspaces: [false; WORKSPACE_COUNT as usize],
            viewport_workspaces: [false; WORKSPACE_COUNT as usize],
            strip_workspaces: [false; WORKSPACE_COUNT as usize],
            viewport_columns: DEFAULT_VIEWPORT_COLUMNS,
            viewport_animation_ms: DEFAULT_VIEWPORT_ANIMATION_MS,
            window_animation_ms: DEFAULT_WINDOW_ANIMATION_MS,
            workspace_animation_ms: DEFAULT_WORKSPACE_ANIMATION_MS,
            viewport_swipe: true,
            touchpad_gestures: true,
            viewport_boundary_resize: true,
            strip_pointer_reorder: true,
            autostart: Vec::new(),
            input: crate::input_config::InputDeviceConfig::default(),
            input_devices: Vec::new(),
            output_transform: smithay::utils::Transform::Normal,
            xwayland: crate::xwayland::XWaylandConfig::default(),
            appearance: crate::focus_ring::AppearanceConfig::default(),
            window_rules: Vec::new(),
            outputs: Vec::new(),
            super_tap_command: None,
            cursor: crate::cursor_config::CursorConfig::default(),
            focus_follows_mouse: false,
            hot_corner_overview: true,
            accessibility: crate::a11y_keyboard::AccessibilityConfig::default(),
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
    auto_layout_workspaces: Vec<u8>,
    #[serde(default)]
    viewport_workspaces: Vec<u8>,
    #[serde(default)]
    strip_workspaces: Vec<u8>,
    #[serde(default = "default_viewport_columns")]
    viewport_columns: u8,
    #[serde(default = "default_viewport_animation_ms")]
    viewport_animation_ms: u16,
    #[serde(default = "default_window_animation_ms")]
    window_animation_ms: u16,
    #[serde(default = "default_workspace_animation_ms")]
    workspace_animation_ms: u64,
    #[serde(default = "default_true")]
    viewport_swipe: bool,
    #[serde(default = "default_true")]
    touchpad_gestures: bool,
    #[serde(default = "default_true")]
    viewport_boundary_resize: bool,
    #[serde(default = "default_true")]
    strip_pointer_reorder: bool,
    #[serde(default)]
    binding: Vec<RawBinding>,
    #[serde(default)]
    snap_zones: BTreeMap<String, Vec<u16>>,
    #[serde(default)]
    autostart: Vec<Vec<String>>,
    #[serde(default)]
    input: RawInputConfig,
    #[serde(default)]
    input_device: Vec<crate::input_mapping::RawInputDeviceRule>,
    #[serde(default)]
    output_transform: Option<String>,
    #[serde(default)]
    xwayland: RawXWaylandConfig,
    #[serde(default)]
    appearance: crate::focus_ring::RawAppearanceConfig,
    #[serde(default)]
    window_rule: Vec<crate::window_rules::RawWindowRule>,
    #[serde(default)]
    output: Vec<crate::output_config::RawOutputConfig>,
    #[serde(default)]
    super_tap_command: Option<Vec<String>>,
    #[serde(default)]
    cursor: crate::cursor_config::RawCursorConfig,
    #[serde(default)]
    focus_follows_mouse: bool,
    #[serde(default = "default_true")]
    hot_corner_overview: bool,
    #[serde(default)]
    accessibility: RawAccessibilityConfig,
}

#[derive(Debug, Default, Deserialize)]
#[serde(deny_unknown_fields)]
struct RawAccessibilityConfig {
    keyboard_monitor: Option<String>,
    allowed_bus_names: Option<Vec<String>>,
    screen_reader: Option<Vec<String>>,
    #[serde(default)]
    screen_reader_autostart: bool,
    #[serde(default)]
    sticky_keys: bool,
    #[serde(default)]
    bounce_keys_ms: u32,
    #[serde(default)]
    slow_keys_ms: u32,
    #[serde(default)]
    mouse_keys: bool,
}

#[derive(Debug, Default, Deserialize)]
#[serde(deny_unknown_fields)]
struct RawInputConfig {
    natural_scroll: Option<bool>,
    tap_to_click: Option<bool>,
    tap_and_drag: Option<bool>,
    disable_while_typing: Option<bool>,
    left_handed: Option<bool>,
    accel_speed: Option<f64>,
    accel_profile: Option<String>,
    scroll_method: Option<String>,
    click_method: Option<String>,
    middle_emulation: Option<bool>,
    tap_button_map: Option<String>,
}

#[derive(Debug, Default, Deserialize)]
#[serde(deny_unknown_fields)]
struct RawXWaylandConfig {
    #[serde(default)]
    enabled: bool,
    binary: Option<String>,
    display: Option<u32>,
    max_restarts: Option<u32>,
}

#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
struct RawBinding {
    keys: String,
    action: String,
    #[serde(default)]
    command: Vec<String>,
    #[serde(default)]
    allow_when_locked: bool,
}

fn default_viewport_columns() -> u8 { DEFAULT_VIEWPORT_COLUMNS }
fn default_viewport_animation_ms() -> u16 { DEFAULT_VIEWPORT_ANIMATION_MS }
fn default_window_animation_ms() -> u16 { DEFAULT_WINDOW_ANIMATION_MS }
fn default_workspace_animation_ms() -> u64 { DEFAULT_WORKSPACE_ANIMATION_MS }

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
        if entry.action == UNBIND_ACTION {
            return parse_unbind(entry).map(Declaration::Unbind);
        }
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
        Ok(Declaration::Bind(binding))
    }).collect::<Result<Vec<_>, ConfigError>>()?;
    let bindings = merge_bindings(defaults.into_iter().map(Declaration::from).chain(user));
    let autostart: Vec<_> = raw.autostart.into_iter().filter(|argv| !argv.is_empty()).collect();
    if autostart.len() > MAX_AUTOSTART_COMMANDS {
        return Err(ConfigError::Toml(format!("at most {MAX_AUTOSTART_COMMANDS} autostart commands are supported")));
    }
    for (index, argv) in autostart.iter().enumerate() {
        validate_command(argv).map_err(|reason| ConfigError::Toml(
            format!("invalid autostart command {}: {reason}", index + 1)
        ))?;
    }
    let mut auto_layout_workspaces = [false; WORKSPACE_COUNT as usize];
    for number in raw.auto_layout_workspaces {
        if !(1..=WORKSPACE_COUNT).contains(&number) {
            return Err(ConfigError::Toml(format!("auto_layout_workspaces: invalid workspace {number}")));
        }
        let enabled = &mut auto_layout_workspaces[usize::from(number - 1)];
        if *enabled {
            return Err(ConfigError::Toml(format!("auto_layout_workspaces: duplicate workspace {number}")));
        }
        *enabled = true;
    }
    let mut viewport_workspaces = [false; WORKSPACE_COUNT as usize];
    for number in raw.viewport_workspaces {
        if !(1..=WORKSPACE_COUNT).contains(&number) {
            return Err(ConfigError::Toml(format!("viewport_workspaces: invalid workspace {number}")));
        }
        let index = usize::from(number - 1);
        if viewport_workspaces[index] || auto_layout_workspaces[index] {
            return Err(ConfigError::Toml(format!("viewport_workspaces: duplicate or conflicting workspace {number}")));
        }
        viewport_workspaces[index] = true;
    }
    let mut strip_workspaces = [false; WORKSPACE_COUNT as usize];
    for number in raw.strip_workspaces {
        if !(1..=WORKSPACE_COUNT).contains(&number) {
            return Err(ConfigError::Toml(format!("strip_workspaces: invalid workspace {number}")));
        }
        let index = usize::from(number - 1);
        if strip_workspaces[index] || viewport_workspaces[index] || auto_layout_workspaces[index] {
            return Err(ConfigError::Toml(format!("strip_workspaces: duplicate or conflicting workspace {number}")));
        }
        strip_workspaces[index] = true;
    }
    if !(1..=MAX_VIEWPORT_COLUMNS).contains(&raw.viewport_columns) {
        return Err(ConfigError::Toml(format!("viewport_columns must be 1..={MAX_VIEWPORT_COLUMNS}")));
    }
    if raw.viewport_animation_ms > MAX_VIEWPORT_ANIMATION_MS {
        return Err(ConfigError::Toml(format!("viewport_animation_ms must be 0..={MAX_VIEWPORT_ANIMATION_MS}")));
    }
    if raw.window_animation_ms > MAX_WINDOW_ANIMATION_MS {
        return Err(ConfigError::Toml(format!("window_animation_ms must be 0..={MAX_WINDOW_ANIMATION_MS}")));
    }
    let accel_profile = match raw.input.accel_profile {
        Some(value) => Some(crate::input_config::AccelProfile::parse(&value).map_err(ConfigError::Toml)?),
        None => None,
    };
    let scroll_method = match raw.input.scroll_method {
        Some(value) => {
            Some(crate::input_config::ScrollMethod::parse(&value).map_err(ConfigError::Toml)?)
        }
        None => None,
    };
    let click_method = match raw.input.click_method {
        Some(value) => {
            Some(crate::input_config::ClickMethod::parse(&value).map_err(ConfigError::Toml)?)
        }
        None => None,
    };
    let tap_button_map = match raw.input.tap_button_map {
        Some(value) => {
            Some(crate::input_config::TapButtonMap::parse(&value).map_err(ConfigError::Toml)?)
        }
        None => None,
    };
    let input = crate::input_config::InputDeviceConfig {
        natural_scroll: raw.input.natural_scroll,
        tap_to_click: raw.input.tap_to_click,
        tap_and_drag: raw.input.tap_and_drag,
        disable_while_typing: raw.input.disable_while_typing,
        left_handed: raw.input.left_handed,
        accel_speed: raw.input.accel_speed,
        accel_profile,
        scroll_method,
        click_method,
        middle_emulation: raw.input.middle_emulation,
        tap_button_map,
    };
    input.validate().map_err(ConfigError::Toml)?;
    let input_devices = crate::input_mapping::parse_input_device_rules(raw.input_device).map_err(ConfigError::Toml)?;
    let output_transform = match raw.output_transform {
        Some(value) => crate::input_config::parse_output_transform(&value).map_err(ConfigError::Toml)?,
        None => smithay::utils::Transform::Normal,
    };
    let default_xw = crate::xwayland::XWaylandConfig::default();
    let xwayland = crate::xwayland::XWaylandConfig {
        enabled: raw.xwayland.enabled,
        binary: raw.xwayland.binary.unwrap_or(default_xw.binary),
        display: raw.xwayland.display,
        max_restarts: raw.xwayland.max_restarts.unwrap_or(default_xw.max_restarts),
    };
    xwayland.validate().map_err(ConfigError::Toml)?;
    let appearance = crate::focus_ring::parse_appearance(raw.appearance).map_err(ConfigError::Toml)?;
    let cursor = crate::cursor_config::parse_cursor(raw.cursor).map_err(ConfigError::Toml)?;
    let window_rules = crate::window_rules::parse_window_rules(raw.window_rule).map_err(ConfigError::Toml)?;
    let outputs = crate::output_config::parse_output_configs(raw.output).map_err(ConfigError::Toml)?;
    if let Some(ref argv) = raw.super_tap_command {
        validate_command(argv).map_err(|reason| ConfigError::Toml(format!("super_tap_command: {reason}")))?;
    }
    let accessibility = parse_accessibility(raw.accessibility)?;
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
        auto_layout_workspaces,
        viewport_workspaces,
        strip_workspaces,
        viewport_columns: raw.viewport_columns,
        viewport_animation_ms: raw.viewport_animation_ms,
        window_animation_ms: raw.window_animation_ms,
        workspace_animation_ms: raw.workspace_animation_ms.min(MAX_WORKSPACE_ANIMATION_MS),
        viewport_swipe: raw.viewport_swipe,
        touchpad_gestures: raw.touchpad_gestures,
        viewport_boundary_resize: raw.viewport_boundary_resize,
        strip_pointer_reorder: raw.strip_pointer_reorder,
        autostart,
        input,
        input_devices,
        output_transform,
        xwayland,
        appearance,
        window_rules,
        outputs,
        super_tap_command: raw.super_tap_command,
        cursor,
        focus_follows_mouse: raw.focus_follows_mouse,
        hot_corner_overview: raw.hot_corner_overview,
        accessibility,
    })
}

fn parse_accessibility(raw: RawAccessibilityConfig) -> Result<crate::a11y_keyboard::AccessibilityConfig, ConfigError> {
    let defaults = crate::a11y_keyboard::AccessibilityConfig::default();
    let keyboard_monitor = crate::a11y_keyboard::parse_trust(raw.keyboard_monitor.as_deref(), raw.allowed_bus_names)
        .map_err(ConfigError::Toml)?;
    let screen_reader = raw.screen_reader.unwrap_or(defaults.screen_reader);
    validate_command(&screen_reader)
        .map_err(|reason| ConfigError::Toml(format!("accessibility.screen_reader: {reason}")))?;
    if raw.bounce_keys_ms > crate::a11y_keys::MAX_BOUNCE_MS {
        return Err(ConfigError::Toml(format!(
            "accessibility.bounce_keys_ms must be 0..={} milliseconds", crate::a11y_keys::MAX_BOUNCE_MS)));
    }
    if raw.slow_keys_ms > crate::a11y_slow_keys::MAX_SLOW_MS {
        return Err(ConfigError::Toml(format!(
            "accessibility.slow_keys_ms must be 0..={} milliseconds", crate::a11y_slow_keys::MAX_SLOW_MS)));
    }
    Ok(crate::a11y_keyboard::AccessibilityConfig {
        keyboard_monitor,
        screen_reader,
        screen_reader_autostart: raw.screen_reader_autostart,
        keys: crate::a11y_keys::Settings { sticky: raw.sticky_keys, bounce_ms: raw.bounce_keys_ms },
        slow_keys_ms: raw.slow_keys_ms,
        mouse_keys: raw.mouse_keys,
    })
}

/// The `action` of a `[[binding]]` that binds nothing. It is not an action the
/// compositor can run, so `parse_action_name` (and with it IPC) never accepts it.
const UNBIND_ACTION: &str = "none";

/// One declaration of a key: a binding, or `action = "none"`, which only takes
/// the key away from whatever was declared for it before, built-in or not.
enum Declaration {
    Bind(Binding),
    Unbind(KeyCombo),
}

impl Declaration {
    fn combo(&self) -> &KeyCombo {
        match self {
            Declaration::Bind(binding) => &binding.combo,
            Declaration::Unbind(combo) => combo,
        }
    }
}

impl From<Binding> for Declaration {
    fn from(binding: Binding) -> Self {
        Declaration::Bind(binding)
    }
}

// Use the canonical modifier/keysym identity, not the user's spelling.
// Last declaration wins and moves to the end, exactly as retain+push did.
// O(n log n) merge instead of scanning the growing vector for every binding.
// A key whose last declaration unbinds it is left out: nothing matches it, so
// it reaches applications and no report or IPC reply lists it.
fn merge_bindings<D: Into<Declaration>>(declarations: impl IntoIterator<Item = D>) -> Vec<Binding> {
    let mut latest = BTreeMap::new();
    for (index, declaration) in declarations.into_iter().enumerate() {
        let declaration = declaration.into();
        let combo = declaration.combo();
        let m = combo.modifiers;
        let key = (m.logo, m.ctrl, m.alt, m.shift, combo.keysym.raw());
        latest.insert(key, (index, declaration));
    }
    let mut ordered: Vec<_> = latest.into_values().collect();
    ordered.sort_unstable_by_key(|(index, _)| *index);
    ordered.into_iter().filter_map(|(_, declaration)| match declaration {
        Declaration::Bind(binding) => Some(binding),
        Declaration::Unbind(_) => None,
    }).collect()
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

/// Parses a single named compositor action (excluding `spawn`), for IPC and bindings.
pub fn parse_action_name(name: &str, zones: &BTreeMap<String, SnapZone>) -> Result<Action, String> {
    let action = match name {
        "close" => Action::CloseWindow,
        "screenshot" => Action::Screenshot,
        "confirm-recording" => Action::ConfirmRecording,
        "confirm-quit" => Action::ConfirmQuit,
        "quit" => Action::Quit,
        "release-pointer" => Action::ReleasePointer,
        "switch-keyboard-layout" => Action::SwitchKeyboardLayout,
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
        "swap-tile-left" => Action::SwapTile(FocusDirection::Left),
        "swap-tile-right" => Action::SwapTile(FocusDirection::Right),
        "swap-tile-up" => Action::SwapTile(FocusDirection::Up),
        "swap-tile-down" => Action::SwapTile(FocusDirection::Down),
        "focus-tile-previous" => Action::FocusTile { next: false },
        "focus-tile-next" => Action::FocusTile { next: true },
        "focus-output-previous" => Action::FocusOutput { next: false },
        "focus-output-next" => Action::FocusOutput { next: true },
        "move-to-output-previous" => Action::MoveToOutput { next: false },
        "move-to-output-next" => Action::MoveToOutput { next: true },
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
        "zoom-in" => Action::ZoomIn,
        "zoom-out" => Action::ZoomOut,
        "zoom-reset" => Action::ZoomReset,
        "reduced-motion-on" => Action::ReducedMotion(crate::wm::reduced_motion::Request::On),
        "reduced-motion-off" => Action::ReducedMotion(crate::wm::reduced_motion::Request::Off),
        "toggle-reduced-motion" => Action::ReducedMotion(crate::wm::reduced_motion::Request::Toggle),
        "toggle-screen-reader" => Action::ToggleScreenReader,
        "snap-left" => Action::Snap(SnapSide::Left),
        "snap-right" => Action::Snap(SnapSide::Right),
        "snap-top" => Action::Snap(SnapSide::Top),
        "snap-bottom" => Action::Snap(SnapSide::Bottom),
        "snap-top-left" => Action::Snap(SnapSide::TopLeft),
        "snap-top-right" => Action::Snap(SnapSide::TopRight),
        "snap-bottom-left" => Action::Snap(SnapSide::BottomLeft),
        "snap-bottom-right" => Action::Snap(SnapSide::BottomRight),
        "snap-column-first" => Action::Snap(SnapSide::Columns(ThirdSpan::First)),
        "snap-column-middle" => Action::Snap(SnapSide::Columns(ThirdSpan::Middle)),
        "snap-column-last" => Action::Snap(SnapSide::Columns(ThirdSpan::Last)),
        "snap-column-first-two" => Action::Snap(SnapSide::Columns(ThirdSpan::FirstTwo)),
        "snap-column-last-two" => Action::Snap(SnapSide::Columns(ThirdSpan::LastTwo)),
        "snap-row-first" => Action::Snap(SnapSide::Rows(ThirdSpan::First)),
        "snap-row-middle" => Action::Snap(SnapSide::Rows(ThirdSpan::Middle)),
        "snap-row-last" => Action::Snap(SnapSide::Rows(ThirdSpan::Last)),
        "snap-row-first-two" => Action::Snap(SnapSide::Rows(ThirdSpan::FirstTwo)),
        "snap-row-last-two" => Action::Snap(SnapSide::Rows(ThirdSpan::LastTwo)),
        "workspace-adjacent-previous" => Action::AdjacentWorkspace { next: false, move_window: false },
        "workspace-adjacent-next" => Action::AdjacentWorkspace { next: true, move_window: false },
        "workspace-last-visited" => Action::LastWorkspace,
        "viewport-width-narrow" => Action::SetViewportWidth(ViewportWidth::Narrow),
        "viewport-width-normal" => Action::SetViewportWidth(ViewportWidth::Normal),
        "viewport-width-wide" => Action::SetViewportWidth(ViewportWidth::Wide),
        "move-to-workspace-previous" => Action::AdjacentWorkspace { next: false, move_window: true },
        "move-to-workspace-next" => Action::AdjacentWorkspace { next: true, move_window: true },
        "tile-visible" => Action::TileVisible(TileMode::Balanced),
        "tile-main-stack" => Action::TileVisible(TileMode::MainStack),
        "restore-snapped" => Action::RestoreSnapped,
        "toggle-auto-layout" => Action::ToggleAutoLayout,
        "toggle-viewport" => Action::ToggleViewport,
        "toggle-strip" => Action::ToggleStrip,
        "focus-page-previous" => Action::FocusPage { next: false },
        "focus-page-next" => Action::FocusPage { next: true },
        "cycle-viewport-columns" => Action::CycleViewportColumns,
        "viewport-width-grow" => Action::AdjustViewportWidth(ViewportWidthChange::Grow),
        "viewport-width-shrink" => Action::AdjustViewportWidth(ViewportWidthChange::Shrink),
        "viewport-width-reset" => Action::AdjustViewportWidth(ViewportWidthChange::Reset),
        "snap-fill" => Action::Snap(SnapSide::Fill),
        "restore-floating" => Action::RestoreFloating,
        "toggle-floating" => Action::ToggleFloating,
        "toggle-pin" => Action::TogglePin,
        "move-to-scratchpad" => Action::MoveToScratchpad,
        "toggle-scratchpad" => Action::ToggleScratchpad,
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
                    .ok_or_else(|| format!("unknown snap zone {name:?}"))?;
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
            } else if let Some(cell) = GridCell::parse(other) {
                Action::Snap(SnapSide::Grid(cell))
            } else {
                return Err(format!("unknown or invalid action {other:?}"));
            }
        }
    };
    Ok(action)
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
    let action = if raw.action == "spawn" {
        validate_command(&raw.command).map_err(error)?;
        Action::Spawn(raw.command.clone())
    } else {
        parse_action_name(&raw.action, zones).map_err(|reason| error(&reason))?
    };
    Ok(Binding { combo, action, allow_when_locked: raw.allow_when_locked })
}

/// The key of a `[[binding]]` whose action is `none`. Whether it would have
/// run while locked means nothing for a key that runs nothing, so
/// `allow_when_locked` is read and ignored.
fn parse_unbind(raw: &RawBinding) -> Result<KeyCombo, ConfigError> {
    let error = |reason: &str| ConfigError::Binding {
        keys: raw.keys.clone(),
        reason: reason.to_owned(),
    };
    let combo = parse_combo(&raw.keys).map_err(|reason| error(&reason))?;
    if !raw.command.is_empty() {
        return Err(error("only spawn takes a command"));
    }
    Ok(combo)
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

/// Stable, tab-separated diagnostic output from the same parsed binding list
/// the compositor uses. Do not include commands, autostart or other config data.
pub fn binding_report(config: &Config) -> String {
    let mut report = String::from("keys\taction\n");
    for binding in &config.bindings {
        let mut parts = Vec::new();
        let modifiers = binding.combo.modifiers;
        for (enabled, name) in [(modifiers.logo, "Super"), (modifiers.ctrl, "Ctrl"),
                                (modifiers.alt, "Alt"), (modifiers.shift, "Shift")] {
            if enabled { parts.push(name.to_owned()); }
        }
        let mut key = xkb::keysym_get_name(binding.combo.keysym);
        if key.len() == 1 { key.make_ascii_uppercase(); }
        parts.push(key);
        report.push_str(&parts.join("+"));
        report.push('\t');
        let name = match &binding.action {
            Action::Snap(SnapSide::Zone(zone)) => config.snap_zones.iter()
                .find(|(_, value)| *value == zone)
                .map(|(name, _)| format!("snap-zone-{name}"))
                .unwrap_or_else(|| binding.action.name()),
            _ => binding.action.name(),
        };
        report.push_str(&name);
        report.push('\n');
    }
    report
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
        ("Super+Shift+E", Action::ConfirmQuit),
        ("Super+Ctrl+Alt+Escape", Action::Quit),
        ("Super+Escape", Action::ReleasePointer),
        ("Super+space", Action::SwitchKeyboardLayout),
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
        ("Super+Ctrl+Alt+Shift+H", Action::SwapTile(FocusDirection::Left)),
        ("Super+Ctrl+Alt+Shift+J", Action::SwapTile(FocusDirection::Down)),
        ("Super+Ctrl+Alt+Shift+K", Action::SwapTile(FocusDirection::Up)),
        ("Super+Ctrl+Alt+Shift+L", Action::SwapTile(FocusDirection::Right)),
        ("Super+Ctrl+bracketleft", Action::FocusTile { next: false }),
        ("Super+Ctrl+bracketright", Action::FocusTile { next: true }),
        ("Super+Alt+bracketleft", Action::FocusOutput { next: false }),
        ("Super+Alt+bracketright", Action::FocusOutput { next: true }),
        ("Super+Alt+Shift+bracketleft", Action::MoveToOutput { next: false }),
        ("Super+Alt+Shift+bracketright", Action::MoveToOutput { next: true }),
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
        ("Super+Alt+equal", Action::ZoomIn),
        ("Super+Alt+minus", Action::ZoomOut),
        ("Super+Alt+0", Action::ZoomReset),
        ("Super+Alt+S", Action::ToggleScreenReader),
        ("Super+Left", Action::Snap(SnapSide::Left)),
        ("Super+Right", Action::Snap(SnapSide::Right)),
        ("Super+Alt+Up", Action::Snap(SnapSide::Top)),
        ("Super+Alt+Down", Action::Snap(SnapSide::Bottom)),
        ("Super+Shift+Left", Action::Snap(SnapSide::TopLeft)),
        ("Super+Shift+Right", Action::Snap(SnapSide::TopRight)),
        ("Super+Ctrl+Left", Action::Snap(SnapSide::BottomLeft)),
        ("Super+Ctrl+Right", Action::Snap(SnapSide::BottomRight)),
        ("Super+Alt+1", Action::Snap(SnapSide::Columns(ThirdSpan::First))),
        ("Super+Alt+2", Action::Snap(SnapSide::Columns(ThirdSpan::Middle))),
        ("Super+Alt+3", Action::Snap(SnapSide::Columns(ThirdSpan::Last))),
        ("Super+Alt+4", Action::Snap(SnapSide::Columns(ThirdSpan::FirstTwo))),
        ("Super+Alt+5", Action::Snap(SnapSide::Columns(ThirdSpan::LastTwo))),
        ("Super+Ctrl+Alt+1", Action::Snap(SnapSide::Rows(ThirdSpan::First))),
        ("Super+Ctrl+Alt+2", Action::Snap(SnapSide::Rows(ThirdSpan::Middle))),
        ("Super+Ctrl+Alt+3", Action::Snap(SnapSide::Rows(ThirdSpan::Last))),
        ("Super+Ctrl+Alt+4", Action::Snap(SnapSide::Rows(ThirdSpan::FirstTwo))),
        ("Super+Ctrl+Alt+5", Action::Snap(SnapSide::Rows(ThirdSpan::LastTwo))),
        ("Super+Alt+Shift+Page_Up", Action::AdjacentWorkspace { next: false, move_window: true }),
        ("Super+Alt+Shift+Page_Down", Action::AdjacentWorkspace { next: true, move_window: true }),
        ("Super+Alt+T", Action::TileVisible(TileMode::Balanced)),
        ("Super+Ctrl+T", Action::TileVisible(TileMode::MainStack)),
        ("Super+Ctrl+Alt+Shift+R", Action::RestoreSnapped),
        ("Super+Shift+T", Action::ToggleAutoLayout),
        ("Super+Shift+V", Action::ToggleViewport),
        ("Super+Shift+B", Action::ToggleStrip),
        ("Super+Ctrl+Page_Up", Action::FocusPage { next: false }),
        ("Super+Ctrl+Page_Down", Action::FocusPage { next: true }),
        ("Super+Ctrl+V", Action::CycleViewportColumns),
        ("Super+Ctrl+Alt+L", Action::AdjustViewportWidth(ViewportWidthChange::Grow)),
        ("Super+Ctrl+Alt+H", Action::AdjustViewportWidth(ViewportWidthChange::Shrink)),
        ("Super+Ctrl+Shift+V", Action::AdjustViewportWidth(ViewportWidthChange::Reset)),
        ("Super+Ctrl+Alt+Shift+1", Action::SetViewportWidth(ViewportWidth::Narrow)),
        ("Super+Ctrl+Alt+Shift+2", Action::SetViewportWidth(ViewportWidth::Normal)),
        ("Super+Ctrl+Alt+Shift+3", Action::SetViewportWidth(ViewportWidth::Wide)),
        ("Super+Down", Action::RestoreFloating),
        ("Super+V", Action::ToggleFloating),
        ("Super+P", Action::TogglePin),
        ("Super+Shift+minus", Action::MoveToScratchpad),
        ("Super+minus", Action::ToggleScratchpad),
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
                .map(|combo| Binding { combo, action, allow_when_locked: false })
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
                bindings.push(Binding { combo, action, allow_when_locked: false });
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

    #[test]
    fn all_default_shortcuts_are_unique_and_reachable() {
        let bindings = default_bindings();
        for (index, binding) in bindings.iter().enumerate() {
            assert!(!bindings[..index].iter().any(|other| other.combo == binding.combo),
                "duplicate default shortcut: {:?}", binding.combo);
            assert_eq!(find_binding(&bindings, binding.combo.modifiers, &[binding.combo.keysym]),
                Some(binding), "default shortcut must reach its own action");
        }
    }

    #[test]
    fn layout_switch_binding_is_unique_and_configurable() {
        let config = parse("").unwrap();
        let combo = parse_combo("Super+space").unwrap();
        assert_eq!(config.bindings.iter().filter(|binding| binding.combo == combo).count(), 1);
        let binding = find_binding(&config.bindings, combo.modifiers, &[combo.keysym]).unwrap();
        assert_eq!(binding.action.name(), "switch-keyboard-layout");
        let custom = parse("default_bindings = false\n[[binding]]\nkeys = \"Alt+F3\"\naction = \"switch-keyboard-layout\"").unwrap();
        assert_eq!(action_for(&custom, "Alt+F3").unwrap().name(), "switch-keyboard-layout");
    }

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
    fn pin_and_scratchpad_actions_have_default_bindings_and_names() {
        let config = parse("").expect("default config");
        assert_eq!(action_for(&config, "Super+P"), Some(Action::TogglePin));
        assert_eq!(action_for(&config, "Super+minus"), Some(Action::ToggleScratchpad));
        assert_eq!(action_for(&config, "Super+Shift+minus"), Some(Action::MoveToScratchpad));
        for (name, action) in [
            ("toggle-pin", Action::TogglePin),
            ("move-to-scratchpad", Action::MoveToScratchpad),
            ("toggle-scratchpad", Action::ToggleScratchpad),
        ] {
            assert_eq!(action.name(), name);
            let custom = parse(&format!(
                "default_bindings = false\n[[binding]]\nkeys = \"Alt+F3\"\naction = \"{name}\""
            ))
            .expect("action name must parse");
            assert_eq!(action_for(&custom, "Alt+F3"), Some(action));
        }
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
        assert_eq!(action_for(&Config::default(), "Super+Alt+1"),
            Some(Action::Snap(SnapSide::Columns(ThirdSpan::First))));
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
    fn defaults_separate_exit_confirmation_from_emergency_quit_and_pointer_release() {
        let config = Config::default();
        assert_eq!(action_for(&config, "Super+Q"), Some(Action::CloseWindow));
        assert_eq!(action_for(&config, "Super+Shift+E"), Some(Action::ConfirmQuit));
        assert_eq!(action_for(&config, "Super+Ctrl+Alt+Escape"), Some(Action::Quit));
        assert_eq!(action_for(&config, "Super+Escape"), Some(Action::ReleasePointer));
        assert_eq!(config.bindings.iter().filter(|b| b.action == Action::Quit).count(), 1);
        assert!(matches!(action_for(&config, "Super+Return"), Some(Action::Spawn(_))));
    }

    #[test]
    fn explicit_exit_bindings_override_defaults_without_changing_quit_semantics() {
        let custom = parse(r#"
            [[binding]]
            keys = "Win+Shift+e"
            action = "quit"
            [[binding]]
            keys = "Alt+Ctrl+Super+Escape"
            action = "confirm-quit"
        "#).unwrap();
        assert_eq!(action_for(&custom, "Super+Shift+E"), Some(Action::Quit));
        assert_eq!(action_for(&custom, "Super+Ctrl+Alt+Escape"), Some(Action::ConfirmQuit));
        let report = binding_report(&custom);
        assert!(report.contains("Super+Shift+E\tquit\n"));
        assert!(report.contains("Super+Ctrl+Alt+Escape\tconfirm-quit\n"));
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
    fn directional_focus_bindings_are_configurable_and_do_not_replace_snap() {
        let config = Config::default();
        for (keys, action, direction) in [
            ("Super+Alt+H", "focus-left", FocusDirection::Left),
            ("Super+Alt+J", "focus-down", FocusDirection::Down),
            ("Super+Alt+K", "focus-up", FocusDirection::Up),
            ("Super+Alt+L", "focus-right", FocusDirection::Right),
        ] {
            assert_eq!(action_for(&config, keys), Some(Action::FocusDirection(direction)));
            let custom = parse(&format!("default_bindings = false\n[[binding]]\nkeys = \"Alt+F1\"\naction = \"{action}\"")).unwrap();
            assert_eq!(action_for(&custom, "Alt+F1"), Some(Action::FocusDirection(direction)));
            assert_eq!(action_for(&custom, keys), None);
        }
        assert_eq!(action_for(&config, "Super+Alt+Up"), Some(Action::Snap(SnapSide::Top)));
        assert_eq!(action_for(&config, "Super+Left"), Some(Action::Snap(SnapSide::Left)));
    }

    #[test]
    fn viewport_width_actions_are_rebindable_and_reported() {
        let config = Config::default();
        for (keys, width, name) in [
            ("Super+Ctrl+Alt+Shift+1", ViewportWidth::Narrow, "viewport-width-narrow"),
            ("Super+Ctrl+Alt+Shift+2", ViewportWidth::Normal, "viewport-width-normal"),
            ("Super+Ctrl+Alt+Shift+3", ViewportWidth::Wide, "viewport-width-wide"),
        ] {
            assert_eq!(action_for(&config, keys), Some(Action::SetViewportWidth(width)));
            let custom = parse(&format!("default_bindings = false\n[[binding]]\nkeys = \"Alt+F1\"\naction = \"{name}\"")).unwrap();
            assert_eq!(action_for(&custom, "Alt+F1"), Some(Action::SetViewportWidth(width)));
            assert_eq!(binding_report(&custom), format!("keys\taction\nAlt+F1\t{name}\n"));
        }
    }

    #[test]
    fn merged_default_bindings_are_unique_and_keep_recording_and_group_creation() {
        let config = Config::default();
        for (index, binding) in config.bindings.iter().enumerate() {
            assert!(!config.bindings[..index].iter().any(|other| other.combo == binding.combo),
                "duplicate default key combination: {:?}", binding.combo);
        }
        assert_eq!(action_for(&config, "Super+Ctrl+Alt+R"), Some(Action::ConfirmRecording));
        assert_eq!(action_for(&config, "Super+Alt+Shift+J"), Some(Action::SnapGroup(SnapGroupAction::Create)));
        assert_eq!(action_for(&config, "Super+Ctrl+Alt+Shift+R"), Some(Action::RestoreSnapped));
        assert_eq!(action_for(&config, "Super+Ctrl+H"), Some(Action::PresetFloating(SizePreset::Height)));
        assert_eq!(action_for(&config, "Super+Ctrl+Shift+H"), Some(Action::NudgeFloating { direction: Nudge::Left, fine: true }));
        assert_eq!(action_for(&config, "Super+Ctrl+1"), Some(Action::PresetFloating(SizePreset::Half)));
    }

    #[test]
    fn binding_report_round_trips_effective_defaults_and_user_overrides() {
        let config = parse(r#"
            [[binding]]
            keys = "Win+Ctrl+T"
            action = "spawn"
            command = ["private-test-argument"]
            "#).unwrap();
        let report = binding_report(&config);
        assert!(report.starts_with("keys\taction\n"));
        assert!(!report.contains("private-test-argument"));
        assert!(report.contains("Super+Ctrl+T\tspawn\n"));
        assert!(!report.contains("tile-main-stack"));
        let mut lines = report.lines().skip(1);
        for binding in &config.bindings {
            let (keys, name) = lines.next().unwrap().split_once('\t').unwrap();
            assert_eq!(parse_combo(keys).unwrap(), binding.combo);
            let raw = RawBinding {
                keys: keys.to_owned(),
                action: name.to_owned(),
                command: if let Action::Spawn(argv) = &binding.action { argv.clone() } else { Vec::new() },
                allow_when_locked: binding.allow_when_locked,
            };
            assert_eq!(parse_binding(&raw, &config.snap_zones).unwrap(), *binding);
        }
        assert!(lines.next().is_none());
        assert_eq!(binding_report(&parse("default_bindings = false").unwrap()), "keys\taction\n");
    }

    #[test]
    fn strip_pointer_reorder_is_optional_and_boolean() {
        assert!(parse("").unwrap().strip_pointer_reorder);
        assert!(!parse("strip_pointer_reorder = false").unwrap().strip_pointer_reorder);
        assert!(parse("strip_pointer_reorder = 1").is_err());
    }

    #[test]
    fn viewport_boundary_resize_is_optional_and_boolean() {
        assert!(parse("").unwrap().viewport_boundary_resize);
        assert!(!parse("viewport_boundary_resize = false").unwrap().viewport_boundary_resize);
        assert!(parse("viewport_boundary_resize = 1").is_err());
    }

    #[test]
    fn touchpad_gestures_default_on_and_reject_non_boolean() {
        assert!(parse("").unwrap().touchpad_gestures);
        assert!(!parse("touchpad_gestures = false").unwrap().touchpad_gestures);
        assert!(parse("touchpad_gestures = 1").is_err());
    }

    #[test]
    fn viewport_swipe_can_be_disabled_and_rejects_non_boolean_values() {
        assert!(parse("").unwrap().viewport_swipe);
        assert!(!parse("viewport_swipe = false").unwrap().viewport_swipe);
        assert!(parse("viewport_swipe = 1").is_err());
        assert!(parse("viewport_swipe = \"true\"").is_err());
    }

    #[test]
    fn window_animation_duration_is_independent_and_bounded() {
        assert_eq!(parse("").unwrap().window_animation_ms, 160);
        for duration in [0, 1, 160, 500] {
            let config = parse(&format!("window_animation_ms = {duration}\nviewport_animation_ms = 0")).unwrap();
            assert_eq!(config.window_animation_ms, duration);
            assert_eq!(config.viewport_animation_ms, 0);
        }
        for invalid in ["-1", "501", "1.5", "true"] {
            assert!(parse(&format!("window_animation_ms = {invalid}")).is_err());
        }
    }

    #[test]
    fn workspace_animation_duration_defaults_and_clamps() {
        assert_eq!(parse("").unwrap().workspace_animation_ms, 220);
        for (input, expected) in [("0", 0), ("1", 1), ("220", 220), ("600", 600), ("601", 600), ("100000", 600)] {
            let config = parse(&format!("workspace_animation_ms = {input}")).unwrap();
            assert_eq!(config.workspace_animation_ms, expected);
        }
        for invalid in ["-1", "1.5", "true", "\"fast\""] {
            assert!(parse(&format!("workspace_animation_ms = {invalid}")).is_err());
        }
    }

    #[test]
    fn viewport_animation_duration_is_bounded_and_supports_reduced_motion() {
        assert_eq!(parse("").unwrap().viewport_animation_ms, 180);
        for duration in [0, 1, 180, 500] {
            assert_eq!(parse(&format!("viewport_animation_ms = {duration}")).unwrap().viewport_animation_ms, duration);
        }
        for invalid in ["-1", "501", "1.5", "true"] {
            assert!(parse(&format!("viewport_animation_ms = {invalid}")).is_err());
        }
    }

    #[test]
    fn viewport_width_actions_are_unique_and_rebindable() {
        let config = Config::default();
        for (keys, change, name) in [
            ("Super+Ctrl+Alt+L", ViewportWidthChange::Grow, "viewport-width-grow"),
            ("Super+Ctrl+Alt+H", ViewportWidthChange::Shrink, "viewport-width-shrink"),
            ("Super+Ctrl+Shift+V", ViewportWidthChange::Reset, "viewport-width-reset"),
        ] {
            assert_eq!(action_for(&config, keys), Some(Action::AdjustViewportWidth(change)));
            let custom = parse(&format!("default_bindings = false\n[[binding]]\nkeys = \"Alt+F1\"\naction = \"{name}\"")).unwrap();
            assert_eq!(action_for(&custom, "Alt+F1"), Some(Action::AdjustViewportWidth(change)));
            assert_eq!(binding_report(&custom), format!("keys\taction\nAlt+F1\t{name}\n"));
        }
    }

    #[test]
    fn viewport_density_and_page_actions_are_validated_and_rebindable() {
        assert_eq!(parse("").unwrap().viewport_columns, 2);
        for columns in 1..=3 {
            assert_eq!(parse(&format!("viewport_columns = {columns}")).unwrap().viewport_columns, columns);
        }
        for invalid in ["0", "4", "-1", "\"2\"", "true"] {
            assert!(parse(&format!("viewport_columns = {invalid}")).is_err());
        }
        let config = Config::default();
        for (keys, action, name) in [
            ("Super+Ctrl+Page_Up", Action::FocusPage { next: false }, "focus-page-previous"),
            ("Super+Ctrl+Page_Down", Action::FocusPage { next: true }, "focus-page-next"),
            ("Super+Ctrl+V", Action::CycleViewportColumns, "cycle-viewport-columns"),
        ] {
            assert_eq!(action_for(&config, keys), Some(action.clone()));
            let custom = parse(&format!("default_bindings = false\n[[binding]]\nkeys = \"Alt+F1\"\naction = \"{name}\"")).unwrap();
            assert_eq!(action_for(&custom, "Alt+F1"), Some(action));
            assert_eq!(binding_report(&custom), format!("keys\taction\nAlt+F1\t{name}\n"));
        }
    }

    #[test]
    fn strip_startup_settings_and_toggle_are_validated() {
        let config = parse("strip_workspaces = [1, 9]\nviewport_workspaces = [2]\nauto_layout_workspaces = [3]").unwrap();
        assert!(config.strip_workspaces[0] && config.strip_workspaces[8]);
        assert_eq!(action_for(&config, "Super+Shift+B"), Some(Action::ToggleStrip));
        for invalid in ["strip_workspaces = [0]", "strip_workspaces = [10]", "strip_workspaces = [1, 1]",
            "strip_workspaces = [1]\nviewport_workspaces = [1]", "strip_workspaces = [1]\nauto_layout_workspaces = [1]"] {
            assert!(parse(invalid).is_err());
        }
        let custom = parse("default_bindings = false\n[[binding]]\nkeys = \"Alt+F1\"\naction = \"toggle-strip\"").unwrap();
        assert_eq!(action_for(&custom, "Alt+F1"), Some(Action::ToggleStrip));
    }

    #[test]
    fn viewport_startup_settings_reject_conflicts_and_expose_toggle_action() {
        let config = parse("viewport_workspaces = [1, 9]\nauto_layout_workspaces = [2]").unwrap();
        assert!(config.viewport_workspaces[0] && config.viewport_workspaces[8]);
        assert!(config.auto_layout_workspaces[1]);
        for invalid in ["viewport_workspaces = [0]", "viewport_workspaces = [10]",
            "viewport_workspaces = [1, 1]", "viewport_workspaces = [1]\nauto_layout_workspaces = [1]"] {
            assert!(parse(invalid).is_err());
        }
        assert_eq!(action_for(&config, "Super+Shift+V"), Some(Action::ToggleViewport));
        assert!(binding_report(&config).contains("Super+Shift+v\ttoggle-viewport") ||
                binding_report(&config).contains("Super+Shift+V\ttoggle-viewport"));
    }

    #[test]
    fn tile_reorder_and_ordered_focus_bindings_are_unique_and_rebindable() {
        let config = Config::default();
        for (keys, name, action) in [
            ("Super+Ctrl+Alt+Shift+H", "swap-tile-left", Action::SwapTile(FocusDirection::Left)),
            ("Super+Ctrl+Alt+Shift+J", "swap-tile-down", Action::SwapTile(FocusDirection::Down)),
            ("Super+Ctrl+Alt+Shift+K", "swap-tile-up", Action::SwapTile(FocusDirection::Up)),
            ("Super+Ctrl+Alt+Shift+L", "swap-tile-right", Action::SwapTile(FocusDirection::Right)),
            ("Super+Ctrl+bracketleft", "focus-tile-previous", Action::FocusTile { next: false }),
            ("Super+Ctrl+bracketright", "focus-tile-next", Action::FocusTile { next: true }),
        ] {
            assert_eq!(action_for(&config, keys), Some(action.clone()));
            let custom = parse(&format!("default_bindings = false\n[[binding]]\nkeys = \"Alt+F1\"\naction = \"{name}\"")).unwrap();
            assert_eq!(action_for(&custom, "Alt+F1"), Some(action));
            assert_eq!(binding_report(&custom), format!("keys\taction\nAlt+F1\t{name}\n"));
        }
        for (index, binding) in config.bindings.iter().enumerate() {
            assert!(!config.bindings[..index].iter().any(|other| other.combo == binding.combo));
        }
        assert_eq!(action_for(&config, "Super+Alt+H"), Some(Action::FocusDirection(FocusDirection::Left)));
    }

    #[test]
    fn output_focus_and_move_actions_parse_and_have_unique_default_bindings() {
        let config = Config::default();
        for (keys, name, action) in [
            ("Super+Alt+bracketleft", "focus-output-previous", Action::FocusOutput { next: false }),
            ("Super+Alt+bracketright", "focus-output-next", Action::FocusOutput { next: true }),
            ("Super+Alt+Shift+bracketleft", "move-to-output-previous", Action::MoveToOutput { next: false }),
            ("Super+Alt+Shift+bracketright", "move-to-output-next", Action::MoveToOutput { next: true }),
        ] {
            assert_eq!(parse_action_name(name, &BTreeMap::new()), Ok(action.clone()));
            assert_eq!(action.name(), name);
            assert_eq!(action_for(&config, keys), Some(action.clone()));
            let combo = parse_combo(keys).unwrap();
            let owners = config.bindings.iter()
                .filter(|binding| binding.combo == combo).count();
            assert_eq!(owners, 1, "{keys} must have exactly one default binding");
            let custom = parse(&format!("default_bindings = false\n[[binding]]\nkeys = \"Alt+F1\"\naction = \"{name}\"")).unwrap();
            assert_eq!(action_for(&custom, "Alt+F1"), Some(action));
        }
        assert_eq!(action_for(&config, "Super+Ctrl+bracketright"), Some(Action::FocusTile { next: true }));
    }

    #[test]
    fn grid_snap_action_is_canonical_validated_and_reportable() {
        let config = parse(r#"
            default_bindings = false
            [[binding]]
            keys = "Alt+F1"
            action = "snap-grid-2-3-1-2"
        "#).unwrap();
        assert_eq!(action_for(&config, "Alt+F1"),
            Some(Action::Snap(SnapSide::Grid(GridCell::new(1, 3, 0, 2).unwrap()))));
        assert_eq!(binding_report(&config), "keys\taction\nAlt+F1\tsnap-grid-2-3-1-2\n");
        for name in ["snap-grid-0-3-1-2", "snap-grid-4-3-1-2", "snap-grid-1-17-1-2",
                     "snap-grid-1-3-1-0", "snap-grid-01-3-1-2", "snap-grid-1-3-1-2-3"] {
            assert!(parse(&format!("[[binding]]\nkeys = \"Alt+F1\"\naction = \"{name}\"")).is_err());
        }
    }

    #[test]
    fn initial_auto_layout_workspaces_are_explicit_and_validated() {
        assert_eq!(parse("").unwrap().auto_layout_workspaces, [false; 9]);
        let config = parse("auto_layout_workspaces = [1, 3, 9]").unwrap();
        assert_eq!(config.auto_layout_workspaces, [true, false, true, false, false, false, false, false, true]);
        for invalid in [
            "auto_layout_workspaces = [0]",
            "auto_layout_workspaces = [10]",
            "auto_layout_workspaces = [-1]",
            "auto_layout_workspaces = [2, 2]",
            "auto_layout_workspaces = [\"1\"]",
            "auto_layout_workspaces = true",
        ] {
            assert!(parse(invalid).is_err(), "{invalid}");
        }
    }

    #[test]
    fn dynamic_layout_shortcut_and_fill_action_are_configurable() {
        let config = Config::default();
        assert_eq!(action_for(&config, "Super+Shift+T"), Some(Action::ToggleAutoLayout));
        let custom = parse(r#"
            default_bindings = false
            [[binding]]
            keys = "Alt+F1"
            action = "toggle-auto-layout"
            [[binding]]
            keys = "Alt+F2"
            action = "snap-fill"
        "#).unwrap();
        assert_eq!(action_for(&custom, "Alt+F1"), Some(Action::ToggleAutoLayout));
        assert_eq!(action_for(&custom, "Alt+F2"), Some(Action::Snap(SnapSide::Fill)));
        assert_eq!(action_for(&custom, "Super+Shift+T"), None);
        assert!(binding_report(&custom).contains("Alt+F1\ttoggle-auto-layout\n"));
        assert!(binding_report(&custom).contains("Alt+F2\tsnap-fill\n"));
    }

    #[test]
    fn automatic_layout_actions_are_configurable_and_keep_existing_bindings() {
        let config = Config::default();
        for (keys, name, action) in [
            ("Super+Alt+T", "tile-visible", Action::TileVisible(TileMode::Balanced)),
            ("Super+Ctrl+T", "tile-main-stack", Action::TileVisible(TileMode::MainStack)),
            ("Super+Ctrl+Alt+Shift+R", "restore-snapped", Action::RestoreSnapped),
        ] {
            assert_eq!(action_for(&config, keys), Some(action.clone()));
            let custom = parse(&format!("default_bindings = false\n[[binding]]\nkeys = \"Alt+F1\"\naction = \"{name}\"")).unwrap();
            assert_eq!(action_for(&custom, "Alt+F1"), Some(action));
            assert_eq!(action_for(&custom, keys), None);
        }
        assert_eq!(action_for(&config, "Super+Down"), Some(Action::RestoreFloating));
        assert_eq!(action_for(&config, "Super+Alt+1"), Some(Action::Snap(SnapSide::Columns(ThirdSpan::First))));
    }

    #[test]
    fn thirds_bindings_and_relative_workspaces_are_configurable() {
        let config = Config::default();
        for (index, span) in [ThirdSpan::First, ThirdSpan::Middle, ThirdSpan::Last,
                              ThirdSpan::FirstTwo, ThirdSpan::LastTwo].into_iter().enumerate() {
            assert_eq!(action_for(&config, &format!("Super+Alt+{}", index + 1)),
                       Some(Action::Snap(SnapSide::Columns(span))));
            assert_eq!(action_for(&config, &format!("Super+Ctrl+Alt+{}", index + 1)),
                       Some(Action::Snap(SnapSide::Rows(span))));
        }
        for (keys, name, action) in [
            ("Super+Page_Up", "workspace-previous", Action::NavigateWorkspace { target: WorkspaceTarget::Previous, follow: false }),
            ("Super+Page_Down", "workspace-next", Action::NavigateWorkspace { target: WorkspaceTarget::Next, follow: false }),
            ("Super+Alt+Shift+Page_Up", "move-to-workspace-previous", Action::AdjacentWorkspace { next: false, move_window: true }),
            ("Super+Alt+Shift+Page_Down", "move-to-workspace-next", Action::AdjacentWorkspace { next: true, move_window: true }),
            ("Super+grave", "workspace-last", Action::NavigateWorkspace { target: WorkspaceTarget::Last, follow: false }),
            ("Super+Alt+2", "snap-column-middle", Action::Snap(SnapSide::Columns(ThirdSpan::Middle))),
            ("Super+Ctrl+Alt+5", "snap-row-last-two", Action::Snap(SnapSide::Rows(ThirdSpan::LastTwo))),
        ] {
            assert_eq!(action_for(&config, keys), Some(action.clone()));
            let custom = parse(&format!("default_bindings = false\n[[binding]]\nkeys = \"Alt+F1\"\naction = \"{name}\"")).unwrap();
            assert_eq!(action_for(&custom, "Alt+F1"), Some(action));
            assert_eq!(action_for(&custom, keys), None);
        }
        assert_eq!(action_for(&config, "Super+2"), Some(Action::SwitchWorkspace(2)));
        assert_eq!(action_for(&config, "Super+Shift+2"), Some(Action::MoveToWorkspace(2)));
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
            Some(&Action::ConfirmQuit)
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
    fn zoom_actions_have_conflict_free_defaults_and_are_configurable() {
        let config = Config::default();
        for (keys, action) in [("Super+Alt+equal", Action::ZoomIn), ("Super+Alt+minus", Action::ZoomOut),
                               ("Super+Alt+0", Action::ZoomReset)] {
            assert_eq!(action_for(&config, keys), Some(action.clone()), "{keys}");
            assert_eq!(config.bindings.iter().filter(|b| b.action == action).count(), 1);
        }
        // The scratchpad keeps its own plain Super+minus.
        assert_eq!(action_for(&config, "Super+minus"), Some(Action::ToggleScratchpad));
        for (name, action) in [("zoom-in", Action::ZoomIn), ("zoom-out", Action::ZoomOut), ("zoom-reset", Action::ZoomReset)] {
            let custom = parse(&format!(
                "default_bindings = false\n[[binding]]\nkeys = \"Ctrl+Alt+F1\"\naction = \"{name}\"")).unwrap();
            assert_eq!(action_for(&custom, "Ctrl+Alt+F1"), Some(action.clone()));
            assert_eq!(action.name(), name);
        }
    }

    #[test]
    fn hot_corner_overview_defaults_on_and_rejects_non_booleans() {
        assert!(Config::default().hot_corner_overview);
        assert!(parse("").unwrap().hot_corner_overview);
        assert!(!parse("hot_corner_overview = false").unwrap().hot_corner_overview);
        assert!(parse("hot_corner_overview = 1").is_err());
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
    fn none_unbinds_a_built_in_key() {
        let defaults = parse("").unwrap();
        assert_eq!(action_for(&defaults, "Super+Q"), Some(Action::CloseWindow));
        let config = parse(r#"
            [[binding]]
            keys = "Super+Q"
            action = "none"
        "#).unwrap();
        assert_eq!(action_for(&config, "Super+Q"), None);
        // Only that key went: nothing else moved, and no report lists it.
        assert_eq!(action_for(&config, "Super+Shift+E"), Some(Action::ConfirmQuit));
        assert_eq!(config.bindings.len(), defaults.bindings.len() - 1);
        assert!(binding_report(&defaults).lines().any(|line| line.starts_with("Super+Q\t")));
        assert!(!binding_report(&config).lines().any(|line| line.starts_with("Super+Q\t")));
        assert!(!binding_report(&config).contains("none"));
    }

    #[test]
    fn the_last_declaration_of_a_key_decides_between_none_and_a_binding() {
        // However the key is spelled, a later declaration binds it again.
        let rebound = parse(r#"
            [[binding]]
            keys = "Super+Q"
            action = "none"
            [[binding]]
            keys = "Win+q"
            action = "minimize"
        "#).unwrap();
        assert_eq!(action_for(&rebound, "Super+Q"), Some(Action::Minimize));
        assert_eq!(rebound.bindings.last().map(|binding| binding.action.clone()), Some(Action::Minimize));
        let unbound = parse(r#"
            [[binding]]
            keys = "Super+Q"
            action = "minimize"
            [[binding]]
            keys = "Logo+q"
            action = "none"
        "#).unwrap();
        assert_eq!(action_for(&unbound, "Super+Q"), None);
        // A user binding is taken away the same way as a built-in one.
        let own = parse(r#"
            default_bindings = false
            [[binding]]
            keys = "Super+T"
            action = "close"
            [[binding]]
            keys = "Super+T"
            action = "none"
        "#).unwrap();
        assert!(own.bindings.is_empty());
    }

    #[test]
    fn none_takes_no_command_and_is_not_an_action() {
        let result = parse(
            r#"
            [[binding]]
            keys = "Super+Q"
            action = "none"
            command = ["x"]
            "#,
        );
        assert!(matches!(result, Err(ConfigError::Binding { .. })));
        // The key is still checked, though nothing is bound to it.
        let result = parse("[[binding]]\nkeys = \"Hyper+Q\"\naction = \"none\"\n");
        assert!(matches!(result, Err(ConfigError::Binding { .. })));
        // Unbinding a key nothing uses changes nothing.
        let unused = parse("[[binding]]\nkeys = \"Super+Ctrl+Alt+F12\"\naction = \"none\"\nallow_when_locked = true\n").unwrap();
        assert_eq!(unused.bindings, parse("").unwrap().bindings);
        // It exists only in the file: nothing can be asked to run it.
        assert!(parse_action_name("none", &BTreeMap::new()).is_err());
        // Each one still counts as a user binding.
        let row = "[[binding]]\nkeys = \"Super+Q\"\naction = \"none\"\n";
        assert!(parse(&row.repeat(MAX_USER_BINDINGS)).is_ok());
        assert!(parse(&row.repeat(MAX_USER_BINDINGS + 1)).is_err());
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
                allow_when_locked: false,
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
        let config = parse(include_str!("../compositor.example.toml")).unwrap();
        assert_eq!(action_for(&config, "Super+Shift+E"), Some(Action::ConfirmQuit));
        assert_eq!(action_for(&config, "Super+Ctrl+Alt+Escape"), Some(Action::Quit));
        assert_eq!(action_for(&config, "Ctrl+Alt+BackSpace"), None);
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

    #[test]
    fn right_alt_hangul_adds_the_xkb_option_once() {
        assert!(!Config::default().keyboard.right_alt_hangul);
        assert_eq!(Config::default().keyboard.xkb_options(), None);
        let on = parse("[keyboard]\nright_alt_hangul = true\n").unwrap().keyboard;
        assert!(on.right_alt_hangul);
        assert_eq!(on.xkb_options().as_deref(), Some("korean:ralt_hangul"));
        // After the user's own options, which stay as they were written.
        let with = parse("[keyboard]\noptions = \"ctrl:nocaps\"\nright_alt_hangul = true\n").unwrap().keyboard;
        assert_eq!(with.xkb_options().as_deref(), Some("ctrl:nocaps,korean:ralt_hangul"));
        assert_eq!(with.options.as_deref(), Some("ctrl:nocaps"));
        // Never twice, and an empty list is no list.
        let already = parse("[keyboard]\noptions = \"korean:ralt_hangul, korean:rctrl_hanja\"\nright_alt_hangul = true\n")
            .unwrap().keyboard;
        assert_eq!(already.xkb_options().as_deref(), Some("korean:ralt_hangul, korean:rctrl_hanja"));
        let empty = parse("[keyboard]\noptions = \"\"\nright_alt_hangul = true\n").unwrap().keyboard;
        assert_eq!(empty.xkb_options().as_deref(), Some("korean:ralt_hangul"));
        // Off, the options are the user's own and nothing else.
        let off = parse("[keyboard]\noptions = \"ctrl:nocaps\"\nright_alt_hangul = false\n").unwrap().keyboard;
        assert_eq!(off.xkb_options().as_deref(), Some("ctrl:nocaps"));
        assert_eq!(off.xkb_config().options.as_deref(), Some("ctrl:nocaps"));
        assert_eq!(with.xkb_config().options.as_deref(), Some("ctrl:nocaps,korean:ralt_hangul"));
        // Switching it is a new keymap; a repeat-only change still is not.
        assert!(!on.same_keymap(&KeyboardConfig::default()));
        assert!(on.same_keymap(&KeyboardConfig { repeat_rate: Some(30), ..on.clone() }));
        for bad in ["right_alt_hangul = 1", "right_alt_hangul = \"yes\"", "right_alt_hangul = [true]", "rightalt_hangul = true"] {
            assert!(parse(&format!("[keyboard]\n{bad}")).is_err(), "{bad}");
        }
        // The shipped example lists the key at its default.
        assert!(!parse(include_str!("../compositor.example.toml")).unwrap().keyboard.right_alt_hangul);
    }

    #[test]
    fn right_alt_is_the_hangul_key_in_the_keymap_only_when_asked() {
        // The kernel's KEY_RIGHTALT (100) as an xkb keycode.
        let right_alt = xkb::Keycode::new(108);
        let name_of = |keyboard: &KeyboardConfig| {
            let context = xkb::Context::new(xkb::CONTEXT_NO_FLAGS);
            let keymap = xkb::Keymap::new_from_names(&context, &keyboard.rules, &keyboard.model, &keyboard.layout,
                &keyboard.variant, keyboard.xkb_options(), xkb::KEYMAP_COMPILE_NO_FLAGS).expect("a keymap");
            xkb::keysym_get_name(xkb::State::new(&keymap).key_get_one_sym(right_alt))
        };
        let on = parse("[keyboard]\nright_alt_hangul = true\n").unwrap().keyboard;
        assert_eq!(name_of(&on), "Hangul");
        // Beside the user's own options too.
        let with = parse("[keyboard]\noptions = \"ctrl:nocaps\"\nright_alt_hangul = true\n").unwrap().keyboard;
        assert_eq!(name_of(&with), "Hangul");
        assert_ne!(name_of(&KeyboardConfig::default()), "Hangul", "off, Right Alt stays what the layout makes it");
    }

    #[test]
    fn input_section_is_parsed_and_rejects_bad_methods() {
        use crate::input_config::{ClickMethod, ScrollMethod, TapButtonMap};
        let config = parse(
            r#"
            [input]
            natural_scroll = true
            tap_to_click = true
            scroll_method = "edge"
            click_method = "clickfinger"
            middle_emulation = true
            tap_button_map = "left-middle-right"
            accel_profile = "flat"
            "#,
        )
        .unwrap();
        assert!(config.input.natural_scroll == Some(true));
        assert_eq!(config.input.scroll_method, Some(ScrollMethod::Edge));
        assert_eq!(config.input.click_method, Some(ClickMethod::Clickfinger));
        assert_eq!(config.input.middle_emulation, Some(true));
        assert_eq!(config.input.tap_button_map, Some(TapButtonMap::LeftMiddleRight));
        for bad in [
            "[input]\nscroll_method = \"three-finger\"",
            "[input]\nclick_method = \"areas\"",
            "[input]\ntap_button_map = \"rml\"",
            "[input]\naccel_profile = \"custom\"",
        ] {
            assert!(parse(bad).is_err(), "{bad}");
        }
    }

    #[test]
    fn accessibility_defaults_trust_only_the_launched_reader() {
        use crate::a11y_keyboard::{TrustMode, ORCA_MONITOR_NAME};
        let config = parse("").unwrap();
        assert_eq!(config.accessibility.keyboard_monitor, TrustMode::Launched);
        assert_eq!(config.accessibility.screen_reader, ["orca"]);
        assert!(!config.accessibility.screen_reader_autostart);
        assert_eq!(action_for(&config, "Super+Alt+S"), Some(Action::ToggleScreenReader));

        let compat = parse("[accessibility]\nkeyboard_monitor = \"bus-name\"\n").unwrap();
        assert_eq!(compat.accessibility.keyboard_monitor, TrustMode::BusName(vec![ORCA_MONITOR_NAME.into()]));
        let custom = parse(concat!(
            "[accessibility]\nkeyboard_monitor = \"off\"\nscreen_reader = [\"orca\", \"--debug\"]\n",
            "screen_reader_autostart = true\n",
        )).unwrap();
        assert_eq!(custom.accessibility.keyboard_monitor, TrustMode::Off);
        assert_eq!(custom.accessibility.screen_reader, ["orca", "--debug"]);
        assert!(custom.accessibility.screen_reader_autostart);
        let bound = parse("default_bindings = false\n[[binding]]\nkeys = \"Ctrl+Alt+Z\"\naction = \"toggle-screen-reader\"").unwrap();
        assert_eq!(action_for(&bound, "Ctrl+Alt+Z"), Some(Action::ToggleScreenReader));
    }

    #[test]
    fn sticky_and_bounce_keys_are_off_by_default_and_bounded() {
        use crate::a11y_keys::{Settings, MAX_BOUNCE_MS};
        let off = Settings { sticky: false, bounce_ms: 0 };
        assert_eq!(parse("").unwrap().accessibility.keys, off);
        assert_eq!(parse("[accessibility]\n").unwrap().accessibility.keys, off);
        // The shipped example lists both keys at their defaults.
        assert_eq!(parse(include_str!("../compositor.example.toml")).unwrap().accessibility.keys, off);

        let config = parse("[accessibility]\nsticky_keys = true\nbounce_keys_ms = 300\n").unwrap();
        assert_eq!(config.accessibility.keys, Settings { sticky: true, bounce_ms: 300 });
        let limit = parse(&format!("[accessibility]\nbounce_keys_ms = {MAX_BOUNCE_MS}")).unwrap();
        assert_eq!(limit.accessibility.keys, Settings { sticky: false, bounce_ms: 2000 });

        let error = parse("[accessibility]\nbounce_keys_ms = 2001").unwrap_err();
        assert!(error.to_string().contains("accessibility.bounce_keys_ms must be 0..=2000 milliseconds"), "{error}");
        for bad in ["bounce_keys_ms = -1", "bounce_keys_ms = 1.5", "bounce_keys_ms = \"fast\"", "sticky_keys = 1"] {
            assert!(parse(&format!("[accessibility]\n{bad}")).is_err(), "{bad}");
        }
    }

    #[test]
    fn slow_keys_are_off_by_default_and_bounded() {
        use crate::a11y_slow_keys::MAX_SLOW_MS;
        assert_eq!(parse("").unwrap().accessibility.slow_keys_ms, 0);
        assert_eq!(parse("[accessibility]\n").unwrap().accessibility.slow_keys_ms, 0);
        // The shipped example lists the key at its default.
        assert_eq!(parse(include_str!("../compositor.example.toml")).unwrap().accessibility.slow_keys_ms, 0);

        let config = parse("[accessibility]\nslow_keys_ms = 300\nsticky_keys = true\n").unwrap();
        assert_eq!(config.accessibility.slow_keys_ms, 300);
        assert!(config.accessibility.keys.sticky, "the other keyboard help is untouched");
        let limit = parse(&format!("[accessibility]\nslow_keys_ms = {MAX_SLOW_MS}")).unwrap();
        assert_eq!(limit.accessibility.slow_keys_ms, 2000);

        let error = parse("[accessibility]\nslow_keys_ms = 2001").unwrap_err();
        assert!(error.to_string().contains("accessibility.slow_keys_ms must be 0..=2000 milliseconds"), "{error}");
        for bad in ["slow_keys_ms = -1", "slow_keys_ms = 1.5", "slow_keys_ms = \"slow\"", "slow_keys_ms = true"] {
            assert!(parse(&format!("[accessibility]\n{bad}")).is_err(), "{bad}");
        }
    }

    #[test]
    fn mouse_keys_are_off_by_default_and_a_plain_switch() {
        assert!(!parse("").unwrap().accessibility.mouse_keys);
        assert!(!parse("[accessibility]\n").unwrap().accessibility.mouse_keys);
        // The shipped example lists the key at its default.
        assert!(!parse(include_str!("../compositor.example.toml")).unwrap().accessibility.mouse_keys);

        let config = parse("[accessibility]\nmouse_keys = true\nslow_keys_ms = 300\n").unwrap();
        assert!(config.accessibility.mouse_keys);
        assert_eq!(config.accessibility.slow_keys_ms, 300, "the other keyboard help is untouched");
        assert!(!config.accessibility.keys.sticky);
        for bad in ["mouse_keys = 1", "mouse_keys = \"on\"", "mouse_keys = [true]", "mousekeys = true"] {
            assert!(parse(&format!("[accessibility]\n{bad}")).is_err(), "{bad}");
        }
    }

    #[test]
    fn accessibility_rejects_unknown_policies_names_and_empty_commands() {
        for bad in [
            "[accessibility]\nkeyboard_monitor = \"everyone\"",
            "[accessibility]\nkeyboard_monitor = \"bus-name\"\nallowed_bus_names = []",
            "[accessibility]\nallowed_bus_names = [\":1.5\"]",
            "[accessibility]\nallowed_bus_names = [\"orca\"]",
            "[accessibility]\nscreen_reader = []",
            "[accessibility]\nscreen_reader = [\"\"]",
            "[accessibility]\nunknown = true",
        ] {
            assert!(parse(bad).is_err(), "{bad}");
        }
    }
}
