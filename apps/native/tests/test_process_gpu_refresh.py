"""Exercise independent resource/GPU reads and the snapshot identity boundary."""
import threading
import unittest

from apps.native.process_gpu_refresh import refresh_with_gpu_detail


TARGET = dict(pid=42, uid=1000, startTicks=12, device=3, inode=4, name='worker')
DETAIL = dict(pid=42, name='worker', status='ok', clients=[{'driver': 'amdgpu'}],
              nvidia={'status': 'ok', 'devices': []})


def snapshot(identity=TARGET):
    return {'rows': [], 'identities': {42: identity} if identity is not None else {},
            'skipped': 0, 'limited': False, 'resources': {'cpuPercent': 15.0}}


class GpuRefreshTests(unittest.TestCase):
    def test_independent_reads_overlap_and_reader_stays_on_owning_thread(self):
        started = threading.Event()
        release = threading.Event()
        owner = threading.get_ident()
        calls = []

        def read_detail(target):
            calls.append(target)
            self.assertNotEqual(threading.get_ident(), owner)
            started.set()
            self.assertTrue(release.wait(2), 'resource reader never started')
            return DETAIL

        def reader():
            self.assertEqual(threading.get_ident(), owner)
            try:
                self.assertTrue(started.wait(2), 'GPU read must start before resource reader completes')
                return snapshot()
            finally:
                release.set()

        result = refresh_with_gpu_detail(reader, TARGET, read_detail)
        self.assertEqual(calls, [TARGET])
        self.assertEqual(result['resources'], {'cpuPercent': 15.0, 'processGpu': DETAIL})
        self.assertEqual(result['identities'][42], TARGET)

    def test_missing_or_reused_identity_drops_all_gpu_data(self):
        for identity in (None, dict(TARGET, startTicks=13), dict(TARGET, inode=5),
                         dict(TARGET, uid=1001), dict(TARGET, device=6),
                         dict(TARGET, name='other'), dict(pid=42)):
            with self.subTest(identity=identity):
                result = refresh_with_gpu_detail(lambda: snapshot(identity), TARGET, lambda _: DETAIL)
                self.assertEqual(result['resources']['processGpu'],
                                 dict(pid=42, name='worker', status='unavailable', clients=[]))
                self.assertEqual(result['resources']['cpuPercent'], 15.0)
        self.assertIn('nvidia', DETAIL)

    def test_detail_error_does_not_publish_partial_snapshot(self):
        def fail(_):
            raise OSError('GPU read failed')
        with self.assertRaisesRegex(OSError, 'GPU read failed'):
            refresh_with_gpu_detail(snapshot, TARGET, fail)

    def test_reader_error_still_joins_detail_worker(self):
        completed = threading.Event()

        def fail():
            raise OSError('resource read failed')

        def detail(_):
            completed.set()
            return DETAIL

        with self.assertRaisesRegex(OSError, 'resource read failed'):
            refresh_with_gpu_detail(fail, TARGET, detail)
        self.assertTrue(completed.is_set())


if __name__ == '__main__':
    unittest.main()
