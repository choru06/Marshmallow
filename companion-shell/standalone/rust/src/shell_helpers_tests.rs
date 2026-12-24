// SPDX-License-Identifier: MIT
use super::*;

#[test]
fn routes_are_bounded_and_unambiguous() {
    let parse = |value: Value, ipv6| parse_routes(value.to_string().as_bytes(), ipv6);
    assert_eq!(parse(json!([{"dst":"default","gateway":"192.168.0.1","dev":"wlan0","metric":600}]), false),
        Some(vec![json!({"device":"wlan0","gateway":"192.168.0.1","metric":600})]));
    assert_eq!(parse(json!([{"dst":"default","nexthops":[{"gateway":"fe80::1","dev":"a"},{"dev":"b"},{"dev":"b"}]}]), true),
        Some(vec![json!({"device":"a","gateway":"fe80::1","metric":null}), json!({"device":"b","gateway":null,"metric":null})]));
    assert_eq!(parse(json!([]), false), Some(vec![]));
    for bad in [json!({}), json!([1]), json!([{"dst":"10.0.0.0/8","dev":"a"}]), json!([{"dst":"default","dev":"a","type":"blackhole"}]),
                json!([{"dst":"default","dev":"a","metric":-1}]), json!([{"dst":"default","dev":"a","gateway":"fe80::1"}]),
                json!([{"dst":"default","dev":"a","via":{}}]), json!([{"dst":"default","dev":"a","nhid":3}]),
                json!([{"dst":"default","dev":"a\u{202e}"}]), json!([{"dst":"default","nexthops":[]}]),
                json!([{"dst":"default","dev":"a","gateway":"0.0.0.0"}])] {
        assert_eq!(parse(bad.clone(), false), None, "{bad}");
    }
}

#[test]
fn nameservers_are_literal_addresses() {
    assert_eq!(parse_dns("# c\nnameserver 1.1.1.1 ; x\nsearch lan\nnameserver fe80::1%wlan0\nnameserver 1.1.1.1\n"),
        Some(vec!["1.1.1.1".into(), "fe80::1%wlan0".into()]));
    for bad in ["nameserver", "nameserver a", "nameserver 1.1.1.1 2", "nameserver 0.0.0.0", "nameserver 1.1.1.1%a", "nameserver fe80::1%"] {
        assert_eq!(parse_dns(bad), None, "{bad}");
    }
}

#[test]
fn addresses_skip_loopback_and_unusable_entries() {
    let link = |extra: Value| json!([
        {"ifname":"lo","flags":["LOOPBACK","UP"],"addr_info":[]},
        {"ifname":"wlan0","flags":["UP"],"operstate":"UP","addr_info":[
            {"family":"inet6","scope":"link","local":"fe80::2","prefixlen":64},
            {"family":"inet","scope":"global","local":"10.0.0.2","prefixlen":24},
            {"family":"inet6","scope":"global","local":"2001:db8::1","prefixlen":64,"tentative":true}, extra]}]);
    let parse = |value: Value| parse_addresses(value.to_string().as_bytes());
    assert_eq!(parse(link(json!({"family":"link","scope":"x"}))), Some(json!({"interfaces":[{"name":"wlan0","linkState":"up","addresses":[
        {"family":4,"address":"10.0.0.2","prefix":24},{"family":6,"address":"fe80::2","prefix":64}]}]})));
    for bad in [json!({"family":"inet","scope":"global","local":"10.0.0.2","prefixlen":33}),
                json!({"family":"inet","scope":"global","local":"::2","prefixlen":3}), json!({"scope":"global"})] {
        assert_eq!(parse(link(bad.clone())), None, "{bad}");
    }
}

#[test]
fn literal_folders_and_zones_are_validated() {
    for bad in ["", "relative", "~", "/a//b", "/a/../b", "/a\\b", "/a\n", "/a\u{202e}"] {
        assert_eq!(file_folder(bad).unwrap_err().code, "place-invalid", "{bad:?}");
    }
    assert_eq!(file_place("root").unwrap_err().code, "place-invalid");
    for zone in ["UTC", "Asia/Seoul", "Etc/GMT+9", "America/Argentina/Buenos_Aires"] { assert!(valid_zone(zone), "{zone}"); }
    for zone in ["", "/UTC", "Asia/", "../x", "Asia//Seoul", "한국", "a b", &"a".repeat(129)] { assert!(!valid_zone(zone), "{zone}"); }
    for (kind, target, expected) in [("zone", "", "UTC"), ("ntp", "yes", "on"), ("clock", "on", "off")] {
        assert_eq!(time_settings(Some((kind, target, expected))).unwrap_err().code, "time-choice");
    }
}

