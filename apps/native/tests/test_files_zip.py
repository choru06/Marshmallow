import errno
import os
import stat
import tempfile
import unittest
import warnings
import zipfile
from pathlib import Path
from threading import Event
from unittest.mock import patch

from apps.native.files_zip import extract_zip, identity, directory_id, Cancelled, _publish


class ZipTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.archive = self.root / '작업.zip'
        self.dest = self.root / 'target'
        self.dest.mkdir()
        self.target = self.dest / '작업'
        self.cancel = Event()

    def write(self, entries):
        with warnings.catch_warnings():
            warnings.simplefilter('ignore', UserWarning)
            with zipfile.ZipFile(self.archive, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
                for name, data in entries:
                    archive.writestr(name, data)

    def extract(self, progress=None):
        return extract_zip(str(self.archive), identity(self.archive.stat()), str(self.dest),
                           directory_id(self.dest.stat()), '작업', self.cancel, progress)

    def test_extract_nested_empty_hidden_and_progress(self):
        data = os.urandom(1500000)
        self.write([('nested/scene.blend', data), ('empty/', b''), ('.hidden', b'abc'), ('nested/', b'')])
        progress = []
        self.assertTrue(self.extract(lambda done, total: progress.append((done, total))))
        self.assertEqual((self.target / 'nested/scene.blend').read_bytes(), data)
        self.assertEqual((self.target / '.hidden').read_bytes(), b'abc')
        self.assertTrue((self.target / 'empty').is_dir())
        self.assertEqual(progress[0], (0, len(data) + 3))
        self.assertEqual(progress[-1], (len(data) + 3, len(data) + 3))
        self.assertEqual(progress, sorted(progress))
        self.assertTrue(self.archive.is_file())
        self.assertEqual(list(self.dest.iterdir()), [self.target])

    def test_reject_unsafe_paths_duplicates_and_conflicts(self):
        for entries in [[('../outside', b'x')], [('/absolute', b'x')], [('C:/escape', b'x')],
                        [('a\\b', b'x')], [('a/../b', b'x')], [('a//b', b'x')],
                        [('a', b'x'), ('a', b'y')], [('a', b'x'), ('a/b', b'y')],
                        [('a/b', b'x'), ('a', b'y')]]:
            with self.subTest(entries=entries):
                self.write(entries)
                with self.assertRaises(ValueError):
                    self.extract()
                self.assertEqual(list(self.dest.iterdir()), [])
        self.assertFalse((self.root / 'outside').exists())

    def test_symlink_and_special_modes_rejected(self):
        for mode in (stat.S_IFLNK, stat.S_IFIFO, stat.S_IFCHR):
            item = zipfile.ZipInfo('evil')
            item.create_system = 3
            item.external_attr = (mode | 0o777) << 16
            self.write([(item, b'outside')])
            with self.assertRaises(ValueError):
                self.extract()
            self.assertEqual(list(self.dest.iterdir()), [])

    def test_budget_and_ratio(self):
        self.write([('a', b'abc'), ('b', b'def')])
        with patch('apps.native.files_zip.MAX_OUTPUT', 5):
            with self.assertRaises(ValueError):
                self.extract()
        with patch('apps.native.files_zip.MAX_ENTRIES', 1):
            with self.assertRaises(ValueError):
                self.extract()
        self.write([('bomb', b'x' * 200000)])
        with patch('apps.native.files_zip.MAX_RATIO', 10):
            with self.assertRaises(ValueError):
                self.extract()
        self.assertEqual(list(self.dest.iterdir()), [])

    def test_cancel_before_and_during(self):
        self.write([('a', os.urandom(1500000))])
        self.cancel.set()
        with self.assertRaises(Cancelled):
            self.extract()
        self.cancel.clear()
        def stop(done, total):
            if done:
                self.cancel.set()
        with self.assertRaises(Cancelled):
            self.extract(stop)
        self.assertEqual(list(self.dest.iterdir()), [])

    def test_collision_and_publish_race(self):
        self.write([('a', b'abc')])
        self.target.mkdir()
        (self.target / 'existing').write_text('keep')
        with self.assertRaises(FileExistsError):
            self.extract()
        self.assertEqual((self.target / 'existing').read_text(), 'keep')
        (self.target / 'existing').unlink()
        self.target.rmdir()
        def race(*args):
            self.target.symlink_to(self.root / 'missing')
            _publish(*args)
        with patch('apps.native.files_zip._publish', side_effect=race):
            with self.assertRaises(FileExistsError):
                self.extract()
        self.assertTrue(self.target.is_symlink())
        self.assertEqual(list(self.dest.iterdir()), [self.target])

    def test_changed_source_or_destination(self):
        self.write([('a', b'abc')])
        def change(done, total):
            if done == total:
                with self.archive.open('ab') as stream:
                    stream.write(b'changed')
        with self.assertRaises(ValueError):
            self.extract(change)
        self.assertEqual(list(self.dest.iterdir()), [])
        self.write([('a', b'abc')])
        old = self.root / 'old'
        def replace(done, total):
            if done == total:
                self.dest.rename(old)
                self.dest.mkdir()
        with self.assertRaises(ValueError):
            self.extract(replace)
        self.assertEqual(list(old.iterdir()), [])
        self.assertEqual(list(self.dest.iterdir()), [])

    def test_corrupt_crc_and_invalid_archive(self):
        with zipfile.ZipFile(self.archive, 'w') as archive:
            archive.writestr('a', b'unique payload')
        data = self.archive.read_bytes().replace(b'unique payload', b'broken payload')
        self.archive.write_bytes(data)
        with self.assertRaises(zipfile.BadZipFile):
            self.extract()
        self.archive.write_bytes(b'not zip')
        with self.assertRaises(ValueError):
            self.extract()
        self.assertEqual(list(self.dest.iterdir()), [])

    def test_unexpected_staged_file_not_deleted_or_published(self):
        self.write([('a', b'abc')])
        unknown = []
        def inject(done, total):
            if done == total:
                stage = next(self.dest.glob('.mallow-unzip-*'))
                path = stage / 'external'
                path.write_text('keep')
                unknown.append(path)
        with self.assertRaises(OSError):
            self.extract(inject)
        self.assertFalse(self.target.exists())
        self.assertEqual(unknown[0].read_text(), 'keep')

    def test_sync_warning_after_publication(self):
        self.write([('a', b'abc')])
        real = os.fsync
        def sync(fd):
            if self.target.exists():
                raise OSError(errno.EIO, 'sync failed')
            real(fd)
        with patch('apps.native.files_zip.os.fsync', side_effect=sync):
            self.assertFalse(self.extract())
        self.assertEqual((self.target / 'a').read_bytes(), b'abc')

    def test_central_directory_limit(self):
        self.write([('a', b'abc')])
        with patch('apps.native.files_zip.MAX_CENTRAL', 1):
            with self.assertRaises(ValueError):
                self.extract()
        self.assertEqual(list(self.dest.iterdir()), [])

    def test_forged_central_count_and_case_conflicts(self):
        import struct
        self.write([('a', b'abc'), ('b', b'def')])
        data = bytearray(self.archive.read_bytes())
        end = data.rfind(b'PK\x05\x06')
        struct.pack_into('<HH', data, end + 8, 1, 1)
        self.archive.write_bytes(data)
        with self.assertRaises(ValueError):
            self.extract()
        self.write([('Folder/a', b'a'), ('folder/b', b'b')])
        with self.assertRaises(ValueError):
            self.extract()
        self.assertEqual(list(self.dest.iterdir()), [])

    def test_stale_archive_and_source_link(self):
        self.write([('a', b'abc')])
        expected = identity(self.archive.stat())
        self.write([('b', b'different')])
        with self.assertRaises(ValueError):
            extract_zip(str(self.archive), expected, str(self.dest), directory_id(self.dest.stat()),
                        '작업', self.cancel)
        link = self.root / 'link.zip'
        link.symlink_to(self.archive)
        with self.assertRaises(ValueError):
            extract_zip(str(link), identity(link.lstat()), str(self.dest), directory_id(self.dest.stat()),
                        '작업', self.cancel)
        self.assertEqual(list(self.dest.iterdir()), [])
