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


    def test_metadata_rows_are_materialized_only_for_results(self):
        title = self.store.save("", 0, "needle", "title match")
        body = self.store.save("", 0, "기록", "needle in body")
        miss = self.store.save("", 0, "other", "other")
        self.store.set_tags(title["id"], 1, "Work")
        self.store.set_pinned(title["id"], 2, True)
        converted = []

        class MeasuredRow:
            def __init__(self, row):
                self.row = row

            def keys(self):
                converted.append(self.row["id"])
                return self.row.keys()

            def __getitem__(self, key):
                return self.row[key]

        def row_factory(cursor, values):
            row = sqlite3.Row(cursor, values)
            return MeasuredRow(row) if row.keys() == ["id", "title", "revision", "updated", "trashed", "pinned", "tags"] else row

        self.store.db.row_factory = row_factory
        self.addCleanup(setattr, self.store.db, "row_factory", sqlite3.Row)
        for query, tag, expected in [("", "", [title["id"], miss["id"], body["id"]]),
                                     ("", "work", [title["id"]]),
                                     ("needle", "", [title["id"], body["id"]]),
                                     ("missing", "", [])]:
            with self.subTest(query=query, tag=tag):
                converted.clear()
                result = self.store.list(query, tag=tag)
                self.assertEqual([r["id"] for r in result], expected)
                self.assertCountEqual(converted, expected)
                self.assertTrue(all("body" not in r for r in result))


if __name__ == "__main__":
    unittest.main()
