// SPDX-License-Identifier: MIT
use super::*;
use std::{cell::RefCell, os::unix::fs::PermissionsExt};

struct Temp(PathBuf);
impl Drop for Temp {
    fn drop(&mut self) { let _ = fs::remove_dir_all(&self.0); }
}
impl Temp {
    fn new(name: &str) -> Self {
        let path = env::temp_dir().canonicalize().unwrap().join(format!("mm-apps-{name}-{}", std::process::id()));
        let _ = fs::remove_dir_all(&path);
        fs::create_dir_all(&path).unwrap();
        fs::set_permissions(&path, fs::Permissions::from_mode(0o700)).unwrap();
        Self(path)
    }
    fn entry(&self, name: &str, text: &str) {
        let path = self.0.join(name);
        fs::create_dir_all(path.parent().unwrap()).unwrap();
        fs::write(&path, format!("[Desktop Entry]\nType=Application\n{text}\n")).unwrap();
    }
    fn catalog(&self) -> Catalog { Catalog::new([self.0.join("a"), self.0.join("b")], Place::new("ko_KR.UTF-8", "Marshmallow:X")) }
}

fn code<T>(reply: Reply<T>) -> &'static str { reply.map_or_else(|refusal| refusal.code, |_| "ok") }

#[test]
fn identifiers_are_plain() {
    for id in ["a.desktop", "_x.desktop", "org.a-b+c.desktop", "a.desktop.desktop"] { assert!(valid_id(id), "{id}"); }
    for id in ["", ".desktop", "-a.desktop", "../a.desktop", "a b.desktop", "a.desktop\n", "한.desktop", "a"] { assert!(!valid_id(id), "{id}"); }
    assert!(valid_id(&format!("{}.desktop", "a".repeat(248))) && !valid_id(&format!("{}.desktop", "a".repeat(249))));
}

