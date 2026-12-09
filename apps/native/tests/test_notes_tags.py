import json
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest

from apps.native.notes_store import NotesError, NotesStore, SCHEMA, SCHEMA_V2
from apps.native.notes_backup import export_notes, import_notes


class NotesTagTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.store = NotesStore(self.root / "notes.sqlite3")
        self.addCleanup(self.store.close)

    def test_normalized_tags_preserve_metadata_and_noop_revision(self):
        note = self.store.save("", 0, "title", "body")
        self.assertEqual(note["tags"], "")
        tagged = self.store.set_tags(note["id"], 1, "  CAFE\u0301, café, 한글, , 프로젝트 ")
        self.assertEqual(tagged, dict(note, tags="CAFÉ, 한글, 프로젝트", revision=2))
        self.assertEqual(self.store.set_tags(note["id"], 2, "CAFÉ, 한글, 프로젝트"), tagged)
        with closing(NotesStore(self.store.path)) as reopened:
            self.assertEqual(reopened.get(note["id"]), tagged)
            updated = reopened.save(note["id"], 2, "new", "updated")
            self.assertEqual(updated["tags"], tagged["tags"])
            self.assertEqual(reopened.set_tags(note["id"], 3, "")["tags"], "")

    def test_filter_exact_tag_with_search_sort_pin_and_trash(self):
        first = self.store.save("", 0, "Zulu", "shared")
        second = self.store.save("", 0, "Alpha", "shared")
        third = self.store.save("", 0, "Beta", "different")
        for note, tags in ((first, "Art, Café"), (second, "art"), (third, "Cart, Café")):
            self.store.set_tags(note["id"], 1, tags)
        self.store.set_pinned(first["id"], 2, True)
        self.assertEqual([n["id"] for n in self.store.list("shared", sort="title", tag=" ART ")],
                         [first["id"], second["id"]])
        self.assertEqual([n["id"] for n in self.store.list(tag="cafe\u0301")], [first["id"], third["id"]])
        self.assertEqual(self.store.list(tag="ar"), [])
        trashed = self.store.set_trashed(first["id"], 3, True)
        self.assertEqual([n["id"] for n in self.store.list(trashed=True, tag="art")], [first["id"]])
        self.store.set_trashed(first["id"], trashed["revision"], False)
        self.assertEqual(self.store.list(tag="art")[0]["id"], first["id"])

    def test_filter_only_reads_metadata(self):
        note = self.store.save("", 0, "title", "private")
        self.store.set_tags(note["id"], 1, "work")
        def deny_body(action, table, column, *_):
            return sqlite3.SQLITE_DENY if action == sqlite3.SQLITE_READ and table == "notes" and column == "body" else sqlite3.SQLITE_OK
        self.store.db.set_authorizer(deny_body)
        try:
            rows = self.store.list(tag="work")
            self.assertEqual(len(rows), 1)
            self.assertNotIn("body", rows[0])
            self.assertEqual(rows[0]["tags"], "work")
        finally:
            self.store.db.set_authorizer(None)

    def test_invalid_tags_and_stale_edit_are_rejected(self):
        note = self.store.save("", 0, "title", "body")
        for value in (None, "a\nb", "a\0b", "\ud800", "x" * 25, ",".join(str(i) for i in range(9)), " " * 1025):
            with self.subTest(value=value), self.assertRaisesRegex(NotesError, "invalid-tags"):
                self.store.set_tags(note["id"], 1, value)
        self.assertEqual(self.store.get(note["id"]), note)
        with self.assertRaisesRegex(NotesError, "invalid-tags"):
            self.store.list(tag="a,b")
        with closing(NotesStore(self.store.path)) as other:
            newer = other.save(note["id"], 1, "new", "new")
            with self.assertRaisesRegex(NotesError, "stale-revision"):
                self.store.set_tags(note["id"], 1, "work")
            self.assertEqual(self.store.get(note["id"]), newer)
            trashed = other.set_trashed(note["id"], 2, True)
            with self.assertRaisesRegex(NotesError, "stale-revision"):
                self.store.set_tags(note["id"], trashed["revision"], "work")

    def test_migrate_verified_v1_and_v2_preserve_rows(self):
        for version, schema in ((1, SCHEMA), (2, SCHEMA_V2)):
            for tampered in (False, True):
                path = self.root / f"v{version}-{tampered}.sqlite3"
                path.touch(mode=0o600)
                with sqlite3.connect(path) as db:
                    db.execute(schema)
                    db.execute(f"PRAGMA user_version={version}")
                    db.execute("INSERT INTO notes (id,title,body,revision,updated,trashed) VALUES (?,?,?,?,?,?)",
                               ("a" * 32, "title", "body", 7, 123, 1))
                    if version == 2:
                        db.execute("UPDATE notes SET pinned=1")
                    if tampered:
                        db.execute("CREATE TRIGGER unexpected AFTER INSERT ON notes BEGIN DELETE FROM notes; END")
                if tampered:
                    with self.assertRaisesRegex(NotesError, "unsupported-schema"):
                        NotesStore(path)
                    with sqlite3.connect(path) as db:
                        self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], version)
                        self.assertEqual(db.execute("SELECT body FROM notes").fetchone()[0], "body")
                else:
                    with closing(NotesStore(path)) as migrated:
                        self.assertEqual(migrated.get("a" * 32), {"id": "a" * 32, "title": "title", "body": "body",
                                         "revision": 7, "updated": 123, "trashed": 1, "pinned": int(version == 2), "tags": ""})
                        self.assertEqual(migrated.db.execute("PRAGMA user_version").fetchone()[0], 3)
                    with closing(NotesStore(path)) as reopened:
                        self.assertEqual(reopened.get("a" * 32)["revision"], 7)

    def test_backup_v2_roundtrip_v1_compatibility_and_invalid_tags(self):
        note = self.store.save("", 0, "title", "body")
        tagged = self.store.set_tags(note["id"], 1, "작업, Café")
        path = self.root / "backup.json"
        export_notes(self.store, path)
        data = json.loads(path.read_text())
        self.assertEqual(data["version"], 2)
        with closing(NotesStore(self.root / "other.sqlite3")) as other:
            self.assertEqual(import_notes(other, path), {"added": 1, "skipped": 0, "conflicts": 0})
            self.assertEqual(other.get(note["id"]), tagged)
            self.assertEqual(import_notes(other, path), {"added": 0, "skipped": 1, "conflicts": 0})
        old = dict(tagged, id="b" * 32)
        del old["tags"]
        path.write_text(json.dumps(dict(data, version=1, notes=[old])))
        self.assertEqual(import_notes(self.store, path)["added"], 1)
        self.assertEqual(self.store.get(old["id"])["tags"], "")
        for tags in ("x" * 25, "a, A", " a ", 1):
            path.write_text(json.dumps(dict(data, notes=[dict(tagged, id="c" * 32, tags=tags)])))
            with self.assertRaises(NotesError):
                import_notes(self.store, path)
        self.assertEqual(len(self.store.list()), 2)
