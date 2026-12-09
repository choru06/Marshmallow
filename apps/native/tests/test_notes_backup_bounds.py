import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from apps.native import notes_backup as backup
from apps.native.notes_store import MAX_BODY, MAX_NOTES, NotesError, NotesStore


class BackupBoundsTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.store = NotesStore(self.root / 'notes.sqlite3')
        self.addCleanup(self.store.close)
        self.path = self.root / 'backup.json'

    @staticmethod
    def row(index=0, **values):
        row = dict(id=f'{index:032x}', title='한글 Café', body='text', revision=1,
                    updated=0, trashed=0, pinned=0, tags='')
        row.update(values)
        return row

    def write(self, rows, version=2, **options):
        self.path.write_text(json.dumps({'format': 'marshmallow-notes', 'version': version,
                                         'notes': rows}, **options), encoding='utf-8')

    def assert_rejected_before_decode(self, raw, code):
        self.path.write_bytes(raw)
        with patch.object(backup.json, 'loads', side_effect=AssertionError('full decode started')) as decode:
            with self.assertRaisesRegex(NotesError, '^' + code + '$'):
                backup.import_notes(self.store, self.path)
            decode.assert_not_called()
        self.assertFalse(self.store.db.in_transaction)
        self.assertEqual(self.store.list(), [])

    def test_excess_rows_rejected_before_full_decode(self):
        self.write([self.row(i) for i in range(MAX_NOTES + 1)])
        self.assert_rejected_before_decode(self.path.read_bytes(), 'limit')

    def test_nested_and_excessive_flat_objects_rejected_before_decode(self):
        prefix = b'{"format":"marshmallow-notes","version":2,"notes":['
        self.assert_rejected_before_decode(prefix + b'{"body":[[]]}' + b']}', 'invalid-backup')
        fields = b','.join(b'"k%d":0' % i for i in range(40 * MAX_NOTES))
        self.assert_rejected_before_decode(prefix + b'{' + fields + b'}]}', 'invalid-backup')

    def test_exact_note_limit_and_escaped_text_round_trip(self):
        body = ('한글😀{}[],:"\\\n' * MAX_BODY)[:MAX_BODY]
        rows = [self.row(i) for i in range(MAX_NOTES)]
        rows[0]['body'] = body
        self.write(rows, ensure_ascii=True, indent=1)
        self.assertEqual(backup.import_notes(self.store, self.path), {'added': MAX_NOTES, 'skipped': 0, 'conflicts': 0})
        self.assertEqual(self.store.get(rows[0]['id'])['body'], body)

    def test_version_one_and_invalid_escape_preserve_contract(self):
        row = self.row(body='literal " { [ } ] \\ 😀')
        del row['tags']
        self.write([row], version=1, ensure_ascii=False)
        self.assertEqual(backup.import_notes(self.store, self.path), {'added': 1, 'skipped': 0, 'conflicts': 0})
        self.assertEqual(self.store.get(row['id'])['body'], row['body'])
        self.assertEqual(self.store.get(row['id'])['tags'], '')
        raw = self.path.read_bytes().replace(b'literal ', b'bad\\q ')
        self.path.write_bytes(raw)
        with self.assertRaisesRegex(NotesError, 'invalid-backup'):
            backup.import_notes(self.store, self.path)
        self.assertEqual(len(self.store.list()), 1)

    def test_oversized_strings_rejected_before_full_decode(self):
        for body in ('x' * (MAX_BODY + 1), '😀' * (MAX_BODY + 1)):
            for escaped in (True, False):
                with self.subTest(escaped=escaped, ascii=body.isascii()):
                    self.write([self.row(body=body)], ensure_ascii=escaped)
                    self.assert_rejected_before_decode(self.path.read_bytes(), 'invalid-backup')

    def test_unbounded_integer_conversion_is_never_attempted(self):
        with patch.object(backup, 'int', side_effect=AssertionError('integer conversion started'), create=True):
            with self.assertRaisesRegex(NotesError, '^invalid-backup$'):
                backup._backup_integer('9' * 100000)
        self.assertEqual(backup._backup_integer(str(2**63 - 1)), 2**63 - 1)
        self.assertEqual(backup._backup_integer('-0'), 0)

    def test_invalid_number_forms_preserve_existing_notes(self):
        existing = self.store.save('', 0, 'existing', 'keep')
        self.write([self.row(1), self.row(2)])
        raw = self.path.read_text()
        for number in ('9' * 100000, '1.0', '1e0', 'NaN', 'Infinity', '-Infinity'):
            with self.subTest(number=number[:20]):
                self.path.write_text(raw.replace('"updated": 0', '"updated": ' + number, 1))
                with self.assertRaisesRegex(NotesError, '^invalid-backup$'):
                    backup.import_notes(self.store, self.path)
                self.assertFalse(self.store.db.in_transaction)
                self.assertEqual(self.store.get(existing['id']), existing)
                self.assertEqual(len(self.store.list()), 1)
        self.write([self.row(1, updated=2**63 - 1)])
        self.assertEqual(backup.import_notes(self.store, self.path), {'added': 1, 'skipped': 0, 'conflicts': 0})
        self.assertEqual(self.store.get(self.row(1)['id'])['updated'], 2**63 - 1)
