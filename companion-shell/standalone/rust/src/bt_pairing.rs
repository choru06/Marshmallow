// SPDX-License-Identifier: MIT
//! User-started Bluetooth discovery and pairing over BlueZ D-Bus.
//!
//! Nothing touches the system bus until the shell sends a request. Discovery
//! runs on the single powered adapter only, is bounded, and stops on request,
//! on timeout, before pairing and when the process exits (BlueZ ends a
//! client's discovery session with its connection). An org.bluez.Agent1 is
//! registered only while one pairing runs and only answers for that device.
//! The adapter is never powered, a pairing is never retried, and only devices
//! this worker listed (unpaired) or BlueZ reports as paired can be targeted.
use crate::services::{unique_owner, valid_mac};
use serde_json::{json, Value};
use std::{collections::{HashMap, HashSet}, future::Future, io, pin::Pin, sync::{Arc, Mutex}, time::Duration};
use tokio::sync::{mpsc, oneshot};
use zbus::{message::Header, zvariant::{ObjectPath, OwnedObjectPath, OwnedValue}, Connection, Proxy};

const BLUEZ: &str = "org.bluez";
const ADAPTER: &str = "org.bluez.Adapter1";
const DEVICE: &str = "org.bluez.Device1";
const AGENT_MANAGER: &str = "org.bluez.AgentManager1";
const AGENT_PATH: &str = "/org/marshmallow/BluetoothPairingAgent";
pub const ACTION: &str = "bt-pairing-action";
pub const STATE: &str = "bt-pairing";
const CALL_TIMEOUT: Duration = Duration::from_secs(4);
const MAX_NEARBY: usize = 24;
const MAX_NAME: usize = 64;

#[derive(Clone, Copy, Debug)]
pub struct Limits {
    pub discovery: Duration,
    pub pair: Duration,
    pub prompt: Duration,
    pub connect: Duration,
    pub refresh: Duration,
}
impl Default for Limits {
    fn default() -> Self {
        // BlueZ cancels an unanswered agent request after 60 s; answer first.
        Self { discovery: Duration::from_secs(30), pair: Duration::from_secs(60), prompt: Duration::from_secs(30),
               connect: Duration::from_secs(20), refresh: Duration::from_secs(1) }
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Verb { DiscoverStart, DiscoverStop, Pair(String), Confirm(bool), Cancel, Remove(String) }
impl Verb {
    fn name(&self) -> &'static str {
        match self {
            Verb::DiscoverStart => "discover-start", Verb::DiscoverStop => "discover-stop", Verb::Pair(_) => "pair",
            Verb::Confirm(_) => "confirm", Verb::Cancel => "cancel", Verb::Remove(_) => "remove",
        }
    }
}

#[derive(Clone, Debug)]
pub struct PairingRequest { id: u64, verb: Verb }
impl PairingRequest {
    /// Exact key sets only; addresses are normalized to upper case.
    pub fn parse(v: &Value) -> Option<Self> {
        let keys = v.as_object()?.len();
        if v["version"] != 1 || v["kind"] != ACTION { return None; }
        let id = v["requestId"].as_u64().filter(|n| (1..=2_147_483_647).contains(n))?;
        let address = || v["address"].as_str().filter(|a| valid_mac(a)).map(str::to_ascii_uppercase);
        let verb = match v["verb"].as_str()? {
            "discover-start" if keys == 4 => Verb::DiscoverStart,
            "discover-stop" if keys == 4 => Verb::DiscoverStop,
            "cancel" if keys == 4 => Verb::Cancel,
            "pair" if keys == 5 => Verb::Pair(address()?),
            "remove" if keys == 5 => Verb::Remove(address()?),
            "confirm" if keys == 5 => Verb::Confirm(v["accept"].as_bool()?),
            _ => return None,
        };
        Some(Self { id, verb })
    }
    pub fn reply(&self, error: &str) -> Value {
        json!({"version":1,"kind":ACTION,"requestId":self.id,"verb":self.verb.name(),"ok":error.is_empty(),"error":error})
    }
}
pub fn invalid(v: &Value) -> Value {
    json!({"version":1,"kind":ACTION,"requestId":v["requestId"].as_u64().filter(|n| (1..=2_147_483_647).contains(n)),
           "verb":null,"ok":false,"error":"invalid-action"})
}

type Properties = HashMap<String, OwnedValue>;
fn boolean(props: &Properties, key: &str) -> Option<bool> { props.get(key).and_then(|v| bool::try_from(v).ok()) }
fn string<'a>(props: &'a Properties, key: &str) -> Option<&'a str> { props.get(key).and_then(|v| <&str>::try_from(v).ok()) }

/// Only a real advertised name; BlueZ fills Alias with the address otherwise.
fn clean_name(name: Option<&str>, address: &str) -> Option<String> {
    let name = name?.trim();
    if name.is_empty() || name.chars().any(char::is_control) { return None; }
    let plain = |s: &str| s.replace(['-', '_'], ":").to_ascii_uppercase();
    if plain(name) == address { return None; }
    Some(name.chars().take(MAX_NAME).collect())
}
pub(crate) fn device_kind(icon: Option<&str>) -> &'static str {
    match icon.unwrap_or("") {
        icon if icon.starts_with("audio-") => "audio",
        "input-keyboard" => "keyboard",
        "input-mouse" | "input-tablet" => "mouse",
        "input-gaming" => "gamepad",
        "phone" => "phone",
        "computer" => "computer",
        _ => "other",
    }
}
fn signal_level(rssi: i16) -> u8 { if rssi >= -60 { 3 } else if rssi >= -75 { 2 } else { 1 } }

#[derive(Clone, Debug)]
struct DeviceRow {
    path: OwnedObjectPath, adapter: String, address: String, name: Option<String>, kind: &'static str,
    rssi: Option<i16>, paired: bool, blocked: bool,
}
#[derive(Debug, Default)]
struct Objects { adapters: Vec<(OwnedObjectPath, bool)>, agent_manager: bool, devices: Vec<DeviceRow> }
impl Objects {
    fn adapter(&self) -> Result<&(OwnedObjectPath, bool), &'static str> {
        match self.adapters.as_slice() { [one] => Ok(one), [] => Err("unavailable"), _ => Err("ambiguous-adapter") }
    }
    fn on_adapter<'a>(&'a self, adapter: &'a str) -> impl Iterator<Item = &'a DeviceRow> + 'a {
        self.devices.iter().filter(move |row| row.adapter == adapter)
    }
}

fn read_objects(objects: &zbus::fdo::ManagedObjects) -> Objects {
    let mut result = Objects::default();
    for (path, interfaces) in objects {
        for (interface, props) in interfaces {
            match interface.as_str() {
                ADAPTER => result.adapters.push((path.clone(), boolean(props, "Powered").unwrap_or(false))),
                AGENT_MANAGER => result.agent_manager = true,
                DEVICE => {
                    let Some(address) = string(props, "Address").filter(|a| valid_mac(a)).map(str::to_ascii_uppercase) else { continue };
                    let adapter = props.get("Adapter").and_then(|v| v.downcast_ref::<ObjectPath>().ok()).map(|p| p.to_string()).unwrap_or_default();
                    result.devices.push(DeviceRow {
                        path: path.clone(), adapter, name: clean_name(string(props, "Name"), &address), address,
                        kind: device_kind(string(props, "Icon")), rssi: props.get("RSSI").and_then(|v| i16::try_from(v).ok()),
                        paired: boolean(props, "Paired") == Some(true), blocked: boolean(props, "Blocked") == Some(true),
                    });
                }
                _ => (),
            }
        }
    }
    result
}

