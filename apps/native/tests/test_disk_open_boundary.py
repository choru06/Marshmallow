import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from apps.native import disk_scan


class DiskOpenBoundaryTests(unittest.TestCase):
    def test_child_changed_between_entry_stat_and_open_is_partial(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            child = root / 'sub'
            child.mkdir()
            (child / 'old').write_bytes(b'old')
            os.utime(child, ns=(1_000_000_000, 1_000_000_000))
            real_open = os.open
            changes = []

            def mutate(name, flags, *args, **kwargs):
                if name == 'sub' and kwargs.get('dir_fd') is not None:
                    (child / 'new').write_bytes(b'new')
                    changes.append(True)
                return real_open(name, flags, *args, **kwargs)

            with patch.object(disk_scan.os, 'open', side_effect=mutate):
                result = disk_scan.scan(root)
            self.assertEqual(changes, [True])
            self.assertEqual(result['logical'], 6)
            self.assertFalse(result['complete'])
            self.assertEqual(result['counters']['changed'], 1)
            self.assertEqual(result['reason'], '')
            stable = disk_scan.scan(root)
            self.assertTrue(stable['complete'])
            self.assertEqual(stable['logical'], 6)
