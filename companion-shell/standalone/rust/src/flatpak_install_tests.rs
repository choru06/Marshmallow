// SPDX-License-Identifier: MIT
use super::*;

/// Answers each run from its argv; never starts flatpak.
struct Fake<F: FnMut(&str) -> Ran> { calls: Vec<String>, answer: F }

impl<F: FnMut(&str) -> Ran> Flatpak for Fake<F> {
    fn run(&mut self, args: &[&str], _limit: Duration, change: bool) -> Ran {
        let line = format!("{}{}", if change { "! " } else { "" }, args.join(" "));
        let ran = (self.answer)(&line);
        self.calls.push(line);
        ran
    }
}

fn fake<F: FnMut(&str) -> Ran>(answer: F) -> Fake<F> { Fake { calls: Vec::new(), answer } }
fn ok(text: &str) -> Ran { Ran::Exited { code: 0, out: text.as_bytes().to_vec(), err: String::new() } }
fn fail(err: &str) -> Ran { Ran::Exited { code: 1, out: Vec::new(), err: err.to_string() } }

const CALCULATOR: &str = "app/org.gnome.Calculator/x86_64/stable";
const PLATFORM: &str = "runtime/org.gnome.Platform/x86_64/47";
const USER_REMOTES: &str = "remotes --user --show-disabled --columns=name,options,url";
const SYSTEM_REMOTES: &str = "remotes --system --show-disabled --columns=name,options,url";

// `flatpak remote-info` as print_aligned writes it to a pipe, after an
// AppStream title line that must not be read as fields.
const INFO: &str = "Ref: app/org.evil.App/x86_64/stable - Download: 1 byte\n\
\n\
        ID: org.gnome.Calculator\n\
       Ref: app/org.gnome.Calculator/x86_64/stable\n\
      Arch: x86_64\n\
    Branch: stable\n\
   Version: 47.1\n\
   License: GPL-3.0-or-later\n\
Collection: org.flathub.Stable\n\
  Download: 2.1 MB\n\
 Installed: 6.4 MB\n\
   Runtime: org.gnome.Platform/x86_64/47\n\
       Sdk: org.gnome.Sdk/x86_64/47\n\
\n\
    Commit: 0123abcd\n\
   Subject: Update (abc)\n\
      Date: 2024-11-01 10:00:00 +0000\n\
    Commit: 4567ef00\n\
  Download: 9.9 GB\n";

const RUNTIME_INFO: &str = "        ID: org.gnome.Platform\n\
       Ref: runtime/org.gnome.Platform/x86_64/47\n\
  Download: 300.5 MB\n\
 Installed: 900.0 MB\n";

const METADATA: &str = "[Application]
name=org.gnome.Calculator
runtime=org.gnome.Platform/x86_64/47
sdk=org.gnome.Sdk/x86_64/47
command=gnome-calculator

[Context]
shared=network;ipc;
sockets=x11;wayland;fallback-x11;
devices=dri;
filesystems=xdg-download;

[Session Bus Policy]
org.gtk.vfs.*=talk

[Extension org.gnome.Calculator.Locale]
directory=share/runtime/locale
autodelete=true
";

#[test]
fn refs_follow_flatpak() {
    let found = parse_ref(CALCULATOR).unwrap();
    assert_eq!(found, Ref { kind: "app", id: "org.gnome.Calculator".into(), arch: "x86_64".into(), branch: "stable".into() });
    assert_eq!(found.text(), CALCULATOR);
    for good in [PLATFORM, "runtime/org.freedesktop.Platform.GL.default/x86_64/23.08", "app/org.example.App/aarch64/beta-1",
                 "app/org.example.App/i386/master_2"] {
        assert_eq!(parse_ref(good).map(|found| found.text()).as_deref(), Some(good), "{good}");
    }
    for bad in ["", "org.gnome.Calculator", "app/org.gnome.Calculator/x86_64", "app/org.gnome.Calculator/x86_64/stable/x",
                "App/org.gnome.Calculator/x86_64/stable", "extension/org.x.Y/x86_64/stable", "app/org.x.Y/X86_64/stable",
                "app/org.x.Y/x86_64/-stable", "app/org.x.Y/x86_64/.stable", "app/org.x.Y/x86_64/sta ble", "app/../x86_64/stable",
                "app/org.x.Y//stable", "app/org.x.Y/x86_64/", "app/org.x/x86_64/stable", "app/org.x.Y/x86-64/stable",
                "app/org.x.Y/x86_64/stable\n", "https://example.org/app.flatpakref"] {
        assert!(parse_ref(bad).is_none(), "{bad:?}");
    }
}