#[test]
fn a_paste_lease_expires_in_wall_and_boot_time() {
    let second = Duration::from_secs(1);
    let lease = Lease::new("10000", 10_500, second).unwrap();
    assert_eq!(lease.remaining(10_500, second), Some(second));
    assert_eq!(lease.remaining(11_900, second), Some(Duration::from_millis(100)));
    for (wall, boot) in [(12_000, second), (9_999, second), (10_600, Duration::from_millis(2500))] {
        assert_eq!(lease.remaining(wall, boot), None);
    }
    for (issued, wall) in [("10000", 12_000), ("10000", 9_999), ("", 0), ("010", 10), ("x", 1), ("99999999999999999", 1)] {
        assert!(Lease::new(issued, wall, second).is_none(), "{issued}");
    }
    assert!(window_uuid("{01234567-89ab-cdef-0123-456789abcdef}") && window_uuid("01234567-89ab-cdef-0123-456789abcdef"));
    assert!(!window_uuid("") && !window_uuid("01234567-89ab-cdef-0123-456789abcdeg"));
}

const NAME: &str = "marshmallow-20261207-123456-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa.webm";

#[test]
fn only_private_recordings_of_this_shell_open() {
    use std::os::unix::fs::{symlink, PermissionsExt};
    for name in [NAME, "marshmallow-native-1760000000-123456789-12-0.webm"] { assert!(recording_name(name)); }
    for name in ["a.webm", "marshmallow-.webm", "marshmallow-native-1-2-3-4.webm", "marshmallow-20261207-123456-A.webm"] {
        assert!(!recording_name(name), "{name}");
    }
    let root = env::temp_dir().join(format!("mm-recording-{}", std::process::id()));
    let _ = fs::remove_dir_all(&root);
    let folder = root.join("Recordings");
    fs::create_dir_all(&folder).unwrap();
    let target = folder.join(NAME);
    let write = |path: &Path, data: &[u8], mode| {
        fs::write(path, data).unwrap();
        fs::set_permissions(path, fs::Permissions::from_mode(mode)).unwrap();
    };
    let folders = [folder.clone()];
    let open = |path: &Path| Recording::open(path.to_str().unwrap(), &folders);
    write(&target, b"\x1a\x45\xdf\xa3test", 0o600);
    let recording = open(&target).unwrap();
    assert_eq!(recording.info.size(), 8);
    // Replaced after it was checked.
    fs::remove_file(&target).unwrap();
    write(&target, b"\x1a\x45\xdf\xa3next", 0o600);
    assert!(recording.recheck().is_err());
    assert!(open(&folder.join("..").join("Recordings").join(NAME)).is_err());
    write(&root.join(NAME), b"\x1a\x45\xdf\xa3test", 0o600);
    assert!(open(&root.join(NAME)).is_err(), "outside");
    fs::hard_link(&target, root.join("link")).unwrap();
    assert!(open(&target).is_err(), "hard link");
    fs::remove_file(root.join("link")).unwrap();
    write(&target, b"\x1a\x45\xdf\xa3test", 0o644);
    assert!(open(&target).is_err(), "public");
    write(&target, b"wrong text", 0o600);
    assert!(open(&target).is_err(), "magic");
    fs::remove_file(&target).unwrap();
    symlink("/dev/null", &target).unwrap();
    assert!(open(&target).is_err(), "symlink");
    fs::remove_file(&target).unwrap();
    assert!(Command::new("mkfifo").args(["-m", "600"]).arg(&target).status().unwrap().success());
    assert!(open(&target).is_err(), "fifo");
    fs::remove_dir_all(&root).unwrap();
}