#[test]
fn entries_follow_the_key_file_rules() {
    let keys = |text: &str| entry_keys(text.as_bytes());
    let found = keys("# c\n\n[Desktop Entry]\r\n Name = a b \nName[ko]=가\nA=1\nA=2\n[Other]\nA=3\n").unwrap();
    assert_eq!((&found[&b"Name"[..]][..], &found[&b"A"[..]][..]), (&b"a b "[..], &b"2"[..]));
    for bad in ["", "A=1\n[Desktop Entry]\n", "[Other]\n[Desktop Entry]\n", "[Desktop Entry]\nnothing\n", "[Desktop Entry]\n=x\n",
        "[Desktop Entry]\nA[x y]=1\n", "[Desktop Entry]\nEncoding=EUC-KR\n", "[Desktop Entry]\n[]\n"] { assert!(keys(bad).is_none(), "{bad:?}"); }
    assert_eq!(unescape(br"a\sb\\").as_deref(), Some("a b\\"));
    assert!(unescape(br"a\q").is_none() && unescape(br"a\").is_none() && unescape(b"\xff").is_none());
}

#[test]
fn the_program_is_the_first_shell_word() {
    for (line, word) in [("sh -c x", "sh"), (r#""/a b" %U"#, "/a b"), (r"a'b c'\ d", "ab c d"), ("# c\nsh", "sh"), ("a#b", "a#b"), (r#""a\"\x""#, r#"a"\x"#)] {
        assert_eq!(program(line).as_deref(), Some(word), "{line}");
    }
    for bad in ["", "  ", "'a", "\"a", r"a \", "#x"] { assert_eq!(program(bad), None, "{bad}"); }
}

#[test]
fn names_follow_the_language() {
    assert_eq!(Place::new("ko_KR.UTF-8@x:en", "").languages,
        ["ko_KR.UTF-8@x", "ko_KR@x", "ko.UTF-8@x", "ko@x", "ko_KR.UTF-8", "ko_KR", "ko.UTF-8", "ko", "en"]);
    let temp = Temp::new("names");
    temp.entry("a/applications/x.desktop", "Exec=sh\nName=English\nName[ko]= 한\u{202e}글 ");
    assert_eq!(label(&temp.catalog().find("x.desktop").unwrap(), "x.desktop"), "한글");
}

#[test]
fn only_apps_that_can_be_shown_and_started_are_listed() {
    let temp = Temp::new("listed");
    temp.entry("a/applications/ok.desktop", "Exec=sh %u\nName=B");
    temp.entry("a/applications/sub/in.desktop", "Exec=sh\nName=a");
    temp.entry("a/applications/only.desktop", "Exec=sh\nOnlyShowIn=KDE;Marshmallow;");
    for (name, text) in [("hidden", "Exec=sh\nHidden=true"), ("nodisplay", "Exec=sh\nNoDisplay=1"), ("none", "Name=x"),
        ("missing", "Exec=mm-no-such-program"), ("try", "Exec=sh\nTryExec=/mm-none"), ("other", "Exec=sh\nOnlyShowIn=KDE;"),
        ("not", "Exec=sh\nNotShowIn=X;"), ("quote", "Exec=sh '")] {
        temp.entry(&format!("a/applications/{name}.desktop"), text);
        // One in a more important folder hides the rest.
        temp.entry(&format!("b/applications/{name}.desktop"), "Exec=sh");
    }
    temp.entry("a/applications/bad id.desktop", "Exec=sh");
    let catalog = temp.catalog();
    let mut ids: Vec<String> = catalog.startup(None).into_keys().collect();
    ids.sort();
    assert_eq!(ids, ["ok.desktop", "only.desktop", "sub-in.desktop"]);
    assert_eq!(catalog.startup(Some(&["ok.desktop".into(), "x".into()])).len(), 1);
    assert!(catalog.find("missing.desktop").is_some() && catalog.find("hidden.desktop").is_some_and(|app| app.hidden));
    assert_eq!(startup_snapshot(&["gone.desktop".into()], &catalog.startup(None)),
        json!({"selected": [{"id": "gone.desktop", "label": "gone.desktop", "available": false}],
            "apps": [{"id": "sub-in.desktop", "label": "a"}, {"id": "ok.desktop", "label": "B"}, {"id": "only.desktop", "label": "Unnamed"}],
            "truncated": false}));
}

#[test]
fn startup_apps_run_once_per_login_and_edits_apply_to_the_next() {
    let temp = Temp::new("startup");
    for id in ["a", "b"] { temp.entry(&format!("a/applications/{id}.desktop"), "Exec=sh"); }
    let [config, first, second, third] = ["config", "1", "2", "3"].map(|name| temp.0.join(name));
    for path in [&config, &first, &second, &third] { fs::create_dir(path).unwrap(); }
    let edit = |action, id, expected| startup_edit(&config, &first, &temp.catalog(), action, id, expected);
    let launched = RefCell::new(Vec::new());
    let run = |session: &Path| startup_run(&config, session, || temp.catalog(), |path| {
        launched.borrow_mut().push(path.file_name().unwrap().to_owned());
        !path.ends_with("b.desktop")
    }, || true).unwrap();
    assert_eq!(code(edit("add", "a.desktop", "[]")), "startup-not-ready");
    assert_eq!(run(&first), json!({"alreadyStarted": false, "failed": []}));
    assert_eq!(edit("add", "a.desktop", "[]").unwrap()["selected"][0]["id"], "a.desktop");
    for (id, expected, refused) in [("b.desktop", "[]", "startup-changed"), ("none.desktop", r#"["a.desktop"]"#, "startup-id"),
        ("../b.desktop", "[]", "startup-id"), ("a.desktop", r#"["a.desktop"]"#, "startup-id"), ("b.desktop", "nonsense", "startup-error")] {
        assert_eq!(code(edit("add", id, expected)), refused, "{id}");
    }
    edit("add", "b.desktop", r#"["a.desktop"]"#).unwrap();
    assert_eq!(run(&first)["alreadyStarted"], true);
    assert!(launched.borrow().is_empty());
    assert_eq!(run(&second), json!({"alreadyStarted": false, "failed": ["b.desktop"]}));
    assert_eq!(*launched.borrow(), ["a.desktop", "b.desktop"]);
    edit("remove", "a.desktop", r#"["a.desktop","b.desktop"]"#).unwrap();
    assert_eq!(startup_read(&config).unwrap(), ["b.desktop"]);
    assert_eq!(fs::metadata(config.join(STARTUP_FILE)).unwrap().mode() & 0o777, 0o600);
    // The session has ended.
    assert_eq!(startup_run(&config, &third, || temp.catalog(), |_| panic!("ended"), || false).unwrap()["failed"], json!(["b.desktop"]));
}

#[test]
fn a_damaged_or_shared_startup_list_is_refused() {
    let temp = Temp::new("damaged");
    let target = temp.0.join(STARTUP_FILE);
    let read = |text: &str, mode| {
        fs::write(&target, text).unwrap();
        fs::set_permissions(&target, fs::Permissions::from_mode(mode)).unwrap();
        code(startup_read(&temp.0))
    };
    assert_eq!(read(r#"["a.desktop"]"#, 0o600), "ok");
    for text in [r#"["a.desktop","a.desktop"]"#, r#"["../a.desktop"]"#, "{}", "[1]"] { assert_eq!(read(text, 0o600), "startup-config", "{text}"); }
    assert_eq!(read("[", 0o600), "startup-error");
    assert_eq!(read("[]", 0o644), "startup-config");
    fs::remove_file(&target).unwrap();
    std::os::unix::fs::symlink("elsewhere", &target).unwrap();
    assert_eq!(code(startup_read(&temp.0)), "startup-error");
    assert_eq!(code(startup_config(temp.0.clone())), "ok");
    fs::set_permissions(&temp.0, fs::Permissions::from_mode(0o755)).unwrap();
    assert_eq!(code(startup_config(temp.0.clone())), "startup-config");
}

#[test]
fn default_apps_are_read_from_gio() {
    assert_eq!(parse_mime("Default application for ?x/y?: a.desktop\nRegistered applications:\n\ta.desktop\n\tc.desktop\nRecommended applications:\n\ta.desktop\n\tb.desktop\n"),
        (Some("a.desktop"), vec!["a.desktop", "b.desktop"]));
    assert_eq!(parse_mime("No default applications for ?x/y?\n"), (None, vec![]));
    assert_eq!(parse_mime("Default application for ?x?: a.desktop\nNo registered applications\nNo recommended applications\n"), (Some("a.desktop"), vec![]));
    assert_eq!(code(default_app("application/x-executable")), "association-type");
}

#[test]
fn a_known_tool_is_the_first_installed_one_that_runs() {
    let temp = Temp::new("known");
    let ids = ["missing.desktop", "hidden.desktop", "settings.desktop", "tool.desktop"];
    assert!(known_in(&temp.catalog(), &ids).is_none());
    temp.entry("a/applications/hidden.desktop", "Exec=sh\nName=숨김\nHidden=true");
    temp.entry("a/applications/tool.desktop", "Exec=sh\nName=도구");
    assert_eq!(known_in(&temp.catalog(), &ids).map(|app| app.label), Some("도구".to_owned()));
    // A settings module that is not listed in menus is still the right tool to open.
    temp.entry("b/applications/settings.desktop", "Exec=sh\nName=Printer settings\nName[ko]=프린터 설정\nNoDisplay=true");
    let found = known_in(&temp.catalog(), &ids).unwrap();
    assert_eq!((known_label(&found), found.path.ends_with("b/applications/settings.desktop")), ("프린터 설정", true));
    // The user's own hidden entry hides the shared one.
    temp.entry("a/applications/settings.desktop", "Exec=sh\nName=없음\nHidden=true");
    assert_eq!(known_in(&temp.catalog(), &ids).map(|app| app.label), Some("도구".to_owned()));
    assert!(known_in(&temp.catalog(), &["../tool.desktop", "tool"]).is_none());
}