#[test]
fn options_are_strict() {
    const ALL: [&str; 5] = ["--remote", "--user", "--system", "--delete-data", "--confirm"];
    assert_eq!(options(&[], &ALL), Some(Options::default()));
    assert_eq!(options(&["--system", "--remote", "flathub", "--confirm"], &ALL),
               Some(Options { remote: Some("flathub"), place: Some(Place::System), delete_data: false, confirm: true }));
    for bad in [&["--user", "--system"][..], &["--user", "--user"], &["--remote"], &["--remote", "a", "--remote", "b"],
                &["--confirm", "--confirm"], &["--yes"], &["flathub"], &[""], &["--Confirm"]] {
        assert_eq!(options(bad, &ALL), None, "{bad:?}");
    }
    assert_eq!(options(&["--delete-data"], &ALL[..3]), None);
}

#[test]
fn requests_are_checked_before_anything_runs() {
    let request = plan_request("org.gnome.Calculator", &[]).unwrap();
    assert_eq!(request, PlanRequest { target: "org.gnome.Calculator", exact: None, remote: None, place: None });
    let request = plan_request(CALCULATOR, &["--remote", "flathub", "--system"]).unwrap();
    assert_eq!((request.exact.map(|found| found.text()), request.remote, request.place),
               (Some(CALCULATOR.to_string()), Some("flathub"), Some(Place::System)));
    for bad in [PLATFORM, "https://dl.flathub.org/repo/appstream/org.gnome.Calculator.flatpakref", "/tmp/app.flatpakref",
                "org.gnome.Calculator//stable", "org.gnome", "-org.gnome.Calculator", "--user"] {
        assert_eq!(plan_request(bad, &[]).unwrap_err().code, "flatpak-ref-invalid", "{bad:?}");
    }
    for bad in [&["--remote", "https://dl.flathub.org/repo/"][..], &["--remote", "-x"], &["--remote", ""], &["--confirm"], &["--delete-data"]] {
        assert_eq!(plan_request("org.gnome.Calculator", bad).unwrap_err().code, "flatpak-option-invalid", "{bad:?}");
    }

    let request = install_request(CALCULATOR, &["--remote", "flathub", "--user", "--confirm"]).unwrap();
    assert_eq!((request.reference.text(), request.remote, request.place), (CALCULATOR.to_string(), "flathub", Some(Place::User)));
    assert_eq!(install_request("org.gnome.Calculator", &["--remote", "flathub", "--confirm"]).unwrap_err().code, "flatpak-ref-invalid");
    assert_eq!(install_request(PLATFORM, &["--remote", "flathub", "--confirm"]).unwrap_err().code, "flatpak-ref-invalid");
    assert_eq!(install_request(CALCULATOR, &["--confirm"]).unwrap_err().code, "flatpak-option-invalid");
    assert_eq!(install_request(CALCULATOR, &["--remote", "a/b", "--confirm"]).unwrap_err().code, "flatpak-option-invalid");
    assert_eq!(install_request(CALCULATOR, &["--remote", "flathub", "--delete-data", "--confirm"]).unwrap_err().code,
               "flatpak-option-invalid");
    assert_eq!(install_request(CALCULATOR, &["--remote", "flathub"]).unwrap_err().code, "flatpak-confirm");

    assert_eq!(remove_request("org.gnome.Calculator", &["--delete-data", "--confirm"]).unwrap(),
               RemoveRequest { app: "org.gnome.Calculator", place: None, delete_data: true });
    assert_eq!(remove_request(CALCULATOR, &["--confirm"]).unwrap_err().code, "flatpak-app-invalid");
    assert_eq!(remove_request("org.gnome.Calculator", &[]).unwrap_err().code, "flatpak-confirm");
    assert_eq!(remove_request("org.gnome.Calculator", &["--remote", "flathub", "--confirm"]).unwrap_err().code, "flatpak-option-invalid");
    // Incomplete forms are not requests at all.
    for words in [&["flatpak-install"][..], &["flatpak-remove"], &["flatpak-install-plan"]] {
        assert!(dispatch(words).is_none(), "{words:?}");
    }
}

