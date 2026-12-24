// SPDX-License-Identifier: MIT
use super::*;

fn row(id: &str, locked: bool) -> Collection { Collection { id: id.into(), label: label("", id), locked } }

#[test]
fn only_collection_paths_of_the_service_are_accepted() {
    assert_eq!(collection_id("/org/freedesktop/secrets/collection/login"), Some("login"));
    assert_eq!(collection_id("/org/freedesktop/secrets/collection/Default_5fkeyring"), Some("Default_5fkeyring"));
    for bad in ["/org/freedesktop/secrets/collection/", "/org/freedesktop/secrets/collection/a/b", "/org/freedesktop/secrets/aliases/default",
                "/org/freedesktop/secrets/collection/로그인", "/org/freedesktop/secrets/collection/a-b", "/", "login"] {
        assert_eq!(collection_id(bad), None, "{bad}");
    }
    assert!(valid_id(&"a".repeat(255)) && !valid_id(&"a".repeat(256)) && !valid_id(""));
}

#[test]
fn labels_are_display_text_only() {
    assert_eq!(label("  로그인\u{202e} ", "login"), "로그인");
    assert_eq!(label("\u{200b}\u{feff}", "login"), "login");
    assert_eq!(label(&"가".repeat(200), "login").chars().count(), 128);
}

#[test]
fn the_default_collection_decides_locked_or_open() {
    let rows = [row("login", true), row("session", false)];
    let locked = status(&rows, Some("login"));
    assert_eq!((locked["state"].as_str(), locked["default"].as_str()), (Some("locked"), Some("login")));
    assert_eq!(locked["collections"], json!([
        {"id": "login", "label": "login", "locked": true, "default": true},
        {"id": "session", "label": "session", "locked": false, "default": false}]));
    assert_eq!(status(&rows, Some("session"))["state"], "unlocked");
    // No default alias, or one naming a collection that is not listed.
    for default in [None, Some("other")] {
        let value = status(&rows, default);
        assert!(value["state"] == "no-default" && value["default"].is_null(), "{default:?}");
        assert!(value["collections"].as_array().unwrap().iter().all(|row| row["default"] == false));
    }
    assert_eq!(status(&[], None), json!({"state": "no-default", "default": null, "collections": []}));
}

#[test]
fn a_missing_service_is_not_a_locked_one() {
    assert_eq!(absent(true), json!({"state": "absent", "default": null, "collections": [], "activatable": true}));
    assert_eq!(absent(false)["state"], "absent");
    assert_ne!(absent(false)["state"], status(&[row("login", true)], Some("login"))["state"]);
}

#[test]
fn an_unknown_collection_is_refused_before_the_bus() {
    for bad in ["", "../login", "a/b", "login\n", "로그인"] {
        assert_eq!(keyring_lock(bad).unwrap_err().code, "keyring-collection", "{bad:?}");
    }
}

#[test]
fn item_requests_are_refused_before_the_bus_or_stdin() {
    for bad in ["", "Rdp", "-x", "--confirm", "rdp--x", "로그인"] {
        assert_eq!(keyring_items(Some(bad)).unwrap_err().code, "keyring-purpose", "{bad:?}");
        assert_eq!(keyring_store(bad, "RDP", false).unwrap_err().code, "keyring-purpose", "{bad:?}");
        assert_eq!(keyring_delete_purpose(bad).unwrap_err().code, "keyring-purpose", "{bad:?}");
    }
    for bad in ["", " RDP", "--replace", "a\u{202e}b"] {
        assert_eq!(keyring_store("rdp", bad, true).unwrap_err().code, "keyring-label", "{bad:?}");
    }
    for bad in ["", "login", "login/", "../login/1", "login/1/2", "/org/freedesktop/secrets/collection/login/1"] {
        assert_eq!(keyring_delete(bad).unwrap_err().code, "keyring-item", "{bad:?}");
    }
}
