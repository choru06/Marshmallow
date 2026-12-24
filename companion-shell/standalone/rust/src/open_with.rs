// SPDX-License-Identifier: MIT
//! Open one document once, never changing its default and never trying a
//! second app. Files separately consumes the UI request and its tab snapshot.
use super::{bus_name, label, launch_request, valid_id, words, App, Catalog};
use super::super::{favorite_folders::document_header, file_preview::{document, open_checked},
    file_search::{extension, unsafe_char}, shell_helpers::{refusal, run_tool_in, which, Refusal, Reply},
    snap_zones::{stamp, Stamp}};
use crate::output_control::sha256_hex;
use caseless::default_case_fold_str;
use serde_json::{json, Value};
use std::{fs, path::{Path, PathBuf}, process::{Command, Stdio}, time::Duration};

const MAX_CHOICES: usize = 128;
const INVALID: Refusal = refusal("invalid", "파일과 앱을 다시 선택하세요.");
const CHANGED: Refusal = refusal("changed", "파일이나 선택한 앱이 바뀌었습니다. 다시 선택하세요.");
const UNAVAILABLE: Refusal = refusal("unavailable", "파일 형식을 확인할 수 없습니다.");
const FAILED: Refusal = refusal("failed", "선택한 앱의 열기 요청을 확인하지 못했습니다.");

struct Source<'a> {
    path: &'a Path,
    revision: Stamp,
    mime: String,
}

fn check(path: &Path) -> Option<Stamp> {
    let info = fs::symlink_metadata(path).ok()?;
    if !document(&info) || fs::canonicalize(path).ok()?.as_os_str() != path.as_os_str() { return None; }
    let before = stamp(&info);
    let stream = open_checked(path, &before).ok()??;
    let suffix = extension(path.file_name()?.to_str()?).to_ascii_lowercase();
    if !document_header(&stream, &suffix, info.len()) { return None; }
    (stamp(&stream.metadata().ok()?) == before).then_some(before)
}

fn source(value: &str) -> Reply<Source<'_>> {
    let path = Path::new(value);
    if !path.is_absolute() || value.len() > 4096 || value.chars().any(unsafe_char) { return Err(INVALID); }
    let revision = check(path).ok_or(INVALID)?;
    // Use the installed shared MIME database after bounded content checks.
    // No association query, last-used update, shell, or open request here.
    let mut probe = Command::new(which("gio").ok_or(UNAVAILABLE)?);
    probe.env("GIO_USE_VFS", "local").args(["info", "-n", "-a", "standard::fast-content-type"])
        .arg(path).stdin(Stdio::null());
    let Some((0, output)) = run_tool_in(probe, Duration::from_secs(3), 1 << 16, "C.UTF-8") else { return Err(UNAVAILABLE) };
    let text = std::str::from_utf8(&output).map_err(|_| UNAVAILABLE)?;
    let mime = text.lines().find_map(|line| line.trim_start().strip_prefix("standard::fast-content-type: "))
        .filter(|mime| mime.contains('/') && *mime != "application/octet-stream").ok_or(UNAVAILABLE)?;
    Ok(Source { path, revision, mime: mime.to_ascii_lowercase() })
}

/// Look for exactly one file/URL field as its own argument; GLib, not this
/// check, does expansion. An escaped percent, embedded field or duplicate
/// must not turn into a request that silently drops or duplicates the file.
fn accepts_document(exec: &str) -> bool {
    let Some(args) = words(exec) else { return false };
    let mut found = false;
    for (i, word) in args.iter().enumerate() {
        match word.as_str() {
            "%f" | "%F" | "%u" | "%U" if i != 0 && !found => found = true,
            "%i" | "%c" | "%k" => (),
            _ if word.replace("%%", "").contains('%') => return false,
            _ => (),
        }
    }
    found
}

struct Choice {
    id: String,
    name: String,
    token: String,
    launcher: PathBuf,
    target: PathBuf,
    entry: PathBuf,
    revision: Stamp,
}