#[test]
fn remote_info_is_read_after_its_id_line() {
    let info = parse_remote_info(INFO);
    assert_eq!(info, RemoteInfo { reference: parse_ref(CALCULATOR), version: Some("47.1".into()), download: Some(2_100_000),
                                  installed: Some(6_400_000), runtime: parse_ref(PLATFORM) });
    assert_eq!(parse_remote_info("Ref: app/org.x.Y/x86_64/stable\nDownload: 1 kB\n"), RemoteInfo::default());
    let odd = parse_remote_info("ID: org.x.Y\nRef: app/org.x.Y/x86_64/sta ble\nDownload: lots\nInstalled: 1.5 GiB\nVersion: \u{202e}1\n");
    assert_eq!((odd.reference, odd.download, odd.installed, odd.version), (None, None, Some(1_610_612_736), None));
}

#[test]
fn metadata_gives_the_runtime_and_permissions() {
    assert_eq!(metadata_runtime(METADATA), parse_ref(PLATFORM));
    assert_eq!(metadata_runtime("[Context]\nruntime=org.gnome.Platform/x86_64/47\n"), None);
    assert_eq!(metadata_runtime("[Application]\nruntime=org.gnome.Platform/x86_64\n"), None);
    let summary = parse_permissions(METADATA).unwrap().summary();
    assert!(summary.get("schemaVersion").is_none() && summary.get("appId").is_none());
    assert_eq!((&summary["network"], &summary["sockets"]["x11"], &summary["devices"]["gpu"]), (&json!(true), &json!(true), &json!(true)));
    assert_eq!((&summary["filesystems"]["homeFolders"], &summary["dbus"]["sessionTalk"]), (&json!(1), &json!(1)));
    assert_eq!(summary["highlights"], json!(["x11"]));
}

#[test]
fn remotes_say_whether_they_are_signed() {
    let rows = parse_remotes("flathub\t\thttps://dl.flathub.org/repo/\nlocal\tdisabled,no-gpg-verify\thttp://repo.example.org/\n");
    assert_eq!(rows.rows.iter().map(|remote| (remote.gpg_verify, remote.disabled)).collect::<Vec<_>>(), [(true, false), (false, true)]);
}

fn remote(name: &str, disabled: bool) -> Remote {
    Remote { name: name.into(), installation: None, disabled, gpg_verify: true, transport: "https", host: None }
}

#[test]
fn only_one_configured_remote_is_chosen() {
    let found = [(Place::User, remote("flathub", false)), (Place::System, remote("flathub", false)),
                 (Place::System, remote("fedora", false)), (Place::System, remote("old", true))];
    let pick = |name, place| choose(&found, name, place).map(|(place, remote)| (*place, remote.name.as_str()));
    assert_eq!(pick(Some("flathub"), Some(Place::User)).unwrap(), (Place::User, "flathub"));
    assert_eq!(pick(Some("fedora"), None).unwrap(), (Place::System, "fedora"));
    assert_eq!(pick(Some("fedora"), Some(Place::User)).unwrap_err().code, "flatpak-no-remote");
    assert_eq!(pick(Some("nowhere"), None).unwrap_err().code, "flatpak-no-remote");
    assert_eq!(pick(Some("old"), None).unwrap_err().code, "flatpak-remote-disabled");
    assert_eq!(pick(None, Some(Place::User)).unwrap(), (Place::User, "flathub"));
    let both = pick(Some("flathub"), None).unwrap_err();
    assert_eq!(both.code, "flatpak-source-ambiguous");
    assert_eq!(both.value.unwrap()["candidates"], json!([{"remote": "flathub", "installation": "user"},
                                                         {"remote": "flathub", "installation": "system"}]));
    // Disabled remotes are never picked without being named.
    let several = pick(None, Some(Place::System)).unwrap_err().value.unwrap();
    assert_eq!(several["candidates"].as_array().unwrap().len(), 2);
    assert_eq!(choose(&found[3..], None, None).unwrap_err().code, "flatpak-no-remote");
}

#[test]
fn errors_are_told_apart_by_flatpak_text() {
    let code = |text: &str| cause(text).map(|found| found.code);
    for (text, expected) in [
        ("error: Failed to install org.x.Y: No space left on device", Some("flatpak-no-space")),
        ("error: Not enough disk space to complete this operation", Some("flatpak-no-space")),
        ("error: Flatpak system operation Deploy not allowed for user", Some("flatpak-auth-denied")),
        ("GDBus.Error:org.freedesktop.DBus.Error.AccessDenied: denied", Some("flatpak-auth-denied")),
        ("error: While fetching https://dl.flathub.org/repo/summary: Could not resolve hostname", Some("flatpak-network")),
        ("error: Timeout was reached", Some("flatpak-network")),
        ("error: app/org.x.Y/x86_64/stable already installed", Some("flatpak-already-installed")),
        ("error: app/org.x.Y/x86_64/stable not installed", Some("flatpak-not-installed")),
        ("error: Nothing matches org.x.Y in remote flathub", Some("flatpak-not-found")),
        ("error: No remote refs found for ‘org.x.Y’", Some("flatpak-not-found")),
        ("error: Remote ‘nowhere’ not found", Some("flatpak-no-remote")),
        ("error: Something else", None),
        ("", None),
    ] {
        assert_eq!(code(text), expected, "{text:?}");
    }
    assert_eq!(failure(Ran::Cancelled, CHANGE_FAILED).code, "flatpak-cancelled");
    assert_eq!(failure(Ran::Timeout, CHANGE_FAILED).code, "flatpak-timeout");
    assert_eq!(failure(Ran::Missing, CHANGE_FAILED).code, "flatpak-missing");
    assert_eq!(failure(ok(""), CHANGE_FAILED).code, "flatpak-unconfirmed");
    assert_eq!(failure(fail("odd"), CHANGE_FAILED).message, CHANGE_FAILED.message);
}

