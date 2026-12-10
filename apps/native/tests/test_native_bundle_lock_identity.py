import errno
import fcntl
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from apps.native.bundle_guard import bundle_lock, installed_bundle_guard


class BundleLockIdentityTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.base = self.root / 'marshmallow-standalone'
        self.base.mkdir()
        self.bundle = self.base / '0.1.0'
        self.bundle.mkdir()
        (self.bundle / 'app.py').write_bytes(b'keep')
        self.retired = self.root / 'retired'

    def replace_on_flock(self, replacement):
        original = fcntl.flock
        fired = []

        def swap(fd, flags):
            original(fd, flags)
            if not fired:
                fired.append(True)
                replacement()

        return patch.object(fcntl, 'flock', side_effect=swap)

    def replace_base_preserving_bundle(self):
        self.base.rename(self.retired)
        self.base.mkdir()
        (self.retired / self.bundle.name).rename(self.bundle)

    def test_app_cannot_enter_with_lock_on_retired_parent(self):
        before = len(os.listdir('/proc/self/fd'))
        identity = self.bundle.stat()
        with self.replace_on_flock(self.replace_base_preserving_bundle):
            with self.assertRaises(BlockingIOError) as error, installed_bundle_guard(self.bundle):
                self.fail('app acquired a lock on the wrong installation directory')
        self.assertEqual(error.exception.errno, errno.EAGAIN)
        self.assertTrue(os.path.samestat(identity, self.bundle.stat()))
        self.assertEqual((self.bundle / 'app.py').read_bytes(), b'keep')
        self.assertEqual(len(os.listdir('/proc/self/fd')), before)
        with bundle_lock(self.base, exclusive=True):
            pass
        with bundle_lock(self.retired, exclusive=True):
            pass

    def test_installer_cannot_enter_with_lock_on_retired_parent(self):
        before = len(os.listdir('/proc/self/fd'))
        with self.replace_on_flock(self.replace_base_preserving_bundle):
            with self.assertRaises(BlockingIOError) as error, bundle_lock(self.base, exclusive=True):
                self.fail('installer acquired a lock on the wrong installation directory')
        self.assertEqual(error.exception.errno, errno.EAGAIN)
        self.assertEqual(len(os.listdir('/proc/self/fd')), before)
        self.assertEqual((self.bundle / 'app.py').read_bytes(), b'keep')

    def test_missing_or_symlinked_base_cannot_be_approved(self):
        for symlink in (False, True):
            with self.subTest(symlink=symlink):
                def retire():
                    self.base.rename(self.retired)
                    if symlink:
                        self.base.symlink_to(self.retired, target_is_directory=True)
                try:
                    with self.replace_on_flock(retire):
                        with self.assertRaises(BlockingIOError), bundle_lock(self.base, exclusive=True):
                            self.fail('retired installation base was approved')
                finally:
                    if self.base.is_symlink():
                        self.base.unlink()
                    self.retired.rename(self.base)

    def test_normal_shared_and_exclusive_locks_remain_serialized(self):
        before = len(os.listdir('/proc/self/fd'))
        with installed_bundle_guard(self.bundle), installed_bundle_guard(self.bundle):
            with self.assertRaises(BlockingIOError), bundle_lock(self.base, exclusive=True):
                self.fail('writer entered while readers hold the lock')
        with bundle_lock(self.base, exclusive=True):
            with self.assertRaises(BlockingIOError), installed_bundle_guard(self.bundle):
                self.fail('reader entered while writer holds the lock')
        self.assertEqual(len(os.listdir('/proc/self/fd')), before)


if __name__ == '__main__':
    unittest.main()
