// SPDX-License-Identifier: MIT
// VPN profile parsing and NetworkManager reason mapping. Nothing here talks
// to a bus, starts nmcli or reads plugin folders.
use super::*;

const UUID: &str = "0b3e1c2a-1d2f-4e5a-8b6c-7d8e9f0a1b2c";

fn openvpn(id: &str) -> Profile {
    profile_from(Some("vpn"), Some(id), Some(UUID), None, Some("org.freedesktop.NetworkManager.openvpn")).unwrap()
}

#[test]
fn uuids_are_hex_and_never_options() {
    assert!(valid_uuid(UUID));
    assert!(valid_uuid("0B3E1C2A1D2F4E5A8B6C7D8E9F0A1B2C"), "NetworkManager also accepts ungrouped UUIDs");
    for bad in ["", "-0b3e1c2a-1d2f-4e5a-8b6c-7d8e9f0a1b2", "0b3e1c2a-1d2f-4e5a-8b6c-7d8e9f0a1b2", "0b3e1c2a-1d2f-4e5a-8b6c-7d8e9f0a1b2g",
                "0b3e1c2a 1d2f 4e5a 8b6c 7d8e9f0a1b2c", "0b3e1c2a-1d2f-4e5a-8b6c-7d8e9f0a1b2c-", "--help",
                "0b3e1c2a1d2f-4e5a-8b6c-7d8e-9f0a1b2c"] {
        assert!(!valid_uuid(bad), "{bad:?}");
    }
}

#[test]
fn only_vpn_and_wireguard_profiles_are_listed() {
    let vpn = openvpn("회사 VPN");
    assert_eq!(vpn, Profile { uuid: UUID.into(), name: "회사 VPN".into(), kind: "openvpn".into(),
        service: Some("org.freedesktop.NetworkManager.openvpn".into()), autoconnect: true });
    let wg = profile_from(Some("wireguard"), Some("wg0"), Some(UUID), Some(false), None).unwrap();
    assert_eq!((wg.kind.as_str(), wg.service.as_deref(), wg.autoconnect), ("wireguard", None, false));
    // A short service type is the plugin name.
    let short = profile_from(Some("vpn"), Some("a"), Some(UUID), None, Some("openconnect")).unwrap();
    assert_eq!((short.kind.as_str(), short.service.as_deref()), ("openconnect", Some("org.freedesktop.NetworkManager.openconnect")));
    let foreign = profile_from(Some("vpn"), Some("a"), Some(UUID), None, Some("com.example.Tunnel")).unwrap();
    assert_eq!(foreign.kind, "vpn");
    for (kind, uuid, service) in [(Some("802-11-wireless"), Some(UUID), None), (Some("vpn"), Some(UUID), None),
                                  (Some("vpn"), Some(UUID), Some("")), (Some("vpn"), Some(UUID), Some("-x")),
                                  (Some("vpn"), Some(UUID), Some("a/b")), (None, Some(UUID), None),
                                  (Some("wireguard"), Some("x"), None), (Some("wireguard"), None, None)] {
        assert!(profile_from(kind, Some("n"), uuid, None, service).is_none(), "{kind:?} {uuid:?} {service:?}");
    }
}

#[test]
fn names_cannot_hide_or_reorder_text() {
    assert_eq!(display_name("a\u{202e}b\nc"), "a\u{fffd}b\u{fffd}c");
    assert_eq!(display_name(&"가".repeat(300)).chars().count(), 256);
    assert_eq!(openvpn("").name, "");
}

#[test]
fn plugin_name_files_and_installation() {
    let text = "[VPN Connection]\nname=openvpn\nservice = org.freedesktop.NetworkManager.openvpn\nprogram=/usr/lib/x\n\n[libnm]\nplugin=/x.so\n";
    assert_eq!(name_file_service(text).as_deref(), Some("org.freedesktop.NetworkManager.openvpn"));
    assert_eq!(name_file_service("[GNOME]\nservice=org.freedesktop.NetworkManager.x\n"), None);
    assert_eq!(name_file_service("[VPN Connection]\nname=x\n"), None);
    assert_eq!(name_file_service("[VPN Connection]\nservice=bad name\n"), None);
    let installed: BTreeSet<String> = ["org.freedesktop.NetworkManager.openvpn".to_owned()].into_iter().collect();
    let vpn = openvpn("x");
    assert_eq!(plugin_state(&vpn, Some(&installed)), "installed");
    assert_eq!(plugin_state(&vpn, Some(&BTreeSet::new())), "missing");
    assert_eq!(plugin_state(&vpn, None), "unknown");
    let wg = profile_from(Some("wireguard"), None, Some(UUID), None, None).unwrap();
    assert_eq!(plugin_state(&wg, None), "builtin");
}

