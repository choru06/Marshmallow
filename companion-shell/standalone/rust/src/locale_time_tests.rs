// SPDX-License-Identifier: MIT
use super::*;

fn settings(pairs: &[(&'static str, &str)]) -> Settings {
    pairs.iter().map(|(key, value)| (*key, value.to_string())).collect()
}
fn owned(names: &[&str]) -> Vec<String> { names.iter().map(|name| name.to_string()).collect() }
fn code<T>(reply: Option<Reply<T>>) -> Option<&'static str> { reply.map(|reply| reply.err().map_or("ok", |error| error.code)) }

#[test]
fn clock_sync_is_told_apart() {
    assert_eq!(sync_state(true, true, true), "synchronized");
    assert_eq!(sync_state(false, false, true), "synchronized");
    assert_eq!(sync_state(false, false, false), "unavailable");
    assert_eq!(sync_state(true, true, false), "waiting");
    assert_eq!(sync_state(true, false, false), "manual");
    let status = TimeStatus { timezone: None, ntp: true, synchronized: false, can_ntp: true, local_rtc: true, time_usec: Some(5) };
    assert_eq!(status.value(), json!({"timezone": null, "ntp": true, "ntpSynchronized": false, "canNtp": true,
                                      "localRtc": true, "timeUsec": 5, "sync": "waiting"}));
}

#[test]
fn only_listed_zones_can_be_chosen() {
    assert_eq!(zone_catalog(owned(&["UTC", "Asia/Seoul", "UTC"])), Some(owned(&["Asia/Seoul", "UTC"])));
    assert_eq!(zone_catalog(Vec::new()), None);
    assert_eq!(zone_catalog(owned(&["UTC", "../etc"])), None);
    assert_eq!(zone_catalog(vec!["UTC".to_string(); MAX_ZONES + 1]), None);
    let catalog = owned(&["Asia/Seoul", "UTC"]);
    assert!(offered_zone("Asia/Seoul", &catalog));
    for zone in ["Europe/Paris", "asia/seoul", "", "Asia/Seoul/", "../UTC"] { assert!(!offered_zone(zone, &catalog), "{zone}"); }
    let status = TimeStatus { timezone: Some("UTC".into()), ntp: false, synchronized: false, can_ntp: true, local_rtc: false, time_usec: None };
    assert!(TimeChange::Zone("UTC").done(&status) && TimeChange::Ntp(false).done(&status));
    assert!(!TimeChange::Zone("Asia/Seoul").done(&status) && !TimeChange::Ntp(true).done(&status));
}

#[test]
fn locale_names_are_plain_and_compared_by_codeset() {
    for name in ["C", "POSIX", "C.utf8", "ko_KR.UTF-8", "sr_RS@latin", "en_US.ISO-8859-15"] { assert!(valid_locale(name), "{name}"); }
    for name in ["", "-x", ".utf8", "ko KR", "ko_KR.UTF-8\n", "../x/y", "한국어", &"a".repeat(65)] { assert!(!valid_locale(name), "{name}"); }
    assert!(valid_value("LANGUAGE", "ko:en_US:en") && !valid_value("LANGUAGE", "ko::en") && !valid_value("LANG", "ko:en"));
    assert_eq!(normalize_locale("ko_KR.UTF-8"), "ko_KR.utf8");
    assert_eq!(normalize_locale("sr_RS.UTF-8@latin"), "sr_RS.utf8@latin");
    assert_eq!(normalize_locale("C"), "C");
    assert!(same_value("LC_TIME", "en_GB.UTF-8", "en_GB.utf8") && !same_value("LC_TIME", "en_GB.utf8", "en_US.utf8"));
    assert!(!same_value("LANGUAGE", "ko", "ko:en"));
    let available = parse_available("C\nC.utf8\nPOSIX\nko_KR.utf8\nen_US.utf8\nbad name\n\nko_KR.utf8\n").unwrap();
    assert_eq!(available, owned(&["C", "C.utf8", "POSIX", "en_US.utf8", "ko_KR.utf8"]));
    assert!(installed("ko_KR.UTF-8", &available) && installed("C.UTF-8", &available));
    assert!(!installed("ja_JP.UTF-8", &available) && !installed("ko_KR", &available));
    assert_eq!(parse_available(""), None);
    assert_eq!(parse_available(&"C\n".repeat(MAX_LOCALES + 1)), None);
}

#[test]
fn the_system_setting_is_read_strictly_in_its_own_order() {
    assert_eq!(parse_assignments(&owned(&["LC_TIME=en_GB.UTF-8", "LANG=ko_KR.UTF-8", "LANGUAGE=ko:en"])),
        Some(settings(&[("LANG", "ko_KR.UTF-8"), ("LANGUAGE", "ko:en"), ("LC_TIME", "en_GB.UTF-8")])));
    assert_eq!(parse_assignments(&[]), Some(Vec::new()));
    for bad in [&["LANG"][..], &["LC_ALL=C"], &["XKBLAYOUT=us"], &["LANG=a", "LANG=b"], &["LANG=a b"], &["LANG="], &["lang=C"]] {
        assert_eq!(parse_assignments(&owned(bad)), None, "{bad:?}");
    }
}

#[test]
fn the_session_is_compared_as_programs_resolve_it() {
    let env = |pairs: &'static [(&'static str, &'static str)]| move |key: &str|
        pairs.iter().find(|(known, _)| *known == key).map(|(_, value)| value.to_string());
    let (session, all) = session_settings(env(&[("LANG", "ko_KR.UTF-8"), ("LC_TIME", ""), ("LC_PAPER", "a b"), ("LC_ALL", "C")]));
    assert_eq!((session, all), (settings(&[("LANG", "ko_KR.UTF-8")]), Some("C".to_string())));

    let system = settings(&[("LANG", "ko_KR.UTF-8"), ("LC_TIME", "en_GB.UTF-8")]);
    assert_eq!(effective(&system, None, "LC_TIME").as_deref(), Some("en_GB.UTF-8"));
    assert_eq!(effective(&system, None, "LC_MESSAGES").as_deref(), Some("ko_KR.UTF-8"));
    assert_eq!(effective(&system, Some("C"), "LC_TIME").as_deref(), Some("C"));
    assert_eq!(effective(&Vec::new(), None, "LC_TIME"), None);

    // The same in effect, though spelled differently.
    let session = settings(&[("LANG", "ko_KR.utf8"), ("LC_TIME", "en_GB.utf8"), ("LC_NUMERIC", "ko_KR.UTF-8")]);
    assert_eq!(differences(&system, &session, None), Vec::<&str>::new());
    assert_eq!(relogin_state(&system, &session, None, false), "same");
    // A new login picks up the system setting.
    let session = settings(&[("LANG", "en_US.UTF-8")]);
    assert_eq!(differences(&system, &session, None).len(), 12);
    assert_eq!(relogin_state(&system, &session, None, false), "relogin");
    let session = settings(&[("LANG", "ko_KR.UTF-8"), ("LANGUAGE", "ko")]);
    assert_eq!(differences(&system, &session, None), vec!["LANGUAGE", "LC_TIME"]);
    // LC_ALL or a per-user file wins over the system setting, so a new login alone does not help.
    let session = settings(&[("LANG", "ko_KR.UTF-8"), ("LC_TIME", "en_GB.UTF-8")]);
    assert_eq!(relogin_state(&system, &session, None, true), "same");
    assert_eq!(relogin_state(&system, &session, Some("C"), false), "session-override");
    assert_eq!(relogin_state(&system, &settings(&[("LANG", "C")]), None, true), "session-override");
    let uniform = settings(&[("LANG", "C.UTF-8")]);
    assert_eq!(relogin_state(&uniform, &Vec::new(), Some("C.utf8"), false), "same");
}

#[test]
fn a_locale_request_keeps_what_it_does_not_name() {
    assert_eq!(locale_request(&["LANG=ko_KR.UTF-8"]), Some(settings(&[("LANG", "ko_KR.UTF-8")])));
    assert_eq!(locale_request(&["LANG=ko_KR.UTF-8", "LC_TIME=en_GB.UTF-8"]),
        Some(settings(&[("LANG", "ko_KR.UTF-8"), ("LC_TIME", "en_GB.UTF-8")])));
    for bad in [&[][..], &["LC_TIME=C", "LANG=C"], &["LANG=C", "LC_MESSAGES=C"], &["LANG="], &["LANG=C", "LC_TIME=C", "x"], &["ko_KR.UTF-8"]] {
        assert_eq!(locale_request(bad), None, "{bad:?}");
    }
    let current = settings(&[("LANG", "en_US.UTF-8"), ("LANGUAGE", "en_US:en"), ("LC_TIME", "en_GB.UTF-8"), ("LC_PAPER", "en_GB.UTF-8")]);
    let request = settings(&[("LANG", "ko_KR.UTF-8"), ("LC_TIME", "ko_KR.UTF-8")]);
    assert!(!satisfies(&current, &request));
    assert_eq!(locale_plan(&current, &request), Plan {
        settings: settings(&[("LANG", "ko_KR.UTF-8"), ("LC_TIME", "ko_KR.UTF-8"), ("LC_PAPER", "en_GB.UTF-8")]),
        kept: vec!["LC_PAPER"], cleared: vec!["LANGUAGE"] });
    // The same language in another spelling keeps the priority list.
    let plan = locale_plan(&current, &settings(&[("LANG", "en_US.utf8")]));
    assert_eq!((plan.kept, plan.cleared), (vec!["LANGUAGE", "LC_TIME", "LC_PAPER"], Vec::<&str>::new()));
    assert!(satisfies(&current, &settings(&[("LANG", "en_US.utf8"), ("LC_TIME", "en_GB.utf8")])));
    assert_eq!(object(&request), json!({"LANG": "ko_KR.UTF-8", "LC_TIME": "ko_KR.UTF-8"}));
}

#[test]
fn a_write_is_done_only_when_read_back() {
    assert_eq!(outcome::<(), ()>(Ok(Ok(()))), Written::Done);
    assert_eq!(outcome::<(), ()>(Ok(Err(zbus::Error::Failure("x".into())))), Written::Failed);
    assert_eq!(outcome::<(), ()>(Err(())), Written::Unknown);
    assert!(denied_name("org.freedesktop.DBus.Error.AccessDenied"));
    assert!(denied_name("org.freedesktop.DBus.Error.InteractiveAuthorizationRequired"));
    assert!(!denied_name("org.freedesktop.DBus.Error.Failed"));
    assert_eq!((attempts(Written::Done), attempts(Written::Unknown), attempts(Written::Denied)), (6, 6, 1));
    let run = |written, after: Option<u8>| finish(written, after, |after| *after == 1, |after| json!(after), TIME_REFUSALS);
    assert_eq!(run(Written::Done, Some(1)).unwrap(), json!(1));
    // The prompt timed out but the setting shows the change.
    assert_eq!(run(Written::Unknown, Some(1)).unwrap(), json!(1));
    let refused = |written, after| { let error = run(written, after).unwrap_err(); (error.code, error.value) };
    assert_eq!(refused(Written::Denied, Some(0)), ("time-denied", Some(json!(0))));
    assert_eq!(refused(Written::Failed, None), ("time-write", None));
    assert_eq!(refused(Written::Done, Some(0)), ("time-unconfirmed", Some(json!(0))));
    assert_eq!(refused(Written::Unknown, None), ("time-unconfirmed", None));
}

#[test]
fn writes_need_confirm_and_exact_arguments() {
    let run = |args: &[&str]| code(dispatch(args));
    assert_eq!(run(&["set-timezone", "Asia/Seoul"]), Some("confirm-required"));
    assert_eq!(run(&["set-ntp", "on"]), Some("confirm-required"));
    assert_eq!(run(&["set-system-locale", "LANG=ko_KR.UTF-8"]), Some("confirm-required"));
    assert_eq!(run(&["set-system-locale", "LANG=ko_KR.UTF-8", "LC_TIME=C"]), Some("confirm-required"));
    // Refused before any lock, bus or tool.
    assert_eq!(run(&["set-timezone", "../etc/passwd", "--confirm"]), Some("time-choice"));
    assert_eq!(run(&["set-system-locale", "--confirm"]), Some("locale-choice"));
    assert_eq!(run(&["set-system-locale", "LC_TIME=C", "LANG=C", "--confirm"]), Some("locale-choice"));
    for bad in [&["time-status", "x"][..], &["timezones", "--confirm"], &["set-timezone"], &["set-ntp", "yes", "--confirm"],
                &["set-ntp", "on", "--yes"], &["set-timezone", "UTC", "--confirm", "x"], &["locale-status", "x"],
                &["set-system-locale"], &["set-system-locale", "LC_TIME=C"], &["set-system-locale", "LANG=C", "--confirm", "x"]] {
        assert_eq!(run(bad), None, "{bad:?}");
    }
}

struct TimeService { zone: String, ntp: bool, deny: bool }
#[zbus::interface(name = "org.freedesktop.timedate1")]
impl TimeService {
    #[zbus(property)]
    fn timezone(&self) -> String { self.zone.clone() }
    #[zbus(property, name = "CanNTP")]
    fn can_ntp(&self) -> bool { true }
    #[zbus(property, name = "NTP")]
    fn ntp(&self) -> bool { self.ntp }
    #[zbus(property, name = "NTPSynchronized")]
    fn synchronized(&self) -> bool { self.ntp }
    #[zbus(property, name = "LocalRTC")]
    fn local_rtc(&self) -> bool { false }
    #[zbus(property, name = "TimeUSec")]
    fn time_usec(&self) -> u64 { 1_700_000_000_000_000 }
    fn list_timezones(&self) -> Vec<String> { vec!["UTC".into(), "Asia/Seoul".into()] }
    fn set_timezone(&mut self, zone: String, interactive: bool) -> zbus::fdo::Result<()> {
        if !interactive { return Err(zbus::fdo::Error::Failed("no prompt".into())); }
        if self.deny { return Err(zbus::fdo::Error::AccessDenied("cancelled".into())); }
        self.zone = zone;
        Ok(())
    }
    #[zbus(name = "SetNTP")]
    fn set_ntp(&mut self, on: bool, interactive: bool) -> zbus::fdo::Result<()> {
        if !interactive { return Err(zbus::fdo::Error::Failed("no prompt".into())); }
        if self.deny { return Err(zbus::fdo::Error::AccessDenied("cancelled".into())); }
        self.ntp = on;
        Ok(())
    }
}

#[tokio::test(flavor = "current_thread")]
#[ignore = "requires a private dbus-daemon executable; explicitly run in CI"]
async fn private_bus_time_writes_ask_and_are_confirmed() {
    for deny in [false, true] {
        let bus = super::super::tests::PrivateBus::start();
        let client = bus.client().await;
        assert_eq!(soon(read_time(&client)).await, None, "no service");
        let server = bus.client().await;
        server.object_server().at(TIMEDATE_PATH, TimeService { zone: "UTC".into(), ntp: false, deny }).await.unwrap();
        server.request_name(TIMEDATE).await.unwrap();
        assert_eq!(soon(read_time(&client)).await.unwrap().value(), json!({"timezone": "UTC", "ntp": false,
            "ntpSynchronized": false, "canNtp": true, "localRtc": false, "timeUsec": 1_700_000_000_000_000u64, "sync": "manual"}));
        let error = write_time(&client, TimeChange::Zone("Europe/Paris")).await.unwrap_err();
        assert_eq!((error.code, error.value.unwrap()["timezone"].as_str()), ("time-choice", Some("UTC")));
        assert_eq!(write_time(&client, TimeChange::Zone("UTC")).await.unwrap()["timezone"], "UTC");
        let (zone, ntp) = (write_time(&client, TimeChange::Zone("Asia/Seoul")).await, write_time(&client, TimeChange::Ntp(true)).await);
        if deny {
            let error = zone.unwrap_err();
            assert_eq!((error.code, error.value.unwrap()["timezone"].as_str()), ("time-denied", Some("UTC")));
            assert_eq!(ntp.unwrap_err().code, "time-denied");
        } else {
            assert_eq!(zone.unwrap()["timezone"], "Asia/Seoul");
            assert_eq!(ntp.unwrap()["sync"], "synchronized");
        }
    }
}

struct LocaleService { locale: Vec<String>, deny: bool }
#[zbus::interface(name = "org.freedesktop.locale1")]
impl LocaleService {
    #[zbus(property)]
    fn locale(&self) -> Vec<String> { self.locale.clone() }
    fn set_locale(&mut self, locale: Vec<String>, interactive: bool) -> zbus::fdo::Result<()> {
        if !interactive { return Err(zbus::fdo::Error::Failed("no prompt".into())); }
        if self.deny { return Err(zbus::fdo::Error::AccessDenied("cancelled".into())); }
        // Like localed: a variable that is not given is unset.
        self.locale = locale;
        Ok(())
    }
}

#[tokio::test(flavor = "current_thread")]
#[ignore = "requires a private dbus-daemon executable; explicitly run in CI"]
async fn private_bus_locale_writes_keep_other_formats_and_ask_for_relogin() {
    let session = settings(&[("LANG", "en_US.UTF-8"), ("LANGUAGE", "en_US:en"), ("LC_TIME", "en_GB.UTF-8")]);
    let request = settings(&[("LANG", "ko_KR.UTF-8")]);
    for deny in [false, true] {
        let bus = super::super::tests::PrivateBus::start();
        let client = bus.client().await;
        assert_eq!(write_locale(&client, &request, &session, None, false).await.unwrap_err().code, "locale-unavailable");
        let server = bus.client().await;
        let locale = owned(&["LANG=en_US.UTF-8", "LANGUAGE=en_US:en", "LC_TIME=en_GB.UTF-8"]);
        server.object_server().at(LOCALE_PATH, LocaleService { locale, deny }).await.unwrap();
        server.request_name(LOCALE).await.unwrap();
        assert_eq!(soon(read_locale(&client)).await, Some(session.clone()));
        let result = write_locale(&client, &request, &session, None, false).await;
        if deny {
            let error = result.unwrap_err();
            assert_eq!(error.code, "locale-denied");
            assert_eq!(error.value.unwrap()["changed"], false);
            continue;
        }
        assert_eq!(result.unwrap(), json!({"system": {"LANG": "ko_KR.UTF-8", "LC_TIME": "en_GB.UTF-8"}, "changed": true,
            "kept": ["LC_TIME"], "cleared": ["LANGUAGE"], "state": "relogin", "needsRelogin": true}));
        // Already set: nothing is written, and the session still differs until a new login.
        assert_eq!(write_locale(&client, &request, &session, None, false).await.unwrap(),
            json!({"system": {"LANG": "ko_KR.UTF-8", "LC_TIME": "en_GB.UTF-8"}, "changed": false,
                   "kept": [], "cleared": [], "state": "relogin", "needsRelogin": true}));
        let after = settings(&[("LANG", "ko_KR.utf8"), ("LC_TIME", "en_GB.utf8")]);
        assert_eq!(write_locale(&client, &request, &after, None, false).await.unwrap()["needsRelogin"], false);
    }
}
