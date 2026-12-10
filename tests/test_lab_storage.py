#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Exercise real process contention in the private App Lab store."""
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from apps.lab.storage import LabError, Store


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


if __name__ == '__main__':
    unittest.main()
