// SPDX-License-Identifier: GPL-3.0-or-later
//! Compositor configuration: keyboard layout, keybindings and autostart.
//!
//! Read from `$XDG_CONFIG_HOME/marshmallow/compositor.toml` (falling back to
//! `~/.config`). A missing file means defaults; an invalid file is reported
//! and also falls back to defaults so a typo never leaves the user without a
//! way to quit.

use std::{
    fmt,
    path::{Path, PathBuf},
};

use serde::Deserialize;
use smithay::input::keyboard::{
    xkb::{self, KEYSYM_CASE_INSENSITIVE},
    Keysym, ModifiersState,
};

use crate::wm::{animation::{DEFAULT_VIEWPORT_ANIMATION_MS, MAX_VIEWPORT_ANIMATION_MS, DEFAULT_WINDOW_ANIMATION_MS, MAX_WINDOW_ANIMATION_MS}, geometry::{FocusDirection, GridCell, SnapSide, ThirdSpan, TileMode, DEFAULT_VIEWPORT_COLUMNS, MAX_VIEWPORT_COLUMNS, ViewportWidthChange}, stack::WORKSPACE_COUNT};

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
    FocusDirection(FocusDirection),
    SwapTile(FocusDirection),
    FocusTile { next: bool },
    ToggleDesktop,
    Snap(SnapSide),
    RestoreFloating,
    SwitchWorkspace(u8),
    MoveToWorkspace(u8),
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
}

