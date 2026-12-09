import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from apps.native.board_core import BoardStore, SCHEMAS


class BoardInitializationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'private' / 'boards.sqlite3'

    def test_open_during_reserved_write_and_preserve_foreign_keys(self):
        store = BoardStore(self.path)
        self.addCleanup(store.close)
        store.db.execute("INSERT INTO boards VALUES ('a','original')")
        with store.transaction():
            store.db.execute("UPDATE boards SET name='changed' WHERE id='a'")
            other = BoardStore(self.path)
            try:
                self.assertFalse(other.db.in_transaction)
                self.assertEqual(other.db.execute('SELECT name FROM boards').fetchone()[0], 'original')
                self.assertEqual(other.db.execute('PRAGMA foreign_keys').fetchone()[0], 1)
                self.assertEqual(other.db.execute('PRAGMA trusted_schema').fetchone()[0], 0)
                with self.assertRaises(sqlite3.OperationalError):
                    with other.transaction():
                        pass
            finally:
                other.close()
        self.assertEqual(store.db.execute('SELECT name FROM boards').fetchone()[0], 'changed')

    def test_reject_extra_schema_without_mutating_data(self):
        self.path.parent.mkdir(mode=0o700)
        for version in (0, 1):
            for object_sql in ('CREATE TABLE sqliteXforeign(value TEXT)',
                               'CREATE VIEW sqliteXforeign AS SELECT 1 AS value'):
                with self.subTest(version=version, sql=object_sql):
                    self.path.unlink(missing_ok=True)
                    if version:
                        BoardStore(self.path).close()
                    db = sqlite3.connect(self.path)
                    try:
                        db.execute(object_sql)
                        if object_sql.startswith('CREATE TABLE'):
                            db.execute("INSERT INTO sqliteXforeign VALUES ('keep')")
                        db.commit()
                        before = db.execute('SELECT type,name,sql FROM sqlite_master ORDER BY name').fetchall()
                    finally:
                        db.close()
                    self.path.chmod(0o600)
                    with self.assertRaisesRegex(ValueError, 'unsupported-schema'):
                        BoardStore(self.path)
                    db = sqlite3.connect(self.path)
                    try:
                        self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0], version)
                        self.assertEqual(db.execute('SELECT type,name,sql FROM sqlite_master ORDER BY name').fetchall(), before)
                        self.assertEqual(db.execute('SELECT value FROM sqliteXforeign').fetchone()[0],
                                         'keep' if object_sql.startswith('CREATE TABLE') else 1)
                    finally:
                        db.close()

    def test_concurrent_creation(self):
        def open_store():
            store = BoardStore(self.path)
            try:
                return (store.db.execute('PRAGMA user_version').fetchone()[0],
                        store.db.execute('SELECT count(*) FROM boards').fetchone()[0],
                        store.db.execute('SELECT count(*) FROM cards').fetchone()[0])
            finally:
                store.close()
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(open_store) for _ in range(2)]
            self.assertEqual([f.result() for f in futures], [(1, 0, 0), (1, 0, 0)])
