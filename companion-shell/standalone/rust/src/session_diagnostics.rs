// SPDX-License-Identifier: MIT
//! `--helper diagnostics`: what can be observed of this session, matching
//! session_diagnostics.py. Read only: no service is started, and no path, bus
//! name or input context is reported.
use super::{media_privacy, session_actions::control, shell_helpers::{refusal, which, Reply}};
use crate::auto_lock::managed_status;
use futures_util::future::join_all;
use serde_json::{json, Map, Value};
use std::{collections::HashSet, env, fs, os::unix::fs::FileTypeExt, path::{Path, PathBuf}, time::Duration};
use tokio::time::{timeout, timeout_at, Instant};
use zbus::{zvariant::{DynamicType, OwnedValue}, Connection, Message};

const BUS: &str = "org.freedesktop.DBus";
const BUS_PATH: &str = "/org/freedesktop/DBus";
const PORTAL_PATH: &str = "/org/freedesktop/portal/desktop";
const FCITX: &str = "org.fcitx.Fcitx5";
const CONTROLLER: &str = "org.fcitx.Fcitx.Controller1";
const PORTALS: [&str; 4] = ["ScreenCast", "Screenshot", "FileChooser", "GlobalShortcuts"];
const SERVICES: [(&str, &str); 6] = [("portal", "org.freedesktop.portal.Desktop"), ("fcitx5", FCITX),
    ("screensaver", "org.freedesktop.ScreenSaver"), ("notifications", "org.freedesktop.Notifications"),
    ("tray", "org.kde.StatusNotifierWatcher"), ("impanel", "org.kde.impanel")];
const OWNED: [&str; 4] = ["notifications", "tray", "impanel", "fcitx5"];
const ANSWER: Duration = Duration::from_secs(3);
/// Within the shell's own limit, even if several services stall.
const TOTAL: Duration = Duration::from_secs(12);

#[derive(Clone, Debug, PartialEq)]
enum Owner { Unknown, Absent, Named(String) }

struct Observer<'a> { conn: &'a Connection, shell: &'a Path }

