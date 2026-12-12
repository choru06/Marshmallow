# SPDX-License-Identifier: MIT
"""TPM approval and readiness boundaries with a real disposable Unix peer."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from apps.compat import tpm
from apps.compat.identity import optional_fingerprint


class TPMBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        if os.geteuid() == 0:
            user = patch.object(tpm.os, 'geteuid', return_value=1000)
            user.start()
            self.addCleanup(user.stop)
        self.state = self.root / 'state'
        tpm.create_state(str(self.state))
        self.permall = self.state / 'tpm2-00.permall'
        self.permall.write_bytes(b'approved')
        self.permall.chmod(0o600)
        self.binary = self.root / 'fake-swtpm'
        self.binary.write_text('#!' + sys.executable + '\n' + '''
import os, socket, sys
from pathlib import Path
p = sys.argv[sys.argv.index('--ctrl')+1].split(',')[1].split('=',1)[1]
Path('tpm2-00.volatil').write_bytes(b'initialized')
with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
    s.bind(p)
    os.chmod(p, 0o600)
    s.listen(1)
    s.settimeout(1)
    try:
        c, _ = s.accept()
        c.close()
    except TimeoutError:
        pass
''')
        self.binary.chmod(0o700)
        self.binary_fp = optional_fingerprint(self.binary)
        with tpm.state_fd(str(self.state)) as (_, self.evidence):
            pass

    def session(self):
        return tpm.tpm_session(str(self.binary), str(self.state), self.evidence, self.binary_fp)

    def same_tick(self):
        # Keep the real file, permissions and size. Only mtime and ctime
        # are indistinguishable when both writes land in one filesystem tick.
        stamp = tpm._state_file_stamp

        def coarse_stamp(name, info):
            return (*stamp(name, info)[:-2], 0, 0)

        return patch.object(tpm, '_state_file_stamp', side_effect=coarse_stamp)

    def test_same_tick_rewrite_invalidates_approved_state(self):
        with self.same_tick():
            with tpm.state_fd(str(self.state)) as (_, approved):
                pass
            self.permall.write_bytes(b'changed!')
            with self.assertRaises(tpm.CompatError):
                with tpm.state_fd(str(self.state), approved):
                    pass
        self.assertEqual(self.permall.read_bytes(), b'changed!')

    def test_same_tick_rewrite_during_initial_snapshot_is_rejected(self):
        original = tpm.optional_fingerprint

        def change(path, *args, **kwargs):
            if str(path) == str(self.state):
                self.permall.write_bytes(b'changed!')
            return original(path, *args, **kwargs)

        with self.same_tick(), patch.object(tpm, 'optional_fingerprint', side_effect=change):
            with self.assertRaises(tpm.CompatError):
                with tpm.state_fd(str(self.state)):
                    pass
        self.assertEqual(self.permall.read_bytes(), b'changed!')

    def test_normal_child_initialization_allows_state_writes(self):
        with self.session() as endpoint:
            self.assertTrue(Path(endpoint).is_socket())
            self.assertEqual((self.state / 'tpm2-00.volatil').read_bytes(), b'initialized')
        self.assertFalse(Path(endpoint).parent.exists())

    def test_pre_spawn_change_not_admitted(self):
        original = tpm.optional_fingerprint

        def change(path, *args, **kwargs):
            if str(path) == str(self.binary):
                self.permall.write_bytes(b'changed!')
            return original(path, *args, **kwargs)

        with patch.object(tpm, 'optional_fingerprint', side_effect=change), patch.object(
                tpm.subprocess, 'Popen', wraps=tpm.subprocess.Popen) as spawn:
            with self.assertRaises(ValueError):
                with self.session():
                    pass
            spawn.assert_not_called()
        self.assertEqual(self.permall.read_bytes(), b'changed!')

    def test_directory_replaced_during_readiness_reaps_child(self):
        original = tpm.wait_socket
        old = self.root / 'retired'

        def change(process, path):
            original(process, path)
            self.state.rename(old)
            self.state.mkdir(mode=0o700)
            (self.state / 'tpm2-00.permall').write_bytes(b'foreign')

        children = []
        spawn = tpm.subprocess.Popen

        def record(*args, **kwargs):
            process = spawn(*args, **kwargs)
            children.append(process)
            return process

        with patch.object(tpm, 'wait_socket', side_effect=change), patch.object(
                tpm.subprocess, 'Popen', side_effect=record):
            with self.assertRaises(ValueError):
                with self.session():
                    pass
        self.assertEqual(len(children), 1)
        self.assertIsNotNone(children[0].poll())
        self.assertEqual((self.state / 'tpm2-00.permall').read_bytes(), b'foreign')
        self.assertEqual((old / 'tpm2-00.permall').read_bytes(), b'approved')

    def test_unsafe_file_added_during_readiness_rejected(self):
        original = tpm.wait_socket
        foreign = self.root / 'foreign'
        foreign.write_bytes(b'keep')

        def change(process, path):
            original(process, path)
            (self.state / 'tpm2-00.savestate').symlink_to(foreign)

        with patch.object(tpm, 'wait_socket', side_effect=change):
            with self.assertRaises(ValueError):
                with self.session():
                    pass
        self.assertEqual(foreign.read_bytes(), b'keep')

    def test_snapshot_file_changed_during_final_path_check(self):
        original = tpm.optional_fingerprint

        def change(path, *args, **kwargs):
            if str(path) == str(self.state):
                self.permall.write_bytes(b'changed!')
            return original(path, *args, **kwargs)

        with patch.object(tpm, 'optional_fingerprint', side_effect=change):
            with self.assertRaises(ValueError):
                with tpm.state_fd(str(self.state), self.evidence):
                    pass

    def test_create_rejects_nonempty_replacement(self):
        target = self.root / 'new'
        foreign = self.root / 'foreign'
        foreign.mkdir(mode=0o700)
        (foreign / 'important').write_bytes(b'keep')
        mkdir = os.mkdir

        def change(path, *args, **kwargs):
            mkdir(path, *args, **kwargs)
            if str(path) == 'new':
                target.rename(self.root / 'retired-new')
                foreign.rename(target)

        with patch.object(tpm.os, 'mkdir', side_effect=change):
            with self.assertRaises(ValueError):
                tpm.create_state(str(target))
        self.assertEqual((target / 'important').read_bytes(), b'keep')

    def test_normal_create_and_lock(self):
        target = self.root / 'new'
        self.assertEqual(tpm.create_state(str(target))['path'], str(target))
        with tpm.state_fd(str(target), exclusive=True):
            with self.assertRaises(ValueError):
                with tpm.state_fd(str(target)):
                    pass


if __name__ == '__main__':
    unittest.main()
