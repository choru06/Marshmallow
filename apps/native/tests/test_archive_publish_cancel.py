"""Cancellation at ZIP and shared backup publication boundaries."""
from contextlib import contextmanager
import os
from pathlib import Path
import sqlite3
import tempfile
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zipfile

from apps.native import archive_fs, archive_zip, planning_backup


class PublicationCancellationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.dest = self.root / 'dest'
        self.dest.mkdir()
        self.cancel = Event()
        self.source = self.root / 'asset.txt'
        self.source.write_bytes(b'original asset')
        self.before = len(os.listdir('/proc/self/fd'))

    def create(self):
        return archive_zip.create_zip(str(self.source), archive_fs.entry_identity(self.source.stat()),
                                      str(self.dest), archive_fs.directory_identity(self.dest.stat()),
                                      'result.zip', self.cancel)

    def extract(self, source):
        return archive_zip.extract_zip(str(source), archive_fs.entry_identity(source.stat()),
                                       str(self.dest), archive_fs.directory_identity(self.dest.stat()),
                                       'unpacked', self.cancel)

    def make_zip(self):
        source = self.root / 'input.zip'
        with zipfile.ZipFile(source, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr('asset.txt', self.source.read_bytes())
        return source

    @contextmanager
    def cancel_on_stat(self, matches):
        real_stat = os.stat
        fired = []

        def observe(path, *args, **kwargs):
            info = real_stat(path, *args, **kwargs)
            if not fired and kwargs.get('dir_fd') is not None and matches(path):
                fired.append(True)
                self.cancel.set()
            return info

        with patch.object(os, 'stat', side_effect=observe):
            yield
        self.assertEqual(fired, [True])

    @contextmanager
    def cancel_after_link(self):
        real_link = os.link

        def publish(*args, **kwargs):
            real_link(*args, **kwargs)
            self.cancel.set()

        with patch.object(os, 'link', side_effect=publish):
            yield
        self.assertTrue(self.cancel.is_set())

    def assert_clean(self, names=()):
        self.assertEqual(sorted(p.name for p in self.dest.iterdir()), sorted(names))
        self.assertEqual(self.source.read_bytes(), b'original asset')
        self.assertEqual(len(os.listdir('/proc/self/fd')), self.before)

    def test_zip_creation_cancel_during_final_staging_stat(self):
        with self.cancel_on_stat(lambda path: str(path).startswith('.mallow-zip-')):
            with self.assertRaises(archive_fs.CopyCancelled):
                self.create()
        self.assert_clean()

    def test_zip_creation_cancel_after_link_keeps_valid_archive(self):
        with self.cancel_after_link():
            self.assertTrue(self.create())
        with zipfile.ZipFile(self.dest / 'result.zip') as archive:
            self.assertEqual(archive.read('asset.txt'), b'original asset')
        self.assert_clean(('result.zip',))

    def test_zip_extraction_cancel_during_final_staging_stat(self):
        source = self.make_zip()
        before = source.read_bytes()
        # The newly merged ownership guard stats the staged root before
        # manifest construction too. Inject only after the final scan.
        observed = False
        plan = archive_zip._plan

        def observe(*args, **kwargs):
            nonlocal observed
            result = plan(*args, **kwargs)
            if args[3] is self.cancel:
                observed = True
            return result

        with patch.object(archive_zip, '_plan', side_effect=observe), \
                self.cancel_on_stat(lambda path: observed and path == 'unpacked'):
            with self.assertRaises(archive_fs.CopyCancelled):
                self.extract(source)
        self.assertEqual(source.read_bytes(), before)
        self.assert_clean()

    def test_zip_extraction_cancel_during_rename_preparation(self):
        source = self.make_zip()
        real_cdll = archive_fs.ctypes.CDLL

        def prepare(*args, **kwargs):
            result = real_cdll(*args, **kwargs)
            self.cancel.set()
            return result

        with patch.object(archive_fs.ctypes, 'CDLL', side_effect=prepare):
            with self.assertRaises(archive_fs.CopyCancelled):
                self.extract(source)
        self.assertTrue(self.cancel.is_set())
        self.assert_clean()

    def test_zip_extraction_cancel_after_rename_keeps_valid_tree(self):
        source = self.make_zip()
        real_rename = archive_zip._rename_noreplace

        def publish(*args, **kwargs):
            real_rename(*args, **kwargs)
            self.cancel.set()

        with patch.object(archive_zip, '_rename_noreplace', side_effect=publish):
            self.assertTrue(self.extract(source))
        self.assertTrue(self.cancel.is_set())
        self.assertEqual((self.dest / 'unpacked/asset.txt').read_bytes(), b'original asset')
        self.assert_clean(('unpacked',))

    def test_planning_export_cancel_at_final_stat_and_after_link(self):
        # Real SQLite SELECT over an empty snapshot, with a minimal storage
        # identity double: the test concerns publication, not schema policy.
        for kind in ('calendar', 'tasks'):
            with self.subTest(kind=kind):
                db = sqlite3.connect(':memory:')
                try:
                    db.execute('CREATE TABLE ' + planning_backup.TABLES[kind] + ' (' +
                               ','.join(planning_backup.FIELDS[kind]) + ')')
                    store = SimpleNamespace(db=db, _storage=SimpleNamespace(check=lambda: None))
                    target = self.dest / (kind + '.jsonl')
                    self.cancel.clear()
                    with self.cancel_on_stat(lambda path: str(path).startswith('.mallow-notes-')):
                        with self.assertRaises(planning_backup.PlanningCancelled):
                            planning_backup.export_backup(kind, store, target, cancel=self.cancel)
                    self.assertFalse(target.exists())
                    self.assertEqual(list(self.dest.iterdir()), [])
                    self.cancel.clear()
                    with self.cancel_after_link():
                        self.assertEqual(planning_backup.export_backup(kind, store, target, cancel=self.cancel), 0)
                    self.assertEqual(planning_backup.scan_backup(kind, target), 0)
                    target.unlink()
                finally:
                    db.close()
                self.assert_clean()
