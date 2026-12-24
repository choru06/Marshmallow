import os
import stat
import struct
import tempfile
import unittest
import zipfile
from pathlib import Path
from threading import Event
from unittest.mock import patch

from apps.native.archive_fs import CopyCancelled, directory_identity, entry_identity
from apps.native.archive_zip import ArchiveSpaceError, StagingLeftError, create_zip, extract_zip
from apps.native.archive_errors import (ARCHIVE_MESSAGES, LEFT_BY_JOB, archive_error_code,
                                        archive_failure, unsupported_format, with_open_with)
from apps.native import open_with


class ZipTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / '작업'
        self.source.mkdir()
        (self.source / 'empty').mkdir()
        (self.source / '.hidden').write_bytes(b'abc')
        (self.source / 'scene.blend').write_bytes(b'x' * 1500000)
        self.dest = self.root / 'dest'
        self.dest.mkdir()
        self.archive = self.dest / 'project.zip'
        self.output = self.dest / 'unpacked'
        self.cancel = Event()

    def create(self, progress=None):
        return create_zip(str(self.source), entry_identity(self.source.lstat()), str(self.dest),
                          directory_identity(self.dest.stat()), self.archive.name, self.cancel, progress)

    def extract(self, progress=None):
        return extract_zip(str(self.archive), entry_identity(self.archive.lstat()), str(self.dest),
                           directory_identity(self.dest.stat()), self.output.name, self.cancel, progress)

    def write_zip(self, entries):
        with zipfile.ZipFile(self.archive, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
            for name, value in entries:
                archive.writestr(name, value)

    def test_stored_creation(self):
        self.assertTrue(create_zip(str(self.source), entry_identity(self.source.lstat()), str(self.dest),
                                   directory_identity(self.dest.stat()), self.archive.name, self.cancel,
                                   compression=zipfile.ZIP_STORED))
        with zipfile.ZipFile(self.archive) as archive:
            self.assertTrue(all(i.compress_type == zipfile.ZIP_STORED for i in archive.infolist()))
        self.assertTrue(self.extract())

    def test_project_round_trip(self):
        reports = []
        self.assertTrue(self.create(lambda done, total: reports.append((done, total))))
        self.assertEqual(reports[0], (0, 1500003))
        self.assertEqual(reports[-1], (1500003, 1500003))
        self.assertTrue(self.extract())
        self.assertEqual((self.output / '작업/scene.blend').read_bytes(), b'x' * 1500000)
        self.assertEqual((self.output / '작업/.hidden').read_bytes(), b'abc')
        self.assertTrue((self.output / '작업/empty').is_dir())
        self.assertTrue(self.source.exists())
        self.assertTrue(self.archive.exists())

    def test_reject_path_traversal_and_absolute_names(self):
        for name in ('../outside', '/absolute', 'a/../../outside', 'C:/outside', 'a\\b', 'a//b', './a'):
            with self.subTest(name=name):
                self.write_zip([(name, b'bad')])
                with self.assertRaises(ValueError):
                    self.extract()
                self.assertFalse(self.output.exists())
                self.assertEqual(list(self.dest.iterdir()), [self.archive])
        self.assertFalse((self.root / 'outside').exists())

    def test_reject_links_and_file_directory_conflicts(self):
        link = zipfile.ZipInfo('link')
        link.create_system = 3
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        for items in ([(link, b'../outside')], [('a', b'file'), ('a/b', b'child')],
                      [('a/b', b'child'), ('a', b'file')], [('A', b'a'), ('a', b'b')]):
            self.write_zip(items)
            with self.assertRaises(ValueError):
                self.extract()
            self.assertFalse(self.output.exists())

    def test_collision_preserves_existing_target(self):
        self.archive.write_bytes(b'keep')
        with self.assertRaises(FileExistsError):
            self.create()
        self.assertEqual(self.archive.read_bytes(), b'keep')
        self.write_zip([('ok', b'data')])
        self.output.mkdir()
        (self.output / 'existing').write_text('keep')
        with self.assertRaises(FileExistsError):
            self.extract()
        self.assertEqual((self.output / 'existing').read_text(), 'keep')

    def test_cancelled_create_and_extract_leave_no_final_output(self):
        def cancel(done, total):
            if done:
                self.cancel.set()
        with self.assertRaises(CopyCancelled):
            self.create(cancel)
        self.assertEqual(list(self.dest.iterdir()), [])
        self.cancel.clear()
        self.assertTrue(self.create())
        with self.assertRaises(CopyCancelled):
            self.extract(cancel)
        self.assertEqual(list(self.dest.iterdir()), [self.archive])

    def test_uncompressed_limit_and_central_directory_limit(self):
        self.write_zip([('huge', b'x' * 10000)])
        with patch('apps.native.archive_zip.MAX_BYTES', 1000):
            with self.assertRaises(ValueError):
                self.extract()
        with patch('apps.native.archive_zip.MAX_CENTRAL', 10):
            with self.assertRaises(ValueError):
                self.extract()
        self.assertFalse(self.output.exists())

    def test_reject_changed_source_and_unsupported_archive(self):
        def change(done, total):
            if done == total:
                (self.source / '.hidden').write_bytes(b'changed')
        with self.assertRaises(ValueError):
            self.create(change)
        self.assertFalse(self.archive.exists())
        self.archive.write_bytes(b'not ZIP')
        with self.assertRaises(ValueError):
            self.extract()
        self.assertFalse(self.output.exists())

    def test_destination_replacement_is_rejected(self):
        old = self.root / 'old'
        def change(done, total):
            if done == total:
                self.dest.rename(old)
                self.dest.mkdir()
        with self.assertRaises(ValueError):
            self.create(change)
        self.assertEqual(list(old.iterdir()), [])
        self.assertEqual(list(self.dest.iterdir()), [])

    def test_post_publish_sync_warning(self):
        real = os.fsync
        def sync(fd):
            if self.archive.exists():
                raise OSError('sync failed')
            return real(fd)
        with patch('apps.native.archive_zip.os.fsync', side_effect=sync):
            self.assertFalse(self.create())
        self.assertTrue(zipfile.is_zipfile(self.archive))

    def test_extract_publication_rechecks_tree_and_preserves_replacements(self):
        for kind in ('root', 'child', 'parent', 'staging', 'cancel', 'sync', 'normal'):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                dest = root / 'dest'
                dest.mkdir()
                archive_path = root / 'input.zip'
                with zipfile.ZipFile(archive_path, 'w') as archive:
                    archive.writestr('child', b'original')
                    archive.writestr('folder/deep', b'keep')
                output, retired = dest / 'unpacked', root / 'retired'
                event = Event()
                real = os.fsync
                changed = []

                def sync(fd):
                    if output.exists() and not changed:
                        changed.append(True)
                        if kind == 'root':
                            output.rename(retired)
                            output.mkdir()
                            (output / 'foreign').write_bytes(b'keep')
                        elif kind == 'child':
                            (output / 'child').write_bytes(b'edited')
                        elif kind == 'parent':
                            dest.rename(retired)
                            dest.mkdir()
                        elif kind == 'staging':
                            (next(dest.glob('.mallow-zip-*')) / 'foreign').write_bytes(b'keep')
                        elif kind == 'cancel':
                            event.set()
                        elif kind == 'sync':
                            raise OSError('sync failed')
                    return real(fd)

                with patch('os.fsync', side_effect=sync):
                    result = extract_zip(str(archive_path), entry_identity(archive_path.lstat()),
                                         str(dest), directory_identity(dest.lstat()), 'unpacked', event)
                self.assertEqual(result, kind in ('normal', 'cancel'))
                if kind == 'root':
                    self.assertEqual((output / 'foreign').read_bytes(), b'keep')
                    self.assertEqual((retired / 'child').read_bytes(), b'original')
                elif kind == 'parent':
                    self.assertEqual((retired / 'unpacked/child').read_bytes(), b'original')
                elif kind == 'child':
                    self.assertEqual((output / 'child').read_bytes(), b'edited')
                elif kind == 'staging':
                    self.assertEqual((next(dest.glob('.mallow-zip-*')) / 'foreign').read_bytes(), b'keep')
                else:
                    self.assertEqual((output / 'child').read_bytes(), b'original')

    def test_create_rejects_portability_conflict(self):
        (self.source / 'A').touch()
        (self.source / 'a').touch()
        with self.assertRaises(ValueError):
            self.create()
        self.assertFalse(self.archive.exists())

    def test_corrupted_crc_and_forged_entry_count(self):
        with zipfile.ZipFile(self.archive, 'w') as archive:
            archive.writestr('data', b'original')
        raw = bytearray(self.archive.read_bytes())
        raw[raw.index(b'original')] ^= 1
        self.archive.write_bytes(raw)
        with self.assertRaises(ValueError):
            self.extract()
        self.assertFalse(self.output.exists())
        self.write_zip([('a', b'a'), ('b', b'b')])
        raw = bytearray(self.archive.read_bytes())
        end = raw.rfind(b'PK\x05\x06')
        struct.pack_into('<HH', raw, end + 8, 1, 1)
        self.archive.write_bytes(raw)
        with self.assertRaises(ValueError):
            self.extract()
        self.assertFalse(self.output.exists())

    def test_single_regular_file(self):
        source = self.source / 'scene.blend'
        self.assertTrue(create_zip(str(source), entry_identity(source.stat()), str(self.dest),
                                  directory_identity(self.dest.stat()), 'project.zip', self.cancel))
        self.assertTrue(self.extract())
        self.assertEqual((self.output / source.name).read_bytes(), source.read_bytes())

    def test_created_zip_does_not_publish_or_delete_replaced_stage(self):
        real = os.fsync
        moved = self.dest / 'verified.zip'

        def replace(fd):
            real(fd)
            if stat.S_ISREG(os.fstat(fd).st_mode):
                stage = next(self.dest.glob('.mallow-zip-*'))
                if stage.is_dir():
                    stage = stage / self.archive.name
                stage.rename(moved)
                stage.write_bytes(b'foreign')

        with patch('os.fsync', side_effect=replace), self.assertRaises(ValueError):
            self.create()
        self.assertFalse(self.archive.exists())
        self.assertTrue(zipfile.is_zipfile(moved))
        self.assertEqual(next(self.dest.glob('.mallow-zip-*')).read_bytes(), b'foreign')

    def test_extract_rejects_invalid_crc_on_empty_directory(self):
        self.write_zip([('empty/', b'')])
        raw = bytearray(self.archive.read_bytes())
        central = raw.index(b'PK\x01\x02')
        struct.pack_into('<L', raw, central + 16, 123)
        struct.pack_into('<L', raw, 14, 123)
        self.archive.write_bytes(raw)
        with self.assertRaises(ValueError):
            self.extract()
        self.assertFalse(self.output.exists())
        self.assertEqual(list(self.dest.iterdir()), [self.archive])

    def test_cancel_during_file_sync(self):
        real = os.fsync

        def cancel(fd):
            real(fd)
            if stat.S_ISREG(os.fstat(fd).st_mode):
                self.cancel.set()

        with patch('os.fsync', side_effect=cancel), self.assertRaises(CopyCancelled):
            self.create()
        self.assertEqual(list(self.dest.iterdir()), [])
    def test_folder_descendant_changed_during_file_sync(self):
        real = os.fsync

        def change(fd):
            real(fd)
            if stat.S_ISREG(os.fstat(fd).st_mode):
                (self.source / '.hidden').write_bytes(b'new source')

        with patch('os.fsync', side_effect=change), self.assertRaises(ValueError):
            self.create()
        self.assertEqual(list(self.dest.iterdir()), [])


    def test_nested_plan_validates_and_normalizes_each_distinct_component_once(self):
        from apps.native import archive_zip as module
        import unicodedata
        names = [f'프로젝트/텍스처/Cafe\u0301/재질/{i}.png' for i in range(64)]
        self.write_zip([(name, b'x') for name in names])
        with zipfile.ZipFile(self.archive) as archive:
            with patch.object(module, '_component', wraps=module._component) as check, \
                    patch.object(unicodedata, 'normalize', wraps=unicodedata.normalize) as normalize:
                entries, directories, total = module._extract_plan(archive, len(names))
            self.assertEqual([info.filename for _, info in entries], names)
            self.assertEqual(len(directories), 4)
            self.assertEqual(total, 64)
            self.assertEqual(check.call_count, 68)
            self.assertEqual(normalize.call_count, 68)

    def test_cached_components_do_not_mask_portable_path_collisions(self):
        for items in ([('Café/x', b'x'), ('Cafe\u0301/y', b'y')],
                      [('a/b', b'x'), ('a', b'y')],
                      [('a/x', b'x'), ('a/x', b'y')],
                      [('a/x', b'x'), ('a/../bad', b'y')],
                      [('a/x', b'x'), ('a/B/x', b'y'), ('a/b/y', b'z')]):
            with self.subTest(items=items):
                self.write_zip(items)
                with self.assertRaises(ValueError):
                    self.extract()
                self.assertFalse(self.output.exists())
                self.assertEqual(list(self.dest.iterdir()), [self.archive])

    def test_round_trip_preserves_file_and_explicit_directory_mtime(self):
        stamp = 1700000001 * 10**9
        for path in (self.source / 'scene.blend', self.source / 'empty', self.source):
            os.utime(path, ns=(stamp, stamp))
        self.assertTrue(self.create())
        with zipfile.ZipFile(self.archive) as archive:
            info = archive.getinfo('작업/scene.blend')
            self.assertEqual(info.extra, struct.pack('<HHBi', 0x5455, 5, 1, 1700000001))
        self.assertTrue(self.extract())
        for name in ('작업/scene.blend', '작업/empty', '작업'):
            self.assertEqual((self.output / name).stat().st_mtime_ns, stamp)

    def test_external_zip_timestamp_and_permissions(self):
        import time
        info = zipfile.ZipInfo('folder/file', (2024, 5, 6, 12, 30, 24))
        info.create_system = 3
        info.external_attr = (stat.S_IFREG | 0o777) << 16
        with zipfile.ZipFile(self.archive, 'w') as archive:
            archive.writestr(info, b'payload')
        self.assertTrue(self.extract())
        target = self.output / 'folder/file'
        self.assertEqual(target.stat().st_mtime, time.mktime((2024, 5, 6, 12, 30, 24, 0, 0, -1)))
        self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o600)

    def test_timestamp_outside_dos_range_and_invalid_optional_date(self):
        from apps.native.archive_zip import _zip_date, _zip_mtime
        self.assertEqual(_zip_date(-2208988800 * 10**9), (1980, 1, 1, 0, 0, 0))
        self.assertEqual(_zip_date(5000000000 * 10**9), (2107, 12, 31, 23, 59, 58))
        info = zipfile.ZipInfo('file')
        info.date_time = (2024, 2, 31, 0, 0, 0)
        self.assertIsNone(_zip_mtime(info))


