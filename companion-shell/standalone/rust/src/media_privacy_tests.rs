// SPDX-License-Identifier: MIT
use super::*;

fn node(id: u64, props: Value, state: &str) -> Value {
    json!({"id": id, "type": "PipeWire:Interface:Node", "info": {"state": state, "props": props}})
}

fn client(id: u64, props: Value) -> Value {
    json!({"id": id, "type": "PipeWire:Interface:Client", "info": {"props": props}})
}

fn link(id: u64, output: u64, input: u64, state: &str) -> Value {
    json!({"id": id, "type": "PipeWire:Interface:Link",
        "info": {"output-node-id": output, "input-node-id": input, "state": state, "props": {"link.output.node": output}}})
}

fn webcam() -> Value {
    node(40, json!({"media.class": "Video/Source", "device.api": "v4l2", "object.path": "v4l2:/dev/video0",
        "node.description": "Integrated Camera", "client.id": 30}), "running")
}

fn browser() -> Value {
    node(70, json!({"media.class": "Stream/Input/Video", "application.name": "Firefox",
        "application.process.id": "4242", "client.id": 60}), "running")
}

fn dump(objects: Vec<Value>) -> Vec<u8> { serde_json::to_vec(&Value::Array(objects)).unwrap() }

fn apps(value: &Value, kind: &str) -> Vec<(Value, Value)> {
    value[kind].as_array().unwrap().iter().map(|app| (app["app"].clone(), app["pid"].clone())).collect()
}

#[test]
fn a_camera_with_an_active_link_names_the_reading_app() {
    let value = parse(&dump(vec![client(30, json!({"application.name": "WirePlumber"})), webcam(), browser(),
        link(90, 40, 70, "active")])).unwrap();
    assert_eq!(value["available"], true);
    assert_eq!(apps(&value, "camera"), vec![(json!("Firefox"), json!(4242))]);
    assert!(apps(&value, "screen").is_empty());
    assert_eq!(value["unclassified"], 0);
}

#[test]
fn an_idle_or_paused_camera_is_not_in_use() {
    for objects in [vec![webcam()], vec![webcam(), browser(), link(90, 40, 70, "paused")],
                    vec![webcam(), browser(), link(90, 40, 70, "negotiating")], vec![webcam(), browser(), link(90, 70, 40, "active")]] {
        let value = parse(&dump(objects)).unwrap();
        assert!(apps(&value, "camera").is_empty());
        assert!(apps(&value, "screen").is_empty());
    }
}

#[test]
fn libcamera_sources_are_cameras_and_audio_sources_are_ignored() {
    let camera = node(41, json!({"media.class": "Video/Source", "device.api": "libcamera"}), "running");
    let mic = node(42, json!({"media.class": "Audio/Source", "device.api": "alsa"}), "running");
    let recorder = node(71, json!({"media.class": "Stream/Input/Audio", "application.name": "Recorder"}), "running");
    let value = parse(&dump(vec![camera, mic, browser(), recorder, link(1, 41, 70, "active"), link(2, 42, 71, "active")])).unwrap();
    assert_eq!(apps(&value, "camera"), vec![(json!("Firefox"), json!(4242))]);
    assert_eq!(value["unclassified"], 0);
}

#[test]
fn a_portal_screen_cast_names_the_app_from_its_client() {
    let portal = client(50, json!({"application.name": "xdg-desktop-portal-wlr", "application.process.binary": "/usr/libexec/xdg-desktop-portal-wlr"}));
    let cast = node(51, json!({"media.class": "Video/Source", "node.name": "xdpw-stream", "client.id": 50}), "running");
    let meeting = client(60, json!({"application.name": "Chromium", "application.process.id": 777}));
    let reader = node(72, json!({"media.class": "Stream/Input/Video", "client.id": 60}), "running");
    let value = parse(&dump(vec![portal, cast, meeting, reader, link(3, 51, 72, "active")])).unwrap();
    assert_eq!(apps(&value, "screen"), vec![(json!("Chromium"), json!(777))]);
    assert!(apps(&value, "camera").is_empty());
}