/// Unpaired, named, unblocked devices seen with a live RSSI during this
/// session's discovery; address-only and cached devices stay hidden.
fn nearby_rows(objects: &Objects, adapter: &str, seen: &HashSet<String>) -> Vec<Value> {
    let mut rows: Vec<&DeviceRow> = objects.on_adapter(adapter)
        .filter(|row| !row.paired && !row.blocked && row.name.is_some() && seen.contains(&row.address)).collect();
    rows.sort_by(|a, b| b.rssi.unwrap_or(i16::MIN).cmp(&a.rssi.unwrap_or(i16::MIN)).then_with(|| a.name.cmp(&b.name)));
    rows.into_iter().take(MAX_NEARBY).map(|row| json!({"address":row.address,"name":row.name,"kind":row.kind,
        "signal":row.rssi.map(signal_level)})).collect()
}

async fn uncached<'a>(conn: &Connection, owner: &'a str, path: &'a str, interface: &'a str) -> zbus::Result<Proxy<'a>> {
    zbus::proxy::Builder::<Proxy>::new(conn).destination(owner)?.path(path)?.interface(interface)?
        .cache_properties(zbus::proxy::CacheProperties::No).build().await
}
async fn bounded<T>(future: impl Future<Output = zbus::Result<T>>) -> Result<T, &'static str> {
    match tokio::time::timeout(CALL_TIMEOUT, future).await { Ok(Ok(v)) => Ok(v), Ok(Err(_)) => Err("rejected"), Err(_) => Err("unconfirmed") }
}
async fn managed_objects(conn: &Connection) -> Result<(String, Objects), &'static str> {
    let read = async {
        let owner = unique_owner(conn, BLUEZ).await.map_err(|_| "unavailable")?.ok_or("unavailable")?;
        let proxy = uncached(conn, &owner, "/", "org.freedesktop.DBus.ObjectManager").await.map_err(|_| "unavailable")?;
        let objects: zbus::fdo::ManagedObjects = proxy.call("GetManagedObjects", &()).await.map_err(|_| "unavailable")?;
        Ok((owner, read_objects(&objects)))
    };
    tokio::time::timeout(CALL_TIMEOUT, read).await.unwrap_or(Err("unavailable"))
}

fn pair_error(error: &zbus::Error) -> &'static str {
    let name = match error {
        zbus::Error::MethodError(name, _, _) => name.as_str(),
        zbus::Error::FDO(e) if matches!(**e, zbus::fdo::Error::NoReply(_) | zbus::fdo::Error::Timeout(_)) => return "timeout",
        _ => return "failed",
    };
    match name {
        "org.bluez.Error.AuthenticationRejected" | "org.bluez.Error.AuthenticationCanceled"
            | "org.bluez.Error.Rejected" | "org.bluez.Error.Canceled" => "rejected",
        "org.bluez.Error.AuthenticationTimeout" | "org.bluez.Error.ConnectionAttemptFailed"
            | "org.freedesktop.DBus.Error.NoReply" | "org.freedesktop.DBus.Error.Timeout" => "timeout",
        "org.bluez.Error.AlreadyExists" => "already-exists",
        "org.bluez.Error.InProgress" => "busy",
        "org.bluez.Error.DoesNotExist" => "target-unavailable",
        _ => "failed",
    }
}


// --- Agent -------------------------------------------------------------------

