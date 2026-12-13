// SPDX-License-Identifier: MIT
//! `--helper media-privacy`: which apps use a camera or a screen cast right
//! now, from one bounded `pw-dump` snapshot of the PipeWire graph.
//!
//! Read only: no PipeWire object, portal permission or stream is changed.
//! Only video sources with an active link count, and only sources whose kind
//! is known: a hardware camera (V4L2 or libcamera) or a stream published by a
//! screen-cast portal backend. Any other video source is counted, never named
//! or guessed. A camera opened directly through /dev/video*, or a capture tool
//! that copies the screen without the portal, never appears in this graph.
use super::shell_helpers::{hidden, tool, which, Reply};
use serde_json::{json, Map, Value};
use std::{collections::{BTreeSet, HashMap}, time::Duration};

const LIMIT: Duration = Duration::from_secs(2);
/// A busy desktop graph is a few hundred KiB; anything larger is not trusted.
const MAX_BYTES: usize = 8 * 1024 * 1024;
const MAX_OBJECTS: usize = 20_000;
/// Per kind, so one noisy app cannot hide the others.
const MAX_APPS: usize = 8;
const MAX_LABEL: usize = 64;
/// Processes that publish a portal screen cast as a PipeWire video source.
const CAST_PRODUCERS: [&str; 11] = ["xdg-desktop-portal-wlr", "xdg-desktop-portal-hyprland", "xdg-desktop-portal-gnome",
    "xdg-desktop-portal-kde", "xdg-desktop-portal-cosmic", "xdg-desktop-portal-luminous", "gnome-shell", "mutter",
    "kwin_wayland", "cosmic-comp", "gamescope"];
const CAST_NODES: [&str; 2] = ["xdpw-stream", "xdph-streaming"];

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Kind { Camera, Screen }

type Props<'a> = &'a Map<String, Value>;

/// PipeWire properties are printed as numbers or as decimal strings.
fn number(value: &Value) -> Option<u64> {
    match value {
        Value::Number(number) => number.as_u64(),
        Value::String(text) if (1..=20).contains(&text.len()) && text.bytes().all(|b| b.is_ascii_digit()) => text.parse().ok(),
        _ => None,
    }
}

fn text<'a>(props: Props<'a>, key: &str) -> Option<&'a str> { props.get(key)?.as_str() }

/// A readable, single-line name, or None.
fn label(value: Option<&str>) -> Option<String> {
    let words: Vec<&str> = value?.split(|c: char| c.is_whitespace() || hidden(c)).filter(|word| !word.is_empty()).collect();
    let joined = words.join(" ");
    if joined.is_empty() { return None; }
    let mut shown: String = joined.chars().take(MAX_LABEL).collect();
    if joined.chars().count() > MAX_LABEL { shown.push('…'); }
    Some(shown)
}

fn binary(props: Props<'_>) -> Option<&str> {
    let path = text(props, "application.process.binary")?;
    Some(path.rsplit('/').next().unwrap_or(path))
}

struct Graph<'a> {
    nodes: HashMap<u64, Props<'a>>,
    clients: HashMap<u64, Props<'a>>,
    /// Output node, input node.
    links: Vec<(u64, u64)>,
}

impl<'a> Graph<'a> {
    fn read(objects: &'a [Value]) -> Self {
        let (mut nodes, mut clients, mut links) = (HashMap::new(), HashMap::new(), Vec::new());
        for object in objects {
            let (Some(id), Some(kind)) = (object.get("id").and_then(number), object.get("type").and_then(Value::as_str)) else { continue };
            let Some(info) = object.get("info").and_then(Value::as_object) else { continue };
            let props = info.get("props").and_then(Value::as_object);
            match (kind, props) {
                ("PipeWire:Interface:Node", Some(props)) => { nodes.insert(id, props); }
                ("PipeWire:Interface:Client", Some(props)) => { clients.insert(id, props); }
                ("PipeWire:Interface:Link", _) => {
                    // A paused, negotiating or failed link moves no frames.
                    if info.get("state").and_then(Value::as_str) != Some("active") { continue; }
                    let ends = (info.get("output-node-id").and_then(number), info.get("input-node-id").and_then(number));
                    if let (Some(output), Some(input)) = ends { links.push((output, input)); }
                }
                _ => (),
            }
        }
        Graph { nodes, clients, links }
    }

