import sqlite3
from contextlib import closing
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from apps.native import notes_store


class SearchCacheTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = notes_store.NotesStore(Path(folder.name) / "notes.sqlite3")
        self.addCleanup(self.store.close)

    def test_repeated_queries_reuse_normalized_bodies(self):
        body = "한글 CAFE\u0301 Straße 렌더링 " * 100
        note = self.store.save("", 0, "기록", body)
        with patch.object(notes_store, "search_key", wraps=notes_store.search_key) as normalize:
            for query in ("렌더", "렌더링", "CAFÉ STRASSE", "없음"):
                found = self.store.list(query)
                self.assertEqual([row["id"] for row in found], [] if query == "없음" else [note["id"]])
                self.assertTrue(all("body" not in row for row in found))
            self.assertEqual(sum(call.args == (body,) for call in normalize.call_args_list), 1)
        self.assertEqual(self.store.get(note["id"])["body"], body)

    def test_body_reads_are_batched_and_warm_cache_skips_sql(self):
        for i in range(35):
            self.store.save("", 0, "title", "needle" if i % 2 else "other")
        self.store.save("", 0, "needle", "title match")
        statements = []
        self.store.db.set_trace_callback(statements.append)
        try:
            first = self.store.list("needle")
            self.assertEqual(len(first), 18)
            self.assertEqual(sum(s.startswith("SELECT id,body FROM notes") for s in statements), 3)
            statements.clear()
            self.assertEqual(self.store.list("needle"), first)
            self.assertFalse(any(s.startswith("SELECT id,body FROM notes") for s in statements))
        finally:
            self.store.db.set_trace_callback(None)

    def test_commits_invalidate_cache_even_with_same_revision(self):
        note = self.store.save("", 0, "title", "old needle")
        self.assertEqual(len(self.store.list("needle")), 1)
        # Also cover a writer that does not follow the revision convention.
        with closing(sqlite3.connect(self.store.path)) as other:
            other.execute("UPDATE notes SET body=? WHERE id=?", ("replacement", note["id"]))
            other.commit()
        self.assertEqual(self.store.list("needle"), [])
        self.assertEqual(len(self.store.list("replacement")), 1)
        self.store.db.execute("UPDATE notes SET body=? WHERE id=?", ("local", note["id"]))
        self.assertEqual(self.store.list("replacement"), [])
        self.assertEqual(len(self.store.list("local")), 1)

    def test_outer_transaction_rollback_does_not_cache_uncommitted_body(self):
        note = self.store.save("", 0, "title", "old needle")
        self.assertEqual(len(self.store.list("needle")), 1)
        self.store.db.execute("BEGIN IMMEDIATE")
        self.store.db.execute("UPDATE notes SET body=? WHERE id=?", ("temporary", note["id"]))
        self.assertEqual(len(self.store.list("temporary")), 1)
        self.assertEqual(self.store.list("needle"), [])
        self.store.db.execute("ROLLBACK")
        self.assertEqual(self.store.list("temporary"), [])
        self.assertEqual(len(self.store.list("needle")), 1)

    def test_cache_uses_snapshot_version_not_later_wal_commit(self):
        note = self.store.save("", 0, "title", "needle")
        self.store.db.execute("PRAGMA journal_mode=WAL")
        self.assertEqual(len(self.store.list("needle")), 1)
        with closing(sqlite3.connect(self.store.path)) as other:
            changed = []
            def update_after_metadata(sql):
                if sql == "PRAGMA data_version" and not changed:
                    other.execute("UPDATE notes SET body=? WHERE id=?", ("replacement", note["id"]))
                    other.commit()
                    changed.append(True)
            self.store.db.set_trace_callback(update_after_metadata)
            try:
                self.assertEqual(len(self.store.list("needle")), 1)
            finally:
                self.store.db.set_trace_callback(None)
            self.assertEqual(changed, [True])
        self.assertEqual(self.store.list("needle"), [])
        self.assertEqual(len(self.store.list("replacement")), 1)

    def test_budget_does_not_evict_all_hot_entries_during_full_scan(self):
        bodies = [str(i) + "한글" * 100 for i in range(4)]
        for body in bodies:
            self.store.save("", 0, "title", body)
        # Budget fits only one normalized body; no sequential LRU thrashing.
        with patch.object(notes_store, "SEARCH_CACHE_BYTES", 800, create=True), patch.object(notes_store, "search_key", wraps=notes_store.search_key) as normalize:
            self.assertEqual(len(self.store.list("한글")), 4)
            self.assertEqual(len(self.store.list("한글")), 4)
            self.assertEqual(sum(call.args[0] in bodies for call in normalize.call_args_list), 7)


    def test_refinement_reads_only_previous_matches_beyond_body_cache_budget(self):
        hit = self.store.save("", 0, "작업", "렌더링 CAFÉ")
        partial = self.store.save("", 0, "작업", "렌더")
        for i in range(12):
            self.store.save("", 0, "기록", f"다른 메모 {i}")
        reads = []
        prefix = "SELECT id,body FROM notes WHERE id IN ("

        def trace(sql):
            if sql.startswith(prefix):
                ids = sql.removeprefix(prefix).removesuffix(")").split(",")
                reads.extend(value.strip("'") for value in ids)

        self.store.db.set_trace_callback(trace)
        self.addCleanup(self.store.db.set_trace_callback, None)
        with patch.object(notes_store, "SEARCH_CACHE_BYTES", 0):
            self.assertEqual({r["id"] for r in self.store.list("렌더")},
                             {hit["id"], partial["id"]})
            self.assertEqual(len(reads), 14)
            reads.clear()
            self.assertEqual([r["id"] for r in self.store.list("렌더링 cafe\u0301")], [hit["id"]])
            self.assertCountEqual(reads, [hit["id"], partial["id"]])
            reads.clear()
            self.assertEqual(self.store.list("렌더링 CAFÉ 없는말"), [])
            self.assertEqual(reads, [hit["id"]])
            reads.clear()
            self.assertEqual(self.store.list("렌더링 CAFÉ 없는말 추가"), [])
            self.assertEqual(len(reads), 0)
            self.assertEqual({r["id"] for r in self.store.list("렌더")},
                             {hit["id"], partial["id"]})

    def test_refinement_falls_back_for_composition_and_filter_changes(self):
        hit = self.store.save("", 0, "가나다", "프로젝트 Café")
        other = self.store.save("", 0, "기록", "프로젝트 Café")
        trash = self.store.save("", 0, "기록", "프로젝트 Café")
        self.store.set_tags(hit["id"], 1, "Work")
        self.store.set_tags(other["id"], 1, "Personal")
        self.store.set_trashed(trash["id"], 1, True)
        self.assertEqual(self.store.list("ㄱ"), [])
        self.assertEqual([r["id"] for r in self.store.list("가")], [hit["id"]])
        self.assertEqual([r["id"] for r in self.store.list("프로젝트", tag="work")], [hit["id"]])
        self.assertEqual([r["id"] for r in self.store.list("프로젝트 Café", tag="personal")], [other["id"]])
        self.assertEqual([r["id"] for r in self.store.list("프로젝트 Café", True)], [trash["id"]])
        self.assertEqual({r["id"] for r in self.store.list("프로젝트 Café")}, {hit["id"], other["id"]})

    def test_refinement_invalidated_by_local_and_external_commits(self):
        note = self.store.save("", 0, "title", "unrelated")
        self.assertEqual(self.store.list("needle"), [])
        with closing(sqlite3.connect(self.store.path)) as other:
            other.execute("UPDATE notes SET body=? WHERE id=?", ("needlework", note["id"]))
            other.commit()
        self.assertEqual([r["id"] for r in self.store.list("needlework")], [note["id"]])
        self.assertEqual(self.store.list("project"), [])
        self.store.db.execute("UPDATE notes SET body=? WHERE id=?", ("projectname", note["id"]))
        self.assertEqual([r["id"] for r in self.store.list("projectname")], [note["id"]])

    def test_refinement_does_not_reuse_outer_transaction_results(self):
        note = self.store.save("", 0, "title", "projectname")
        self.store.db.execute("BEGIN IMMEDIATE")
        self.store.db.execute("UPDATE notes SET body=? WHERE id=?", ("temporary", note["id"]))
        self.assertEqual(self.store.list("project"), [])
        self.store.db.execute("ROLLBACK")
        self.assertEqual([r["id"] for r in self.store.list("projectname")], [note["id"]])

    def test_refinement_invalidation_after_concurrent_wal_commit(self):
        note = self.store.save("", 0, "title", "unrelated")
        self.store.db.execute("PRAGMA journal_mode=WAL")
        self.assertEqual(self.store.list("needle"), [])
        with closing(sqlite3.connect(self.store.path)) as other:
            changed = []
            def update_after_metadata(sql):
                if sql == "PRAGMA data_version" and not changed:
                    other.execute("UPDATE notes SET body=? WHERE id=?", ("needlework", note["id"]))
                    other.commit()
                    changed.append(True)
            self.store.db.set_trace_callback(update_after_metadata)
            try:
                self.assertEqual(self.store.list("needlew"), [])
            finally:
                self.store.db.set_trace_callback(None)
        self.assertEqual(changed, [True])
        self.assertEqual([r["id"] for r in self.store.list("needlework")], [note["id"]])


    def test_list_converts_only_returned_metadata_rows(self):
        from builtins import dict as real_dict

        notes = [self.store.save("", 0, "needle" if i == 0 else "other",
                                 "needle" if i == 1 else "unrelated") for i in range(8)]
        self.store.set_tags(notes[0]["id"], 1, "Work")
        self.store.set_tags(notes[1]["id"], 1, "Work")
        converted = []

        class MeasuredDict(real_dict):
            def __init__(self, *args, **kwargs):
                if args and isinstance(args[0], sqlite3.Row):
                    converted.append(args[0]["id"])
                super().__init__(*args, **kwargs)

        with patch.object(notes_store, "dict", MeasuredDict, create=True):
            for query, tag, count in (("", "", 8), ("", "work", 2),
                                      ("needle", "", 2), ("absent", "", 0)):
                with self.subTest(query=query, tag=tag):
                    self.store._clear_search_cache()
                    converted.clear()
                    rows = self.store.list(query, tag=tag)
                    self.assertEqual(len(rows), count)
                    self.assertCountEqual(converted, [row["id"] for row in rows])
                    self.assertTrue(all("body" not in row for row in rows))

    def test_tag_match_is_reused_only_within_current_listing(self):
        notes = [self.store.save("", 0, "needle", "private") for _ in range(10)]
        for note in notes:
            self.store.set_tags(note["id"], 1, "Work, Café")
        with patch.object(notes_store, "search_key", wraps=notes_store.search_key) as normalize:
            for query in ("", "needle"):
                normalize.reset_mock()
                self.assertEqual(len(self.store.list(query, tag="work")), 10)
                self.assertEqual(sum(call.args == ("Work",) for call in normalize.call_args_list), 1)
        # Another connection changes the tag; no cached decision survives a list.
        with closing(notes_store.NotesStore(self.store.path)) as other:
            other.set_tags(notes[0]["id"], 2, "Personal")
        self.assertEqual(len(self.store.list("needle", tag="work")), 9)
        self.assertEqual([row["id"] for row in self.store.list(tag="personal")], [notes[0]["id"]])

    def test_ascii_search_key_skips_unicode_normalization(self):
        import unicodedata
        values = ("", "CAFÉ", "CAFE\u0301", "한글", "Straße", "İ", "ABC-123\t", "\x00\x7f")
        expected = [unicodedata.normalize("NFC", unicodedata.normalize("NFC", value).casefold())
                    for value in values]
        with patch.object(unicodedata, "normalize", wraps=unicodedata.normalize) as normalize:
            for value, key in zip(values, expected):
                with self.subTest(value=value):
                    normalize.reset_mock()
                    self.assertEqual(notes_store.search_key(value), key)
                    if value.isascii():
                        normalize.assert_not_called()

if __name__ == "__main__":
    unittest.main()
