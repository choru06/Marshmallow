// SPDX-License-Identifier: MIT
//! `--virtual-keyboard`: types what the on-screen keyboard asks for into the
//! application that has keyboard focus, as a `zwp_virtual_keyboard_v1` client.
//! One JSON request per stdin line, exactly one reply line for each.
use serde_json::{json, Map, Value};
use std::{ffi::CString, fs::File, io::{self, Write}, os::fd::{AsFd, FromRawFd}};
use wayland_client::{protocol::{wl_registry, wl_seat}, Connection, Dispatch, EventQueue, QueueHandle};

#[path = "virtual_keymap.rs"]
mod keymap;
use keymap::{Layout, Line, Step};

mod protocol {
    use wayland_client;
    use wayland_client::protocol::*;
    pub mod __interfaces {
        use wayland_client::protocol::__interfaces::*;
        wayland_scanner::generate_interfaces!("../../../protocols/virtual-keyboard-unstable-v1.xml");
    }
    use self::__interfaces::*;
    wayland_scanner::generate_client_code!("../../../protocols/virtual-keyboard-unstable-v1.xml");
}
use protocol::zwp_virtual_keyboard_manager_v1::{self as manager, ZwpVirtualKeyboardManagerV1 as Manager};
use protocol::zwp_virtual_keyboard_v1::{self as keyboard, ZwpVirtualKeyboardV1 as Keyboard};

const KIND: &str = "virtual-keyboard";
/// `wl_keyboard.keymap_format.xkb_v1`.
const XKB_V1: u32 = 1;
const RELEASED: u32 = 0;
const PRESSED: u32 = 1;
const MAX_ID_BYTES: usize = 64;

#[derive(Default)]
struct Globals {
    manager: Option<Manager>,
    seat: Option<wl_seat::WlSeat>,
}

impl Dispatch<wl_registry::WlRegistry, ()> for Globals {
    fn event(state: &mut Self, registry: &wl_registry::WlRegistry, event: wl_registry::Event, _: &(), _: &Connection, queue: &QueueHandle<Self>) {
        let wl_registry::Event::Global { name, interface, version } = event else { return };
        match interface.as_str() {
            "zwp_virtual_keyboard_manager_v1" if state.manager.is_none() && version >= 1 => {
                state.manager = Some(registry.bind::<Manager, _, _>(name, 1, queue, ()));
            }
            // The first seat; nothing newer than version 1 is used.
            "wl_seat" if state.seat.is_none() && version >= 1 => {
                state.seat = Some(registry.bind::<wl_seat::WlSeat, _, _>(name, 1, queue, ()));
            }
            _ => (),
        }
    }
}
impl Dispatch<wl_seat::WlSeat, ()> for Globals {
    fn event(_: &mut Self, _: &wl_seat::WlSeat, _: wl_seat::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {}
}
impl Dispatch<Manager, ()> for Globals {
    fn event(_: &mut Self, _: &Manager, _: manager::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {}
}
impl Dispatch<Keyboard, ()> for Globals {
    fn event(_: &mut Self, _: &Keyboard, _: keyboard::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {}
}

fn transport(error: impl std::fmt::Display) -> io::Error {
    io::Error::other(error.to_string())
}

/// The keymap text and its trailing NUL in an anonymous file.
fn keymap_file(text: &str) -> io::Result<File> {
    let name = CString::new("marshmallow-virtual-keymap")?;
    // SAFETY: a valid C string; the new descriptor is owned below.
    let fd = unsafe { libc::memfd_create(name.as_ptr(), libc::MFD_CLOEXEC) };
    if fd < 0 {
        return Err(io::Error::last_os_error());
    }
    // SAFETY: just created and owned by nobody else.
    let mut file = unsafe { File::from_raw_fd(fd) };
    file.write_all(text.as_bytes())?;
    file.write_all(&[0])?;
    Ok(file)
}

/// The clock of physical input events, in milliseconds.
fn monotonic_ms() -> u64 {
    // SAFETY: zero is a valid timespec, and the clock always exists.
    let now = unsafe {
        let mut now: libc::timespec = std::mem::zeroed();
        libc::clock_gettime(libc::CLOCK_MONOTONIC, &mut now);
        now
    };
    (now.tv_sec as u64).wrapping_mul(1000).wrapping_add(now.tv_nsec as u64 / 1_000_000)
}

/// Key times strictly increase, even within one millisecond.
fn later(previous: u64, now: u64) -> u64 {
    now.max(previous + 1)
}

struct Session {
    queue: EventQueue<Globals>,
    globals: Globals,
    keyboard: Keyboard,
    layout: Layout,
    clock: u64,
}

impl Session {
    /// A virtual keyboard whose first keymap the compositor accepted, or the
    /// error code to report.
    fn open() -> Result<Self, &'static str> {
        let connection = Connection::connect_to_env().map_err(|_| "unavailable")?;
        let mut queue = connection.new_event_queue::<Globals>();
        let handle = queue.handle();
        let _registry = connection.display().get_registry(&handle, ());
        let mut globals = Globals::default();
        queue.roundtrip(&mut globals).map_err(|_| "unavailable")?;
        let (Some(manager), Some(seat)) = (&globals.manager, &globals.seat) else { return Err("unsupported") };
        let keyboard = manager.create_virtual_keyboard(seat, &handle, ());
        let mut session = Self { queue, globals, keyboard, layout: Layout::new(), clock: 0 };
        let text = session.layout.keymap_text();
        session.upload(&text).map_err(|_| "unavailable")?;
        // `modifiers` without a keymap is a protocol error, so a keymap the
        // compositor could not load ends this roundtrip instead of a later key.
        session.keyboard.modifiers(0, 0, 0, 0);
        session.roundtrip().map_err(|_| "keymap-rejected")?;
        Ok(session)
    }

