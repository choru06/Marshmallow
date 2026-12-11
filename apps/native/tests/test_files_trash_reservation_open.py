"""Private trash reservation failures before a metadata descriptor exists."""
import errno
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from apps.native import files_trash as trash
from apps.native.files_mutations import directory_identity, entry_identity


class TrashReservationOpenTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.source = self.home / 'work.blend'
        self.source.write_bytes(b'original project')
        self.store = trash.TrashStore(self.home / 'private')

    def put(self):
        return self.store.put(str(self.source), entry_identity(self.source.stat()),
                              directory_identity(self.home.stat()))

    def fail_open(self, action):
        real_open = os.open

        def opened(path, flags, *args, **kwargs):
            if path == 'meta.json' and flags & os.O_CREAT:
                action(kwargs['dir_fd'])
                raise OSError(errno.ENOSPC, 'injected metadata creation failure')
            return real_open(path, flags, *args, **kwargs)

        before = len(os.listdir('/proc/self/fd'))
        with patch.object(os, 'open', side_effect=opened):
            with self.assertRaises(OSError) as failure:
                self.put()
        self.assertEqual(failure.exception.errno, errno.ENOSPC)
        self.assertEqual(len(os.listdir('/proc/self/fd')), before)
        self.assertEqual(self.source.read_bytes(), b'original project')

    def test_repeated_metadata_open_failure_does_not_spend_capacity(self):
        with patch.object(trash, 'MAX_ITEMS', 2):
            for _ in range(4):
                self.fail_open(lambda fd: None)
                self.assertEqual(self.store.list(), ([], 0))
            self.assertEqual(self.put(), 'moved')
            rows, skipped = self.store.list()
            self.assertEqual((len(rows), skipped), (1, 0))
            self.assertEqual(self.store.restore(rows[0]), 'restored')
        self.assertEqual(self.source.read_bytes(), b'original project')
        self.assertEqual(self.store.list(), ([], 0))

    def test_foreign_entries_are_not_removed(self):
        def replace(fd):
            path = Path(os.readlink(f'/proc/self/fd/{fd}'))
            (path / 'payload').write_bytes(b'other project')
            (path / 'meta.json').write_bytes(b'other metadata')
        self.fail_open(replace)
        item, = self.store.path.iterdir()
        self.assertEqual((item / 'payload').read_bytes(), b'other project')
        self.assertEqual((item / 'meta.json').read_bytes(), b'other metadata')

    def test_replaced_empty_directory_is_not_removed(self):
        retired = self.home / 'retired'

        def replace(fd):
            path = Path(os.readlink(f'/proc/self/fd/{fd}'))
            path.rename(retired)
            path.mkdir(mode=0o700)
        self.fail_open(replace)
        item, = self.store.path.iterdir()
        self.assertTrue(item.is_dir())
        self.assertTrue(retired.is_dir())
        self.assertNotEqual(item.stat().st_ino, retired.stat().st_ino)