class ArchiveFailureTests(unittest.TestCase):
    """Distinct codes, no overwrite, no partial tree and alternatives for other formats."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.dest = self.root / '풀 곳 #1 & (최종)'
        self.dest.mkdir()
        self.archive = self.dest / "자료 [v2] it's.zip"
        self.output = self.dest / '풀린 자료'
        self.cancel = Event()

    def write_zip(self, entries, compression=zipfile.ZIP_DEFLATED):
        with zipfile.ZipFile(self.archive, 'w', compression=compression) as archive:
            for name, value in entries:
                archive.writestr(name, value)

    def extract(self):
        return extract_zip(str(self.archive), entry_identity(self.archive.lstat()), str(self.dest),
                           directory_identity(self.dest.stat()), self.output.name, self.cancel)

    def failure(self):
        with self.assertRaises(Exception) as caught:
            self.extract()
        # Staged extraction never leaves a partial tree or staging folder.
        self.assertEqual(sorted(self.dest.iterdir()), [self.archive])
        result = archive_failure(caught.exception, job='extract')
        if result['code'] not in ('cancelled', 'exists'):
            self.assertTrue(result['message'].endswith(LEFT_BY_JOB['extract']), result['message'])
        self.assertEqual(result['leftover'], '')
        return result['code']

    def test_hangul_space_and_special_character_round_trip(self):
        self.write_zip([('문서 폴더/보고서 #1 (최종) & 메모.txt', '안녕'.encode()), ('빈 폴더/', b'')])
        self.assertTrue(self.extract())
        self.assertEqual((self.output / '문서 폴더/보고서 #1 (최종) & 메모.txt').read_text(), '안녕')
        self.assertTrue((self.output / '빈 폴더').is_dir())

    def test_unsafe_paths_links_and_encryption(self):
        for name in ('../밖으로', '/절대 경로', 'a/../../outside', 'a\\b'):
            with self.subTest(name=name):
                self.write_zip([(name, b'bad')])
                self.assertEqual(self.failure(), 'unsafe-path')
        self.assertFalse((self.root / '밖으로').exists())
        link = zipfile.ZipInfo('링크')
        link.create_system = 3
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        self.write_zip([(link, b'../../etc/passwd')])
        self.assertEqual(self.failure(), 'unsafe-path')
        # zipfile clears flag bits when writing; set the encryption bit in
        # both the local and the central header of a plain archive.
        self.write_zip([('비밀.txt', b'secret')], compression=zipfile.ZIP_STORED)
        data = bytearray(self.archive.read_bytes())
        for signature, offset in ((b'PK\x03\x04', 6), (b'PK\x01\x02', 8)):
            data[data.index(signature) + offset] |= 1
        self.archive.write_bytes(bytes(data))
        self.assertEqual(self.failure(), 'encrypted')

    def test_corrupt_archives_built_from_bytes(self):
        self.archive.write_bytes(b'\x89PNG not a zip at all')
        self.assertEqual(self.failure(), 'corrupt')
        self.write_zip([('큰 파일.txt', b'abcdefgh' * 4096)], compression=zipfile.ZIP_STORED)
        data = bytearray(self.archive.read_bytes())
        self.archive.write_bytes(bytes(data[:len(data) // 2]))
        self.assertEqual(self.failure(), 'corrupt')
        index = data.index(b'abcdefgh')
        data[index] ^= 1
        self.archive.write_bytes(bytes(data))
        self.assertEqual(self.failure(), 'corrupt')

    def test_unsupported_method_and_limits(self):
        self.write_zip([('압축.txt', b'x' * 100)], compression=zipfile.ZIP_BZIP2)
        self.assertEqual(self.failure(), 'unsupported')
        self.write_zip([('큰.txt', b'x' * 10000)])
        with patch('apps.native.archive_zip.MAX_BYTES', 1000):
            self.assertEqual(self.failure(), 'too-large')

    def test_free_space_is_checked_before_the_first_write(self):
        self.write_zip([('폴더/a.bin', b'a' * 100000), ('b.bin', b'b')])

        class Full:
            f_frsize = f_bsize = 4096
            f_bavail = 10

        written = []
        real_open = open

        def tracking_open(path, *args, **kwargs):
            written.append(path)
            return real_open(path, *args, **kwargs)

        with patch('apps.native.archive_zip.os.statvfs', return_value=Full()), \
                patch('builtins.open', side_effect=tracking_open):
            with self.assertRaises(ArchiveSpaceError) as caught:
                self.extract()
        self.assertGreater(caught.exception.needed, caught.exception.available)
        self.assertFalse([path for path in written if str(path).endswith('.bin')])
        self.assertEqual(sorted(self.dest.iterdir()), [self.archive])
        self.assertEqual(archive_error_code(caught.exception), 'no-space')
        self.assertTrue(self.extract())

    def test_disk_full_while_writing_removes_partial_output(self):
        import errno
        self.write_zip([('a.txt', b'first'), ('b.txt', b'second')])
        calls = []

        def full(fd, mtime):
            calls.append(fd)
            if len(calls) == 2:
                raise OSError(errno.ENOSPC, 'No space left on device')

        with patch('apps.native.archive_zip._restore_mtime', side_effect=full):
            self.assertEqual(self.failure(), 'no-space')
        self.assertEqual(len(calls), 2)

    def test_existing_target_is_never_overwritten(self):
        self.write_zip([('a.txt', b'new')])
        self.output.mkdir()
        (self.output / 'a.txt').write_text('기존')
        with self.assertRaises(FileExistsError) as caught:
            self.extract()
        self.assertEqual((self.output / 'a.txt').read_text(), '기존')
        result = archive_failure(caught.exception, job='extract')
        self.assertEqual((result['code'], result['message']), ('exists', ARCHIVE_MESSAGES['exists']))

    def test_unremovable_staging_folder_is_reported(self):
        self.write_zip([('a.txt', b'x')])

        def fail(*args):
            raise ValueError('changed directory')

        with patch('apps.native.archive_zip._plan', side_effect=fail), \
                patch('apps.native.archive_zip._remove_staged_output', side_effect=OSError('busy')):
            with self.assertRaises(StagingLeftError) as caught:
                self.extract()
        leftover = Path(caught.exception.leftover)
        self.assertEqual(leftover.parent, self.dest)
        self.assertTrue(leftover.name.startswith('.mallow-zip-'))
        self.assertTrue(leftover.is_dir())
        self.assertFalse(self.output.exists())
        result = archive_failure(caught.exception, job='extract')
        self.assertEqual(result['code'], 'staging-left')
        self.assertEqual(result['leftover'], str(leftover))
        self.assertIn(leftover.name, result['message'])

    def test_other_formats_and_corrupt_zip_list_installed_alternatives(self):
        data = self.root / 'share'
        (data / 'applications').mkdir(parents=True)
        (data / 'applications/ark.desktop').write_text(
            '[Desktop Entry]\nType=Application\nName=Ark\nName[ko]=압축 도구\nExec=/bin/true %f\n'
            'MimeType=application/zip;application/x-compressed-tar;\n', encoding='utf-8')
        env = {'XDG_DATA_HOME': str(data), 'XDG_DATA_DIRS': str(self.root / 'none'),
               'XDG_CONFIG_HOME': str(self.root / 'config'), 'LANG': 'ko_KR.UTF-8'}
        open_with._CACHE.clear()
        self.addCleanup(open_with._CACHE.clear)
        result = unsupported_format(str(self.dest / '백업 #2.tar.gz'), env=env)
        self.assertEqual(result['code'], 'unsupported-format')
        self.assertEqual(result['message'], ARCHIVE_MESSAGES['unsupported-format'])
        self.assertEqual(result['openWith']['mime'], 'application/x-compressed-tar')
        self.assertEqual([row['name'] for row in result['openWith']['apps']], ['압축 도구'])
        self.archive.write_bytes(b'PK\x03\x04 broken')
        with self.assertRaises(ValueError) as caught:
            with_open_with(self.extract, str(self.archive), env=env)()
        result = archive_failure(caught.exception, job='extract')
        self.assertEqual(result['code'], 'corrupt')
        self.assertEqual([row['id'] for row in result['openWith']['apps']], ['ark.desktop'])
        # An existing target is not a format problem: no alternatives.
        self.assertEqual(archive_failure(FileExistsError(), open_with=result['openWith'])['openWith'],
                         {'mime': '', 'apps': []})

    def test_historical_error_texts_map_to_codes(self):
        for detail, code in (('source changed or unsupported', 'changed'),
                             ('links, special files and nested mounts unsupported', 'unsupported-source'),
                             ('nonempty ZIP directory', 'corrupt'),
                             ('unsupported ZIP entry: nonempty directory', 'corrupt'),
                             ('unsupported ZIP entry: compression method', 'unsupported'),
                             ('ZIP64 unsupported', 'unsupported'),
                             ('folder copy limit exceeded', 'too-large'),
                             ('published ZIP tree changed', 'changed'),
                             ('destination inside source', 'failed'),
                             ('invalid ZIP data', 'corrupt')):
            with self.subTest(detail=detail):
                self.assertEqual(archive_error_code(ValueError(detail)), code)
        self.assertEqual(archive_error_code(CopyCancelled('copy cancelled')), 'cancelled')
        self.assertEqual(archive_error_code(PermissionError()), 'permission')
        self.assertTrue(all(ARCHIVE_MESSAGES.values()))
