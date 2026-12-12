// SPDX-License-Identifier: MIT
//! `--kimpanel`: the opt-in Fcitx5 candidate window, over the documented
//! Kimpanel session-bus protocol. Nothing is stored, an existing panel is
//! never replaced, and the name is released when this process ends.
use crate::clipboard::guard_parent;
use futures_util::{FutureExt, StreamExt};
use serde_json::{json, Value};
use std::{future::pending, io::{self, Read}, thread, time::Duration};
use tokio::{sync::mpsc, time::{sleep_until, timeout, Instant}};
use unicode_normalization::char::is_combining_mark;
use zbus::{fdo::{DBusProxy, RequestNameFlags}, message::{Flags, Type}, names::BusName, zvariant::DynamicType, Connection, Message, MessageStream};

const PANEL: &str = "org.kde.impanel";
const PANEL2: &str = "org.kde.impanel2";
const PANEL_PATH: &str = "/org/kde/impanel";
const INPUT: &str = "org.kde.kimpanel.inputmethod";
const INPUT_PATH: &str = "/kimpanel";
const FCITX: &str = "org.fcitx.Fcitx5";
const BUS: &str = "org.freedesktop.DBus";
const MAX_CANDIDATES: usize = 32;
const MAX_COMMAND: usize = 8192;
/// For the input method to appear.
const STARTUP: Duration = Duration::from_secs(5);
const ANSWER: Duration = Duration::from_secs(2);
/// Messages handled before the shell must hear about them.
const BATCH: usize = 64;

// Relative-rect methods are not advertised: the compositor, not this shell,
// knows the surface-local transform. Fcitx then uses its own window there.
const INTROSPECTION: &str = r#"<!DOCTYPE node PUBLIC "-//freedesktop//DTD D-BUS Object Introspection 1.0//EN"
"http://www.freedesktop.org/standards/dbus/1.0/introspect.dtd">
<node>
  <interface name="org.freedesktop.DBus.Introspectable"><method name="Introspect"><arg direction="out" type="s"/></method></interface>
  <interface name="org.kde.impanel2">
    <method name="SetSpotRect"><arg direction="in" type="i" name="x"/><arg direction="in" type="i" name="y"/><arg direction="in" type="i" name="w"/><arg direction="in" type="i" name="h"/></method>
    <method name="SetLookupTable"><arg direction="in" type="as" name="labels"/><arg direction="in" type="as" name="texts"/><arg direction="in" type="as" name="attributes"/><arg direction="in" type="b" name="previous"/><arg direction="in" type="b" name="following"/><arg direction="in" type="i" name="cursor"/><arg direction="in" type="i" name="layout"/></method>
    <signal name="PanelCreated2"/>
  </interface>
  <interface name="org.kde.impanel">
    <signal name="SelectCandidate"><arg type="i" name="index"/></signal>
    <signal name="LookupTablePageUp"/>
    <signal name="LookupTablePageDown"/>
  </interface>
</node>
"#;

// ---- text ----------------------------------------------------------------------

#[derive(Clone, Copy, PartialEq)]
enum Jamo { Lead, Vowel, Tail, Open, Closed }

fn jamo(c: char) -> Option<Jamo> {
    Some(match c as u32 {
        0x1100..=0x115f | 0xa960..=0xa97c => Jamo::Lead,
        0x1160..=0x11a7 | 0xd7b0..=0xd7c6 => Jamo::Vowel,
        0x11a8..=0x11ff | 0xd7cb..=0xd7fb => Jamo::Tail,
        code @ 0xac00..=0xd7a3 => if (code - 0xac00) % 28 == 0 { Jamo::Open } else { Jamo::Closed },
        _ => return None,
    })
}

fn regional(c: char) -> bool { ('\u{1f1e6}'..='\u{1f1ff}').contains(&c) }

