// SPDX-License-Identifier: MIT
use super::*;
use super::super::desktop_apps::Place;
use std::os::unix::fs::symlink;

struct Temp(PathBuf);
impl Drop for Temp {
    fn drop(&mut self) { let _ = fs::remove_dir_all(&self.0); }
}
impl Temp {
    fn new(name: &str) -> Self {
        let path = env::temp_dir().canonicalize().unwrap().join(format!("mm-defaults-{name}-{}", std::process::id()));
        let _ = fs::remove_dir_all(&path);
        fs::create_dir_all(&path).unwrap();
        fs::set_permissions(&path, fs::Permissions::from_mode(0o700)).unwrap();
        Self(path)
    }
    fn entry(&self, id: &str, text: &str) {
        let path = self.0.join("data/applications").join(id);
        fs::create_dir_all(path.parent().unwrap()).unwrap();
        fs::write(&path, format!("[Desktop Entry]\nType=Application\nName={id}\n{text}\n")).unwrap();
    }
    fn apps(&self) -> HashMap<String, App> { Catalog::new([self.0.join("data")], Place::new("C", "")).apps() }
}

fn code<T>(reply: Reply<T>) -> &'static str { reply.map_or_else(|refusal| refusal.code, |_| "ok") }

fn lists(texts: &[(&str, &str)]) -> Vec<(PathBuf, MimeApps)> {
    texts.iter().map(|(path, text)| (PathBuf::from(path), parse_list(text))).collect()
}

fn tools(names: &'static [&'static str]) -> impl Fn(&str) -> Option<PathBuf> {
    move |name: &str| names.iter().any(|known| *known == name).then(|| PathBuf::from(format!("/bin/{name}")))
}

#[test]
fn lists_keep_three_groups_and_plain_ids() {
    let list = parse_list("# c\n[Default Applications]\nText/Plain = a.desktop; ../b.desktop ;c.desktop;\nx/y=a.desktop\nx/y=b.desktop\n\
        [Other]\nx/z=a.desktop\n[Added Associations]\r\nx/y=c.desktop;\n[Removed Associations]\nx/y=d.desktop\n");
    assert_eq!(list.defaults["text/plain"], ["a.desktop", "c.desktop"]);
    assert_eq!(list.defaults["x/y"], ["b.desktop"]);
    assert!(!list.defaults.contains_key("x/z"));
    assert_eq!(list.added["x/y"], ["c.desktop"]);
    assert_eq!(list.removed["x/y"], ["d.desktop"]);
    assert_eq!(parse_list("x/y=a.desktop\n"), MimeApps::default());
}

#[test]
fn lists_are_read_in_the_specified_order() {
    assert_eq!(desktops("ubuntu:GNOME::bad name:X-Cinnamon"), ["ubuntu", "gnome", "x-cinnamon"]);
    let paths = list_paths(&["/c".into(), "relative".into(), "/etc/xdg".into()], &["/d".into()], &["kde".into()]);
    assert_eq!(paths, ["/c/kde-mimeapps.list", "/c/mimeapps.list", "/etc/xdg/kde-mimeapps.list", "/etc/xdg/mimeapps.list",
        "/d/applications/kde-mimeapps.list", "/d/applications/mimeapps.list"].map(PathBuf::from));
}

#[test]
fn the_most_important_installed_default_wins() {
    let temp = Temp::new("resolve");
    temp.entry("a.desktop", "Exec=sh %f\nMimeType=x/y;");
    temp.entry("b.desktop", "Exec=sh\nMimeType=x/y;X/Z;");
    temp.entry("c.desktop", "Exec=sh");
    temp.entry("hid.desktop", "Exec=sh\nHidden=true\nMimeType=x/y;");
    let apps = temp.apps();
    let found = |texts: &[(&str, &str)], mime| resolve(&lists(texts), &apps, mime);
    // An uninstalled or hidden default gives way to the next list's; a default need not list the type.
    let resolved = found(&[("/1", "[Default Applications]\nx/y=gone.desktop;hid.desktop;"),
        ("/2", "[Default Applications]\nx/y=c.desktop;a.desktop")], "x/y");
    assert_eq!(resolved.current, Some(Choice { id: "c.desktop".into(), file: Some("/2".into()) }));
    assert_eq!(resolved.configured.as_deref(), Some("gone.desktop"));
    assert_eq!(resolved.associated, ["a.desktop", "b.desktop"]);
    // Otherwise the most preferred association, unless removed in the same or a more important list.
    let resolved = found(&[("/1", "[Removed Associations]\nx/y=a.desktop;"), ("/2", "[Added Associations]\nx/y=c.desktop;a.desktop;")], "x/y");
    assert_eq!(resolved.current, Some(Choice { id: "c.desktop".into(), file: None }));
    assert_eq!(resolved.associated, ["c.desktop", "b.desktop"]);
    let resolved = found(&[("/1", "[Added Associations]\nx/y=a.desktop;"), ("/2", "[Removed Associations]\nx/y=a.desktop;b.desktop;")], "x/y");
    assert_eq!(resolved.associated, ["a.desktop"]);
    assert_eq!(found(&[], "x/z").associated, ["b.desktop"]);
    assert_eq!(found(&[], "x/none"), Resolved::default());
}

