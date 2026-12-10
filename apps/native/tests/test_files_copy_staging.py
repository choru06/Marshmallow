"""Do not publish or clean up foreign entries in a replaced staging path."""
import os
import tempfile
import unittest
from pathlib import Path
from threading import Event
from unittest.mock import patch

from apps.native.files_copy import copy_file
from apps.native.files_mutations import directory_identity
from apps.native.files_preview import file_identity


class CopyStagingTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / 'scene.blend'
        self.source.write_bytes(b'original scene')
        self.dest = self.root / 'backup'
        self.dest.mkdir()
        self.target = self.dest / self.source.name
        self.expected = file_identity(self.source.stat())
        self.dest_id = directory_identity(self.dest.stat())

    def copy(self):
        return copy_file(str(self.source), self.expected, str(self.dest),
                         self.dest_id, Event())

    def staging(self):
        return next(self.dest.glob('.mallow-copy-*'))

    def intervene(self, action):
        sync = os.fsync

        def changed(fd):
            sync(fd)
            if directory_identity(os.fstat(fd)) != self.dest_id:
                action(self.staging())

        return patch('apps.native.files_copy.os.fsync', side_effect=changed)

    def test_replaced_staging_data_is_neither_published_nor_removed(self):
        def replace(stage):
            (stage / 'data').rename(stage / 'retired')
            (stage / 'data').write_bytes(b'foreign data')

        with self.intervene(replace), self.assertRaises((ValueError, OSError)):
            self.copy()
        self.assertFalse(self.target.exists())
        self.assertEqual((self.staging() / 'data').read_bytes(), b'foreign data')
        self.assertEqual((self.staging() / 'retired').read_bytes(), b'original scene')
        self.assertEqual(self.source.read_bytes(), b'original scene')

    def test_in_place_staging_edit_is_not_published(self):
        def rewrite(stage):
            data = stage / 'data'
            before = data.stat()
            data.write_bytes(b'changed scene!')
            os.utime(data, ns=(before.st_atime_ns, before.st_mtime_ns - 1_000_000_000))

        with self.intervene(rewrite), self.assertRaises((ValueError, OSError)):
            self.copy()
        self.assertFalse(self.target.exists())
        self.assertEqual(list(self.dest.iterdir()), [])
        self.assertEqual(self.source.read_bytes(), b'original scene')

    def test_replaced_staging_directory_is_not_removed(self):
        retired = self.root / 'retired'

        def replace(stage):
            stage.rename(retired)
            stage.mkdir()

        with self.intervene(replace), self.assertRaises((ValueError, OSError)):
            self.copy()
        self.assertFalse(self.target.exists())
        self.assertTrue(self.staging().is_dir())
        self.assertEqual(list(self.staging().iterdir()), [])
        self.assertEqual(list(retired.iterdir()), [])

    def test_replacement_after_publication_warns_and_preserves_both(self):
        link = os.link
        retired = self.root / 'retired'

        def replace(*args, **kwargs):
            link(*args, **kwargs)
            stage = self.staging()
            stage.rename(retired)
            stage.mkdir()

        with patch('apps.native.files_copy.os.link', side_effect=replace):
            self.assertIs(self.copy(), False)
        self.assertEqual(self.target.read_bytes(), b'original scene')
        self.assertTrue(self.staging().is_dir())
        self.assertEqual(list(retired.iterdir()), [])
        self.assertEqual(self.source.read_bytes(), b'original scene')

    def test_unverified_staging_entry_is_not_removed(self):
        fstat = os.fstat
        for fail_file in (False, True):
            with self.subTest(fail_file=fail_file):
                def fail(fd):
                    path = os.readlink(f'/proc/self/fd/{fd}')
                    if '.mallow-copy-' in path and path.endswith('/data') == fail_file:
                        raise OSError('staging identity unavailable')
                    return fstat(fd)

                with patch('apps.native.files_copy.os.fstat', side_effect=fail):
                    with self.assertRaises(OSError):
                        self.copy()
                self.assertFalse(self.target.exists())
                stage = self.staging()
                if fail_file:
                    self.assertTrue((stage / 'data').is_file())
                    (stage / 'data').unlink()
                else:
                    self.assertEqual(list(stage.iterdir()), [])
                stage.rmdir()

    def test_replaced_directory_before_open_is_never_adopted(self):
        real_open = os.open
        retired = self.root / 'retired'
        replacement = []

        def replace(path, flags, *args, **kwargs):
            if str(path).startswith('.mallow-copy-'):
                stage = self.dest / path
                stage.rename(retired)
                stage.mkdir()
                replacement.append(stage.stat().st_ino)
            return real_open(path, flags, *args, **kwargs)

        before = len(os.listdir('/proc/self/fd'))
        with patch('apps.native.files_copy.os.open', side_effect=replace):
            with self.assertRaises((ValueError, OSError)):
                self.copy()
        self.assertFalse(self.target.exists())
        self.assertEqual(self.staging().stat().st_ino, replacement[0])
        self.assertEqual(list(self.staging().iterdir()), [])
        self.assertEqual(list(retired.iterdir()), [])
        self.assertEqual(self.source.read_bytes(), b'original scene')
        self.assertEqual(len(os.listdir('/proc/self/fd')), before)

    def test_cancel_during_last_stage_observation_prevents_link(self):
        from apps.native.files_copy import CopyCancelled
        cancel = Event()
        real_stat = os.stat
        real_link = os.link

        def observe(path, *args, **kwargs):
            info = real_stat(path, *args, **kwargs)
            if path == 'data' and kwargs.get('dir_fd') is not None:
                cancel.set()
            return info

        with patch('apps.native.files_copy.os.stat', side_effect=observe), \
                patch('apps.native.files_copy.os.link', wraps=real_link) as link:
            with self.assertRaises(CopyCancelled):
                copy_file(str(self.source), self.expected, str(self.dest), self.dest_id, cancel)
        link.assert_not_called()
        self.assertEqual(list(self.dest.iterdir()), [])
        self.assertEqual(self.source.read_bytes(), b'original scene')

    def test_cancel_after_link_preserves_verified_copy(self):
        cancel = Event()
        real_link = os.link

        def publish(*args, **kwargs):
            real_link(*args, **kwargs)
            cancel.set()

        with patch('apps.native.files_copy.os.link', side_effect=publish):
            self.assertTrue(copy_file(str(self.source), self.expected, str(self.dest), self.dest_id, cancel))
        self.assertEqual(self.target.read_bytes(), b'original scene')
        self.assertEqual(list(self.dest.iterdir()), [self.target])
        self.assertEqual(self.source.read_bytes(), b'original scene')
