// SPDX-License-Identifier: MIT
use super::*;

// Plain (piped) output in the shape flatpak's table printer writes: cells
// joined by tabs, each row right-trimmed, sizes from g_format_size.
const LIST: &str = "org.mozilla.firefox\tFirefox\t133.0.3\tflathub\tsystem\t272.1 MB\tapp/org.mozilla.firefox/x86_64/stable\n\
org.gnome.Calculator\tCalculator\t47.1\tflathub\tuser\t5.9 MB\tapp/org.gnome.Calculator/x86_64/stable\n\
com.example.Tabbed\tTab\there\t1\tflathub\tuser\t1 kB\tapp/com.example.Tabbed/x86_64/stable\n\
org.example.Bare\t\t\tlocal-repo\tsystem (extra)\t\tapp/org.example.Bare/aarch64/23.08\n\
org.example.Odd\tNamé ✓\tv1 beta\tbad remote\tsystem (../x)\t12 bytes\tapp/org.example.Other/x86_64/stable\r\n\
not-an-id\tX\t1\tflathub\tuser\t1.0 kB\tapp/not-an-id/x86_64/stable\n\
\n";

#[test]
fn installed_apps_are_read_from_plain_columns() {
    let rows = parse_installed(LIST);
    assert_eq!((rows.skipped, rows.truncated), (2, false));
    assert_eq!(rows.rows[0], Installed { app_id: "org.mozilla.firefox".into(), name: Some("Firefox".into()), version: Some("133.0.3".into()),
        origin: Some("flathub".into()), installation: Some("system"), bytes: Some(272_100_000),
        app_ref: Some("app/org.mozilla.firefox/x86_64/stable".into()) });
    assert_eq!((rows.rows[1].installation, rows.rows[1].bytes), (Some("user"), Some(5_900_000)));
    // Empty trailing cells are trimmed away by flatpak: still one row.
    assert_eq!(rows.rows[2], Installed { app_id: "org.example.Bare".into(), name: None, version: None, origin: Some("local-repo".into()),
        installation: Some("other"), bytes: None, app_ref: Some("app/org.example.Bare/aarch64/23.08".into()) });
    // A ref that names another app is never offered for a change.
    assert_eq!(rows.rows[3], Installed { app_id: "org.example.Odd".into(), name: Some("Namé ✓".into()), version: Some("v1 beta".into()),
        origin: None, installation: None, bytes: Some(12), app_ref: None });
}

#[test]
fn a_title_row_and_overflow_are_not_apps() {
    let rows = parse_installed("Application ID\tName\tVersion\tOrigin\tInstallation\tInstalled size\tRef\n\
                                org.a.B\tB\t1\tr\tuser\t1 byte\tapp/org.a.B/x86_64/stable\n");
    assert_eq!((rows.rows.len(), rows.skipped, rows.rows[0].bytes), (1, 0, Some(1)));
    let many: String = (0..MAX_APPS + 3)
        .map(|index| format!("org.example.App{index}\tApp\t1\tflathub\tuser\t1 kB\tapp/org.example.App{index}/x86_64/stable\n")).collect();
    let rows = parse_installed(&many);
    assert_eq!((rows.rows.len(), rows.truncated), (MAX_APPS, true));
    assert_eq!(parse_installed(""), Rows { rows: Vec::new(), skipped: 0, truncated: false });
}

#[test]
fn sizes_are_approximate_bytes() {
    for (text, bytes) in [("0 bytes", Some(0)), ("1 byte", Some(1)), ("999 bytes", Some(999)), ("1.0 kB", Some(1000)), ("13.5 kB", Some(13_500)),
                          ("272.1 MB", Some(272_100_000)), ("1.2 GB", Some(1_200_000_000)), ("2 GB", Some(2_000_000_000)),
                          ("1.5\u{a0}GB", Some(1_500_000_000)), ("1.5\u{202f}MB", Some(1_500_000)), ("1.0 MiB", Some(1 << 20)),
                          (" 4.0 kB ", Some(4000)), ("1.5 bytes", None), ("1,5 MB", None), ("1.2", None), ("GB", None), ("-1 kB", None),
                          ("1.2 XB", None), ("1.2.3 MB", None), ("", None), ("12345678 PB", None), ("9999999 PB", None)] {
        assert_eq!(approx_bytes(text), bytes, "{text:?}");
    }
}