#[test]
fn only_the_audio_sinks_are_listed() {
    let status = "PipeWire 'x'\n └─ Clients:\n\nAudio\n ├─ Devices:\n │      40. Card [alsa]\n │  \n ├─ Sinks:\n │  *   52. 내장 스피커 [vol: 0.55 MUTED]\n │      60. USB. DAC\n │  \n ├─ Sources:\n │  *   53. Mic [vol: 1.00]\n\nVideo\n ├─ Sinks:\n │      70. No\n";
    assert_eq!(parse_sinks(status), json!({"sinks":[{"id":52,"name":"내장 스피커"},{"id":60,"name":"USB. DAC"}],"defaultSink":52}));
    assert_eq!(parse_sinks(""), json!({"sinks":[],"defaultSink":null}));
    assert_eq!((percent("0"), percent("100"), percent("101"), percent("-1"), percent("")), (Some(0), Some(100), None, None, None));
    assert_eq!((fraction(5), fraction(100)), ("0.05".into(), "1.00".into()));
}

#[test]
fn a_shortcut_links_the_first_matching_entry_and_never_overwrites() {
    assert!(launchable("[Desktop Entry]\nType = Application\n[Desktop Action x]\nHidden=true\n"));
    for bad in ["Type=Application", "[Desktop Entry]\nType=Link", "[Desktop Entry]\nType=Application\nHidden=True"] { assert!(!launchable(bad), "{bad}"); }
    let root = env::temp_dir().join(format!("mm-shortcut-{}", std::process::id()));
    let _ = fs::remove_dir_all(&root);
    let (own, shared, desktop) = (root.join("own"), root.join("shared"), root.join("desktop"));
    for dir in [own.join("applications"), shared.join("applications"), desktop.clone()] { fs::create_dir_all(dir).unwrap(); }
    let entry = shared.join("applications/a.desktop");
    fs::write(&entry, "[Desktop Entry]\nType=Application\n").unwrap();
    let roots = [own.clone(), shared];
    let link = |id: &str| desktop_shortcut(id, &roots, &desktop).map_err(|error| error.code);
    assert!(link("a").is_ok());
    assert_eq!(fs::read_link(desktop.join("Marshmallow-a.desktop")).unwrap(), entry.canonicalize().unwrap());
    assert_eq!(link("a.desktop"), Err("shortcut-exists"));
    // A hidden entry of the user's own wins over the shared one.
    fs::write(own.join("applications/a.desktop"), "[Desktop Entry]\nType=Application\nHidden=true\n").unwrap();
    assert_eq!((link("a"), link("b")), (Err("desktop-entry"), Err("desktop-entry")));
    for bad in ["", "../a", "-a", "a b"] { assert_eq!(shortcut(bad).unwrap_err().code, "shortcut-id", "{bad}"); }
    fs::remove_dir_all(&root).unwrap();
}

#[test]
fn only_exact_requests_are_dispatched() {
    for bad in [&[][..], &["storage", "x"], &["lock"], &["volume", "101"], &["mic", "off"], &["recording", "delete", "/x"], &["time-settings", "zone"], &["file-place"],
                &["system-updates", "refresh"], &["system-updates", "install"],
                &["wifi-connectivity", "check"], &["wifi-hotspot", "on"], &["wifi-hotspot", "stop", "now"], &["wifi-hotspot", "start"],
                &["wifi-hotspot", "start", "--confirm", "--password", "secret123"], &["wifi-hotspot", "start", "--confirm", "--ssid"],
                &["wifi-hotspot", "start", "--confirm", "--confirm"], &["wifi-hotspot", "start", "--ssid", "Cafe"],
                &["accounts", "x"], &["account-tools", "passwd"], &["keyring-status", "login"], &["keyring-lock", "login"],
                &["keyring-lock", "login", "--yes"], &["keyring-unlock", "login", "--confirm"]] {
        assert!(dispatch(&bad.iter().map(|arg| arg.to_string()).collect::<Vec<_>>()).is_none(), "{bad:?}");
    }
}

