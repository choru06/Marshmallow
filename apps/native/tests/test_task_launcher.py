"""User-scoped desktop entry ownership and non-destructive lifecycle."""
import os
from pathlib import Path
import tempfile
import unittest
from apps.native.task_launcher import desktop_entry, manage_entry, data_home, DESKTOP_ID, safe_path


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
        for value in ('relative', '/tmp/a%f', '/tmp/a/../b', '/tmp/한글', '/tmp/a\nb', '/tmp/a\tb', '/tmp/a\x00b', '/tmp/a"b', '/tmp/a$b', '/tmp/a\\b', '/tmp/a;b'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                desktop_entry(Path(value), Path('/usr/bin/python3'))

    def test_paths_with_spaces_are_encoded_by_key_type(self):
        import shlex
        for root, python in (('/opt/My Project', '/opt/Python Env/bin/python'),
                             ('/opt/My Project ', '/opt/Python Env/bin/python '),
                             ('/opt/My Project', '/usr/bin/python3')):
            with self.subTest(root=root, python=python):
                entry = desktop_entry(root, python).decode()
                values = dict(line.split('=', 1) for line in entry.splitlines()[1:])
                self.assertEqual(shlex.split(values['Exec']),
                                 [python, '-E', '-s', '-B', '-m', 'apps.native', 'processes'])
                self.assertEqual(values['Path'].replace('\\s', ' '), root)
                self.assertEqual(values['TryExec'].replace('\\s', ' '), python)
                self.assertEqual(values['Path'], root.replace(' ', '\\s'))
                self.assertEqual(values['TryExec'], python.replace(' ', '\\s'))
        # Raw-path consumers must not silently inherit the new quoting policy.
        with self.assertRaises(ValueError):
            safe_path('/tmp/a b')

    def test_spaced_entry_lifecycle_and_distinct_path_conflict(self):
        entry = desktop_entry('/opt/My Project', '/opt/Python Env/bin/python')
        self.assertEqual(manage_entry(self.data, entry, 'register'), 'registered')
        self.assertEqual(manage_entry(self.data, entry, 'status'), 'registered')
        self.assertEqual(manage_entry(self.data, self.entry, 'remove'), 'conflict')
        self.assertEqual(self.path.read_bytes(), entry)
        self.assertEqual(manage_entry(self.data, entry, 'remove'), 'absent')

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
