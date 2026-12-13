// SPDX-License-Identifier: MIT
use super::*;
use std::{env, io::Write, os::unix::fs::{symlink, PermissionsExt}};

struct Home(String);
impl Drop for Home {
    fn drop(&mut self) { let _ = fs::remove_dir_all(&self.0); }
}
impl Home {
    fn new(name: &str) -> Self {
        let path = env::temp_dir().join(format!("mm-folders-{name}-{}", std::process::id()));
        let _ = fs::remove_dir_all(&path);
        fs::create_dir_all(path.join("inner/deep")).unwrap();
        Self(path.canonicalize().unwrap().into_os_string().into_string().unwrap())
    }
    fn at(&self, name: &str) -> String { format!("{}/{name}", self.0) }
    fn file(&self, name: &str, data: &[u8]) -> String {
        fs::write(self.at(name), data).unwrap();
        self.at(name)
    }
    fn token(&self, name: &str) -> Option<String> {
        let rows = search_all(&[&self.0], name, true).unwrap()["rows"].clone();
        rows.as_array().unwrap().iter().find(|row| row["path"] == self.at(name))?["openToken"].as_str().map(str::to_owned)
    }
}
fn ask(args: &[&str]) -> Reply<Value> { dispatch(args).unwrap() }
fn paths(value: &Value) -> Vec<&str> { value["rows"].as_array().unwrap().iter().map(|row| row["path"].as_str().unwrap()).collect() }

#[test]
fn only_exact_readable_folders_are_registered() {
    let home = Home::new("validate");
    symlink(home.at("inner"), home.at("link")).unwrap();
    assert_eq!(ask(&["validate", &home.at("link/")]).unwrap()["path"], home.at("inner"));
    assert_eq!(ask(&["resolve", &home.at("link")]).unwrap_err().message, MOVED.message);
    assert!(ask(&["resolve", &home.at("inner")]).is_ok());
    for bad in ["", "a", "//a", "/a//b", "/a/../b", "/a\u{202e}b", "/missing-mm"] { assert!(ask(&["validate", bad]).is_err(), "{bad}"); }
    for bad in [&["validate"][..], &["search-all", "a"], &["open"], &[]] { assert!(dispatch(bad).is_none(), "{bad:?}"); }
}

#[test]
fn a_search_stays_inside_and_credits_the_narrowest_folder() {
    let home = Home::new("search");
    let outside = Home::new("outside");
    outside.file("note.txt", b"x");
    for name in ["note.txt", ".note.txt", "inner/note.md", "inner/deep/other.txt"] { home.file(name, b"x"); }
    symlink(&outside.0, home.at("inner/note-link")).unwrap();
    let found = ask(&["search", &home.0, "note"]).unwrap();
    assert_eq!((paths(&found), &found["limited"], &found["skipped"]), (vec![home.at("inner/note.md").as_str(), &home.at("note.txt")], &json!(false), &json!(0)));
    assert_eq!(paths(&ask(&["search", &home.0, "ext:md"]).unwrap()), [home.at("inner/note.md")]);
    let inner = home.at("inner");
    let all = ask(&["search-all", "note", &home.0, &inner]).unwrap();
    let roots: Vec<_> = all["rows"].as_array().unwrap().iter().map(|row| row["root"].as_str().unwrap()).collect();
    assert_eq!((roots, &all["failedRoots"]), (vec![inner.as_str(), &home.0], &json!(0)));
    assert!(all["rows"][0]["openToken"].is_null());
    let partial = ask(&["search-all", "note", &home.0, "/missing-mm"]).unwrap();
    assert_eq!((&partial["failedRoots"], &partial["limited"]), (&json!(1), &json!(true)));
    for bad in ["", "ext:", "ext:a ext:b", "a\u{200b}"] { assert!(ask(&["search", &home.0, bad]).is_err(), "{bad}"); }
    assert!(ask(&["search-all", "a", &home.0, &home.0]).is_err());
    for (path, kind, valid) in [("inner/note.md", "file", true), ("inner", "folder", true), ("inner", "file", false), ("inner/note-link/note.txt", "file", false),
                                (".note.txt", "file", false), ("missing", "file", false), ("inner/../note.txt", "file", false)] {
        assert_eq!(ask(&["resolve-result", &home.0, &home.at(path), kind]).is_ok(), valid, "{path}");
    }
    assert!(ask(&["resolve-result", &home.0, &outside.at("note.txt"), "file"]).is_err());
}

