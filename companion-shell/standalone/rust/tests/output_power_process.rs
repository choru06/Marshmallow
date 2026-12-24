// SPDX-License-Identifier: MIT
//! The real `--output-power` process without any compositor: it must answer
//! once, quickly, with a failure the shell can show, and never hang.
use serde_json::Value;
use std::{env, fs, process::Command, time::{Duration, Instant}};

#[test]
fn without_a_display_the_request_fails_once_and_promptly() {
    let root = env::temp_dir().join(format!("mm-output-power-{}", std::process::id()));
    let _ = fs::remove_dir_all(&root);
    fs::create_dir_all(&root).unwrap();
    for mode in ["off", "on"] {
        let started = Instant::now();
        let output = Command::new(env!("CARGO_BIN_EXE_marshmallow-daemon"))
            .args(["--output-power", mode])
            .env_remove("WAYLAND_SOCKET")
            .env("XDG_RUNTIME_DIR", &root)
            .env("WAYLAND_DISPLAY", root.join("no-compositor"))
            .output().unwrap();
        assert!(started.elapsed() < Duration::from_secs(10));
        assert_eq!(output.status.code(), Some(1), "{output:?}");
        let lines: Vec<&str> = std::str::from_utf8(&output.stdout).unwrap().lines().collect();
        assert_eq!(lines.len(), 1, "{output:?}");
        let reply: Value = serde_json::from_str(lines[0]).unwrap();
        assert_eq!(reply["kind"], "output-power");
        assert_eq!(reply["mode"], mode);
        assert_eq!(reply["ok"], false);
        assert_eq!(reply["error"], "no-display");
    }
    for args in [&["--output-power"][..], &["--output-power", "standby"][..], &["--output-power", "off", "DP-1"][..]] {
        let output = Command::new(env!("CARGO_BIN_EXE_marshmallow-daemon")).args(args)
            .env("WAYLAND_DISPLAY", root.join("no-compositor")).output().unwrap();
        assert_eq!(output.status.code(), Some(2), "{args:?}");
        assert!(output.stdout.is_empty());
    }
    let _ = fs::remove_dir_all(&root);
}