#[derive(Default)]
struct Prompt { phase: &'static str, passkey: String, reply: Option<oneshot::Sender<bool>>, expired: bool }
struct Shared {
    owner: String,
    device: OwnedObjectPath,
    prompt_limit: Duration,
    prompt: Mutex<Prompt>,
    wake: mpsc::UnboundedSender<()>,
}
impl Shared {
    fn set(&self, phase: &'static str, passkey: String, reply: Option<oneshot::Sender<bool>>) {
        if let Ok(mut prompt) = self.prompt.lock() { prompt.phase = phase; prompt.passkey = passkey; prompt.reply = reply; }
        let _ = self.wake.send(());
    }
    fn phase(&self) -> (&'static str, String) {
        self.prompt.lock().map(|p| (p.phase, p.passkey.clone())).unwrap_or(("pairing", String::new()))
    }
    /// Only BlueZ's current owner may ask, and only about the target device.
    fn concerns(&self, header: &Header<'_>, device: &OwnedObjectPath) -> bool {
        header.sender().is_some_and(|s| s.as_str() == self.owner) && *device == self.device
    }
    fn answer(&self, accept: bool) -> bool {
        let reply = self.prompt.lock().ok().and_then(|mut p| p.reply.take());
        reply.is_some_and(|reply| reply.send(accept).is_ok())
    }
}

#[derive(zbus::DBusError, Debug)]
#[zbus(prefix = "org.bluez.Error")]
enum AgentError {
    #[zbus(error)]
    ZBus(zbus::Error),
    Rejected(String),
    Canceled(String),
}
fn rejected() -> AgentError { AgentError::Rejected("not accepted by the shell".into()) }

struct Agent(Arc<Shared>);
#[zbus::interface(name = "org.bluez.Agent1")]
impl Agent {
    fn release(&self) {}
    async fn request_confirmation(&self, #[zbus(header)] header: Header<'_>, device: OwnedObjectPath, passkey: u32) -> Result<(), AgentError> {
        if !self.0.concerns(&header, &device) || passkey > 999_999 { return Err(rejected()); }
        let (reply, answer) = oneshot::channel();
        self.0.set("confirm", format!("{passkey:06}"), Some(reply));
        let answer = tokio::time::timeout(self.0.prompt_limit, answer).await;
        if answer.is_err() {
            if let Ok(mut prompt) = self.0.prompt.lock() { prompt.expired = true; }
        }
        self.0.set("pairing", String::new(), None);
        match answer {
            Ok(Ok(true)) => Ok(()),
            Ok(_) => Err(rejected()),
            Err(_) => Err(AgentError::Canceled("no answer in time".into())),
        }
    }
    fn display_passkey(&self, #[zbus(header)] header: Header<'_>, device: OwnedObjectPath, passkey: u32, _entered: u16) {
        if self.0.concerns(&header, &device) && passkey <= 999_999 { self.0.set("display", format!("{passkey:06}"), None); }
    }
    fn display_pin_code(&self, #[zbus(header)] header: Header<'_>, device: OwnedObjectPath, pincode: String) -> Result<(), AgentError> {
        let valid = (1..=16).contains(&pincode.len()) && pincode.bytes().all(|b| b.is_ascii_alphanumeric());
        if !self.0.concerns(&header, &device) || !valid { return Err(rejected()); }
        self.0.set("display", pincode, None);
        Ok(())
    }
    // Typing a PIN or passkey into the shell is not offered; such devices fail.
    fn request_pin_code(&self, _device: OwnedObjectPath) -> Result<String, AgentError> { Err(rejected()) }
    fn request_passkey(&self, _device: OwnedObjectPath) -> Result<u32, AgentError> { Err(rejected()) }
    // The user tapped this device: its just-works pairing and profiles may proceed.
    fn request_authorization(&self, #[zbus(header)] header: Header<'_>, device: OwnedObjectPath) -> Result<(), AgentError> {
        if self.0.concerns(&header, &device) { Ok(()) } else { Err(rejected()) }
    }
    fn authorize_service(&self, #[zbus(header)] header: Header<'_>, device: OwnedObjectPath, _uuid: String) -> Result<(), AgentError> {
        if self.0.concerns(&header, &device) { Ok(()) } else { Err(rejected()) }
    }
    fn cancel(&self, #[zbus(header)] header: Header<'_>) {
        if header.sender().is_some_and(|s| s.as_str() == self.0.owner) { drop(self.0.prompt.lock().ok().and_then(|mut p| p.reply.take())); }
    }
}

// --- Pairing flow ------------------------------------------------------------

#[derive(Debug, PartialEq, Eq)]
struct Outcome { error: &'static str, connected: bool }
type Flow = Pin<Box<dyn Future<Output = Outcome> + Send>>;

async fn pair_flow(conn: Connection, shared: Arc<Shared>, limits: Limits) -> Outcome {
    let server = conn.object_server();
    if !server.at(AGENT_PATH, Agent(shared.clone())).await.unwrap_or(false) {
        return Outcome { error: "busy", connected: false };
    }
    let (owner, device) = (shared.owner.as_str(), shared.device.as_str());
    let agent = ObjectPath::from_static_str_unchecked(AGENT_PATH);
    let manager = uncached(&conn, owner, "/org/bluez", AGENT_MANAGER).await.ok();
    let mut registered = false;
    if let Some(manager) = &manager {
        registered = bounded(manager.call::<_, _, ()>("RegisterAgent", &(&agent, "DisplayYesNo"))).await.is_ok();
    }
    let mut error = "unavailable";
    if registered {
        if let Ok(proxy) = uncached(&conn, owner, device, DEVICE).await {
            error = match tokio::time::timeout(limits.pair, proxy.call::<_, _, ()>("Pair", &())).await {
                Ok(Ok(())) => "",
                Ok(Err(e)) => pair_error(&e),
                Err(_) => {
                    let _ = bounded(proxy.call::<_, _, ()>("CancelPairing", &())).await;
                    "timeout"
                }
            };
        }
        if let Some(manager) = &manager { let _ = bounded(manager.call::<_, _, ()>("UnregisterAgent", &(&agent,))).await; }
    }
    let _ = server.remove::<Agent, _>(AGENT_PATH).await;
    if !error.is_empty() { return Outcome { error, connected: false }; }

    // Trusted before Connect, so BlueZ no longer asks the (removed) agent.
    shared.set("connecting", String::new(), None);
    let Ok(proxy) = uncached(&conn, owner, device, DEVICE).await else { return Outcome { error: "unconfirmed", connected: false } };
    let _ = tokio::time::timeout(CALL_TIMEOUT, proxy.set_property("Trusted", true)).await;
    let _ = tokio::time::timeout(limits.connect, proxy.call::<_, _, ()>("Connect", &())).await;
    // Success is what BlueZ reports afterwards, not what the calls returned.
    let mut observed = [false; 3];
    for (slot, key) in observed.iter_mut().zip(["Paired", "Trusted", "Connected"]) {
        *slot = matches!(tokio::time::timeout(CALL_TIMEOUT, proxy.get_property::<bool>(key)).await, Ok(Ok(true)));
    }
    let [paired, trusted, connected] = observed;
    Outcome { error: if paired && trusted { "" } else { "unconfirmed" }, connected: paired && trusted && connected }
}

// --- Worker ------------------------------------------------------------------

struct Session { address: String, name: String, shared: Arc<Shared>, cancelled: bool }
struct Discovery { owner: String, adapter: OwnedObjectPath, until: tokio::time::Instant }

struct Worker {
    conn: Connection,
    limits: Limits,
    wake: mpsc::UnboundedSender<()>,
    discovery: Option<Discovery>,
    seen: HashSet<String>,
    nearby: Vec<Value>,
    session: Option<Session>,
    result: Value,
    last: Option<Value>,
}

impl Worker {
    fn state(&self) -> Value {
        let pairing = self.session.as_ref().map_or(Value::Null, |s| {
            let (phase, passkey) = s.shared.phase();
            json!({"address":s.address,"name":s.name,"phase":phase,"passkey":passkey})
        });
        json!({"version":1,"kind":STATE,"discovering":self.discovery.is_some(),"nearby":self.nearby,"pairing":pairing,"result":self.result})
    }
    fn publish(&mut self, out: &mut impl FnMut(&Value) -> io::Result<()>) -> io::Result<()> {
        let value = self.state();
        if self.last.as_ref() != Some(&value) { out(&value)?; self.last = Some(value); }
        Ok(())
    }
    async fn refresh(&mut self) {
        let Ok((owner, objects)) = managed_objects(&self.conn).await else {
            self.discovery = None;
            self.nearby.clear();
            return;
        };
        let adapter = objects.adapter().ok().cloned();
        // A restarted BlueZ or an adapter switched off ends our discovery.
        if let Some(d) = &self.discovery {
            if d.owner != owner || adapter.as_ref().map(|(path, on)| *path == d.adapter && *on) != Some(true) { self.discovery = None; }
        }
        let Some((path, _)) = adapter else { self.nearby.clear(); return };
        if self.discovery.is_some() {
            for row in objects.on_adapter(path.as_str()).filter(|row| row.rssi.is_some() && !row.paired) {
                self.seen.insert(row.address.clone());
            }
        }
        self.nearby = nearby_rows(&objects, path.as_str(), &self.seen);
    }
    async fn stop_discovery(&mut self) {
        let Some(d) = self.discovery.take() else { return };
        if let Ok(proxy) = uncached(&self.conn, &d.owner, d.adapter.as_str(), ADAPTER).await {
            let _ = bounded(proxy.call::<_, _, ()>("StopDiscovery", &())).await;
        }
    }
    async fn start_discovery(&mut self) -> &'static str {
        if self.session.is_some() { return "busy"; }
        let (owner, objects) = match managed_objects(&self.conn).await { Ok(v) => v, Err(e) => return e };
        let (adapter, powered) = match objects.adapter() { Ok(a) => a.clone(), Err(e) => return e };
        if !powered { return "powered-off"; }
        if !objects.agent_manager { return "unavailable"; }
        self.result = Value::Null;
        if let Some(d) = &mut self.discovery {
            if d.owner == owner && d.adapter == adapter {
                d.until = tokio::time::Instant::now() + self.limits.discovery;
                return "";
            }
        }
        self.stop_discovery().await;
        let Ok(proxy) = uncached(&self.conn, &owner, adapter.as_str(), ADAPTER).await else { return "unavailable" };
        let started = tokio::time::timeout(CALL_TIMEOUT, proxy.call::<_, _, ()>("StartDiscovery", &())).await;
        let error = match &started {
            Ok(Ok(())) => "",
            Ok(Err(zbus::Error::MethodError(name, _, _))) if name.as_str() == "org.bluez.Error.InProgress" => "",
            Ok(Err(zbus::Error::MethodError(name, _, _))) if name.as_str() == "org.bluez.Error.NotReady" => "powered-off",
            Ok(Err(_)) => "rejected",
            Err(_) => "unconfirmed",
        };
        if error == "unconfirmed" {
            // A late start must not leave discovery running unattended.
            let _ = bounded(proxy.call::<_, _, ()>("StopDiscovery", &())).await;
        }
        if !error.is_empty() { return error; }
        self.seen.clear();
        self.discovery = Some(Discovery { owner, adapter, until: tokio::time::Instant::now() + self.limits.discovery });
        ""
    }
    async fn pair(&mut self, address: &str, flow: &mut Option<Flow>) -> &'static str {
        if self.session.is_some() { return "busy"; }
        let (owner, objects) = match managed_objects(&self.conn).await { Ok(v) => v, Err(e) => return e };
        let (adapter, powered) = match objects.adapter() { Ok(a) => a.clone(), Err(e) => return e };
        if !powered { return "powered-off"; }
        let matches: Vec<&DeviceRow> = objects.on_adapter(adapter.as_str()).filter(|row| row.address == address).collect();
        let [row] = matches.as_slice() else { return if matches.is_empty() { "target-unavailable" } else { "ambiguous-target" } };
        if row.paired { return "already-exists"; }
        // Only a device this worker listed during discovery can be paired.
        if row.blocked || !self.nearby.iter().any(|item| item["address"] == address) { return "target-unavailable"; }
        let (path, name) = (row.path.clone(), row.name.clone().unwrap_or_default());
        self.stop_discovery().await;
        self.result = Value::Null;
        let shared = Arc::new(Shared {
            owner, device: path, prompt_limit: self.limits.prompt,
            prompt: Mutex::new(Prompt { phase: "pairing", ..Prompt::default() }), wake: self.wake.clone(),
        });
        self.session = Some(Session { address: address.to_owned(), name, shared: shared.clone(), cancelled: false });
        *flow = Some(Box::pin(pair_flow(self.conn.clone(), shared, self.limits)));
        ""
    }
    async fn cancel(&mut self) -> &'static str {
        let Some(session) = &mut self.session else { return "" };
        session.cancelled = true;
        session.shared.answer(false);
        let (owner, device) = (session.shared.owner.clone(), session.shared.device.clone());
        if let Ok(proxy) = uncached(&self.conn, &owner, device.as_str(), DEVICE).await {
            let _ = bounded(proxy.call::<_, _, ()>("CancelPairing", &())).await;
        }
        ""
    }
    async fn remove(&mut self, address: &str) -> &'static str {
        if self.session.is_some() { return "busy"; }
        let (owner, objects) = match managed_objects(&self.conn).await { Ok(v) => v, Err(e) => return e };
        let (adapter, _) = match objects.adapter() { Ok(a) => a.clone(), Err(e) => return e };
        let matches: Vec<&DeviceRow> = objects.on_adapter(adapter.as_str()).filter(|row| row.paired && row.address == address).collect();
        let [row] = matches.as_slice() else { return if matches.is_empty() { "target-unavailable" } else { "ambiguous-target" } };
        let path = row.path.clone();
        let Ok(proxy) = uncached(&self.conn, &owner, adapter.as_str(), ADAPTER).await else { return "unavailable" };
        if let Err(error) = bounded(proxy.call::<_, _, ()>("RemoveDevice", &(&path,))).await { return error; }
        match managed_objects(&self.conn).await {
            Ok((_, after)) if !after.devices.iter().any(|row| row.path == path) => "",
            _ => "unconfirmed",
        }
    }
    async fn handle(&mut self, verb: &Verb, flow: &mut Option<Flow>) -> &'static str {
        match verb {
            Verb::DiscoverStart => self.start_discovery().await,
            Verb::DiscoverStop => { self.stop_discovery().await; "" }
            Verb::Pair(address) => self.pair(address, flow).await,
            Verb::Confirm(accept) => match &self.session {
                Some(s) if s.shared.phase().0 == "confirm" && s.shared.answer(*accept) => "",
                _ => "invalid-state",
            },
            Verb::Cancel => self.cancel().await,
            Verb::Remove(address) => self.remove(address).await,
        }
    }
    fn finish(&mut self, outcome: Outcome) {
        let Some(session) = self.session.take() else { return };
        let expired = session.shared.prompt.lock().map(|p| p.expired).unwrap_or(false);
        let error = if outcome.error.is_empty() { "" } else if session.cancelled { "cancelled" } else if expired { "timeout" } else { outcome.error };
        self.result = json!({"address":session.address,"name":session.name,"ok":error.is_empty(),"error":error,"connected":outcome.connected});
    }
}