#[test]
fn sizes_count_a_missing_runtime() {
    let app = parse_remote_info(INFO);
    let runtime = |installed, info: Option<&str>| Needed { reference: parse_ref(PLATFORM).unwrap(), installed, info: info.map(parse_remote_info) };
    assert_eq!(sizes(&app, Some(&runtime(Some(false), Some(RUNTIME_INFO)))),
               json!({"state": "ok", "downloadBytes": 302_600_000, "installedBytes": 906_400_000, "extensionsCounted": false}));
    assert_eq!(sizes(&app, Some(&runtime(Some(true), None))),
               json!({"state": "ok", "downloadBytes": 2_100_000, "installedBytes": 6_400_000, "extensionsCounted": false}));
    for unknown in [runtime(None, Some(RUNTIME_INFO)), runtime(Some(false), None), runtime(Some(false), Some("ID: x\nDownload: 1 kB\n"))] {
        assert_eq!(sizes(&app, Some(&unknown))["state"], "partial");
        assert_eq!(sizes(&app, Some(&unknown))["downloadBytes"], 2_100_000);
    }
    assert_eq!(sizes(&RemoteInfo::default(), None),
               json!({"state": "unknown", "downloadBytes": null, "installedBytes": null, "extensionsCounted": false}));
    assert_eq!(runtime(Some(false), Some(RUNTIME_INFO)).value(),
               json!({"ref": PLATFORM, "installed": false, "downloadBytes": 300_500_000, "installedBytes": 900_000_000}));
}

/// A user installation of the calculator from flathub, runtime missing.
fn plan_answers(line: &str) -> Ran {
    match line {
        USER_REMOTES => ok("flathub\t\thttps://dl.flathub.org/repo/\n"),
        SYSTEM_REMOTES => ok("flathub\t\thttps://dl.flathub.org/repo/\nlocal\tno-gpg-verify\thttp://repo.example.org/\n"),
        "remote-info --user flathub org.gnome.Calculator" | "remote-info --user flathub app/org.gnome.Calculator/x86_64/stable" => ok(INFO),
        "remote-info --user --show-metadata flathub app/org.gnome.Calculator/x86_64/stable" => ok(METADATA),
        "info --user --show-ref app/org.gnome.Calculator/x86_64/stable" => fail("error: org.gnome.Calculator/x86_64/stable not installed"),
        "info --show-ref runtime/org.gnome.Platform/x86_64/47" => fail("error: org.gnome.Platform/x86_64/47 not installed"),
        "remote-info --user flathub runtime/org.gnome.Platform/x86_64/47" => ok(RUNTIME_INFO),
        other => panic!("unexpected flatpak {other}"),
    }
}

