#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Profile file errors must never turn into a destructive empty-list save."""
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location('remote', Path(__file__).resolve().parents[1] / 'companion-shell/remote.py')
remote = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(remote)


class RemoteStorageTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / 'profiles.json'
        config = patch.object(remote, 'config_path', return_value=self.path)
        config.start()
        self.addCleanup(config.stop)
        self.original = remote.sanitize_profile({'server': 'original.local'})
        self.payload = {'profile': {'server': 'new.local', 'username': 'user'},
                        'password': 'fixture-secret', 'savePassword': True}

    def test_invalid_existing_file_blocks_save_without_changing_bytes_or_keyring(self):
        fixtures = [b'{', b'\xff', b'{}', b'{"version":2,"profiles":[]}',
                    b'{"version":1,"profiles":null}',
                    json.dumps({'version': 1, 'profiles': [self.original, None]}).encode(),
                    json.dumps({'version': 1, 'profiles': [self.original, self.original]}).encode(),
                    json.dumps({'version': 1, 'profiles': [self.original] * 13}).encode(),
                    b' ' * (1024 * 1024 + 1)]
        for raw in fixtures:
            with self.subTest(raw=raw[:80]):
                self.path.write_bytes(raw)
                with patch.object(remote, 'read_stdin_json', return_value=self.payload), \
                     patch.object(remote, 'secret_store') as secret, \
                     patch.object(remote, 'cmd_probe', return_value={}) as probe:
                    with self.assertRaisesRegex(remote.RemoteError, '프로필 파일'):
                        remote.cmd_save_profile()
                    secret.assert_not_called()
                    probe.assert_not_called()
                self.assertEqual(self.path.read_bytes(), raw)

    def test_read_failure_and_special_paths_are_not_missing_profiles(self):
        remote.write_profiles([self.original])
        raw = self.path.read_bytes()
        with patch.object(os, 'open', side_effect=PermissionError('unreadable')):
            with self.assertRaises(remote.RemoteError):
                remote.load_profiles()
        self.assertEqual(self.path.read_bytes(), raw)
        self.path.unlink()
        target = self.path.with_name('target.json')
        target.write_bytes(raw)
        self.path.symlink_to(target)
        with self.assertRaises(remote.RemoteError):
            remote.load_profiles()
        self.assertEqual(target.read_bytes(), raw)
        self.path.unlink()
        os.mkfifo(self.path)
        with self.assertRaises(remote.RemoteError):
            remote.load_profiles()
        self.path.unlink()
        self.path.mkdir()
        with self.assertRaises(remote.RemoteError):
            remote.load_profiles()

    def test_missing_and_valid_legacy_profiles_remain_usable(self):
        self.assertEqual(remote.load_profiles(), [])
        self.path.write_text(json.dumps({'profiles': [self.original]}))
        self.assertEqual(remote.load_profiles(), [self.original])
        with patch.object(remote, 'read_stdin_json', return_value={'profile': self.payload['profile']}), \
             patch.object(remote, 'cmd_probe', side_effect=lambda: {'profiles': remote.load_profiles()}):
            result = remote.cmd_save_profile()
        self.assertEqual([p['server'] for p in result['profiles']], ['new.local', 'original.local'])
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)

    def test_invalid_rows_block_delete_before_keyring_mutation(self):
        raw = json.dumps({'version': 1, 'profiles': [self.original, None]}).encode()
        self.path.write_bytes(raw)
        with patch.object(remote, 'secret_clear') as clear, \
             patch.object(remote, 'cmd_probe', return_value={}):
            with self.assertRaises(remote.RemoteError):
                remote.cmd_delete_profile(self.original['id'])
            clear.assert_not_called()
        self.assertEqual(self.path.read_bytes(), raw)


if __name__ == '__main__':
    unittest.main()