    fn roundtrip(&mut self) -> io::Result<()> {
        self.queue.roundtrip(&mut self.globals).map(drop).map_err(transport)
    }

    fn upload(&mut self, text: &str) -> io::Result<()> {
        let file = keymap_file(text)?;
        // Sized like a wl_keyboard keymap: the text and its NUL.
        let size = u32::try_from(text.len() + 1).map_err(transport)?;
        self.keyboard.keymap(XKB_V1, file.as_fd(), size);
        // The compositor maps the file while it handles the request: keep it
        // open until then, and send no key before the keymap is in place.
        self.roundtrip()
    }

    /// 32 bits on the wire, like every input time.
    fn tick(&mut self) -> u32 {
        self.clock = later(self.clock, monotonic_ms());
        self.clock as u32
    }

    fn tap(&mut self, key: u32) {
        let pressed = self.tick();
        self.keyboard.key(pressed, key, PRESSED);
        let released = self.tick();
        self.keyboard.key(released, key, RELEASED);
    }

    /// Key requests do not move the modifier state, so it is set around the
    /// taps and always cleared again.
    fn perform(&mut self, steps: &[Step], modifiers: u32) -> io::Result<()> {
        let mut held = false;
        for step in steps {
            match step {
                Step::Keymap(text) => self.upload(text)?,
                Step::Tap(key) => {
                    if modifiers != 0 && !held {
                        self.keyboard.modifiers(modifiers, 0, 0, 0);
                        held = true;
                    }
                    self.tap(*key);
                }
            }
        }
        if held {
            self.keyboard.modifiers(0, 0, 0, 0);
        }
        // The reply means the compositor has taken every key.
        self.roundtrip()
    }

    fn close(mut self) {
        self.keyboard.destroy();
        let _ = self.roundtrip();
    }
}

/// A missing or null field takes its default.
fn field<'a>(fields: &'a Map<String, Value>, name: &str) -> Option<&'a Value> {
    fields.get(name).filter(|value| !value.is_null())
}

