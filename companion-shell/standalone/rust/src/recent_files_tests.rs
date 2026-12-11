// SPDX-License-Identifier: MIT
use super::*;

struct Home(PathBuf);
impl Drop for Home {
    fn drop(&mut self) { let _ = fs::remove_dir_all(&self.0); }
}
impl Home {
    fn new(name: &str) -> Self {
        let path = env::temp_dir().join(format!("mm-recent-{name}-{}", std::process::id()));
        let _ = fs::remove_dir_all(&path);
        fs::create_dir_all(&path).unwrap();
        Self(path.canonicalize().unwrap())
    }
    fn file(&self, name: &str) -> PathBuf {
        let path = self.0.join(name);
        fs::write(&path, "hello\n").unwrap();
        path
    }
    fn record(&self) -> PathBuf { self.0.join("recently-used.xbel") }
    fn list(&self, marks: &[(&Path, &str, bool)]) {
        let marks: String = marks.iter().map(|(path, when, private)| format!(
            "<bookmark href=\"{}\" visited=\"{when}\">{}</bookmark>", file_uri(path),
            if *private { "<info><metadata><b:private/></metadata></info>" } else { "" })).collect();
        fs::write(self.record(), format!("<?xml version=\"1.0\"?><xbel xmlns:b=\"{BOOKMARK}\">{marks}</xbel>")).unwrap();
    }
    fn ask(&self, args: &[&str]) -> Reply<Value> { answer(&self.record(), args).unwrap() }
    fn names(&self, args: &[&str]) -> Vec<String> {
        self.ask(args).unwrap()["rows"].as_array().unwrap().iter().map(|row| row["name"].as_str().unwrap().to_owned()).collect()
    }
}

#[test]
fn dates_are_read_with_their_zone() {
    for (text, expected) in [("1970-01-01T00:00:00Z", Some(0.0)), ("1970-01-01T09:00:00.5+09:00", Some(0.5)), ("2000-02-29T12:00:00Z", Some(951_825_600.0)),
                             ("1969-12-31T23:59:59Z", Some(-1.0)), ("2026-12-11T00:00:00-0130", Some(1_796_952_600.0 + 0.0)),
                             ("2026-02-29T00:00:00Z", None), ("2026-12-11T00:00:00", None), ("2026-12-11", None), ("nope", None), ("", None),
                             ("2026-12-11T00:00:00.Z", None), ("2026-12-11T00:00:00+9:00", None), ("가2026-12-11T00:00:00Z", None)] {
        assert_eq!(timestamp(text), expected, "{text}");
    }
}

#[test]
fn private_missing_and_unsafe_entries_are_not_offered() {
    let home = Home::new("list");
    assert_eq!(home.names(&["list"]), [""; 0], "no record yet");
    let (a, b, secret, script) = (home.file("a.txt"), home.file("마쉬.txt"), home.file("secret.txt"), home.file("x.sh"));
    home.list(&[(&a, "2026-01-01T00:00:00Z", false), (&secret, "2026-05-01T00:00:00Z", false), (&b, "2026-02-01T00:00:00Z", false),
                (&script, "2025-01-01T00:00:00Z", false), (&home.0.join("gone"), "2026-03-01T00:00:00Z", false), (&secret, "nope", true),
                (&a, "2026-04-01T00:00:00Z", false)]);
    assert_eq!(home.names(&["list"]), ["a.txt", "마쉬.txt", "x.sh"]);
    assert_eq!(home.names(&["search", "ㅁㅅ"]), ["마쉬.txt"]);
    let rows = home.ask(&["list-properties"]).unwrap()["rows"].clone();
    assert_eq!((&rows[0]["canOpen"], &rows[0]["sizeBytes"], &rows[2]["canOpen"]), (&json!(true), &json!("6"), &json!(false)));
    let (first, unsafe_id) = (rows[0]["id"].as_str().unwrap(), rows[2]["id"].as_str().unwrap());
    assert_eq!(home.ask(&["resolve", first, "file"]).unwrap()["uri"], file_uri(&a));
    assert_eq!(home.ask(&["resolve", unsafe_id, "folder"]).unwrap()["uri"], file_uri(&home.0));
    assert!(home.ask(&["resolve", unsafe_id, "file"]).is_err());
    assert_eq!(home.ask(&["preview", first]).unwrap()["text"], "hello\n");
    let secret = sha256_hex(file_uri(&secret).as_bytes());
    for args in [["preview", secret.as_str()], ["properties", "x"], ["search", ""], ["search", "\n"]] { assert!(home.ask(&args).is_err(), "{args:?}"); }
    for args in [&["resolve", first][..], &["list", "x"], &[]] { assert!(answer(&home.record(), args).is_none(), "{args:?}"); }
}

#[test]
fn a_link_document_type_or_foreign_format_is_refused() {
    let home = Home::new("format");
    for text in ["<!DOCTYPE xbel><xbel/>", "<other/>", "<xbel xmlns='x'/>", "<xbel>", "", "a\0b"] {
        fs::write(home.record(), text).unwrap();
        assert!(home.ask(&["list"]).is_err(), "{text:?}");
    }
    fs::write(home.0.join("real"), "\u{feff}<xbel/>").unwrap();
    fs::remove_file(home.record()).unwrap();
    std::os::unix::fs::symlink(home.0.join("real"), home.record()).unwrap();
    assert!(home.ask(&["list"]).is_err());
    fs::rename(home.0.join("real"), home.record()).unwrap();
    assert!(home.ask(&["list"]).is_ok());
    for uri in ["file://host/a", "http:///a", "file:///a?b", "file:///a/../b", "file:////a", "file:///%e2%80%ae", "file:///%zz", "a"] {
        assert_eq!(local_path(uri), None, "{uri}");
    }
    assert_eq!(local_path("file:///a/./b/"), Some(PathBuf::from("/a/b")));
}
