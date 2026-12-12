#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Exercise real process contention in the private App Lab store."""
import fcntl
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from apps.lab.storage import LabError, Store, atomic_write


class LabStorageTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.env = {**os.environ, 'HOME': temporary.name,
                    'XDG_DATA_HOME': temporary.name + '/data',
                    'XDG_CACHE_HOME': temporary.name + '/cache'}
        self.store = Store(self.env)
        with self.store.locked():
            self.store.write({'version': 1, 'icons': {}, 'profiles': {'one': {'engine': 'qt'}}})

    def compete(self):
        # A separate process has its own lock descriptor. The timeout is a
        # safety net for the regression, not a speed assertion.
        code = '''import json
from apps.lab.storage import LabError, Store
store = Store()
try:
    with store.locked():
        state = store.read()
        state['profiles']['two'] = {'engine': 'gtk3'}
        store.write(state)
except LabError as error:
    print(json.dumps({'ok': False, 'code': error.code, 'message': str(error)}))
else:
    print(json.dumps({'ok': True}))
'''
        result = subprocess.run([sys.executable, '-B', '-c', code],
                                cwd=ROOT, env=self.env, capture_output=True,
                                text=True, check=True, timeout=2)
        self.assertEqual(result.stderr, '')
        return json.loads(result.stdout)

    def test_contended_writer_returns_busy_without_touching_state(self):
        original = self.store.path.read_bytes()
        with self.store.locked():
            reply = self.compete()
            self.assertFalse(reply['ok'])
            self.assertEqual(reply['code'], 'storage-busy')
            self.assertIn('다시', reply['message'])
            self.assertEqual(self.store.path.read_bytes(), original)
            self.assertEqual(Store(self.env).read()['profiles'], {'one': {'engine': 'qt'}})
            self.assertEqual({path.name for path in self.store.root.iterdir()}, {'state.json', 'state.lock'})
        self.assertEqual(self.compete(), {'ok': True})
        self.assertEqual(self.store.read()['profiles'], {'one': {'engine': 'qt'}, 'two': {'engine': 'gtk3'}})

    def test_replaced_lock_cannot_admit_second_writer(self):
        original = self.store.path.read_bytes()
        lock = self.store.root / 'state.lock'
        with self.store.locked():
            lock.rename(self.store.root / 'old.lock')
            lock.touch(mode=0o600)
            reply = self.compete()
            self.assertFalse(reply['ok'])
            self.assertEqual(reply['code'], 'storage-busy')
            self.assertEqual(self.store.path.read_bytes(), original)
        self.assertEqual(self.compete(), {'ok': True})

    def test_deleted_lock_cannot_admit_second_writer(self):
        original = self.store.path.read_bytes()
        lock = self.store.root / 'state.lock'
        with self.store.locked():
            lock.unlink()
            reply = self.compete()
            self.assertFalse(reply['ok'])
            self.assertEqual(reply['code'], 'storage-busy')
            self.assertFalse(lock.exists())
            self.assertEqual(self.store.path.read_bytes(), original)
        self.assertEqual(self.compete(), {'ok': True})

    def test_legacy_file_lock_is_still_honored(self):
        original = self.store.path.read_bytes()
        fd = os.open(self.store.root / 'state.lock', os.O_RDWR)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            reply = self.compete()
            self.assertFalse(reply['ok'])
            self.assertEqual(reply['code'], 'storage-busy')
            self.assertEqual(self.store.path.read_bytes(), original)
        finally:
            os.close(fd)
        self.assertEqual(self.compete(), {'ok': True})

    def test_lock_is_released_after_failed_operation(self):
        with self.assertRaisesRegex(ValueError, 'operation failed'):
            with self.store.locked():
                raise ValueError('operation failed')
        self.assertEqual(self.compete(), {'ok': True})

    def test_unrelated_lock_errors_are_not_reported_as_contention(self):
        original = self.store.path.read_bytes()
        with patch('apps.lab.storage.fcntl.flock', side_effect=PermissionError('denied')):
            with self.assertRaises(PermissionError):
                with self.store.locked():
                    self.fail('entered without lock')
        self.assertEqual(self.store.path.read_bytes(), original)
        self.assertEqual(self.compete(), {'ok': True})


class AtomicWriteBoundaryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / 'store'
        self.root.mkdir()
        self.path = self.root / 'state.json'
        self.path.write_bytes(b'old')

    def _during_sync(self, mutation, *, directory=False):
        sync = os.fsync

        def inject(fd):
            sync(fd)
            if stat.S_ISDIR(os.fstat(fd).st_mode) == directory:
                mutation()

        return patch('apps.lab.storage.os.fsync', side_effect=inject)

    def test_replaced_stage_not_published(self):
        def mutate():
            stage, = self.root.glob('.pending-*')
            stage.rename(self.root / 'saved-stage')
            stage.write_bytes(b'unrelated')
        with self._during_sync(mutate):
            with self.assertRaises(OSError):
                atomic_write(self.path, b'new')
        self.assertEqual(self.path.read_bytes(), b'old')
        stage, = self.root.glob('.pending-*')
        self.assertEqual(stage.read_bytes(), b'unrelated')

    def test_failed_sync_preserves_replacement_stage(self):
        def mutate():
            stage, = self.root.glob('.pending-*')
            stage.rename(self.root / 'saved-stage')
            stage.write_bytes(b'unrelated')
            raise OSError('sync failed')
        with self._during_sync(mutate):
            with self.assertRaisesRegex(OSError, 'sync failed'):
                atomic_write(self.path, b'new')
        self.assertEqual(self.path.read_bytes(), b'old')
        stage, = self.root.glob('.pending-*')
        self.assertEqual(stage.read_bytes(), b'unrelated')

    def test_parent_replaced_during_write(self):
        moved = self.root.with_name('moved')

        def mutate():
            self.root.rename(moved)
            self.root.mkdir()
            self.path.write_bytes(b'unrelated')
            stage, = moved.glob('.pending-*')
            (self.root / stage.name).write_bytes(b'other stage')
        with self._during_sync(mutate):
            with self.assertRaises(OSError):
                atomic_write(self.path, b'new')
        self.assertEqual(self.path.read_bytes(), b'unrelated')
        self.assertEqual((moved / self.path.name).read_bytes(), b'old')
        stage, = self.root.glob('.pending-*')
        self.assertEqual(stage.read_bytes(), b'other stage')
        self.assertEqual(list(moved.glob('.pending-*')), [])

    def test_destination_replaced_during_write(self):
        def mutate():
            self.path.rename(self.root / 'saved-state')
            self.path.write_bytes(b'unrelated')
        with self._during_sync(mutate):
            with self.assertRaises(OSError):
                atomic_write(self.path, b'new')
        self.assertEqual(self.path.read_bytes(), b'unrelated')
        self.assertEqual(list(self.root.glob('.pending-*')), [])

    def test_destination_replaced_during_directory_sync(self):
        def mutate():
            self.path.rename(self.root / 'saved-state')
            self.path.write_bytes(b'unrelated')
        with self._during_sync(mutate, directory=True):
            with self.assertRaises(OSError):
                atomic_write(self.path, b'new')
        self.assertEqual(self.path.read_bytes(), b'unrelated')
        self.assertEqual((self.root / 'saved-state').read_bytes(), b'new')

    def test_normal_writes_and_cleanup(self):
        for durable in (True, False):
            atomic_write(self.path, b'new', durable=durable)
            self.assertEqual(self.path.read_bytes(), b'new')
            self.assertEqual(list(self.root.glob('.pending-*')), [])

    def _at_publication(self, mutate):
        from contextlib import ExitStack
        stack = ExitStack()
        self.addCleanup(stack.close)
        for name in ('replace', 'link'):
            original = getattr(os, name)
            def run(*args, _original=original, **kwargs):
                mutate()
                return _original(*args, **kwargs)
            stack.enter_context(patch('apps.lab.storage.os.' + name, side_effect=run))
        return stack

    def test_first_publication_never_clobbers_new_destination(self):
        self.path.unlink()

        def mutate():
            self.path.write_bytes(b'new external state')

        with self._at_publication(mutate):
            with self.assertRaises(OSError):
                atomic_write(self.path, b'our state')
        self.assertEqual(self.path.read_bytes(), b'new external state')
        self.assertEqual(list(self.root.glob('.pending-*')), [])

    def test_first_publication_uses_pinned_stage(self):
        self.path.unlink()

        def mutate():
            stage, = self.root.glob('.pending-*')
            stage.rename(self.root / 'retired-stage')
            stage.write_bytes(b'external stage')

        with self._at_publication(mutate):
            with self.assertRaises(OSError):
                atomic_write(self.path, b'our state')
        self.assertEqual(self.path.read_bytes(), b'our state')
        stage, = self.root.glob('.pending-*')
        self.assertEqual(stage.read_bytes(), b'external stage')
        self.assertEqual((self.root / 'retired-stage').read_bytes(), b'our state')

    def test_first_publication_normal_and_no_sync_preview(self):
        for durable in (True, False):
            self.path.unlink()
            atomic_write(self.path, b'new', durable=durable)
            self.assertEqual(self.path.read_bytes(), b'new')
            self.assertEqual(list(self.root.glob('.pending-*')), [])

    def test_in_place_stage_edit_survives_failed_sync(self):
        def mutate():
            stage, = self.root.glob('.pending-*')
            stage.write_bytes(b'external edit')
            raise OSError('sync failed')

        with self._during_sync(mutate):
            with self.assertRaisesRegex(OSError, 'sync failed'):
                atomic_write(self.path, b'new')
        self.assertEqual(self.path.read_bytes(), b'old')
        stage, = self.root.glob('.pending-*')
        self.assertEqual(stage.read_bytes(), b'external edit')


if __name__ == '__main__':
    unittest.main()