impl Observer<'_> {
    async fn call(&self, to: &str, path: &str, interface: &str, method: &str, body: &(impl serde::Serialize + DynamicType)) -> zbus::Result<std::sync::Arc<Message>> {
        match timeout(ANSWER, self.conn.call_method(Some(to), path, Some(interface), method, body)).await {
            Ok(reply) => reply.map(std::sync::Arc::new),
            Err(_) => Err(zbus::Error::Failure("no answer".into())),
        }
    }

    async fn owner(&self, name: &str) -> Owner {
        match self.call(BUS, BUS_PATH, BUS, "GetNameOwner", &(name,)).await {
            Ok(reply) => reply.body().deserialize().map_or(Owner::Unknown, Owner::Named),
            Err(zbus::Error::MethodError(error, ..)) if error.as_str() == "org.freedesktop.DBus.Error.NameHasNoOwner" => Owner::Absent,
            Err(_) => Owner::Unknown,
        }
    }

    /// Whether this desktop itself provides the service.
    async fn identity(&self, name: &str, owner: &Owner) -> &'static str {
        let owner = match owner { Owner::Named(owner) => owner, Owner::Absent => return "unavailable", Owner::Unknown => return "unknown" };
        let pid = match self.call(BUS, BUS_PATH, BUS, "GetConnectionUnixProcessID", &(owner,)).await {
            Ok(reply) => reply.body().deserialize::<u32>().ok().filter(|pid| *pid > 0),
            Err(_) => None,
        };
        match pid.and_then(|pid| self.ours(name, pid)) { Some(true) => "ready", Some(false) => "external-owner", None => "unknown" }
    }

    fn ours(&self, name: &str, pid: u32) -> Option<bool> {
        let process = PathBuf::from(format!("/proc/{pid}"));
        let program = process.join("exe").canonicalize().ok()?;
        let argument = |test: &dyn Fn(usize, &[u8]) -> bool| {
            Some(fs::read(process.join("cmdline")).ok()?.split(|byte| *byte == 0).enumerate().any(|(index, text)| test(index, text)))
        };
        match (name, program.file_name()?.to_str()?) {
            ("fcitx5", program) => Some(program == "fcitx5"),
            ("impanel", _) => {
                if program != env::current_exe().ok()? { return Some(false); }
                argument(&|index, text| index == 1 && text == b"--kimpanel")
            }
            // The shell started this helper.
            (_, "qs" | "quickshell") => {
                if pid == std::os::unix::process::parent_id() { return Some(true); }
                let shell = self.shell.to_str().filter(|shell| !shell.is_empty())?;
                argument(&|_, text| text == shell.as_bytes())
            }
            _ => Some(false),
        }
    }

    async fn portal(&self, owner: &str, name: &str) -> Value {
        let body = (format!("org.freedesktop.portal.{name}"), "version");
        let reply = self.call(owner, PORTAL_PATH, "org.freedesktop.DBus.Properties", "Get", &body).await;
        let version = reply.ok().and_then(|reply| u32::try_from(reply.body().deserialize::<OwnedValue>().ok()?).ok());
        version.filter(|version| *version > 0).map_or(Value::Null, Value::from)
    }

    async fn controller<T>(&self, owner: &str, method: &str, body: &(impl serde::Serialize + DynamicType)) -> Option<T>
    where T: serde::de::DeserializeOwned + zbus::zvariant::Type {
        let reply = self.call(owner, "/controller", CONTROLLER, method, body).await.ok()?;
        let body = reply.body();
        body.deserialize().ok()
    }

    /// The current group's methods. Its name and layouts are the user's own.
    async fn input_methods(&self, owner: &str) -> Option<Value> {
        let valid = |id: &str| (1..=128).contains(&id.len()) && id.bytes().all(|b| b.is_ascii_alphanumeric() || b"_.+-".contains(&b));
        let current: String = self.controller(owner, "CurrentInputMethod", &()).await?;
        let group: String = self.controller(owner, "CurrentInputMethodGroup", &()).await?;
        if !(current.is_empty() || valid(&current)) || !(1..=256).contains(&group.chars().count()) || group.chars().any(|c| c < ' ') { return None; }
        let (_, entries): (String, Vec<(String, String)>) = self.controller(owner, "InputMethodGroupInfo", &(&group,)).await?;
        let ids: Vec<String> = entries.into_iter().map(|(id, _)| id).collect();
        if ids.len() > 128 || !ids.iter().all(|id| valid(id)) || ids.iter().collect::<HashSet<_>>().len() != ids.len() { return None; }
        // One group's list is never shown with another's selection.
        if self.controller::<String>(owner, "CurrentInputMethodGroup", &()).await? != group
            || self.controller::<String>(owner, "CurrentInputMethod", &()).await? != current
            || self.owner(FCITX).await != Owner::Named(owner.to_owned())
            || !(current.is_empty() || ids.contains(&current)) { return None; }
        Some(json!({"current": if current.is_empty() { Value::Null } else { current.into() }, "configured": ids}))
    }

    /// The state, whose it is and the details of one service.
    async fn service(&self, name: &str, bus_name: &str) -> (Owner, &'static str, Value) {
        let mut owner = self.owner(bus_name).await;
        let mut identity = if OWNED.contains(&name) { self.identity(name, &owner).await } else { "unknown" };
        let mut detail = Value::Null;
        if let Owner::Named(address) = &owner {
            detail = match name {
                "portal" => join_all(PORTALS.map(|portal| self.portal(address, portal))).await.into(),
                "fcitx5" => self.input_methods(address).await.into(),
                _ => Value::Null,
            };
            // It may have been replaced meanwhile.
            let current = self.owner(bus_name).await;
            if current != owner {
                identity = if current == Owner::Absent { "unavailable" } else { "unknown" };
                (owner, detail) = (current, Value::Null);
            }
        }
        (owner, identity, detail)
    }
}

fn var(name: &str) -> String { env::var(name).unwrap_or_default() }

fn socket(path: &Path) -> bool { path.is_absolute() && fs::metadata(path).is_ok_and(|info| info.file_type().is_socket()) }

/// Only well-known values are reported.
fn input_module(value: &str) -> &str {
    let value = value.strip_prefix("@im=").unwrap_or(value);
    match value { "" => "unset", "fcitx" | "fcitx5" | "ibus" | "xim" | "wayland" | "none" => value, _ => "other" }
}