fn choice(src: &Source<'_>, id: &str, app: App) -> Option<Choice> {
    if !valid_id(id) || id.len() > 255 || app.hidden || !app.shown || app.ambiguous || app.terminal
        || !app.types.contains(&src.mime) { return None; }
    let (launcher, target) = if app.dbus {
        // gapplication launch NAME PATH sends Open with one URI and waits
        // for the reply. A rejected bus request never falls back to Exec.
        (which("gapplication")?, PathBuf::from(bus_name(&app)?))
    } else {
        if !accepts_document(&app.exec) { return None; }
        (which("gio")?, app.path.clone())
    };
    let mut name = label(&app, id);
    if name.len() > 512 { name = id.into(); }
    // This is an optimistic change detector, not an authorization token.
    // It binds the source, resolved desktop entry (including its XDG root),
    // and route from the listing, not merely a possibly duplicated label.
    let identity = (src.path, src.revision, &src.mime, id, &name, &app.path, app.revision, &launcher, &target);
    let token = sha256_hex(format!("{identity:?}").as_bytes())[..16].to_owned();
    Some(Choice { id: id.into(), name, token, launcher, target, entry: app.path, revision: app.revision })
}

fn list(src: &Source<'_>, catalog: &Catalog) -> Value {
    let mut rows: Vec<_> = catalog.apps().into_iter().filter_map(|(id, app)| choice(src, &id, app)).collect();
    rows.sort_by_cached_key(|row| (default_case_fold_str(&row.name), row.id.clone()));
    let apps: Vec<_> = rows.into_iter().take(MAX_CHOICES)
        .map(|row| json!({"id": row.id, "name": row.name, "token": row.token})).collect();
    json!({"apps": apps})
}

fn request(src: &Source<'_>, catalog: &Catalog, id: &str, token: &str) -> Reply<Value> {
    let row = catalog.find(id).and_then(|app| choice(src, id, app)).ok_or(CHANGED)?;
    if row.token != token || !fs::metadata(&row.entry).is_ok_and(|info| stamp(&info) == row.revision)
        || !fs::symlink_metadata(src.path).is_ok_and(|info| stamp(&info) == src.revision) { return Err(CHANGED); }
    let mut cmd = Command::new(row.launcher);
    cmd.arg("launch").arg(row.target).arg(src.path);
    if !launch_request(&mut cmd, Duration::from_secs(5)) { return Err(FAILED); }
    Ok(json!({"code": "requested"}))
}

