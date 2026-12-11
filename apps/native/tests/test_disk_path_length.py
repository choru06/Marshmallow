"""Disk scanner additive path length preserves byte-limit and fallback behavior."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from apps.native import disk_scan


class DiskPathLengthTests(unittest.TestCase):
    def test_actual_limit_boundary_and_surrogate_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root
            # Keep directories below PATH_MAX; create overlong leaf paths via fd.
            while len(os.fsencode(folder)) < 3843:
                remaining = 4000 - len(os.fsencode(folder)) - 1
                name = '가' * min(80, remaining // 3)
                folder = folder / name
                folder.mkdir()
            prefix = len(os.fsencode(folder)) + 1
            self.assertGreater(prefix, 3842)
            fd = os.open(folder, disk_scan.DIR_FLAGS)
            try:
                for extra in (0, 1):
                    name = b'a' * (4096 - prefix + extra)
                    child = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=fd)
                    os.close(child)
                # Exact 4096 bytes, including a surrogate-escaped invalid UTF-8 byte.
                name = b'b' * (4096 - prefix - 1) + b'\xff'
                child = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=fd)
                os.close(child)
                fast = disk_scan.scan(root)
                with patch.object(disk_scan.sys, 'getfilesystemencoding', return_value='shift_jis'):
                    fallback = disk_scan.scan(root)
                self.assertEqual(fast, fallback)
                self.assertEqual(fast['counters']['errors'], 1)
                self.assertFalse(fast['complete'])
                self.assertEqual(len(fast['files']), 2)
                self.assertEqual({len(os.fsencode(row['path'])) for row in fast['files']}, {4096})
            finally:
                for name in (b'a'*(4096-prefix), b'a'*(4097-prefix), b'b'*(4095-prefix)+b'\xff'):
                    try:
                        os.unlink(name, dir_fd=fd)
                    except FileNotFoundError:
                        pass
                os.close(fd)

    def test_deep_parent_encoding_and_fd_relative_scan(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root
            for i in range(10):
                folder = folder / ('프로젝트_캐릭터_텍스처_렌더링_' + str(i))
            folder.mkdir(parents=True)
            for name in ('a.txt', '한글.blend', 'Café.png'):
                (folder / name).touch()
            fd = os.open(os.fsencode(folder)+b'/invalid-\xff.png', os.O_WRONLY|os.O_CREAT, 0o600)
            os.close(fd)
            os.link(folder/'a.txt', folder/'alias.txt')
            (folder/'link.png').symlink_to('a.txt')
            os.mkfifo(folder/'fifo')
            fast = disk_scan.scan(root)
            with patch.object(disk_scan.sys, 'getfilesystemencodeerrors', return_value='strict'):
                fallback = disk_scan.scan(root)
            self.assertEqual(fast, fallback)
            self.assertTrue(fast['complete'])
            self.assertEqual(fast['counters']['duplicates'], 1)
            self.assertEqual(fast['counters']['links'], 1)
            self.assertEqual(fast['counters']['special'], 1)


if __name__ == '__main__':
    unittest.main()