#[test]
fn application_ids_follow_flatpak() {
    for good in ["org.mozilla.firefox", "com.github.tchx84.Flatseal", "org.freedesktop.Platform.GL.default", "io.github._4lex.App",
                 "org.example.App-beta", "a.b.c"] {
        assert!(app_id(good), "{good}");
    }
    for bad in ["", "a.b", "org..x.App", "org.1x.App", "org.ex-ample.App", "org.example.App.", ".org.example.App", "org.example.Äpp",
                "org.example.App ", "org/example.x.App", "org.example.App\t", "--user"] {
        assert!(!app_id(bad), "{bad:?}");
    }
    assert!(app_id(&format!("org.example.{}", "a".repeat(243))) && !app_id(&format!("org.example.{}", "a".repeat(244))));
}

#[test]
fn updates_match_by_app_and_remote() {
    let updates = parse_updates("org.mozilla.firefox\tflathub\t71.0 MB\t275.3 MB\norg.gnome.Calculator\tgnome-nightly\t1.2 MB\n\
                                 org.example.Gone\tflathub\n\tflathub\t1 kB\t1 kB\n");
    assert_eq!(updates.skipped, 1);
    assert_eq!(updates.rows[0], Update { app_id: "org.mozilla.firefox".into(), origin: Some("flathub".into()),
        download: Some(71_000_000), installed: Some(275_300_000) });
    assert_eq!((updates.rows[1].download, updates.rows[1].installed), (Some(1_200_000), None));
    let reply = merge(parse_installed(LIST), Ok(updates), false);
    assert_eq!(reply["schemaVersion"], 1);
    assert_eq!(reply["updates"], json!({"state": "ok", "source": "cache", "count": 3}));
    assert_eq!(reply["apps"][0]["updateAvailable"], true);
    assert_eq!(reply["apps"][0]["update"], json!({"downloadBytes": 71_000_000, "installedBytes": 275_300_000}));
    // The calculator's update comes from another remote than its own.
    assert_eq!((&reply["apps"][1]["updateAvailable"], &reply["apps"][1]["update"]), (&json!(false), &Value::Null));
    assert_eq!(reply["apps"][0]["installedBytes"], 272_100_000);
    assert_eq!(reply["apps"][0]["ref"], "app/org.mozilla.firefox/x86_64/stable");
    assert_eq!(reply["apps"][3]["ref"], Value::Null);
    assert_eq!((&reply["skipped"], &reply["truncated"]), (&json!(2), &json!(false)));
}

#[test]
fn unknown_updates_are_not_reported_as_none() {
    for (state, online) in [("timeout", true), ("failed", false), ("unsupported", false)] {
        let reply = merge(parse_installed(LIST), Err(state), online);
        assert_eq!(reply["updates"], json!({"state": state, "source": if online { "network" } else { "cache" }}));
        assert!(reply["apps"].as_array().unwrap().iter().all(|app| app["updateAvailable"].is_null() && app["update"].is_null()));
    }
}

#[test]
fn remotes_report_only_scheme_and_host() {
    let rows = parse_remotes("flathub\tsystem\thttps://dl.flathub.org/repo/\n\
                              flathub\tuser\thttps://user:secret@Mirror.Example.org:8443/repo?token=x#y\n\
                              fedora\tsystem,oci\toci+https://registry.fedoraproject.org\n\
                              old\tsystem,disabled,no-gpg-verify\thttp://[fe80::1]:80/r\n\
                              local\tsystem (extra),filtered\tfile:///srv/repo\n\
                              odd\t\tgopher://x\n\
                              -bad\tuser\thttps://x\n\
                              blank\tuser\n");
    assert_eq!(rows.skipped, 1);
    let summary: Vec<_> = rows.rows.iter().map(|remote| (remote.name.as_str(), remote.installation, remote.disabled, remote.transport,
                                                         remote.host.as_deref())).collect();
    assert_eq!(summary, [
        ("flathub", Some("system"), false, "https", Some("dl.flathub.org")),
        ("flathub", Some("user"), false, "https", Some("mirror.example.org")),
        ("fedora", Some("system"), false, "oci+https", Some("registry.fedoraproject.org")),
        ("old", Some("system"), true, "http", Some("[fe80::1]")),
        ("local", Some("other"), false, "file", None),
        ("odd", None, false, "other", None),
        ("blank", Some("user"), false, "other", None),
    ]);
    for (url, host) in [("https://bad host/", None), ("https://-x.org/", None), ("https://[zz]/", None), ("https:///path", None),
                        ("https://x.org", Some("x.org")), ("HTTPS://X.ORG/", Some("x.org"))] {
        assert_eq!(url_host(url).1.as_deref(), host, "{url}");
    }
}

