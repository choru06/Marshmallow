import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from apps.native.disk_scan import scan


class DiskTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_allocated_logical_and_drill(self):
        sub = self.root / 'sub'
        sub.mkdir()
        file = sub / '한글.bin'
        file.write_bytes(b'x' * 8192)
        with (self.root / 'sparse').open('wb') as stream:
            stream.truncate(1024 * 1024)
        result = scan(self.root)
        self.assertTrue(result['complete'])
        self.assertEqual(result['logical'], 8192 + 1024 * 1024)
        self.assertEqual(result['allocated'], sum(p.stat().st_blocks * 512 for p in (sub, file, self.root / 'sparse')))
        self.assertEqual(result['other'], 0)
        self.assertEqual(scan(sub)['logical'], 8192)
        self.assertEqual(result['files'][0]['name'], '한글.bin')

    def test_hardlinks_symlinks_and_fifo(self):
        source = self.root / 'a'
        source.write_bytes(b'x' * 4096)
        os.link(source, self.root / 'b')
        (self.root / 'cycle').symlink_to(self.root)
        os.mkfifo(self.root / 'pipe')
        result = scan(self.root)
        self.assertEqual(result['logical'], 4096)
        self.assertEqual(result['counters']['duplicates'], 1)
        self.assertEqual(result['counters']['links'], 1)
        self.assertEqual(result['counters']['special'], 1)
        with self.assertRaises(OSError):
            scan(self.root / 'cycle')

    def test_bounded_rows_and_other(self):
        for i in range(5):
            (self.root / str(i)).write_bytes(b'x' * 4096)
        with patch('apps.native.disk_scan.MAX_ROWS', 2):
            result = scan(self.root)
        self.assertEqual(len(result['children']), 2)
        self.assertEqual(len(result['files']), 2)
        self.assertEqual(result['other'], result['allocated'] - sum(r['allocated'] for r in result['children']))

    def test_cancellation_entry_and_time_limits(self):
        for i in range(3):
            (self.root / str(i)).touch()
        self.assertEqual(scan(self.root, lambda: True)['reason'], 'cancelled')
        with patch('apps.native.disk_scan.MAX_ENTRIES', 1):
            result = scan(self.root)
        self.assertEqual(result['reason'], 'entry-limit')
        self.assertFalse(result['complete'])
        self.assertEqual(result['counters']['entries'], 1)
        ticks = iter([0, 20])
        self.assertEqual(scan(self.root, clock=lambda: next(ticks))['reason'], 'time-limit')

    def test_depth_limit_and_no_file_content_read(self):
        sub = self.root / 'sub'
        sub.mkdir()
        (sub / 'a').write_bytes(b'x')
        with patch('apps.native.disk_scan.MAX_DEPTH', 0):
            result = scan(self.root)
        self.assertEqual(result['counters']['depth'], 1)
        self.assertFalse(result['complete'])
        self.assertEqual(result['logical'], 0)

    def test_root_change_during_final_reopen_is_partial(self):
        from apps.native import disk_scan
        original = disk_scan.open_directory
        calls = 0
        def reopen(path):
            nonlocal calls
            calls += 1
            if calls == 2:
                (self.root / 'late').write_bytes(b'new')
                # Linux file timestamps are coarse: a write right after setUp
                # can leave the stamp unchanged. Make the change observable.
                os.utime(self.root, ns=(0, 0))
            return original(path)
        with patch.object(disk_scan, 'open_directory', side_effect=reopen):
            result = scan(self.root)
        self.assertEqual(calls, 2)
        self.assertFalse(result['complete'])
        self.assertEqual(result['counters']['changed'], 1)

    def test_cancel_or_timeout_during_final_reopen_is_partial(self):
        from apps.native import disk_scan
        from threading import Event
        original = disk_scan.open_directory
        for cause in ('cancelled', 'time-limit'):
            with self.subTest(cause=cause):
                calls = 0
                cancel = Event()
                now = [0]
                def reopen(path):
                    nonlocal calls
                    calls += 1
                    if calls == 2:
                        if cause == 'cancelled':
                            cancel.set()
                        else:
                            now[0] = disk_scan.MAX_SECONDS
                    return original(path)
                with patch.object(disk_scan, 'open_directory', side_effect=reopen):
                    result = scan(self.root, cancelled=cancel.is_set, clock=lambda: now[0])
                self.assertFalse(result['complete'])
                self.assertEqual(result['reason'], cause)
