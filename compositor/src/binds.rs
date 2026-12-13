// SPDX-License-Identifier: GPL-3.0-or-later
//! The `binds` IPC reply: the keybindings the running compositor matches now.
//!
//! It is built from the merged list the key filter consults, so it follows
//! `default_bindings`, every `[[binding]]` and each reload:
//!
//! ```json
//! {"ok":true,"binds":[
//!   {"keys":"Super+Q","action":"close","default":true},
//!   {"keys":"Super+A","action":"spawn","shell":"toggleApps","default":false}],
//!  "super_tap":{"action":"spawn","shell":"toggleApps"}}
//! ```
//!
//! * `keys` is the spelling `config::parse_combo` reads back unchanged.
//! * `action` is the name a `[[binding]]` uses; a command is only `spawn`.
//! * `shell` is present only for a command that is exactly the companion
//!   shell's own IPC call, and holds the called function with at most one
//!   plain word of argument. No other part of a command is ever reported.
//! * `default` tells whether the binding equals a built-in one.
//! * `super_tap` is `null` unless `super_tap_command` is set.
//!
//! Rows keep the order of the merged list (built-in bindings first, then the
//! user's, a redeclared key moving to its last declaration).

use smithay::input::keyboard::xkb;

use crate::config::{Action, Config, KeyCombo};
use crate::ipc::json_escape;
use crate::wm::geometry::SnapSide;

/// The shell's IPC target in `qs ipc call marshmallow FUNCTION`.
const SHELL_TARGET: &str = "marshmallow";
/// The function and at most one argument, each a short plain word.
const MAX_SHELL_WORDS: usize = 2;
const MAX_SHELL_WORD_BYTES: usize = 32;

/// One live keybinding as the reply lists it.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct BindSnapshot {
    pub keys: String,
    pub action: String,
    pub shell: Option<String>,
    pub built_in: bool,
}

/// What a tap on Super alone runs, when `super_tap_command` is set.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SuperTapSnapshot {
    pub shell: Option<String>,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct BindsSnapshot {
    pub binds: Vec<BindSnapshot>,
    pub super_tap: Option<SuperTapSnapshot>,
}

impl BindsSnapshot {
    pub fn of(config: &Config) -> Self {
        let built_in = Config::default().bindings;
        let binds = config
            .bindings
            .iter()
            .map(|binding| BindSnapshot {
                keys: format_combo(&binding.combo),
                action: action_name(config, &binding.action),
                shell: match &binding.action {
                    Action::Spawn(argv) => shell_call(argv),
                    _ => None,
                },
                built_in: built_in.contains(binding),
            })
            .collect();
        let super_tap = config
            .super_tap_command
            .as_deref()
            .map(|argv| SuperTapSnapshot {
                shell: shell_call(argv),
            });
        Self { binds, super_tap }
    }

    pub fn to_json(&self) -> String {
        let mut json = String::from("{\"ok\":true,\"binds\":[");
        for (index, bind) in self.binds.iter().enumerate() {
            if index != 0 {
                json.push(',');
            }
            json.push_str("{\"keys\":");
            json.push_str(&json_escape(&bind.keys));
            json.push_str(",\"action\":");
            json.push_str(&json_escape(&bind.action));
            push_shell(&mut json, bind.shell.as_deref());
            json.push_str(if bind.built_in {
                ",\"default\":true}"
            } else {
                ",\"default\":false}"
            });
        }
        json.push_str("],\"super_tap\":");
        match &self.super_tap {
            Some(tap) => {
                json.push_str("{\"action\":\"spawn\"");
                push_shell(&mut json, tap.shell.as_deref());
                json.push('}');
            }
            None => json.push_str("null"),
        }
        json.push('}');
        json
    }
}

fn push_shell(json: &mut String, shell: Option<&str>) {
    if let Some(shell) = shell {
        json.push_str(",\"shell\":");
        json.push_str(&json_escape(shell));
    }
}

/// `Super+Ctrl+Alt+Shift+Key`, the same text `--list-bindings` prints.
pub fn format_combo(combo: &KeyCombo) -> String {
    let modifiers = combo.modifiers;
    join_keys(
        [
            modifiers.logo,
            modifiers.ctrl,
            modifiers.alt,
            modifiers.shift,
        ],
        xkb::keysym_get_name(combo.keysym),
    )
}