#[test]
fn browsers_must_open_addresses_and_a_split_web_default_is_shown() {
    let temp = Temp::new("web");
    let both = "MimeType=x-scheme-handler/http;x-scheme-handler/https;";
    temp.entry("one.desktop", &format!("Exec=sh %u\n{both}"));
    temp.entry("two.desktop", &format!("Exec=sh %U\nName=Two\n{both}"));
    temp.entry("half.desktop", "Exec=sh %u\nMimeType=x-scheme-handler/http;");
    temp.entry("file.desktop", &format!("Exec=sh %f\n{both}"));
    temp.entry("quiet.desktop", &format!("Exec=sh %u\nNoDisplay=true\n{both}"));
    let apps = temp.apps();
    let list = lists(&[("/u", "[Default Applications]\nx-scheme-handler/http=file.desktop;half.desktop;\nx-scheme-handler/https=two.desktop")]);
    let (row, ids) = category_row(&list, &apps, &CATEGORIES[0]);
    assert_eq!(ids, ["one.desktop", "two.desktop"]);
    assert_eq!((&row["current"]["id"], &row["current"]["source"], &row["current"]["file"]), (&json!("half.desktop"), &json!("default"), &json!("/u")));
    assert_eq!((&row["mismatch"], &row["byType"][1]["current"]["label"]), (&json!(true), &json!("Two")));
    assert_eq!(row["byType"][0]["configured"], "file.desktop");
    let (row, _) = category_row(&lists(&[]), &apps, &CATEGORIES[0]);
    assert_eq!((&row["current"]["id"], &row["current"]["source"], &row["mismatch"]), (&json!("half.desktop"), &json!("fallback"), &json!(true)));
    let (row, ids) = category_row(&list, &apps, &CATEGORIES[1]);
    assert_eq!((&row["current"], ids.len()), (&Value::Null, 0));
}

#[test]
fn only_the_default_group_is_rewritten() {
    let types = ["x-scheme-handler/http", "x-scheme-handler/https"];
    let text = "# mine\n[Added Associations]\nx-scheme-handler/http=a.desktop;\n\n[Default Applications]\r\n\
        X-Scheme-Handler/HTTP = a.desktop;b.desktop;\r\n# note\ntext/plain=t.desktop;\n\n[Other]\nk=v";
    assert_eq!(set_defaults(text, &types, "n.desktop"), "# mine\n[Added Associations]\nx-scheme-handler/http=a.desktop;\n\n\
        [Default Applications]\r\nX-Scheme-Handler/HTTP=n.desktop;\r\n# note\ntext/plain=t.desktop;\nx-scheme-handler/https=n.desktop;\n\n[Other]\nk=v");
    assert_eq!(set_defaults("", &types, "n.desktop"), "[Default Applications]\nx-scheme-handler/http=n.desktop;\nx-scheme-handler/https=n.desktop;\n");
    assert_eq!(set_defaults("[Other]\nk=v", &types[..1], "n.desktop"), "[Other]\nk=v\n\n[Default Applications]\nx-scheme-handler/http=n.desktop;\n");
    // Both groups keep their keys current; the last one takes new keys.
    assert_eq!(set_defaults("[Default Applications]\nx-scheme-handler/http=a.desktop\n[Default Applications]\nx=y", &types, "n.desktop"),
        "[Default Applications]\nx-scheme-handler/http=n.desktop;\n[Default Applications]\nx=y\nx-scheme-handler/https=n.desktop;\n");
}