#[test]
fn the_desktop_manager_comes_first_when_it_can_be_opened() {
    let openable = ["gnome-software", "plasma-discover"];
    assert_eq!(preferred("KDE", &openable), Some("plasma-discover"));
    assert_eq!(preferred("ubuntu:GNOME", &openable), Some("gnome-software"));
    assert_eq!(preferred("niri", &openable), Some("gnome-software"));
    assert_eq!(preferred("KDE", &["gnome-software"]), Some("gnome-software"));
    assert_eq!(preferred("KDE", &[]), None);
    assert!(entry_hidden("[Desktop Entry]\nName=x\nHidden = true\n"));
    assert!(!entry_hidden("[Desktop Entry]\nHidden=false\n[Desktop Action x]\nHidden=true\n"));
}

#[test]
fn desktop_entries_are_looked_up_in_order() {
    let root = std::env::temp_dir().join(format!("marshmallow-flatpak-{}", std::process::id()));
    let (own, shared) = (root.join("own"), root.join("shared"));
    for dir in [&own, &shared] { std::fs::create_dir_all(dir.join("applications")).unwrap(); }
    std::fs::write(shared.join("applications/org.gnome.Software.desktop"), "[Desktop Entry]\nType=Application\n").unwrap();
    std::fs::write(shared.join("applications/org.kde.discover.desktop"), "[Desktop Entry]\nType=Application\n").unwrap();
    std::fs::write(own.join("applications/org.kde.discover.desktop"), "[Desktop Entry]\nHidden=true\n").unwrap();
    std::fs::create_dir(own.join("applications/mintinstall.desktop")).unwrap();
    let dirs = [own.clone(), shared.clone()];
    assert!(desktop_entry(&dirs, "org.gnome.Software.desktop"));
    assert!(!desktop_entry(&dirs, "org.kde.discover.desktop"));
    assert!(!desktop_entry(&dirs, "mintinstall.desktop"));
    assert!(!desktop_entry(&dirs, "missing.desktop"));
    std::fs::remove_dir_all(&root).unwrap();

    let home = Path::new("/home/u");
    let dirs = data_dirs(Some(home), None, Some("/usr/share:relative:/usr/share:/var/lib/flatpak/exports/share"));
    assert_eq!(dirs, ["/home/u/.local/share", "/usr/share", "/var/lib/flatpak/exports/share", "/home/u/.local/share/flatpak/exports/share",
                      "/var/lib/snapd/desktop"].map(PathBuf::from));
    assert_eq!(data_dirs(None, Some("/d"), Some(""))[..3], ["/d", "/usr/local/share", "/usr/share"].map(PathBuf::from));
}

const PERMISSIONS: &str = "[Context]
shared=network;ipc;
sockets=x11;wayland;pulseaudio;fallback-x11;if:x11:!has-wayland;
devices=dri;all;
features=bluetooth;devel;
filesystems=xdg-download;~/Games:create;home:ro;/media;xdg-run/pipewire-0;host-os:ro;xdg-config/kdeglobals:ro;bogus;
persistent=.mozilla;

[Session Bus Policy]
org.freedesktop.Notifications=talk
org.mpris.MediaPlayer2.firefox.*=own
org.freedesktop.Flatpak=talk
org.a11y.Bus=see

[System Bus Policy]
org.freedesktop.NetworkManager=talk
org.example.Weird=maybe

[Environment]
MOZ_ENABLE_WAYLAND=1
";

