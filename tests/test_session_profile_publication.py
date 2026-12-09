#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Profile generation publishes a complete directory or no destination."""
import importlib.util
import json
import os
from pathlib import Path
import stat
import subprocess
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('session_profile', ROOT / 'companion-shell/standalone/session_profile.py')
profile = importlib.util.module_from_spec(spec)
spec.loader.exec_module(profile)


class PublicationTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix='mm-profile-publication-')
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.dest = self.root / 'session'

    def assert_clean(self):
        self.assertFalse(os.path.lexists(self.dest))
        self.assertEqual(list(self.root.iterdir()), [])

    def test_no_partial_final_path_and_final_paths_in_all_backends(self):
        original = profile.write_new
        for backend, fmt in [(backend, 'lua') for backend in profile.BACKENDS] + [('hyprland', 'conf')]:
            with self.subTest(backend=backend, fmt=fmt):
                self.dest = self.root / (backend + '-' + fmt)
                seen = []
                def write(path, *args):
                    self.assertFalse(os.path.lexists(self.dest))
                    seen.append(path.name)
                    return original(path, *args)
                with patch.object(profile, 'write_new', side_effect=write):
                    result = profile.generate(backend, self.dest, ROOT, fmt)
                self.assertEqual(result, self.dest)
                self.assertIn('profile.json', seen)
                self.assertEqual(stat.S_IMODE(self.dest.stat().st_mode), 0o700)
                data = json.loads((self.dest / 'profile.json').read_text())
                self.assertEqual(data['configuration'], str(self.dest / 'config'))
                for path in self.dest.rglob('*'):
                    if path.is_file():
                        self.assertNotIn('/proc/self/fd/', path.read_text())
                        self.assertNotIn('.mallow-profile-', path.read_text())
                for name in ('login.sh', 'shell.sh'):
                    self.assertEqual(stat.S_IMODE((self.dest / name).stat().st_mode), 0o700)
                    subprocess.run(['/bin/sh', '-n', str(self.dest / name)], check=True)
                self.assertIn(str(self.dest / 'login.sh'), (self.dest / ('marshmallow-' + backend + '.desktop')).read_text())
        self.assertEqual(len(list(self.root.iterdir())), len(profile.BACKENDS) + 1)

    def test_write_failure_leaves_no_destination_and_can_retry(self):
        original = profile.write_new
        def write(path, *args):
            original(path, *args)
            if path.name == 'login.sh':
                raise OSError('disk write failed')
        with patch.object(profile, 'write_new', side_effect=write), self.assertRaises(OSError):
            profile.generate('niri', self.dest, ROOT)
        self.assert_clean()
        self.assertEqual(profile.generate('niri', self.dest, ROOT), self.dest)
        self.assertTrue((self.dest / 'profile.json').is_file())

    def test_competing_final_directory_is_preserved(self):
        original = profile.write_new
        for empty in (True, False):
            with self.subTest(empty=empty):
                self.dest = self.root / ('empty' if empty else 'occupied')
                def write(path, *args):
                    original(path, *args)
                    if path.name == 'profile.json':
                        self.dest.mkdir(exist_ok=True)
                        if not empty:
                            (self.dest / 'external').write_text('preserve')
                with patch.object(profile, 'write_new', side_effect=write), self.assertRaises(FileExistsError):
                    profile.generate('niri', self.dest, ROOT)
                self.assertEqual([p.name for p in self.dest.iterdir()], [] if empty else ['external'])
                if not empty:
                    self.assertEqual((self.dest / 'external').read_text(), 'preserve')
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), ['empty', 'occupied'])

    def test_existing_empty_directory_file_and_dangling_link_not_replaced(self):
        for kind in ('directory', 'file', 'link'):
            with self.subTest(kind=kind):
                self.dest = self.root / kind
                if kind == 'directory':
                    self.dest.mkdir()
                elif kind == 'file':
                    self.dest.write_text('original')
                else:
                    self.dest.symlink_to(self.root / 'missing')
                before = self.dest.lstat()
                with self.assertRaises(FileExistsError):
                    profile.generate('niri', self.dest, ROOT)
                self.assertEqual(self.dest.lstat().st_ino, before.st_ino)
        self.assertEqual(len(list(self.root.iterdir())), 3)

    def test_parent_replacement_never_publishes_to_either_directory(self):
        parent = self.root / 'parent'
        parent.mkdir()
        retired = self.root / 'retired'
        self.dest = parent / 'session'
        original = profile.write_new
        def write(path, *args):
            original(path, *args)
            if path.name == 'profile.json':
                parent.rename(retired)
                parent.mkdir()
        with patch.object(profile, 'write_new', side_effect=write), self.assertRaises(OSError):
            profile.generate('niri', self.dest, ROOT)
        self.assertEqual(list(parent.iterdir()), [])
        self.assertEqual(list(retired.iterdir()), [])

    def test_file_sync_error_does_not_publish(self):
        with patch.object(profile.os, 'fsync', side_effect=OSError('disk error')), self.assertRaises(OSError):
            profile.generate('niri', self.dest, ROOT)
        self.assert_clean()

    def test_parent_sync_failure_preserves_complete_published_profile(self):
        sync = os.fsync
        parent = self.root.stat()
        def fail_parent(fd):
            if os.path.samestat(os.fstat(fd), parent):
                raise OSError('parent sync failed')
            sync(fd)
        with patch.object(profile.os, 'fsync', side_effect=fail_parent), self.assertRaises(OSError):
            profile.generate('niri', self.dest, ROOT)
        self.assertTrue((self.dest / 'profile.json').is_file())
        self.assertTrue((self.dest / 'config/xdg-desktop-portal/portals.conf').is_file())
        self.assertEqual(list(self.root.iterdir()), [self.dest])


if __name__ == '__main__':
    unittest.main()
