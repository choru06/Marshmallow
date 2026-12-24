// SPDX-License-Identifier: MIT
use super::*;
use crate::output_control::{row, Outcome};
use std::path::PathBuf;

fn out(name: &str, rotation: &str) -> Output {
    row(name, Some(1.25), Some(rotation)).unwrap()
}

fn session(backend: &str) -> Session {
    Session { standalone: true, backend: backend.into(), wayland: true, hypr_format: String::new(), safe_mode: false }
}

/// A compositor double. A transform command changes the observed rotation
/// unless `stuck` is set.
struct Fake {
    outputs: Vec<Output>,
    managed: Option<PathBuf>,
    stuck: bool,
    runs: Vec<Vec<String>>,
}

impl Fake {
    fn new(outputs: Vec<Output>) -> Self {
        Self { outputs, managed: Some(PathBuf::from("/run/user/1000/marshmallow/control")), stuck: false, runs: Vec::new() }
    }
}

impl Host for Fake {
    fn outputs(&mut self, _: &str) -> Outcome<Vec<Output>> {
        Ok(self.outputs.clone())
    }
    fn run(&mut self, argv: &[String]) -> Outcome<String> {
        self.runs.push(argv.to_vec());
        let transform = argv.iter().position(|part| part == "--transform").and_then(|at| argv.get(at + 1));
        if let (false, Some(value)) = (self.stuck, transform) {
            let rotation = crate::output_control::ROTATIONS.iter().copied().find(|r| *r == value.as_str()).unwrap();
            self.outputs[0].rotation = rotation;
        }
        Ok(String::new())
    }
    fn pause(&mut self) {}
    fn managed(&mut self) -> Option<PathBuf> {
        self.managed.clone()
    }
}

fn free(_: &Path) -> io::Result<()> {
    Ok(())
}

#[test]
fn sensor_orientations_turn_content_upright() {
    assert_eq!(rotation_for("normal"), Some("normal"));
    assert_eq!(rotation_for("left-up"), Some("90"));
    assert_eq!(rotation_for("bottom-up"), Some("180"));
    assert_eq!(rotation_for("right-up"), Some("270"));
    // Flat on a table, or an unknown value: keep the current rotation.
    for value in ["undefined", "", "Normal", "up"] {
        assert_eq!(rotation_for(value), None, "{value}");
    }
}

#[test]
fn only_a_devices_own_panel_counts_as_built_in() {
    for name in ["eDP-1", "edp-2", "eDP", "LVDS-1", "DSI-1"] {
        assert!(is_builtin_panel(name), "{name}");
    }
    for name in ["DP-1", "HDMI-A-1", "eDPx", "DSI1", "Virtual-1", ""] {
        assert!(!is_builtin_panel(name), "{name}");
    }
}

#[test]
fn rotates_only_the_panel_when_it_is_the_one_output() {
    assert_eq!(decide(&[out("eDP-1", "normal")], "90"), Step::Rotate(out("eDP-1", "normal")));
    assert_eq!(decide(&[out("eDP-1", "90")], "90"), Step::Keep);
    assert_eq!(decide(&[out("HDMI-A-1", "normal")], "90"), Step::Skip("external-output"));
    assert_eq!(decide(&[out("eDP-1", "normal"), out("DP-1", "normal")], "90"), Step::Skip("several-outputs"));
    assert_eq!(decide(&[], "90"), Step::Skip("several-outputs"));
}

#[test]
fn turning_the_device_rotates_the_panel_with_the_compositors_command() {
    let mut host = Fake::new(vec![out("eDP-1", "normal")]);
    let result = attempt(&mut host, &session("marshmallow"), "270", free);
    assert_eq!(result, Attempt::Rotated("eDP-1".into()));
    assert_eq!(host.runs, vec![vec!["wlr-randr", "--output", "eDP-1", "--scale", "1.25", "--transform", "270"]]);
    assert_eq!(record(&result, "270").unwrap(),
               json!({"version":1,"kind":"auto-rotate","state":"rotated","output":"eDP-1","rotation":"270"}));

    // The same orientation again changes nothing and says nothing.
    let again = attempt(&mut host, &session("marshmallow"), "270", free);
    assert_eq!(again, Attempt::Unchanged);
    assert_eq!(host.runs.len(), 1);
    assert_eq!(record(&again, "270"), None);
}

#[test]
fn an_external_monitor_or_an_unmanaged_session_is_left_alone() {
    let mut docked = Fake::new(vec![out("eDP-1", "normal"), out("DP-1", "normal")]);
    assert_eq!(attempt(&mut docked, &session("marshmallow"), "90", free), Attempt::Skipped("several-outputs"));
    assert!(docked.runs.is_empty());

    let mut unmanaged = Fake::new(vec![out("eDP-1", "normal")]);
    unmanaged.managed = None;
    assert_eq!(attempt(&mut unmanaged, &session("marshmallow"), "90", free), Attempt::Skipped("unmanaged"));
    assert!(unmanaged.runs.is_empty());

    let mut other = Fake::new(vec![out("eDP-1", "normal")]);
    for session in [session("unknown"), Session { standalone: false, ..session("marshmallow") },
                    Session { wayland: false, ..session("marshmallow") }, session("hyprland")] {
        assert_eq!(attempt(&mut other, &session, "90", free), Attempt::Skipped("unsupported-session"));
    }
    assert!(other.runs.is_empty());
}

#[test]
fn a_manual_output_change_in_progress_is_not_overwritten() {
    let mut host = Fake::new(vec![out("eDP-1", "normal")]);
    let busy = attempt(&mut host, &session("marshmallow"), "90", |_| -> io::Result<()> {
        Err(io::Error::from(io::ErrorKind::WouldBlock))
    });
    assert_eq!(busy, Attempt::Busy);
    assert!(host.runs.is_empty());
    assert_eq!(record(&busy, "90"), None);
}

#[test]
fn an_unconfirmed_rotation_asks_for_the_previous_one_back() {
    let mut host = Fake::new(vec![out("eDP-1", "180")]);
    host.stuck = true;
    let result = attempt(&mut host, &session("marshmallow"), "90", free);
    assert_eq!(result, Attempt::Failed);
    assert_eq!(host.runs.last().unwrap(),
               &vec!["wlr-randr", "--output", "eDP-1", "--scale", "1.25", "--transform", "180"]);
    assert_eq!(record(&result, "90").unwrap()["state"], "failed");
}

#[test]
fn other_compositors_use_their_own_rotation_commands() {
    let mut niri = Fake::new(vec![out("eDP-1", "normal")]);
    niri.stuck = true;
    let _ = attempt(&mut niri, &session("niri"), "90", free);
    assert_eq!(niri.runs[1], vec!["niri", "msg", "output", "eDP-1", "transform", "90"]);
}

#[test]
fn the_shell_locks_and_unlocks_with_one_word_per_line() {
    assert_eq!(command("lock"), Some(true));
    assert_eq!(command("unlock\n"), Some(false));
    for line in ["", "LOCK", "lock now", " unlock", "1"] {
        assert_eq!(command(line), None, "{line}");
    }
}

#[test]
fn the_sensor_is_claimed_only_while_unlocked() {
    assert_eq!(sensor_state(false, false), "unavailable");
    assert_eq!(sensor_state(false, true), "unavailable");
    assert_eq!(sensor_state(true, true), "locked");
    assert_eq!(sensor_state(true, false), "watching");
}
