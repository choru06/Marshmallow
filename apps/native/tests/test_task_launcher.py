"""User-scoped desktop entry ownership and non-destructive lifecycle."""
import os
from pathlib import Path
import tempfile
import unittest
from apps.native.task_launcher import desktop_entry, photos_desktop_entry, manage_entry, data_home, DESKTOP_ID


class LauncherTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.data = Path(self.tmp.name) / 'data'
        self.entry = desktop_entry(Path('/opt/marshmallow'), Path('/opt/venv/bin/python'))
        self.path = self.data / 'applications' / DESKTOP_ID

    def test_entry_contract(self):
        text = self.entry.decode()
        self.assertIn('Exec=/opt/venv/bin/python -E -s -B -m apps.native processes\n', text)
        self.assertIn('Path=/opt/marshmallow\n', text)
        self.assertIn('TryExec=/opt/venv/bin/python\n', text)
        self.assertIn('Name[ko]=마시멜로 작업 관리자\n', text)
        self.assertNotIn('OnlyShowIn=', text)
        for value in ('relative', '/tmp/a b', '/tmp/a%f', '/tmp/a/../b', '/tmp/한글'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                desktop_entry(Path(value), Path('/usr/bin/python3'))

    def test_lifecycle_and_idempotence(self):
        self.assertEqual(manage_entry(self.data, self.entry, 'status'), 'absent')
        self.assertFalse(self.data.exists())
        self.assertEqual(manage_entry(self.data, self.entry, 'register'), 'registered')
        self.assertEqual(self.path.read_bytes(), self.entry)
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o644)
        self.assertEqual(manage_entry(self.data, self.entry, 'register'), 'registered')
        self.assertEqual(manage_entry(self.data, self.entry, 'status'), 'registered')
        self.assertEqual(manage_entry(self.data, self.entry, 'remove'), 'absent')
        self.assertFalse(self.path.exists())
        self.assertEqual(manage_entry(self.data, self.entry, 'remove'), 'absent')

    def test_custom_entry_preserved(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text('user edited')
        for action in ('status', 'register', 'remove'):
            self.assertEqual(manage_entry(self.data, self.entry, action), 'conflict')
            self.assertEqual(self.path.read_text(), 'user edited')

    def test_symlink_and_directory_preserved(self):
        self.path.parent.mkdir(parents=True)
        target = self.data / 'target'
        target.write_bytes(self.entry)
        self.path.symlink_to(target)
        for action in ('register', 'remove'):
            self.assertEqual(manage_entry(self.data, self.entry, action), 'conflict')
        self.assertTrue(self.path.is_symlink())
        self.assertEqual(target.read_bytes(), self.entry)
        self.path.unlink()
        self.path.mkdir()
        self.assertEqual(manage_entry(self.data, self.entry, 'remove'), 'conflict')

    def test_other_checkout_is_conflict(self):
        manage_entry(self.data, self.entry, 'register')
        other = desktop_entry(Path('/opt/other'), Path('/opt/venv/bin/python'))
        self.assertEqual(manage_entry(self.data, other, 'remove'), 'conflict')
        self.assertEqual(self.path.read_bytes(), self.entry)

    def test_relative_xdg_fallback(self):
        self.assertEqual(data_home({'XDG_DATA_HOME':'relative'}, Path('/home/test')), Path('/home/test/.local/share'))
        self.assertEqual(data_home({'XDG_DATA_HOME':'/tmp/data'}, Path('/home/test')), Path('/tmp/data'))

    def test_symlink_app_directory_refused(self):
        self.data.mkdir()
        target = self.data / 'target'
        target.mkdir()
        (self.data/'applications').symlink_to(target, target_is_directory=True)
        with self.assertRaises(OSError):
            manage_entry(self.data, self.entry, 'register')
        self.assertFalse((target/DESKTOP_ID).exists())

    def test_photos_entry_independent(self):
        photos_id = 'org.marshmallow.photos.desktop'
        photos = photos_desktop_entry(Path('/opt/marshmallow'), Path('/opt/venv/bin/python'))
        self.assertIn(b'-m apps.native photos\n', photos)
        self.assertEqual(manage_entry(self.data, self.entry, 'register'), 'registered')
        self.assertEqual(manage_entry(self.data, photos, 'register', photos_id), 'registered')
        self.assertEqual(manage_entry(self.data, photos, 'status', photos_id), 'registered')
        self.assertEqual(manage_entry(self.data, photos, 'remove', photos_id), 'absent')
        self.assertEqual(self.path.read_bytes(), self.entry)
        self.assertFalse((self.path.parent / photos_id).exists())
