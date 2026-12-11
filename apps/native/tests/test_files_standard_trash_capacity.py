"""Keep the bounded standard trash readable after successful publication."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from apps.native import files_standard_trash as trash
from apps.native.files_mutations import directory_identity, entry_identity


class StandardTrashCapacityTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name) / 'home'
        self.home.mkdir()
        self.store = trash.StandardTrashStore(home=self.home, data_home=self.home / 'data')
        self.info = self.store.path / 'info'
        self.files = self.store.path / 'files'
        self.info.mkdir(parents=True, mode=0o700)
        self.store.path.chmod(0o700)
        self.files.mkdir(mode=0o700)

    def source(self, name):
        path = self.home / name
        path.write_bytes(name.encode('ascii'))
        return path

    def put(self, path):
        return self.store.put(str(path), entry_identity(path.stat()), directory_identity(self.home.stat()))

    def test_full_scan_budget_preserves_source_and_existing_recovery(self):
        first = self.source('first')
        self.assertEqual(self.put(first), 'moved')
        (self.info / 'foreign.trashinfo').write_bytes(b'foreign')
        (self.info / 'unrelated').write_bytes(b'unrelated')
        second = self.source('second')
        with patch.object(trash, 'MAX_SCAN', 3):
            before = self.store.list()
            self.assertEqual(len(before[0]), 1)
            with self.assertRaisesRegex(ValueError, 'scan limit'):
                self.put(second)
            self.assertEqual(second.read_bytes(), b'second')
            self.assertEqual(self.store.list(), before)
            self.assertEqual(self.store.restore(before[0][0]), 'restored')
        self.assertEqual(first.read_bytes(), b'first')
        self.assertEqual((self.info / 'foreign.trashinfo').read_bytes(), b'foreign')
        self.assertEqual((self.info / 'unrelated').read_bytes(), b'unrelated')

    def test_last_available_slot_is_usable_and_restorable(self):
        (self.info / 'foreign.trashinfo').touch()
        source = self.source('last')
        with patch.object(trash, 'MAX_SCAN', 2):
            self.assertEqual(self.put(source), 'moved')
            rows, skipped = self.store.list()
            self.assertEqual((len(rows), skipped), (1, 0))
            self.assertEqual(self.store.restore(rows[0]), 'restored')
        self.assertEqual(source.read_bytes(), b'last')

    def test_foreign_growth_during_reservation_prevents_rename(self):
        (self.info / 'foreign.trashinfo').touch()
        source = self.source('pending')
        reserve = self.store._reserve

        def grow(files, info):
            result = reserve(files, info)
            (self.info / 'concurrent.trashinfo').write_bytes(b'concurrent')
            return result

        with patch.object(trash, 'MAX_SCAN', 2), patch.object(self.store, '_reserve', side_effect=grow):
            with self.assertRaisesRegex(ValueError, 'scan limit'):
                self.put(source)
            self.assertEqual(source.read_bytes(), b'pending')
            self.assertEqual(self.store.list(), ([], 0))
        self.assertEqual(sorted(p.name for p in self.info.iterdir()), ['concurrent.trashinfo', 'foreign.trashinfo'])
        self.assertEqual(list(self.files.iterdir()), [])
        self.assertEqual((self.info / 'concurrent.trashinfo').read_bytes(), b'concurrent')

    def test_real_scan_limit_rejects_additional_record(self):
        for index in range(trash.MAX_SCAN - 1):
            (self.info / f'foreign-{index}.trashinfo').touch()
        first = self.source('first')
        second = self.source('second')
        self.assertEqual(self.put(first), 'moved')
        rows, skipped = self.store.list()
        self.assertEqual((len(rows), skipped), (1, 0))
        with self.assertRaisesRegex(ValueError, 'scan limit'):
            self.put(second)
        self.assertEqual(second.read_bytes(), b'second')
        self.assertEqual(self.store.list(), (rows, skipped))
        self.assertEqual(self.store.restore(rows[0]), 'restored')
        self.assertEqual(first.read_bytes(), b'first')


if __name__ == '__main__':
    unittest.main()
