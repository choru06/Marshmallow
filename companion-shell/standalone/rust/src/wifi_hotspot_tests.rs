// SPDX-License-Identifier: MIT
use super::*;

fn radio(interface: &str, capabilities: u32, profile: Option<(&str, bool, &str)>) -> Radio {
    Radio { interface: interface.into(), capabilities,
            profile: profile.map(|(id, access_point, ssid)| Profile { id: id.into(), access_point, ssid: ssid.into() }) }
}

#[test]
fn start_needs_confirmation_and_takes_each_flag_once() {
    assert_eq!(parse_start(&["--confirm"]), Some(StartArgs { ssid: None, password_stdin: false }));
    assert_eq!(parse_start(&["--ssid", "내 핫스팟", "--password-stdin", "--confirm"]),
               Some(StartArgs { ssid: Some("내 핫스팟".into()), password_stdin: true }));
    for bad in [&[][..], &["--password-stdin"], &["--confirm", "--confirm"], &["--confirm", "--ssid"],
                &["--confirm", "--ssid", ""], &["--confirm", "--ssid", "a", "--ssid", "b"],
                &["--confirm", "--password", "secret123"], &["--confirm", "secret123"], &["--confirm", "--ssid", "bad\nname"]] {
        assert_eq!(parse_start(bad), None, "{bad:?}");
    }
    assert!(valid_ssid(&"가".repeat(10)));
    assert!(!valid_ssid(&"가".repeat(11)), "33 bytes");
    assert!(!valid_ssid("a\u{202e}b"));
}

#[test]
fn passwords_are_wpa2_passphrases() {
    for good in ["12345678", "correct horse", "x".repeat(63).as_str()] { assert!(valid_password(good), "{good}"); }
    for bad in ["1234567", "", "x".repeat(64).as_str(), "tab\there1", "비밀번호여덟자리"] { assert!(!valid_password(bad), "{bad}"); }
    let random: Vec<u8> = (0..=255).collect();
    let password = generated_password(&random).unwrap();
    assert_eq!(password, "abcd-efgh-jkmn");
    assert!(valid_password(&password));
    // Bytes at or above 248 are skipped, never folded onto the alphabet.
    assert_eq!(generated_password(&[255; 64]), None);
    assert_eq!(generated_password(&[0; 11]), None);
    let skipped: Vec<u8> = [250u8, 30, 31].iter().copied().cycle().take(40).collect();
    assert_eq!(generated_password(&skipped).unwrap(), "9a9a-9a9a-9a9a");
}

#[test]
fn default_names_are_short_and_plain() {
    assert_eq!(default_ssid("laptop\n"), "Marshmallow-laptop");
    assert_eq!(default_ssid(""), "Marshmallow");
    assert_eq!(default_ssid("노트북"), "Marshmallow");
    let long = default_ssid(&"h".repeat(80));
    assert_eq!(long.len(), 32);
    assert!(valid_ssid(&long));
}

#[test]
fn status_warns_before_replacing_the_current_wifi() {
    let single = [radio("wlan0", CAP_AP, Some(("Home", false, "Home")))];
    assert_eq!(status(true, &single), json!({"wifi": true, "enabled": true, "supported": true, "active": false, "managed": false,
        "ssid": null, "device": "wlan0", "disconnectsWifi": true, "currentWifi": "Home", "clients": null}));
    // A second, idle radio keeps the current connection.
    let dual = [radio("wlan0", CAP_AP, Some(("Home", false, "Home"))), radio("wlan1", CAP_AP, None)];
    assert_eq!(choose(&dual), Some(1));
    assert_eq!(status(true, &dual)["disconnectsWifi"], false);
    assert_eq!(status(true, &dual)["device"], "wlan1");
    // The AP bit decides support, not the device's presence.
    let station_only = [radio("wlan0", 0x3f, None)];
    assert_eq!(choose(&station_only), None);
    assert_eq!(status(true, &station_only)["supported"], false);
    assert_eq!(status(false, &[])["wifi"], false);
    let running = [radio("wlan0", CAP_AP, Some((HOTSPOT_ID, true, "Marshmallow-laptop")))];
    let value = status(true, &running);
    assert_eq!((&value["active"], &value["managed"], &value["ssid"], &value["disconnectsWifi"], &value["currentWifi"]),
               (&json!(true), &json!(true), &json!("Marshmallow-laptop"), &json!(false), &Value::Null));
    let foreign = [radio("wlan0", CAP_AP, Some(("Hotspot", true, "phone")))];
    assert_eq!(status(true, &foreign)["managed"], false);
}

#[test]
fn activation_failures_are_named() {
    assert_eq!(failure(Some(18)).code, "hotspot-sharing-failed");
    assert_eq!(failure(Some(19)).code, "hotspot-sharing-failed");
    assert_eq!(failure(Some(10)).code, "hotspot-failed");
    assert_eq!(failure(None).code, "hotspot-failed");
}

#[test]
fn profiles_are_read_without_secrets() {
    let text = |value: &str| OwnedValue::try_from(Variant::from(value)).unwrap();
    let ssid = OwnedValue::try_from(Variant::from(b"Marshmallow-laptop".to_vec())).unwrap();
    let data: Settings = HashMap::from([
        ("connection".into(), HashMap::from([("id".into(), text(HOTSPOT_ID))])),
        ("802-11-wireless".into(), HashMap::from([("mode".into(), text("ap")), ("ssid".into(), ssid)])),
    ]);
    assert_eq!(profile_of(&data), Profile { id: HOTSPOT_ID.into(), access_point: true, ssid: "Marshmallow-laptop".into() });
    assert_eq!(profile_of(&HashMap::new()), Profile::default());
}