/// Conservative protection of a character boundary, not full segmentation.
fn continues(text: &[char], cut: usize) -> bool {
    let (before, after) = (text[cut - 1], text[cut]);
    if is_combining_mark(after) || matches!(after as u32, 0x200c | 0x200d | 0xff9e | 0xff9f | 0x1f3fb..=0x1f3ff | 0xe0020..=0xe007f)
        || before == '\u{200d}' || (before == '\r' && after == '\n') { return true; }
    use Jamo::*;
    match (jamo(before), jamo(after)) {
        (Some(Lead), Some(Lead | Vowel | Open | Closed)) | (Some(Open | Vowel), Some(Vowel | Tail)) | (Some(Closed | Tail), Some(Tail)) => return true,
        _ => (),
    }
    // Flags are pairs, counted from the start of their run.
    regional(before) && regional(after) && text[..cut].iter().rev().take_while(|c| regional(**c)).count() % 2 == 1
}

/// At most `max` UTF-16 units, as QML counts, without splitting a character.
fn bounded(text: &str, max: usize) -> String {
    let chars: Vec<char> = text.chars().filter(|c| *c != '\0').collect();
    let mut units = 0;
    let Some(mut cut) = chars.iter().position(|c| { units += c.len_utf16(); units > max }) else { return chars.into_iter().collect() };
    while cut > 0 && continues(&chars, cut) { cut -= 1; }
    chars[..cut].iter().collect()
}

/// The input method's short name, from an Fcitx property.
fn method_label(value: &str) -> String {
    let Some(rest) = value.strip_prefix("/Fcitx/im:") else { return String::new() };
    let last = value.rsplit(':').next().unwrap_or("");
    let label = last.split(',').filter_map(|part| part.strip_prefix("label=")).find(|label| !label.is_empty());
    bounded(label.unwrap_or_else(|| rest.split(':').next().unwrap_or("")), 24)
}

// ---- what the shell shows --------------------------------------------------------

#[derive(Default)]
struct Text { value: String, visible: bool }

#[derive(Default)]
struct State {
    /// Changes whenever the candidates do: an older choice is refused.
    revision: u64,
    rows: Vec<(String, String)>,
    cursor: i32,
    lookup: bool,
    previous: bool,
    following: bool,
    aux: Text,
    preedit: Text,
    rect: [i32; 4],
    label: String,
    label_revision: u64,
}

#[derive(Debug, PartialEq)]
enum Action { Select(i32), Previous, Next }

impl State {
    fn value(&self) -> Value {
        let rows: Vec<Value> = self.rows.iter().enumerate().map(|(index, (label, text))| json!({"index": index, "label": label, "text": text})).collect();
        json!({"state": {"revision": self.revision, "rows": rows, "cursor": self.cursor, "lookup": self.lookup,
            "previous": self.previous, "following": self.following, "aux": self.aux.value, "preedit": self.preedit.value,
            "auxVisible": self.aux.visible, "preeditVisible": self.preedit.visible,
            "rect": self.rect, "label": self.label, "labelRevision": self.label_revision}})
    }
    fn table(&mut self, labels: &[String], texts: &[String], previous: bool, following: bool, cursor: i32) {
        self.revision += 1;
        self.rows = if labels.len() != texts.len() { Vec::new() } else {
            labels.iter().zip(texts).take(MAX_CANDIDATES).map(|(label, text)| (bounded(label, 20), bounded(text, 256))).collect()
        };
        (self.cursor, self.previous, self.following) = (cursor, previous, following);
    }
    fn show_lookup(&mut self, visible: bool) {
        self.lookup = visible;
        if !visible {
            self.rows.clear();
            self.revision += 1;
            (self.previous, self.following) = (false, false);
        }
    }
    fn property(&mut self, value: &str) {
        let label = method_label(value);
        if label.is_empty() || label == self.label { return; }
        // The first method is not announced on every new focus.
        if !self.label.is_empty() { self.label_revision += 1; }
        self.label = label;
    }
    fn signal(&mut self, name: &str, message: &Message) -> zbus::Result<()> {
        fn show(text: &mut Text, visible: bool) {
            text.visible = visible;
            if !visible { text.value.clear(); }
        }
        let body = message.body();
        match name {
            "ShowLookupTable" => self.show_lookup(body.deserialize()?),
            "UpdateLookupTableCursor" => self.cursor = body.deserialize()?,
            "ShowAux" => show(&mut self.aux, body.deserialize()?),
            "ShowPreedit" => show(&mut self.preedit, body.deserialize()?),
            "UpdateAux" => self.aux.value = bounded(body.deserialize::<(&str, &str)>()?.0, 256),
            "UpdatePreeditText" => self.preedit.value = bounded(body.deserialize::<(&str, &str)>()?.0, 256),
            "UpdateProperty" => self.property(body.deserialize()?),
            "RegisterProperties" => for value in body.deserialize::<Vec<&str>>()? { self.property(value); },
            "Enable" => if !body.deserialize::<bool>()? {
                self.show_lookup(false);
                show(&mut self.aux, false);
                show(&mut self.preedit, false);
            },
            _ => (),
        }
        Ok(())
    }
    /// Retire the displayed candidates before acting on one of them.
    fn act(&mut self, request: &Value) -> Option<Action> {
        if request["revision"].as_u64() != Some(self.revision) || !self.lookup { return None; }
        let action = match request["action"].as_str()? {
            "select" => {
                let index = request["index"].as_u64().and_then(|index| usize::try_from(index).ok())?;
                self.rows.get(index).filter(|(label, _)| !label.is_empty())?;
                Action::Select(index as i32)
            }
            "prev" if self.previous => Action::Previous,
            "next" if self.following => Action::Next,
            _ => return None,
        };
        self.revision += 1;
        self.rows.clear();
        self.cursor = -1;
        (self.previous, self.following) = (false, false);
        if matches!(action, Action::Select(_)) { self.lookup = false; }
        Some(action)
    }
}

