// SPDX-License-Identifier: MIT
//! Drive Settings' actual grouped CLI in an isolated profile. The only program
//! on PATH is a read-only stand-in for GIO (no host apps or settings).
#[path = "../src/test_support.rs"]
mod support;

use serde_json::{json, Value};
use std::{env, fs, os::unix::fs::DirBuilderExt, path::PathBuf, process::Command};

const GIO: &str = r#"#!/bin/sh
[ "$#" = 2 ] && [ "$1" = mime ] || exit 1
file="$XDG_CONFIG_HOME/mimeapps.list"
current=''
while IFS='=' read -r key value; do
    if [ "$key" = "$2" ]; then current=${value%%;*}; fi
done < "$file"
case "$MODE:$2:$current" in
    race:image/png:*) printf '# another edit\n' >> "$file" ;;
    refuse:image/png:b.desktop) current=a.desktop ;;
    error:image/png:b.desktop) exit 1 ;;
    unknown:image/png:*) exit 0 ;;
    implicit:x-scheme-handler/https:*) current=b.desktop ;;
esac
if [ -z "$current" ]; then printf 'No default applications for ?%s?\n' "$2"; exit 0; fi
printf 'Default application for ?%s?: %s\nRecommended applications:\n\ta.desktop\n\tb.desktop\n\thalf.desktop\n\tvendor-dup.desktop\n' "$2" "$current"
"#;

const USER: &str = "# mine\n[Default Applications]\nimage/jpeg=a.desktop;\nimage/png=a.desktop;\n\
    x-scheme-handler/http=a.desktop;\nx-scheme-handler/https=b.desktop;\ntext/plain=notes.desktop;\n";
const SAVE: [&str; 6] = ["set-default-app", "image", "b.desktop", "--confirm", "a.desktop", "a.desktop"];

struct Profile(PathBuf);

impl Drop for Profile {
    fn drop(&mut self) { let _ = fs::remove_dir_all(&self.0); }
}

impl Profile {
    fn new(name: &str) -> Self {
        let root = env::temp_dir().canonicalize().unwrap().join(format!("mm-group-{name}-{}", std::process::id()));
        fs::DirBuilder::new().mode(0o700).create(&root).unwrap();
        let apps = root.join("applications");
        fs::create_dir_all(apps.join("vendor")).unwrap();
        for id in ["a", "b", "half", "vendor-dup", "vendor/dup"] {
            let types = if id == "half" { "image/jpeg;x-scheme-handler/http;" }
                else { "image/jpeg;image/png;x-scheme-handler/http;x-scheme-handler/https;" };
            fs::write(apps.join(format!("{id}.desktop")),
                format!("[Desktop Entry]\nType=Application\nName={id}\nExec=/bin/true %U\nMimeType={types}\n")).unwrap();
        }
        fs::write(root.join("mimeapps.list"), USER).unwrap();
        support::write_script(&root.join("gio"), GIO);
        Self(root)
    }

    fn list(&self) -> String { fs::read_to_string(self.0.join("mimeapps.list")).unwrap() }

    fn request(&self, mode: &str, args: &[&str]) -> Value {
        let mut cmd = Command::new(env!("CARGO_BIN_EXE_marshmallow-daemon"));
        cmd.env_clear().env("MODE", mode).env("XDG_CURRENT_DESKTOP", "Marshmallow");
        for name in ["PATH", "HOME", "XDG_CONFIG_HOME", "XDG_RUNTIME_DIR", "XDG_DATA_HOME"] {
            cmd.env(name, &self.0);
        }
        for name in ["XDG_CONFIG_DIRS", "XDG_DATA_DIRS"] { cmd.env(name, self.0.join("empty")); }
        let result = cmd.arg("--helper").args(args).output().unwrap();
        assert_ne!(result.status.code(), Some(2), "unhandled request: {args:?}");
        let reply: Value = serde_json::from_slice(&result.stdout).unwrap();
        assert_eq!(reply["ok"], result.status.success(), "{reply}");
        reply
    }
}

#[test]
fn only_common_unambiguous_apps_are_listed_and_mixed_web_can_keep_its_first_app() {
    let p = Profile::new("web");
    let web = p.request("", &["default-apps", "web"]);
    let row = &web["value"];
    assert_eq!(row["types"], json!(["x-scheme-handler/http", "x-scheme-handler/https"]));
    assert_eq!(row["apps"], json!([{"id":"a.desktop","label":"a"},{"id":"b.desktop","label":"b"}]));
    assert_eq!(row["mismatch"], true);
    assert_eq!(row["current"], row["byType"][0]["current"]);
    assert_eq!(row["byType"][1]["current"]["id"], "b.desktop");
    let saved = p.request("", &["set-default-app", "web", "a.desktop", "--confirm", "a.desktop", "b.desktop"]);
    assert_eq!(saved["value"]["mismatch"], false);
    for i in 0..2 {
        assert_eq!(saved["value"]["byType"][i]["current"]["source"], "default");
        assert_eq!(saved["value"]["byType"][i]["current"]["id"], "a.desktop");
    }
    assert_eq!(p.list(), USER.replace("https=b.", "https=a."));
}

#[test]
fn implicit_gio_default_is_not_the_alphabetical_fallback_or_an_explicit_association() {
    let p = Profile::new("fallback");
    fs::write(p.0.join("mimeapps.list"), USER.replace("x-scheme-handler/https=b.desktop;\n", "")).unwrap();
    let web = p.request("implicit", &["default-apps", "web"]);
    let single = p.request("implicit", &["default-app", "x-scheme-handler/https"]);
    let current = &web["value"]["byType"][1]["current"];
    assert_eq!(current["id"], "b.desktop");
    assert_eq!(current["id"], single["value"]["current"]["id"]);
    assert_eq!(current["source"], "fallback");
    assert_eq!(web["value"]["mismatch"], true);
}

#[test]
fn stale_or_invalid_pair_cannot_write_either_type() {
    let p = Profile::new("stale");
    for (at, id, code) in [(4, "", "association-changed"), (5, "b.desktop", "association-changed"),
                         (5, "../x.desktop", "association-id"), (2, "half.desktop", "association-id"),
                         (2, "vendor-dup.desktop", "association-id")] {
        let mut args = SAVE;
        args[at] = id;
        assert_eq!(p.request("", &args)["error"], code);
        assert_eq!(p.list(), USER);
    }
    fs::write(p.0.join("marshmallow-mimeapps.list"), "[Default Applications]\nimage/png=a.desktop;\n").unwrap();
    assert_eq!(p.request("", &SAVE)["error"], "association-shadowed");
    assert_eq!(p.list(), USER);
}

#[test]
fn changed_file_and_unreadable_snapshot_do_not_get_overwritten() {
    let p = Profile::new("race");
    assert_eq!(p.request("unknown", &SAVE)["error"], "association-unavailable");
    assert_eq!(p.list(), USER);
    assert_eq!(p.request("race", &SAVE)["error"], "association-changed");
    assert_eq!(p.list(), format!("{USER}# another edit\n"));
}

#[test]
fn no_success_after_a_partial_or_unavailable_effective_readback() {
    for mode in ["refuse", "error"] {
        let p = Profile::new(mode);
        assert_eq!(p.request(mode, &SAVE)["error"], "association-unconfirmed");
        assert_eq!(p.list(), USER.replace("image/jpeg=a.", "image/jpeg=b.").replace("image/png=a.", "image/png=b."));
    }
}