#[test]
fn an_unknown_video_source_is_counted_but_never_named() {
    let virtual_camera = node(52, json!({"media.class": "Video/Source", "application.name": "OBS"}), "running");
    let value = parse(&dump(vec![virtual_camera, browser(), link(4, 52, 70, "active"), link(5, 52, 70, "active")])).unwrap();
    assert!(apps(&value, "camera").is_empty());
    assert!(apps(&value, "screen").is_empty());
    assert_eq!(value["unclassified"], 1);
}

#[test]
fn missing_fields_never_invent_an_app_or_a_source() {
    let nameless = node(73, json!({"media.class": "Stream/Input/Video", "application.process.id": "0"}), "running");
    let objects = vec![
        webcam(), nameless, link(6, 40, 73, "active"),
        // No props, no type, no id, no state or no ends.
        json!({"id": 80, "type": "PipeWire:Interface:Node", "info": {}}),
        json!({"id": 81, "info": {"props": {"media.class": "Video/Source", "device.api": "v4l2"}}}),
        json!({"type": "PipeWire:Interface:Link", "info": {"output-node-id": 40, "input-node-id": 70, "state": "active"}}),
        json!({"id": 82, "type": "PipeWire:Interface:Link", "info": {"output-node-id": 40, "input-node-id": 70}}),
        json!({"id": 83, "type": "PipeWire:Interface:Link", "info": {"output-node-id": "x", "state": "active"}}),
        link(7, 999, 70, "active"),
        json!(null), json!("text"), json!(7),
    ];
    let value = parse(&dump(objects)).unwrap();
    // The camera is in use, but by an app that cannot be identified.
    assert_eq!(apps(&value, "camera"), vec![(Value::Null, Value::Null)]);
    assert!(apps(&value, "screen").is_empty());
}

#[test]
fn names_are_one_bounded_line() {
    assert_eq!(label(Some("  Zoom\n\u{202e}Meetings\t ")), Some("Zoom Meetings".into()));
    assert_eq!(label(Some("\u{200b}\n")), None);
    assert_eq!(label(None), None);
    let long = label(Some("가".repeat(100).as_str())).unwrap();
    assert_eq!(long.chars().count(), MAX_LABEL + 1);
    assert!(long.ends_with('…'));
}

#[test]
fn many_readers_are_capped_per_kind() {
    let mut objects = vec![webcam()];
    for at in 0..20u64 {
        objects.push(node(100 + at, json!({"media.class": "Stream/Input/Video", "application.name": format!("App {at:02}")}), "running"));
        objects.push(link(200 + at, 40, 100 + at, "active"));
    }
    let value = parse(&dump(objects)).unwrap();
    assert_eq!(value["camera"].as_array().unwrap().len(), MAX_APPS);
}

#[test]
fn truncated_huge_or_foreign_output_is_refused() {
    let whole = dump(vec![webcam(), browser(), link(90, 40, 70, "active")]);
    assert!(parse(&whole).is_some());
    for cut in [1, whole.len() / 2, whole.len() - 1] { assert!(parse(&whole[..cut]).is_none(), "{cut}"); }
    assert!(parse(b"").is_none());
    assert!(parse(b"{\"id\": 1}").is_none());
    assert!(parse(b"\x1b[1;34m[]").is_none());
    let huge: Vec<Value> = (0..=MAX_OBJECTS as u64).map(|id| json!({"id": id})).collect();
    assert!(parse(&dump(huge)).is_none());
    assert!(parse(b"[]").is_some());
}

#[test]
fn an_unavailable_snapshot_reports_why_and_no_apps() {
    let value = unavailable("pw-dump-missing");
    assert_eq!(value["available"], false);
    assert_eq!(value["reason"], "pw-dump-missing");
    assert!(apps(&value, "camera").is_empty());
    let detection = detection();
    assert_eq!(detection["microphone"], "pipewire");
    assert!(["pipewire", "unavailable"].contains(&detection["camera"].as_str().unwrap()));
}