pub(super) fn dispatch(args: &[&str]) -> Reply<Value> {
    match *args {
        ["open-with-list", path] => Ok(list(&source(path)?, &Catalog::current())),
        ["open-with", path, id, token, "--confirm"] if valid_id(id) && token.len() == 16
            && token.bytes().all(|b| b.is_ascii_hexdigit()) => {
                let src = source(path).map_err(|err| if err.code == "invalid" { CHANGED } else { err })?;
                request(&src, &Catalog::current(), id, token)
            }
        _ => Err(INVALID),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::services::desktop_apps::Place;
    use std::{env, os::unix::fs::{symlink, PermissionsExt}};

    struct Profile(PathBuf);
    impl Drop for Profile {
        fn drop(&mut self) { let _ = fs::remove_dir_all(&self.0); }
    }
    impl Profile {
        fn new(case: &str) -> Self {
            let root = env::temp_dir().canonicalize().unwrap().join(format!("mm-other-{case}-{}", std::process::id()));
            fs::create_dir(&root).unwrap();
            fs::create_dir(root.join("applications")).unwrap();
            Self(root)
        }
        fn entry(&self, id: &str, extra: &str) {
            let file = self.0.join("applications").join(id);
            fs::create_dir_all(file.parent().unwrap()).unwrap();
            fs::write(file, format!("[Desktop Entry]\nType=Application\nName=같은 이름\nMimeType=image/gif;\n{extra}\n")).unwrap();
        }
        fn catalog(&self) -> Catalog {
            Catalog::new([self.0.clone()], Place::new("ko_KR", "Marshmallow"))
        }
    }

    #[test]
    fn exactly_one_explicit_file_field() {
        for field in ["%F", "%f", "%u", "%U"] {
            assert!(accepts_document(&format!(r#""/bin/a b" %i %c %k --percentage=75%% {field}"#)));
        }
        for command in ["app", "app %F %f", "app %%F", "app %x %u", "app prefix%f", "app # %u", "app %f %U"] {
            assert!(!accepts_document(command));
        }
    }

    #[test]
    fn only_supported_non_executable_documents_and_complete_blender_headers() {
        let profile = Profile::new("documents");
        let path = profile.0.join("사진 한 장 #1.GIF");
        fs::write(&path, b"GIF89a").unwrap();
        assert!(check(&path).is_some());
        let link = profile.0.join("link.gif");
        symlink(&path, &link).unwrap();
        assert!(check(&link).is_none());
        fs::set_permissions(&path, fs::Permissions::from_mode(0o755)).unwrap();
        assert!(check(&path).is_none());
        let blend = profile.0.join("file.blend");
        fs::write(&blend, b"BLENDER").unwrap();
        assert!(check(&blend).is_none());
        fs::write(&blend, b"BLENDER-v300").unwrap();
        assert!(check(&blend).is_some());
        fs::write(&blend, b"BLENDER17-01v0500").unwrap();
        assert!(check(&blend).is_some());
        fs::write(&blend, b"GIF89a").unwrap();
        assert!(check(&blend).is_none());
    }

    #[test]
    fn duplicate_labels_do_not_collapse_and_changed_identity_never_dispatches() {
        let profile = Profile::new("identity");
        let file = profile.0.join("선택.gif");
        fs::write(&file, b"GIF89a").unwrap();
        let src = Source { path: &file, revision: check(&file).unwrap(), mime: "image/gif".into() };
        let first = "org.example.A.desktop";
        let second = "org.example.B.desktop";
        for id in [first, second] { profile.entry(id, "Exec=/bin/true %f"); }
        for (id, extra) in [("hidden", "Hidden=true"), ("excluded", "OnlyShowIn=Other;"),
                ("terminal", "Terminal=true"), ("wrong", "MimeType=application/pdf;"), ("private", "NoDisplay=true"),
                ("missing", "TryExec=/no/such/fixture"), ("bad", "Exec=/bin/true")] {
            profile.entry(&format!("{id}.desktop"), &format!("Exec=/bin/true %F\n{extra}"));
        }
        profile.entry("a-b.desktop", "Exec=/bin/true %f");
        profile.entry("a/b.desktop", "Exec=/bin/true %f");
        let catalog = profile.catalog();
        let rows = list(&src, &catalog);
        let apps = rows["apps"].as_array().unwrap();
        assert_eq!(apps.len(), 2);
        assert_eq!(apps[0]["id"], first);
        assert_eq!(apps[1]["id"], second);
        assert_eq!(apps[0]["name"], apps[1]["name"]);
        let token = apps[0]["token"].as_str().unwrap();
        assert_ne!(apps[1]["token"], token);
        assert_eq!(request(&src, &catalog, second, token).unwrap_err().code, "changed");
        profile.entry(first, "Exec=/bin/true --new %f");
        assert_eq!(request(&src, &catalog, first, token).unwrap_err().code, "changed");
        fs::write(&file, b"GIF87a!").unwrap();
        assert_eq!(request(&src, &catalog, second, apps[1]["token"].as_str().unwrap()).unwrap_err().code, "changed");
    }

    #[test]
    fn no_implicit_confirmation_or_free_form_argument() {
        for args in [vec!["open-with", "doc", "id.desktop", "0000000000000000"],
                     vec!["open-with", "doc", "../entry.desktop", "0000000000000000", "--confirm"],
                     vec!["open-with-list", "relative.gif"], vec!["open-with-list", "/a.png", "b"]] {
            assert_eq!(dispatch(&args).unwrap_err().code, "invalid");
        }
    }
}