#[test]
fn only_unchanged_genuine_documents_are_opened() {
    let home = Home::new("open");
    let mut gzip = flate2::write::GzEncoder::new(Vec::new(), flate2::Compression::fast());
    gzip.write_all(b"BLENDER-v300....").unwrap();
    let gzip = gzip.finish().unwrap();
    // `printf BLENDER-v300 | zstd`
    let zstd = [&[0x28, 0xb5, 0x2f, 0xfd, 0x20, 12, 97, 0, 0][..], b"BLENDER-v300"].concat();
    for (name, data, valid) in [("a.txt", &b"plain"[..], true), ("b.txt", b"#!/bin/sh", false), ("c.pdf", b"%PDF-1", true), ("d.pdf", b"text", false),
                                ("e.webp", b"RIFF0000WEBP", true), ("f.mp4", b"0000ftyp", true), ("g.txt", b"\xff\xfe", false), ("h.blend", &gzip, true),
                                ("i.blend", &zstd, true), ("j.blend", b"\x1f\x8bnope", false), ("k.docx", b"PK\x03\x04", true), ("l.mp4", b"0", false)] {
        let path = home.file(name, data);
        let token = home.token(name).unwrap_or_else(|| panic!("{name}"));
        assert_eq!(ask(&["open-result", &home.0, &path, &token]).is_ok(), valid, "{name}");
    }
    assert!(home.token(home.file("run.sh", b"x").rsplit_once("/").unwrap().1).is_none());
    let path = home.at("a.txt");
    let token = home.token("a.txt").unwrap();
    assert!(ask(&["preview-result", &home.0, &path, &token]).is_ok());
    home.file("a.txt", b"changed contents");
    assert!(ask(&["open-result", &home.0, &path, &token]).is_err());
    assert!(ask(&["preview-result", &home.0, &path, &token]).is_err());
    assert_eq!(ask(&["preview-result", &home.0, &path]).unwrap()["text"], "changed contents");
    fs::set_permissions(&path, fs::Permissions::from_mode(0o755)).unwrap();
    assert!(home.token("a.txt").is_none() && ask(&["preview-result", &home.0, &path]).is_err());
}

fn row<'a>(value: &'a Value, path: &str) -> &'a Value {
    value["rows"].as_array().unwrap().iter().find(|row| row["path"] == path).unwrap_or_else(|| panic!("{path} {value}"))
}

#[test]
fn a_search_reports_its_scope_what_it_skipped_and_why_it_is_cut() {
    let home = Home::new("report");
    fs::create_dir_all(home.at(".secret/inside")).unwrap();
    home.file(".secret/inside/note.txt", b"x");
    let deep: String = (1..=DEPTH + 1).map(|level| format!("/d{level}")).collect();
    fs::create_dir_all(home.at(&format!("inner{deep}"))).unwrap();
    fs::create_dir(home.at("locked")).unwrap();
    fs::set_permissions(home.at("locked"), fs::Permissions::from_mode(0o000)).unwrap();
    // Root reads any folder: then nothing is skipped for permission.
    let denied = u64::from(fs::read_dir(home.at("locked")).is_err());
    home.file("note.txt", b"four");
    let found = ask(&["search", &home.0, "note"]).unwrap();
    fs::set_permissions(home.at("locked"), fs::Permissions::from_mode(0o755)).unwrap();
    assert_eq!(paths(&found), [home.at("note.txt")]);
    assert_eq!(found["scopes"], json!([{"path": home.0, "state": "searched"}]));
    assert_eq!(found["skippedFolders"], json!({"permission": denied, "unreadable": 0, "hidden": 1, "depth": 1, "otherFileSystem": 0, "notScanned": 0}));
    assert_eq!((&found["truncated"], &found["truncatedBy"], &found["limited"]), (&json!(false), &json!([]), &json!(true)));
    let file = row(&found, &home.at("note.txt"));
    assert_eq!((&file["kind"], &file["size"]), (&json!("file"), &json!(4)));
    assert!(file["modified"].is_i64() && Seen::parse(file["check"].as_str().unwrap()).is_some());
    let folder = &ask(&["search", &home.0, "inner"]).unwrap()["rows"][0];
    assert_eq!((&folder["kind"], folder.get("size")), (&json!("folder"), None));

    for at in 0..=RESULTS { home.file(&format!("many-{at}.md"), b"x"); }
    let many = ask(&["search-all", "many", &home.0]).unwrap();
    assert_eq!((many["rows"].as_array().unwrap().len(), &many["truncated"], &many["truncatedBy"]), (RESULTS, &json!(true), &json!(["results"])));
    assert_eq!(many["scopes"], json!([{"path": home.0, "state": "searched"}]));
    let partial = ask(&["search-all", "many", &home.0, "/missing-mm"]).unwrap();
    assert_eq!(partial["scopes"][1], json!({"path": "/missing-mm", "state": "failed"}));
    assert_eq!(truncation(false, true, true), ["entries", "time"]);
}

