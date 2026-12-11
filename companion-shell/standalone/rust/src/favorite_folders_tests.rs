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