#[test]
fn the_users_list_is_replaced_atomically_and_never_through_a_link() {
    let temp = Temp::new("write");
    let folder = temp.0.join("config");
    let list = folder.join(LIST);
    let save = || write_defaults(&folder, &["x/y"], "a.desktop", list_signature(&list).unwrap());
    assert_eq!(code(save()), "ok");
    assert_eq!(fs::read_to_string(&list).unwrap(), "[Default Applications]\nx/y=a.desktop;\n");
    assert_eq!(fs::metadata(&folder).unwrap().mode() & 0o777, 0o700);
    fs::write(&list, "#keep\n[Default Applications]\nx/y=b.desktop;\n").unwrap();
    fs::set_permissions(&list, fs::Permissions::from_mode(0o600)).unwrap();
    save().unwrap();
    assert_eq!(fs::read_to_string(&list).unwrap(), "#keep\n[Default Applications]\nx/y=a.desktop;\n");
    assert_eq!(fs::metadata(&list).unwrap().mode() & 0o777, 0o600);
    assert_eq!(fs::read_dir(&folder).unwrap().count(), 1);
    fs::set_permissions(&list, fs::Permissions::from_mode(0o664)).unwrap();
    assert_eq!(code(save()), "association-config");
    fs::remove_file(&list).unwrap();
    fs::write(temp.0.join("elsewhere"), "").unwrap();
    symlink(temp.0.join("elsewhere"), &list).unwrap();
    assert_eq!(code(save()), "association-config");
    assert_eq!(fs::read_to_string(temp.0.join("elsewhere")).unwrap(), "");
}

#[test]
fn a_desktop_list_that_decides_first_is_reported() {
    let temp = Temp::new("shadow");
    temp.entry("a.desktop", "Exec=sh\nMimeType=x/y;");
    let apps = temp.apps();
    let paths = ["/c/gnome-mimeapps.list", "/c/mimeapps.list", "/etc/mimeapps.list"].map(PathBuf::from);
    let target = Path::new("/c/mimeapps.list");
    let set = "[Default Applications]\nx/y=a.desktop;";
    let first = lists(&[("/c/gnome-mimeapps.list", set)]);
    assert_eq!(shadowing(&first, &paths, target, &apps, &["x/y"]), Some(Path::new("/c/gnome-mimeapps.list")));
    assert_eq!(shadowing(&first, &paths, target, &apps, &["x/z"]), None);
    // An uninstalled default there does not decide, and a later list never does.
    let later = lists(&[("/c/gnome-mimeapps.list", "[Default Applications]\nx/y=gone.desktop;"), ("/etc/mimeapps.list", set)]);
    assert_eq!(shadowing(&later, &paths, target, &apps, &["x/y"]), None);
}

#[test]
fn folders_open_in_the_default_then_a_file_manager_then_marshmallow_files() {
    assert_eq!(file_managers(&["xfce".into()])[..2], ["thunar", "nautilus"]);
    assert_eq!(file_managers(&[])[..2], ["nautilus", "dolphin"]);
    let temp = Temp::new("plan");
    temp.entry("fm.desktop", "Exec=sh %U\nMimeType=inode/directory;");
    let apps = temp.apps();
    let fm = resolve(&lists(&[("/u", "[Default Applications]\ninode/directory=fm.desktop;")]), &apps, FOLDER);
    let entry = apps["fm.desktop"].path.to_str().unwrap().to_owned();
    let (found, skipped) = plan("/home", &fm, &apps, &[], tools(&["gio", "nautilus"]), None);
    let found = found.unwrap();
    assert_eq!((found.route, skipped, &found.app["id"]), ("default", None, &json!("fm.desktop")));
    assert_eq!(found.argv, ["/bin/gio", "launch", entry.as_str(), "/home"]);
    // Without GIO the desktop's own file manager is used.
    let (found, skipped) = plan("/home", &fm, &apps, &["kde".into()], tools(&["nautilus", "dolphin"]), None);
    let found = found.unwrap();
    assert_eq!((found.route, skipped, &found.app), ("file-manager", Some("launcher-unavailable"), &json!({"program": "dolphin"})));
    assert_eq!(found.argv, ["/bin/dolphin", "/home"]);

    let own = Temp::new("plan-own");
    own.entry(MARSHMALLOW_FILES, "Exec=sh %f");
    let apps = own.apps();
    let none = resolve(&lists(&[]), &apps, FOLDER);
    let (found, skipped) = plan("/home", &none, &apps, &[], tools(&["gio"]), None);
    assert_eq!((found.unwrap().route, skipped), ("marshmallow", Some("no-default")));
    let gone = resolve(&lists(&[("/u", "[Default Applications]\ninode/directory=gone.desktop;")]), &apps, FOLDER);
    let (found, skipped) = plan("/home", &gone, &apps, &[], tools(&["sh", "python3"]), Some(Path::new("/bundle")));
    let found = found.unwrap();
    assert_eq!((found.route, skipped), ("marshmallow", Some("default-unavailable")));
    assert_eq!(found.argv, ["/bin/sh", "-c", BUNDLE_FILES, "marshmallow-files", "/bundle", "/bin/python3", "/home"]);
    let (found, skipped) = plan("/home", &gone, &apps, &[], tools(&["python3"]), Some(Path::new("/bundle")));
    assert!(found.is_none() && skipped == Some("default-unavailable"));
}

