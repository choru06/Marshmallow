"""User-scoped desktop entry ownership and non-destructive lifecycle."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from apps.native.task_launcher import desktop_entry, manage_entry, data_home, DESKTOP_ID, PHOTO_DESKTOP_ID
from apps.native.photos_launcher import desktop_entry as photo_entry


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

    def test_photos_entry_is_independent_and_preserves_user_changes(self):
        entry = photo_entry(Path('/opt/marshmallow'), Path('/opt/venv/bin/python'))
        self.assertIn(b'-m apps.native photos -- %f\n', entry)
        self.assertIn(b'MimeType=image/png;image/jpeg;image/webp;image/bmp;\n', entry)
        self.assertEqual(manage_entry(self.data, self.entry, 'register'), 'registered')
        self.assertEqual(manage_entry(self.data, entry, 'register', desktop_id=PHOTO_DESKTOP_ID), 'registered')
        photo = self.path.parent / PHOTO_DESKTOP_ID
        self.assertEqual(photo.read_bytes(), entry)
        self.assertEqual(self.path.read_bytes(), self.entry)
        photo.write_text('user edited')
        self.assertEqual(manage_entry(self.data, entry, 'remove', desktop_id=PHOTO_DESKTOP_ID), 'conflict')
        self.assertEqual(photo.read_text(), 'user edited')
        with self.assertRaises(ValueError):
            manage_entry(self.data, entry, 'register', desktop_id='../unsafe')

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

    def test_publishes_open_inode_and_preserves_replaced_stage(self):
        original_link = os.link
        replacement = b'other writer'
        saved = self.data / 'saved-original'
        stage_path = []
        def race(source, destination, **kwargs):
            stages = list(self.path.parent.glob('.mallow-task-*'))
            self.assertEqual(len(stages), 1)
            stages[0].rename(saved)
            stages[0].write_bytes(replacement)
            stage_path.append(stages[0])
            return original_link(source, destination, **kwargs)
        with patch('apps.native.task_launcher.os.link', side_effect=race):
            self.assertEqual(manage_entry(self.data, self.entry, 'register'), 'registered')
        self.assertEqual(self.path.read_bytes(), self.entry)
        self.assertEqual(saved.read_bytes(), self.entry)
        self.assertEqual(stage_path[0].read_bytes(), replacement)

    def test_failed_publication_cleans_own_stage(self):
        with patch('apps.native.task_launcher.os.link', side_effect=OSError('publication failed')):
            with self.assertRaises(OSError):
                manage_entry(self.data, self.entry, 'register')
        self.assertFalse(self.path.exists())
        self.assertEqual(list(self.path.parent.iterdir()), [])