/// Serve requests until the channel closes. Replies follow the state record
/// they produced, so the shell never sees an acknowledgement before the state.
pub async fn serve(conn: Connection, limits: Limits, first: Option<PairingRequest>, requests: &mut mpsc::Receiver<PairingRequest>,
                   mut out: impl FnMut(&Value) -> io::Result<()>) -> io::Result<()> {
    let (wake, mut woken) = mpsc::unbounded_channel();
    let mut worker = Worker { conn, limits, wake, discovery: None, seen: HashSet::new(), nearby: Vec::new(),
                              session: None, result: Value::Null, last: None };
    let mut flow: Option<Flow> = None;
    let mut pending = first;
    let mut ticker = tokio::time::interval(limits.refresh);
    ticker.set_missed_tick_behavior(tokio::time::MissedTickBehavior::Skip);
    loop {
        let request = match pending.take() {
            Some(request) => Some(request),
            None => tokio::select! {
                request = requests.recv() => match request {
                    Some(request) => Some(request),
                    None => {
                        worker.cancel().await;
                        worker.stop_discovery().await;
                        return Ok(());
                    }
                },
                Some(()) = woken.recv() => None,
                outcome = async { flow.as_mut().unwrap().await }, if flow.is_some() => {
                    flow = None;
                    worker.finish(outcome);
                    worker.refresh().await;
                    None
                }
                _ = ticker.tick(), if worker.discovery.is_some() => {
                    if worker.discovery.as_ref().is_some_and(|d| d.until <= tokio::time::Instant::now()) { worker.stop_discovery().await; }
                    worker.refresh().await;
                    None
                }
            },
        };
        if let Some(request) = request {
            let error = worker.handle(&request.verb, &mut flow).await;
            // While a pairing is active, discovery has already stopped and
            // every operation that could use the nearby list is rejected as
            // busy. Pair() obtained fresh target authority before installing
            // the flow. A whole-object read here would stop polling that flow
            // for up to CALL_TIMEOUT, including after a user answers a prompt.
            // Publish control state/ack promptly; completion still refreshes
            // the nearby list before publishing its result.
            if flow.is_none() { worker.refresh().await; }
            worker.publish(&mut out)?;
            out(&request.reply(error))?;
        } else {
            worker.publish(&mut out)?;
        }
    }
}

