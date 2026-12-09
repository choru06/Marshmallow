"""Shared bounded metadata reads and stale trash listing observations."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import quote

from apps.native import files_trash as private
from apps.native import files_standard_trash as standard
from apps.native.files_mutations import directory_identity, entry_identity


class TrashObservationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.source = self.home / '작업.blend'
        self.source.write_bytes(b'project')
        self.private = private.TrashStore(self.home / 'private')
        self.private.path.mkdir(mode=0o700)
        key = 'a' * 32
        self.item = self.private.path / key
        self.item.mkdir(mode=0o700)
        payload = self.item / 'payload'
        payload.write_bytes(b'project')
        self.meta = self.item / 'meta.json'
        self.meta.write_text(json.dumps({'v': 1, 'path': str(self.source),
            'parent': directory_identity(self.home.stat()), 'identity': entry_identity(payload.stat()), 'time': 1}))
        self.meta.chmod(0o600)
        self.standard = standard.StandardTrashStore(self.home, self.home / 'data')
        self.standard.path.mkdir(mode=0o700, parents=True)
        for name in ('info', 'files'):
            (self.standard.path / name).mkdir(mode=0o700)
        key = 'mallow-' + key
        payload = self.standard.path / 'files' / key
        payload.write_bytes(b'project')
        self.info = self.standard.path / 'info' / (key + '.trashinfo')
        self.info.write_text('[Trash Info]\nPath=' + quote(str(self.source), safe='/')
            + '\nDeletionDate=2026-01-01T00:00:00\nX-Marshmallow-Parent='
            + ':'.join(map(str, directory_identity(self.home.stat()))) + '\nX-Marshmallow-Identity='
            + ':'.join(map(str, entry_identity(payload.stat())[:-1])) + '\n')
        self.info.chmod(0o600)

    def stores(self):
        return ((self.private, self.meta), (self.standard, self.info))

    def test_small_record_read_uses_observed_size(self):
        real = os.fdopen
        for store, path in self.stores():
            with self.subTest(store=type(store).__name__):
                sizes = []
                class Stream:
                    def __init__(self, *args, **kwargs):
                        self.stream = real(*args, **kwargs)
                    def __enter__(self):
                        self.stream.__enter__()
                        return self
                    def __exit__(self, *args):
                        return self.stream.__exit__(*args)
                    def read(self, count):
                        sizes.append(count)
                        return self.stream.read(count)
                with patch.object(os, 'fdopen', Stream):
                    rows, skipped = store.list()
                self.assertEqual((len(rows), skipped), (1, 0))
                self.assertEqual(sizes, [path.stat().st_size + 1])

    def test_fdopen_failure_does_not_leak_read_descriptor(self):
        for store, _ in self.stores():
            with self.subTest(store=type(store).__name__):
                before = len(os.listdir('/proc/self/fd'))
                with patch.object(os, 'fdopen', side_effect=OSError('failed wrapper')):
                    self.assertEqual(store.list(), ([], 1))
                self.assertEqual(len(os.listdir('/proc/self/fd')), before)

    def test_metadata_shrink_or_growth_during_read_is_not_accepted(self):
        real = os.fdopen
        for store, _ in self.stores():
            with self.subTest(store=type(store).__name__):
                class Stream:
                    def __init__(self, *args, **kwargs):
                        self.stream = real(*args, **kwargs)
                    def __enter__(self):
                        self.stream.__enter__()
                        return self
                    def __exit__(self, *args):
                        return self.stream.__exit__(*args)
                    def read(self, count):
                        # Extra trailing whitespace is valid to both parsers.
                        return self.stream.read(count) + b' '
                with patch.object(os, 'fdopen', Stream):
                    self.assertEqual(store.list(), ([], 1))

    def test_private_root_replacement_during_list_rejects_stale_rows(self):
        read = self.private._record
        def replace(*args):
            result = read(*args)
            self.private.path.rename(self.home / 'retired')
            self.private.path.mkdir(mode=0o700)
            return result
        with patch.object(self.private, '_record', side_effect=replace), self.assertRaises(ValueError):
            self.private.list()
        self.assertEqual(self.private.list(), ([], 0))

    def test_private_item_replacement_during_list_skips_old_row(self):
        read = self.private._record
        def replace(*args):
            result = read(*args)
            self.item.rename(self.home / 'retired-item')
            self.item.mkdir(mode=0o700)
            return result
        with patch.object(self.private, '_record', side_effect=replace):
            self.assertEqual(self.private.list(), ([], 1))

    def test_standard_disappearing_root_is_not_an_empty_store(self):
        read = self.standard._record
        def replace(*args):
            result = read(*args)
            self.standard.path.rename(self.home / 'retired-standard')
            return result
        with patch.object(self.standard, '_record', side_effect=replace), self.assertRaises(ValueError):
            self.standard.list()
        self.assertEqual(self.standard.list(), ([], 0))
