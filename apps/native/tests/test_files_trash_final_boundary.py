"""Recovery receipts must survive the last filesystem sync, not just rename."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from apps.native.files_mutations import entry_identity, directory_identity
from apps.native.files_trash import TrashStore
from apps.native.files_standard_trash import StandardTrashStore


class TrashFinalBoundaryTests(unittest.TestCase):
    def make_store(self, backend):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        home = Path(temporary.name)
        folder = home / 'source'
        folder.mkdir()
        source = folder / '작업.blend'
        source.write_bytes(b'model')
        store = (TrashStore(home / 'vault') if backend == 'private'
                 else StandardTrashStore(home=home, data_home=home / 'data'))
        return home, source, store

    @staticmethod
    def put(store, source):
        return store.put(str(source), entry_identity(source.stat()),
                         directory_identity(source.parent.stat()))

    def test_private_metadata_missing_after_move(self):
        self.metadata_race('missing')

    def test_private_metadata_replaced_after_move(self):
        self.metadata_race('replaced')

    def test_private_metadata_edited_after_move(self):
        self.metadata_race('edited')

    def metadata_race(self, kind):
        home, source, store = self.make_store('private')
        sync = os.fsync
        changed = []

        def race(fd):
            sync(fd)
            if changed:
                return
            payloads = list(store.path.glob('*/payload'))
            if not payloads:
                return
            meta = payloads[0].with_name('meta.json')
            changed.append(meta)
            if kind in ('missing', 'replaced'):
                meta.rename(home / 'saved-meta')
            if kind in ('replaced', 'edited'):
                meta.write_bytes(b'foreign')

        with patch.object(os, 'fsync', side_effect=race):
            self.assertEqual(self.put(store, source), 'moved-unconfirmed')
        self.assertEqual(len(changed), 1)
        self.assertFalse(source.exists())
        self.assertEqual(changed[0].with_name('payload').read_bytes(), b'model')
        if kind != 'missing':
            self.assertEqual(changed[0].read_bytes(), b'foreign')
        self.assertEqual(store.list(), ([], 1))

    def test_private_parent_replaced_during_final_cleanup(self):
        self.restore_race('private', 'parent')

    def test_standard_parent_replaced_during_final_cleanup(self):
        self.restore_race('standard', 'parent')

    def test_private_restored_content_edited_during_final_cleanup(self):
        self.restore_race('private', 'content')

    def test_standard_restored_content_edited_during_final_cleanup(self):
        self.restore_race('standard', 'content')

    def test_private_record_reused_during_final_cleanup(self):
        self.restore_race('private', 'reused')

    def test_standard_record_reused_during_final_cleanup(self):
        self.restore_race('standard', 'reused')

    def test_private_root_replaced_during_final_cleanup(self):
        self.restore_race('private', 'root')

    def test_standard_root_replaced_during_final_cleanup(self):
        self.restore_race('standard', 'root')

    def restore_race(self, backend, kind):
        home, source, store = self.make_store(backend)
        self.assertEqual(self.put(store, source), 'moved')
        row, = store.list()[0]
        meta = (store.path / row['id'] / 'meta.json' if backend == 'private'
                else store.path / 'info' / (row['id'] + '.trashinfo'))
        sync = os.fsync
        changed = []
        detached = home / 'detached'

        def race(fd):
            sync(fd)
            # Only the cleanup sync has both the restored file and no metadata.
            if changed or not source.exists() or meta.exists():
                return
            changed.append(True)
            if kind == 'parent':
                source.parent.rename(detached)
                source.parent.mkdir()
                source.write_bytes(b'foreign')
            elif kind == 'content':
                source.write_bytes(b'foreign')
            elif kind == 'reused':
                if backend == 'private':
                    meta.parent.mkdir()
                meta.write_bytes(b'foreign')
            else:
                store.path.rename(detached)
                store.path.mkdir(mode=0o700)

        with patch.object(os, 'fsync', side_effect=race):
            self.assertEqual(store.restore(row), 'restored-unconfirmed')
        self.assertEqual(changed, [True])
        self.assertEqual(source.read_bytes(),
                         b'foreign' if kind in ('parent', 'content') else b'model')
        if kind == 'parent':
            self.assertEqual((detached / source.name).read_bytes(), b'model')
        if kind == 'reused':
            self.assertEqual(meta.read_bytes(), b'foreign')

    def test_normal_round_trip(self):
        for backend in ('private', 'standard'):
            with self.subTest(backend=backend):
                _, source, store = self.make_store(backend)
                self.assertEqual(self.put(store, source), 'moved')
                row, = store.list()[0]
                self.assertEqual(store.restore(row), 'restored')
                self.assertEqual(source.read_bytes(), b'model')
                self.assertEqual(store.list(), ([], 0))
