// SPDX-License-Identifier: MIT
use super::*;

fn on() -> Control { Control { mode: Some(Mode::On), failed: false } }
fn off() -> Control { Control { mode: Some(Mode::Off), failed: false } }
fn failed() -> Control { Control { mode: Some(Mode::On), failed: true } }
fn silent() -> Control { Control::default() }

#[test]
fn only_fixed_mode_words_are_accepted() {
    assert_eq!(Mode::parse("off"), Some(Mode::Off));
    assert_eq!(Mode::parse("on"), Some(Mode::On));
    for word in ["", "Off", "standby", "0", "off ", "--off"] {
        assert_eq!(Mode::parse(word), None, "{word:?}");
    }
}

#[test]
fn unchanged_failed_and_unreported_outputs_are_not_requested() {
    let controls = [on(), off(), failed(), silent()];
    assert_eq!(pending(Mode::Off, &controls), vec![true, false, false, false]);
    assert_eq!(pending(Mode::On, &controls), vec![false, true, false, false]);
    assert!(pending(Mode::Off, &[]).is_empty());
}

#[test]
fn every_output_must_confirm_the_target_mode() {
    let done = |controls: Vec<Control>, requested: Vec<bool>| record(Mode::Off, &Outcome::Done { controls, requested });
    let all = done(vec![off(), off()], vec![true, false]);
    assert_eq!(all["ok"], true);
    assert_eq!(all["kind"], "output-power");
    assert_eq!(all["mode"], "off");
    assert_eq!(all["outputs"], 2);
    assert_eq!(all["changed"], 1);
    assert_eq!(all["failed"], 0);
    assert!(all.get("error").is_none());

    // A head that refused or never reported is not "off": the shell must not
    // claim the screen is dark while one stays lit.
    let partial = done(vec![off(), failed()], vec![true, false]);
    assert_eq!(partial["ok"], false);
    assert_eq!(partial["error"], "failed");
    assert_eq!(partial["failed"], 1);
    let unreported = done(vec![off(), silent()], vec![true, false]);
    assert_eq!(unreported["ok"], false);
    // Requested but the compositor kept the old mode (no confirmation).
    let kept = done(vec![on()], vec![true]);
    assert_eq!(kept["ok"], false);
    assert_eq!(kept["changed"], 0);

    let none = done(vec![], vec![]);
    assert_eq!(none["ok"], false);
    assert_eq!(none["error"], "no-outputs");
}

#[test]
fn missing_protocol_and_display_are_distinct_errors() {
    for (outcome, error) in [(Outcome::NoDisplay, "no-display"), (Outcome::Unavailable, "unavailable"),
                             (Outcome::TooMany, "too-many-outputs")] {
        let value = record(Mode::On, &outcome);
        assert_eq!(value["ok"], false);
        assert_eq!(value["error"], error);
        assert_eq!(value["mode"], "on");
        assert_eq!(value["version"], 1);
        assert!(value.get("outputs").is_none());
    }
}

#[test]
fn malformed_arguments_exit_with_usage_code() {
    fn sink(_: &Value) -> io::Result<()> { panic!("no reply for malformed arguments") }
    for args in [vec![], vec!["dim"], vec!["off", "DP-1"]] {
        let args: Vec<String> = args.into_iter().map(str::to_owned).collect();
        assert_eq!(run(&args, sink).unwrap(), 2);
    }
}