#[test]
fn a_plan_shows_source_size_and_permissions_without_changing_anything() {
    let mut flatpak = fake(plan_answers);
    let reply = plan(&mut flatpak, &plan_request("org.gnome.Calculator", &["--user"]).unwrap()).unwrap();
    assert_eq!(flatpak.calls, [USER_REMOTES, "remote-info --user flathub org.gnome.Calculator",
        "remote-info --user --show-metadata flathub app/org.gnome.Calculator/x86_64/stable",
        "info --user --show-ref app/org.gnome.Calculator/x86_64/stable", "info --show-ref runtime/org.gnome.Platform/x86_64/47",
        "remote-info --user flathub runtime/org.gnome.Platform/x86_64/47"]);
    assert_eq!((&reply["schemaVersion"], &reply["ref"], &reply["appId"], &reply["arch"], &reply["branch"], &reply["version"]),
               (&json!(1), &json!(CALCULATOR), &json!("org.gnome.Calculator"), &json!("x86_64"), &json!("stable"), &json!("47.1")));
    assert_eq!((&reply["installation"], &reply["installed"]), (&json!("user"), &json!(false)));
    assert_eq!(reply["remote"], json!({"name": "flathub", "transport": "https", "host": "dl.flathub.org", "gpgVerify": true}));
    assert_eq!(reply["runtime"]["ref"], PLATFORM);
    assert_eq!(reply["size"]["downloadBytes"], 302_600_000);
    assert_eq!(reply["permissions"]["highlights"], json!(["x11"]));
    assert_eq!(reply["warnings"], json!([]));

    // Asking by full ref gives the same plan.
    let mut flatpak = fake(plan_answers);
    let exact = plan(&mut flatpak, &plan_request(CALCULATOR, &["--remote", "flathub", "--user"]).unwrap()).unwrap();
    assert_eq!(exact, reply);
    // flathub is in both installations: the shell has to choose.
    let mut flatpak = fake(plan_answers);
    assert_eq!(plan(&mut flatpak, &plan_request("org.gnome.Calculator", &["--remote", "flathub"]).unwrap()).unwrap_err().code,
               "flatpak-source-ambiguous");
    assert_eq!(flatpak.calls, [USER_REMOTES, SYSTEM_REMOTES]);
}

#[test]
fn a_plan_warns_about_unsigned_remotes_and_checks_what_it_resolved() {
    let mut flatpak = fake(|line: &str| match line {
        SYSTEM_REMOTES => ok("local\tno-gpg-verify\thttp://repo.example.org/\n"),
        "remote-info --system local org.gnome.Calculator" => ok(INFO),
        "remote-info --system --show-metadata local app/org.gnome.Calculator/x86_64/stable" => ok(METADATA),
        "info --system --show-ref app/org.gnome.Calculator/x86_64/stable" => Ran::Timeout,
        // A system installation only counts its own runtimes.
        "info --system --show-ref runtime/org.gnome.Platform/x86_64/47" => ok(PLATFORM),
        other => panic!("unexpected flatpak {other}"),
    });
    let reply = plan(&mut flatpak, &plan_request("org.gnome.Calculator", &["--system"]).unwrap()).unwrap();
    assert_eq!(reply["warnings"], json!(["unsigned-remote", "insecure-transport"]));
    assert_eq!((&reply["installed"], &reply["runtime"]["installed"]), (&Value::Null, &json!(true)));
    assert_eq!(reply["size"]["installedBytes"], 6_400_000);
    assert_eq!(flatpak.calls.len(), 5);

    let mut flatpak = fake(|line: &str| match line {
        USER_REMOTES => ok("flathub\t\thttps://dl.flathub.org/repo/\n"),
        "remote-info --user flathub org.gnome.Other" => ok(INFO),
        "remote-info --user flathub org.gnome.Missing" => fail("error: Nothing matches org.gnome.Missing in remote flathub"),
        "remote-info --user flathub org.gnome.Offline" => fail("error: While fetching https://dl.flathub.org/repo/summary: Could not resolve hostname"),
        other => panic!("unexpected flatpak {other}"),
    });
    for (app, code) in [("org.gnome.Other", "flatpak-failed"), ("org.gnome.Missing", "flatpak-not-found"), ("org.gnome.Offline", "flatpak-network")] {
        assert_eq!(plan(&mut flatpak, &plan_request(app, &["--user"]).unwrap()).unwrap_err().code, code, "{app}");
    }
    let mut flatpak = fake(|_: &str| Ran::Missing);
    assert_eq!(plan(&mut flatpak, &plan_request("org.gnome.Calculator", &[]).unwrap()).unwrap_err().code, "flatpak-missing");
}

/// Remotes as in plan_answers; the calculator appears once installed.
fn installing(result: Ran) -> impl FnMut(&str) -> Ran {
    let (mut result, mut installed) = (Some(result), false);
    move |line: &str| match line {
        USER_REMOTES => ok("flathub\t\thttps://dl.flathub.org/repo/\n"),
        SYSTEM_REMOTES => ok("flathub\t\thttps://dl.flathub.org/repo/\nold\tdisabled\thttps://old.example.org/\n"),
        line if line.starts_with("! install ") => {
            let ran = result.take().expect("installed once");
            installed = matches!(ran, Ran::Exited { code: 0, .. });
            ran
        }
        line if line.starts_with("info --user --show-ref ") || line.starts_with("info --system --show-ref ") =>
            if installed { ok(CALCULATOR) } else { fail("error: org.gnome.Calculator/x86_64/stable not installed") },
        other => panic!("unexpected flatpak {other}"),
    }
}