#[test]
fn permissions_map_to_coarse_categories() {
    let found = parse_permissions(PERMISSIONS).unwrap();
    assert_eq!((found.host, found.host_system, found.home), (None, Some(Access::ReadOnly), Some(Access::ReadOnly)));
    assert_eq!((found.home_folders, found.other_paths, found.unknown), (3, 2, 2));
    assert_eq!((found.session_talk, found.session_own, found.system_talk, found.system_own), (2, 1, 1, 0));
    let reply = found.value("org.mozilla.firefox", Some("system"));
    assert_eq!(reply["schemaVersion"], 1);
    assert_eq!(reply["installation"], "system");
    assert_eq!(reply["filesystems"], json!({"host": null, "hostSystem": "ro", "home": "ro", "homeFolders": 3, "otherPaths": 2}));
    assert_eq!((&reply["network"], &reply["ipc"]), (&json!(true), &json!(true)));
    assert_eq!(reply["sockets"], json!({"x11": true, "fallbackX11": true, "wayland": true, "pulseaudio": true, "sessionBus": false,
        "systemBus": false, "sshAuth": false, "pcsc": false, "cups": false, "gpgAgent": false, "inheritWaylandSocket": false}));
    assert_eq!(reply["devices"], json!({"all": true, "gpu": true, "input": false, "usb": false, "kvm": false, "shm": false}));
    assert_eq!(reply["features"]["bluetooth"], true);
    assert_eq!(reply["dbus"], json!({"sessionTalk": 2, "sessionOwn": 1, "systemTalk": 1, "systemOwn": 0}));
    assert_eq!(reply["highlights"], json!(["home-files", "all-devices", "x11", "devel"]));
}

#[test]
fn broad_and_revoked_permissions() {
    let found = parse_permissions("[Context]\nfilesystems=host;home:ro;home;!home;host-root:ro;\\;odd\\;;\nsockets=session-bus;system-bus;!x11;\
                                   !wayland;\nshared=!network;\n").unwrap();
    assert_eq!((found.host, found.home, found.unknown), (Some(Access::ReadWrite), None, 1));
    let reply = found.value("org.example.App", None);
    assert_eq!(reply["highlights"], json!(["host-files", "session-bus", "system-bus"]));
    assert_eq!((&reply["network"], &reply["sockets"]["x11"], &reply["installation"]), (&json!(false), &json!(false), &Value::Null));
    // No permissions at all is an answer.
    let none = parse_permissions("").unwrap().value("org.example.App", Some("user"));
    assert_eq!((&none["highlights"], &none["network"]), (&json!([]), &json!(false)));
    for bad in ["[Context\n", "shared network\n", "[Context]\nsockets\n"] {
        assert!(parse_permissions(bad).is_none(), "{bad:?}");
    }
    assert_eq!(items("a;b\\;c;;d\\\\;"), ["a", "b;c", "d\\"]);
}

// ---- updating and removing -----------------------------------------------------

#[test]
fn refs_follow_flatpak() {
    for good in ["app/org.mozilla.firefox/x86_64/stable", "app/org.example.App-beta/aarch64/23.08", "app/a.b.c/i386/beta_2",
                 "app/org.gnome.Builder/x86_64/master", "app/org.example.App/x86_64/_x"] {
        assert!(valid_ref(good), "{good}");
    }
    let long_branch = format!("app/org.example.App/x86_64/{}", "b".repeat(129));
    for bad in ["", "app/org.mozilla.firefox", "app/org.mozilla.firefox/x86_64", "runtime/org.gnome.Platform/x86_64/47",
                "app/org.mozilla.firefox/x86_64/stable/extra", "app/org..firefox/x86_64/stable", "app/org.mozilla.firefox/x86-64/stable",
                "app/org.mozilla.firefox//stable", "app/org.mozilla.firefox/x86_64/", "app/org.mozilla.firefox/x86_64/-stable",
                "app/org.mozilla.firefox/x86_64/.hidden", "app/org.mozilla.firefox/x86_64/sta ble", "app/org.mozilla.firefox/x86_64/st;able",
                "--user", "app/org.mozilla.firefox/x86_64/stable\n", "/app/org.mozilla.firefox/x86_64/stable", long_branch.as_str()] {
        assert!(!valid_ref(bad), "{bad:?}");
    }
}

