import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from apps.native.font_catalog import Favorites, FontSearchIndex, catalog, filtered, key, SCHEMA


class FontCatalogTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'private/favorites.sqlite3'
        self.store = Favorites(self.path)
        self.addCleanup(self.store.close)

    def test_catalog_and_bound(self):
        with patch('apps.native.font_catalog.MAX_FAMILIES', 2):
            self.assertEqual(catalog(['Beta', 'Alpha', 'Beta', 'Gamma', '', 'x\n']), (['Alpha', 'Beta'], True))

    def test_normalized_search_and_favorites(self):
        names = ['Noto Sans 한글', 'Noto Serif', 'Other']
        result = filtered(names, {'Noto Sans 한글'}, '한글 NOTO', True)
        self.assertEqual(result, [{'family': names[0], 'favorite': True}])
        self.assertEqual(len(filtered(names, set(), 'noto', False)), 2)
        with self.assertRaises(ValueError):
            filtered(names, set(), 'x'*121, False)

    def test_search_index_matches_reference_and_keeps_favorites_live(self):
        names = ['Noto Sans 한글', 'Noto Serif', 'Café', 'CAFE', 'Straße', 'Other']
        index = FontSearchIndex(names)
        for favorites in ({names[0]}, {names[2], names[4]}, set()):
            for query in ('', '  ', 'noto', '한글 NOTO', 'cafe\u0301', 'STRASSE', 'absent'):
                for only_favorites in (False, True):
                    self.assertEqual(index.filter(favorites, query, only_favorites),
                                     filtered(names, favorites, query, only_favorites))
        for query, only_favorites in ((None, False), ('x' * 121, False), ('x', 1)):
            with self.assertRaises(ValueError):
                index.filter(set(), query, only_favorites)

    def test_index_is_lazy_and_normalizes_once_per_generation(self):
        names = ['Noto Sans', '한글', 'Café']
        index = FontSearchIndex(names)
        with patch('apps.native.font_catalog.key', wraps=key) as normalize:
            index.filter(set(), '', False)
            self.assertIsNone(index._normalized)
            index.filter({'한글'}, '한', True)
            self.assertIsNone(index._normalized)
            normalize.reset_mock()
            index.filter(set(), 'noto', False)
            # The sparse favorite query already normalized one family.
            self.assertEqual(normalize.call_count, len(names))
            normalize.reset_mock()
            index.filter(set(), '한', False)
            index.filter(set(), 'cafe', False)
            self.assertEqual(normalize.call_count, 2)
        names.append('New Family')
        self.assertEqual(index.filter(set(), 'new', False), [])
        self.assertEqual(FontSearchIndex(names).filter(set(), 'new', False),
                         [{'family': 'New Family', 'favorite': False}])

    def test_narrowing_reuses_only_logically_implied_candidates(self):
        names = [f'Other {i}' for i in range(4090)] + [
            'Noto Sans', 'Noto Serif', 'Noto Mono', 'Café', '한글', 'Straße']
        index = FontSearchIndex(names)
        for query in ('noto', 'noto s', 's noto', 'noto', 'noto missing',
                      'noto', 'cafe\u0301', '한글', 'STRASSE', '', 'noto s'):
            for favorites in ({'Noto Sans'}, {'Noto Serif'}, set()):
                for only in (False, True):
                    self.assertEqual(index.filter(favorites, query, only),
                                     filtered(names, favorites, query, only))

        class Counted(str):
            reads = 0

            def __contains__(self, term):
                Counted.reads += 1
                return super().__contains__(term)

        with patch('apps.native.font_catalog.key', side_effect=lambda value:
                   Counted(key(value)) if value in names else key(value)):
            index = FontSearchIndex(names)
            index.filter(set(), 'noto', False)
            Counted.reads = 0
            self.assertEqual(index.filter({'Noto Sans'}, 'noto s', False), [
                {'family': 'Noto Sans', 'favorite': True},
                {'family': 'Noto Serif', 'favorite': False}])
            self.assertLessEqual(Counted.reads, 6)
            Counted.reads = 0
            self.assertEqual(index.filter({'Noto Serif'}, 'noto s', False), [
                {'family': 'Noto Sans', 'favorite': False},
                {'family': 'Noto Serif', 'favorite': True}])
            self.assertEqual(Counted.reads, 0)

    def test_concurrent_persistence_and_idempotence(self):
        second = Favorites(self.path)
        self.addCleanup(second.close)
        self.store.set('Alpha', True)
        second.set('Beta', True)
        second.set('Alpha', True)
        self.assertEqual(self.store.names(), {'Alpha', 'Beta'})
        self.store.set('Alpha', False)
        self.assertEqual(second.names(), {'Beta'})

    def test_limit_and_rollback(self):
        with patch('apps.native.font_catalog.MAX_FAVORITES', 1):
            self.store.set('Alpha', True)
            with self.assertRaisesRegex(ValueError, 'favorite-limit'):
                self.store.set('Beta', True)
            self.assertEqual(self.store.names(), {'Alpha'})
        with self.assertRaises(ValueError):
            self.store.set('x\n', True)

    def test_reject_unknown_schema_and_symlink(self):
        unknown = self.path.parent / 'other.sqlite3'
        db = sqlite3.connect(unknown)
        db.execute('CREATE TABLE unrelated(x)')
        db.close()
        unknown.chmod(0o600)
        with self.assertRaisesRegex(ValueError, 'unsupported-schema'):
            Favorites(unknown)
        link = self.path.parent / 'link.sqlite3'
        link.symlink_to(self.path)
        with self.assertRaises(ValueError):
            Favorites(link)

    def test_open_existing_store_during_reserved_writer_lock(self):
        self.store.set('Alpha', True)
        self.store.db.execute('BEGIN IMMEDIATE')
        try:
            self.store.db.execute("INSERT INTO favorites VALUES ('Beta')")
            second = Favorites(self.path)
            try:
                self.assertFalse(second.db.in_transaction)
                self.assertEqual(second.names(), {'Alpha'})
                self.store.db.execute('COMMIT')
                self.assertEqual(second.names(), {'Alpha', 'Beta'})
            finally:
                second.close()
        finally:
            if self.store.db.in_transaction:
                self.store.db.execute('ROLLBACK')

    def test_foreign_schema_with_sqlite_like_prefix_is_not_ignored(self):
        for initialized in (False, True):
            with self.subTest(initialized=initialized):
                path = self.path.parent / f'foreign-{initialized}.sqlite3'
                if initialized:
                    Favorites(path).close()
                db = sqlite3.connect(path)
                db.execute('CREATE TABLE sqliteXforeign(value TEXT)')
                db.execute("INSERT INTO sqliteXforeign VALUES ('keep')")
                db.commit()
                db.close()
                path.chmod(0o600)
                with self.assertRaisesRegex(ValueError, 'unsupported-schema'):
                    Favorites(path)
                db = sqlite3.connect(path)
                try:
                    self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0], int(initialized))
                    self.assertEqual(db.execute('SELECT value FROM sqliteXforeign').fetchall(), [('keep',)])
                finally:
                    db.close()

    def test_concurrent_initialization(self):
        from concurrent.futures import ThreadPoolExecutor

        path = self.path.parent / 'new.sqlite3'

        def create():
            store = Favorites(path)
            try:
                return store.names()
            finally:
                store.close()

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(create) for _ in range(2)]
            self.assertEqual([future.result() for future in futures], [set(), set()])

    def test_oversized_sqlite_value_rejected_before_python_materialization(self):
        # Inject an invalid row through a separate writer, bypassing app limits.
        from apps.native.font_catalog import MAX_FAVORITE_ROW_BYTES
        self.assertEqual(self.store.db.getlimit(sqlite3.SQLITE_LIMIT_LENGTH), MAX_FAVORITE_ROW_BYTES)
        db = sqlite3.connect(self.path)
        try:
            db.execute('INSERT INTO favorites VALUES (?)', ('x' * (1024*1024),))
            db.commit()
            with self.assertRaisesRegex(ValueError, 'invalid-favorites') as error:
                self.store.names()
            self.assertIsInstance(error.exception.__cause__, sqlite3.DataError)
            with self.assertRaisesRegex(ValueError, 'invalid-favorites'):
                self.store.set('valid', True)
            self.assertFalse(self.store.db.in_transaction)
            self.assertEqual(db.execute('SELECT count(*) FROM favorites').fetchone()[0], 1)
        finally:
            db.close()

    def test_maximum_utf8_name_is_still_valid(self):
        name = '😀' * 256
        self.store.set(name, True)
        self.assertEqual(self.store.names(), {name})

    def test_replaced_db_permanently_retires_connection(self):
        self.store.set('old', True)
        retired = self.path.with_name('retired')
        self.path.rename(retired)
        replacement = Favorites(self.path)
        try:
            replacement.set('new', True)
            with self.assertRaisesRegex(ValueError, 'unsafe-storage'):
                self.store.names()
            with self.assertRaisesRegex(ValueError, 'unsafe-storage'):
                self.store.set('unexpected', True)
            self.assertEqual(replacement.names(), {'new'})
        finally:
            replacement.close()
        self.path.unlink()
        retired.rename(self.path)
        with self.assertRaisesRegex(ValueError, 'unsafe-storage'):
            self.store.names()
        fresh = Favorites(self.path)
        try:
            self.assertEqual(fresh.names(), {'old'})
        finally:
            fresh.close()

    def test_replaced_parent_is_not_an_approved_store(self):
        self.store.set('old', True)
        self.path.parent.rename(Path(self.tmp.name) / 'retired')
        replacement = Favorites(self.path)
        try:
            replacement.set('new', True)
            with self.assertRaisesRegex(ValueError, 'unsafe-storage'):
                self.store.set('unexpected', True)
            self.assertEqual(replacement.names(), {'new'})
        finally:
            replacement.close()

    def test_permission_regression_permanently_retires_connection(self):
        self.path.chmod(0o644)
        with self.assertRaisesRegex(ValueError, 'unsafe-storage'):
            self.store.names()
        self.path.chmod(0o600)
        with self.assertRaisesRegex(ValueError, 'unsafe-storage'):
            self.store.names()


class CommitBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'private/favorites.sqlite3'
        self.store = Favorites(self.path)
        self.addCleanup(self.store.close)

    def replacement_after_commit(self, connection, path, *, when=1, real_connect=sqlite3.connect):
        retired = path.with_name(path.name + '.retired')
        commits = 0

        class Connection:
            def __getattr__(self, name):
                return getattr(connection, name)

            def execute(self, sql, *args):
                nonlocal commits
                result = connection.execute(sql, *args)
                if sql == 'COMMIT':
                    commits += 1
                    if commits == when:
                        path.rename(retired)
                        with real_connect(path) as db:
                            db.execute(SCHEMA)
                            db.execute('PRAGMA user_version=1')
                            db.execute('INSERT INTO favorites VALUES (?)', ('replacement',))
                        db.close()
                        path.chmod(0o600)
                return result

        return Connection(), retired

    def test_postcommit_replacement_is_not_reported_as_success(self):
        self.store.set('old', True)
        self.store.db, retired = self.replacement_after_commit(self.store.db, self.path)
        with self.assertRaisesRegex(ValueError, 'unsafe-storage'):
            self.store.set('new', True)
        self.assertFalse(self.store.db.in_transaction)
        with sqlite3.connect(retired) as db:
            self.assertEqual(set(db.execute('SELECT family FROM favorites')), {('old',), ('new',)})
        db.close()
        replacement = Favorites(self.path)
        self.addCleanup(replacement.close)
        self.assertEqual(replacement.names(), {'replacement'})
        with self.assertRaisesRegex(ValueError, 'unsafe-storage'):
            self.store.set('unexpected', False)
        self.path.unlink()
        retired.rename(self.path)
        with self.assertRaisesRegex(ValueError, 'unsafe-storage'):
            self.store.names()

    def test_open_existing_and_initialize_new_store_recheck_after_commit(self):
        for existing, when in ((True, 1), (False, 2), (False, 1)):
            with self.subTest(existing=existing, when=when):
                path = self.path.with_name(f'open-{existing}-{when}.sqlite3')
                if existing:
                    Favorites(path).close()
                actual = sqlite3.connect
                connections = []

                def connect(*args, **kwargs):
                    db = actual(*args, **kwargs)
                    wrapped, _ = self.replacement_after_commit(db, path, when=when)
                    connections.append(db)
                    self.addCleanup(db.close)
                    return wrapped

                with patch('apps.native.font_catalog.sqlite3.connect', side_effect=connect):
                    with self.assertRaisesRegex(ValueError, 'unsafe-storage'):
                        Favorites(path)
                self.assertEqual(len(connections), 1)
                try:
                    with self.assertRaises(sqlite3.ProgrammingError):
                        connections[0].execute('SELECT 1')
                finally:
                    connections[0].close()
                replacement = Favorites(path)
                try:
                    self.assertEqual(replacement.names(), {'replacement'})
                finally:
                    replacement.close()

    def test_ordinary_commit_and_read_transaction_still_work(self):
        self.store.set('Alpha', True)
        second = Favorites(self.path)
        try:
            self.assertEqual(second.names(), {'Alpha'})
            self.store.set('Alpha', False)
            self.assertEqual(second.names(), set())
            self.assertFalse(self.store.db.in_transaction)
            self.assertFalse(second.db.in_transaction)
        finally:
            second.close()
