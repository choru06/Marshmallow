// SPDX-License-Identifier: GPL-3.0-or-later
//! Inspection must not require a display or launch configured programs.
use std::{fs, path::PathBuf, process::{Command, Output}, sync::atomic::{AtomicU32, Ordering}};

struct Fixture(PathBuf);
impl Fixture {
    fn new() -> Self {
        static NEXT: AtomicU32 = AtomicU32::new(0);
        let path = std::env::temp_dir().join(format!("mm-config-cli-{}-{}", std::process::id(), NEXT.fetch_add(1, Ordering::Relaxed)));
        fs::create_dir(&path).unwrap();
        Self(path)
    }
    fn inspect(&self, args: &[&str]) -> Output {
        Command::new(env!("CARGO_BIN_EXE_marshmallow-compositor"))
            .args(args)
            .env("XDG_CONFIG_HOME", &self.0)
            .env_remove("DISPLAY")
            .env_remove("WAYLAND_DISPLAY")
            .env_remove("XDG_RUNTIME_DIR")
            .output().unwrap()
    }
}
impl Drop for Fixture {
    fn drop(&mut self) { let _ = fs::remove_dir_all(&self.0); }
}

#[test]
fn inspection_works_without_display_and_lists_effective_custom_keys_only() {
    let fixture = Fixture::new();
    let config = fixture.0.join("custom.toml");
    fs::write(&config, r#"
        default_bindings = false
        autostart = [["private-autostart"]]
        [[binding]]
        keys = "Super+Alt+T"
        action = "tile-visible"
        [[binding]]
        keys = "Alt+F1"
        action = "spawn"
        command = ["private-command"]
    "#).unwrap();
    let path = config.to_str().unwrap();
    let check = fixture.inspect(&["--check-config", "--config", path]);
    assert!(check.status.success(), "{:?}", check.stderr);
    let list = fixture.inspect(&["--config", path, "--list-bindings"]);
    assert!(list.status.success(), "{:?}", list.stderr);
    assert_eq!(String::from_utf8(list.stdout).unwrap(), "keys\taction\nSuper+Alt+T\ttile-visible\nAlt+F1\tspawn\n");
}

#[test]
fn inspection_reports_invalid_or_explicit_missing_configuration_without_fallback() {
    let fixture = Fixture::new();
    let path = fixture.0.join("bad.toml");
    fs::write(&path, "unknown_setting = true").unwrap();
    for mode in ["--check-config", "--list-bindings"] {
        for path in [&path, &fixture.0.join("missing.toml")] {
            let output = fixture.inspect(&[mode, "--config", path.to_str().unwrap()]);
            assert!(!output.status.success());
            assert!(output.stdout.is_empty());
            assert!(!output.stderr.is_empty());
        }
    }
    let defaults = fixture.inspect(&["--list-bindings"]);
    assert!(defaults.status.success());
    assert!(String::from_utf8(defaults.stdout).unwrap().contains("Super+Alt+T\ttile-visible"));
}
