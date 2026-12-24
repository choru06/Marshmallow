// SPDX-License-Identifier: MIT
// Switching user: which display manager route is accepted, what --check
// reports, and that no session helper can end, kill or activate a session
// other than the caller's own. Nothing here talks to a display manager.
use super::*;

const GDM_XML: &str = r#"<!DOCTYPE node PUBLIC "-//freedesktop//DTD D-BUS Object Introspection 1.0//EN"
"http://www.freedesktop.org/standards/dbus/1.0/introspect.dtd">
<node>
  <interface name="org.freedesktop.DBus.Introspectable"><method name="Introspect"><arg type="s" direction="out"/></method></interface>
  <interface name="org.gnome.DisplayManager.LocalDisplayFactory">
    <method name="CreateTransientDisplay"><arg name="id" direction="out" type="o"/></method>
  </interface>
</node>"#;

#[test]
fn only_gdms_own_factory_method_counts() {
    assert!(gdm_offers(GDM_XML));
    // The method under another interface, another method, or unreadable data is no route.
    assert!(!gdm_offers(&GDM_XML.replace("org.gnome.DisplayManager.LocalDisplayFactory", "org.example.Factory")));
    assert!(!gdm_offers(&GDM_XML.replace("CreateTransientDisplay", "CreateDisplay")));
    assert!(!gdm_offers(&GDM_XML.replace("</node>", "")));
    assert!(!gdm_offers(""));
    let padded = GDM_XML.replace("<node>", &format!("<node>{}", " ".repeat(MAX_INTROSPECTION)));
    assert!(!gdm_offers(&padded));
}

#[test]
fn only_an_announced_display_manager_seat_is_used() {
    for good in ["/org/freedesktop/DisplayManager/Seat0", "/org/freedesktop/DisplayManager/Seat12"] { assert!(seat_path(good), "{good}"); }
    for bad in ["", "/org/freedesktop/DisplayManager/Seat", "/org/freedesktop/DisplayManager/Seat0/", "/org/freedesktop/DisplayManager/Session0",
                "/org/freedesktop/DisplayManager/Seat-1", "/org/freedesktop/DisplayManager/Seat0x", "/org/freedesktop/login1/seat/seat0",
                "/org/freedesktop/DisplayManager/Seat12345678901"] {
        assert!(!seat_path(bad), "{bad}");
    }
}

#[test]
fn the_check_needs_a_local_session_and_a_route() {
    let gdm = Route::Gdm { owner: ":1.5".into() };
    let seat = Route::Seat { owner: ":1.6".into(), seat: "/org/freedesktop/DisplayManager/Seat0".into() };
    assert_eq!(offer(true, Some(&gdm), true), json!({"available": true, "manager": "gdm", "localSession": true, "locker": true}));
    assert_eq!(offer(true, Some(&seat), false)["manager"], "display-manager");
    // The shell may still lock itself first, so a missing locker alone does not hide the route.
    assert_eq!(offer(true, Some(&seat), false)["available"], true);
    assert_eq!(offer(false, Some(&gdm), true)["available"], false);
    assert_eq!(offer(true, None, true), json!({"available": false, "manager": null, "localSession": true, "locker": true}));
}

#[test]
fn a_route_is_the_same_only_with_the_same_owner_and_seat() {
    let seat = |owner: &str, path: &str| Route::Seat { owner: owner.into(), seat: path.into() };
    assert_eq!(seat(":1.6", "/org/freedesktop/DisplayManager/Seat0"), seat(":1.6", "/org/freedesktop/DisplayManager/Seat0"));
    assert_ne!(seat(":1.6", "/org/freedesktop/DisplayManager/Seat0"), seat(":1.7", "/org/freedesktop/DisplayManager/Seat0"));
    assert_ne!(seat(":1.6", "/org/freedesktop/DisplayManager/Seat0"), seat(":1.6", "/org/freedesktop/DisplayManager/Seat1"));
    assert_ne!(Route::Gdm { owner: ":1.6".into() }, Route::Gdm { owner: ":1.8".into() });
}

/// The session helpers never end, kill, lock or activate a session by any
/// route but the caller's own logout, and never ask logind to switch seats.
#[test]
fn no_session_helper_reaches_another_session() {
    let sources = [("session_actions.rs", include_str!("session_actions.rs")), ("session_end.rs", include_str!("session_end.rs")),
                   ("session_switch.rs", include_str!("session_switch.rs")), ("accounts.rs", include_str!("accounts.rs"))];
    for (file, source) in sources {
        for forbidden in ["\"ActivateSession", "\"Activate\"", "\"TerminateSession", "\"TerminateUser", "\"TerminateSeat", "\"KillSession",
                          "\"KillUser", "\"Kill\"", "\"LockSession", "\"LockSessions", "\"UnlockSession", "\"SwitchTo\"", "\"SwitchToUser",
                          "\"SwitchToGuest", "\"SetLockedHint", "loginctl"] {
            assert!(!source.contains(forbidden), "{file}: {forbidden}");
        }
    }
    // The one Terminate is the caller's own session in session_end.rs, after own_session().
    let terminates: Vec<&str> = sources.iter().filter(|(_, source)| source.contains("\"Terminate\"")).map(|(file, _)| *file).collect();
    assert_eq!(terminates, ["session_end.rs"]);
    let end = include_str!("session_end.rs");
    assert_eq!(end.matches("\"Terminate\"").count(), 1);
    let logout = &end[end.find("pub(super) fn confirmed_logout").unwrap()..];
    let (checked, terminated) = (logout.find("own_session(&facts, me, &announced())").unwrap(), logout.find("\"Terminate\"").unwrap());
    assert!(checked < terminated);
    assert!(logout.contains("Proxy::new(&conn, context.owner.as_str(), context.session.as_str(), LOGIN_SESSION)"));
    // Switching asks only the display manager for its login screen.
    let switch = include_str!("session_switch.rs");
    let requests: Vec<&str> = ["\"SwitchToGreeter\"", "GDM_METHOD, &()"].into_iter().filter(|call| switch.contains(call)).collect();
    assert_eq!(requests.len(), 2);
    assert!(!switch.contains("login1") && !switch.contains("call_with_flags"));
}
