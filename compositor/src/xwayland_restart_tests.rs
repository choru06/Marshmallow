// SPDX-License-Identifier: GPL-3.0-or-later

use super::*;
use std::thread;

// Auto-selected DISPLAY is handed to the shell only once. A lower-numbered
// display becoming free must not move the satellite away from that shell.
#[test]
fn automatic_restart_keeps_the_display_already_given_to_the_shell() {
    check_display_sequence("continuity", false);
}

#[test]
fn temporary_fallback_does_not_replace_the_original_display_preference() {
    check_display_sequence("fallback", true);
}

fn check_display_sequence(tag: &str, temporarily_busy: bool) {
    // A private directory of ordinary files represents both namespaces.
    // Neither the real X11 sockets nor the real locks participate.
    let dir = std::env::temp_dir().join(format!("marshmallow-x11-{tag}-{}", std::process::id()));
    fs::create_dir(&dir).expect("fresh display fixture");
    let lower = dir.join("X1");
    let original = dir.join(".X2-lock");
    fs::write(&lower, b"occupied").expect("represent existing display");
    let config = XWaylandConfig {
        enabled: true,
        binary: "/bin/sh".into(),
        display: None,
        max_restarts: 2,
    };
    let mut supervisor = XWaylandSupervisor::start_in(
        config,
        "wayland-test".into(),
        Some(vec!["-c".into(), "exit 1".into()]),
        &dir,
        &dir,
    )
    .expect("start harmless satellite stand-in");
    let mut now = Instant::now();
    assert_eq!(
        supervisor.poll_in(now, &dir, &dir),
        Some(Event::Started(":2".into()))
    );
    let shell_display = supervisor
        .display_name()
        .expect("initial DISPLAY")
        .to_owned();

    let restart = |sup: &mut XWaylandSupervisor, now: &mut Instant, delay| {
        let deadline = Instant::now() + Duration::from_secs(5);
        loop {
            if let Some(event) = sup.poll_in(*now, &dir, &dir) {
                assert_eq!(
                    event,
                    Event::Exited {
                        code: Some(1),
                        will_restart: true
                    }
                );
                break;
            }
            assert!(Instant::now() < deadline, "stand-in did not exit");
            thread::sleep(Duration::from_millis(10));
        }
        assert_eq!(sup.display_name(), None);
        *now += Duration::from_secs(delay);
        sup.poll_in(*now, &dir, &dir)
    };

    if temporarily_busy {
        fs::write(&original, b"occupied").expect("represent busy original display");
        assert_eq!(
            restart(&mut supervisor, &mut now, 1),
            Some(Event::Started(":3".into()))
        );
        assert_eq!(
            fs::read(&original).expect("existing lock untouched"),
            b"occupied"
        );
        fs::remove_file(&original).expect("release original display");
    }
    fs::remove_file(&lower).expect("release unrelated lower display");
    let delay = if temporarily_busy { 2 } else { 1 };
    let event = restart(&mut supervisor, &mut now, delay);
    fs::remove_dir(&dir).expect("empty fixture");
    assert_eq!(event, Some(Event::Started(shell_display.clone())));
    assert_eq!(supervisor.display_name(), Some(shell_display.as_str()));
}
