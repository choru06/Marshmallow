// SPDX-License-Identifier: MIT
//! One device snapshot for the control center: `--device-status status|glance
//! [wifi|bluetooth|sound]...`. The trailing names are fields the shell already
//! receives live; they are not read again and reported as null. Replaces
//! bridge.py's `status` and `glance` in the standalone session: D-Bus and sysfs
//! are read here, and only PipeWire's volume still needs `wpctl`.
use super::{backlight_value, bluetooth, network, shell_helpers::run_tool, unique_owner, BLUEZ, BUS, DEADLINE, NM};
use crate::capture::which_in;
use serde_json::{json, Value};
use std::{env, fs, io, path::Path,
          process::{Command, Stdio}, thread, time::Duration};
use tokio::time::timeout;
use zbus::{Connection, Proxy};

const TOOL_LIMIT: Duration = Duration::from_secs(4);
const MAX_OUTPUT: usize = 65536;
const NOTIFICATIONS: &str = "org.freedesktop.Notifications";
const SINK: &str = "@DEFAULT_AUDIO_SINK@";
const SOURCE: &str = "@DEFAULT_AUDIO_SOURCE@";

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
struct Request { full: bool, wifi: bool, bluetooth: bool, sound: bool }

fn parse(args: &[String]) -> Option<Request> {
    let (verb, live) = args.split_first()?;
    let full = match verb.as_str() { "status" => true, "glance" => false, _ => return None };
    let mut request = Request { full, wifi: true, bluetooth: full, sound: full };
    for field in live {
        match field.as_str() {
            "wifi" => request.wifi = false,
            "bluetooth" => request.bluetooth = false,
            "sound" => request.sound = false,
            _ => return None,
        }
    }
    Some(request)
}

// ---- PipeWire ------------------------------------------------------------------

fn tool_output(mut command: Command, limit: Duration) -> Option<String> {
    command.stdin(Stdio::null());
    let (0, raw) = run_tool(command, limit, MAX_OUTPUT)? else { return None };
    Some(String::from_utf8_lossy(&raw).into_owned())
}

/// `Volume: 0.55 [MUTED]`
fn parse_volume(status: &str) -> Option<Value> {
    let amount = status.split("Volume:").skip(1).find_map(|rest| {
        let rest = rest.trim_start();
        let end = rest.find(|c: char| !c.is_ascii_digit() && c != '.').unwrap_or(rest.len());
        (end > 0).then_some(&rest[..end])
    })?;
    let percent = (amount.parse::<f64>().ok()? * 100.0).round();
    // JSON integers only, as the shell's slider expects.
    (percent.is_finite() && percent < 1e9)
        .then(|| json!({"value": percent as u64, "muted": status.contains("[MUTED]")}))
}

pub(super) fn volume(wpctl: Option<&Path>, target: &str) -> Value {
    wpctl.and_then(|tool| {
        let mut command = Command::new(tool);
        command.args(["get-volume", target]);
        parse_volume(&tool_output(command, TOOL_LIMIT)?)
    }).unwrap_or(Value::Null)
}

pub(super) fn microphone(volume: Value) -> Value {
    match volume {
        Value::Object(mut sound) => { sound.insert("available".into(), json!(true)); Value::Object(sound) }
        _ => json!({"available": false, "muted": false}),
    }
}

// ---- D-Bus ---------------------------------------------------------------------

/// The named field of a service's record; null if it is absent or unreadable.
async fn field(conn: &Option<Connection>, service: &str, name: &str) -> Value {
    let Some(conn) = conn else { return Value::Null };
    let read = async {
        let Some(owner) = unique_owner(conn, service).await? else { return Ok(Value::Null) };
        let mut value = if service == NM { network(conn, &owner).await? } else { bluetooth(conn, &owner).await? };
        zbus::Result::Ok(value[name].take())
    };
    timeout(DEADLINE, read).await.ok().and_then(Result::ok).unwrap_or(Value::Null)
}

/// Who answers org.freedesktop.Notifications: "shell", "plasma", another name, or "".
fn notifier_name(comm: &str) -> &str {
    match comm { "qs" | "quickshell" => "shell", "plasmashell" => "plasma", other => other }
}

async fn notifier(conn: &Connection) -> zbus::Result<String> {
    let Some(owner) = unique_owner(conn, NOTIFICATIONS).await? else { return Ok(String::new()) };
    let bus = Proxy::new(conn, BUS, "/org/freedesktop/DBus", BUS).await?;
    let pid: u32 = bus.call("GetConnectionUnixProcessID", &(owner,)).await?;
    let comm = fs::read(format!("/proc/{pid}/comm"))?;
    Ok(notifier_name(String::from_utf8_lossy(&comm).trim()).to_owned())
}

async fn connect(wanted: bool, connection: impl std::future::Future<Output = zbus::Result<Connection>>) -> Option<Connection> {
    if !wanted { return None; }
    timeout(DEADLINE, connection).await.ok()?.ok()
}

async fn bus_fields(request: Request) -> (Value, Value, String) {
    let ((wifi, bluetooth), name) = tokio::join!(
        async {
            let system = connect(request.wifi || request.bluetooth, Connection::system()).await;
            let wifi = async { if request.wifi { field(&system, NM, "wifi").await } else { Value::Null } };
            let bluetooth = async { if request.bluetooth { field(&system, BLUEZ, "bluetooth").await } else { Value::Null } };
            tokio::join!(wifi, bluetooth)
        },
        async {
            let session = connect(request.full, Connection::session()).await?;
            timeout(DEADLINE, notifier(&session)).await.ok()?.ok()
        }
    );
    (wifi, bluetooth, name.unwrap_or_default())
}