/// The steps and the modifier mask of one request.
fn plan(layout: &mut Layout, fields: &Map<String, Value>) -> Result<(Vec<Step>, u32), &'static str> {
    match field(fields, "kind").and_then(Value::as_str) {
        Some("edit") => {
            let backspaces = match field(fields, "backspaces") {
                None => 0,
                Some(count) => count.as_u64().and_then(|count| usize::try_from(count).ok()).ok_or("invalid-backspaces")?,
            };
            let text = match field(fields, "text") {
                None => "",
                Some(text) => text.as_str().ok_or("invalid-text")?,
            };
            Ok((layout.plan_edit(backspaces, text)?, 0))
        }
        Some("key") => {
            let name = field(fields, "name").and_then(Value::as_str).ok_or("unknown-key")?;
            let modifiers = match field(fields, "modifiers") {
                None => 0,
                Some(names) => names.as_array()
                    .and_then(|names| names.iter().map(Value::as_str).collect::<Option<Vec<_>>>())
                    .and_then(|names| keymap::modifier_mask(names))
                    .ok_or("invalid-modifiers")?,
            };
            Ok((layout.plan_key(name)?, modifiers))
        }
        _ => Err("unknown-kind"),
    }
}

/// The id to echo, and what to do or the error code to answer with.
fn parse(layout: &mut Layout, line: &[u8]) -> (Option<Value>, Result<(Vec<Step>, u32), &'static str>) {
    let Ok(value) = serde_json::from_slice::<Value>(line) else { return (None, Err("invalid-json")) };
    let Some(fields) = value.as_object() else { return (None, Err("invalid-request")) };
    let id = fields.get("id")
        .filter(|id| id.is_number() || id.as_str().is_some_and(|text| text.len() <= MAX_ID_BYTES))
        .cloned();
    (id, plan(layout, fields))
}

fn reply(id: Option<Value>, outcome: Result<(), &'static str>) -> Value {
    let mut record = match outcome {
        Ok(()) => json!({"version": 1, "kind": KIND, "ok": true}),
        Err(code) => json!({"version": 1, "kind": KIND, "ok": false, "error": code}),
    };
    if let Some(id) = id {
        record["id"] = id;
    }
    record
}

