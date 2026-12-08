"""Reject corrupted SQLite observations before returning them to the editor."""
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from apps.native import notes_store as notes


class NotesRecordBoundsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / 'notes.sqlite3'
        self.store = notes.NotesStore(self.path)
        self.addCleanup(self.store.close)
        self.note = self.store.save('', 0, 'title', 'body')

    def corrupt(self, column, value):
        with closing(sqlite3.connect(self.path)) as db:
            db.execute('PRAGMA ignore_check_constraints=ON')
            db.execute(f'UPDATE notes SET {column}=? WHERE id=?', (value, self.note['id']))
            db.commit()

    def test_maximum_valid_unicode_record_roundtrip(self):
        title = '😀' * notes.MAX_TITLE
        body = '😀' * notes.MAX_BODY
        tags = ', '.join(chr(0x1f600 + i) * notes.MAX_TAG_LENGTH for i in range(notes.MAX_TAGS))
        saved = self.store.save(self.note['id'], 1, title, body)
        saved = self.store.set_tags(saved['id'], saved['revision'], tags)
        self.assertEqual(self.store.get(saved['id']), saved)
        self.assertEqual(self.store.list(tag=tags.split(', ')[0])[0]['tags'], tags)
        with closing(notes.NotesStore(self.path)) as reopened:
            self.assertEqual(reopened.get(saved['id']), saved)

    def test_oversized_row_rejected_by_sqlite_before_body_normalization(self):
        self.corrupt('body', 'x' * (8 * 1024 * 1024))
        size = self.path.stat().st_size
        with self.assertRaisesRegex(notes.NotesError, 'invalid-content') as error:
            self.store.get(self.note['id'])
        self.assertIsInstance(error.exception.__cause__, sqlite3.DataError)
        with patch.object(self.store, '_body_search_key', side_effect=AssertionError('oversize body normalized')):
            with self.assertRaisesRegex(notes.NotesError, 'invalid-content'):
                self.store.list('missing')
        self.assertFalse(self.store.db.in_transaction)
        self.assertEqual(self.path.stat().st_size, size)
        self.corrupt('body', 'repaired')
        self.assertEqual(self.store.list('repaired')[0]['id'], self.note['id'])

    def test_invalid_body_rejected_without_reading_on_title_only_search(self):
        for value in (b'needle', 'needle\0hidden', 'x' * (notes.MAX_BODY + 1)):
            with self.subTest(value_type=type(value), length=len(value)):
                self.corrupt('body', value)
                self.assertEqual(self.store.list('title')[0]['id'], self.note['id'])
                with self.assertRaisesRegex(notes.NotesError, 'invalid-content'):
                    self.store.get(self.note['id'])
                with self.assertRaisesRegex(notes.NotesError, 'invalid-content'):
                    self.store.list('needle')
                self.assertFalse(self.store.db.in_transaction)
                self.assertEqual(self.store._search_cache, {})
        self.corrupt('body', 'needle')
        self.assertEqual(self.store.list('needle')[0]['id'], self.note['id'])

    def test_corrupt_metadata_not_returned_or_used_for_sorting(self):
        for column, value in (('title', b'bytes'), ('title', 'line\nbreak'), ('title', 'x\0hidden'),
                              ('title', 'x' * (notes.MAX_TITLE + 1)), ('tags', 'Work, work'),
                              ('tags', 'x\0hidden'), ('tags', b'blob'), ('revision', 2**53),
                              ('revision', 1.5), ('updated', -1), ('pinned', 2)):
            with self.subTest(column=column, value=value):
                self.corrupt(column, value)
                try:
                    with self.assertRaisesRegex(notes.NotesError, 'invalid-content'):
                        self.store.get(self.note['id'])
                    with self.assertRaisesRegex(notes.NotesError, 'invalid-content'):
                        self.store.list(sort='title')
                    self.assertFalse(self.store.db.in_transaction)
                finally:
                    self.corrupt(column, self.note[column])
        self.assertEqual(self.store.get(self.note['id']), self.note)

    def test_corrupt_id_and_trash_state_are_rejected_when_observed(self):
        self.corrupt('trashed', 2)
        with self.assertRaisesRegex(notes.NotesError, 'invalid-content'):
            self.store.get(self.note['id'])
        self.corrupt('trashed', 0)
        self.corrupt('id', 'invalid')
        with self.assertRaisesRegex(notes.NotesError, 'invalid-content'):
            self.store.list()

    def test_metadata_validation_stops_before_materializing_remaining_rows(self):
        self.store.save('', 0, 'second', 'keep')
        self.store.save('', 0, 'third', 'keep')
        self.corrupt('updated', 2**63 - 1)
        self.corrupt('title', 'invalid\n')
        observed = []
        def row_factory(cursor, row):
            if len(row) == 7:
                observed.append(row[0])
            return sqlite3.Row(cursor, row)
        self.store.db.row_factory = row_factory
        with self.assertRaisesRegex(notes.NotesError, 'invalid-content'):
            self.store.list()
        self.assertEqual(observed, [self.note['id']])
        self.assertFalse(self.store.db.in_transaction)

    def test_metadata_only_list_reuses_tag_validation_and_never_reads_bodies(self):
        self.store.set_tags(self.note['id'], 1, 'Work, Café')
        other = self.store.save('', 0, 'other', 'private')
        self.store.set_tags(other['id'], 1, 'Work, Café')
        def authorizer(action, table, column, *_):
            if action == sqlite3.SQLITE_READ and table == 'notes' and column == 'body':
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK
        self.store.db.set_authorizer(authorizer)
        try:
            with patch.object(notes, 'search_key', wraps=notes.search_key) as key:
                self.assertEqual(len(self.store.list(tag='work')), 2)
                self.assertEqual(sum(c.args == ('Work',) for c in key.call_args_list), 1)
        finally:
            self.store.db.set_authorizer(None)

    def test_max_revision_remains_readable(self):
        self.corrupt('revision', notes.MAX_REVISION)
        self.assertEqual(self.store.get(self.note['id'])['revision'], notes.MAX_REVISION)
        self.assertEqual(self.store.list()[0]['revision'], notes.MAX_REVISION)
        with self.assertRaisesRegex(notes.NotesError, 'invalid-revision'):
            self.store.save(self.note['id'], notes.MAX_REVISION, 'title', 'body')
