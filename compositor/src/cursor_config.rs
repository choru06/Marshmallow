// SPDX-License-Identifier: GPL-3.0-or-later
//! `[cursor]` configuration: Xcursor theme and size.
//!
//! The values are exported to spawned clients as `XCURSOR_THEME` /
//! `XCURSOR_SIZE` and drive the size of the built-in software cursor.

use serde::Deserialize;

pub const DEFAULT_CURSOR_SIZE: u32 = 24;
pub const MIN_CURSOR_SIZE: u32 = 12;
pub const MAX_CURSOR_SIZE: u32 = 128;
pub const MAX_CURSOR_THEME_LEN: usize = 64;

/// Validated `[cursor]` settings.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct CursorConfig {
    /// Xcursor theme name; `None` keeps the inherited environment.
    pub theme: Option<String>,
    pub size: u32,
}

impl Default for CursorConfig {
    fn default() -> Self {
        Self { theme: None, size: DEFAULT_CURSOR_SIZE }
    }
}

/// Raw `[cursor]` table as written in `compositor.toml`.
#[derive(Debug, Default, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct RawCursorConfig {
    pub theme: Option<String>,
    pub size: Option<u32>,
}

/// Validate the raw table, filling unspecified keys with defaults.
pub fn parse_cursor(raw: RawCursorConfig) -> Result<CursorConfig, String> {
    let mut config = CursorConfig::default();
    if let Some(theme) = raw.theme {
        let theme = theme.trim();
        if !theme.is_empty() {
            if theme.len() > MAX_CURSOR_THEME_LEN {
                return Err(format!(
                    "cursor.theme must be at most {MAX_CURSOR_THEME_LEN} bytes, got {}",
                    theme.len()
                ));
            }
            if theme.bytes().any(|b| b == b'/' || b == b'\\' || b < 0x20 || b == 0x7f) {
                return Err("cursor.theme must not contain path separators or control characters".to_owned());
            }
            config.theme = Some(theme.to_owned());
        }
    }
    if let Some(size) = raw.size {
        if !(MIN_CURSOR_SIZE..=MAX_CURSOR_SIZE).contains(&size) {
            return Err(format!("cursor.size must be {MIN_CURSOR_SIZE}..={MAX_CURSOR_SIZE}, got {size}"));
        }
        config.size = size;
    }
    Ok(config)
}

impl CursorConfig {
    /// Export the cursor settings to a child process environment. An unset
    /// theme leaves any inherited `XCURSOR_THEME` untouched.
    pub fn apply_env(&self, command: &mut std::process::Command) {
        command.env("XCURSOR_SIZE", self.size.to_string());
        if let Some(theme) = &self.theme {
            command.env("XCURSOR_THEME", theme);
        }
    }

    /// Logical size of the built-in software cursor.
    pub fn software_size(&self) -> i32 {
        self.size as i32
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::{collections::HashMap, ffi::OsString, process::Command};

    fn raw(theme: Option<&str>, size: Option<u32>) -> RawCursorConfig {
        RawCursorConfig { theme: theme.map(str::to_owned), size }
    }

    #[test]
    fn defaults() {
        let cfg = parse_cursor(RawCursorConfig::default()).unwrap();
        assert_eq!(cfg, CursorConfig::default());
        assert_eq!(cfg.theme, None);
        assert_eq!(cfg.size, DEFAULT_CURSOR_SIZE);
        assert_eq!(cfg.software_size(), 24);
    }

    #[test]
    fn valid_theme_and_size() {
        let cfg = parse_cursor(raw(Some("  Bibata-Modern-Ice "), Some(48))).unwrap();
        assert_eq!(cfg.theme.as_deref(), Some("Bibata-Modern-Ice"));
        assert_eq!(cfg.size, 48);
        assert!(parse_cursor(raw(None, Some(MIN_CURSOR_SIZE))).is_ok());
        assert!(parse_cursor(raw(None, Some(MAX_CURSOR_SIZE))).is_ok());
        assert!(parse_cursor(raw(Some(&"a".repeat(MAX_CURSOR_THEME_LEN)), None)).is_ok());
    }

    #[test]
    fn empty_theme_is_none() {
        assert_eq!(parse_cursor(raw(Some(""), None)).unwrap().theme, None);
        assert_eq!(parse_cursor(raw(Some("  \t "), None)).unwrap().theme, None);
    }

    #[test]
    fn rejects_invalid_theme() {
        for bad in ["a/b", "..\\x", "a\0b", "a\nb", "a\x7fb", "\u{1}x"] {
            assert!(parse_cursor(raw(Some(bad), None)).is_err(), "{bad:?} should be rejected");
        }
        let long = "a".repeat(MAX_CURSOR_THEME_LEN + 1);
        assert!(parse_cursor(raw(Some(&long), None)).is_err());
    }

    #[test]
    fn rejects_out_of_range_size() {
        for bad in [0, 11, 129, u32::MAX] {
            let err = parse_cursor(raw(None, Some(bad))).unwrap_err();
            assert!(err.starts_with("cursor.size"), "{err}");
        }
    }

    #[test]
    fn raw_rejects_unknown_fields() {
        assert!(toml::from_str::<RawCursorConfig>("size = 24\nbogus = 1").is_err());
        assert!(toml::from_str::<RawCursorConfig>("theme = \"x\"\nsize = 24").is_ok());
    }

    fn envs(command: &Command) -> HashMap<OsString, Option<OsString>> {
        command
            .get_envs()
            .map(|(k, v)| (k.to_owned(), v.map(|v| v.to_owned())))
            .collect()
    }

    #[test]
    fn apply_env_sets_size_and_optional_theme() {
        let mut command = Command::new("true");
        CursorConfig::default().apply_env(&mut command);
        let map = envs(&command);
        assert_eq!(map.get(&OsString::from("XCURSOR_SIZE")), Some(&Some(OsString::from("24"))));
        assert!(!map.contains_key(&OsString::from("XCURSOR_THEME")));

        let mut command = Command::new("true");
        CursorConfig { theme: Some("Adwaita".into()), size: 40 }.apply_env(&mut command);
        let map = envs(&command);
        assert_eq!(map.get(&OsString::from("XCURSOR_SIZE")), Some(&Some(OsString::from("40"))));
        assert_eq!(map.get(&OsString::from("XCURSOR_THEME")), Some(&Some(OsString::from("Adwaita"))));
    }
}
