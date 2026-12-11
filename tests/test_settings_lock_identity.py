"""Real Linux flock tests for the offline settings / live shell boundary."""
import fcntl
import os
from pathlib import Path
import sys
import subprocess
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'companion-shell/standalone'))
import session_start_guard as guard


class SettingsLockIdentityTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.runtime = Path(temp.name) / 'runtime'
        self.runtime.mkdir(mode=0o700)
        self.lock = self.runtime / 'mm-settings-session'

    def replace_lock(self):
        self.lock.rename(self.runtime / 'retired')
        self.lock.mkdir(mode=0o700)

    def test_live_shell_blocks_restore_after_lock_replacement(self):
        with guard.settings_lock(self.runtime, exclusive=False):
            self.replace_lock()
            with self.assertRaises(BlockingIOError):
                with guard.settings_lock(self.runtime, exclusive=True):
                    self.fail('offline writer admitted while a shell is live')
        with guard.settings_lock(self.runtime, exclusive=True):
            pass

    def test_offline_writer_blocks_shell_and_other_writers_after_replacement(self):
        with guard.settings_lock(self.runtime, exclusive=True):
            self.replace_lock()
            for exclusive in (False, True):
                with self.subTest(exclusive=exclusive), self.assertRaises(BlockingIOError):
                    with guard.settings_lock(self.runtime, exclusive=exclusive):
                        self.fail('competing operation admitted')
        with guard.settings_lock(self.runtime, exclusive=False):
            pass

    def test_replacement_during_legacy_lock_acquisition_is_rejected(self):
        self.lock.mkdir(mode=0o700)
        real_flock = fcntl.flock
        identity = self.lock.stat()

        def replace(fd, operation):
            real_flock(fd, operation)
            if os.path.samestat(os.fstat(fd), identity):
                self.replace_lock()

        with patch.object(guard.fcntl, 'flock', side_effect=replace):
            with self.assertRaisesRegex(ValueError, 'lock changed'):
                with guard.settings_lock(self.runtime, exclusive=True):
                    self.fail('retired inode granted authority')
        with guard.settings_lock(self.runtime, exclusive=True):
            pass

    def test_cross_process_conflict_after_child_directory_replaced(self):
        code = ("import sys; sys.path.insert(0, sys.argv[1]); "
                "import session_start_guard as guard\n"
                "try:\n with guard.settings_lock(sys.argv[2], exclusive=True): pass\n"
                "except BlockingIOError: sys.exit(75)\n")
        module_path = str(Path(guard.__file__).parent)
        command = [sys.executable, '-B', '-c', code, module_path, str(self.runtime)]
        with guard.settings_lock(self.runtime, exclusive=False):
            self.replace_lock()
            self.assertEqual(subprocess.run(command, timeout=5).returncode, 75)
        self.assertEqual(subprocess.run(command, timeout=5).returncode, 0)

    def test_runtime_replacement_during_acquisition_is_rejected(self):
        real_flock = fcntl.flock
        identity = self.runtime.stat()

        def replace(fd, operation):
            real_flock(fd, operation)
            if os.path.samestat(os.fstat(fd), identity):
                self.runtime.rename(self.runtime.with_name('retired-runtime'))
                self.runtime.mkdir(mode=0o700)

        with patch.object(guard.fcntl, 'flock', side_effect=replace):
            with self.assertRaisesRegex(ValueError, 'lock changed'):
                with guard.settings_lock(self.runtime, exclusive=True):
                    self.fail('retired runtime granted authority')
        with guard.settings_lock(self.runtime, exclusive=True):
            pass

    def test_shared_shells_and_legacy_lock_compatibility(self):
        with guard.settings_lock(self.runtime, exclusive=False):
            with guard.settings_lock(self.runtime, exclusive=False):
                pass
        fd = os.open(self.lock, guard.DIR_FLAGS)
        try:
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
            with self.assertRaises(BlockingIOError):
                with guard.settings_lock(self.runtime, exclusive=True):
                    self.fail('legacy live shell ignored')
        finally:
            os.close(fd)
        with guard.settings_lock(self.runtime, exclusive=True):
            pass


if __name__ == '__main__':
    unittest.main()
