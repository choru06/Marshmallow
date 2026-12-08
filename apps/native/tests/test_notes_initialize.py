"""Existing notes should open without competing for SQLite's writer lock."""
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from apps.native.notes_store import NotesError, NotesStore, SCHEMA, SCHEMA_V2, SCHEMA_V3


class NotesInitializeTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / 'notes.sqlite3'

    def create_version(self, version, schema):
        self.path.touch(mode=0o600)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute(schema)
            db.execute(f'PRAGMA user_version={version}')
            db.execute('INSERT INTO notes (id,title,body,revision,updated,trashed) VALUES (?,?,?,?,?,?)',
                       ('a' * 32, '제목', 'saved', 1, 1, 0))

    def test_current_schema_opens_during_uncommitted_writer(self):
        for journal in ('delete', 'wal'):
            with self.subTest(journal=journal):
                self.path = self.path.with_name(journal + '.sqlite3')
                self.create_version(3, SCHEMA_V3)
                with closing(sqlite3.connect(self.path, isolation_level=None)) as writer:
                    self.assertEqual(writer.execute(f'PRAGMA journal_mode={journal}').fetchone()[0], journal)
                    writer.execute('BEGIN IMMEDIATE')
                    writer.execute("UPDATE notes SET body='uncommitted'")
                    try:
                        with closing(NotesStore(self.path)) as reader:
                            self.assertFalse(reader.db.in_transaction)
                            self.assertEqual(reader.db.execute('SELECT body FROM notes').fetchone()[0], 'saved')
                            writer.execute('COMMIT')
                            self.assertEqual(reader.db.execute('SELECT body FROM notes').fetchone()[0], 'uncommitted')
                    finally:
                        if writer.in_transaction:
                            writer.execute('ROLLBACK')

    def test_reopening_current_schema_does_not_commit_a_write(self):
        self.create_version(3, SCHEMA_V3)
        original = self.path.read_bytes()
        with closing(sqlite3.connect(self.path)) as observer:
            version = observer.execute('PRAGMA data_version').fetchone()[0]
            for _ in range(3):
                with closing(NotesStore(self.path)) as store:
                    self.assertFalse(store.db.in_transaction)
                    self.assertEqual(store.db.execute('PRAGMA user_version').fetchone()[0], 3)
                self.assertEqual(observer.execute('PRAGMA data_version').fetchone()[0], version)
        self.assertEqual(self.path.read_bytes(), original)

    def test_legacy_migration_still_needs_writer_lock_and_preserves_data(self):
        for version, schema in ((1, SCHEMA), (2, SCHEMA_V2)):
            with self.subTest(version=version):
                self.path = self.path.with_name(f'v{version}.sqlite3')
                self.create_version(version, schema)
                with closing(sqlite3.connect(self.path, isolation_level=None)) as writer:
                    writer.execute('BEGIN IMMEDIATE')
                    try:
                        with self.assertRaises(sqlite3.OperationalError):
                            NotesStore(self.path)
                        self.assertEqual(writer.execute('PRAGMA user_version').fetchone()[0], version)
                    finally:
                        writer.execute('ROLLBACK')
                with closing(NotesStore(self.path)) as store:
                    self.assertEqual(store.db.execute('PRAGMA user_version').fetchone()[0], 3)
                    self.assertEqual(tuple(store.db.execute('SELECT title,body,pinned,tags FROM notes').fetchone()),
                                     ('제목', 'saved', 0, ''))

    def test_migration_completed_by_another_window_is_not_repeated(self):
        self.create_version(1, SCHEMA)
        connect = sqlite3.connect
        migrated = []
        path = self.path
        statements = []

        class InterleavedConnection(sqlite3.Connection):
            def execute(self, sql, parameters=()):
                statements.append(sql)
                result = super().execute(sql, parameters)
                if sql == 'COMMIT' and not migrated:
                    # A different window completes migration after our read
                    # transaction, before we can acquire the writer lock.
                    with closing(connect(path)) as other, other:
                        other.execute("BEGIN IMMEDIATE")
                        other.execute('ALTER TABLE notes ADD COLUMN pinned INTEGER NOT NULL DEFAULT 0 CHECK(pinned IN (0,1))')
                        other.execute("ALTER TABLE notes ADD COLUMN tags TEXT NOT NULL DEFAULT '' CHECK(length(tags)<=206)")
                        other.execute('PRAGMA user_version=3')
                    migrated.append(True)
                return result

        with patch('apps.native.notes_store.sqlite3.connect',
                   side_effect=lambda *a, **kw: connect(*a, **kw, factory=InterleavedConnection)):
            with closing(NotesStore(path)) as store:
                self.assertEqual(store.db.execute('PRAGMA user_version').fetchone()[0], 3)
                self.assertEqual(store.db.execute('SELECT body FROM notes').fetchone()[0], 'saved')
        self.assertEqual(migrated, [True])
        self.assertFalse(any(sql.startswith('ALTER TABLE') or sql == 'PRAGMA user_version=3' for sql in statements))

    def test_current_schema_with_unexpected_objects_is_rejected(self):
        self.create_version(3, SCHEMA_V3)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('CREATE TABLE unexpected (value TEXT)')
        before = self.path.read_bytes()
        with self.assertRaisesRegex(NotesError, 'unsupported-schema'):
            NotesStore(self.path)
        self.assertEqual(self.path.read_bytes(), before)

    def test_new_database_and_unknown_version(self):
        with closing(NotesStore(self.path)) as store:
            self.assertEqual(store.db.execute('PRAGMA user_version').fetchone()[0], 3)
            self.assertEqual(store.db.execute('SELECT count(*) FROM notes').fetchone()[0], 0)
            store.db.execute('PRAGMA user_version=42')
        before = self.path.read_bytes()
        with self.assertRaisesRegex(NotesError, 'unsupported-schema'):
            NotesStore(self.path)
        self.assertEqual(self.path.read_bytes(), before)

    def test_sqlite_lookalike_objects_rejected_before_open_or_migration(self):
        for version, schema in ((1, SCHEMA), (2, SCHEMA_V2), (3, SCHEMA_V3)):
            for kind, sql in (
                ('table', 'CREATE TABLE sqliteX (value TEXT)'),
                ('trigger', "CREATE TRIGGER sqliteX AFTER UPDATE ON notes BEGIN DELETE FROM notes; END"),
            ):
                with self.subTest(version=version, kind=kind):
                    self.path = self.path.with_name(f'v{version}-{kind}.sqlite3')
                    self.create_version(version, schema)
                    with closing(sqlite3.connect(self.path)) as db, db:
                        db.execute(sql)
                    before = self.path.read_bytes()
                    with self.assertRaisesRegex(NotesError, 'unsupported-schema'), closing(NotesStore(self.path)):
                        pass
                    self.assertEqual(self.path.read_bytes(), before)
                    with closing(sqlite3.connect(self.path)) as db:
                        self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0], version)
                        self.assertEqual(db.execute('SELECT body FROM notes').fetchone()[0], 'saved')
