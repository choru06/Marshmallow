# SPDX-License-Identifier: MIT
import fcntl
import os
from pathlib import Path
import tempfile
import unittest
from dataclasses import dataclass
from unittest.mock import Mock, patch

from apps.compat.core import CompatError
from apps.compat.experience import History, recorded_execute, plan_digest

APP = 'a' * 32


@dataclass(frozen=True)
class Plan:
    engine: str = 'wine'
    argv: tuple = ('wine', '/private/program.exe')
    environment: tuple = (('WINEPREFIX', '/private/prefix'),)
    operation: str = 'launch'


class Store:
    def __init__(self, root):
        self.root = root
        self.current = Plan()
        self.present = True

    def filename(self, app_id):
        if app_id != APP:
            raise CompatError('unknown app')
        return app_id + '.json'

    def open_dir(self):
        return os.open(self.root, os.O_RDONLY | os.O_DIRECTORY)

    def lock_write(self, fd):
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def read(self, fd, app_id):
        self.filename(app_id)
        if not self.present:
            raise CompatError('removed')
        return {'engine': 'wine'}

    def plan(self, app_id):
        self.filename(app_id)
        if self.current is None:
            raise CompatError('missing engine')
        return self.current


class ExperienceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(Path(tmp.name))
        self.history = History(self.store)
        root = patch('apps.compat.experience.os.geteuid', return_value=1000)
        root.start()
        self.addCleanup(root.stop)

    def add(self, code=0):
        return self.history.append(APP, plan_digest(self.store.current), code, 123)

    def test_read_empty_does_not_create(self):
        result = self.history.view(APP)
        self.assertEqual(result['runs'], [])
        self.assertEqual(list(self.store.root.iterdir()), [])

    def test_result_is_invocation_not_success_and_no_sensitive_payload(self):
        for code in (0, 7, -15):
            self.add(code)
        result = self.history.view(APP)
        self.assertEqual([row['returncode'] for row in result['runs']], [-15, 7, 0])
        self.assertEqual(result['verification'], 'local-invocation-and-user-report-only')
        self.assertTrue(all(row['verdict'] == 'untested' and row['current_plan'] for row in result['runs']))
        self.assertNotIn('/private/', str(result))
        raw = (self.store.root / '.experience' / (APP + '.json')).read_text()
        self.assertNotIn('/private/', raw)
        self.assertNotIn('argv', raw)

    def test_explicit_feedback_and_changed_plan(self):
        run = self.add()
        result = self.history.rate(APP, run['id'], 'works')
        self.assertEqual(result['verdict'], 'works')
        self.assertTrue(self.history.view(APP)['runs'][0]['current_plan'])
        self.store.current = Plan(argv=('other-wine', '/private/program.exe'))
        self.assertFalse(self.history.view(APP)['runs'][0]['current_plan'])
        self.store.current = None
        self.assertIsNone(self.history.view(APP)['runs'][0]['current_plan'])
        for verdict in ('arbitrary', None, ['works']):
            with self.assertRaises(CompatError):
                self.history.rate(APP, run['id'], verdict)
        with self.assertRaises(CompatError):
            self.history.rate(APP, 'b' * 32, 'works')

    def test_bounded_and_clear(self):
        for i in range(25):
            self.add(i)
        rows = self.history.view(APP)['runs']
        self.assertEqual(len(rows), 20)
        self.assertEqual([row['returncode'] for row in rows], list(range(24, 4, -1)))
        self.history.clear(APP)
        self.assertEqual(self.history.view(APP)['runs'], [])

    def test_corruption_and_symlink_refused_without_overwrite(self):
        self.add()
        path = self.store.root / '.experience' / (APP + '.json')
        path.write_text('{"version":1,"runs":[],"runs":[]}')
        before = path.read_bytes()
        with self.assertRaises(CompatError):
            self.add()
        self.assertEqual(path.read_bytes(), before)
        path.unlink()
        outside = self.store.root / 'outside'
        outside.write_text('unchanged')
        path.symlink_to(outside)
        with self.assertRaises(CompatError):
            self.add()
        self.assertEqual(outside.read_text(), 'unchanged')

    def test_recorded_execute_preserves_exit_and_exception(self):
        self.assertEqual(recorded_execute(self.store, APP, self.store.current, lambda _: 8), 8)
        self.assertEqual(self.history.view(APP)['runs'][0]['returncode'], 8)
        runner = Mock(side_effect=CompatError('not started'))
        with self.assertRaises(CompatError):
            recorded_execute(self.store, APP, self.store.current, runner)
        self.assertEqual(len(self.history.view(APP)['runs']), 1)
        with patch.object(History, 'append', side_effect=OSError('disk error')):
            self.assertEqual(recorded_execute(self.store, APP, self.store.current, lambda _: 3), 3)

    def test_removed_app_and_root_no_write(self):
        self.store.present = False
        with self.assertRaises(CompatError):
            self.add()
        self.assertFalse((self.store.root / '.experience').exists())
        self.store.present = True
        with patch('apps.compat.experience.os.geteuid', return_value=0), self.assertRaises(CompatError):
            self.add()
        self.assertFalse((self.store.root / '.experience').exists())

    def test_cleanup_uses_existing_catalog_lock_and_unlinks_only_record(self):
        self.add()
        fd = self.store.open_dir()
        try:
            self.store.lock_write(fd)
            History.clear_locked(fd, APP)
        finally:
            os.close(fd)
        self.assertEqual(self.history.view(APP)['runs'], [])


if __name__ == '__main__':
    unittest.main()
