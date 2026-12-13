// SPDX-License-Identifier: GPL-3.0-or-later
//! text-input v1 bridge: pure translation rules and a socketpair session with
//! a real input-method v2 client (standing in for fcitx5).

#![allow(clippy::expect_used, clippy::unwrap_used)]

use std::{
    io,
    os::unix::net::UnixStream,
    sync::{Arc, Mutex},
    time::{Duration, Instant},
};

use smithay::reexports::wayland_protocols::wp::text_input::zv3::server::zwp_text_input_v3::{
    ContentHint, ContentPurpose,
};
use wayland_client::{
    backend::WaylandError,
    delegate_noop,
    protocol::{
        wl_callback::{self, WlCallback},
        wl_registry::{self, WlRegistry},
        wl_seat::WlSeat,
    },
    Connection, Dispatch, EventQueue, QueueHandle, WEnum,
};
use wayland_protocols::wp::text_input::{
    zv1::client::{
        zwp_text_input_manager_v1::ZwpTextInputManagerV1,
        zwp_text_input_v1::{self, ZwpTextInputV1},
    },
    zv3::client::{
        zwp_text_input_manager_v3::ZwpTextInputManagerV3,
        zwp_text_input_v3::{self, ZwpTextInputV3},
    },
};
use wayland_protocols_misc::zwp_input_method_v2::client::{
    zwp_input_method_manager_v2::ZwpInputMethodManagerV2,
    zwp_input_method_v2::{self, ZwpInputMethodV2},
};

use super::{content_type_to_v3, translate_batch, ImBatch, V1Event};
use crate::{
    state::ClientState,
    test_support::{TestClient, TestClientState, TestServer},
};

fn preedit(text: &str, begin: i32, end: i32) -> Option<(String, i32, i32)> {
    Some((text.to_owned(), begin, end))
}

#[test]
fn preedit_is_underlined_with_the_caret_at_its_end() {
    let batch = ImBatch { preedit: preedit("한", 3, 3), ..ImBatch::default() };
    let (events, has_preedit) = translate_batch(batch, false);
    assert_eq!(events, vec![
        V1Event::PreeditStyling { index: 0, length: 3, selection: false },
        V1Event::PreeditCursor(3),
        V1Event::Preedit("한".into()),
    ]);
    assert!(has_preedit);
}

#[test]
fn hidden_cursor_and_selection_stay_inside_the_preedit() {
    let (events, _) = translate_batch(ImBatch { preedit: preedit("가나", -1, -1), ..ImBatch::default() }, false);
    assert_eq!(events[1], V1Event::PreeditCursor(6));
    let (events, _) = translate_batch(ImBatch { preedit: preedit("가나", 3, 99), ..ImBatch::default() }, false);
    assert_eq!(events, vec![
        V1Event::PreeditStyling { index: 0, length: 6, selection: false },
        V1Event::PreeditStyling { index: 3, length: 3, selection: true },
        V1Event::PreeditCursor(6),
        V1Event::Preedit("가나".into()),
    ]);
}

#[test]
fn commit_replaces_the_preedit_and_a_new_preedit_follows() {
    let batch = ImBatch { commit: Some("한".into()), preedit: preedit("ㄱ", 3, 3), ..ImBatch::default() };
    let (events, has_preedit) = translate_batch(batch, true);
    assert_eq!(events.first(), Some(&V1Event::Commit("한".into())));
    assert_eq!(events.last(), Some(&V1Event::Preedit("ㄱ".into())));
    assert!(has_preedit);

    // commit_string alone already clears the client's preedit.
    let (events, has_preedit) = translate_batch(ImBatch { commit: Some("글".into()), ..ImBatch::default() }, true);
    assert_eq!(events, vec![V1Event::Commit("글".into())]);
    assert!(!has_preedit);
}