    fn client(&self, props: Props<'a>) -> Option<Props<'a>> {
        self.clients.get(&props.get("client.id").and_then(number)?).copied()
    }

    /// A property of the node, or of the client that made it.
    fn own(&self, props: Props<'a>, key: &str) -> Option<&'a str> {
        text(props, key).or_else(|| text(self.client(props)?, key))
    }

    fn pid(&self, props: Props<'a>) -> Option<u64> {
        let pid = props.get("application.process.id").and_then(number)
            .or_else(|| self.client(props)?.get("application.process.id").and_then(number))?;
        (1..=u64::from(u32::MAX)).contains(&pid).then_some(pid)
    }

    /// Known kinds only. None for a source that is not a video source at all.
    fn kind(&self, props: Props<'a>) -> Option<Result<Kind, ()>> {
        if !text(props, "media.class")?.starts_with("Video/Source") { return None; }
        let api = text(props, "device.api").unwrap_or("");
        let path = text(props, "object.path").unwrap_or("");
        if matches!(api, "v4l2" | "libcamera") || path.starts_with("v4l2:") || path.starts_with("libcamera:") {
            return Some(Ok(Kind::Camera));
        }
        let producer = |name: Option<&str>| name.is_some_and(|name| CAST_PRODUCERS.contains(&name));
        let client = self.client(props);
        let cast = text(props, "node.name").is_some_and(|name| CAST_NODES.contains(&name))
            || producer(text(props, "application.name")) || producer(binary(props))
            || client.is_some_and(|client| producer(text(client, "application.name")) || producer(binary(client)));
        Some(if cast && api.is_empty() { Ok(Kind::Screen) } else { Err(()) })
    }

    /// Who reads from the source: the app, never the device or portal itself.
    fn reader(&self, id: u64) -> (Option<String>, Option<u64>) {
        let Some(props) = self.nodes.get(&id).copied() else { return (None, None) };
        let name = label(self.own(props, "application.name")).or_else(|| label(binary(props)))
            .or_else(|| label(self.client(props).and_then(binary)));
        (name, self.pid(props))
    }
}

fn report(camera: BTreeSet<(Option<String>, Option<u64>)>, screen: BTreeSet<(Option<String>, Option<u64>)>, unclassified: usize) -> Value {
    let apps = |found: BTreeSet<(Option<String>, Option<u64>)>| -> Vec<Value> {
        found.into_iter().take(MAX_APPS).map(|(app, pid)| json!({"app": app, "pid": pid})).collect()
    };
    json!({"schema": 1, "available": true, "camera": apps(camera), "screen": apps(screen), "unclassified": unclassified})
}

/// None for anything that is not one complete, bounded pw-dump array.
fn parse(raw: &[u8]) -> Option<Value> {
    let Value::Array(objects) = serde_json::from_slice::<Value>(raw).ok()? else { return None };
    if objects.len() > MAX_OBJECTS { return None; }
    let graph = Graph::read(&objects);
    let (mut camera, mut screen, mut unknown) = (BTreeSet::new(), BTreeSet::new(), BTreeSet::new());
    for (source, reader) in &graph.links {
        let Some(props) = graph.nodes.get(source).copied() else { continue };
        match graph.kind(props) {
            Some(Ok(Kind::Camera)) => { camera.insert(graph.reader(*reader)); }
            Some(Ok(Kind::Screen)) => { screen.insert(graph.reader(*reader)); }
            Some(Err(())) => { unknown.insert(*source); }
            None => (),
        }
    }
    Some(report(camera, screen, unknown.len()))
}

fn unavailable(reason: &str) -> Value {
    json!({"schema": 1, "available": false, "reason": reason, "camera": [], "screen": [], "unclassified": 0})
}

pub(super) fn run() -> Reply<Value> {
    if which("pw-dump").is_none() { return Ok(unavailable("pw-dump-missing")); }
    // Too slow, too large or a failed connection: nothing is reported as idle.
    let Some((0, raw)) = tool("pw-dump", &[], LIMIT, MAX_BYTES) else { return Ok(unavailable("pw-dump-failed")) };
    Ok(parse(&raw).unwrap_or_else(|| unavailable("invalid-output")))
}

/// What the session diagnostics can say about these indicators.
pub(super) fn detection() -> Value {
    let source = if which("pw-dump").is_some() { "pipewire" } else { "unavailable" };
    json!({"microphone": "pipewire", "camera": source, "screen": source, "undetected": ["direct-camera", "screencopy"]})
}

#[cfg(test)]
#[path = "media_privacy_tests.rs"]
mod tests;
