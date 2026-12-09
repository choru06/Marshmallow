"""Limit malformed favorites before allocating unbounded JSON containers."""
import json
from pathlib import Path
import tempfile
import tracemalloc
import unittest
from unittest.mock import patch

from apps.native import files_places as places


class PlacesStructureTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.root / 'favorites.json'
        self.store = places.PlacesStore(self.path)

    def write(self, raw):
        self.path.write_bytes(raw)
        self.path.chmod(0o600)

    def test_large_invalid_arrays_never_reach_full_decoder(self):
        for raw in (b'{"version":1,"paths":[' + b'0,' * 500000 + b'0]}',
                    b'{"version":1,"paths":[' + b'"x",' * 250000 + b'"x"]}'):
            with self.subTest(size=len(raw)):
                self.write(raw)
                tracemalloc.start()
                try:
                    with self.assertRaises(ValueError):
                        self.store.list()
                    self.assertLess(tracemalloc.get_traced_memory()[1], 3 * 1024 * 1024)
                finally:
                    tracemalloc.stop()
                with patch.object(places.json, 'loads', side_effect=AssertionError('full decode')):
                    with self.assertRaises(ValueError):
                        self.store.set('/new', True)
                self.assertEqual(self.path.read_bytes(), raw)
                self.assertEqual(list(self.root.iterdir()), [self.path])

    def test_deep_and_nested_shapes_rejected_before_full_decoder(self):
        for raw in (b'{"version":1,"paths":' + b'[' * 2000 + b'0' + b']' * 2000 + b'}',
                    b'{"version":1,"paths":[{}]}', b'{"version":1,"paths":[[]]}'):
            self.write(raw)
            with self.subTest(raw=raw[:80]), patch.object(places.json, 'loads', side_effect=AssertionError('full decode')):
                with self.assertRaises(ValueError):
                    self.store.list()
            self.assertEqual(self.path.read_bytes(), raw)

    def test_maximum_count_unicode_escapes_and_field_order(self):
        paths = ['/' + str(i) + '/' + '한글😀"[]{}\\\t\n' * 220 for i in range(32)]
        for ascii_only in (True, False):
            self.write(json.dumps({'paths': paths, 'version': 1}, ensure_ascii=ascii_only).encode())
            self.assertEqual(self.store.list(), paths)
            self.assertEqual(self.store.set(paths[0], True), paths)
        self.write(json.dumps({'version': 1, 'paths': ['/' + 'a' * 4095]}).encode())
        self.assertEqual(self.store.list(), ['/' + 'a' * 4095])
        self.write(b'{"version":1,"paths":[]}')
        self.assertEqual(self.store.list(), [])
        self.assertEqual(self.store.set('/new', True), ['/new'])

    def test_existing_duplicate_key_contract(self):
        self.write(b'{"version":1,"paths":["/a"],"paths":[]}')
        with self.assertRaisesRegex(ValueError, 'duplicate favorites key'):
            self.store.list()