impl Action {
    /// The public TOML action identifier, never the spawn argv.
    fn name(&self) -> String {
        let name = match self {
            Action::CloseWindow => "close",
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
            Action::AdjacentWorkspace { next: false, move_window: false } => "workspace-previous",
            Action::AdjacentWorkspace { next: true, move_window: false } => "workspace-next",
            Action::AdjacentWorkspace { next: false, move_window: true } => "move-to-workspace-previous",
            Action::AdjacentWorkspace { next: true, move_window: true } => "move-to-workspace-next",
            Action::LastWorkspace => "workspace-last",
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
    /// Allow connected Wayland clients to request moves of other windows.
    pub workspace_window_control: bool,
    /// Explicit startup opt-in per numbered workspace.
    pub auto_layout_workspaces: [bool; WORKSPACE_COUNT as usize],
    pub viewport_workspaces: [bool; WORKSPACE_COUNT as usize],
    pub strip_workspaces: [bool; WORKSPACE_COUNT as usize],
    pub viewport_columns: u8,
    pub viewport_animation_ms: u16,
    pub window_animation_ms: u16,
    pub viewport_swipe: bool,
    pub viewport_boundary_resize: bool,
    pub strip_pointer_reorder: bool,
    /// Commands started once the compositor socket is ready (argv form).
    pub autostart: Vec<Vec<String>>,
}

impl Default for Config {
    fn default() -> Self {
        Self {
            keyboard: KeyboardConfig::default(),
            bindings: default_bindings(),
            drag_snap: true,
            workspace_window_control: false,
            auto_layout_workspaces: [false; WORKSPACE_COUNT as usize],
            viewport_workspaces: [false; WORKSPACE_COUNT as usize],
            strip_workspaces: [false; WORKSPACE_COUNT as usize],
            viewport_columns: DEFAULT_VIEWPORT_COLUMNS,
            viewport_animation_ms: DEFAULT_VIEWPORT_ANIMATION_MS,
            window_animation_ms: DEFAULT_WINDOW_ANIMATION_MS,
            viewport_swipe: true,
            viewport_boundary_resize: true,
            strip_pointer_reorder: true,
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
    workspace_window_control: bool,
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
    #[serde(default = "default_true")]
    viewport_swipe: bool,
    #[serde(default = "default_true")]
    viewport_boundary_resize: bool,
    #[serde(default = "default_true")]
    strip_pointer_reorder: bool,
    #[serde(default)]
    binding: Vec<RawBinding>,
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

fn default_viewport_columns() -> u8 { DEFAULT_VIEWPORT_COLUMNS }
fn default_viewport_animation_ms() -> u16 { DEFAULT_VIEWPORT_ANIMATION_MS }
fn default_window_animation_ms() -> u16 { DEFAULT_WINDOW_ANIMATION_MS }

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
    let mut bindings = if raw.default_bindings {
        default_bindings()
    } else {
        Vec::new()
    };
    for raw_binding in raw.binding {
        let binding = parse_binding(&raw_binding)?;
        // A user binding replaces any default on the same key combination.
        bindings.retain(|existing| existing.combo != binding.combo);
        bindings.push(binding);
    }
    let autostart = raw
        .autostart
        .into_iter()
        .filter(|argv| !argv.is_empty())
        .collect();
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
    Ok(Config {
        keyboard: raw.keyboard,
        bindings,
        drag_snap: raw.drag_snap,
        workspace_window_control: raw.workspace_window_control,
        auto_layout_workspaces,
        viewport_workspaces,
        strip_workspaces,
        viewport_columns: raw.viewport_columns,
        viewport_animation_ms: raw.viewport_animation_ms,
        window_animation_ms: raw.window_animation_ms,
        viewport_swipe: raw.viewport_swipe,
        viewport_boundary_resize: raw.viewport_boundary_resize,
        strip_pointer_reorder: raw.strip_pointer_reorder,
        autostart,
    })
}

fn parse_binding(raw: &RawBinding) -> Result<Binding, ConfigError> {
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
        "focus-left" => Action::FocusDirection(FocusDirection::Left),
        "focus-right" => Action::FocusDirection(FocusDirection::Right),
        "focus-up" => Action::FocusDirection(FocusDirection::Up),
        "focus-down" => Action::FocusDirection(FocusDirection::Down),
        "swap-tile-left" => Action::SwapTile(FocusDirection::Left),
        "swap-tile-right" => Action::SwapTile(FocusDirection::Right),
        "swap-tile-up" => Action::SwapTile(FocusDirection::Up),
        "swap-tile-down" => Action::SwapTile(FocusDirection::Down),
        "focus-tile-previous" => Action::FocusTile { next: false },
        "focus-tile-next" => Action::FocusTile { next: true },
        "toggle-desktop" => Action::ToggleDesktop,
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
        "workspace-previous" => Action::AdjacentWorkspace { next: false, move_window: false },
        "workspace-next" => Action::AdjacentWorkspace { next: true, move_window: false },
        "move-to-workspace-previous" => Action::AdjacentWorkspace { next: false, move_window: true },
        "move-to-workspace-next" => Action::AdjacentWorkspace { next: true, move_window: true },
        "workspace-last" => Action::LastWorkspace,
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
        "spawn" if raw.command.is_empty() => return Err(error("spawn needs a non-empty command")),
        "spawn" => Action::Spawn(raw.command.clone()),
        other => {
            let target = |suffix: &str| suffix.parse::<u8>().ok()
                .filter(|number| (1..=WORKSPACE_COUNT).contains(number) && suffix == number.to_string());
            if let Some(number) = other.strip_prefix("workspace-").and_then(target) {
                Action::SwitchWorkspace(number)
            } else if let Some(number) = other.strip_prefix("move-to-workspace-").and_then(target) {
                Action::MoveToWorkspace(number)
            } else if let Some(cell) = GridCell::parse(other) {
                Action::Snap(SnapSide::Grid(cell))
            } else {
                return Err(error(&format!("unknown or invalid action {other:?}")));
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
        report.push_str(&binding.action.name());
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
    let table: [(&str, Action); 56] = [
        ("Super+Q", Action::CloseWindow),
        ("Super+Shift+E", Action::Quit),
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
        ("Super+Alt+Shift+H", Action::SwapTile(FocusDirection::Left)),
        ("Super+Alt+Shift+J", Action::SwapTile(FocusDirection::Down)),
        ("Super+Alt+Shift+K", Action::SwapTile(FocusDirection::Up)),
        ("Super+Alt+Shift+L", Action::SwapTile(FocusDirection::Right)),
        ("Super+Ctrl+H", Action::FocusTile { next: false }),
        ("Super+Ctrl+L", Action::FocusTile { next: true }),
        ("Super+D", Action::ToggleDesktop),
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
        ("Super+Ctrl+1", Action::Snap(SnapSide::Rows(ThirdSpan::First))),
        ("Super+Ctrl+2", Action::Snap(SnapSide::Rows(ThirdSpan::Middle))),
        ("Super+Ctrl+3", Action::Snap(SnapSide::Rows(ThirdSpan::Last))),
        ("Super+Ctrl+4", Action::Snap(SnapSide::Rows(ThirdSpan::FirstTwo))),
        ("Super+Ctrl+5", Action::Snap(SnapSide::Rows(ThirdSpan::LastTwo))),
        ("Super+Alt+Page_Up", Action::AdjacentWorkspace { next: false, move_window: false }),
        ("Super+Alt+Page_Down", Action::AdjacentWorkspace { next: true, move_window: false }),
        ("Super+Alt+Shift+Page_Up", Action::AdjacentWorkspace { next: false, move_window: true }),
        ("Super+Alt+Shift+Page_Down", Action::AdjacentWorkspace { next: true, move_window: true }),
        ("Super+grave", Action::LastWorkspace),
        ("Super+Alt+T", Action::TileVisible(TileMode::Balanced)),
        ("Super+Ctrl+T", Action::TileVisible(TileMode::MainStack)),
        ("Super+Alt+R", Action::RestoreSnapped),
        ("Super+Shift+T", Action::ToggleAutoLayout),
        ("Super+Shift+V", Action::ToggleViewport),
        ("Super+Shift+B", Action::ToggleStrip),
        ("Super+Ctrl+Page_Up", Action::FocusPage { next: false }),
        ("Super+Ctrl+Page_Down", Action::FocusPage { next: true }),
        ("Super+Ctrl+V", Action::CycleViewportColumns),
        ("Super+Ctrl+Shift+L", Action::AdjustViewportWidth(ViewportWidthChange::Grow)),
        ("Super+Ctrl+Shift+H", Action::AdjustViewportWidth(ViewportWidthChange::Shrink)),
        ("Super+Ctrl+Shift+V", Action::AdjustViewportWidth(ViewportWidthChange::Reset)),
        ("Super+Down", Action::RestoreFloating),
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
            };
            assert_eq!(parse_binding(&raw).unwrap(), *binding);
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
            ("Super+Ctrl+Shift+L", ViewportWidthChange::Grow, "viewport-width-grow"),
            ("Super+Ctrl+Shift+H", ViewportWidthChange::Shrink, "viewport-width-shrink"),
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
            ("Super+Alt+Shift+H", "swap-tile-left", Action::SwapTile(FocusDirection::Left)),
            ("Super+Alt+Shift+J", "swap-tile-down", Action::SwapTile(FocusDirection::Down)),
            ("Super+Alt+Shift+K", "swap-tile-up", Action::SwapTile(FocusDirection::Up)),
            ("Super+Alt+Shift+L", "swap-tile-right", Action::SwapTile(FocusDirection::Right)),
            ("Super+Ctrl+H", "focus-tile-previous", Action::FocusTile { next: false }),
            ("Super+Ctrl+L", "focus-tile-next", Action::FocusTile { next: true }),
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
            ("Super+Alt+R", "restore-snapped", Action::RestoreSnapped),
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
            assert_eq!(action_for(&config, &format!("Super+Ctrl+{}", index + 1)),
                       Some(Action::Snap(SnapSide::Rows(span))));
        }
        for (keys, name, action) in [
            ("Super+Alt+Page_Up", "workspace-previous", Action::AdjacentWorkspace { next: false, move_window: false }),
            ("Super+Alt+Page_Down", "workspace-next", Action::AdjacentWorkspace { next: true, move_window: false }),
            ("Super+Alt+Shift+Page_Up", "move-to-workspace-previous", Action::AdjacentWorkspace { next: false, move_window: true }),
            ("Super+Alt+Shift+Page_Down", "move-to-workspace-next", Action::AdjacentWorkspace { next: true, move_window: true }),
            ("Super+grave", "workspace-last", Action::LastWorkspace),
            ("Super+Alt+2", "snap-column-middle", Action::Snap(SnapSide::Columns(ThirdSpan::Middle))),
            ("Super+Ctrl+5", "snap-row-last-two", Action::Snap(SnapSide::Rows(ThirdSpan::LastTwo))),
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