pub fn run(emit: fn(&Value) -> io::Result<()>) -> io::Result<u8> {
    let mut session = match Session::open() {
        Ok(session) => session,
        Err(code) => {
            emit(&reply(None, Err(code)))?;
            return Ok(1);
        }
    };
    emit(&json!({"version": 1, "kind": KIND, "ok": true, "ready": true}))?;
    let mut input = io::stdin().lock();
    // A read error ends the requests like the end of the input does.
    while let Ok(Some(line)) = keymap::read_line(&mut input, keymap::MAX_LINE_BYTES) {
        let Line::Request(line) = line else {
            emit(&reply(None, Err("invalid-request")))?;
            continue;
        };
        let (id, planned) = parse(&mut session.layout, &line);
        let outcome = match planned {
            Ok((steps, modifiers)) => session.perform(&steps, modifiers).map_err(|_| "disconnected"),
            Err(code) => Err(code),
        };
        emit(&reply(id, outcome))?;
        if outcome == Err("disconnected") {
            return Ok(1);
        }
    }
    session.close();
    Ok(0)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn planned(layout: &mut Layout, line: &str) -> (Option<Value>, Result<(Vec<Step>, u32), &'static str>) {
        parse(layout, line.as_bytes())
    }

    #[test]
    fn edit_fields_are_optional_and_the_id_is_echoed() {
        let mut layout = Layout::new();
        assert_eq!(planned(&mut layout, r#"{"kind":"edit"}"#), (None, Ok((vec![], 0))));
        assert_eq!(planned(&mut layout, r#"{"kind":"edit","backspaces":null,"text":null,"id":null}"#), (None, Ok((vec![], 0))));
        assert_eq!(planned(&mut layout, r#"{"kind":"edit","backspaces":2,"text":"a\n","id":7}"#),
            (Some(json!(7)), Ok((vec![Step::Tap(4), Step::Tap(4), Step::Tap(77), Step::Tap(1)], 0))));
        let (id, steps) = planned(&mut layout, r#"{"id":"k-1","text":"한😀","kind":"edit"}"#);
        assert_eq!(id, Some(json!("k-1")));
        assert!(matches!(&steps.unwrap().0[..], [Step::Keymap(_), Step::Tap(158), Step::Tap(159)]));
    }

    #[test]
    fn key_requests_carry_a_modifier_mask() {
        let mut layout = Layout::new();
        assert_eq!(planned(&mut layout, r#"{"kind":"key","name":"Return"}"#), (None, Ok((vec![Step::Tap(1)], 0))));
        assert_eq!(planned(&mut layout, r#"{"kind":"key","name":"c","modifiers":["ctrl"],"id":1.5}"#),
            (Some(json!(1.5)), Ok((vec![Step::Tap(79)], 4))));
        assert_eq!(planned(&mut layout, r#"{"kind":"key","name":"space","modifiers":["shift","super"]}"#),
            (None, Ok((vec![Step::Tap(12)], 0x41))));
        assert_eq!(planned(&mut layout, r#"{"kind":"key","name":"Tab","modifiers":[]}"#), (None, Ok((vec![Step::Tap(2)], 0))));
    }

    #[test]
    fn malformed_requests_are_answered_with_a_code() {
        let mut layout = Layout::new();
        for (line, id, code) in [
            ("", None, "invalid-json"),
            ("{\"kind\":\"edit\"", None, "invalid-json"),
            ("[1]", None, "invalid-request"),
            ("\"edit\"", None, "invalid-request"),
            ("{}", None, "unknown-kind"),
            (r#"{"kind":"paste","id":3}"#, Some(json!(3)), "unknown-kind"),
            (r#"{"kind":7}"#, None, "unknown-kind"),
            (r#"{"kind":"edit","backspaces":65}"#, None, "invalid-backspaces"),
            (r#"{"kind":"edit","backspaces":-1}"#, None, "invalid-backspaces"),
            (r#"{"kind":"edit","backspaces":1.0}"#, None, "invalid-backspaces"),
            (r#"{"kind":"edit","backspaces":"1"}"#, None, "invalid-backspaces"),
            (r#"{"kind":"edit","text":["a"]}"#, None, "invalid-text"),
            (r#"{"kind":"edit","text":"a\u0000"}"#, None, "unsupported-character"),
            (r#"{"kind":"key"}"#, None, "unknown-key"),
            (r#"{"kind":"key","name":"F13","id":"x"}"#, Some(json!("x")), "unknown-key"),
            (r#"{"kind":"key","name":"a","modifiers":"ctrl"}"#, None, "invalid-modifiers"),
            (r#"{"kind":"key","name":"a","modifiers":["hyper"]}"#, None, "invalid-modifiers"),
            (r#"{"kind":"key","name":"a","modifiers":[1]}"#, None, "invalid-modifiers"),
        ] {
            assert_eq!(planned(&mut layout, line), (id, Err(code)), "{line}");
        }
        // Only a number or a short string is echoed.
        assert_eq!(planned(&mut layout, r#"{"kind":"key","name":"a","id":{"nested":true}}"#), (None, Ok((vec![Step::Tap(77)], 0))));
        let long = format!(r#"{{"kind":"edit","text":"{}"}}"#, "가".repeat(257));
        assert_eq!(planned(&mut layout, &long).1, Err("text-too-long"));
        let wide = format!(r#"{{"kind":"edit","id":"{}"}}"#, "i".repeat(65));
        assert_eq!(planned(&mut layout, &wide), (None, Ok((vec![], 0))));
    }

    #[test]
    fn replies_have_the_documented_shape() {
        assert_eq!(reply(None, Ok(())), json!({"version": 1, "kind": "virtual-keyboard", "ok": true}));
        assert_eq!(reply(Some(json!(9)), Err("unknown-key")),
            json!({"version": 1, "kind": "virtual-keyboard", "ok": false, "error": "unknown-key", "id": 9}));
    }

    #[test]
    fn the_keymap_file_holds_the_text_and_one_nul() {
        use std::io::{Read, Seek};
        let text = Layout::new().keymap_text();
        let mut file = keymap_file(&text).unwrap();
        let mut bytes = Vec::new();
        file.rewind().unwrap();
        file.read_to_end(&mut bytes).unwrap();
        assert_eq!(bytes.len(), text.len() + 1);
        assert_eq!(bytes.split_last(), Some((&0, text.as_bytes())));
    }

    #[test]
    fn key_times_increase_even_within_one_millisecond() {
        assert_eq!((later(0, 5000), later(5000, 5000), later(5001, 5000), later(5002, 7000)), (5000, 5001, 5002, 7000));
        let now = monotonic_ms();
        assert!(now > 0 && monotonic_ms() >= now);
    }
}
