"""Pin inspected entries and retire staging FDs even if wrapping fails."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from apps.native import task_launcher as launcher


class LauncherDescriptorTests(unittest.TestCase):
    def setUp(self):
        self.data = Path(self.enterContext(TemporaryDirectory()))
        self.folder = self.data / 'applications'
        self.folder.mkdir(mode=0o700)
        self.path = self.folder / launcher.DESKTOP_ID
        self.entry = b'expected entry'
        self.previous = b'old entry'

    def manage(self, action, **kwargs):
        return launcher.manage_entry(self.data, self.entry, action, **kwargs)

    def test_replacement_fifo_is_never_opened_for_reading(self):
        self.path.write_bytes(self.entry)
        open_fd = os.open
        retired = self.folder / 'retired'
        observed = []

        def replace(name, flags, *args, **kwargs):
            if name == self.path.name and not observed:
                self.path.rename(retired)
                os.mkfifo(self.path)
                observed.append(flags)
            return open_fd(name, flags, *args, **kwargs)

        with patch.object(launcher.os, 'open', side_effect=replace):
            self.assertEqual(self.manage('status'), 'conflict')
        self.assertEqual(len(observed), 1)
        self.assertTrue(observed[0] & os.O_PATH)
        self.assertTrue(self.path.is_fifo())
        self.assertEqual(retired.read_bytes(), self.entry)

    def test_read_stream_failure_closes_all_descriptors(self):
        self.path.write_bytes(self.entry)
        before = len(os.listdir('/proc/self/fd'))
        with patch.object(launcher.os, 'fdopen', side_effect=OSError('wrapper failed')):
            with self.assertRaisesRegex(OSError, 'wrapper failed'):
                self.manage('status')
        self.assertEqual(len(os.listdir('/proc/self/fd')), before)
        self.assertEqual(self.manage('status'), 'registered')

    def test_register_and_upgrade_stream_failure_cleans_owned_stage(self):
        original = os.fdopen
        for upgrade in (False, True):
            with self.subTest(upgrade=upgrade):
                if upgrade:
                    self.path.write_bytes(self.previous)
                before = len(os.listdir('/proc/self/fd'))
                def fail(fd, mode, *args, **kwargs):
                    if mode == 'wb':
                        raise OSError('wrapper failed')
                    return original(fd, mode, *args, **kwargs)
                with patch.object(launcher.os, 'fdopen', side_effect=fail):
                    with self.assertRaisesRegex(OSError, 'wrapper failed'):
                        self.manage('register', legacy=(self.previous,))
                self.assertEqual(len(os.listdir('/proc/self/fd')), before)
                self.assertEqual(list(self.folder.iterdir()), [self.path] if upgrade else [])
                if upgrade:
                    self.assertEqual(self.path.read_bytes(), self.previous)
                self.assertEqual(self.manage('register', legacy=(self.previous,)), 'registered')
                self.assertEqual(self.path.read_bytes(), self.entry)
                self.path.unlink()

    def test_replaced_stage_survives_wrapper_failure(self):
        retired = self.folder / 'retired'
        before = len(os.listdir('/proc/self/fd'))
        def replace(fd, mode, *args, **kwargs):
            stage, = self.folder.glob('.mallow-task-*')
            stage.rename(retired)
            stage.write_bytes(b'external')
            raise OSError('wrapper failed')
        with patch.object(launcher.os, 'fdopen', side_effect=replace):
            with self.assertRaisesRegex(OSError, 'wrapper failed'):
                self.manage('register')
        self.assertEqual(len(os.listdir('/proc/self/fd')), before)
        stage, = self.folder.glob('.mallow-task-*')
        self.assertEqual(stage.read_bytes(), b'external')
        self.assertEqual(retired.read_bytes(), b'')
        self.assertFalse(self.path.exists())

    def test_register_preserves_stage_edited_during_file_sync(self):
        original = os.fsync
        edited = []

        def change(fd):
            original(fd)
            stages = list(self.folder.glob('.mallow-task-*'))
            if stages and not edited:
                stage = stages[0]
                stage.write_bytes(b'outside edit')
                edited.append(stage)

        with patch.object(launcher.os, 'fsync', side_effect=change):
            with self.assertRaisesRegex(ValueError, 'staging file changed'):
                self.manage('register')
        self.assertFalse(self.path.exists())
        self.assertEqual(edited[0].read_bytes(), b'outside edit')

    def test_register_final_read_cannot_report_retired_directory(self):
        original = launcher._inspect
        retired = self.data / 'retired'

        def change(*args):
            result = original(*args)
            if result[0] == 'registered':
                self.folder.rename(retired)
                self.folder.mkdir(mode=0o700)
                self.path.write_bytes(b'external')
            return result

        with patch.object(launcher, '_inspect', side_effect=change):
            with self.assertRaises(PermissionError):
                self.manage('register')
        self.assertEqual(self.path.read_bytes(), b'external')
        self.assertEqual((retired / self.path.name).read_bytes(), self.entry)

    def test_upgrade_final_directory_sync_replacement_is_not_success(self):
        import stat
        self.path.write_bytes(self.previous)
        original = os.fsync
        syncs = []

        def change(fd):
            original(fd)
            if stat.S_ISDIR(os.fstat(fd).st_mode):
                syncs.append(1)
                if len(syncs) == 2:
                    other = self.folder / 'replacement'
                    other.write_bytes(b'external')
                    other.replace(self.path)

        with patch.object(launcher.os, 'fsync', side_effect=change):
            self.assertEqual(self.manage('register', legacy=(self.previous,)), 'conflict')
        self.assertEqual(len(syncs), 2)
        self.assertEqual(self.path.read_bytes(), b'external')

    def test_upgrade_preserves_legacy_and_stage_edited_during_file_sync(self):
        self.path.write_bytes(self.previous)
        original = os.fsync
        edited = []

        def change(fd):
            original(fd)
            stages = list(self.folder.glob('.mallow-upgrade-*'))
            if stages and not edited:
                stage = stages[0]
                stage.write_bytes(b'outside edit')
                edited.append(stage)

        with patch.object(launcher.os, 'fsync', side_effect=change):
            with self.assertRaisesRegex(OSError, 'preserved as'):
                self.manage('register', legacy=(self.previous,))
        self.assertEqual(self.path.read_bytes(), self.previous)
        self.assertEqual(edited[0].read_bytes(), b'outside edit')