#[test]
fn installing_runs_only_the_planned_ref_from_its_remote() {
    let mut flatpak = fake(installing(ok("")));
    let reply = install(&mut flatpak, &install_request(CALCULATOR, &["--remote", "flathub", "--user", "--confirm"]).unwrap()).unwrap();
    assert_eq!(flatpak.calls, [USER_REMOTES, "info --user --show-ref app/org.gnome.Calculator/x86_64/stable",
        "! install --user --noninteractive -y flathub app/org.gnome.Calculator/x86_64/stable",
        "info --user --show-ref app/org.gnome.Calculator/x86_64/stable"]);
    assert_eq!(reply, json!({"schemaVersion": 1, "ref": CALCULATOR, "remote": "flathub", "installation": "user", "installed": true}));

    // The system installation leaves authentication to polkit.
    let mut flatpak = fake(installing(ok("")));
    install(&mut flatpak, &install_request(CALCULATOR, &["--remote", "flathub", "--system", "--confirm"]).unwrap()).unwrap();
    assert_eq!(flatpak.calls[2], "! install --system -y flathub app/org.gnome.Calculator/x86_64/stable");

    for (words, code) in [(&["--remote", "nowhere", "--confirm"][..], "flatpak-no-remote"),
                          (&["--remote", "old", "--confirm"], "flatpak-remote-disabled"),
                          (&["--remote", "flathub", "--confirm"], "flatpak-source-ambiguous")] {
        let mut flatpak = fake(installing(ok("")));
        assert_eq!(install(&mut flatpak, &install_request(CALCULATOR, words).unwrap()).unwrap_err().code, code, "{words:?}");
        assert!(flatpak.calls.iter().all(|call| !call.starts_with('!')), "{words:?}");
    }
}

#[test]
fn install_failures_report_the_state_afterwards() {
    let request = install_request(CALCULATOR, &["--remote", "flathub", "--user", "--confirm"]).unwrap();
    for (ran, code) in [(fail("error: Flatpak system operation Deploy not allowed for user"), "flatpak-auth-denied"),
                        (fail("error: Failed to install org.gnome.Platform: No space left on device"), "flatpak-no-space"),
                        (fail("error: Nothing matches org.gnome.Calculator in remote flathub"), "flatpak-not-found"),
                        (fail("error: Couldn't connect to server"), "flatpak-network"),
                        (fail("error: unexpected"), "flatpak-failed"),
                        (Ran::Cancelled, "flatpak-cancelled"), (Ran::Timeout, "flatpak-timeout")] {
        let mut flatpak = fake(installing(ran));
        let refused = install(&mut flatpak, &request).unwrap_err();
        assert_eq!(refused.code, code);
        assert_eq!(refused.value.unwrap()["installed"], false, "{code}");
        assert_eq!(flatpak.calls.len(), 4, "{code}");
    }
    // Success that cannot be seen afterwards is not reported as installed.
    let mut seen = 0;
    let mut flatpak = fake(|line: &str| match line {
        USER_REMOTES => ok("flathub\t\thttps://dl.flathub.org/repo/\n"),
        "! install --user --noninteractive -y flathub app/org.gnome.Calculator/x86_64/stable" => ok(""),
        _ => { seen += 1; if seen == 1 { fail("error: not installed") } else { Ran::Timeout } }
    });
    let refused = install(&mut flatpak, &request).unwrap_err();
    assert_eq!((refused.code, &refused.value.unwrap()["installed"]), ("flatpak-unconfirmed", &Value::Null));
    // Already installed: nothing runs.
    let mut flatpak = fake(|line: &str| if line == USER_REMOTES { ok("flathub\t\thttps://dl.flathub.org/repo/\n") } else { ok(CALCULATOR) });
    assert_eq!(install(&mut flatpak, &request).unwrap_err().code, "flatpak-already-installed");
    assert_eq!(flatpak.calls.len(), 2);
}

const LIST: &str = "org.example.App\tapp/org.example.App/x86_64/stable\tuser\torg.gnome.Platform/x86_64/47\n\
org.example.App\torg.example.App/x86_64/beta\tuser\torg.gnome.Platform/x86_64/48\n\
org.example.Both\torg.example.Both/x86_64/stable\tuser\torg.gnome.Platform/x86_64/47\n\
org.example.Both\torg.example.Both/x86_64/stable\tsystem\torg.gnome.Platform/x86_64/47\n\
org.example.Extra\torg.example.Extra/x86_64/stable\tsystem (extra)\torg.gnome.Platform/x86_64/47\n\
org.example.Fake\torg.example.Other/x86_64/stable\tuser\torg.gnome.Platform/x86_64/47\n\
org.gnome.Calculator\torg.gnome.Calculator/x86_64/stable\tsystem\torg.gnome.Platform/x86_64/47\n";
const LIST_CALL: &str = "list --app --columns=application,ref,installation,runtime";

