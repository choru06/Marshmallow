#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Profile file errors must never turn into a destructive empty-list save."""
import importlib.util
import errno
import fcntl
import json
import os
from pathlib import Path
import tempfile
import stat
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


class TransactionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'profiles.json'
        p = patch.object(remote, 'config_path', return_value=self.path)
        p.start()
        self.addCleanup(p.stop)
        self.old = remote.sanitize_profile({'server': 'original.local'})
        remote.write_profiles([self.old])
        self.body = {'profile': {'server': 'new.local', 'username': 'alice'},
                     'savePassword': True, 'password': 'fixture'}

    def test_full_catalog_never_evicts_an_existing_profile(self):
        rows = [remote.sanitize_profile({'server': f'pc{i}.local'}) for i in range(remote.MAX_PROFILES)]
        remote.write_profiles(rows)
        original = self.path.read_bytes()
        with patch.object(remote, 'read_stdin_json', return_value=self.body), \
             patch.object(remote, 'secret_store') as secret:
            with self.assertRaises(remote.RemoteError) as refused:
                remote.cmd_save_profile()
            self.assertEqual(refused.exception.code, 'profile-limit')
            secret.assert_not_called()
        self.assertEqual(self.path.read_bytes(), original)
        with patch.object(remote, 'read_stdin_json', return_value={'profile': {**rows[0], 'name': 'updated'}}), \
             patch.object(remote, 'cmd_probe', side_effect=lambda: {'profiles': remote.load_profiles()}):
            remote.cmd_save_profile()
        self.assertEqual(len(remote.load_profiles()), remote.MAX_PROFILES)
        self.assertEqual(remote.load_profiles()[0]['name'], 'updated')

    def test_busy_lock_prevents_all_mutations_but_not_reads(self):
        lock = self.path.with_name(self.path.name + '.lock')
        original = self.path.read_bytes()
        with lock.open('wb') as owner:
            os.fchmod(owner.fileno(), 0o600)
            fcntl.flock(owner, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with patch.object(remote, 'read_stdin_json', return_value=self.body), \
                 patch.object(remote, 'secret_store') as store, \
                 patch.object(remote, 'secret_clear') as clear, \
                 patch.object(remote.shutil, 'which', return_value='/fake/secret-tool'):
                for action in (remote.cmd_save_profile, lambda: remote.cmd_delete_profile(self.old['id']),
                               lambda: remote.cmd_clear_secret(self.old['server'])):
                    with self.assertRaises(remote.RemoteError) as refused:
                        action()
                    self.assertEqual(refused.exception.code, 'profile-busy')
                store.assert_not_called()
                clear.assert_not_called()
            self.assertEqual(remote.load_profiles(), [self.old])
        self.assertEqual(self.path.read_bytes(), original)

    def test_save_serializes_keyring_and_releases_before_probe(self):
        def store(*args):
            with self.assertRaises(remote.RemoteError) as refused:
                with remote.profile_transaction():
                    self.fail('concurrent mutation entered')
            self.assertEqual(refused.exception.code, 'profile-busy')
        def probe():
            with remote.profile_transaction():
                return {'profiles': remote.load_profiles()}
        with patch.object(remote, 'read_stdin_json', return_value=self.body), \
             patch.object(remote, 'secret_store', side_effect=store), \
             patch.object(remote, 'cmd_probe', side_effect=probe):
            self.assertEqual(len(remote.cmd_save_profile()['profiles']), 2)

    def test_file_then_directory_sync_and_failure_before_publication(self):
        original = self.path.read_bytes()
        new = remote.sanitize_profile({'server': 'new.local'})
        events = []
        real = os.fsync
        def sync(fd):
            directory = stat.S_ISDIR(os.fstat(fd).st_mode)
            events.append(directory)
            if not directory:
                self.assertEqual(self.path.read_bytes(), original)
            else:
                self.assertEqual(remote.load_profiles(), [new])
            real(fd)
        with patch.object(os, 'fsync', side_effect=sync):
            remote.write_profiles([new])
        self.assertEqual(events, [False, True])
        with patch.object(os, 'fsync', side_effect=OSError(errno.EIO, 'sync failed')):
            with self.assertRaises(OSError):
                remote.write_profiles([self.old])
        self.assertEqual(remote.load_profiles(), [new])
        self.assertEqual(list(self.path.parent.glob('.marshmallow-remote-*.tmp')), [])

    def test_directory_sync_failure_does_not_store_password_or_claim_success(self):
        real = os.fsync
        def sync(fd):
            if stat.S_ISDIR(os.fstat(fd).st_mode):
                raise OSError(errno.EIO, 'directory sync failed')
            real(fd)
        with patch.object(os, 'fsync', side_effect=sync), \
             patch.object(remote, 'read_stdin_json', return_value=self.body), \
             patch.object(remote, 'secret_store') as secret, \
             patch.object(remote, 'cmd_probe') as probe:
            with self.assertRaises(remote.RemoteError) as refused:
                remote.cmd_save_profile()
            self.assertEqual(refused.exception.code, 'profile-write-failed')
            secret.assert_not_called()
            probe.assert_not_called()
        self.assertEqual([r['server'] for r in remote.load_profiles()], ['new.local', 'original.local'])

    def test_replaced_staging_file_is_neither_published_nor_removed(self):
        original = self.path.read_bytes()
        real = os.fsync
        def sync(fd):
            real(fd)
            if stat.S_ISREG(os.fstat(fd).st_mode):
                stage = next(self.path.parent.glob('.marshmallow-remote-*.tmp'))
                stage.rename(stage.with_suffix('.retired'))
                stage.write_bytes(b'foreign')
        with patch.object(os, 'fsync', side_effect=sync), self.assertRaises(OSError):
            remote.write_profiles([])
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(next(self.path.parent.glob('.marshmallow-remote-*.tmp')).read_bytes(), b'foreign')


class ReadBoundaryTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / 'profiles.json'
        config = patch.object(remote, 'config_path', return_value=self.path)
        config.start()
        self.addCleanup(config.stop)
        self.row = remote.sanitize_profile({'server': 'original.local'})
        remote.write_profiles([self.row])

    def test_special_file_rejected_before_read_open(self):
        self.path.unlink()
        os.mkfifo(self.path)
        real_open = os.open
        def opened(path, flags, *args, **kwargs):
            if path == self.path and not flags & os.O_PATH:
                self.fail('special file was opened for reading')
            return real_open(path, flags, *args, **kwargs)
        with patch.object(os, 'open', side_effect=opened), self.assertRaises(remote.RemoteError):
            remote.load_profiles()

    def test_path_replacement_during_read_is_not_a_valid_catalog(self):
        real_open = os.open
        original = self.path.read_bytes()
        replacement = self.path.with_name('replacement.json')
        replacement.write_text('{"profiles":[]}')
        def opened(path, flags, *args, **kwargs):
            fd = real_open(path, flags, *args, **kwargs)
            if isinstance(path, str) and path.startswith('/proc/self/fd/'):
                replacement.replace(self.path)
            return fd
        with patch.object(os, 'open', side_effect=opened), self.assertRaises(remote.RemoteError):
            remote.load_profiles()
        self.assertNotEqual(self.path.read_bytes(), original)
        self.assertEqual(remote.load_profiles(), [])

    def test_ambiguous_catalog_cannot_trigger_profile_or_keyring_changes(self):
        for raw in (b'{"profiles":[],"profiles":[]}', b'{"profiles":[{"server":"one","server":"two"}]}',
                    b'{"profiles":[{"server":"one","dpiScale":NaN}]}'):
            with self.subTest(raw=raw):
                self.path.write_bytes(raw)
                with patch.object(remote, 'read_stdin_json', return_value={'profile': {'server': 'new.local'}}), \
                     patch.object(remote, 'secret_store') as store, \
                     patch.object(remote, 'cmd_probe') as probe:
                    with self.assertRaises(remote.RemoteError):
                        remote.cmd_save_profile()
                    store.assert_not_called()
                    probe.assert_not_called()
                self.assertEqual(self.path.read_bytes(), raw)

    def test_stdin_is_bounded_and_ambiguous_or_recursive_requests_refused(self):
        import io
        import sys
        for raw in ('{"server":"one","server":"two"}', '{"dpiScale":Infinity}',
                    '[' * 3000 + ']' * 3000, '"' + 'x' * remote.MAX_PROFILE_BYTES + '"',
                    '{"name":"' + '한' * (remote.MAX_PROFILE_BYTES // 3) + '"}'):
            with self.subTest(length=len(raw)), patch.dict(os.environ, {'MARSHMALLOW_RDP_PAYLOAD': ''}), \
                 patch.object(sys, 'stdin', io.StringIO(raw)):
                with self.assertRaises(remote.RemoteError) as refused:
                    remote.read_stdin_json()
                self.assertEqual(refused.exception.code, 'invalid-json')
        with patch.dict(os.environ, {'MARSHMALLOW_RDP_PAYLOAD': ''}), \
             patch.object(sys, 'stdin', io.StringIO('{"profile":{"server":"pc.local"}}')):
            self.assertEqual(remote.read_stdin_json(), {'profile': {'server': 'pc.local'}})


if __name__ == '__main__':
    unittest.main()