#[test]
fn only_chosen_folders_inside_home_are_searched() {
    let home = Home::new("chosen");
    let outside = Home::new("chosen-out");
    outside.file("note.txt", b"x");
    for name in ["note.txt", "inner/note.txt", "inner/deep/note.md"] { home.file(name, b"x"); }
    symlink(&outside.0, home.at("away")).unwrap();
    symlink(home.at("inner"), home.at("near")).unwrap();
    let search = |args: &[&str]| search_in(Some(PathBuf::from(&home.0)), "note", args);
    let inner = home.at("inner");
    let found = search(&["--in", &inner]).unwrap();
    assert_eq!(paths(&found), [home.at("inner/deep/note.md"), home.at("inner/note.txt")]);
    assert_eq!(found["scopes"], json!([{"path": inner, "state": "searched", "requested": [inner]}]));
    assert_eq!(row(&found, &home.at("inner/note.txt"))["root"], json!(inner));
    assert!(row(&found, &home.at("inner/note.txt"))["openToken"].is_string());
    // A link to a folder inside home is searched as that folder, once.
    let near = home.at("near");
    let both = search(&["--in", &near, "--in", &inner]).unwrap();
    assert_eq!(both["scopes"], json!([{"path": inner, "state": "searched", "requested": [near, inner]}]));
    assert_eq!(paths(&both).len(), 2);
    let away = home.at("away");
    let refused = search(&["--in", &inner, "--in", &away]).unwrap_err();
    assert_eq!((refused.code, refused.message, refused.value), ("search-scope", OUTSIDE_HOME.message, Some(json!({"folder": away}))));
    assert_eq!(search_in(Some(PathBuf::from(&inner)), "note", &["--in", &home.0]).unwrap_err().code, "search-scope");
    assert_eq!(search(&["--in", "/missing-mm"]).unwrap_err().value, Some(json!({"folder": "/missing-mm"})));
    let many: Vec<String> = (0..=ROOTS).map(|_| inner.clone()).collect();
    let many: Vec<&str> = many.iter().flat_map(|folder| ["--in", folder.as_str()]).collect();
    for bad in [&[][..], &["--in"], &["--from", &inner], &many] { assert!(search(bad).is_err(), "{bad:?}"); }
    assert!(search_in(None, "note", &["--in", &inner]).is_err());
    assert!(search(&["--in", &inner][..]).is_ok() && search_in(Some(PathBuf::from(&home.0)), "", &["--in", &inner]).is_err());
    assert!(dispatch(&["search-in", "note", "--in", &inner]).is_some());
}