#[test]
fn states_and_failure_reasons_have_stable_codes() {
    assert_eq!([None, Some(0), Some(1), Some(2), Some(3), Some(4)].map(active_state),
               ["inactive", "unknown", "activating", "activated", "deactivating", "inactive"]);
    assert_eq!((0..=8).map(vpn_state).collect::<Vec<_>>(),
               ["unknown", "prepare", "need-auth", "connect", "ip-config", "activated", "failed", "disconnected", "unknown"]);
    assert_eq!(failure_code(Some(9), "installed", "running"), "secrets-required");
    assert_eq!(failure_code(Some(9), "installed", "not-found"), "no-secret-agent");
    assert_eq!(failure_code(Some(9), "installed", "unknown"), "secrets-required");
    assert_eq!(failure_code(Some(10), "installed", "running"), "login-failed");
    assert_eq!(failure_code(Some(6), "installed", "running"), "timeout");
    assert_eq!(failure_code(Some(8), "missing", "running"), "plugin-missing");
    assert_eq!(failure_code(Some(7), "installed", "running"), "service-missing");
    assert_eq!(failure_code(Some(4), "installed", "running"), "service-failed");
    assert_eq!(failure_code(Some(5), "builtin", "running"), "ip-config-failed");
    assert_eq!(failure_code(Some(2), "builtin", "running"), "cancelled");
    assert_eq!(failure_code(Some(11), "builtin", "running"), "profile-missing");
    assert_eq!(failure_code(Some(12), "builtin", "running"), "dependency-failed");
    assert_eq!(failure_code(Some(3), "builtin", "running"), "device-failed");
    for reason in [None, Some(0), Some(1), Some(99)] {
        assert_eq!(failure_code(reason, "installed", "running"), "connect-failed");
    }
}

#[test]
fn activation_errors_are_mapped_by_name() {
    let nm = |name: &str| format!("org.freedesktop.NetworkManager.{name}");
    assert_eq!(activation_error(None, "installed"), "unconfirmed");
    assert_eq!(activation_error(Some(nm("PermissionDenied").as_str()), "installed"), "permission-denied");
    assert_eq!(activation_error(Some("org.freedesktop.DBus.Error.AccessDenied"), "installed"), "permission-denied");
    assert_eq!(activation_error(Some(nm("MissingPlugin").as_str()), "unknown"), "plugin-missing");
    assert_eq!(activation_error(Some(nm("ConnectionNotAvailable").as_str()), "missing"), "plugin-missing");
    assert_eq!(activation_error(Some(nm("ConnectionNotAvailable").as_str()), "installed"), "not-available");
    assert_eq!(activation_error(Some(nm("UnknownConnection").as_str()), "installed"), "profile-missing");
    assert_eq!(activation_error(Some(nm("UnknownDevice").as_str()), "installed"), "no-network");
    assert_eq!(activation_error(Some(nm("DependencyFailed").as_str()), "installed"), "dependency-failed");
    assert_eq!(activation_error(Some(nm("Failed").as_str()), "installed"), "rejected");
    for code in ["unconfirmed", "permission-denied", "plugin-missing", "not-available", "profile-missing", "no-network",
                 "dependency-failed", "rejected", "secrets-required", "no-secret-agent", "login-failed", "timeout",
                 "service-missing", "service-failed", "ip-config-failed", "cancelled", "device-failed", "disconnect-failed",
                 "invalid-uuid", "not-vpn", "unavailable", "import-kind", "import-path", "import-file-name",
                 "import-invalid", "import-failed", "import-unconfirmed", "nmcli-missing", "import-too-large",
                 "import-not-file", "picker-unavailable", "picker-failed"] {
        assert_ne!(message(code), message("?"), "{code} needs its own message");
    }
}

#[test]
fn the_vpn_reason_wins_over_the_generic_one() {
    let mut progress = Progress::default();
    assert!(!progress.vpn(2, 1));
    assert_eq!(progress.vpn_state, Some(2));
    assert!(!progress.active(1, 0));
    assert!(progress.vpn(6, 10));
    assert!(progress.active(4, 3));
    assert_eq!(progress.reason(), Some(10));
    // VpnStateChanged with reason NONE does not hide the active reason.
    let mut progress = Progress::default();
    assert!(progress.vpn(7, 1));
    assert!(progress.active(4, 9));
    assert_eq!(progress.reason(), Some(9));
    assert_eq!(Progress::default().reason(), None);
}

#[test]
fn rows_show_live_state_and_default_route() {
    let vpn = openvpn("Office");
    let path = OwnedObjectPath::try_from("/org/freedesktop/NetworkManager/ActiveConnection/3").unwrap();
    let active = Active { path, state: 2, vpn_state: Some(5), default4: true, default6: false };
    assert_eq!(row(&vpn, Some(&active), "installed"), json!({"uuid": UUID, "name": "Office", "kind": "openvpn",
        "service": "org.freedesktop.NetworkManager.openvpn", "plugin": "installed", "autoconnect": true,
        "state": "activated", "vpnState": "activated", "defaultRoute": {"ipv4": true, "ipv6": false}}));
    let activating = Active { state: 1, vpn_state: Some(2), ..active.clone() };
    let value = row(&vpn, Some(&activating), "installed");
    assert_eq!((&value["state"], &value["vpnState"], &value["defaultRoute"]), (&json!("activating"), &json!("need-auth"), &Value::Null));
    let value = row(&vpn, None, "missing");
    assert_eq!((&value["state"], &value["vpnState"], &value["plugin"]), (&json!("inactive"), &Value::Null, &json!("missing")));

    let other = |name: &str, uuid: char| Profile { uuid: uuid.to_string().repeat(32), ..openvpn(name) };
    let mut rows = vec![(other("b", 'a'), None), (other("B", '1'), None), (other("z", 'c'), Some(activating)),
                        (other("y", 'd'), Some(active)), (other("A", 'e'), None)];
    sort_rows(&mut rows);
    let order: Vec<&str> = rows.iter().map(|(profile, _)| profile.name.as_str()).collect();
    assert_eq!(order, ["y", "z", "A", "B", "b"]);
}