fn join_keys(held: [bool; 4], mut key: String) -> String {
    // A lone letter is shown as its key cap; the parser reads either case.
    if key.len() == 1 {
        key.make_ascii_uppercase();
    }
    let mut keys = String::new();
    for (held, name) in held.into_iter().zip(["Super", "Ctrl", "Alt", "Shift"]) {
        if held {
            keys.push_str(name);
            keys.push('+');
        }
    }
    keys.push_str(&key);
    keys
}

/// The `[[binding]]` action name; a snap zone keeps the name the config gave it.
pub fn action_name(config: &Config, action: &Action) -> String {
    if let Action::Snap(SnapSide::Zone(zone)) = action {
        if let Some((name, _)) = config.snap_zones.iter().find(|(_, value)| *value == zone) {
            return format!("snap-zone-{name}");
        }
    }
    action.name()
}

/// The function a command calls when it is exactly the companion shell's IPC
/// form, `qs ipc [--path FILE] call marshmallow FUNCTION [ARGUMENT]`.
///
/// Only short plain words after the target are returned, never a path, an
/// option or the program: any other command stays an anonymous `spawn`.
fn shell_call(argv: &[String]) -> Option<String> {
    let mut words = argv.iter().map(String::as_str);
    let program = words.next()?;
    if !matches!(program.rsplit('/').next(), Some("qs" | "quickshell")) {
        return None;
    }
    if words.next()? != "ipc" {
        return None;
    }
    let mut word = words.next()?;
    // Generated profiles name their own shell file; the path is not reported.
    if matches!(word, "--path" | "-p") {
        words.next()?;
        word = words.next()?;
    }
    if word != "call" || words.next()? != SHELL_TARGET {
        return None;
    }
    let call: Vec<&str> = words.collect();
    let plain = |word: &&str| {
        word.len() <= MAX_SHELL_WORD_BYTES
            && word.starts_with(|first: char| first.is_ascii_alphabetic())
            && word
                .bytes()
                .all(|byte| byte.is_ascii_alphanumeric() || matches!(byte, b'-' | b'_'))
    };
    if call.is_empty() || call.len() > MAX_SHELL_WORDS || !call.iter().all(plain) {
        return None;
    }
    Some(call.join(" "))
}

#[cfg(test)]
mod tests {
    #![allow(clippy::expect_used, clippy::unwrap_used)]

    use super::*;
    use crate::config::{self, Binding, Modifiers};
    use crate::ipc::IpcRequest;
    use crate::test_support::TestServer;
    use smithay::input::keyboard::Keysym;
    use std::time::{Duration, Instant};

    const CUSTOM: &str = r#"
        super_tap_command = ["qs", "ipc", "--path", "/opt/marshmallow/shell.qml", "call", "marshmallow", "toggleApps"]
        snap_group_profiles = ["work_1"]

        [snap_zones]
        reading = [0, 0, 6000, 10000]

        [[binding]]
        keys = "win+shift+s"
        action = "spawn"
        command = ["/usr/bin/qs", "ipc", "call", "marshmallow", "capture", "region"]

        [[binding]]
        keys = "Control+Alt+Delete"
        action = "spawn"
        command = ["private-program", "--token", "private-argument"]

        [[binding]]
        keys = "Mod1+F3"
        action = "switch-keyboard-layout"
        allow_when_locked = true

        [[binding]]
        keys = "Super+Alt+Z"
        action = "snap-zone-reading"

        [[binding]]
        keys = "XF86AudioRaiseVolume"
        action = "snap-grid-1-3-2-2"

        [[binding]]
        keys = "Shift+Page_Down"
        action = "snap-group-save-profile-work_1"

        [[binding]]
        keys = "Super+Q"
        action = "minimize"
    "#;

    fn argv(words: &[&str]) -> Vec<String> {
        words.iter().map(|word| (*word).to_owned()).collect()
    }

