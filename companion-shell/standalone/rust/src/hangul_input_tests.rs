// SPDX-License-Identifier: MIT
// Korean input readiness: request parsing, the reported states, refusals and a
// stand-in fcitx5 controller on a private dbus-daemon. Nothing here talks to
// the user's session bus or to a real fcitx5.
use super::*;
use super::super::tests::PrivateBus;
use std::sync::{Arc, Mutex};

const GROUP: &str = "기본";

fn rows(ids: &[&str]) -> Vec<Entry> { ids.iter().map(|id| ((*id).to_owned(), String::new())).collect() }
fn names(ids: &[&str]) -> Vec<String> { ids.iter().map(|id| (*id).to_owned()).collect() }
fn shown(ids: &[&str]) -> Expected { Expected { group: GROUP.into(), ids: names(ids) } }
fn local() -> Local { Local { installed: true, modules: Default::default(), keys: Some(vec!["Control+space".into()]) } }
fn running(ids: &[&str], available: Option<bool>) -> Seen {
    let group = Group { name: GROUP.into(), layout: "us".into(), entries: rows(ids) };
    Seen { framework: Framework::Running, other: false, group: Some(group), available }
}
fn code(reply: Option<Reply<Request>>) -> &'static str { reply.unwrap().unwrap_err().code }