#[test]
fn shown_results_are_checked_again() {
    let home = Home::new("recheck");
    fs::create_dir_all(home.at("kept")).unwrap();
    for name in ["a.txt", "b.txt", "c.txt", "e.txt", "f.txt", "g.txt", "inner/d.txt", "kept/x.log"] { home.file(name, b"same"); }
    let shown = ask(&["search", &home.0, "ext:txt"]).unwrap();
    let folder = ask(&["search", &home.0, "kept"]).unwrap();
    let check = |name: &str| row(&shown, &home.at(name))["check"].as_str().unwrap().to_owned();
    let mut pairs: Vec<String> = ["a.txt", "b.txt", "c.txt", "e.txt", "f.txt", "g.txt", "inner/d.txt"].iter().flat_map(|name| [home.at(name), check(name)]).collect();
    pairs.extend([home.at("kept"), row(&folder, &home.at("kept"))["check"].as_str().unwrap().to_owned()]);
    home.file("a.txt", b"longer contents");
    fs::rename(home.at("b.txt"), home.at("b2.txt")).unwrap();
    // Saved by replacing: another file under the same name.
    home.file("e.new", b"same");
    fs::rename(home.at("e.new"), home.at("e.txt")).unwrap();
    fs::rename(home.at("f.txt"), home.at(".f.txt")).unwrap();
    home.file("kept/y.log", b"new");
    fs::rename(home.at("g.txt"), home.at("g2.txt")).unwrap();
    home.file("g.txt", b"other");
    fs::remove_file(home.at("c.txt")).unwrap();
    let mut args = vec!["recheck", home.0.as_str()];
    args.extend(pairs.iter().map(String::as_str));
    let checked = ask(&args).unwrap();
    let status = |name: &str| row(&checked, &home.at(name))["status"].as_str().unwrap().to_owned();
    for (name, expected) in [("a.txt", "changed"), ("b.txt", "moved"), ("c.txt", "missing"), ("e.txt", "changed"), ("f.txt", "missing"),
                             ("g.txt", "moved"), ("inner/d.txt", "present"), ("kept", "present")] {
        assert_eq!(status(name), expected, "{name}");
    }
    let moved = row(&checked, &home.at("b.txt"));
    assert_eq!((&moved["movedTo"], &moved["size"]), (&json!(home.at("b2.txt")), &json!(4)));
    assert_eq!(row(&checked, &home.at("a.txt"))["size"], json!(15));
    assert_eq!(checked["root"], json!(home.0));
    fs::rename(home.at("inner"), home.at("inner2")).unwrap();
    assert_eq!(ask(&["recheck", &home.0, &home.at("inner/d.txt"), &check("inner/d.txt")]).unwrap()["rows"][0]["status"], "missing");
    let good = check("inner/d.txt");
    for bad in [&["recheck", &home.0][..], &["recheck", &home.0, &home.at("a.txt")], &["recheck", &home.0, &home.at("a.txt"), "1:2"],
                &["recheck", &home.0, "/elsewhere/a.txt", &good], &["recheck", &home.0, &home.at(".f.txt"), &good],
                &["recheck", "/missing-mm", "/missing-mm/a.txt", &good]] {
        assert!(ask(bad).is_err(), "{bad:?}");
    }
}

#[test]
fn checks_are_read_back_exactly() {
    let seen = Seen { id: (7, 9), kind: "file", size: 3, modified: (-5, 999_999_999), born: None };
    assert_eq!(seen.text(), "1:7:9:file:3:-5:999999999:-:-");
    assert_eq!(Seen::parse(&seen.text()), Some(seen));
    let born = Seen { born: Some((12, 34)), ..seen };
    assert_eq!((born.text(), Seen::parse("1:7:9:file:3:-5:999999999:12:34")), ("1:7:9:file:3:-5:999999999:12:34".to_owned(), Some(born)));
    for bad in ["", "1:7:9:file:3:-5:-:-", "2:7:9:file:3:0:0:-:-", "1:7:9:other:0:0:0:-:-", "1:7:9:file:3:0:1000000000:-:-", "1:x:9:file:3:0:0:-:-",
                "1:7:9:file:3:0:0:-:-:-", "1:7:9:file:3:0:0:1:-", "1:7:9:file:3:0:0:1:1000000000"] {
        assert_eq!(Seen::parse(bad), None, "{bad}");
    }
}