    fn row<'a>(snapshot: &'a BindsSnapshot, keys: &str) -> &'a BindSnapshot {
        snapshot
            .binds
            .iter()
            .find(|bind| bind.keys == keys)
            .unwrap_or_else(|| panic!("no {keys} row"))
    }

    /// `parse(format(binding)) == binding`, for the key and for the action.
    fn assert_round_trip(config: &Config) {
        let snapshot = BindsSnapshot::of(config);
        assert_eq!(snapshot.binds.len(), config.bindings.len());
        for (bind, binding) in snapshot.binds.iter().zip(&config.bindings) {
            assert_eq!(
                config::parse_combo(&bind.keys).unwrap(),
                binding.combo,
                "{}",
                bind.keys
            );
            match &binding.action {
                Action::Spawn(_) => assert_eq!(bind.action, "spawn"),
                action => assert_eq!(
                    &config::parse_action_name(&bind.action, &config.snap_zones).unwrap(),
                    action,
                    "{}",
                    bind.action
                ),
            }
        }
        // The same rows, in the same order and spelling, as `--list-bindings`.
        let listed: Vec<String> = snapshot
            .binds
            .iter()
            .map(|bind| format!("{}\t{}", bind.keys, bind.action))
            .collect();
        let report = config::binding_report(config);
        assert_eq!(listed, report.lines().skip(1).collect::<Vec<_>>());
    }

    #[test]
    fn every_default_binding_round_trips_through_the_config_parser() {
        let config = Config::default();
        assert!(config.bindings.len() > 100);
        assert_round_trip(&config);
        let snapshot = BindsSnapshot::of(&config);
        assert!(snapshot
            .binds
            .iter()
            .all(|bind| bind.built_in && bind.shell.is_none()));
        assert_eq!(snapshot.super_tap, None);
        assert_eq!(row(&snapshot, "Super+Q").action, "close");
        assert_eq!(
            row(&snapshot, "Super+space").action,
            "switch-keyboard-layout"
        );
        // xkbcommon names Page Up "Prior"; the parser reads both spellings.
        assert_eq!(
            row(&snapshot, "Super+Shift+Prior").action,
            "move-follow-previous"
        );
        assert_eq!(
            row(&snapshot, "Super+Ctrl+Shift+9").action,
            "move-follow-workspace-9"
        );
        // The built-in terminal command is a command like any other.
        assert_eq!(row(&snapshot, "Super+Return").action, "spawn");
    }

    #[test]
    fn custom_bindings_round_trip_and_are_told_apart_from_built_in_ones() {
        let config = config::parse(CUSTOM).unwrap();
        assert_round_trip(&config);
        let snapshot = BindsSnapshot::of(&config);
        let capture = row(&snapshot, "Super+Shift+S");
        assert_eq!(
            (
                capture.action.as_str(),
                capture.shell.as_deref(),
                capture.built_in
            ),
            ("spawn", Some("capture region"), false)
        );
        let layout = row(&snapshot, "Alt+F3");
        assert_eq!(
            (layout.action.as_str(), layout.built_in),
            ("switch-keyboard-layout", false)
        );
        assert_eq!(row(&snapshot, "Super+Alt+Z").action, "snap-zone-reading");
        assert_eq!(
            row(&snapshot, "XF86AudioRaiseVolume").action,
            "snap-grid-1-3-2-2"
        );
        assert_eq!(
            row(&snapshot, "Shift+Next").action,
            "snap-group-save-profile-work_1"
        );
        // A redeclared built-in key reports the user's action, once, at its new place.
        let close = row(&snapshot, "Super+Q");
        assert_eq!((close.action.as_str(), close.built_in), ("minimize", false));
        assert_eq!(
            snapshot
                .binds
                .iter()
                .filter(|bind| bind.keys == "Super+Q")
                .count(),
            1
        );
        assert_eq!(
            snapshot.binds.last().map(|bind| bind.keys.as_str()),
            Some("Super+Q")
        );
        assert!(row(&snapshot, "Super+F").built_in);
        assert_eq!(
            snapshot.super_tap,
            Some(SuperTapSnapshot {
                shell: Some("toggleApps".into())
            })
        );

        // A user binding equal to a built-in one is still that built-in binding.
        let same = config::parse("default_bindings = false\n[[binding]]\nkeys = \"Super+F\"\naction = \"toggle-fullscreen\"").unwrap();
        assert_eq!(
            BindsSnapshot::of(&same).binds,
            vec![BindSnapshot {
                keys: "Super+F".into(),
                action: "toggle-fullscreen".into(),
                shell: None,
                built_in: true,
            }]
        );
    }

    #[test]
    fn keys_without_a_plain_name_still_round_trip() {
        let mut config = Config::default();
        config.bindings = ['一', 'é', 'я', '1', '/']
            .into_iter()
            .map(|character| Binding {
                combo: KeyCombo {
                    modifiers: Modifiers {
                        ctrl: true,
                        shift: true,
                        ..Modifiers::default()
                    },
                    keysym: Keysym::from_char(character),
                },
                action: Action::Quit,
                allow_when_locked: false,
            })
            .collect();
        assert_round_trip(&config);
        assert_eq!(
            join_keys([true, true, true, true], "q".into()),
            "Super+Ctrl+Alt+Shift+Q"
        );
        assert_eq!(
            join_keys([false, false, true, false], "grave".into()),
            "Alt+grave"
        );
        assert_eq!(join_keys([false; 4], "Print".into()), "Print");
        assert_eq!(join_keys([false, true, false, false], "é".into()), "Ctrl+é");
    }

    #[test]
    fn a_command_is_never_reported_beyond_the_shell_call_it_makes() {
        let config = config::parse(CUSTOM).unwrap();
        let snapshot = BindsSnapshot::of(&config);
        let private = row(&snapshot, "Ctrl+Alt+Delete");
        assert_eq!(
            (private.action.as_str(), private.shell.as_deref()),
            ("spawn", None)
        );
        let json = snapshot.to_json();
        for hidden in [
            "private",
            "token",
            "/opt/marshmallow",
            "shell.qml",
            "/usr/bin",
            "kitty",
            "command",
        ] {
            assert!(!json.contains(hidden), "{hidden} leaked: {json}");
        }

        for (words, expected) in [
            (
                &["qs", "ipc", "call", "marshmallow", "toggleApps"][..],
                Some("toggleApps"),
            ),
            (
                &[
                    "quickshell",
                    "ipc",
                    "-p",
                    "/a/shell.qml",
                    "call",
                    "marshmallow",
                    "switcher",
                    "next",
                ][..],
                Some("switcher next"),
            ),
            (
                &[
                    "/usr/local/bin/qs",
                    "ipc",
                    "--path",
                    "x",
                    "call",
                    "marshmallow",
                    "lock_screen-2",
                ][..],
                Some("lock_screen-2"),
            ),
            // Anything that is not exactly that form stays anonymous.
            (&["qs", "ipc", "call", "marshmallow"][..], None),
            (&["qs", "ipc", "call", "other", "toggleApps"][..], None),
            (&["qs", "ipc", "show"][..], None),
            (&["qs", "ipc", "--path"][..], None),
            (
                &[
                    "qs",
                    "ipc",
                    "--path",
                    "x",
                    "--path",
                    "y",
                    "call",
                    "marshmallow",
                    "toggleApps",
                ][..],
                None,
            ),
            (
                &["qs", "msg", "call", "marshmallow", "toggleApps"][..],
                None,
            ),
            (
                &["sh", "-c", "qs ipc call marshmallow toggleApps"][..],
                None,
            ),
            (
                &["env", "qs", "ipc", "call", "marshmallow", "toggleApps"][..],
                None,
            ),
            (
                &["qs-wrapper", "ipc", "call", "marshmallow", "toggleApps"][..],
                None,
            ),
            (
                &[
                    "qs",
                    "ipc",
                    "call",
                    "marshmallow",
                    "gesture",
                    "apps",
                    "DP-1",
                ][..],
                None,
            ),
            (
                &["qs", "ipc", "call", "marshmallow", "say", "two words"][..],
                None,
            ),
            (
                &["qs", "ipc", "call", "marshmallow", "open", "/etc/passwd"][..],
                None,
            ),
            (
                &["qs", "ipc", "call", "marshmallow", "open", "--flag"][..],
                None,
            ),
            (
                &["qs", "ipc", "call", "marshmallow", "open", "a=b"][..],
                None,
            ),
            (&["qs", "ipc", "call", "marshmallow", "9lives"][..], None),
            (&["qs", "ipc", "call", "marshmallow", ""][..], None),
            (&["qs", "ipc", "call", "marshmallow", "한글"][..], None),
            (
                &[
                    "qs",
                    "ipc",
                    "call",
                    "marshmallow",
                    "abcdefghijklmnopqrstuvwxyzabcdefg",
                ][..],
                None,
            ),
            (&["qs"][..], None),
        ] {
            assert_eq!(shell_call(&argv(words)).as_deref(), expected, "{words:?}");
        }
        assert_eq!(shell_call(&[]), None);
        let longest = "a".repeat(MAX_SHELL_WORD_BYTES);
        assert_eq!(
            shell_call(&argv(&[
                "qs",
                "ipc",
                "call",
                "marshmallow",
                longest.as_str()
            ])),
            Some(longest)
        );
    }

    #[test]
    fn json_is_one_escaped_object_in_binding_order() {
        let snapshot = BindsSnapshot {
            binds: vec![
                BindSnapshot {
                    keys: "Super+Q".into(),
                    action: "close".into(),
                    shell: None,
                    built_in: true,
                },
                BindSnapshot {
                    keys: "Alt+\"\\\n".into(),
                    action: "spawn".into(),
                    shell: Some("capture region".into()),
                    built_in: false,
                },
            ],
            super_tap: Some(SuperTapSnapshot { shell: None }),
        };
        assert_eq!(
            snapshot.to_json(),
            concat!(
                r#"{"ok":true,"binds":[{"keys":"Super+Q","action":"close","default":true},"#,
                r#"{"keys":"Alt+\"\\\n","action":"spawn","shell":"capture region","default":false}],"#,
                r#""super_tap":{"action":"spawn"}}"#
            )
        );
        let empty = BindsSnapshot {
            binds: Vec::new(),
            super_tap: None,
        };
        assert_eq!(
            empty.to_json(),
            r#"{"ok":true,"binds":[],"super_tap":null}"#
        );
        let tapped = BindsSnapshot {
            binds: Vec::new(),
            super_tap: Some(SuperTapSnapshot {
                shell: Some("toggleApps".into()),
            }),
        };
        assert_eq!(
            tapped.to_json(),
            r#"{"ok":true,"binds":[],"super_tap":{"action":"spawn","shell":"toggleApps"}}"#
        );

        let defaults = BindsSnapshot::of(&Config::default()).to_json();
        assert!(defaults.starts_with(r#"{"ok":true,"binds":[{"keys":"Super+Q","action":"close","default":true},{"keys":"Print","action":"screenshot","default":true},"#), "{defaults}");
        assert!(defaults.ends_with(r#"{"keys":"Super+Ctrl+Shift+9","action":"move-follow-workspace-9","default":true}],"super_tap":null}"#), "{defaults}");
        assert!(defaults.len() < crate::ipc::MAX_RESPONSE_BYTES / 8);
        assert_eq!(defaults, BindsSnapshot::of(&Config::default()).to_json());
    }

    struct ConfigFile(std::path::PathBuf);

    impl ConfigFile {
        fn new(text: &str) -> Self {
            static NEXT: std::sync::atomic::AtomicUsize = std::sync::atomic::AtomicUsize::new(0);
            let directory = std::env::temp_dir().join(format!(
                "mm-binds-{}-{}",
                std::process::id(),
                NEXT.fetch_add(1, std::sync::atomic::Ordering::Relaxed)
            ));
            std::fs::create_dir(&directory).unwrap();
            std::fs::write(directory.join("compositor.toml"), text).unwrap();
            Self(directory)
        }
    }

    impl Drop for ConfigFile {
        fn drop(&mut self) {
            let _ = std::fs::remove_dir_all(&self.0);
        }
    }

    #[test]
    fn the_request_follows_a_reload_and_is_answered_while_locked() {
        let mut server = TestServer::new();
        let before = server.state.handle_ipc_request(IpcRequest::Binds);
        assert_eq!(before, BindsSnapshot::of(&Config::default()).to_json());

        let file = ConfigFile::new(
            "default_bindings = false\nsuper_tap_command = [\"true\"]\n\
             [[binding]]\nkeys = \"Alt+F3\"\naction = \"switch-keyboard-layout\"\n",
        );
        server.state.config_path = Some(file.0.join("compositor.toml"));
        let reply = server.state.handle_ipc_request(IpcRequest::Reload);
        assert!(reply.contains("\"ok\":true"), "{reply}");
        let expected = concat!(
            r#"{"ok":true,"binds":[{"keys":"Alt+F3","action":"switch-keyboard-layout","default":false}],"#,
            r#""super_tap":{"action":"spawn"}}"#
        );
        let deadline = Instant::now() + Duration::from_secs(5);
        while server.state.handle_ipc_request(IpcRequest::Binds) != expected {
            assert!(
                Instant::now() < deadline,
                "the reload never reached the binds reply"
            );
            server.pump();
        }

        // Like `status`, the list is read-only and stays available on the lock screen.
        let mut locker = server.connect();
        let _lock = locker
            .data
            .lock_manager
            .as_ref()
            .unwrap()
            .lock(&locker.queue.handle(), ());
        server.roundtrip(&mut locker);
        assert!(server.state.lock.is_locked());
        assert_eq!(server.state.handle_ipc_request(IpcRequest::Binds), expected);
        let refused = server
            .state
            .handle_ipc_request(IpcRequest::Action("close".into()));
        assert!(refused.contains("\"ok\":false"), "{refused}");
    }
}
