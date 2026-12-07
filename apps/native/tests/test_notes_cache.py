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

    def test_body_queries_are_batched_and_skip_title_tag_and_cache_hits(self):
        # 70 body hits span three batches; the remaining rows need no body.
        items = [(f"{i:032x}", "needle" if i >= 70 else "title", "needle",
                  1, i, 0, 0, "Other" if i >= 75 else "Work")
                 for i in range(80)]
        self.store.db.executemany(
            "INSERT INTO notes (id,title,body,revision,updated,trashed,pinned,tags) VALUES (?,?,?,?,?,?,?,?)",
            items)
        trace = []
        self.store.db.set_trace_callback(trace.append)
        try:
            found = self.store.list("needle", tag="work")
            self.assertEqual([row["id"] for row in found],
                             [item[0] for item in reversed(items[:75])])
            self.assertTrue(all("body" not in row for row in found))
            queries = [sql for sql in trace if sql.startswith("SELECT id,body FROM notes")]
            self.assertEqual(len(queries), 3)
            for item in items[:70]:
                self.assertEqual(sum(item[0] in sql for sql in queries), 1)
            for item in items[70:]:
                self.assertFalse(any(item[0] in sql for sql in queries))
            self.assertTrue(all(sql.count(",") <= notes_store.BODY_BATCH_SIZE for sql in queries))
            trace.clear()
            self.assertEqual(self.store.list("needle", tag="work"), found)
            self.assertFalse(any(sql.startswith("SELECT id,body FROM notes") for sql in trace))
            trace.clear()
            self.store.list("")
            self.assertFalse(any(sql.startswith("SELECT id,body FROM notes") for sql in trace))
            self.assertEqual(self.store._search_cache, {})
        finally:
            self.store.db.set_trace_callback(None)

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


if __name__ == "__main__":
    unittest.main()
