// SPDX-License-Identifier: MIT
use super::*;
use std::{io::{BufRead, BufReader}, process::{Child, Command, Stdio}};
use tokio::sync::mpsc::UnboundedReceiver;
use zbus::Proxy;

#[test]
fn text_is_cut_between_whole_characters() {
    for cluster in ["🇰🇷", "कि", "1\u{fe0f}\u{20e3}", "漢\u{e0100}", "ᄒ\u{1161}", "ᄀ가", "x\u{200c}", "\r\n", "👨\u{200d}👩\u{200d}👧", "👍🏽", "❤\u{fe0f}"] {
        let units = cluster.encode_utf16().count();
        for limit in 1..units { assert_eq!(bounded(&format!("a{cluster}z"), 1 + limit), "a", "{cluster} {limit}"); }
        assert_eq!(bounded(&format!("a{cluster}z"), 1 + units), format!("a{cluster}"));
    }
    for max in 0..13 { assert_eq!(bounded("🇰🇷🇯🇵🇺🇸", max).chars().count(), 2 * (max / 4)); }
    assert_eq!(bounded(&"한".repeat(300), 256), "한".repeat(256));
    assert_eq!(bounded(&"😀".repeat(129), 256), "😀".repeat(128));
    assert_eq!(bounded("aᅡ", 1), "a");
    assert_eq!(bounded("a\0b", 9), "ab");
}

#[test]
fn the_input_method_is_named_briefly() {
    assert_eq!(method_label("/Fcitx/im:Hangul:icon:description:menu,label=한"), "한");
    assert_eq!(method_label("/Fcitx/im:English:icon::menu"), "English");
    assert_eq!(method_label("/Fcitx/other:Other"), "");
    let long = |text: &str| method_label(&format!("/Fcitx/im:Emoji:icon:description:menu,label={text}"));
    assert_eq!(long(&format!("{}🇰🇷", "a".repeat(21))), "a".repeat(21));
    assert_eq!(long(&format!("{}❤\u{fe0f},other=1", "a".repeat(23))), "a".repeat(23));
    assert_eq!(long(&"😀".repeat(13)), "😀".repeat(12));
}

#[test]
fn long_lines_never_become_commands() {
    let mut lines = Lines::default();
    assert!(lines.feed(&vec![b'x'; MAX_COMMAND]).is_empty());
    assert!(lines.feed(b"x").is_empty());
    assert!(lines.feed(b"{}\n{\"a\"").is_empty());
    assert_eq!(lines.feed(b":1}\n\nb\rc\n"), [&b"{\"a\":1}"[..], b"", b"b\rc"]);
}

fn words(text: &[&str]) -> Vec<String> { text.iter().map(|word| (*word).to_owned()).collect() }

#[test]
fn only_a_visible_current_candidate_is_chosen_and_only_once() {
    let shown = || {
        let mut state = State::default();
        state.table(&words(&["", "1"]), &words(&["aux", "한"]), true, false, 0);
        state.show_lookup(true);
        state
    };
    for refused in [json!({"action": "select", "revision": 2, "index": 1}), json!({"action": "select", "revision": 1, "index": 0}),
        json!({"action": "select", "revision": 1, "index": true}), json!({"action": "select", "revision": 1.0, "index": 1}),
        json!({"action": "next", "revision": 1}), json!({"action": "Exit", "revision": 1}), json!([1]), Value::Null] {
        assert_eq!(shown().act(&refused), None, "{refused}");
    }
    let (mut state, select) = (shown(), json!({"action": "select", "revision": 1, "index": 1}));
    assert_eq!(state.act(&select), Some(Action::Select(1)));
    assert_eq!(state.act(&select), None);
    assert!(!state.lookup && state.rows.is_empty());
    let mut state = shown();
    assert_eq!(state.act(&json!({"action": "prev", "revision": 1})), Some(Action::Previous));
    assert!(state.lookup && !state.previous);
    state.show_lookup(false);
    assert_eq!(state.revision, 3);
    state.table(&words(&["1"]), &[], false, false, 0);
    assert!(state.rows.is_empty());
    state.table(&words(&["1"; 40]), &words(&["x"; 40]), false, false, 0);
    assert_eq!(state.rows.len(), MAX_CANDIDATES);
}

// ---- a private session bus -------------------------------------------------------

struct PrivateBus(Child, String);
impl Drop for PrivateBus {
    fn drop(&mut self) {
        let _ = self.0.kill();
        let _ = self.0.wait();
    }
}
impl PrivateBus {
    fn start() -> Self {
        let mut child = Command::new("dbus-daemon").args(["--session", "--nofork", "--nopidfile", "--address=unix:tmpdir=/tmp", "--print-address=1"])
            .stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::null()).spawn().expect("private dbus-daemon required");
        let mut address = String::new();
        BufReader::new(child.stdout.take().unwrap()).read_line(&mut address).unwrap();
        Self(child, address.trim().to_owned())
    }
    async fn client(&self) -> Connection {
        zbus::connection::Builder::address(self.1.as_str()).unwrap().build().await.unwrap()
    }
}