// ---- the reply -----------------------------------------------------------------

fn snapshot(request: Request) -> io::Result<Value> {
    let runtime = tokio::runtime::Builder::new_current_thread().enable_all().build()?;
    let wpctl = if request.full { which_in(env::var_os("PATH").as_deref(), "wpctl") } else { None };
    let wpctl = wpctl.as_deref();
    // Independent reads: one slow service must not delay the others in turn.
    let (sound, mic, (wifi, bluetooth, notifier)) = thread::scope(|scope| {
        let sound = request.sound.then(|| scope.spawn(move || volume(wpctl, SINK)));
        let mic = request.full.then(|| scope.spawn(move || volume(wpctl, SOURCE)));
        let bus = runtime.block_on(bus_fields(request));
        let join = |reader: Option<thread::ScopedJoinHandle<'_, Value>>|
            reader.and_then(|reader| reader.join().ok()).unwrap_or(Value::Null);
        (join(sound), join(mic), bus)
    });
    // "dnd" is the shell's own notification state here, never plasmanotifyrc.
    if !request.full { return Ok(json!({"wifi": wifi, "dnd": null})); }
    Ok(json!({"sound": sound, "mic": microphone(mic), "brightness": backlight_value(false)["brightness"],
              "wifi": wifi, "bluetooth": bluetooth, "dnd": null, "notifier": notifier}))
}

pub fn run(args: &[String], emit: fn(&Value) -> io::Result<()>) -> io::Result<u8> {
    let Some(request) = parse(args) else { return Ok(2) };
    emit(&json!({"ok": true, "value": snapshot(request)?}))?;
    Ok(0)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::time::Instant;

    fn request(args: &[&str]) -> Option<Request> {
        parse(&args.iter().map(|arg| arg.to_string()).collect::<Vec<_>>())
    }

    #[test]
    fn only_known_verbs_and_live_fields_are_accepted() {
        assert_eq!(request(&["status"]), Some(Request { full: true, wifi: true, bluetooth: true, sound: true }));
        assert_eq!(request(&["status", "wifi", "sound"]), Some(Request { full: true, wifi: false, bluetooth: true, sound: false }));
        // A glance never reads more than Wi-Fi.
        assert_eq!(request(&["glance"]), Some(Request { full: false, wifi: true, bluetooth: false, sound: false }));
        for bad in [&[][..], &["status-live"], &["status", "mic"], &["glance", ""], &["wifi"]] {
            assert_eq!(request(bad), None, "{bad:?}");
        }
    }

    #[test]
    fn volumes_match_the_python_helper() {
        assert_eq!(parse_volume("Volume: 0.55\n"), Some(json!({"value": 55, "muted": false})));
        assert_eq!(parse_volume("Volume: 1.20 [MUTED]\n"), Some(json!({"value": 120, "muted": true})));
        assert_eq!(parse_volume("Volume: none\nVolume:0.07"), Some(json!({"value": 7, "muted": false})));
        for bad in ["", "Volume: ", "Volume: 1.2.3", "0.5", &format!("Volume: {}", "9".repeat(400))] {
            assert_eq!(parse_volume(bad), None, "{bad}");
        }
        assert_eq!(microphone(json!({"value": 40, "muted": true})), json!({"available": true, "value": 40, "muted": true}));
        assert_eq!(microphone(Value::Null), json!({"available": false, "muted": false}));
    }

    fn shell(script: &str, limit: Duration) -> Option<String> {
        let mut command = Command::new("/bin/sh");
        command.args(["-c", script]);
        tool_output(command, limit)
    }

    #[test]
    fn a_failed_stalled_or_endless_tool_is_unknown() {
        assert_eq!(shell("echo $LC_ALL", TOOL_LIMIT).as_deref(), Some("C\n"));
        assert_eq!(shell("echo Volume: 0.5; exit 3", TOOL_LIMIT), None);
        assert_eq!(shell("exec cat /dev/zero", TOOL_LIMIT), None);
        let started = Instant::now();
        // Stalled before EOF, and after closing its output.
        assert_eq!(shell("echo Volume: 0.5; exec sleep 20", Duration::from_millis(200)), None);
        assert_eq!(shell("exec >&-; exec sleep 20", Duration::from_millis(200)), None);
        // A background process holding the pipe open is not waited for either.
        assert_eq!(shell("sleep 3 & echo done", Duration::from_millis(200)), None);
        assert!(started.elapsed() < Duration::from_secs(3));
    }

    #[test]
    fn notification_owners_have_stable_names() {
        for (comm, name) in [("qs", "shell"), ("quickshell", "shell"), ("plasmashell", "plasma"), ("dunst", "dunst"), ("", "")] {
            assert_eq!(notifier_name(comm), name);
        }
    }

    #[tokio::test(flavor = "current_thread")]
    #[ignore = "requires a private dbus-daemon executable; explicitly run in CI"]
    async fn private_bus_notifier_is_its_owners_process_and_missing_services_are_null() {
        let bus = super::super::tests::PrivateBus::start();
        let client = bus.client().await;
        assert_eq!(notifier(&client).await.unwrap(), "");
        let server = bus.client().await;
        server.request_name(NOTIFICATIONS).await.unwrap();
        let comm = fs::read_to_string(format!("/proc/{}/comm", std::process::id())).unwrap();
        assert_eq!(notifier(&client).await.unwrap(), comm.trim());
        let conn = Some(client);
        assert_eq!(field(&conn, NM, "wifi").await, Value::Null);
        assert_eq!(field(&conn, BLUEZ, "bluetooth").await, Value::Null);
        assert_eq!(field(&None, NM, "wifi").await, Value::Null);
    }
}