async fn observe(conn: Option<Connection>, shell: &Path) -> Vec<(Owner, &'static str, Value)> {
    let unknown = || (Owner::Unknown, "unknown", Value::Null);
    let Some(conn) = conn else { return SERVICES.map(|_| unknown()).into() };
    let observer = Observer { conn: &conn, shell };
    let deadline = Instant::now() + TOTAL;
    join_all(SERVICES.map(|(name, bus_name)| {
        let observer = &observer;
        async move { timeout_at(deadline, observer.service(name, bus_name)).await.unwrap_or_else(|_| unknown()) }
    })).await
}

fn report(found: Vec<(Owner, &'static str, Value)>) -> Value {
    let (mut states, mut ownership, mut methods, mut portals) = (Map::new(), Map::new(), Value::Null, Value::Null);
    for ((name, _), (owner, identity, detail)) in SERVICES.into_iter().zip(found) {
        let state = match owner { Owner::Named(_) => "running", Owner::Absent => "not-running", Owner::Unknown => "unknown" };
        states.insert(name.into(), state.into());
        if OWNED.contains(&name) { ownership.insert(name.into(), identity.into()); }
        match name { "portal" => portals = detail, "fcitx5" => methods = detail, _ => () }
    }
    let portals: Map<String, Value> = PORTALS.iter().enumerate().map(|(index, name)| ((*name).into(), portals[index].clone())).collect();
    let backend = match var("MARSHMALLOW_COMPOSITOR") {
        name if ["kwin", "wayfire", "labwc", "hyprland", "niri", "ext-toplevel", "marshmallow"].contains(&name.as_str()) => name,
        _ => "unknown".into(),
    };
    let (runtime, display) = (PathBuf::from(var("XDG_RUNTIME_DIR")), var("WAYLAND_DISPLAY"));
    let tools: Map<String, Value> = ["fcitx5", "fcitx5-remote", "pipewire", "wireplumber", "grim", "slurp", "swaylock", "spectacle",
        "hyprsunset", "gammastep", "wlsunset", "lpstat", "cancel", "pw-dump"].into_iter().map(|name| (name.into(), which(name).is_some().into())).collect();
    let modules: Map<String, Value> = ["GTK_IM_MODULE", "QT_IM_MODULE", "XMODIFIERS"].into_iter()
        .map(|name| (name.into(), input_module(&var(name)).into())).collect();
    let (control_runtime, endpoint) = control();
    json!({"schema": 1, "backend": backend, "waylandSocket": !display.is_empty() && socket(&runtime.join(&display)),
        "pipewireSocket": socket(&runtime.join("pipewire-0")), "ownership": ownership, "services": states,
        "managedSession": managed_status(&control_runtime, &endpoint), "portalVersions": portals, "tools": tools,
        "imeEnvironment": modules, "inputMethods": methods, "privacyIndicators": media_privacy::detection(),
        "note": "Read-only observations; running interfaces do not prove capture, lock or IME functionality."})
}

pub(super) fn run(shell: &str) -> Reply<Value> {
    if var("MARSHMALLOW_STANDALONE") != "1" { return Err(refusal("unsupported", "독립 세션에서만 점검할 수 있습니다.")); }
    let runtime = tokio::runtime::Builder::new_current_thread().enable_all().build()
        .map_err(|_| refusal("diagnostics-unavailable", "점검에 실패했습니다. 다시 확인하세요."))?;
    let found = runtime.block_on(async {
        let conn = timeout(ANSWER, Connection::session()).await.ok().and_then(Result::ok);
        observe(conn, Path::new(shell)).await
    });
    Ok(report(found))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_known_input_modules_are_reported() {
        for (value, shown) in [("", "unset"), ("fcitx", "fcitx"), ("@im=fcitx5", "fcitx5"), ("@im=", "unset"), ("/home/me/x", "other")] {
            assert_eq!(input_module(value), shown, "{value}");
        }
    }

    #[test]
    fn an_unreachable_bus_leaves_everything_unknown() {
        let runtime = tokio::runtime::Builder::new_current_thread().enable_all().build().unwrap();
        let value = report(runtime.block_on(observe(None, Path::new(""))));
        for (name, _) in SERVICES { assert_eq!(value["services"][name], "unknown"); }
        for name in OWNED { assert_eq!(value["ownership"][name], "unknown"); }
        for name in PORTALS { assert_eq!(value["portalVersions"][name], Value::Null); }
        assert_eq!(value["inputMethods"], Value::Null);
        assert_eq!(value["privacyIndicators"]["microphone"], "pipewire");
        assert_eq!(value["privacyIndicators"]["undetected"], json!(["direct-camera", "screencopy"]));
    }
}