#[test]
fn a_request_is_exactly_one_of_four() {
    assert_eq!(parse(&["hangul-input", "status"]).unwrap().unwrap(), Request::Status);
    assert_eq!(parse(&["hangul-input", "start"]).unwrap().unwrap(), Request::Start);
    let raw = r#"{"group":"기본","ids":["keyboard-us","mozc"]}"#;
    assert_eq!(parse(&["hangul-input", "add", raw]).unwrap().unwrap(), Request::Add(shown(&["keyboard-us", "mozc"])));
    assert_eq!(parse(&["hangul-input", "restore", raw]).unwrap().unwrap(), Request::Restore(shown(&["keyboard-us", "mozc"])));
    assert_eq!(parse(&["hangul-input", "add", r#"{"ids":[],"group":"Default"}"#]).unwrap().unwrap(),
               Request::Add(Expected { group: "Default".into(), ids: vec![] }));
    // Anything else is not a request at all: no reply, exit status 2.
    for args in [&["hangul-input"][..], &["hangul-input", "status", "now"], &["hangul-input", "add"], &["hangul-input", "restore"],
        &["hangul-input", "start", "fcitx5"], &["hangul-input", "start", raw], &["hangul-input", "stop"],
        &["hangul-input", "add", raw, raw], &["hangul-input", "remove", raw], &["hangul", "status"], &[]] {
        assert!(parse(args).is_none(), "{args:?}");
    }
    assert!(dispatch(&["hangul-input", "install"]).is_none());
}

#[test]
fn a_malformed_group_description_is_refused_before_any_bus_call() {
    let long_id = format!(r#"{{"group":"a","ids":["{}"]}}"#, "x".repeat(129));
    let many: Vec<String> = (0..129).map(|index| format!("\"k{index}\"")).collect();
    let many = format!(r#"{{"group":"a","ids":[{}]}}"#, many.join(","));
    let huge = format!(r#"{{"group":"a","ids":[]{}}}"#, " ".repeat(MAX_REQUEST));
    for raw in ["", "null", "[]", "{}", "status", r#"{"group":"a"}"#, r#"{"ids":[]}"#, r#"{"group":"a","ids":[],"extra":1}"#,
        r#"{"group":"","ids":[]}"#, r#"{"group":1,"ids":[]}"#, r#"{"group":"a\tb","ids":[]}"#, r#"{"group":"a","ids":"hangul"}"#,
        r#"{"group":"a","ids":[1]}"#, r#"{"group":"a","ids":["a b"]}"#, r#"{"group":"a","ids":["한글"]}"#,
        r#"{"group":"a","ids":["a","a"]}"#, r#"{"group":"a","ids":[["a",""]]}"#, r#"{"group":"a","ids":[]} x"#,
        long_id.as_str(), many.as_str(), huge.as_str()] {
        assert_eq!(expected(raw), None, "{raw:.80}");
        assert_eq!(code(parse(&["hangul-input", "add", raw])), "hangul-request");
        assert_eq!(code(parse(&["hangul-input", "restore", raw])), "hangul-request");
        // The refusal is the whole reply: nothing ran.
        assert_eq!(dispatch(&["hangul-input", "add", raw]).unwrap().unwrap_err().code, "hangul-request");
    }
}

#[test]
fn the_report_says_what_was_seen_and_nothing_else() {
    let local = local();
    let unknown = report(&Seen::unknown(), &local);
    assert_eq!(unknown, json!({"schema": 1, "state": "unknown", "framework": "unknown", "installed": true, "configured": null,
        "available": null, "canAdd": false, "group": null, "ids": null, "toggleKeys": ["Control+space"]}));
    let stopped = Seen { framework: Framework::NotRunning, ..Seen::unknown() };
    let absent = Local { installed: false, modules: Default::default(), keys: None };
    assert_eq!(report(&stopped, &absent), json!({"schema": 1, "state": "framework-missing", "framework": "not-running",
        "installed": false, "configured": null, "available": null, "canAdd": false, "group": null, "ids": null, "toggleKeys": null}));
    assert_eq!(report(&Seen { other: true, ..stopped }, &local)["state"], "other-framework");
    let missing = report(&running(&["keyboard-us"], Some(true)), &local);
    assert_eq!((&missing["state"], &missing["configured"], &missing["available"], &missing["canAdd"]),
               (&json!("engine-missing"), &json!(false), &json!(true), &json!(true)));
    assert_eq!((&missing["group"], &missing["ids"]), (&json!(GROUP), &json!(["keyboard-us"])));
    let uninstalled = report(&running(&["keyboard-us"], Some(false)), &local);
    assert_eq!((&uninstalled["state"], &uninstalled["available"], &uninstalled["canAdd"]), (&json!("engine-missing"), &json!(false), &json!(false)));
    let empty = report(&running(&[], Some(true)), &local);
    assert_eq!((&empty["state"], &empty["canAdd"], &empty["ids"]), (&json!("engine-missing"), &json!(false), &json!([])));
    let ready = report(&running(&["keyboard-us", "hangul"], None), &local);
    assert_eq!((&ready["state"], &ready["configured"], &ready["canAdd"]), (&json!("ready"), &json!(true), &json!(false)));
    // Layout overrides and the default layout stay inside this process.
    let mut custom = running(&["keyboard-us"], Some(true));
    custom.group.as_mut().unwrap().entries[0].1 = "private-layout".into();
    assert!(!report(&custom, &local).to_string().contains("private-layout"));
}

#[test]
fn nothing_is_written_unless_a_running_group_was_read() {
    let seen = running(&["keyboard-us"], Some(true));
    let (owner, group) = writable(&seen, Some(":1.7")).unwrap();
    assert_eq!((owner, group.name.as_str()), (":1.7", GROUP));
    assert_eq!(writable(&seen, None).unwrap_err().code, "hangul-unread");
    let stopped = Seen { framework: Framework::NotRunning, ..Seen::unknown() };
    assert_eq!(writable(&stopped, None).unwrap_err().code, "hangul-framework");
    assert_eq!(writable(&Seen::unknown(), Some(":1.7")).unwrap_err().code, "hangul-unread");
    let unread = Seen { framework: Framework::Running, ..Seen::unknown() };
    assert_eq!(writable(&unread, Some(":1.7")).unwrap_err().code, "hangul-unread");
    let refused = with_status(CHANGED, &seen, &local());
    assert_eq!((refused.code, &refused.value.unwrap()["status"]["state"]), ("hangul-changed", &json!("engine-missing")));
}

#[tokio::test(flavor = "current_thread")]
async fn without_a_bus_the_state_is_unknown_and_changes_are_refused() {
    let local = local();
    assert_eq!(serve(None, &Request::Status, &local).await.unwrap()["state"], "unknown");
    assert_eq!(serve(None, &Request::Add(shown(&["keyboard-us"])), &local).await.unwrap_err().code, "hangul-bus");
    assert_eq!(serve(None, &Request::Restore(shown(&["keyboard-us"])), &local).await.unwrap_err().code, "hangul-bus");
    // Nothing is started for a session that cannot be seen.
    assert_eq!(serve(None, &Request::Start, &local).await.unwrap_err().code, "hangul-bus");
}

// ---- a stand-in controller -------------------------------------------------------

struct World {
    group: String,
    layout: String,
    entries: Vec<Entry>,
    installed: Vec<String>,
    /// "ok", "reject" (an error reply), "ignore" (accepted, not applied) or
    /// "lost" (applied, never answered).
    mode: &'static str,
    writes: Vec<(String, String, Vec<Entry>)>,
}

fn world(entries: Vec<Entry>) -> Arc<Mutex<World>> {
    Arc::new(Mutex::new(World { group: GROUP.into(), layout: "us".into(), entries,
        installed: names(&["keyboard-us", "keyboard-de", "mozc", "pinyin", "hangul"]), mode: "ok", writes: vec![] }))
}

struct FakeController(Arc<Mutex<World>>);
#[zbus::interface(name = "org.fcitx.Fcitx.Controller1")]
impl FakeController {
    fn current_input_method_group(&self) -> String { self.0.lock().unwrap().group.clone() }
    fn input_method_group_info(&self, name: &str) -> zbus::fdo::Result<(String, Vec<Entry>)> {
        let world = self.0.lock().unwrap();
        if name != world.group { return Err(zbus::fdo::Error::InvalidArgs("no such group".into())); }
        Ok((world.layout.clone(), world.entries.clone()))
    }
    fn available_input_methods(&self) -> Vec<(String, String, String, String, String, String, bool)> {
        self.0.lock().unwrap().installed.iter()
            .map(|id| (id.clone(), id.to_uppercase(), String::new(), String::new(), String::new(), "ko".to_owned(), false)).collect()
    }
    async fn set_input_method_group_info(&self, name: &str, layout: &str, entries: Vec<Entry>) -> zbus::fdo::Result<()> {
        let mode = {
            let mut world = self.0.lock().unwrap();
            world.writes.push((name.to_owned(), layout.to_owned(), entries.clone()));
            if world.mode == "reject" { return Err(zbus::fdo::Error::AccessDenied("refused".into())); }
            // Like fcitx5: an unknown group is ignored, and so are rows for engines it does not have.
            if name == world.group && world.mode != "ignore" {
                let known: Vec<Entry> = entries.into_iter().filter(|(id, _)| world.installed.contains(id)).collect();
                world.layout = layout.to_owned();
                world.entries = known;
            }
            world.mode
        };
        if mode == "lost" { std::future::pending::<()>().await; }
        Ok(())
    }
}

async fn fcitx(bus: &PrivateBus, world: &Arc<Mutex<World>>) -> Connection {
    zbus::connection::Builder::address(bus.address.as_str()).unwrap().name(FCITX).unwrap()
        .serve_at(CONTROLLER_PATH, FakeController(world.clone())).unwrap().build().await.unwrap()
}

async fn status(client: &Connection, local: &Local) -> Value { serve(Some(client), &Request::Status, local).await.unwrap() }

#[tokio::test(flavor = "current_thread")]
#[ignore = "requires private dbus-daemon"]
async fn private_bus_hangul_status_tells_the_states_apart() {
    let bus = PrivateBus::start();
    let client = bus.client().await;
    let local = local();
    // Nobody owns fcitx5's name.
    let value = status(&client, &local).await;
    assert_eq!((&value["state"], &value["framework"], &value["group"]), (&json!("framework-missing"), &json!("not-running"), &Value::Null));
    // ibus is in charge instead: that is not a missing framework.
    let ibus = bus.client().await;
    ibus.request_name(IBUS).await.unwrap();
    assert_eq!(status(&client, &local).await["state"], "other-framework");
    ibus.release_name(IBUS).await.unwrap();
    let kime = Local { installed: true, modules: ["kime".into(), String::new(), String::new()], keys: None };
    assert_eq!(status(&client, &kime).await["state"], "other-framework");

    let world = world(rows(&["keyboard-us"]));
    let _server = fcitx(&bus, &world).await;
    let value = status(&client, &local).await;
    assert_eq!(value, json!({"schema": 1, "state": "engine-missing", "framework": "running", "installed": true, "configured": false,
        "available": true, "canAdd": true, "group": GROUP, "ids": ["keyboard-us"], "toggleKeys": ["Control+space"]}));
    // A running fcitx5 is judged by itself, whatever the variables say.
    assert_eq!(status(&client, &kime).await["state"], "engine-missing");
    world.lock().unwrap().installed.retain(|id| id != "hangul");
    let value = status(&client, &local).await;
    assert_eq!((&value["state"], &value["available"], &value["canAdd"]), (&json!("engine-missing"), &json!(false), &json!(false)));
    world.lock().unwrap().installed.push("hangul".into());
    world.lock().unwrap().entries.clear();
    let value = status(&client, &local).await;
    assert_eq!((&value["state"], &value["ids"], &value["canAdd"]), (&json!("engine-missing"), &json!([]), &json!(false)));
    world.lock().unwrap().entries = rows(&["keyboard-us", "hangul"]);
    let value = status(&client, &local).await;
    assert_eq!((&value["state"], &value["configured"], &value["canAdd"]), (&json!("ready"), &json!(true), &json!(false)));
    // A list that cannot be trusted is not interpreted.
    world.lock().unwrap().entries = rows(&["keyboard-us", "keyboard-us"]);
    let value = status(&client, &local).await;
    assert_eq!((&value["state"], &value["framework"], &value["ids"]), (&json!("unknown"), &json!("running"), &Value::Null));
    assert!(world.lock().unwrap().writes.is_empty(), "reading never writes");
}

#[tokio::test(flavor = "current_thread")]
#[ignore = "requires private dbus-daemon"]
async fn private_bus_hangul_add_appends_once_and_restore_takes_only_that_row_back() {
    let bus = PrivateBus::start();
    let client = bus.client().await;
    let local = local();
    let mut before = rows(&["keyboard-us", "mozc"]);
    before[1].1 = "jp".into();
    let world = world(before.clone());
    let _server = fcitx(&bus, &world).await;
    let tapped = shown(&["keyboard-us", "mozc"]);

    let reply = serve(Some(&client), &Request::Add(tapped.clone()), &local).await.unwrap();
    assert_eq!((&reply["added"], &reply["status"]["state"]), (&json!(true), &json!("ready")));
    assert_eq!(reply["undo"], json!({"group": GROUP, "ids": ["keyboard-us", "mozc"]}));
    assert_eq!(reply["status"]["ids"], json!(["keyboard-us", "mozc", "hangul"]));
    let mut after = before.clone();
    after.push(("hangul".into(), String::new()));
    {
        let world = world.lock().unwrap();
        assert_eq!(world.entries, after, "every earlier row keeps its place and its layout");
        assert_eq!(world.writes, [(GROUP.to_owned(), "us".to_owned(), after.clone())], "one write, with the group's own default layout");
    }
    // The same tap again describes a list that no longer exists.
    let stale = serve(Some(&client), &Request::Add(tapped.clone()), &local).await.unwrap_err();
    assert_eq!((stale.code, &stale.value.unwrap()["status"]["state"]), ("hangul-changed", &json!("ready")));
    // Asked about the list as it is now, there is nothing to do.
    let again = serve(Some(&client), &Request::Add(shown(&["keyboard-us", "mozc", "hangul"])), &local).await.unwrap();
    assert_eq!((&again["added"], &again["undo"], &again["status"]["state"]), (&json!(false), &Value::Null, &json!("ready")));
    assert_eq!(world.lock().unwrap().writes.len(), 1);

    let reply = serve(Some(&client), &Request::Restore(tapped.clone()), &local).await.unwrap();
    assert_eq!((&reply["restored"], &reply["status"]["state"], &reply["status"]["canAdd"]), (&json!(true), &json!("engine-missing"), &json!(true)));
    assert_eq!(world.lock().unwrap().entries, before);
    assert_eq!(world.lock().unwrap().writes.len(), 2);
    let reply = serve(Some(&client), &Request::Restore(tapped.clone()), &local).await.unwrap();
    assert_eq!(reply["restored"], false);
    assert_eq!(world.lock().unwrap().writes.len(), 2);

    // Whatever the user did in between is theirs: it is never undone.
    for changed in [rows(&["keyboard-us", "mozc", "hangul", "pinyin"]), rows(&["mozc", "keyboard-us", "hangul"]), rows(&["keyboard-us", "hangul"])] {
        world.lock().unwrap().entries = changed.clone();
        let refused = serve(Some(&client), &Request::Restore(tapped.clone()), &local).await.unwrap_err();
        assert_eq!(refused.code, "hangul-changed", "{changed:?}");
        assert_eq!(world.lock().unwrap().entries, changed);
    }
    assert_eq!(world.lock().unwrap().writes.len(), 2);
}

#[tokio::test(flavor = "current_thread")]
#[ignore = "requires private dbus-daemon"]
async fn private_bus_hangul_refuses_what_it_cannot_stand_behind() {
    let bus = PrivateBus::start();
    let client = bus.client().await;
    let local = local();
    let world = world(rows(&["keyboard-us"]));
    let server = fcitx(&bus, &world).await;
    let tapped = shown(&["keyboard-us"]);
    let add = |expected: Expected| { let (client, local) = (&client, &local); async move { serve(Some(client), &Request::Add(expected), local).await } };

    // Another group, or another list, than the one that was shown.
    assert_eq!(add(Expected { group: "Work".into(), ids: names(&["keyboard-us"]) }).await.unwrap_err().code, "hangul-changed");
    assert_eq!(add(shown(&["keyboard-de"])).await.unwrap_err().code, "hangul-changed");
    assert_eq!(add(shown(&[])).await.unwrap_err().code, "hangul-changed");
    // The engine is not installed for fcitx5.
    world.lock().unwrap().installed.retain(|id| id != "hangul");
    let refused = add(tapped.clone()).await.unwrap_err();
    assert_eq!((refused.code, &refused.value.unwrap()["status"]["available"]), ("hangul-engine-missing", &json!(false)));
    world.lock().unwrap().installed.push("hangul".into());
    // An empty list would become a Korean-only one with no way back to a keyboard.
    world.lock().unwrap().entries.clear();
    assert_eq!(add(shown(&[])).await.unwrap_err().code, "hangul-not-addable");
    world.lock().unwrap().entries = rows(&["keyboard-us"]);
    assert!(world.lock().unwrap().writes.is_empty(), "none of the refusals above wrote anything");

    // fcitx5 answers with an error: nothing changed, and that is what is reported.
    world.lock().unwrap().mode = "reject";
    let refused = add(tapped.clone()).await.unwrap_err();
    assert_eq!((refused.code, &refused.value.unwrap()["status"]["state"]), ("hangul-write", &json!("engine-missing")));
    // fcitx5 accepts the call but the row is not there afterwards.
    world.lock().unwrap().mode = "ignore";
    let refused = add(tapped.clone()).await.unwrap_err();
    assert_eq!((refused.code, &refused.value.unwrap()["status"]["state"]), ("hangul-unconfirmed", &json!("engine-missing")));
    assert_eq!(world.lock().unwrap().entries, rows(&["keyboard-us"]));
    // The answer is lost after the change was made: the second look decides.
    world.lock().unwrap().mode = "lost";
    let reply = add(tapped.clone()).await.unwrap();
    assert_eq!((&reply["added"], &reply["status"]["state"]), (&json!(true), &json!("ready")));
    assert_eq!(world.lock().unwrap().entries, rows(&["keyboard-us", "hangul"]));

    // fcitx5 is gone: no call is addressed to the well-known name, so nothing is activated.
    let writes = world.lock().unwrap().writes.len();
    server.release_name(FCITX).await.unwrap();
    assert_eq!(add(shown(&["keyboard-us", "hangul"])).await.unwrap_err().code, "hangul-framework");
    assert_eq!(serve(Some(&client), &Request::Restore(tapped), &local).await.unwrap_err().code, "hangul-framework");
    assert_eq!(world.lock().unwrap().writes.len(), writes);
}

/// A stand-in fcitx5 that takes its name a moment after it was run, as the real one does.
async fn comes_up(bus: &PrivateBus, world: &Arc<Mutex<World>>, after: Duration) -> Connection {
    sleep(after).await;
    fcitx(bus, world).await
}

#[tokio::test(flavor = "current_thread")]
#[ignore = "requires private dbus-daemon"]
async fn private_bus_hangul_start_runs_an_installed_fcitx_only_when_nothing_else_is_in_charge() {
    let bus = PrivateBus::start();
    let client = bus.client().await;
    let local = local();
    let wait = Duration::from_secs(3);
    let never = || -> bool { panic!("nothing may be started here") };
    let state = |refused: Refusal| (refused.code, refused.value.map(|value| value["status"]["state"].clone()));

    // ibus is in charge: a second input method beside it would take the same keys.
    let ibus = bus.client().await;
    ibus.request_name(IBUS).await.unwrap();
    assert_eq!(state(start(&client, &local, wait, never).await.unwrap_err()), ("hangul-other-framework", Some(json!("other-framework"))));
    ibus.release_name(IBUS).await.unwrap();
    // So would one beside the input method this session's variables name.
    let kime = Local { installed: true, modules: ["kime".into(), String::new(), String::new()], keys: None };
    assert_eq!(state(start(&client, &kime, wait, never).await.unwrap_err()), ("hangul-other-framework", Some(json!("other-framework"))));
    // fcitx5 is not installed: there is nothing to run.
    let bare = Local { installed: false, modules: Default::default(), keys: None };
    let refused = start(&client, &bare, wait, never).await.unwrap_err();
    assert_eq!((refused.code, &refused.value.unwrap()["status"]["installed"]), ("hangul-not-installed", &json!(false)));

    // It could not be run at all.
    assert_eq!(state(start(&client, &local, wait, || false).await.unwrap_err()), ("hangul-start", Some(json!("framework-missing"))));
    // It was run and never appeared on the bus: that is not called a start.
    let began = Instant::now();
    assert_eq!(state(start(&client, &local, Duration::from_millis(300), || true).await.unwrap_err()),
               ("hangul-start", Some(json!("framework-missing"))));
    assert!(began.elapsed() >= Duration::from_millis(300), "the whole wait was given");

    // It appears a moment after it was run: the reply waits for its list.
    let world = world(rows(&["keyboard-us"]));
    let mut runs = 0;
    let (reply, server) = tokio::join!(start(&client, &local, wait, || { runs += 1; true }), comes_up(&bus, &world, Duration::from_millis(400)));
    assert_eq!(reply.unwrap(), json!({"started": true, "status": {"schema": 1, "state": "engine-missing", "framework": "running", "installed": true,
        "configured": false, "available": true, "canAdd": true, "group": GROUP, "ids": ["keyboard-us"], "toggleKeys": ["Control+space"]}}));
    assert_eq!(runs, 1, "it was run once");
    // It is running already: nothing is run a second time, and the reply says so.
    let reply = start(&client, &local, wait, never).await.unwrap();
    assert_eq!((&reply["started"], &reply["status"]["state"]), (&json!(false), &json!("engine-missing")));
    assert!(world.lock().unwrap().writes.is_empty(), "starting never writes a list");
    server.release_name(FCITX).await.unwrap();

    // Its name is there but its list cannot be trusted by the end of the wait:
    // it did start, and the state is left unknown for the next look.
    world.lock().unwrap().entries = rows(&["keyboard-us", "keyboard-us"]);
    let (reply, _server) = tokio::join!(start(&client, &local, Duration::from_millis(700), || true), comes_up(&bus, &world, Duration::from_millis(100)));
    let reply = reply.unwrap();
    assert_eq!((&reply["started"], &reply["status"]["state"], &reply["status"]["framework"], &reply["status"]["ids"]),
               (&json!(true), &json!("unknown"), &json!("running"), &Value::Null));
}