// ---- commands from the shell -----------------------------------------------------

/// Whole lines within the limit; nothing in a longer one becomes a command.
#[derive(Default)]
struct Lines { held: Vec<u8>, discarding: bool }

impl Lines {
    fn feed(&mut self, chunk: &[u8]) -> Vec<Vec<u8>> {
        let mut lines = Vec::new();
        for part in chunk.split_inclusive(|byte| *byte == b'\n') {
            let (text, complete) = match part.strip_suffix(b"\n") { Some(text) => (text, true), None => (part, false) };
            if !self.discarding {
                if self.held.len() + text.len() > MAX_COMMAND { self.held.clear(); self.discarding = true; }
                else { self.held.extend_from_slice(text); }
            }
            if complete {
                if !self.discarding { lines.push(std::mem::take(&mut self.held)); }
                self.held.clear();
                self.discarding = false;
            }
        }
        lines
    }
}

/// The channel closes with the shell's end of the pipe.
fn commands() -> mpsc::Receiver<Vec<u8>> {
    let (sender, receiver) = mpsc::channel(16);
    thread::spawn(move || {
        let (mut input, mut lines, mut chunk) = (io::stdin().lock(), Lines::default(), [0; 4096]);
        loop {
            let count = match input.read(&mut chunk) {
                Ok(0) => return,
                Ok(count) => count,
                Err(error) if error.kind() == io::ErrorKind::Interrupted => continue,
                Err(_) => return,
            };
            for line in lines.feed(&chunk[..count]) { if sender.blocking_send(line).is_err() { return; } }
        }
    });
    receiver
}

// ---- the session bus -------------------------------------------------------------

enum Started { Busy, Done(bool) }

struct Bridge<'a, F> {
    conn: &'a Connection,
    bus: DBusProxy<'a>,
    fcitx: String,
    input: Option<String>,
    state: State,
    changed: bool,
    emit: F,
}