#[test]
fn printer_requests_refuse_bad_arguments_before_any_tool_runs() {
    let ask = |args: &[&str]| dispatch(&args.iter().map(|arg| arg.to_string()).collect::<Vec<_>>());
    for bad in [&["printers", "x"][..], &["printer-cancel-job"], &["printer-cancel-job", "1", "2"], &["printer-test-page"],
                &["printer-tools", "x"], &["printer-tool-open"], &["scanners", "-L"], &["printer"]] {
        assert!(ask(bad).is_none(), "{bad:?}");
    }
    let code = |args: &[&str]| ask(args).unwrap().unwrap_err().code;
    for bad in ["", "0", "042", "x", "-1", "1;rm", "../1", "2147483648"] {
        assert_eq!(code(&["printer-cancel-job", bad]), "printer-job-invalid", "{bad:?}");
    }
    for bad in ["", "-d", "a b", "../x", "a#b", "a\u{202e}", &"a".repeat(128)] {
        assert_eq!(code(&["printer-test-page", bad]), "printer-name-invalid", "{bad:?}");
    }
    for bad in ["", "rm", "/usr/bin/xsane", "cups-web2", "SIMPLE-SCAN"] {
        assert_eq!(code(&["printer-tool-open", bad]), "printer-tool-invalid", "{bad:?}");
    }
}

#[test]
fn encrypted_storage_requests_take_no_passphrase_argument() {
    let run = |args: &[&str]| dispatch(&args.iter().map(|arg| arg.to_string()).collect::<Vec<_>>());
    let token = "0".repeat(64);
    let upper = "A".repeat(64);
    for verb in ["unlock-external-storage", "lock-external-storage", "power-off-external-storage"] {
        // A passphrase or anything else after the token is never accepted.
        for bad in [&[verb][..], &[verb, "sdb1"], &[verb, "sdb1", token.as_str(), "secret"]] {
            assert!(run(bad).is_none(), "{bad:?}");
        }
        // The device and token are checked before stdin is read or the bus is asked.
        for (device, token) in [("../sdb1", token.as_str()), ("sdb1", "x"), ("", token.as_str()), ("sdb1", upper.as_str())] {
            assert_eq!(run(&[verb, device, token]).unwrap().unwrap_err().code, "storage-device", "{verb} {device}");
        }
    }
}

#[test]
fn time_auth_errors_and_session_locale_are_explicit() {
    let code = |name: &str| auth_refusal(name).map(|refusal| refusal.code);
    assert_eq!(code("org.freedesktop.DBus.Error.InteractiveAuthorizationRequired"), Some("time-auth-required"));
    assert_eq!(code("org.freedesktop.PolicyKit1.Error.Cancelled"), Some("time-auth-cancelled"));
    assert_eq!(code("org.freedesktop.DBus.Error.AccessDenied"), Some("time-auth-denied"));
    assert_eq!(code("org.freedesktop.PolicyKit1.Error.NotAuthorized"), Some("time-auth-denied"));
    for other in ["org.freedesktop.DBus.Error.Failed", "org.freedesktop.timedate1.Error", ""] { assert_eq!(code(other), None, "{other}"); }
    assert!(auth_refusal("org.freedesktop.DBus.Error.InteractiveAuthorizationRequired").unwrap().message.contains("관리자 인증이 필요합니다"));
    assert!(auth_refusal("org.freedesktop.PolicyKit1.Error.Cancelled").unwrap().message.contains("취소"));
    assert!(auth_refusal("org.freedesktop.DBus.Error.AccessDenied").unwrap().message.contains("거부"));
    assert_eq!(session_locale(Some("ko_KR.UTF-8"), None, None), json!({"lang":"ko_KR.UTF-8","time":"ko_KR.UTF-8"}));
    assert_eq!(session_locale(Some("ko_KR.UTF-8"), None, Some("en_GB.UTF-8")), json!({"lang":"ko_KR.UTF-8","time":"en_GB.UTF-8"}));
    assert_eq!(session_locale(Some("ko_KR.UTF-8"), Some("C"), Some("en_GB.UTF-8")), json!({"lang":"ko_KR.UTF-8","time":"C"}));
    assert_eq!(session_locale(Some("sr_RS@latin"), Some(""), None), json!({"lang":"sr_RS@latin","time":"sr_RS@latin"}));
    assert_eq!(session_locale(None, None, None), json!({"lang":null,"time":null}));
    for bad in ["ko KR", "a\nb", "<b>", "ko_KR\u{202e}", &"a".repeat(65)] {
        assert_eq!(session_locale(Some(bad), None, Some(bad)), json!({"lang":null,"time":null}), "{bad:?}");
    }
}

