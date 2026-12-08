"""Shared desktop-entry path policy for all native launcher types."""
import shlex
import unittest

from apps.native import compat_launcher as compat
from apps.native import task_launcher as task


class LauncherPathTests(unittest.TestCase):
    def entries(self, root, python):
        app_id = 'a' * 32
        return [(task.desktop_entry(root, python), ['processes']),
                (compat.desktop_entry(root, python), ['compat']),
                (compat.app_desktop_entry(root, python, app_id, '한글 App'),
                 ['compat', '--app-id', app_id])]

    def test_spaced_and_trailing_space_paths(self):
        for root, python in (('/opt/My Project', '/opt/Python Env/bin/python'),
                             ('/opt/My Project ', '/opt/Python Env/bin/python '),
                             ('/opt/My Project', '/usr/bin/python3')):
            for entry, tail in self.entries(root, python):
                values = dict(line.split('=', 1) for line in entry.decode().splitlines()[1:])
                self.assertEqual(shlex.split(values['Exec']),
                                 [python, '-E', '-s', '-B', '-m', 'apps.native', *tail])
                self.assertEqual(values['TryExec'], python.replace(' ', r'\s'))
                self.assertEqual(values['Path'], root.replace(' ', r'\s'))

    def test_ordinary_paths_keep_existing_bytes(self):
        for entry, tail in self.entries('/opt/mallow', '/usr/bin/python3'):
            text = entry.decode()
            self.assertIn('Exec=/usr/bin/python3 -E -s -B -m apps.native ' + ' '.join(tail) + '\n', text)
            self.assertIn('TryExec=/usr/bin/python3\nPath=/opt/mallow\n', text)

    def test_reject_unsafe_path_for_every_launcher_and_key(self):
        generators = (task.desktop_entry, compat.desktop_entry,
                      lambda root, python: compat.app_desktop_entry(root, python, 'a' * 32, 'App'))
        for generator in generators:
            for value in ('relative', '/tmp/a%f', '/tmp/a/../b', '/tmp/한글', '/tmp/a\nb',
                          '/tmp/a\tb', '/tmp/a"b', '/tmp/a$b', '/tmp/a\\b', '/tmp/a;b'):
                for root, python in ((value, '/usr/bin/python3'), ('/opt/mallow', value)):
                    with self.subTest(value=value, generator=generator), self.assertRaises(ValueError):
                        generator(root, python)
        with self.assertRaises(ValueError):
            task.safe_path('/tmp/a b')

    def test_app_id_and_name_validation_unchanged(self):
        for app_id, name in (('bad', 'App'), ('a' * 32, 'a\nb'), ('a' * 32, 'a\u202eb')):
            with self.assertRaises(ValueError):
                compat.app_desktop_entry('/opt/mallow', '/usr/bin/python3', app_id, name)
