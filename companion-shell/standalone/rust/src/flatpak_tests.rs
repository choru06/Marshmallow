// SPDX-License-Identifier: MIT
use super::*;

// Plain (piped) output in the shape flatpak's table printer writes: cells
// joined by tabs, each row right-trimmed, sizes from g_format_size.
const LIST: &str = "org.mozilla.firefox\tFirefox\t133.0.3\tflathub\tsystem\t272.1 MB\n\
org.gnome.Calculator\tCalculator\t47.1\tflathub\tuser\t5.9 MB\n\
com.example.Tabbed\tTab\there\t1\tflathub\tuser\t1 kB\n\
org.example.Bare\t\t\tlocal-repo\tsystem (extra)\n\
org.example.Odd\tNamé ✓\tv1 beta\tbad remote\tsystem (../x)\t12 bytes\r\n\
not-an-id\tX\t1\tflathub\tuser\t1.0 kB\n\
\n";

#[test]
fn installed_apps_are_read_from_plain_columns() {
    let rows = parse_installed(LIST);
    assert_eq!((rows.skipped, rows.truncated), (2, false));
    assert_eq!(rows.rows[0], Installed { app_id: "org.mozilla.firefox".into(), name: Some("Firefox".into()), version: Some("133.0.3".into()),
        origin: Some("flathub".into()), installation: Some("system"), bytes: Some(272_100_000) });
    assert_eq!((rows.rows[1].installation, rows.rows[1].bytes), (Some("user"), Some(5_900_000)));
    // Empty trailing cells are trimmed away by flatpak: still one row.
    assert_eq!(rows.rows[2], Installed { app_id: "org.example.Bare".into(), name: None, version: None, origin: Some("local-repo".into()),
        installation: Some("other"), bytes: None });
    assert_eq!(rows.rows[3], Installed { app_id: "org.example.Odd".into(), name: Some("Namé ✓".into()), version: Some("v1 beta".into()),
        origin: None, installation: None, bytes: Some(12) });
}

#[test]
fn a_title_row_and_overflow_are_not_apps() {
    let rows = parse_installed("Application ID\tName\tVersion\tOrigin\tInstallation\tInstalled size\norg.a.B\tB\t1\tr\tuser\t1 byte\n");
    assert_eq!((rows.rows.len(), rows.skipped, rows.rows[0].bytes), (1, 0, Some(1)));
    let many: String = (0..MAX_APPS + 3).map(|index| format!("org.example.App{index}\tApp\t1\tflathub\tuser\t1 kB\n")).collect();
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