#[test]
fn installed_copies_are_read_from_the_list() {
    let rows = table(LIST, 4, "Application ID", MAX_APPS, listed);
    assert_eq!((rows.rows.len(), rows.skipped), (6, 1));
    assert_eq!(rows.rows[0], Listed { reference: parse_ref("app/org.example.App/x86_64/stable").unwrap(), place: Some(Place::User),
                                      runtime: parse_ref(PLATFORM) });
    assert_eq!(rows.rows[1].reference.text(), "app/org.example.App/x86_64/beta");
    assert_eq!((rows.rows[3].place, rows.rows[4].place), (Some(Place::System), None));
    assert!(listed(&["org.x.Y", "runtime/org.x.Y/x86_64/stable", "user", ""]).is_none());
    assert_eq!(listed(&["org.x.Y", "org.x.Y/x86_64/stable", "user", ""]).unwrap().runtime, None);
}

struct Folder(PathBuf);

impl Folder {
    fn new(name: &str) -> Self {
        let path = std::env::temp_dir().join(format!("marshmallow-flatpak-install-{}-{name}", std::process::id()));
        let _ = fs::remove_dir_all(&path);
        fs::create_dir_all(&path).unwrap();
        Folder(path)
    }
}

impl Drop for Folder {
    fn drop(&mut self) { let _ = fs::remove_dir_all(&self.0); }
}

#[test]
fn data_folders_are_measured_without_following_links() {
    let root = Folder::new("measure");
    let data = root.0.join("org.example.App");
    fs::create_dir_all(data.join("config/deep")).unwrap();
    fs::write(data.join("config/a"), [0_u8; 1000]).unwrap();
    fs::write(data.join("config/deep/b"), [0_u8; 24]).unwrap();
    fs::write(root.0.join("outside"), [0_u8; 5000]).unwrap();
    std::os::unix::fs::symlink(root.0.join("outside"), data.join("link")).unwrap();
    std::os::unix::fs::symlink(&root.0, data.join("loop")).unwrap();
    assert_eq!(folder_bytes(&data, 100), (1024, true));
    assert!(!folder_bytes(&data, 2).1);
    let (report, left) = data_report(Some(&data));
    assert_eq!((report["exists"].clone(), report["bytes"].clone(), left), (json!(true), json!(1024), Some(true)));
    assert_eq!(report["path"], &*data.to_string_lossy());
    let (report, left) = data_report(Some(&root.0.join("gone")));
    assert_eq!((report["exists"].clone(), report["bytes"].clone(), left), (json!(false), json!(0), Some(false)));
    let (report, left) = data_report(Some(&data.join("link")));
    assert_eq!((report["bytes"].clone(), left), (Value::Null, Some(true)));
    assert_eq!(data_report(None).1, None);
}

/// LIST until an uninstall succeeds, then without the copies it removed.
fn removing(result: Ran, delete: Option<PathBuf>) -> impl FnMut(&str) -> Ran {
    let (mut result, mut removed, mut place) = (Some(result), Vec::<String>::new(), "");
    move |line: &str| {
        if let Some(rest) = line.strip_prefix("! uninstall ") {
            let ran = result.take().expect("uninstalled once");
            if matches!(ran, Ran::Exited { code: 0, .. }) {
                place = if rest.starts_with("--system") { "\tsystem\t" } else { "\tuser\t" };
                removed = rest.split(' ').filter_map(|word| word.strip_prefix("app/")).map(str::to_string).collect();
                if let Some(folder) = delete.as_ref().filter(|_| rest.contains("--delete-data")) { let _ = fs::remove_dir_all(folder); }
            }
            return ran;
        }
        assert_eq!(line, LIST_CALL);
        ok(&LIST.lines().filter(|row| !(row.contains(place) && removed.iter().any(|reference| row.contains(reference.as_str()))))
            .map(|row| format!("{row}\n")).collect::<String>())
    }
}

