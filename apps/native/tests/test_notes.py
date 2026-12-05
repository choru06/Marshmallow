import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from apps.native.notes_store import NotesStore, NotesError, MAX_BODY


class NotesTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "notes.sqlite3"
        self.store = NotesStore(self.path)
        self.addCleanup(self.store.close)

    def test_create_update_reopen_search(self):
        note = self.store.save("", 0, "프로젝트 Café", "한글\n초안")
        self.assertEqual(note["revision"], 1)
        self.assertEqual(self.store.list("CAFÉ")[0]["id"], note["id"])
        self.assertNotIn("body", self.store.list()[0])
        updated = self.store.save(note["id"], 1, "새 제목", "본문")
        self.assertEqual(updated["revision"], 2)
        other = NotesStore(self.path)
        try:
            self.assertEqual(other.get(note["id"]), updated)
        finally:
            other.close()
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)

    def test_search_matches_body_without_returning_it(self):
        body_hit = self.store.save("", 0, "장보기", "Straße 근처\n우유")
        title_hit = self.store.save("", 0, "우유 기록", "")
        self.store.save("", 0, "다른 메모", "관계 없음")
        found = self.store.list("우유")
        self.assertEqual([n["id"] for n in found], [title_hit["id"], body_hit["id"]])
        self.assertTrue(all("body" not in n for n in found))
        self.assertEqual(self.store.list("STRASSE")[0]["id"], body_hit["id"])
        self.assertEqual(self.store.list("없는 말"), [])
        self.store.set_trashed(body_hit["id"], 1, True)
        self.assertEqual([n["id"] for n in self.store.list("우유", True)], [body_hit["id"]])

    def test_conflicting_windows_do_not_overwrite(self):
        note = self.store.save("", 0, "first", "body")
        other = NotesStore(self.path)
        try:
            self.store.save(note["id"], 1, "first", "newer")
            with self.assertRaisesRegex(NotesError, "stale-revision"):
                other.save(note["id"], 1, "other", "stale")
            self.assertEqual(other.get(note["id"])["body"], "newer")
        finally:
            other.close()

    def test_trash_restore_revision_and_no_permanent_delete(self):
        note = self.store.save("", 0, "note", "body")
        deleted = self.store.set_trashed(note["id"], 1, True)
        self.assertEqual(self.store.list(), [])
        self.assertEqual(len(self.store.list(trashed=True)), 1)
        with self.assertRaisesRegex(NotesError, "stale-revision"):
            self.store.save(note["id"], deleted["revision"], "no", "no")
        restored = self.store.set_trashed(note["id"], deleted["revision"], False)
        self.assertEqual(restored["body"], "body")
        self.assertEqual(restored["revision"], 3)

    def test_invalid_content_and_id(self):
        for title, body in [("x"*121,""), ("title","x"*(MAX_BODY+1)), ("title\n",""),
                            ("title","a\0b"), ("title","\ud800")]:
            with self.assertRaisesRegex(NotesError, "invalid-content"):
                self.store.save("", 0, title, body)
        with self.assertRaisesRegex(NotesError, "invalid-id"):
            self.store.get("../../etc/passwd")
        self.assertEqual(self.store.list(), [])

    def test_unknown_schema_preserved(self):
        another = Path(self.temp.name) / "future.sqlite3"
        fd = os.open(another, os.O_CREAT | os.O_WRONLY, 0o600)
        os.close(fd)
        with sqlite3.connect(another) as db:
            db.execute("PRAGMA user_version=42")
            db.execute("CREATE TABLE existing (value TEXT)")
            db.execute("INSERT INTO existing VALUES ('keep')")
        with self.assertRaisesRegex(NotesError, "unsupported-schema"):
            NotesStore(another)
        with sqlite3.connect(another) as db:
            self.assertEqual(db.execute("SELECT value FROM existing").fetchone()[0], "keep")

    def test_modified_schema_with_matching_version_is_rejected(self):
        self.store.db.execute("CREATE TRIGGER unexpected AFTER INSERT ON notes BEGIN DELETE FROM notes; END")
        with self.assertRaisesRegex(NotesError, "unsupported-schema"):
            NotesStore(self.path)
        self.assertEqual(self.store.db.execute("SELECT name FROM sqlite_master WHERE type='trigger'").fetchone()[0], "unexpected")

    def test_links_and_permissions_rejected(self):
        link = Path(self.temp.name) / "link.sqlite3"
        link.symlink_to(self.path)
        with self.assertRaisesRegex(NotesError, "unsafe-storage"):
            NotesStore(link)
        another = Path(self.temp.name) / "public.sqlite3"
        another.write_text("keep")
        another.chmod(0o644)
        with self.assertRaisesRegex(NotesError, "unsafe-storage"):
            NotesStore(another)
        self.assertEqual(another.read_text(), "keep")


if __name__ == "__main__":
    unittest.main()
