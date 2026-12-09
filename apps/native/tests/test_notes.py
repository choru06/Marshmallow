import os
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest
import unicodedata
from apps.native.notes_store import NotesStore, NotesError, MAX_BODY, MAX_NOTES, SCHEMA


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

    def test_retired_database_never_exposes_old_notes_or_accepts_writes(self):
        note = self.store.save("", 0, "old", "private body")
        self.store.list("private")
        retired = self.path.with_name("retired.sqlite3")
        self.path.rename(retired)
        with closing(NotesStore(self.path)) as new:
            current = new.save("", 0, "new", "current")
            for operation in (
                lambda: self.store.get(note["id"]),
                lambda: self.store.list("private"),
                lambda: self.store.save("", 0, "stale", "write"),
                lambda: self.store.set_pinned(note["id"], 1, True),
            ):
                with self.assertRaisesRegex(NotesError, "unsafe-storage"):
                    operation()
            self.assertEqual(self.store._search_cache, {})
            self.assertFalse(self.store.db.in_transaction)
            self.assertEqual(new.get(current["id"]), current)
        self.path.unlink()
        retired.rename(self.path)
        with self.assertRaisesRegex(NotesError, "unsafe-storage"):
            self.store.get(note["id"])
        with closing(NotesStore(self.path)) as reopened:
            self.assertEqual(reopened.get(note["id"]), note)

    def test_permissions_and_directory_change_retire_connection(self):
        for change in ("permissions", "directory"):
            with self.subTest(change=change), tempfile.TemporaryDirectory() as tmp:
                folder = Path(tmp) / "notes"
                path = folder / "notes.sqlite3"
                with closing(NotesStore(path)) as store:
                    note = store.save("", 0, "old", "private")
                    if change == "permissions":
                        path.chmod(0o644)
                    else:
                        folder.rename(Path(tmp) / "retired")
                        folder.mkdir(mode=0o700)
                    with self.assertRaisesRegex(NotesError, "unsafe-storage"):
                        store.get(note["id"])
                    if change == "permissions":
                        path.chmod(0o600)
                    with self.assertRaisesRegex(NotesError, "unsafe-storage"):
                        store.list()

    def test_replacement_during_read_is_not_published(self):
        from unittest.mock import patch
        note = self.store.save("", 0, "old", "private")
        validate = self.store._validate_metadata

        def replace(row, keys):
            validate(row, keys)
            self.path.rename(self.path.with_name("retired.sqlite3"))

        with patch.object(self.store, "_validate_metadata", side_effect=replace):
            with self.assertRaisesRegex(NotesError, "unsafe-storage"):
                self.store.get(note["id"])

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

    def test_search_requires_every_term_in_either_title_or_body(self):
        split_hit = self.store.save("", 0, "프로젝트 Café", "납기 금요일")
        body_hit = self.store.save("", 0, "기록", "금요일\nCAFE\u0301")
        self.store.save("", 0, "Café", "월요일")
        self.store.save("", 0, "금요일", "다른 프로젝트")
        trash = self.store.save("", 0, "Café 금요일", "")
        self.store.set_trashed(trash["id"], 1, True)

        for query in ("CAFÉ 금요일", "금요일 CAFÉ", "  CAFÉ\t금요일  ", "CAFÉ 금요일 CAFÉ"):
            with self.subTest(query=query):
                found = self.store.list(query)
                self.assertEqual([n["id"] for n in found], [body_hit["id"], split_hit["id"]])
                self.assertTrue(all("body" not in n for n in found))
        self.assertEqual(self.store.list("CAFÉ 금요일 없는말"), [])
        self.assertEqual([n["id"] for n in self.store.list("금요일 café", True)], [trash["id"]])
        self.assertEqual(self.store.get(body_hit["id"]), body_hit)

    def test_unfiltered_lists_never_read_body(self):
        first = self.store.save("", 0, "첫째", "private")
        second = self.store.save("", 0, "둘째", "other")
        trash = self.store.save("", 0, "휴지통", "secret")
        self.store.set_trashed(trash["id"], 1, True)

        def deny_body(action, table, column, *_):
            if action == sqlite3.SQLITE_READ and table == "notes" and column == "body":
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        self.store.db.set_authorizer(deny_body)
        try:
            self.assertEqual([n["id"] for n in self.store.list()], [second["id"], first["id"]])
            self.assertEqual([n["id"] for n in self.store.list(trashed=True)], [trash["id"]])
            self.assertTrue(all("body" not in n for n in self.store.list()))
            for query in (" ", " \t\n", "\u3000"):
                with self.subTest(query=query):
                    self.assertEqual([n["id"] for n in self.store.list(query)], [second["id"], first["id"]])
                    self.assertEqual([n["id"] for n in self.store.list(query, True)], [trash["id"]])
        finally:
            self.store.db.set_authorizer(None)
        self.assertEqual([n["id"] for n in self.store.list("PRIVATE")], [first["id"]])

    def test_search_matches_canonically_equivalent_unicode_without_changing_content(self):
        title_hit = self.store.save("", 0, "한글 Café", "")
        original = unicodedata.normalize("NFD", "한글 Café") + " Straße"
        body_hit = self.store.save("", 0, "memo", original)
        for query in ("한글", unicodedata.normalize("NFD", "한글"), "CAFÉ", "CAFE\u0301"):
            self.assertEqual([n["id"] for n in self.store.list(query)], [body_hit["id"], title_hit["id"]])
        self.assertEqual([n["id"] for n in self.store.list("STRASSE")], [body_hit["id"]])
        self.assertEqual(self.store.get(body_hit["id"])["body"], original)

    def test_title_and_tag_search_skips_unnecessary_bodies(self):
        title_hit = self.store.save("", 0, "프로젝트 Café", "private")
        excluded = self.store.save("", 0, "other", "프로젝트 Café")
        self.store.set_tags(title_hit["id"], 1, "Work")
        self.store.set_tags(excluded["id"], 1, "Personal")

        def deny_body(action, table, column, *_):
            if action == sqlite3.SQLITE_READ and table == "notes" and column == "body":
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        self.store.db.set_authorizer(deny_body)
        try:
            found = self.store.list("프로젝트 CAFE\u0301", tag="work")
            self.assertEqual([note["id"] for note in found], [title_hit["id"]])
            self.assertTrue(all("body" not in note for note in found))
        finally:
            self.store.db.set_authorizer(None)
        self.assertEqual({note["id"] for note in self.store.list("프로젝트 Café")},
                         {title_hit["id"], excluded["id"]})

    def test_search_metadata_and_body_share_snapshot(self):
        note = self.store.save("", 0, "old", "needle")
        self.store.db.execute("PRAGMA journal_mode=WAL")
        with closing(NotesStore(self.path)) as other:
            changed = []

            def update_before_body(sql):
                if sql.startswith("SELECT id,body FROM notes") and not changed:
                    changed.append(other.save(note["id"], 1, "new", "gone"))

            self.store.db.set_trace_callback(update_before_body)
            try:
                found = self.store.list("needle")
            finally:
                self.store.db.set_trace_callback(None)
            self.assertEqual(len(changed), 1)
            self.assertEqual([(row["title"], row["revision"]) for row in found], [("old", 1)])
            self.assertEqual(self.store.list("needle"), [])
            self.assertEqual(self.store.get(note["id"]), changed[0])
            self.assertFalse(self.store.db.in_transaction)

    def test_failed_search_releases_read_snapshot(self):
        note = self.store.save("", 0, "old", "needle")

        def deny_body(action, table, column, *_):
            if action == sqlite3.SQLITE_READ and table == "notes" and column == "body":
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        self.store.db.set_authorizer(deny_body)
        try:
            with self.assertRaises(sqlite3.DatabaseError):
                self.store.list("needle")
        finally:
            self.store.db.set_authorizer(None)
        self.assertFalse(self.store.db.in_transaction)
        self.assertEqual([row["id"] for row in self.store.list("needle")], [note["id"]])

    def test_search_limit_checked_before_reading_bodies(self):
        self.store.db.executemany(
            "INSERT INTO notes (id,title,body,revision,updated,trashed) VALUES (?,?,?,?,?,0)",
            [(f"{i:032x}", "", "needle", 1, i) for i in range(MAX_NOTES + 1)])

        def deny_body(action, table, column, *_):
            if action == sqlite3.SQLITE_READ and table == "notes" and column == "body":
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        self.store.db.set_authorizer(deny_body)
        try:
            with self.assertRaisesRegex(NotesError, "limit"):
                self.store.list("needle")
        finally:
            self.store.db.set_authorizer(None)
        self.assertFalse(self.store.db.in_transaction)

    def test_list_limit_applies_even_if_no_body_matches(self):
        self.store.db.executemany(
            "INSERT INTO notes (id,title,body,revision,updated,trashed) VALUES (?,?,?,?,?,0)",
            [(f"{i:032x}", "", "", 1, i) for i in range(MAX_NOTES + 1)])
        for query in ("", "not present"):
            with self.assertRaisesRegex(NotesError, "limit"):
                self.store.list(query)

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

    def test_pin_order_search_trash_and_reopen(self):
        first = self.store.save("", 0, "Zulu", "shared private")
        second = self.store.save("", 0, "Alpha", "shared")
        third = self.store.save("", 0, "Beta", "shared")
        pinned = self.store.set_pinned(first["id"], first["revision"], True)
        self.assertEqual(pinned, dict(first, pinned=1, revision=2))
        for query in ("", "shared", " "):
            self.assertEqual([n["id"] for n in self.store.list(query)],
                             [first["id"], third["id"], second["id"]])
        self.assertTrue(all("body" not in n for n in self.store.list()))
        trashed = self.store.set_trashed(first["id"], 2, True)
        self.assertEqual(trashed["pinned"], 1)
        with self.assertRaisesRegex(NotesError, "stale-revision"):
            self.store.set_pinned(first["id"], trashed["revision"], False)
        self.store.set_trashed(second["id"], 1, True)
        self.assertEqual([n["id"] for n in self.store.list(trashed=True)], [second["id"], first["id"]])
        restored = self.store.set_trashed(first["id"], 3, False)
        with closing(NotesStore(self.path)) as other:
            self.assertEqual(other.list()[0]["id"], first["id"])
            other.set_pinned(first["id"], restored["revision"], False)
            self.assertEqual(other.get(first["id"])["pinned"], 0)

    def test_sort_modes_and_pinned_priority(self):
        z = self.store.save("", 0, "Zulu", "shared")
        a = self.store.save("", 0, "CAFE\u0301", "shared")
        b = self.store.save("", 0, "beta", "shared")
        empty = self.store.save("", 0, "  ", "shared")
        self.assertEqual([n["id"] for n in self.store.list("shared", sort="title")],
                         [b["id"], a["id"], z["id"], empty["id"]])
        self.assertEqual([n["id"] for n in self.store.list(sort="oldest")],
                         [z["id"], a["id"], b["id"], empty["id"]])
        self.store.set_pinned(empty["id"], 1, True)
        for sort in ("recent", "oldest", "title"):
            self.assertEqual(self.store.list(sort=sort)[0]["id"], empty["id"])
        with self.assertRaisesRegex(NotesError, "invalid-query"):
            self.store.list(sort="updated; DELETE FROM notes")

    def test_pin_conflict_does_not_overwrite_other_window(self):
        note = self.store.save("", 0, "first", "body")
        with closing(NotesStore(self.path)) as other:
            updated = other.save(note["id"], 1, "new title", "new body")
            with self.assertRaisesRegex(NotesError, "stale-revision"):
                self.store.set_pinned(note["id"], 1, True)
            self.assertEqual(self.store.get(note["id"]), updated)
            pinned = other.set_pinned(note["id"], 2, True)
            with self.assertRaisesRegex(NotesError, "stale-revision"):
                self.store.save(note["id"], 2, "stale", "draft")
            self.assertEqual(self.store.get(note["id"]), pinned)
            with self.assertRaisesRegex(NotesError, "invalid-value"):
                other.set_pinned(note["id"], 3, 1)

    def test_migrates_verified_v1_and_rejects_tampered_v1(self):
        for tampered in (False, True):
            path = Path(self.temp.name) / ("bad.sqlite3" if tampered else "old.sqlite3")
            path.touch(mode=0o600)
            with sqlite3.connect(path) as db:
                db.execute(SCHEMA)
                db.execute("PRAGMA user_version=1")
                db.execute("INSERT INTO notes VALUES (?,?,?,?,?,?)", ("a" * 32, "old", "secret", 7, 123, 1))
                if tampered:
                    db.execute("CREATE TRIGGER unexpected AFTER INSERT ON notes BEGIN DELETE FROM notes; END")
            if tampered:
                with self.assertRaisesRegex(NotesError, "unsupported-schema"):
                    NotesStore(path)
                with sqlite3.connect(path) as db:
                    self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 1)
                    self.assertEqual(len(db.execute("PRAGMA table_info(notes)").fetchall()), 6)
                    self.assertEqual(db.execute("SELECT body FROM notes").fetchone()[0], "secret")
            else:
                with closing(NotesStore(path)) as migrated:
                    self.assertEqual(migrated.get("a" * 32), {"id": "a" * 32, "title": "old", "body": "secret",
                                     "revision": 7, "updated": 123, "trashed": 1, "pinned": 0, "tags": ""})
                    self.assertEqual(migrated.db.execute("PRAGMA user_version").fetchone()[0], 3)
                with closing(NotesStore(path)) as reopened:
                    self.assertEqual(reopened.get("a" * 32)["revision"], 7)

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