#[test]
fn an_empty_commit_clears_a_visible_preedit_once() {
    let (events, has_preedit) = translate_batch(ImBatch::default(), true);
    assert_eq!(events, vec![V1Event::Preedit(String::new())]);
    assert!(!has_preedit);
    let (events, _) = translate_batch(ImBatch::default(), false);
    assert!(events.is_empty());
}

#[test]
fn deletion_precedes_the_commit_that_applies_it() {
    let batch = ImBatch { delete: Some((3, 1)), ..ImBatch::default() };
    let (events, _) = translate_batch(batch, false);
    assert_eq!(events, vec![
        V1Event::DeleteSurrounding { index: -3, length: 4 },
        V1Event::Commit(String::new()),
    ]);
    let batch = ImBatch { delete: Some((u32::MAX, u32::MAX)), commit: Some("x".into()), ..ImBatch::default() };
    let (events, _) = translate_batch(batch, false);
    assert_eq!(events[0], V1Event::DeleteSurrounding { index: -i32::MAX, length: u32::MAX });
    assert_eq!(events[1], V1Event::Commit("x".into()));
}

#[test]
fn content_types_map_to_text_input_v3_values() {
    // v1 `password` hint is hidden_text | sensitive_data in both versions.
    let (hint, purpose) = content_type_to_v3(0xc0, 8);
    assert_eq!(hint, ContentHint::HiddenText | ContentHint::SensitiveData);
    assert_eq!(purpose, ContentPurpose::Password);
    // v3 inserted `pin` before `date`.
    assert_eq!(content_type_to_v3(0, 9).1, ContentPurpose::Date);
    assert_eq!(content_type_to_v3(0, 12).1, ContentPurpose::Terminal);
    assert_eq!(content_type_to_v3(0, 99).1, ContentPurpose::Normal);
    // v1 `default` keeps completion, spell check and capitalisation.
    assert_eq!(content_type_to_v3(0x7, 0).0.bits(), 0x7);
    assert_eq!(content_type_to_v3(0xffff_ffff, 0).0.bits(), 0x3ff);
}

// ---- Protocol session -------------------------------------------------------

#[derive(Debug, Clone, PartialEq, Eq)]
enum ImEvent {
    Activate,
    Deactivate,
    Surrounding(String, u32, u32),
    ContentType(u32, u32),
    Done,
    Unavailable,
}

#[derive(Default)]
struct ImState {
    seat: Option<WlSeat>,
    manager: Option<ZwpInputMethodManagerV2>,
    events: Vec<ImEvent>,
    dones: u32,
    syncs: usize,
}

impl Dispatch<WlRegistry, ()> for ImState {
    fn event(state: &mut Self, registry: &WlRegistry, event: wl_registry::Event, _: &(), _: &Connection, qh: &QueueHandle<Self>) {
        if let wl_registry::Event::Global { name, interface, version } = event {
            match interface.as_str() {
                "wl_seat" => state.seat = Some(registry.bind(name, version.min(7), qh, ())),
                "zwp_input_method_manager_v2" => state.manager = Some(registry.bind(name, 1, qh, ())),
                _ => {}
            }
        }
    }
}

impl Dispatch<ZwpInputMethodV2, ()> for ImState {
    fn event(state: &mut Self, _: &ZwpInputMethodV2, event: zwp_input_method_v2::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        let event = match event {
            zwp_input_method_v2::Event::Activate => ImEvent::Activate,
            zwp_input_method_v2::Event::Deactivate => ImEvent::Deactivate,
            zwp_input_method_v2::Event::SurroundingText { text, cursor, anchor } => {
                ImEvent::Surrounding(text, cursor, anchor)
            }
            zwp_input_method_v2::Event::ContentType { hint, purpose } => {
                let hint = match hint { WEnum::Value(hint) => hint.bits(), WEnum::Unknown(raw) => raw };
                let purpose = match purpose { WEnum::Value(purpose) => u32::from(purpose), WEnum::Unknown(raw) => raw };
                ImEvent::ContentType(hint, purpose)
            }
            zwp_input_method_v2::Event::Done => {
                state.dones += 1;
                ImEvent::Done
            }
            zwp_input_method_v2::Event::Unavailable => ImEvent::Unavailable,
            _ => return,
        };
        state.events.push(event);
    }
}

