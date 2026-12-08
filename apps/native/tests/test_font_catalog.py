import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from apps.native.font_catalog import Favorites, catalog, filtered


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