#[derive(zbus::DBusError, Debug)]
#[zbus(prefix = "org.freedesktop.DBus.Error")]
enum BusRefusal { #[zbus(error)] ZBus(zbus::Error), InteractiveAuthorizationRequired(String), AccessDenied(String) }

#[derive(zbus::DBusError, Debug)]
#[zbus(prefix = "org.freedesktop.PolicyKit1.Error")]
enum PolkitRefusal { #[zbus(error)] ZBus(zbus::Error), Cancelled(String) }

/// How the next write is answered, as polkit would decide through timedated.
#[derive(Clone, Copy, PartialEq)]
enum Answer { Allow, Stuck, NoAgent, Denied, Cancelled, NtpRace }

/// Every error SetTime can give, with its full name as timedated and polkit send it.
#[derive(zbus::DBusError, Debug)]
#[zbus(prefix = "org.freedesktop")]
enum TimeWriteRefusal {
    #[zbus(error)]
    ZBus(zbus::Error),
    #[zbus(name = "DBus.Error.InteractiveAuthorizationRequired")]
    NoAgent(String),
    #[zbus(name = "DBus.Error.AccessDenied")]
    Denied(String),
    #[zbus(name = "PolicyKit1.Error.Cancelled")]
    Cancelled(String),
    #[zbus(name = "timedate1.AutomaticTimeSyncEnabled")]
    NtpActive(String),
}

type Shared<T> = std::sync::Arc<std::sync::Mutex<Vec<T>>>;

/// 2019-06-01T00:00Z: a clock that lost its battery, before the allowed years.
const STALE_USEC: u64 = 1_559_347_200_000_000;

struct TimeService { zone: String, ntp: bool, local_rtc: bool, answer: Answer, writes: Shared<bool>, now: u64, set: Shared<(i64, bool)> }
impl TimeService {
    fn new(answer: Answer) -> Self {
        Self { zone: "UTC".into(), ntp: false, local_rtc: true, answer, writes: Default::default(), now: STALE_USEC, set: Default::default() }
    }
}
#[zbus::interface(name = "org.freedesktop.timedate1")]
impl TimeService {
    #[zbus(property)]
    fn timezone(&self) -> String { self.zone.clone() }
    #[zbus(property, name = "LocalRTC")]
    fn local_rtc(&self) -> bool { self.local_rtc }
    #[zbus(property, name = "CanNTP")]
    fn can_ntp(&self) -> bool { true }
    #[zbus(property, name = "NTP")]
    fn ntp(&self) -> bool { self.ntp }
    #[zbus(property, name = "NTPSynchronized")]
    fn synchronized(&self) -> bool { self.ntp }
    #[zbus(property, name = "TimeUSec")]
    fn time_usec(&self) -> u64 { self.now }
    fn list_timezones(&self) -> Vec<String> { vec!["UTC".into(), "Asia/Seoul".into()] }
    #[zbus(name = "SetTime")]
    fn set_time(&mut self, usec: i64, relative: bool, interactive: bool) -> Result<(), TimeWriteRefusal> {
        self.writes.lock().unwrap().push(interactive);
        self.set.lock().unwrap().push((usec, relative));
        if self.ntp { return Err(TimeWriteRefusal::NtpActive("Automatic time synchronization is enabled".into())); }
        match self.answer {
            Answer::NoAgent => Err(TimeWriteRefusal::NoAgent("Interactive authentication required.".into())),
            Answer::Denied => Err(TimeWriteRefusal::Denied("Access denied".into())),
            Answer::Cancelled => Err(TimeWriteRefusal::Cancelled("dismissed".into())),
            // NTP was switched on between the read and the write.
            Answer::NtpRace => { self.ntp = true; Err(TimeWriteRefusal::NtpActive("Automatic time synchronization is enabled".into())) }
            Answer::Allow => { self.now = usec as u64; Ok(()) }
            Answer::Stuck => Ok(()),
        }
    }
    fn set_timezone(&mut self, zone: String, interactive: bool) -> Result<(), BusRefusal> {
        self.writes.lock().unwrap().push(interactive);
        match self.answer {
            Answer::NoAgent => return Err(BusRefusal::InteractiveAuthorizationRequired("Interactive authentication required.".into())),
            Answer::Denied => return Err(BusRefusal::AccessDenied("Access denied".into())),
            Answer::Allow if zone == "Asia/Seoul" => self.zone = zone,
            _ => (),
        }
        Ok(())
    }
    #[zbus(name = "SetNTP")]
    fn set_ntp(&mut self, enabled: bool, interactive: bool) -> Result<(), PolkitRefusal> {
        self.writes.lock().unwrap().push(interactive);
        match self.answer {
            Answer::Cancelled => Err(PolkitRefusal::Cancelled("dismissed".into())),
            Answer::Allow => { self.ntp = enabled; Ok(()) }
            _ => Ok(()),
        }
    }
}

#[tokio::test(flavor = "current_thread")]
#[ignore = "requires a private dbus-daemon executable; explicitly run in CI"]
async fn private_bus_time_changes_are_confirmed() {
    for answer in [Answer::Allow, Answer::Stuck] {
        let bus = super::super::tests::PrivateBus::start();
        let client = bus.client().await;
        assert_eq!(read_clock(&client).await.unwrap_err().code, "time-missing", "no service");
        assert_eq!(set_clock(&client, "zone", "Asia/Seoul", "UTC").await.unwrap_err().code, "time-missing");
        let server = bus.client().await;
        let service = TimeService::new(answer);
        let writes = service.writes.clone();
        server.object_server().at(TIMEDATE_PATH, service).await.unwrap();
        server.request_name(TIMEDATE).await.unwrap();
        let read = read_clock(&client).await.unwrap();
        assert_eq!((read.local_rtc, read.can_ntp, read.ntp, read.synchronized), (Some(true), true, false, false));
        assert_eq!(set_clock(&client, "zone", "Asia/Seoul", "Europe/Paris").await.unwrap_err().code, "time-changed");
        assert_eq!(set_clock(&client, "zone", "Europe/Paris", "UTC").await.unwrap_err().code, "time-choice");
        assert!(writes.lock().unwrap().is_empty(), "a stale or unlisted choice never reaches timedated");
        let result = set_clock(&client, "zone", "Asia/Seoul", "UTC").await;
        assert_eq!(*writes.lock().unwrap(), [true], "one interactive request, never retried");
        if answer == Answer::Stuck {
            let error = result.unwrap_err();
            assert_eq!((error.code, error.value.unwrap()["zone"].as_str()), ("time-unconfirmed", Some("UTC")));
        } else {
            let mut value = result.unwrap();
            assert!(value.as_object_mut().unwrap().remove("locale").is_some_and(|locale| locale.is_object()));
            assert!(value.as_object_mut().unwrap().remove("manualNow").is_some());
            assert_eq!(value, json!({"zone":"Asia/Seoul","canNtp":true,"ntp":false,"synchronized":false,
                "localRtc":true,"zones":["Asia/Seoul","UTC"]}));
            let value = set_clock(&client, "ntp", "on", "off").await.unwrap();
            assert_eq!((value["ntp"].as_bool(), value["synchronized"].as_bool()), (Some(true), Some(true)));
            assert_eq!(*writes.lock().unwrap(), [true, true]);
        }
    }
}

#[tokio::test(flavor = "current_thread")]
#[ignore = "requires a private dbus-daemon executable; explicitly run in CI"]
async fn private_bus_time_authorization_refusals_are_reported_once() {
    for (answer, kind, target, expected, code) in [
        (Answer::NoAgent, "zone", "Asia/Seoul", "UTC", "time-auth-required"),
        (Answer::Denied, "zone", "Asia/Seoul", "UTC", "time-auth-denied"),
        (Answer::Cancelled, "ntp", "on", "off", "time-auth-cancelled"),
    ] {
        let bus = super::super::tests::PrivateBus::start();
        let client = bus.client().await;
        let server = bus.client().await;
        let service = TimeService::new(answer);
        let writes = service.writes.clone();
        server.object_server().at(TIMEDATE_PATH, service).await.unwrap();
        server.request_name(TIMEDATE).await.unwrap();
        let error = set_clock(&client, kind, target, expected).await.unwrap_err();
        assert_eq!(error.code, code);
        // The observed state still comes back, so the card keeps showing the truth.
        let value = error.value.unwrap();
        assert_eq!((value["zone"].as_str(), value["ntp"].as_bool()), (Some("UTC"), Some(false)));
        assert_eq!(*writes.lock().unwrap(), [true], "no automatic retry after a refusal");
    }
}

/// 2026-12-24T09:30Z in microseconds.
const TYPED_USEC: i64 = 1_798_104_600_000_000;

async fn time_service(bus: &super::super::tests::PrivateBus, service: TimeService) -> (Connection, Shared<bool>, Shared<(i64, bool)>) {
    let (writes, set) = (service.writes.clone(), service.set.clone());
    let server = bus.client().await;
    server.object_server().at(TIMEDATE_PATH, service).await.unwrap();
    server.request_name(TIMEDATE).await.unwrap();
    (server, writes, set)
}

#[test]
fn hand_set_times_are_checked_before_any_request() {
    for (target, expected) in [("2026-12-24 09:30", "UTC"), ("2019-12-31T23:59", "UTC"), ("2101-01-01T00:00", "UTC"),
                               ("2026-02-29T09:30", "UTC"), ("2026-12-24T24:00", "UTC"), ("2026-12-24T09:30", "../x")] {
        assert_eq!(time_settings(Some(("time", target, expected))).unwrap_err().code, "time-value", "{target} {expected}");
    }
}

#[tokio::test(flavor = "current_thread")]
#[ignore = "requires a private dbus-daemon executable; explicitly run in CI"]
async fn private_bus_manual_time_is_set_once_and_read_back() {
    for answer in [Answer::Allow, Answer::Stuck] {
        let bus = super::super::tests::PrivateBus::start();
        let client = bus.client().await;
        let (_server, writes, set) = time_service(&bus, TimeService::new(answer)).await;
        let read = read_clock(&client).await.unwrap();
        assert_eq!(read.value()["manualNow"], json!("2019-06-01T00:00"), "a stale clock is shown as it is");
        assert_eq!(set_clock(&client, "time", "2026-12-24T09:30", "Asia/Seoul").await.unwrap_err().code, "time-changed");
        assert_eq!(set_clock(&client, "time", "2019-12-31T23:59", "UTC").await.unwrap_err().code, "time-value");
        assert!(writes.lock().unwrap().is_empty(), "a stale zone or invalid value never reaches timedated");
        let result = set_clock(&client, "time", "2026-12-24T09:30", "UTC").await;
        assert_eq!(*writes.lock().unwrap(), [true], "one interactive request, never retried");
        assert_eq!(*set.lock().unwrap(), [(TYPED_USEC, false)], "an absolute UTC instant");
        if answer == Answer::Stuck {
            let error = result.unwrap_err();
            assert_eq!((error.code, &error.value.unwrap()["manualNow"]), ("time-unconfirmed", &json!("2019-06-01T00:00")));
            continue;
        }
        let value = result.unwrap();
        assert_eq!((&value["manualNow"], &value["ntp"]), (&json!("2026-12-24T09:30"), &json!(false)));
        // With NTP on the request is refused here, before timedated is asked.
        set_clock(&client, "ntp", "on", "off").await.unwrap();
        let error = set_clock(&client, "time", "2026-12-25T10:00", "UTC").await.unwrap_err();
        assert_eq!((error.code, error.value.unwrap()["ntp"].as_bool()), ("time-ntp-active", Some(true)));
        assert_eq!(set.lock().unwrap().len(), 1);
    }
}

#[tokio::test(flavor = "current_thread")]
#[ignore = "requires a private dbus-daemon executable; explicitly run in CI"]
async fn private_bus_manual_time_refusals_are_reported_once() {
    for (answer, code) in [(Answer::NoAgent, "time-auth-required"), (Answer::Denied, "time-auth-denied"),
                           (Answer::Cancelled, "time-auth-cancelled"), (Answer::NtpRace, "time-ntp-active")] {
        let bus = super::super::tests::PrivateBus::start();
        let client = bus.client().await;
        let (_server, writes, set) = time_service(&bus, TimeService::new(answer)).await;
        let error = set_clock(&client, "time", "2026-12-24T09:30", "UTC").await.unwrap_err();
        assert_eq!(error.code, code);
        let value = error.value.unwrap();
        assert_eq!(value["manualNow"], json!("2019-06-01T00:00"), "the observed clock still comes back");
        assert_eq!(value["ntp"].as_bool(), Some(answer == Answer::NtpRace));
        assert_eq!((&*writes.lock().unwrap(), set.lock().unwrap().len()), (&vec![true], 1), "no automatic retry after a refusal");
    }
}

#[test]
fn helper_exit_rechecks_boot_deadline_after_eof() {
    let mut child = Command::new("/bin/sh").args(["-c", "exit 0"]).spawn().unwrap();
    child.wait().unwrap();
    let deadline = Duration::from_secs(10);
    assert_eq!(collect_exit(&mut child, deadline, || deadline).unwrap(), None);
    let mut ticks = [Duration::from_secs(9), deadline].into_iter();
    assert_eq!(collect_exit(&mut child, deadline, || ticks.next().unwrap()).unwrap(), None);
    assert_eq!(collect_exit(&mut child, deadline, || Duration::from_secs(9)).unwrap(), Some(0));
}

#[test]
fn flatpak_requests_are_checked_before_flatpak_runs() {
    let ask = |words: &[&str]| dispatch(&words.iter().map(|word| word.to_string()).collect::<Vec<_>>());
    for bad in [&["flatpak-permissions"][..], &["flatpak-permissions", "org.example.App", "user", "x"], &["apps-store-status", "x"]] {
        assert!(ask(bad).is_none(), "{bad:?}");
    }
    let code = |words: &[&str]| ask(words).expect("dispatched").expect_err("refused").code;
    let long = format!("org.example.{}", "a".repeat(250));
    for id in ["", "org.example", "org..example.App", "org.example.1App", "-org.example.App", "org.ex-ample.App", ".org.example.App",
               "org.example.App.", "org/example.App.x", "org.example.App;x", "org.example.Äpp", "org.example.App\n", "org.example.App x", long.as_str()] {
        assert_eq!(code(&["flatpak-permissions", id]), "flatpak-app-invalid", "{id:?}");
    }
    for bad in [&["flatpak-permissions", "org.example.App", "both"][..], &["flatpak-permissions", "org.example.App", "--user"],
                &["flatpak-apps", "--refresh"], &["flatpak-apps", "--online", "x"], &["flatpak-apps", ""]] {
        assert_eq!(code(bad), "flatpak-option-invalid", "{bad:?}");
    }
}

#[test]
fn helper_tools_run_in_the_c_locale_unless_asked() {
    let locale = |chosen: Option<&str>| {
        let mut command = Command::new("/bin/sh");
        command.args(["-c", "printf %s \"$LC_ALL\""]).stdin(Stdio::null());
        if let Some(chosen) = chosen { command.env("LC_ALL", chosen); }
        run_tool(command, Duration::from_secs(2), 64).map(|(code, raw)| (code, String::from_utf8(raw).unwrap()))
    };
    let mut printer = Command::new("/bin/sh");
    printer.args(["-c", "printf %s \"$LC_ALL\""]);
    assert_eq!(run_tool_in(printer, Duration::from_secs(2), 64, "C.UTF-8"), Some((0, b"C.UTF-8".to_vec())));
    assert_eq!(locale(None), Some((0, "C".into())));
    assert_eq!(locale(Some("C.UTF-8")), Some((0, "C.UTF-8".into())));
}

#[test]
fn helper_collects_complete_output_and_bounds_post_eof_wait() {
    let command = |body: &str| {
        let mut command = Command::new("/bin/sh");
        command.args(["-c", body]).stdin(Stdio::null());
        command
    };
    assert_eq!(run_tool(command("printf secure"), Duration::from_secs(2), 6), Some((0, b"secure".to_vec())));
    assert!(run_tool(command("printf securex"), Duration::from_secs(2), 6).is_none());
    assert_eq!(run_tool(command("exit 3"), Duration::from_secs(2), 0), Some((3, Vec::new())));
    let start = Instant::now();
    assert!(run_tool(command("exec 1>&-; exec sleep 3"), Duration::from_millis(100), 64).is_none());
    assert!(start.elapsed() < Duration::from_secs(2));
    assert!(run_tool(command("printf secure"), Duration::ZERO, 64).is_none());
}