impl Dispatch<WlCallback, ()> for ImState {
    fn event(state: &mut Self, _: &WlCallback, event: wl_callback::Event, _: &(), _: &Connection, _: &QueueHandle<Self>) {
        if let wl_callback::Event::Done { .. } = event {
            state.syncs += 1;
        }
    }
}

delegate_noop!(ImState: ignore WlSeat);
delegate_noop!(ImState: ZwpInputMethodManagerV2);

/// A trusted input-method client on its own socket pair.
struct ImClient {
    connection: Connection,
    queue: EventQueue<ImState>,
    data: ImState,
    object: ZwpInputMethodV2,
}

impl ImClient {
    fn connect(server: &mut TestServer) -> Self {
        let (server_socket, client_socket) = UnixStream::pair().expect("socket pair");
        client_socket.set_nonblocking(true).expect("nonblocking client socket");
        server.state.display_handle
            .insert_client(server_socket, Arc::new(ClientState::default()))
            .expect("server client");
        let connection = Connection::from_socket(client_socket).expect("client connection");
        let mut queue = connection.new_event_queue();
        connection.display().get_registry(&queue.handle(), ());
        let mut data = ImState::default();
        sync(server, &connection, &mut queue, &mut data);
        let manager = data.manager.clone().expect("input-method manager global");
        let seat = data.seat.clone().expect("seat global");
        let object = manager.get_input_method(&seat, &queue.handle(), ());
        let mut client = ImClient { connection, queue, data, object };
        // The bridge finds the new object from an idle callback.
        client.roundtrip(server);
        client.roundtrip(server);
        client
    }

    fn roundtrip(&mut self, server: &mut TestServer) {
        sync(server, &self.connection, &mut self.queue, &mut self.data);
    }

    fn commit(&mut self, server: &mut TestServer) {
        self.object.commit(self.data.dones);
        self.roundtrip(server);
    }

    fn take_events(&mut self) -> Vec<ImEvent> {
        std::mem::take(&mut self.data.events)
    }
}

