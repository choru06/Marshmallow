import os
import stat
import tempfile
import unittest
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from unittest.mock import patch

from apps.native.files_properties import inspect_entry, property_identity


class PropertiesTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.cancel = Event()
        self.file = self.root / '한글.blend'
        self.file.write_bytes(b'abc')

    def inspect(self, path, **kwargs):
        return inspect_entry(str(path), property_identity(path.lstat()), self.cancel, **kwargs)

    def test_file_metadata(self):
        self.file.chmod(0o640)
        result = self.inspect(self.file)
        self.assertEqual(result['kind'], 'file')
        self.assertEqual(result['sizeBytes'], '3')
        self.assertEqual(result['allocatedBytes'], str(self.file.stat().st_blocks * 512))
        self.assertEqual(result['permissions'], '-rw-r----- (0640)')
        self.assertEqual(result['uid'], str(os.getuid()))
        self.assertEqual(result['path'], str(self.file))
        self.assertTrue(result['modified'])

    def test_nested_hidden_and_empty_folders(self):
        (self.root / 'empty').mkdir()
        (self.root / 'nested').mkdir()
        (self.root / 'nested/.hidden').write_bytes(b'1234')
        result = self.inspect(self.root)
        self.assertEqual(result['kind'], 'directory')
        self.assertEqual(result['sizeBytes'], '7')
        self.assertEqual(result['files'], 2)
        self.assertEqual(result['folders'], 2)
        self.assertFalse(result['partial'])

    def test_links_and_fifo_not_followed(self):
        (self.root / 'loop').symlink_to(self.root)
        os.mkfifo(self.root / 'pipe')
        result = self.inspect(self.root)
        self.assertEqual(result['files'], 1)
        self.assertEqual(result['skipped'], 2)
        self.assertTrue(result['partial'])
        with self.assertRaises(ValueError):
            self.inspect(self.root / 'loop')
        with self.assertRaises(ValueError):
            self.inspect(self.root / 'pipe')

    def test_entry_limit_is_explicit(self):
        for i in range(5):
            (self.root / str(i)).touch()
        result = self.inspect(self.root, limit=2)
        self.assertTrue(result['limited'])
        self.assertTrue(result['partial'])
        self.assertEqual(result['files'], 2)

    def test_depth_limit_is_explicit(self):
        (self.root / 'a').mkdir()
        (self.root / 'a/b').mkdir()
        (self.root / 'a/b/data').write_bytes(b'123')
        result = self.inspect(self.root, max_depth=1)
        self.assertTrue(result['limited'])
        self.assertTrue(result['partial'])
        self.assertEqual(result['sizeBytes'], '3')

    def test_cancel_and_stale_entry(self):
        expected = property_identity(self.file.stat())
        self.file.write_bytes(b'new contents')
        with self.assertRaises(ValueError):
            inspect_entry(str(self.file), expected, self.cancel)
        self.cancel.set()
        with self.assertRaises(RuntimeError):
            self.inspect(self.root)

    def test_directory_change_during_walk_is_partial(self):
        original = os.scandir
        before = self.root.stat()
        def scan(fd):
            (self.root / 'new').touch()
            # Do not depend on the filesystem's timestamp resolution.
            os.utime(self.root, ns=(before.st_atime_ns, before.st_mtime_ns + 1_000_000_000))
            return original(fd)
        with patch('apps.native.files_properties.os.scandir', side_effect=scan):
            result = self.inspect(self.root)
        self.assertTrue(result['changed'])
        self.assertTrue(result['partial'])

    def test_replaced_root_is_rejected(self):
        folder = self.root / 'folder'
        folder.mkdir()
        expected = property_identity(folder.stat())
        folder.rename(self.root / 'old')
        folder.mkdir()
        with self.assertRaises(ValueError):
            inspect_entry(str(folder), expected, self.cancel)

    def test_exact_nested_entry_limit_is_complete(self):
        (self.root / 'nested').mkdir()
        (self.root / 'nested/data').write_bytes(b'123')
        result = self.inspect(self.root, limit=3)
        self.assertFalse(result['partial'])
        self.assertEqual(result['sizeBytes'], '6')

    def test_time_budget_and_hardlinks(self):
        os.link(self.file, self.root / 'hardlink')
        result = self.inspect(self.root)
        self.assertEqual(result['files'], 2)
        self.assertEqual(result['sizeBytes'], '6')
        clock = iter([0.0])
        with patch('apps.native.files_properties._elapsed_clock', side_effect=lambda: next(clock, 3.0)):
            result = self.inspect(self.root)
        self.assertTrue(result['limited'])
        self.assertTrue(result['partial'])
        self.assertEqual(result['files'], 0)

    def test_symlink_in_parent_path_is_rejected(self):
        alias = self.root / 'alias'
        alias.symlink_to(self.root, target_is_directory=True)
        with self.assertRaises((OSError, ValueError)):
            self.inspect(alias / self.file.name)

    def test_symlink_with_trailing_slash_is_rejected(self):
        alias = self.root / 'alias'
        alias.symlink_to(self.root, target_is_directory=True)
        with self.assertRaises((OSError, ValueError)):
            inspect_entry(str(alias) + '/', property_identity(self.root.stat()), self.cancel)

    def test_invalid_paths_and_limits(self):
        expected = property_identity(self.file.stat())
        for path in ('relative', '', '\0', str(self.root) + '/./' + self.file.name,
                     str(self.root) + '/missing/../' + self.file.name, '//tmp', '/tmp/\udcff'):
            with self.subTest(path=repr(path)), self.assertRaises(ValueError):
                inspect_entry(path, expected, self.cancel)
        for key, values in (('limit', (0, -1, 5001, True, 1.0)),
                            ('max_depth', (-1, 33, True, 1.0))):
            for value in values:
                with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                    self.inspect(self.root, **{key: value})

    def test_empty_directory_is_complete(self):
        self.file.unlink()
        result = self.inspect(self.root, limit=1, max_depth=0)
        self.assertEqual((result['files'], result['folders'], result['sizeBytes']), (0, 0, '0'))
        self.assertFalse(result['partial'])

    def test_depth_zero_counts_only_immediate_entries(self):
        (self.root / 'nested').mkdir()
        (self.root / 'nested/data').write_bytes(b'1234567')
        result = self.inspect(self.root, max_depth=0)
        self.assertEqual((result['files'], result['folders'], result['sizeBytes']), (1, 1, '3'))
        self.assertTrue(result['limited'])
        self.assertTrue(result['partial'])

    def test_elapsed_budget_on_empty_directory_is_partial(self):
        self.file.unlink()
        clock = iter([0.0])
        with patch('apps.native.files_properties._elapsed_clock', side_effect=lambda: next(clock, 3.0)):
            result = self.inspect(self.root)
        self.assertTrue(result['limited'])
        self.assertTrue(result['partial'])

    def test_elapsed_budget_during_stat_stops_aggregate(self):
        original = os.scandir
        now = [0.0]

        class SlowEntry:
            def stat(inner, **kwargs):
                info = self.file.lstat()
                now[0] = 3.0
                return info

        @contextmanager
        def scan(fd):
            with original(fd):
                yield iter([SlowEntry()])

        with patch('apps.native.files_properties.os.scandir', side_effect=scan), \
                patch('apps.native.files_properties._elapsed_clock', side_effect=lambda: now[0]):
            result = self.inspect(self.root)
        self.assertEqual(result['files'], 0)
        self.assertEqual(result['sizeBytes'], '0')
        self.assertTrue(result['limited'])
        self.assertTrue(result['partial'])

    def test_cancellation_during_walk_returns_no_result(self):
        original = os.scandir

        def scan(fd):
            self.cancel.set()
            return original(fd)

        with patch('apps.native.files_properties.os.scandir', side_effect=scan):
            with self.assertRaisesRegex(RuntimeError, 'cancelled'):
                self.inspect(self.root)

    def test_cancellation_before_start_does_not_open_path(self):
        self.cancel.set()
        with patch('apps.native.files_properties.os.open', side_effect=AssertionError('unexpected open')):
            with self.assertRaisesRegex(RuntimeError, 'cancelled'):
                self.inspect(self.file)

    def test_unreadable_directory_is_partial(self):
        with patch('apps.native.files_properties.os.scandir', side_effect=PermissionError):
            result = self.inspect(self.root)
        self.assertEqual(result['skipped'], 1)
        self.assertTrue(result['partial'])
        self.assertFalse(result['limited'])

    def test_disappearing_child_is_partial(self):
        original = os.scandir

        @contextmanager
        def scan(fd):
            with original(fd) as entries:
                items = list(entries)
                self.file.unlink()
                yield iter(items)

        with patch('apps.native.files_properties.os.scandir', side_effect=scan):
            result = self.inspect(self.root)
        self.assertEqual(result['files'], 0)
        self.assertEqual(result['skipped'], 1)
        self.assertTrue(result['partial'])

    def test_directory_swapped_to_symlink_is_not_followed(self):
        nested = self.root / 'nested'
        nested.mkdir()
        secret = self.root / 'outside'
        secret.mkdir()
        (secret / 'secret').write_bytes(b'private payload')
        original = os.open

        def open_entry(path, flags, *args, **kwargs):
            if path == 'nested' and flags & os.O_DIRECTORY:
                nested.rmdir()
                nested.symlink_to(secret, target_is_directory=True)
            return original(path, flags, *args, **kwargs)

        # The inspected subtree contains no reference to the outside payload
        # until after the directory's no-follow stat.
        with patch('apps.native.files_properties.os.open', side_effect=open_entry):
            result = self.inspect(nested.parent, max_depth=1)
        self.assertEqual(result['files'], 2)  # root file and outside/secret, each once
        self.assertGreaterEqual(result['skipped'], 1)
        self.assertTrue(result['partial'])

    def test_large_sparse_file_uses_exact_decimal_strings(self):
        with self.file.open('wb') as stream:
            stream.truncate(2**30 + 1)
        result = self.inspect(self.file)
        self.assertEqual(result['sizeBytes'], '1073741825')
        self.assertEqual(result['allocatedBytes'], str(self.file.stat().st_blocks * 512))
        self.assertEqual(result['files'], 0)
        self.assertFalse(result['partial'])
        self.assertIsNotNone(datetime.fromisoformat(result['modified']).tzinfo)

    def test_property_identity_includes_owner_and_permissions(self):
        info = self.file.lstat()
        self.assertEqual(property_identity(info),
                         (info.st_dev, info.st_ino, info.st_mode, 3,
                          info.st_mtime_ns, info.st_ctime_ns, os.getuid(), os.getgid()))

    def test_no_file_content_is_opened_or_read(self):
        original = os.open

        def open_entry(path, flags, *args, **kwargs):
            if not flags & os.O_DIRECTORY and not flags & os.O_PATH:
                raise AssertionError('file opened for I/O')
            return original(path, flags, *args, **kwargs)

        with patch('apps.native.files_properties.os.open', side_effect=open_entry), \
                patch('apps.native.files_properties.os.read', side_effect=AssertionError('content read')):
            self.assertEqual(self.inspect(self.file)['sizeBytes'], '3')
            self.assertEqual(self.inspect(self.root)['sizeBytes'], '3')

    def test_descriptors_closed_after_success_error_partial_and_cancel(self):
        before = set(os.listdir('/proc/self/fd'))
        self.inspect(self.file)
        self.inspect(self.root)
        (self.root / 'nested').mkdir()
        self.inspect(self.root, max_depth=0)
        with self.assertRaises(ValueError):
            inspect_entry(str(self.file), (0,) * 8, self.cancel)
        self.cancel.set()
        with self.assertRaises(RuntimeError):
            self.inspect(self.root)
        self.assertEqual(set(os.listdir('/proc/self/fd')), before)

    def test_global_budget_does_not_resume_ancestor_iteration(self):
        nested = self.root / 'nested'
        nested.mkdir()
        (nested / 'data').write_bytes(b'123')
        nested_inode = nested.stat().st_ino
        original = os.scandir
        now = [0.0]
        timed = [False]

        @contextmanager
        def scan(fd):
            with original(fd) as entries:
                if os.fstat(fd).st_ino == nested_inode:
                    if timed[0]:
                        now[0] = 3.0
                    yield entries
                else:
                    item = next(entry for entry in entries if entry.name == 'nested')

                    def root_entries():
                        yield item
                        raise AssertionError('ancestor iteration resumed after global budget')

                    yield root_entries()

        for timed[0] in (False, True):
            with self.subTest(timed=timed[0]), \
                    patch('apps.native.files_properties.os.scandir', side_effect=scan), \
                    patch('apps.native.files_properties._elapsed_clock', side_effect=lambda: now[0]):
                now[0] = 0.0
                result = self.inspect(self.root, limit=5000 if timed[0] else 1)
                self.assertEqual((result['files'], result['folders']), (0, 1))
                self.assertTrue(result['limited'])
                self.assertTrue(result['partial'])

    def test_time_expiring_while_enumeration_finishes_is_partial(self):
        now = [0.0]

        @contextmanager
        def scan(fd):
            def entries():
                now[0] = 3.0
                yield from ()
            yield entries()

        with patch('apps.native.files_properties.os.scandir', side_effect=scan), \
                patch('apps.native.files_properties._elapsed_clock', side_effect=lambda: now[0]):
            result = self.inspect(self.root)
        self.assertTrue(result['limited'])
        self.assertTrue(result['partial'])

    def test_cross_device_entries_are_skipped(self):
        original = os.scandir
        (self.root / 'mounted').mkdir()
        (self.root / 'mounted/secret').write_bytes(b'12345')

        class ForeignEntry:
            def __init__(inner, entry):
                inner.entry = entry

            def stat(inner, **kwargs):
                info = inner.entry.stat(**kwargs)
                values = {key: getattr(info, key) for key in dir(info) if key.startswith('st_')}
                values['st_dev'] += 1
                return SimpleNamespace(**values)

        @contextmanager
        def scan(fd):
            with original(fd) as entries:
                yield (ForeignEntry(entry) for entry in entries)

        with patch('apps.native.files_properties.os.scandir', side_effect=scan):
            result = self.inspect(self.root)
        self.assertEqual((result['files'], result['folders'], result['skipped']), (0, 0, 2))
        self.assertEqual(result['sizeBytes'], '0')
        self.assertTrue(result['partial'])

    def test_skipped_entries_spend_global_entry_budget(self):
        self.file.unlink()
        for index in range(4):
            (self.root / str(index)).symlink_to('/nonexistent')
        result = self.inspect(self.root, limit=2)
        self.assertEqual(result['skipped'], 2)
        self.assertTrue(result['limited'])
        self.assertTrue(result['partial'])

    def test_root_replaced_during_walk_is_rejected(self):
        folder = self.root / 'folder'
        folder.mkdir()
        (folder / 'data').write_bytes(b'old')
        original = os.scandir

        def scan(fd):
            folder.rename(self.root / 'old')
            folder.mkdir()
            return original(fd)

        with patch('apps.native.files_properties.os.scandir', side_effect=scan):
            with self.assertRaises(ValueError):
                self.inspect(folder)

    def test_parent_replaced_with_symlink_during_walk_is_rejected(self):
        folder = self.root / 'folder'
        folder.mkdir()
        original = os.scandir

        def scan(fd):
            self.root.rename(str(self.root) + '-moved')
            self.root.symlink_to(str(self.root) + '-moved', target_is_directory=True)
            return original(fd)

        # Restore the temporary root explicitly so TemporaryDirectory can
        # clean its original contents even when the backend raises.
        with patch('apps.native.files_properties.os.scandir', side_effect=scan):
            try:
                with self.assertRaises((OSError, ValueError)):
                    self.inspect(folder)
            finally:
                if self.root.is_symlink():
                    self.root.unlink()
                    Path(str(self.root) + '-moved').rename(self.root)

    def test_permission_change_invalidates_scan_token(self):
        expected = property_identity(self.file.stat())
        self.file.chmod(stat.S_IMODE(self.file.stat().st_mode) ^ stat.S_IXUSR)
        with self.assertRaises(ValueError):
            inspect_entry(str(self.file), expected, self.cancel)