#[test]
fn removing_keeps_data_and_runtimes_unless_asked() {
    let root = Folder::new("keep");
    fs::create_dir_all(root.0.join("org.example.App/data")).unwrap();
    fs::write(root.0.join("org.example.App/data/save"), [1_u8; 10]).unwrap();
    let mut flatpak = fake(removing(ok(""), None));
    let reply = remove(&mut flatpak, &remove_request("org.example.App", &["--confirm"]).unwrap(), Some(&root.0)).unwrap();
    assert_eq!(flatpak.calls, [LIST_CALL,
        "! uninstall --user --noninteractive -y app/org.example.App/x86_64/stable app/org.example.App/x86_64/beta", LIST_CALL]);
    assert_eq!((&reply["removed"], &reply["deleteData"], &reply["installation"], &reply["otherCopies"]),
               (&json!(true), &json!(false), &json!("user"), &json!(0)));
    assert_eq!(reply["runtimesKept"], json!([PLATFORM, "runtime/org.gnome.Platform/x86_64/48"]));
    assert_eq!((&reply["data"]["exists"], &reply["data"]["bytes"]), (&json!(true), &json!(10)));
    assert!(root.0.join("org.example.App/data/save").exists());

    let folder = root.0.join("org.example.App");
    let mut flatpak = fake(removing(ok(""), Some(folder.clone())));
    let reply = remove(&mut flatpak, &remove_request("org.example.App", &["--delete-data", "--confirm"]).unwrap(), Some(&root.0)).unwrap();
    assert_eq!(flatpak.calls[1],
               "! uninstall --user --noninteractive -y --delete-data app/org.example.App/x86_64/stable app/org.example.App/x86_64/beta");
    assert_eq!((&reply["data"]["exists"], &reply["deleteData"]), (&json!(false), &json!(true)));
    assert!(!folder.exists());
}

#[test]
fn removing_chooses_one_installation_and_confirms_it() {
    let root = Folder::new("choose");
    let both = |words: &[&str]| {
        let mut flatpak = fake(removing(ok(""), None));
        let result = remove(&mut flatpak, &remove_request("org.example.Both", words).unwrap(), Some(&root.0));
        (result, flatpak.calls)
    };
    assert_eq!(both(&["--confirm"]).0.unwrap_err().code, "flatpak-installation-required");
    // The user copy still uses the data folder.
    let (result, calls) = both(&["--system", "--delete-data", "--confirm"]);
    assert_eq!((result.unwrap_err().code, calls.len()), ("flatpak-data-in-use", 1));
    let (result, calls) = both(&["--system", "--confirm"]);
    assert_eq!(calls[1], "! uninstall --system -y app/org.example.Both/x86_64/stable");
    assert_eq!(result.unwrap()["otherCopies"], 1);

    for (app, words) in [("org.example.App", &["--system", "--confirm"][..]), ("org.example.Extra", &["--confirm"]),
                         ("org.example.Fake", &["--confirm"]), ("org.example.None", &["--confirm"])] {
        let mut flatpak = fake(removing(ok(""), None));
        assert_eq!(remove(&mut flatpak, &remove_request(app, words).unwrap(), Some(&root.0)).unwrap_err().code, "flatpak-not-installed", "{app}");
        assert_eq!(flatpak.calls, [LIST_CALL], "{app}");
    }

    let mut flatpak = fake(removing(fail("error: Flatpak system operation Uninstall not allowed for user"), None));
    let refused = remove(&mut flatpak, &remove_request("org.gnome.Calculator", &["--confirm"]).unwrap(), Some(&root.0)).unwrap_err();
    assert_eq!(flatpak.calls[1], "! uninstall --system -y app/org.gnome.Calculator/x86_64/stable");
    assert_eq!((refused.code, &refused.value.as_ref().unwrap()["removed"]), ("flatpak-auth-denied", &json!(false)));
    assert_eq!(refused.value.unwrap()["data"]["exists"], false);

    // flatpak said yes, but the data it was asked to delete is still there.
    let folder = root.0.join("org.example.App");
    fs::create_dir_all(&folder).unwrap();
    let mut flatpak = fake(removing(ok(""), None));
    let refused = remove(&mut flatpak, &remove_request("org.example.App", &["--delete-data", "--confirm"]).unwrap(), Some(&root.0)).unwrap_err();
    assert_eq!((refused.code, &refused.value.unwrap()["removed"]), ("flatpak-unconfirmed", &json!(true)));
    let mut flatpak = fake(removing(Ran::Cancelled, None));
    let refused = remove(&mut flatpak, &remove_request("org.example.App", &["--confirm"]).unwrap(), Some(&root.0)).unwrap_err();
    assert_eq!((refused.code, &refused.value.unwrap()["removed"]), ("flatpak-cancelled", &json!(false)));
}