fn sync(server: &mut TestServer, connection: &Connection, queue: &mut EventQueue<ImState>, data: &mut ImState) {
    let target = data.syncs + 1;
    connection.display().sync(&queue.handle(), ());
    let deadline = Instant::now() + Duration::from_secs(5);
    while data.syncs < target {
        connection.flush().expect("client flush");
        server.pump();
        if let Some(read) = connection.prepare_read() {
            match read.read() {
                Ok(_) => {}
                Err(WaylandError::Io(err)) if err.kind() == io::ErrorKind::WouldBlock => {}
                Err(err) => panic!("client read: {err}"),
            }
        }
        queue.dispatch_pending(data).expect("client dispatch");
        assert!(Instant::now() < deadline, "input-method roundtrip timed out");
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
enum AppEvent {
    Enter,
    Leave,
    Commit(u32, String),
    Preedit(u32, String),
    PreeditCursor(i32),
    Styling(u32, u32),
    Delete(i32, u32),
    V3Commit(String),
    V3Done(u32),
}

type AppLog = Arc<Mutex<Vec<AppEvent>>>;

#[derive(Default)]
struct AppGlobals {
    v1: Option<ZwpTextInputManagerV1>,
    v3: Option<ZwpTextInputManagerV3>,
}

#[derive(Clone, Default)]
struct AppRegistry(Arc<Mutex<AppGlobals>>);

impl Dispatch<WlRegistry, AppRegistry> for TestClientState {
    fn event(_: &mut Self, registry: &WlRegistry, event: wl_registry::Event, data: &AppRegistry, _: &Connection, qh: &QueueHandle<Self>) {
        if let wl_registry::Event::Global { name, interface, .. } = event {
            let mut globals = data.0.lock().unwrap();
            match interface.as_str() {
                "zwp_text_input_manager_v1" => globals.v1 = Some(registry.bind(name, 1, qh, ())),
                "zwp_text_input_manager_v3" => globals.v3 = Some(registry.bind(name, 1, qh, ())),
                _ => {}
            }
        }
    }
}

delegate_noop!(TestClientState: ZwpTextInputManagerV1);
delegate_noop!(TestClientState: ZwpTextInputManagerV3);

impl Dispatch<ZwpTextInputV1, AppLog> for TestClientState {
    fn event(_: &mut Self, _: &ZwpTextInputV1, event: zwp_text_input_v1::Event, log: &AppLog, _: &Connection, _: &QueueHandle<Self>) {
        let event = match event {
            zwp_text_input_v1::Event::Enter { .. } => AppEvent::Enter,
            zwp_text_input_v1::Event::Leave => AppEvent::Leave,
            zwp_text_input_v1::Event::CommitString { serial, text } => AppEvent::Commit(serial, text),
            zwp_text_input_v1::Event::PreeditString { serial, text, .. } => AppEvent::Preedit(serial, text),
            zwp_text_input_v1::Event::PreeditCursor { index } => AppEvent::PreeditCursor(index),
            zwp_text_input_v1::Event::PreeditStyling { index, length, .. } => AppEvent::Styling(index, length),
            zwp_text_input_v1::Event::DeleteSurroundingText { index, length } => AppEvent::Delete(index, length),
            _ => return,
        };
        log.lock().unwrap().push(event);
    }
}

impl Dispatch<ZwpTextInputV3, AppLog> for TestClientState {
    fn event(_: &mut Self, _: &ZwpTextInputV3, event: zwp_text_input_v3::Event, log: &AppLog, _: &Connection, _: &QueueHandle<Self>) {
        let event = match event {
            zwp_text_input_v3::Event::CommitString { text } => AppEvent::V3Commit(text.unwrap_or_default()),
            zwp_text_input_v3::Event::Done { serial } => AppEvent::V3Done(serial),
            _ => return,
        };
        log.lock().unwrap().push(event);
    }
}

fn app_globals(server: &mut TestServer, app: &mut TestClient) -> AppGlobals {
    let registry = AppRegistry::default();
    app.connection.display().get_registry(&app.queue.handle(), registry.clone());
    server.roundtrip(app);
    let globals = std::mem::take(&mut *registry.0.lock().unwrap());
    globals
}

fn take(log: &AppLog) -> Vec<AppEvent> {
    std::mem::take(&mut *log.lock().unwrap())
}

#[test]
fn text_input_v1_composes_korean_through_input_method_v2() {
    let mut server = TestServer::new();
    let mut im = ImClient::connect(&mut server);
    let mut app = server.connect();
    let window = server.window(&mut app, 240, 120);
    server.roundtrip(&mut app);
    assert_eq!(app.data.keyboard_focus.as_ref(), Some(&window.surface));
    // Smithay deactivates the input method when keyboard focus moves to the
    // new window; only the events from here on belong to the v1 session.
    im.roundtrip(&mut server);
    im.take_events();

    let globals = app_globals(&mut server, &mut app);
    let manager = globals.v1.expect("zwp_text_input_manager_v1 is advertised");
    let log = AppLog::default();
    let text_input = manager.create_text_input(&app.queue.handle(), log.clone());
    let seat = app.data.seat.clone().expect("seat");
    text_input.activate(&seat, &window.surface);
    text_input.set_content_type(
        zwp_text_input_v1::ContentHint::from_bits_truncate(0x200),
        zwp_text_input_v1::ContentPurpose::Normal,
    );
    text_input.set_surrounding_text("abc".into(), 3, 3);
    text_input.commit_state(7);
    server.roundtrip(&mut app);
    im.roundtrip(&mut server);

    assert_eq!(take(&log), vec![AppEvent::Enter]);
    assert_eq!(im.take_events(), vec![
        ImEvent::Activate,
        ImEvent::Done,
        ImEvent::ContentType(0x200, 0),
        ImEvent::Done,
        ImEvent::Surrounding("abc".into(), 3, 3),
        ImEvent::Done,
    ]);

    // ㅎ → 하 → 한, then 한 is committed while ㄱ starts the next syllable.
    im.object.set_preedit_string("ㅎ".into(), 3, 3);
    im.commit(&mut server);
    im.object.set_preedit_string("하".into(), 3, 3);
    im.commit(&mut server);
    im.object.commit_string("한".into());
    im.object.set_preedit_string("ㄱ".into(), 3, 3);
    im.commit(&mut server);
    server.roundtrip(&mut app);
    assert_eq!(take(&log), vec![
        AppEvent::Styling(0, 3),
        AppEvent::PreeditCursor(3),
        AppEvent::Preedit(7, "ㅎ".into()),
        AppEvent::Styling(0, 3),
        AppEvent::PreeditCursor(3),
        AppEvent::Preedit(7, "하".into()),
        AppEvent::Commit(7, "한".into()),
        AppEvent::Styling(0, 3),
        AppEvent::PreeditCursor(3),
        AppEvent::Preedit(7, "ㄱ".into()),
    ]);

    // Backspace over the last jamo leaves no preedit.
    im.commit(&mut server);
    im.object.delete_surrounding_text(3, 0);
    im.object.commit_string("x".into());
    im.commit(&mut server);
    server.roundtrip(&mut app);
    assert_eq!(take(&log), vec![
        AppEvent::Preedit(7, String::new()),
        AppEvent::Delete(-3, 3),
        AppEvent::Commit(7, "x".into()),
    ]);

    text_input.deactivate(&seat);
    server.roundtrip(&mut app);
    im.roundtrip(&mut server);
    assert_eq!(take(&log), vec![AppEvent::Leave]);
    assert_eq!(im.take_events(), vec![ImEvent::Deactivate, ImEvent::Done]);

    // Input after deactivation does not reach the v1 client.
    im.object.commit_string("y".into());
    im.commit(&mut server);
    server.roundtrip(&mut app);
    assert!(take(&log).is_empty());
}

#[test]
fn text_input_v3_serials_survive_a_v1_session() {
    let mut server = TestServer::new();
    let mut im = ImClient::connect(&mut server);
    let mut app = server.connect();
    let window = server.window(&mut app, 240, 120);
    server.roundtrip(&mut app);
    let globals = app_globals(&mut server, &mut app);
    let seat = app.data.seat.clone().expect("seat");

    let v1_log = AppLog::default();
    let v1 = globals.v1.expect("v1 manager").create_text_input(&app.queue.handle(), v1_log.clone());
    v1.activate(&seat, &window.surface);
    v1.set_surrounding_text("가".into(), 3, 3);
    v1.deactivate(&seat);
    server.roundtrip(&mut app);
    im.roundtrip(&mut server);
    im.take_events();

    // Smithay compares the input method's commit serial with the number of
    // `done` events it sent itself. The bridge's own `done` events must not
    // make the v3 commit look stale.
    let v3_log = AppLog::default();
    let v3 = globals.v3.expect("v3 manager").get_text_input(&seat, &app.queue.handle(), v3_log.clone());
    server.roundtrip(&mut app);
    v3.enable();
    v3.commit();
    server.roundtrip(&mut app);
    im.roundtrip(&mut server);
    assert!(im.take_events().contains(&ImEvent::Activate));
    im.object.commit_string("가".into());
    im.commit(&mut server);
    server.roundtrip(&mut app);
    let events = take(&v3_log);
    assert!(events.contains(&AppEvent::V3Commit("가".into())), "{events:?}");
    assert_eq!(events.last(), Some(&AppEvent::V3Done(1)), "the v3 commit must not be discarded: {events:?}");
    assert!(take(&v1_log).iter().all(|event| *event == AppEvent::Enter || *event == AppEvent::Leave));
}

#[test]
fn unfocused_clients_cannot_activate_and_focus_loss_ends_the_session() {
    let mut server = TestServer::new();
    let mut im = ImClient::connect(&mut server);
    let mut app = server.connect();
    let window = server.window(&mut app, 240, 120);
    server.roundtrip(&mut app);
    let globals = app_globals(&mut server, &mut app);
    let seat = app.data.seat.clone().expect("seat");
    let log = AppLog::default();
    let text_input = globals.v1.expect("v1 manager").create_text_input(&app.queue.handle(), log.clone());
    text_input.activate(&seat, &window.surface);
    server.roundtrip(&mut app);
    im.roundtrip(&mut server);
    assert_eq!(take(&log), vec![AppEvent::Enter]);
    im.take_events();

    // A newer window from another client takes keyboard focus.
    let mut other = server.connect();
    let other_window = server.window(&mut other, 200, 100);
    server.roundtrip(&mut other);
    server.roundtrip(&mut app);
    im.roundtrip(&mut server);
    assert_eq!(other.data.keyboard_focus.as_ref(), Some(&other_window.surface));
    assert!(app.data.keyboard_focus.is_none());
    assert_eq!(take(&log), vec![AppEvent::Leave]);
    assert!(im.take_events().contains(&ImEvent::Deactivate));

    // The background client cannot take the input method back.
    text_input.activate(&seat, &window.surface);
    server.roundtrip(&mut app);
    im.roundtrip(&mut server);
    assert!(take(&log).is_empty());
    assert!(!im.take_events().contains(&ImEvent::Activate));
    im.object.commit_string("z".into());
    im.commit(&mut server);
    server.roundtrip(&mut app);
    assert!(take(&log).is_empty());
}

#[test]
fn an_input_method_started_later_is_activated_for_the_waiting_client() {
    let mut server = TestServer::new();
    let mut app = server.connect();
    let window = server.window(&mut app, 240, 120);
    server.roundtrip(&mut app);
    let globals = app_globals(&mut server, &mut app);
    let seat = app.data.seat.clone().expect("seat");
    let log = AppLog::default();
    let text_input = globals.v1.expect("v1 manager").create_text_input(&app.queue.handle(), log.clone());
    text_input.activate(&seat, &window.surface);
    server.roundtrip(&mut app);
    assert_eq!(take(&log), vec![AppEvent::Enter]);

    let mut im = ImClient::connect(&mut server);
    im.roundtrip(&mut server);
    assert_eq!(im.take_events(), vec![ImEvent::Activate, ImEvent::Done]);
    im.object.set_preedit_string("ㅁ".into(), 3, 3);
    im.commit(&mut server);
    server.roundtrip(&mut app);
    assert_eq!(take(&log).last(), Some(&AppEvent::Preedit(0, "ㅁ".into())));
}

fn input_event_line(lines: &mut std::io::BufReader<UnixStream>) -> String {
    use std::io::BufRead;
    loop {
        let mut line = String::new();
        let read = lines.read_line(&mut line).expect("an IPC line before the read timeout");
        assert_ne!(read, 0, "the IPC stream closed");
        if line.starts_with("{\"event\":\"input\",") {
            return line;
        }
    }
}

#[test]
fn ipc_reports_text_input_activity_for_v1_and_v3_and_withholds_it_while_locked() {
    use std::io::Write;
    use crate::ipc::IpcRequest;

    let mut server = TestServer::new();
    let mut im = ImClient::connect(&mut server);
    let mut app = server.connect();
    let window = server.window(&mut app, 240, 120);
    server.roundtrip(&mut app);
    let globals = app_globals(&mut server, &mut app);
    let seat = app.data.seat.clone().expect("seat");
    assert!(!server.state.input_facts().text_input_active, "a focused window alone does not want text");

    // Subscribe once the window and its focus have been published.
    let path = std::env::temp_dir().join(format!("mm-ipc-text-input-{}.sock", std::process::id()));
    server.state.ipc_server = Some(crate::ipc::IpcServer::bind(path.clone()).unwrap());
    let mut subscriber = UnixStream::connect(&path).unwrap();
    subscriber.set_read_timeout(Some(Duration::from_secs(5))).unwrap();
    subscriber.write_all(b"subscribe\n").unwrap();
    server.state.poll_ipc();
    let mut lines = std::io::BufReader::new(subscriber);
    const ACTIVE: &str =
        "{\"event\":\"input\",\"tablet_mode\":false,\"touch_present\":false,\"pointing\":\"pointer\",\"text_input_active\":true}\n";
    const INACTIVE: &str =
        "{\"event\":\"input\",\"tablet_mode\":false,\"touch_present\":false,\"pointing\":\"pointer\",\"text_input_active\":false}\n";

    // text-input v1 (Chromium, Electron).
    let v1 = globals.v1.expect("v1 manager").create_text_input(&app.queue.handle(), AppLog::default());
    v1.activate(&seat, &window.surface);
    server.roundtrip(&mut app);
    assert!(server.state.input_facts().text_input_active);
    assert_eq!(input_event_line(&mut lines), ACTIVE, "the change is published right after the request");
    assert!(server.state.handle_ipc_request(IpcRequest::Status).contains("\"text_input_active\":true"));

    // A lock screen must not reveal that a text field is waiting behind it.
    server.state.lock = crate::state::LockState::Locked;
    assert!(!server.state.input_facts().text_input_active);
    assert!(server.state.handle_ipc_request(IpcRequest::Status).contains("\"text_input_active\":false"));
    server.state.lock = crate::state::LockState::Unlocked;
    assert!(server.state.input_facts().text_input_active);

    v1.deactivate(&seat);
    server.roundtrip(&mut app);
    assert!(!server.state.input_facts().text_input_active);
    assert_eq!(input_event_line(&mut lines), INACTIVE);

    // text-input v3 (GTK, Qt), which Smithay serves while an input method runs.
    im.roundtrip(&mut server);
    let v3 = globals.v3.expect("v3 manager").get_text_input(&seat, &app.queue.handle(), AppLog::default());
    server.roundtrip(&mut app);
    v3.enable();
    server.roundtrip(&mut app);
    assert!(!server.state.input_facts().text_input_active, "enable applies on commit");
    v3.commit();
    server.roundtrip(&mut app);
    assert!(server.state.input_facts().text_input_active);
    assert_eq!(input_event_line(&mut lines), ACTIVE);
    v3.disable();
    v3.commit();
    server.roundtrip(&mut app);
    assert!(!server.state.input_facts().text_input_active);
    assert_eq!(input_event_line(&mut lines), INACTIVE);

    // Focus moving to another client ends it without a disable request.
    v3.enable();
    v3.commit();
    server.roundtrip(&mut app);
    assert!(server.state.input_facts().text_input_active);
    assert_eq!(input_event_line(&mut lines), ACTIVE);
    let mut other = server.connect();
    let other_window = server.window(&mut other, 200, 100);
    server.roundtrip(&mut other);
    server.roundtrip(&mut app);
    assert_eq!(other.data.keyboard_focus.as_ref(), Some(&other_window.surface));
    assert!(!server.state.input_facts().text_input_active);
    assert_eq!(input_event_line(&mut lines), INACTIVE);
    im.roundtrip(&mut server);
}