#[test]
fn changes_use_fixed_argv_for_the_installation() {
    let firefox = "app/org.mozilla.firefox/x86_64/stable";
    assert_eq!(scope_flag("user"), Some("--user"));
    assert_eq!(scope_flag("system"), Some("--system"));
    for bad in ["other", "", "--user", "System", "both"] { assert_eq!(scope_flag(bad), None, "{bad:?}"); }
    assert_eq!(update_args(firefox, "--system"), ["update", "--noninteractive", "-y", "--system", firefox]);
    assert_eq!(uninstall_args(firefox, "--user", false), ["uninstall", "--noninteractive", "-y", "--user", firefox]);
    assert_eq!(uninstall_args(firefox, "--user", true), ["uninstall", "--noninteractive", "-y", "--user", "--delete-data", firefox]);
}

#[test]
fn data_is_shared_by_every_copy_of_an_app() {
    let list = "org.mozilla.firefox\tFirefox\t1\tflathub\tsystem\t1 kB\tapp/org.mozilla.firefox/x86_64/stable\n\
                org.mozilla.firefox\tFirefox\t2\tflathub-beta\tsystem\t1 kB\tapp/org.mozilla.firefox/x86_64/beta\n\
                org.gnome.Calculator\tCalculator\t47\tflathub\tuser\t1 kB\tapp/org.gnome.Calculator/x86_64/stable\n\
                org.gnome.Calculator\tCalculator\t47\tflathub\tsystem\t1 kB\tapp/org.gnome.Calculator/x86_64/stable\n\
                org.example.Only\tOnly\t1\tflathub\tuser\t1 kB\tapp/org.example.Only/x86_64/stable\n";
    let rows = parse_installed(list);
    assert_eq!(copies(&rows, "app/org.mozilla.firefox/x86_64/stable", "system"), (true, 1));
    assert_eq!(copies(&rows, "app/org.mozilla.firefox/x86_64/stable", "user"), (false, 2));
    assert_eq!(copies(&rows, "app/org.gnome.Calculator/x86_64/stable", "user"), (true, 1));
    assert_eq!(copies(&rows, "app/org.example.Only/x86_64/stable", "user"), (true, 0));
    assert_eq!(copies(&rows, "app/org.example.Gone/x86_64/stable", "user"), (false, 0));
    // An unreadable row could be another copy: never treat the data as unshared.
    let doubtful = parse_installed(&format!("{list}broken row\n"));
    assert_eq!(copies(&doubtful, "app/org.example.Only/x86_64/stable", "user"), (true, 1));
}

#[test]
fn running_instances_are_read_by_app_id() {
    let found = running("org.mozilla.firefox\n\norg.gnome.Calculator\nnot an id\n  org.example.App  \n");
    assert_eq!(found, ["org.mozilla.firefox", "org.gnome.Calculator", "org.example.App"]);
    assert!(running("").is_empty());
}

#[test]
fn a_change_reports_its_exit_and_stops_at_its_deadline() {
    let root = std::env::temp_dir().join(format!("marshmallow-flatpak-change-{}", std::process::id()));
    std::fs::create_dir_all(&root).unwrap();
    let (done, refused, slow, seen) = (root.join("done"), root.join("refused"), root.join("slow"), root.join("argv"));
    crate::test_support::write_script(&done, &format!("#!/bin/sh\nprintf '%s\\n' \"$@\" \"$LC_ALL\" > '{}'\nhead -c 4000000 /dev/zero\n",
                                                      seen.display()));
    crate::test_support::write_script(&refused, "#!/bin/sh\necho denied >&2\nexit 1\n");
    crate::test_support::write_script(&slow, "#!/bin/sh\nexec sleep 30\n");
    let firefox = "app/org.mozilla.firefox/x86_64/stable";
    // A long output is discarded, never collected or cut off.
    assert!(matches!(run_change(&done, &update_args(firefox, "--user"), Duration::from_secs(10)), Outcome::Done(_)));
    assert_eq!(std::fs::read_to_string(&seen).unwrap(), format!("update\n--noninteractive\n-y\n--user\n{firefox}\nC.UTF-8\n"));
    assert!(matches!(run_change(&refused, &["uninstall"], Duration::from_secs(10)), Outcome::Failed));
    let started = std::time::Instant::now();
    assert!(matches!(run_change(&slow, &["update"], Duration::from_millis(300)), Outcome::Timeout));
    assert!(started.elapsed() < Duration::from_secs(4), "SIGTERM ends it before the grace period");
    assert!(matches!(run_change(&root.join("missing"), &["update"], Duration::from_secs(1)), Outcome::Failed));
    std::fs::remove_dir_all(&root).unwrap();
}