#[test]
fn import_files_are_named_for_their_kind() {
    assert_eq!((import_kind("openvpn"), import_kind("wireguard"), import_kind("vpnc")), (Some("openvpn"), Some("wireguard"), None));
    for name in ["wg0.conf", "wg-home.conf", "a.conf", "123456789012345.conf"] { assert!(import_file_name("wireguard", name), "{name}"); }
    for name in ["wg0.ovpn", ".conf", "1234567890123456.conf", "w g.conf", "wg:0.conf", "집.conf", "wg0.CONF"] {
        assert!(!import_file_name("wireguard", name), "{name}");
    }
    for name in ["office.ovpn", "Office.OVPN", "client.conf", "회사.ovpn"] { assert!(import_file_name("openvpn", name), "{name}"); }
    for name in [".ovpn", "office.txt", "a\u{202e}nvpo.conf", "office"] { assert!(!import_file_name("openvpn", name), "{name}"); }
    assert!(!import_file_name("vpnc", "a.conf"));
    assert!(import_path_text("/home/user/내려받기/office.ovpn"));
    let long = format!("/{}", "a".repeat(4096));
    for path in ["", "relative/office.ovpn", "-o.ovpn", "/a\nb.ovpn", long.as_str()] {
        assert!(!import_path_text(path), "{path:?}");
    }
}

#[test]
fn an_import_refuses_a_folder_a_large_file_and_a_missing_one_before_nmcli() {
    let dir = std::env::temp_dir().canonicalize().unwrap().join(format!("mm-vpn-import-{}", std::process::id()));
    let _ = fs::remove_dir_all(&dir);
    fs::create_dir_all(dir.join("folder.ovpn")).unwrap();
    fs::write(dir.join("big.ovpn"), vec![b'#'; (MAX_IMPORT + 1) as usize]).unwrap();
    let code = |kind: &str, name: &str| import(kind, dir.join(name).to_str().unwrap()).err().map(|refusal| refusal.code);
    assert_eq!(code("openvpn", "folder.ovpn"), Some("import-not-file"));
    assert_eq!(code("openvpn", "big.ovpn"), Some("import-too-large"));
    assert_eq!(code("openvpn", "missing.ovpn"), Some("import-path"));
    assert_eq!(code("wireguard", "big.ovpn"), Some("import-too-large"), "the size is checked before the name");
    assert_eq!(import("openvpn", "relative.ovpn").err().map(|refusal| refusal.code), Some("import-path"));
    assert_eq!(import("vpnc", "/tmp/a.conf").err().map(|refusal| refusal.code), Some("import-kind"));
    fs::remove_dir_all(&dir).unwrap();
}

#[test]
fn the_picker_offers_only_what_an_import_accepts() {
    let patterns = import_patterns();
    assert_eq!(patterns.len(), 32);
    for glob in ["*.ovpn", "*.OVPN", "*.conf", "*.CoNf"] { assert!(patterns.iter().any(|known| known == glob), "{glob}"); }
    assert!(patterns.iter().all(|glob| glob.starts_with("*.") && ["ovpn", "conf"].contains(&glob[2..].to_ascii_lowercase().as_str())));
    let check = import_check().ok().unwrap();
    assert_eq!((check["schemaVersion"].as_u64(), check["nmcli"].is_boolean()), (Some(1), true));
}

#[test]
fn the_imported_uuid_comes_from_nmcli_output() {
    let line = format!("Connection 'Office (new)' ({UUID}) successfully added.\n");
    assert_eq!(imported_uuid(&line).as_deref(), Some(UUID));
    assert_eq!(imported_uuid(&format!("Warning: x\n{line}")).as_deref(), Some(UUID));
    for bad in ["", "Connection 'a' (not-a-uuid) successfully added.", "Connection 'a' successfully added.",
                "Error: failed to import"] {
        assert_eq!(imported_uuid(bad), None, "{bad}");
    }
}

#[test]
fn only_known_secret_agents_count() {
    for comm in ["nm-applet", "gnome-shell", "kded6"] { assert!(known_agent(comm)); }
    for comm in ["", "nmcli", "nm-applet2", "NetworkManager"] { assert!(!known_agent(comm)); }
}