impl<F: FnMut(&Value) -> io::Result<()>> Bridge<'_, F> {
    async fn owner(&self, name: &str) -> Option<String> { owner(&self.bus, name).await }

    async fn ready(&mut self, owner: String) -> zbus::Result<()> {
        self.input = Some(owner);
        self.conn.emit_signal(None::<BusName>, PANEL_PATH, PANEL2, "PanelCreated2", &()).await?;
        (self.emit)(&json!({"ready": true}))?;
        self.changed = true;
        Ok(())
    }

    fn flush(&mut self) -> io::Result<()> {
        if !std::mem::take(&mut self.changed) { return Ok(()); }
        (self.emit)(&self.state.value())
    }

    /// False once either service has gone: what is shown is no longer valid.
    async fn message(&mut self, message: &Message) -> zbus::Result<bool> {
        let header = message.header();
        let sender = header.sender().map(|name| name.as_str()).unwrap_or("");
        let interface = header.interface().map(|name| name.as_str());
        let member = header.member().map(|name| name.as_str()).unwrap_or("");
        let path = header.path().map(|path| path.as_str());
        match message.message_type() {
            Type::Signal if sender == BUS && interface == Some(BUS) && member == "NameOwnerChanged" => {
                // The bus orders this before any message from the new owner, and
                // even taking the name back invalidates what is shown.
                let body = message.body();
                let Ok((name, old, new)) = body.deserialize::<(&str, &str, &str)>() else { return Ok(true) };
                let pinned = match name { FCITX => Some(self.fcitx.as_str()), INPUT => self.input.as_deref(), _ => return Ok(true) };
                if pinned == Some(old) && new != old { return Ok(false); }
                if name == INPUT && self.input.is_none() && !new.is_empty() { self.ready(new.to_owned()).await?; }
            }
            Type::Signal if interface == Some(INPUT) && path == Some(INPUT_PATH) && self.input.as_deref() == Some(sender)
                => self.changed |= self.state.signal(member, message).is_ok(),
            Type::MethodCall => {
                let body = message.body();
                let trusted = self.input.as_deref() == Some(sender);
                match (path, interface, member) {
                    (Some(PANEL_PATH), None | Some(PANEL2), "SetSpotRect") => {
                        let Ok((x, y, w, h)) = body.deserialize::<(i32, i32, i32, i32)>() else { return self.refuse(message).await };
                        if trusted {
                            self.state.rect = [x.clamp(-65536, 65536), y.clamp(-65536, 65536), w.clamp(0, 4096), h.clamp(0, 4096)];
                            self.changed = true;
                        }
                        self.reply(message, &()).await?;
                    }
                    (Some(PANEL_PATH), None | Some(PANEL2), "SetLookupTable") => {
                        type Table = (Vec<String>, Vec<String>, Vec<String>, bool, bool, i32, i32);
                        let Ok((labels, texts, _, previous, following, cursor, _)) = body.deserialize::<Table>() else { return self.refuse(message).await };
                        if trusted {
                            self.state.table(&labels, &texts, previous, following, cursor);
                            self.changed = true;
                        }
                        self.reply(message, &()).await?;
                    }
                    (Some(PANEL_PATH), None | Some("org.freedesktop.DBus.Introspectable"), "Introspect") => self.reply(message, &INTROSPECTION).await?,
                    (_, Some("org.freedesktop.DBus.Peer"), "Ping") => self.reply(message, &()).await?,
                    _ => return self.refuse(message).await,
                }
            }
            _ => (),
        }
        Ok(true)
    }

    async fn reply(&self, call: &Message, body: &(impl serde::Serialize + DynamicType)) -> zbus::Result<()> {
        if call.primary_header().flags().contains(Flags::NoReplyExpected) { return Ok(()); }
        self.conn.reply(call, body).await
    }

    async fn refuse(&self, message: &Message) -> zbus::Result<bool> {
        if message.primary_header().flags().contains(Flags::NoReplyExpected) { return Ok(true); }
        self.conn.reply_error(message, "org.freedesktop.DBus.Error.UnknownMethod", &"unsupported").await.map(|_| true)
    }

    async fn command(&mut self, line: &[u8]) -> zbus::Result<bool> {
        let Ok(request) = serde_json::from_slice::<Value>(line) else { return Ok(true) };
        // A restarted input method must never receive an old choice.
        let current = timeout(ANSWER, async { (self.owner(INPUT).await, self.owner(FCITX).await) }).await;
        let Ok((Some(input), Some(fcitx))) = current else { return Ok(false) };
        if self.input.as_ref() != Some(&input) || self.fcitx != fcitx { return Ok(false); }
        let Some(action) = self.state.act(&request) else { return Ok(true) };
        self.changed = true;
        let to = None::<BusName>;
        match action {
            Action::Select(index) => self.conn.emit_signal(to, PANEL_PATH, PANEL, "SelectCandidate", &(index,)).await?,
            Action::Previous => self.conn.emit_signal(to, PANEL_PATH, PANEL, "LookupTablePageUp", &()).await?,
            Action::Next => self.conn.emit_signal(to, PANEL_PATH, PANEL, "LookupTablePageDown", &()).await?,
        }
        Ok(true)
    }
}

