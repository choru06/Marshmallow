"""Files ZIP contracts exercised through the shared archive implementation."""
import errno
import os
import stat
import struct
import tempfile
import unittest
import warnings
import zipfile
from pathlib import Path
from threading import Event
from unittest.mock import patch

from apps.native import files_zip
from apps.native.files_copy import CopyCancelled
from apps.native.files_mutations import directory_identity, entry_identity


class FilesZipTests(unittest.TestCase):
    def setUp(self):
        self.zip = files_zip
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.source = self.root / '작업'
        self.source.mkdir()
        (self.source / 'empty').mkdir()
        (self.source / '.hidden').write_bytes(b'abc')
        (self.source / 'scene.blend').write_bytes(b'x' * 1500000)
        self.dest = self.root / 'target'
        self.dest.mkdir()
        self.archive = self.dest / 'project.zip'
        self.output = self.dest / 'unpacked'
        self.cancel = Event()

    def create(self, progress=None, **kwargs):
        return self.zip.create_zip(str(self.source), entry_identity(self.source.lstat()),
                                   str(self.dest), directory_identity(self.dest.stat()),
                                   self.archive.name, self.cancel, progress, **kwargs)

    def extract(self, progress=None):
        return self.zip.extract_zip(str(self.archive), entry_identity(self.archive.lstat()),
                                    str(self.dest), directory_identity(self.dest.stat()),
                                    self.output.name, self.cancel, progress)

    def inspect(self):
        return self.zip.inspect_zip(str(self.archive), entry_identity(self.archive.lstat()), self.cancel)

    def verify(self, progress=None):
        return self.zip.verify_zip(str(self.archive), entry_identity(self.archive.lstat()),
                                   self.cancel, progress)

    def write_zip(self, entries):
        with warnings.catch_warnings():
            warnings.simplefilter('ignore', UserWarning)
            with zipfile.ZipFile(self.archive, 'w') as archive:
                for name, data in entries:
                    archive.writestr(name, data)

    def test_folder_round_trip_with_both_compression_methods(self):
        for compression in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
            with self.subTest(compression=compression):
                reports = []
                self.assertTrue(self.create(lambda a, b: reports.append((a, b)), compression=compression))
                self.assertEqual(reports[0], (0, 1500003))
                self.assertEqual(reports[-1], (1500003, 1500003))
                self.assertEqual(reports, sorted(reports))
                with zipfile.ZipFile(self.archive) as archive:
                    self.assertTrue(all(info.compress_type == compression for info in archive.infolist()
                                        if not info.is_dir()))
                self.assertTrue(self.extract())
                self.assertEqual((self.output / '작업/scene.blend').read_bytes(), b'x' * 1500000)
                self.assertEqual((self.output / '작업/.hidden').read_bytes(), b'abc')
                self.assertTrue((self.output / '작업/empty').is_dir())
                self.assertTrue(self.source.exists())
                # The second subtest needs its own fresh destination.
                self.dest = self.root / 'second'
                self.dest.mkdir(exist_ok=True)
                self.archive = self.dest / 'project.zip'
                self.output = self.dest / 'unpacked'

    def test_single_regular_file_and_legacy_identity_helpers(self):
        source = self.source / '.hidden'
        self.assertTrue(self.zip.create_zip(str(source), self.zip.identity(source.stat()),
                                           str(self.dest), self.zip.directory_id(self.dest.stat()),
                                           self.archive.name, self.cancel))
        self.assertTrue(self.extract())
        self.assertEqual((self.output / '.hidden').read_bytes(), b'abc')
        self.assertIs(self.zip.Cancelled, CopyCancelled)

    def test_catalog_preserves_rows_and_does_not_extract(self):
        self.write_zip([('한글/nested.txt', b'abc'), ('empty/', b'')])
        catalog = self.inspect()
        self.assertEqual(catalog, {
            'rows': [dict(name='한글/nested.txt', directory=False, size=3, packed=3, method='Stored'),
                     dict(name='empty', directory=True, size=0, packed=0, method='Stored')],
            'total': 3, 'packed': 3, 'count': 2, 'directories': 2})
        self.assertEqual(list(self.dest.iterdir()), [self.archive])

    def test_crc_verification_reports_bytes_without_extraction(self):
        self.write_zip([('nested/data', b'payload'), ('empty/', b'')])
        reports = []
        self.assertEqual(self.verify(lambda a, b: reports.append((a, b))), 2)
        self.assertEqual(reports[0], (0, 7))
        self.assertEqual(reports[-1], (7, 7))
        self.assertEqual(reports, sorted(reports))
        self.assertEqual(list(self.dest.iterdir()), [self.archive])

    def test_listing_does_not_claim_crc_integrity(self):
        self.write_zip([('data', b'UNIQUE_PAYLOAD')])
        self.archive.write_bytes(self.archive.read_bytes().replace(b'UNIQUE_PAYLOAD', b'BROKEN_PAYLOAD'))
        self.assertEqual(self.inspect()['count'], 1)
        with self.assertRaises(zipfile.BadZipFile):
            self.verify()
        with self.assertRaises(ValueError):
            self.extract()
        self.assertEqual(list(self.dest.iterdir()), [self.archive])

    def test_directory_crc_is_checked_by_verify_and_extract(self):
        self.write_zip([('empty/', b'')])
        raw = bytearray(self.archive.read_bytes())
        central = raw.index(b'PK\x01\x02')
        struct.pack_into('<L', raw, 14, 123)
        struct.pack_into('<L', raw, central + 16, 123)
        self.archive.write_bytes(raw)
        with self.assertRaises(zipfile.BadZipFile):
            self.verify()
        with self.assertRaises(ValueError):
            self.extract()
        self.assertEqual(list(self.dest.iterdir()), [self.archive])

    def test_unsafe_catalogs_are_rejected_by_all_read_operations(self):
        for entries in ([('../outside', b'x')], [('/absolute', b'x')], [('a\\b', b'x')],
                        [('a//b', b'x')], [('C:/escape', b'x')], [('a', b'x'), ('a', b'y')],
                        [('A/x', b'x'), ('a/y', b'y')], [('a', b'x'), ('a/b', b'y')],
                        [('Café/x', b'x'), ('Cafe\u0301/y', b'y')]):
            self.write_zip(entries)
            for operation in (self.inspect, self.verify, self.extract):
                with self.subTest(entries=entries, operation=operation.__name__):
                    with self.assertRaises(ValueError):
                        operation()
                    self.assertEqual(list(self.dest.iterdir()), [self.archive])
        self.assertFalse((self.root / 'outside').exists())

    def test_symlink_members_are_rejected_without_output(self):
        info = zipfile.ZipInfo('link')
        info.create_system = 3
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
        self.write_zip([(info, b'../outside')])
        for operation in (self.inspect, self.verify, self.extract):
            with self.subTest(operation=operation.__name__), self.assertRaises(ValueError):
                operation()
        self.assertEqual(list(self.dest.iterdir()), [self.archive])

    def test_collisions_preserve_existing_files_and_folders(self):
        self.archive.write_bytes(b'keep')
        with self.assertRaises(FileExistsError):
            self.create()
        self.assertEqual(self.archive.read_bytes(), b'keep')
        self.write_zip([('ok', b'data')])
        self.output.mkdir()
        (self.output / 'existing').write_bytes(b'keep')
        with self.assertRaises(FileExistsError):
            self.extract()
        self.assertEqual((self.output / 'existing').read_bytes(), b'keep')

    def test_cancel_before_all_operations_uses_files_exception(self):
        self.write_zip([('ok', b'data')])
        self.cancel.set()
        for operation in (self.create, self.inspect, self.verify, self.extract):
            with self.subTest(operation=operation.__name__), self.assertRaises(CopyCancelled):
                operation()
        self.assertEqual(list(self.dest.iterdir()), [self.archive])

    def test_cancel_during_create_removes_private_output(self):
        def stop(done, total):
            if done:
                self.cancel.set()
        with self.assertRaises(CopyCancelled):
            self.create(stop)
        self.assertEqual(list(self.dest.iterdir()), [])

    def test_cancel_during_verify_and_extract_uses_files_exception(self):
        self.write_zip([('ok', b'x' * 1500000)])
        def stop(done, total):
            if done:
                self.cancel.set()
        for operation in (self.verify, self.extract):
            self.cancel.clear()
            with self.subTest(operation=operation.__name__), self.assertRaises(CopyCancelled):
                operation(stop)
            self.assertEqual(list(self.dest.iterdir()), [self.archive])

    def test_stale_and_symlink_sources_rejected_by_all_read_operations(self):
        self.write_zip([('ok', b'data')])
        expected = entry_identity(self.archive.lstat())
        self.archive.write_bytes(b'changed')
        for operation in (self.zip.inspect_zip, self.zip.verify_zip, self.zip.extract_zip):
            args = () if operation != self.zip.extract_zip else (
                str(self.dest), directory_identity(self.dest.stat()), self.output.name)
            with self.subTest(operation=operation.__name__), self.assertRaises(ValueError):
                operation(str(self.archive), expected, *args, self.cancel)
        self.archive.unlink()
        self.archive.symlink_to(self.source / '.hidden')
        for operation in (self.inspect, self.verify, self.extract):
            with self.subTest(operation=operation.__name__), self.assertRaises(ValueError):
                operation()
        self.assertEqual(list(self.dest.iterdir()), [self.archive])

    def test_source_changed_during_creation_is_not_published(self):
        def change(done, total):
            if done == total:
                (self.source / '.hidden').write_bytes(b'changed')
        with self.assertRaises(ValueError):
            self.create(change)
        self.assertEqual(list(self.dest.iterdir()), [])

    def test_destination_replaced_during_extraction_is_not_published(self):
        # Keep the input stable while replacing only the selected destination.
        self.archive = self.root / 'project.zip'
        self.write_zip([('ok', b'data')])
        old = self.root / 'old'
        def change(done, total):
            if done == total:
                self.dest.rename(old)
                self.dest.mkdir()
        with self.assertRaises(ValueError):
            self.extract(change)
        self.assertEqual(list(old.iterdir()), [])
        self.assertEqual(list(self.dest.iterdir()), [])

    def test_shared_limits_apply_to_all_read_operations(self):
        self.write_zip([('ok', b'data')])
        for constant, limit in (('MAX_BYTES', 3), ('MAX_ARCHIVE', 10), ('MAX_CENTRAL', 1),
                                ('MAX_ENTRIES', 0)):
            # Catalog imports MAX_ARCHIVE by value; each shared boundary is tested.
            module = 'apps.native.archive_catalog' if constant == 'MAX_ARCHIVE' else 'apps.native.archive_zip'
            with patch(module + '.' + constant, limit):
                for operation in (self.inspect, self.verify):
                    with self.subTest(constant=constant, operation=operation.__name__), self.assertRaises(ValueError):
                        operation()
            with patch('apps.native.archive_zip.' + constant, limit), self.assertRaises(ValueError):
                self.extract()
        self.assertEqual(list(self.dest.iterdir()), [self.archive])

    def test_forged_central_count_is_rejected(self):
        self.write_zip([('a', b'a'), ('b', b'b')])
        raw = bytearray(self.archive.read_bytes())
        end = raw.rfind(b'PK\x05\x06')
        struct.pack_into('<HH', raw, end + 8, 1, 1)
        self.archive.write_bytes(raw)
        for operation in (self.inspect, self.verify, self.extract):
            with self.subTest(operation=operation.__name__), self.assertRaises(ValueError):
                operation()
        self.assertEqual(list(self.dest.iterdir()), [self.archive])

    def test_sync_warning_preserves_published_outputs(self):
        real = os.fsync
        def fail_after_create(fd):
            if self.archive.exists():
                raise OSError(errno.EIO, 'sync failed')
            return real(fd)
        with patch('os.fsync', side_effect=fail_after_create):
            self.assertFalse(self.create())
        self.assertTrue(zipfile.is_zipfile(self.archive))
        def fail_after_extract(fd):
            if self.output.exists():
                raise OSError(errno.EIO, 'sync failed')
            return real(fd)
        with patch('os.fsync', side_effect=fail_after_extract):
            self.assertFalse(self.extract())
        self.assertEqual((self.output / '작업/.hidden').read_bytes(), b'abc')

    def test_capture_and_output_names_use_archive_policy(self):
        self.assertEqual(self.zip.capture(str(self.source)), entry_identity(self.source.stat()))
        self.assertEqual(self.zip.capture(str(self.dest), True), directory_identity(self.dest.stat()))
        self.assertEqual(self.zip.output_name('작업.zip', True), '작업.zip')
        self.assertEqual(self.zip.output_name('추출', False), '추출')
        for name in ('../escape', 'a/b', 'C:x', ' x', 'x'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.zip.output_name(name, True)


if __name__ == '__main__':
    unittest.main()