async fn state(out: &mut UnboundedReceiver<Value>, test: impl Fn(&Value) -> bool) -> Value {
    loop {
        let value = timeout(Duration::from_secs(5), out.recv()).await.expect("an update").expect("running");
        if test(&value) { return value["state"].clone(); }
    }
}

async fn table(conn: &Connection, text: &str) {
    let panel = Proxy::new(conn, PANEL, PANEL_PATH, PANEL2).await.unwrap();
    panel.call::<_, _, ()>("SetLookupTable", &(vec!["1"], vec![text], vec![""], false, true, 0, 0)).await.unwrap();
}

#[tokio::test(flavor = "current_thread")]
#[ignore = "requires private dbus-daemon"]
async fn private_bus_candidates_reach_the_shell_and_one_choice_returns() {
    let bus = PrivateBus::start();
    let (fcitx, conn, stranger) = (bus.client().await, bus.client().await, bus.client().await);
    fcitx.request_name(FCITX).await.unwrap();
    let (sender, lines) = mpsc::channel(4);
    let (emitted, mut out) = mpsc::unbounded_channel();
    let body = async {
        let heard = DBusProxy::new(&fcitx).await.unwrap();
        heard.add_match_rule(format!("type='signal',path='{PANEL_PATH}'").as_str().try_into().unwrap()).await.unwrap();
        let mut signals = MessageStream::from(&fcitx);
        // The input method appears after the panel.
        tokio::time::sleep(Duration::from_millis(100)).await;
        fcitx.request_name(INPUT).await.unwrap();
        state(&mut out, |value| value["ready"] == true).await;
        let panel = Proxy::new(&fcitx, PANEL, PANEL_PATH, "org.freedesktop.DBus.Introspectable").await.unwrap();
        let xml: String = panel.call("Introspect", &()).await.unwrap();
        assert!(xml.contains("SetLookupTable") && !xml.contains("Relative"));
        table(&fcitx, "한글").await;
        fcitx.emit_signal(None::<BusName>, INPUT_PATH, INPUT, "ShowLookupTable", &(true,)).await.unwrap();
        // Neither another client's calls nor its signals are shown.
        table(&stranger, "거짓").await;
        stranger.emit_signal(None::<BusName>, INPUT_PATH, INPUT, "UpdateAux", &("거짓", "")).await.unwrap();
        fcitx.emit_signal(None::<BusName>, INPUT_PATH, INPUT, "RegisterProperties", &(vec!["/Fcitx/im:Hangul:::menu,label=한"],)).await.unwrap();
        let shown = state(&mut out, |value| value["state"]["label"] == "한").await;
        assert_eq!(shown["rows"], json!([{"index": 0, "label": "1", "text": "한글"}]));
        assert_eq!((&shown["lookup"], &shown["following"], &shown["aux"]), (&json!(true), &json!(true), &json!("")));
        let choice = json!({"action": "select", "revision": shown["revision"], "index": 0}).to_string().into_bytes();
        for line in [choice.clone(), b"not json".to_vec(), choice] { sender.send(line).await.unwrap(); }
        assert_eq!(state(&mut out, |value| value["state"]["lookup"] == false).await["rows"], json!([]));
        // The services go: so does what is shown.
        fcitx.release_name(INPUT).await.unwrap();
        timeout(Duration::from_secs(5), async { while out.recv().await.is_some() {} }).await.unwrap();
        let mut chosen = Vec::new();
        while let Some(Some(Ok(message))) = signals.next().now_or_never() {
            if message.header().member().is_some_and(|name| name == "SelectCandidate") { chosen.push(message.body().deserialize::<i32>().unwrap()); }
        }
        assert_eq!(chosen, [0]);
        drop(sender);
    };
    let (served, ()) = tokio::join!(serve(&conn, lines, STARTUP, move |value| { let _ = emitted.send(value.clone()); Ok(()) }), body);
    assert!(matches!(served, Ok(Started::Done(true))));
}

#[tokio::test(flavor = "current_thread")]
#[ignore = "requires private dbus-daemon"]
async fn private_bus_nothing_is_replaced_or_waited_for_forever() {
    let bus = PrivateBus::start();
    let quick = Duration::from_millis(100);
    let attempt = |conn: Connection| async move {
        let (_sender, lines) = mpsc::channel(4);
        serve(&conn, lines, quick, |_| Ok(())).await
    };
    // No input method.
    assert!(matches!(attempt(bus.client().await).await, Ok(Started::Busy)));
    let fcitx = bus.client().await;
    fcitx.request_name(FCITX).await.unwrap();
    // It never offers the panel protocol.
    assert!(matches!(attempt(bus.client().await).await, Ok(Started::Done(false))));
    // The shell closes its end.
    let (sender, lines) = mpsc::channel(4);
    drop(sender);
    fcitx.request_name(INPUT).await.unwrap();
    assert!(matches!(serve(&bus.client().await, lines, STARTUP, |_| Ok(())).await, Ok(Started::Done(true))));
    // Another panel.
    let other = bus.client().await;
    tokio::time::sleep(quick).await;
    other.request_name(PANEL).await.unwrap();
    assert!(matches!(attempt(bus.client().await).await, Ok(Started::Busy)));
}