#[test]
fn only_readable_absolute_folders_are_opened() {
    let temp = Temp::new("folder");
    fs::create_dir(temp.0.join("in")).unwrap();
    fs::write(temp.0.join("file"), "").unwrap();
    let at = |name: &str| format!("{}/{name}", temp.0.display());
    assert_eq!(folder_path(&at("in/../in")), Some(at("in")));
    for bad in [String::new(), "relative".into(), "~user".into(), at("file"), at("none"), at("in\n"), at("in\u{202e}")] {
        assert_eq!(folder_path(&bad), None, "{bad:?}");
    }
}

#[test]
fn changes_need_a_known_category_and_confirmation() {
    assert_eq!(code(dispatch(&["set-default-app", "web", "a.desktop"]).unwrap()), "association-confirm");
    assert!(dispatch(&["set-default-app", "x/y", "a.desktop"]).is_none());
    assert_eq!(code(dispatch(&["set-default-app", "x-scheme-handler/http", "a.desktop", "--confirm"]).unwrap()), "association-category");
    assert_eq!(code(dispatch(&["set-default-app", "web", "../a.desktop", "--confirm"]).unwrap()), "association-id");
    assert!(dispatch(&["set-default-app", "web", "a.desktop", "--confirm", "b.desktop"]).is_none());
    assert!(dispatch(&["default-apps", "mail"]).is_none());
    assert_eq!(code(dispatch(&["set-default-app", "mail", "a.desktop", "--confirm", "", ""]).unwrap()), "association-category");
    assert!(dispatch(&["default-apps", "x"]).is_none() && dispatch(&["open-folder"]).is_none());
    assert_eq!(code(dispatch(&["open-folder", "relative"]).unwrap()), "folder-invalid");
}

#[test]
fn folder_dbus_uses_the_installed_basename_and_one_folder_with_or_without_exec() {
    let temp = Temp::new("folder-dbus");
    let id = "vendor-org.example.Files.desktop";
    let defaults = lists(&[("/u", "[Default Applications]\ninode/directory=vendor-org.example.Files.desktop;")]);
    let folder = "/home/작업 폴더";
    for exec in ["", "Exec=sh %U"] {
        temp.entry("vendor/org.example.Files.desktop", &format!("DBusActivatable=true\nMimeType=inode/directory;text/plain;\n{exec}"));
        let apps = temp.apps();
        let fm = resolve(&defaults, &apps, FOLDER);
        let (found, skipped) = plan(folder, &fm, &apps, &[], tools(&["gapplication", "gio", "nautilus"]), None);
        let found = found.unwrap();
        assert_eq!((found.route, skipped, &found.app["id"]), ("default", None, &json!(id)));
        assert_eq!(found.argv, ["/bin/gapplication", "launch", "org.example.Files", folder]);
        // Other MIME types still require Exec.
        assert_eq!(usable(&apps[id], "text/plain"), !exec.is_empty());
        let (found, skipped) = plan(folder, &fm, &apps, &[], tools(&["gio", "nautilus"]), None);
        assert_eq!((found.unwrap().route, skipped), ("file-manager", Some("launcher-unavailable")));
    }
}

#[test]
fn folder_dbus_skips_an_unusable_or_ambiguous_identity_before_dispatch() {
    let temp = Temp::new("folder-identity");
    for id in ["files.desktop", "org.example.2Files.desktop", "org.example..desktop",
               "vendor/org.example.Files.desktop", "vendor-org.example.Files.desktop"] {
        temp.entry(id, "Exec=sh %U\nDBusActivatable=true\nMimeType=inode/directory;");
    }
    let apps = temp.apps();
    let fm = resolve(&lists(&[("/u", "[Default Applications]\ninode/directory=vendor-org.example.Files.desktop;")]), &apps, FOLDER);
    let (found, skipped) = plan("/home", &fm, &apps, &[], tools(&["gapplication", "gio", "nautilus"]), None);
    assert_eq!((found.unwrap().route, skipped), ("file-manager", Some("default-unavailable")));
    // A mixed pair must also be skipped, regardless of enumeration order.
    for (nested, flat) in [("true", "false"), ("false", "true")] {
        temp.entry("vendor/org.example.Files.desktop", &format!("Exec=sh %U\nDBusActivatable={nested}"));
        temp.entry("vendor-org.example.Files.desktop", &format!("Exec=sh %U\nDBusActivatable={flat}"));
        let apps = temp.apps();
        let app = &apps["vendor-org.example.Files.desktop"];
        assert!(!usable(app, FOLDER));
        assert!(usable(app, "text/plain"));
    }
}