async fn owner(bus: &DBusProxy<'_>, name: &str) -> Option<String> {
    bus.get_name_owner(name.try_into().ok()?).await.ok().map(|owner| owner.to_string())
}

async fn serve(conn: &Connection, mut lines: mpsc::Receiver<Vec<u8>>, startup: Duration,
               emit: impl FnMut(&Value) -> io::Result<()>) -> zbus::Result<Started> {
    let bus = DBusProxy::new(conn).await?;
    // Neither start an input method nor displace another panel.
    if owner(&bus, FCITX).await.is_none() || owner(&bus, PANEL).await.is_some() { return Ok(Started::Busy); }
    let mut messages = MessageStream::from(conn);
    for name in [FCITX, INPUT] {
        bus.add_match_rule(format!("type='signal',sender='{BUS}',path='/org/freedesktop/DBus',interface='{BUS}',member='NameOwnerChanged',arg0='{name}'").as_str().try_into()?).await?;
    }
    bus.add_match_rule(format!("type='signal',sender='{INPUT}',path='{INPUT_PATH}',interface='{INPUT}'").as_str().try_into()?).await?;
    // Never queue for the name, so that a race with another panel is lost.
    if conn.request_name_with_flags(PANEL, RequestNameFlags::DoNotQueue.into()).await.is_err() { return Ok(Started::Busy); }
    let Some(fcitx) = owner(&bus, FCITX).await else { return Ok(Started::Done(false)) };
    let mut bridge = Bridge { conn, bus, fcitx, input: None, state: State { cursor: -1, ..State::default() }, changed: false, emit };
    if let Some(owner) = bridge.owner(INPUT).await { bridge.ready(owner).await?; }
    let deadline = Instant::now() + startup;
    let mut batch = 0;
    loop {
        // Everything that has already arrived becomes one update.
        let arrived = if batch < BATCH { messages.next().now_or_never() } else { None };
        let message = match arrived {
            Some(message) => { batch += 1; message }
            None => {
                batch = 0;
                bridge.flush()?;
                let expired = async { if bridge.input.is_none() { sleep_until(deadline).await } else { pending().await } };
                tokio::select! {
                    message = messages.next() => message,
                    line = lines.recv() => match line {
                        Some(line) if bridge.command(&line).await? => continue,
                        _ => break,
                    },
                    () = expired => break,
                }
            }
        };
        match message {
            Some(Ok(message)) if bridge.message(&message).await? => (),
            _ => break,
        }
    }
    Ok(Started::Done(bridge.input.is_some()))
}

pub fn run(emit: fn(&Value) -> io::Result<()>) -> io::Result<u8> {
    if !guard_parent()? { return Ok(0); }
    let runtime = tokio::runtime::Builder::new_current_thread().enable_all().build()?;
    let result = runtime.block_on(async {
        let conn = zbus::connection::Builder::session()?.max_queued(1024).build().await?;
        serve(&conn, commands(), STARTUP, emit).await
    });
    match result {
        Ok(Started::Done(ready)) => Ok(if ready { 0 } else { 1 }),
        Ok(Started::Busy) => emit(&json!({"error": "busy-or-unavailable"})).map(|()| 1),
        // Composing text and candidates are never logged.
        Err(_) => emit(&json!({"error": "unavailable"})).map(|()| 1),
    }
}

#[cfg(test)]
#[path = "kimpanel_tests.rs"]
mod tests;