/// Worker thread entry. The system bus is opened on the first request only.
pub fn run(publish: fn(&Value) -> io::Result<()>, mut requests: mpsc::Receiver<PairingRequest>) {
    let Ok(runtime) = tokio::runtime::Builder::new_current_thread().enable_all().build() else { return };
    runtime.block_on(async {
        while let Some(first) = requests.recv().await {
            match tokio::time::timeout(CALL_TIMEOUT, Connection::system()).await {
                Ok(Ok(conn)) => { let _ = serve(conn, Limits::default(), Some(first), &mut requests, publish).await; return; }
                _ => if publish(&first.reply("unavailable")).is_err() { return },
            }
        }
    });
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::BTreeMap;
    use zbus::{object_server::ObjectServer, zvariant};

    #[test]
    fn requests_accept_only_exact_typed_shapes() {
        let ok = |v: Value| PairingRequest::parse(&v).map(|r| r.verb);
        let base = |verb: &str| json!({"version":1,"kind":ACTION,"requestId":7,"verb":verb});
        assert_eq!(ok(base("discover-start")), Some(Verb::DiscoverStart));
        assert_eq!(ok(base("discover-stop")), Some(Verb::DiscoverStop));
        assert_eq!(ok(base("cancel")), Some(Verb::Cancel));
        let mut pair = base("pair");
        pair["address"] = json!("aa:bb:cc:00:00:01");
        assert_eq!(ok(pair.clone()), Some(Verb::Pair("AA:BB:CC:00:00:01".into())));
        let mut remove = base("remove");
        remove["address"] = json!("AA:BB:CC:00:00:01");
        assert_eq!(ok(remove), Some(Verb::Remove("AA:BB:CC:00:00:01".into())));
        let mut confirm = base("confirm");
        confirm["accept"] = json!(false);
        assert_eq!(ok(confirm.clone()), Some(Verb::Confirm(false)));
        for bad in [
            json!({"version":2,"kind":ACTION,"requestId":7,"verb":"cancel"}),
            json!({"version":1,"kind":"device-action","requestId":7,"verb":"cancel"}),
            json!({"version":1,"kind":ACTION,"requestId":0,"verb":"cancel"}),
            json!({"version":1,"kind":ACTION,"requestId":7,"verb":"cancel","address":"AA:BB:CC:00:00:01"}),
            json!({"version":1,"kind":ACTION,"requestId":7,"verb":"pair"}),
            json!({"version":1,"kind":ACTION,"requestId":7,"verb":"pair","address":"AA:BB:CC:00:00"}),
            json!({"version":1,"kind":ACTION,"requestId":7,"verb":"confirm","accept":"yes"}),
            json!({"version":1,"kind":ACTION,"requestId":7,"verb":"power-on"}),
            json!([1]),
        ] { assert!(PairingRequest::parse(&bad).is_none(), "{bad}"); }
        assert_eq!(invalid(&json!({"requestId":3}))["error"], "invalid-action");
        let reply = PairingRequest::parse(&pair).unwrap().reply("busy");
        assert_eq!(reply, json!({"version":1,"kind":ACTION,"requestId":7,"verb":"pair","ok":false,"error":"busy"}));
    }

    #[test]
    fn names_kinds_and_signal_are_normalized() {
        let address = "AA:BB:CC:00:00:05";
        assert_eq!(clean_name(Some("  헤드폰 "), address).as_deref(), Some("헤드폰"));
        for noise in [None, Some(""), Some("   "), Some("AA-BB-CC-00-00-05"), Some("aa:bb:cc:00:00:05"), Some("bad\nname")] {
            assert_eq!(clean_name(noise, address), None, "{noise:?}");
        }
        assert_eq!(clean_name(Some(&"가".repeat(100)), address).unwrap().chars().count(), MAX_NAME);
        assert_eq!(device_kind(Some("audio-headset")), "audio");
        assert_eq!(device_kind(Some("input-keyboard")), "keyboard");
        assert_eq!(device_kind(Some("input-mouse")), "mouse");
        assert_eq!(device_kind(Some("input-gaming")), "gamepad");
        assert_eq!(device_kind(Some("phone")), "phone");
        assert_eq!(device_kind(Some("computer")), "computer");
        assert_eq!(device_kind(None), "other");
        assert_eq!([signal_level(-40), signal_level(-60), signal_level(-61), signal_level(-75), signal_level(-76)], [3, 3, 2, 2, 1]);
        assert_eq!(pair_error(&zbus::Error::Failure("x".into())), "failed");
    }

    // A newly spawned private D-Bus server, never the user's system bus.
    struct PrivateBus { child: std::process::Child, address: String }
    impl Drop for PrivateBus { fn drop(&mut self) { let _ = self.child.kill(); let _ = self.child.wait(); } }
    impl PrivateBus {
        fn start() -> Self {
            use std::{io::{BufRead, BufReader}, process::{Command, Stdio}};
            let child = Command::new("dbus-daemon")
                .args(["--session", "--nofork", "--nopidfile", "--address=unix:tmpdir=/tmp", "--print-address=1"])
                .stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::null())
                .spawn().expect("private dbus-daemon required");
            let mut bus = Self { child, address: String::new() };
            let stdout = bus.child.stdout.take().expect("private bus stdout");
            BufReader::new(stdout).read_line(&mut bus.address).expect("private bus address");
            bus.address = bus.address.trim().to_string();
            assert!(bus.address.starts_with("unix:"), "private bus did not start");
            bus
        }
        async fn client(&self) -> Connection { zbus::connection::Builder::address(self.address.as_str()).unwrap().build().await.unwrap() }
    }

    #[derive(Clone, Copy, PartialEq, Eq, Debug)]
    enum Mode { Confirm, Display, Exists, Hang }
    struct FakeDevice { address: &'static str, name: Option<&'static str>, icon: &'static str, rssi: Option<i16>, paired: bool, trusted: bool, connected: bool, mode: Mode }
    #[derive(Default)]
    struct World {
        powered: bool, starts: usize, stops: usize, pair_calls: usize, registrations: usize, unregistrations: usize,
        managed_reads: usize, managed_delay: Duration,
        agent: Option<(String, String)>, devices: BTreeMap<String, FakeDevice>,
    }
    type Shared = Arc<(Mutex<World>, tokio::sync::Notify)>;
    const HCI: &str = "/org/bluez/hci0";
    fn dev_path(address: &str) -> String { format!("{HCI}/dev_{}", address.replace(':', "_")) }
    fn owned(value: zvariant::Value<'_>) -> OwnedValue { OwnedValue::try_from(value).unwrap() }

    #[derive(zbus::DBusError, Debug)]
    #[zbus(prefix = "org.bluez.Error")]
    enum FakeError { #[zbus(error)] ZBus(zbus::Error), AuthenticationRejected(String), AuthenticationCanceled(String), AlreadyExists(String), NotReady(String), Failed(String) }

    struct FakeManager(Shared);
    #[zbus::interface(name = "org.freedesktop.DBus.ObjectManager")]
    impl FakeManager {
        async fn get_managed_objects(&self) -> zbus::fdo::ManagedObjects {
            let delay = {
                let mut world = self.0 .0.lock().unwrap();
                world.managed_reads += 1;
                world.managed_delay
            };
            if !delay.is_zero() { tokio::time::sleep(delay).await; }
            let world = self.0 .0.lock().unwrap();
            let mut result = zbus::fdo::ManagedObjects::new();
            let path = |p: &str| OwnedObjectPath::try_from(p.to_owned()).unwrap();
            result.insert(path("/org/bluez"), HashMap::from([(AGENT_MANAGER.try_into().unwrap(), HashMap::new())]));
            result.insert(path(HCI), HashMap::from([(ADAPTER.try_into().unwrap(), HashMap::from([("Powered".into(), OwnedValue::from(world.powered))]))]));
            for (p, d) in &world.devices {
                let mut props: Properties = HashMap::from([
                    ("Address".into(), owned(d.address.into())),
                    ("Alias".into(), owned(d.name.map_or(d.address.replace(':', "-"), str::to_owned).into())),
                    ("Icon".into(), owned(d.icon.into())),
                    ("Paired".into(), OwnedValue::from(d.paired)),
                    ("Trusted".into(), OwnedValue::from(d.trusted)),
                    ("Connected".into(), OwnedValue::from(d.connected)),
                    ("Blocked".into(), OwnedValue::from(false)),
                    ("Adapter".into(), owned(ObjectPath::try_from(HCI).unwrap().into())),
                ]);
                if let Some(name) = d.name { props.insert("Name".into(), owned(name.into())); }
                if let Some(rssi) = d.rssi { props.insert("RSSI".into(), OwnedValue::from(rssi)); }
                result.insert(path(p), HashMap::from([(DEVICE.try_into().unwrap(), props)]));
            }
            result
        }
    }
    struct FakeAgentManager(Shared);
    #[zbus::interface(name = "org.bluez.AgentManager1")]
    impl FakeAgentManager {
        fn register_agent(&self, #[zbus(header)] header: Header<'_>, agent: OwnedObjectPath, capability: String) -> Result<(), FakeError> {
            let mut world = self.0 .0.lock().unwrap();
            if capability != "DisplayYesNo" || world.agent.is_some() { return Err(FakeError::Failed("unexpected agent".into())); }
            world.registrations += 1;
            world.agent = Some((header.sender().unwrap().to_string(), agent.to_string()));
            Ok(())
        }
        fn unregister_agent(&self, _agent: OwnedObjectPath) {
            let mut world = self.0 .0.lock().unwrap();
            world.unregistrations += 1;
            world.agent = None;
        }
    }
    struct FakeAdapter(Shared);
    #[zbus::interface(name = "org.bluez.Adapter1")]
    impl FakeAdapter {
        #[zbus(property)] fn powered(&self) -> bool { self.0 .0.lock().unwrap().powered }
        fn start_discovery(&self) -> Result<(), FakeError> {
            let mut world = self.0 .0.lock().unwrap();
            if !world.powered { return Err(FakeError::NotReady("off".into())); }
            world.starts += 1;
            Ok(())
        }
        fn stop_discovery(&self) { self.0 .0.lock().unwrap().stops += 1; }
        async fn remove_device(&self, #[zbus(object_server)] server: &ObjectServer, device: OwnedObjectPath) -> Result<(), FakeError> {
            self.0 .0.lock().unwrap().devices.remove(device.as_str());
            server.remove::<FakeDevice1, _>(device.as_str()).await?;
            Ok(())
        }
    }
    struct FakeDevice1 { world: Shared, path: String }
    impl FakeDevice1 {
        fn with<T>(&self, f: impl FnOnce(&mut FakeDevice) -> T) -> T { f(self.world.0.lock().unwrap().devices.get_mut(&self.path).unwrap()) }
    }
    #[zbus::interface(name = "org.bluez.Device1")]
    impl FakeDevice1 {
        #[zbus(property)] fn paired(&self) -> bool { self.with(|d| d.paired) }
        #[zbus(property)] fn connected(&self) -> bool { self.with(|d| d.connected) }
        #[zbus(property)] fn trusted(&self) -> bool { self.with(|d| d.trusted) }
        #[zbus(property)] fn set_trusted(&self, value: bool) { self.with(|d| d.trusted = value) }
        fn connect(&self) { self.with(|d| d.connected = true) }
        fn cancel_pairing(&self) { self.world.1.notify_one(); }
        async fn pair(&self, #[zbus(connection)] conn: &Connection) -> Result<(), FakeError> {
            let (mode, agent) = {
                let mut world = self.world.0.lock().unwrap();
                world.pair_calls += 1;
                (world.devices[&self.path].mode, world.agent.clone())
            };
            let Some((sender, agent)) = agent else { return Err(FakeError::Failed("no agent".into())) };
            let agent = uncached(conn, &sender, &agent, "org.bluez.Agent1").await?;
            let device = ObjectPath::try_from(self.path.as_str()).unwrap();
            match mode {
                Mode::Confirm => {
                    if agent.call::<_, _, ()>("RequestConfirmation", &(&device, 123_456u32)).await.is_err() {
                        return Err(FakeError::AuthenticationRejected("agent said no".into()));
                    }
                }
                Mode::Display => {
                    agent.call::<_, _, ()>("DisplayPasskey", &(&device, 654_321u32, 0u16)).await?;
                    tokio::time::sleep(Duration::from_millis(300)).await;
                }
                Mode::Exists => return Err(FakeError::AlreadyExists("paired".into())),
                Mode::Hang => {
                    self.world.1.notified().await;
                    return Err(FakeError::AuthenticationCanceled("cancelled".into()));
                }
            }
            self.with(|d| d.paired = true);
            Ok(())
        }
    }

    const HEADSET: &str = "00:11:22:33:44:55";
    const KEYBOARD: &str = "AA:BB:CC:00:00:01";
    const SPEAKER: &str = "AA:BB:CC:00:00:02";
    const NAMELESS: &str = "AA:BB:CC:00:00:03";
    const STALE: &str = "AA:BB:CC:00:00:04";
    const ADDRESS_NAMED: &str = "AA:BB:CC:00:00:05";
    const MOUSE: &str = "AA:BB:CC:00:00:06";
    const SLOW: &str = "AA:BB:CC:00:00:07";

    fn world() -> Shared {
        let device = |address, name, icon, rssi, paired, mode| (dev_path(address), FakeDevice { address, name, icon, rssi, paired, trusted: paired, connected: false, mode });
        Arc::new((Mutex::new(World { powered: true, devices: BTreeMap::from([
            device(HEADSET, Some("Fixture headset"), "audio-headset", None, true, Mode::Confirm),
            device(KEYBOARD, Some("Fixture keyboard"), "input-keyboard", Some(-50), false, Mode::Display),
            device(SPEAKER, Some("Fixture speaker"), "audio-card", Some(-70), false, Mode::Confirm),
            device(NAMELESS, None, "", Some(-40), false, Mode::Confirm),
            device(STALE, Some("Stale phone"), "phone", None, false, Mode::Confirm),
            device(ADDRESS_NAMED, Some("AA-BB-CC-00-00-05"), "", Some(-45), false, Mode::Confirm),
            device(MOUSE, Some("Fixture mouse"), "input-mouse", Some(-90), false, Mode::Exists),
            device(SLOW, Some("Slow device"), "", Some(-80), false, Mode::Hang),
        ]), ..World::default() }), tokio::sync::Notify::new()))
    }

    async fn fake_bluez(bus: &PrivateBus, world: &Shared) -> Connection {
        let mut builder = zbus::connection::Builder::address(bus.address.as_str()).unwrap().name(BLUEZ).unwrap()
            .serve_at("/", FakeManager(world.clone())).unwrap()
            .serve_at("/org/bluez", FakeAgentManager(world.clone())).unwrap()
            .serve_at(HCI, FakeAdapter(world.clone())).unwrap();
        let paths: Vec<String> = world.0.lock().unwrap().devices.keys().cloned().collect();
        for path in paths { builder = builder.serve_at(path.clone(), FakeDevice1 { world: world.clone(), path }).unwrap(); }
        builder.build().await.unwrap()
    }

    struct Shell { requests: mpsc::Sender<PairingRequest>, out: mpsc::UnboundedReceiver<Value>, state: Value, next: u64 }
    impl Shell {
        async fn read(&mut self) -> Value {
            let value = tokio::time::timeout(Duration::from_secs(5), self.out.recv()).await.expect("worker answered").unwrap();
            if value["kind"] == STATE { self.state = value.clone(); }
            value
        }
        async fn send(&mut self, verb: &str, extra: Value) -> String {
            self.next += 1;
            let mut request = json!({"version":1,"kind":ACTION,"requestId":self.next,"verb":verb});
            if let Value::Object(extra) = extra { request.as_object_mut().unwrap().extend(extra); }
            self.requests.send(PairingRequest::parse(&request).expect("valid request")).await.unwrap();
            loop {
                let value = self.read().await;
                if value["kind"] == ACTION && value["requestId"] == self.next { return value["error"].as_str().unwrap().to_owned(); }
            }
        }
        async fn until(&mut self, what: &str, test: impl Fn(&Value) -> bool) -> Value {
            while !test(&self.state) {
                let value = self.read().await;
                assert!(value["kind"] == STATE || value["kind"] == ACTION, "{what}: {value}");
            }
            self.state.clone()
        }
        async fn result(&mut self) -> Value { self.until("result", |s| s["pairing"].is_null() && !s["result"].is_null()).await["result"].clone() }
    }

    fn limits() -> Limits {
        Limits { discovery: Duration::from_millis(600), pair: Duration::from_secs(1), prompt: Duration::from_secs(3),
                 connect: Duration::from_secs(1), refresh: Duration::from_millis(50) }
    }
    async fn with_shell<F: Future<Output = ()>>(world: &Shared, limits: Limits, body: impl FnOnce(Shell) -> F) {
        let bus = PrivateBus::start();
        let _bluez = fake_bluez(&bus, world).await;
        let client = bus.client().await;
        let (requests, mut receiver) = mpsc::channel(8);
        let (sender, out) = mpsc::unbounded_channel();
        let shell = Shell { requests, out, state: Value::Null, next: 0 };
        let (served, ()) = tokio::join!(
            serve(client, limits, None, &mut receiver, move |v| { let _ = sender.send(v.clone()); Ok(()) }),
            body(shell)
        );
        served.unwrap();
    }
    fn addresses(state: &Value) -> Vec<&str> { state["nearby"].as_array().unwrap().iter().map(|r| r["address"].as_str().unwrap()).collect() }

    #[tokio::test(flavor = "current_thread")]
    #[ignore = "requires private dbus-daemon"]
    async fn private_bus_discovery_is_bounded_and_hides_noise() {
        let world = world();
        world.0.lock().unwrap().powered = false;
        let w = world.clone();
        with_shell(&world, limits(), |mut shell| async move {
            assert_eq!(shell.send("discover-start", Value::Null).await, "powered-off", "never powers the adapter");
            assert_eq!(w.0.lock().unwrap().starts, 0);
            assert_eq!(shell.send("confirm", json!({"accept":true})).await, "invalid-state");
            w.0.lock().unwrap().powered = true;
            assert_eq!(shell.send("discover-start", Value::Null).await, "");
            let state = shell.until("discovering", |s| s["discovering"] == true).await;
            assert_eq!(addresses(&state), [KEYBOARD, SPEAKER, SLOW, MOUSE], "named, unpaired and seen with RSSI, strongest first");
            assert_eq!(state["nearby"][0], json!({"address":KEYBOARD,"name":"Fixture keyboard","kind":"keyboard","signal":3}));
            assert_eq!(state["nearby"][1]["kind"], "audio");
            assert_eq!(state["nearby"][3]["signal"], 1);
            // Stops by itself, without another request.
            let stopped = shell.until("bounded discovery", |s| s["discovering"] == false).await;
            assert_eq!(addresses(&stopped).len(), 4, "listed devices stay tappable after the scan");
            let world = w.0.lock().unwrap();
            assert_eq!((world.starts, world.stops), (1, 1));
        }).await;
    }

    #[tokio::test(flavor = "current_thread")]
    #[ignore = "requires private dbus-daemon"]
    async fn private_bus_confirmed_pairing_trusts_connects_and_releases_agent() {
        let world = world();
        let w = world.clone();
        with_shell(&world, limits(), |mut shell| async move {
            assert_eq!(shell.send("pair", json!({"address":SPEAKER})).await, "target-unavailable", "only listed devices");
            assert_eq!(shell.send("discover-start", Value::Null).await, "");
            for (address, error) in [(NAMELESS, "target-unavailable"), (ADDRESS_NAMED, "target-unavailable"),
                                     (STALE, "target-unavailable"), (HEADSET, "already-exists")] {
                assert_eq!(shell.send("pair", json!({"address":address})).await, error, "{address}");
            }
            assert_eq!(shell.send("pair", json!({"address":SPEAKER})).await, "");
            assert_eq!(w.0.lock().unwrap().stops, 1, "discovery stops before pairing");
            let state = shell.until("confirm", |s| s["pairing"]["phase"] == "confirm").await;
            assert_eq!(state["pairing"], json!({"address":SPEAKER,"name":"Fixture speaker","phase":"confirm","passkey":"123456"}));
            assert_eq!(state["discovering"], false);
            assert_eq!(shell.send("pair", json!({"address":KEYBOARD})).await, "busy");
            assert_eq!(shell.send("discover-start", Value::Null).await, "busy");
            assert_eq!(shell.send("remove", json!({"address":HEADSET})).await, "busy");
            assert_eq!(shell.send("confirm", json!({"accept":true})).await, "");
            let result = shell.result().await;
            assert_eq!(result, json!({"address":SPEAKER,"name":"Fixture speaker","ok":true,"error":"","connected":true}));
            assert!(!addresses(&shell.state).contains(&SPEAKER), "a paired device leaves the nearby list");
            let world = w.0.lock().unwrap();
            let device = &world.devices[&dev_path(SPEAKER)];
            assert!(device.paired && device.trusted && device.connected);
            assert_eq!((world.pair_calls, world.registrations, world.unregistrations), (1, 1, 1));
            assert!(world.agent.is_none());
        }).await;
    }

    #[tokio::test(flavor = "current_thread")]
    #[ignore = "requires private dbus-daemon"]
    async fn private_bus_pairing_control_does_not_wait_for_object_snapshot() {
        let world = world();
        let w = world.clone();
        // Leave enough time for the fixture to hold the final observation.
        let limits = Limits { pair: Duration::from_secs(5), ..limits() };
        with_shell(&world, limits, |mut shell| async move {
            assert_eq!(shell.send("discover-start", Value::Null).await, "");
            shell.until("listed", |s| s["nearby"].as_array().is_some_and(|r| r.len() == 4)).await;
            assert_eq!(shell.send("discover-stop", Value::Null).await, "");
            let before = w.0.lock().unwrap().managed_reads;
            assert_eq!(shell.send("pair", json!({"address":SPEAKER})).await, "");
            assert_eq!(w.0.lock().unwrap().managed_reads, before+1,
                       "only the fresh target authority is read, not a second snapshot");
            shell.until("confirm", |s| s["pairing"]["phase"] == "confirm").await;
            let before_confirm = w.0.lock().unwrap().managed_reads;
            w.0.lock().unwrap().managed_delay = Duration::from_secs(1);
            // The old request path reads GetManagedObjects even for a
            // rejected operation and for a local agent confirmation.
            let start = std::time::Instant::now();
            let busy = tokio::time::timeout(Duration::from_millis(500),
                shell.send("remove",json!({"address":HEADSET}))).await.expect("busy reply waited for snapshot");
            assert_eq!(busy,"busy");
            assert_eq!(w.0.lock().unwrap().managed_reads,before_confirm);
            let reply = tokio::time::timeout(Duration::from_millis(500),
                shell.send("confirm",json!({"accept":true}))).await.expect("confirmation waited for snapshot");
            assert_eq!(reply,"");
            println!("busy plus confirmation control ack: {:.3}ms",start.elapsed().as_secs_f64()*1000.0);
            let result=shell.result().await;
            assert_eq!(result["ok"],true);
            assert!(!addresses(&shell.state).contains(&SPEAKER));
            let world=w.0.lock().unwrap();
            assert_eq!(world.managed_reads,before_confirm+1,
                       "one fresh observation after the flow completes");
            assert_eq!(world.pair_calls,1);
            assert_eq!((world.registrations,world.unregistrations),(1,1));
        }).await;
    }

    #[tokio::test(flavor = "current_thread")]
    #[ignore = "requires private dbus-daemon"]
    async fn private_bus_failures_report_reasons_without_retry() {
        let world = world();
        let w = world.clone();
        with_shell(&world, limits(), |mut shell| async move {
            assert_eq!(shell.send("discover-start", Value::Null).await, "");
            shell.until("listed", |s| s["nearby"].as_array().is_some_and(|r| r.len() == 4)).await;
            // Rejected on this side.
            assert_eq!(shell.send("pair", json!({"address":SPEAKER})).await, "");
            shell.until("confirm", |s| s["pairing"]["phase"] == "confirm").await;
            assert_eq!(shell.send("confirm", json!({"accept":false})).await, "");
            assert_eq!(shell.result().await, json!({"address":SPEAKER,"name":"Fixture speaker","ok":false,"error":"rejected","connected":false}));
            // BlueZ already knows the device.
            assert_eq!(shell.send("pair", json!({"address":MOUSE})).await, "");
            assert_eq!(shell.result().await["error"], "already-exists");
            // Cancelled while waiting for the remote side.
            assert_eq!(shell.send("pair", json!({"address":SLOW})).await, "");
            shell.until("pairing", |s| s["pairing"]["phase"] == "pairing").await;
            assert_eq!(shell.send("cancel", Value::Null).await, "");
            assert_eq!(shell.result().await["error"], "cancelled");
            // No answer from the remote side within the bound.
            assert_eq!(shell.send("pair", json!({"address":SLOW})).await, "");
            assert_eq!(shell.result().await["error"], "timeout");
            assert_eq!(shell.send("cancel", Value::Null).await, "", "cancel without a pairing is harmless");
            let world = w.0.lock().unwrap();
            assert_eq!(world.pair_calls, 4, "one Pair() per tap, never retried");
            assert_eq!(world.registrations, world.unregistrations);
            assert!(!world.devices[&dev_path(SPEAKER)].paired);
        }).await;
    }

    #[tokio::test(flavor = "current_thread")]
    #[ignore = "requires private dbus-daemon"]
    async fn private_bus_unanswered_prompt_times_out_and_display_passkey_is_shown() {
        let world = world();
        let short = Limits { prompt: Duration::from_millis(300), ..limits() };
        with_shell(&world, short, |mut shell| async move {
            assert_eq!(shell.send("discover-start", Value::Null).await, "");
            shell.until("listed", |s| s["nearby"].as_array().is_some_and(|r| r.len() == 4)).await;
            assert_eq!(shell.send("pair", json!({"address":SPEAKER})).await, "");
            shell.until("confirm", |s| s["pairing"]["phase"] == "confirm").await;
            assert_eq!(shell.result().await["error"], "timeout");
            assert_eq!(shell.send("confirm", json!({"accept":true})).await, "invalid-state", "a late answer is not applied");
            assert_eq!(shell.send("pair", json!({"address":KEYBOARD})).await, "");
            let state = shell.until("display", |s| s["pairing"]["phase"] == "display").await;
            assert_eq!(state["pairing"]["passkey"], "654321");
            assert_eq!(shell.result().await, json!({"address":KEYBOARD,"name":"Fixture keyboard","ok":true,"error":"","connected":true}));
        }).await;
    }

    #[tokio::test(flavor = "current_thread")]
    #[ignore = "requires private dbus-daemon"]
    async fn private_bus_remove_targets_only_paired_devices() {
        let world = world();
        let w = world.clone();
        with_shell(&world, limits(), |mut shell| async move {
            assert_eq!(shell.send("remove", json!({"address":KEYBOARD})).await, "target-unavailable");
            assert_eq!(shell.send("remove", json!({"address":"11:22:33:44:55:66"})).await, "target-unavailable");
            assert_eq!(w.0.lock().unwrap().devices.len(), 8);
            assert_eq!(shell.send("remove", json!({"address":HEADSET})).await, "");
            assert!(!w.0.lock().unwrap().devices.contains_key(&dev_path(HEADSET)));
            assert_eq!(shell.send("remove", json!({"address":HEADSET})).await, "target-unavailable");
        }).await;
    }
}
