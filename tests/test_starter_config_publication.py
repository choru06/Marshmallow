# SPDX-License-Identifier: MIT
"""Starter configuration publication is bound to owned inodes."""
import importlib.util
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch

MODULE = Path(__file__).resolve().parents[1] / 'companion-shell/standalone/install_compositor.py'
spec = importlib.util.spec_from_file_location('install_compositor', MODULE)
ic = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ic)


class StarterConfigPublicationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.parent = self.root / 'config'
        self.parent.mkdir()
        self.target = self.parent / 'compositor.toml'
        self.payload = b'# intended configuration\n'

    def publish(self):
        return ic.publish_new_config(self.target, self.payload)

    def test_stage_replacement_is_neither_published_nor_deleted(self):
        sync = os.fsync
        displaced = self.root / 'original-stage'
        replaced = []

        def swap(fd):
            sync(fd)
            if stat.S_ISREG(os.fstat(fd).st_mode):
                stage = next(self.parent.glob('.compositor.toml.*'))
                stage.rename(displaced)
                stage.write_bytes(b'foreign')
                replaced.append(stage)

        with patch.object(ic.os, 'fsync', side_effect=swap):
            with self.assertRaises(OSError):
                self.publish()
        self.assertEqual(len(replaced), 1)
        self.assertEqual(replaced[0].read_bytes(), b'foreign')
        self.assertEqual(displaced.read_bytes(), self.payload)
        self.assertFalse(self.target.exists())

    def test_parent_replacement_before_publication_preserves_both_directories(self):
        sync = os.fsync
        displaced = self.root / 'original-directory'

        def swap(fd):
            sync(fd)
            if stat.S_ISREG(os.fstat(fd).st_mode):
                stage = next(self.parent.glob('.compositor.toml.*'))
                self.parent.rename(displaced)
                self.parent.mkdir()
                (self.parent / stage.name).write_bytes(b'foreign')

        with patch.object(ic.os, 'fsync', side_effect=swap):
            with self.assertRaises(OSError):
                self.publish()
        self.assertFalse(self.target.exists())
        self.assertEqual([p.read_bytes() for p in self.parent.iterdir()], [b'foreign'])
        self.assertEqual(list(displaced.iterdir()), [])

    def test_replacement_during_directory_sync_is_not_success(self):
        sync = os.fsync
        displaced = self.root / 'original-config'

        def swap(fd):
            sync(fd)
            if stat.S_ISDIR(os.fstat(fd).st_mode) and self.target.exists():
                self.target.rename(displaced)
                self.target.write_bytes(b'foreign')

        with patch.object(ic.os, 'fsync', side_effect=swap):
            with self.assertRaises(OSError):
                self.publish()
        self.assertEqual(self.target.read_bytes(), b'foreign')
        self.assertEqual(displaced.read_bytes(), self.payload)
        self.assertEqual(list(self.parent.iterdir()), [self.target])

    def test_link_time_extra_alias_is_not_success(self):
        link = os.link
        alias = self.root / 'alias'

        def extra(*args, **kwargs):
            link(*args, **kwargs)
            link(self.target, alias)

        with patch.object(ic.os, 'link', side_effect=extra):
            with self.assertRaises(OSError):
                self.publish()
        self.assertEqual(self.target.read_bytes(), self.payload)
        self.assertTrue(os.path.samefile(self.target, alias))

    def test_durable_publish_and_existing_file_preservation(self):
        sync = os.fsync
        events = []

        def observe(fd):
            events.append((stat.S_ISDIR(os.fstat(fd).st_mode), self.target.exists()))
            sync(fd)

        with patch.object(ic.os, 'fsync', side_effect=observe):
            self.assertTrue(self.publish())
        self.assertEqual(events, [(False, False), (True, True)])
        self.assertEqual(self.target.read_bytes(), self.payload)
        self.assertEqual(stat.S_IMODE(self.target.stat().st_mode), 0o644)
        self.assertEqual(self.target.stat().st_nlink, 1)
        self.assertFalse(ic.publish_new_config(self.target, b'other'))
        self.assertEqual(self.target.read_bytes(), self.payload)
        self.assertEqual(list(self.parent.iterdir()), [self.target])

    def test_user_selected_symlink_directory_is_supported(self):
        actual = self.root / 'actual-config'
        actual.mkdir()
        self.parent.rmdir()
        self.parent.symlink_to(actual, target_is_directory=True)
        self.assertTrue(self.publish())
        self.assertEqual((actual / self.target.name).read_bytes(), self.payload)


if __name__ == '__main__':
    unittest.main()
