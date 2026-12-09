"""Restore comparisons retain exact fields without returning stored bodies."""
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from apps.native.notes_backup import export_notes, import_notes
from apps.native.notes_store import NotesStore


class NotesRestoreComparisonTests(unittest.TestCase):
    def test_conflict_comparison_never_returns_existing_body(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = NotesStore(root / 'notes.sqlite3')
            try:
                first = store.save('', 0, 'Title', '😀' * 65536)
                second = store.save('', 0, 'Second', 'é')
                path = root / 'backup.json'
                export_notes(store, path)
                original = json.loads(path.read_text())
                observed = []

                def factory(cursor, values):
                    observed.extend(len(v) for v in values if isinstance(v, (str, bytes)))
                    return sqlite3.Row(cursor, values)

                store.db.row_factory = factory
                self.assertEqual(import_notes(store, path),
                                 {'added': 0, 'skipped': 2, 'conflicts': 0})
                self.assertLessEqual(max(observed, default=0), 32)
                for field, value in (('title', 'Other'), ('body', 'e\u0301'),
                                     ('revision', second['revision'] + 1),
                                     ('updated', second['updated'] + 1),
                                     ('trashed', 1), ('pinned', 1), ('tags', 'other')):
                    with self.subTest(field=field):
                        rows = [dict(row, **{field: value}) if row['id'] == second['id'] else row
                                for row in original['notes']]
                        path.write_text(json.dumps(dict(original, notes=rows), ensure_ascii=False))
                        observed.clear()
                        self.assertEqual(import_notes(store, path),
                                         {'added': 0, 'skipped': 2, 'conflicts': 1})
                        self.assertLessEqual(max(observed, default=0), 32)
                        self.assertFalse(store.db.in_transaction)
                self.assertEqual(store.get(first['id']), first)
                self.assertEqual(store.get(second['id']), second)
            finally:
                store.close()
