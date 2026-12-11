# SPDX-License-Identifier: MIT
import fcntl
import json
import stat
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

    def _snapshot(self, fd, app_id):
        if not os.path.samestat(os.fstat(fd), self.root.lstat()):
            raise CompatError('registry changed')
        return self.read(fd, app_id), None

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


class ExperienceIdentityTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.registry = self.root / 'registry'
        self.registry.mkdir(mode=0o700)
        self.store = Store(self.registry)
        self.history = History(self.store)
        self.directory = self.registry / '.experience'
        self.path = self.directory / (APP + '.json')
        self.retired = self.root / 'retired'
        root = patch('apps.compat.experience.os.geteuid', return_value=1000)
        root.start()
        self.addCleanup(root.stop)

    def add(self, code=0):
        return self.history.append(APP, plan_digest(self.store.current), code, 123)

    def inject(self, operation, mutation, *, directory=False):
        original = os.fsync
        fired = []

        def sync(fd):
            original(fd)
            info = os.fstat(fd)
            if not fired and (os.path.samestat(info, self.directory.stat()) if directory
                              else stat.S_ISREG(info.st_mode)):
                fired.append(True)
                mutation()

        before = len(os.listdir('/proc/self/fd'))
        with patch.object(os, 'fsync', side_effect=sync):
            with self.assertRaises(CompatError):
                operation()
        self.assertEqual(fired, [True])
        self.assertEqual(len(os.listdir('/proc/self/fd')), before)

    def test_removed_directory_during_creation_never_uses_working_directory(self):
        original = os.fsync
        fired = []
        def sync(fd):
            original(fd)
            if not fired and os.path.samestat(os.fstat(fd), self.registry.stat()):
                fired.append(True)
                self.directory.rmdir()
        cwd = Path.cwd()
        try:
            os.chdir(self.root)
            with patch.object(os, 'fsync', side_effect=sync):
                with self.assertRaises(CompatError):
                    self.add()
            self.assertEqual(fired, [True])
            self.assertFalse((self.root / self.path.name).exists())
            self.assertEqual(list(self.root.glob('.tmp-*')), [])
        finally:
            os.chdir(cwd)

    def test_replaced_stage_is_preserved(self):
        self.add()
        raw = self.path.read_bytes()
        stage = []
        def replace_stage():
            stage.append(next(self.directory.glob('.tmp-*')))
            stage[0].rename(self.retired)
            stage[0].write_bytes(b'foreign')
        self.inject(lambda: self.add(7), replace_stage)
        self.assertEqual(stage[0].read_bytes(), b'foreign')
        self.assertEqual(self.path.read_bytes(), raw)

    def test_mutated_stage_is_not_published(self):
        self.add()
        raw = self.path.read_bytes()
        self.inject(lambda: self.add(7), lambda: next(self.directory.glob('.tmp-*')).write_bytes(b'foreign'))
        self.assertEqual(self.path.read_bytes(), raw)
        self.assertEqual(list(self.directory.glob('.tmp-*')), [])

    def test_old_record_replacement_is_not_overwritten(self):
        run = self.add()
        raw = self.path.read_bytes()
        def replace_record():
            self.path.rename(self.retired)
            self.path.write_bytes(b'foreign')
            self.path.chmod(0o600)
        self.inject(lambda: self.history.rate(APP, run['id'], 'works'), replace_record)
        self.assertEqual(self.path.read_bytes(), b'foreign')
        self.assertEqual(self.retired.read_bytes(), raw)

    def test_old_record_in_place_change_is_not_overwritten(self):
        self.add()
        self.inject(lambda: self.add(7), lambda: self.path.write_bytes(b'foreign'))
        self.assertEqual(self.path.read_bytes(), b'foreign')

    def test_first_record_late_collision_is_preserved(self):
        self.directory.mkdir(mode=0o700)
        def collide():
            self.path.write_bytes(b'foreign')
            self.path.chmod(0o600)
        self.inject(self.add, collide)
        self.assertEqual(self.path.read_bytes(), b'foreign')

    def test_collision_at_initial_link_is_preserved(self):
        self.directory.mkdir(mode=0o700)
        original = os.link
        fired = []
        def collide(*args, **kwargs):
            fired.append(True)
            self.path.write_bytes(b'foreign')
            self.path.chmod(0o600)
            return original(*args, **kwargs)
        with patch.object(os, 'link', side_effect=collide), self.assertRaises(CompatError):
            self.add()
        self.assertEqual(fired, [True])
        self.assertEqual(self.path.read_bytes(), b'foreign')
        self.assertEqual(list(self.directory.glob('.tmp-*')), [])

    def test_recorded_execute_preserves_exit_when_history_folder_disappears(self):
        original = os.fsync
        fired = []
        def sync(fd):
            original(fd)
            if not fired and os.path.samestat(os.fstat(fd), self.registry.stat()):
                fired.append(True)
                self.directory.rmdir()
        cwd = Path.cwd()
        try:
            os.chdir(self.root)
            with patch.object(os, 'fsync', side_effect=sync):
                self.assertEqual(recorded_execute(self.store, APP, self.store.current, lambda _: 7), 7)
            self.assertEqual(fired, [True])
            self.assertFalse((self.root / self.path.name).exists())
        finally:
            os.chdir(cwd)

    def test_replaced_experience_folder_is_not_written(self):
        self.add()
        raw = self.path.read_bytes()
        def replace_directory():
            self.directory.rename(self.retired)
            self.directory.mkdir(mode=0o700)
        self.inject(lambda: self.add(7), replace_directory)
        self.assertFalse(self.path.exists())
        self.assertEqual((self.retired / self.path.name).read_bytes(), raw)
        self.assertEqual(list(self.retired.glob('.tmp-*')), [])

    def test_replaced_registry_is_not_written(self):
        self.add()
        raw = self.path.read_bytes()
        def replace_registry():
            self.registry.rename(self.retired)
            self.registry.mkdir(mode=0o700)
        self.inject(lambda: self.add(7), replace_registry)
        self.assertEqual((self.retired / '.experience' / self.path.name).read_bytes(), raw)
        self.assertFalse(self.directory.exists())

    def test_final_name_replacement_is_not_success(self):
        self.add()
        def replace_record():
            self.path.rename(self.retired)
            self.path.write_bytes(b'foreign')
            self.path.chmod(0o600)
        self.inject(lambda: self.add(7), replace_record, directory=True)
        self.assertEqual(self.path.read_bytes(), b'foreign')

    def test_clear_recreated_record_is_not_success(self):
        self.add()
        def recreate():
            self.path.write_bytes(b'foreign')
            self.path.chmod(0o600)
        self.inject(lambda: self.history.clear(APP), recreate, directory=True)
        self.assertEqual(self.path.read_bytes(), b'foreign')

    def test_read_replaced_during_parse_is_not_success(self):
        self.add()
        original = json.loads
        fired = []
        def load(*args, **kwargs):
            result = original(*args, **kwargs)
            if not fired:
                fired.append(True)
                self.path.rename(self.retired)
                self.path.write_bytes(b'foreign')
                self.path.chmod(0o600)
            return result
        with patch.object(json, 'loads', side_effect=load), self.assertRaises(CompatError):
            self.history.view(APP)
        self.assertEqual(fired, [True])
        self.assertEqual(self.path.read_bytes(), b'foreign')


if __name__ == '__main__':
    unittest.main()
