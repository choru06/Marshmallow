"""Exercise independent resource/GPU reads and the snapshot identity boundary."""
import threading
import unittest
from unittest.mock import patch
from apps.native import process_gpu_refresh as gpu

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

    def test_detail_error_preserves_current_base_snapshot(self):
        for error in (OSError('GPU read failed'), ValueError('invalid GPU data'), RuntimeError('GPU worker failed')):
            for identity in (TARGET, None, dict(TARGET, startTicks=13)):
                with self.subTest(error=type(error).__name__, identity=identity):
                    def fail(_):
                        raise error
                    base = snapshot(identity)
                    base['rows'] = [{'pid': 42, 'name': 'worker'}] if identity else []
                    base['resources'].update(memory={'percent': 36}, gpu={'status': 'ok', 'devices': []}, processGpu=DETAIL)
                    result = refresh_with_gpu_detail(lambda: base, TARGET, fail)
                    self.assertEqual(result['rows'], base['rows'])
                    self.assertEqual(result['identities'], base['identities'])
                    self.assertEqual(result['resources'], {'cpuPercent': 15.0, 'memory': {'percent': 36},
                        'gpu': {'status': 'ok', 'devices': []},
                        'processGpu': dict(pid=42, name='worker', status='unavailable', clients=[])})
        self.assertIn('nvidia', DETAIL)
        self.assertEqual(refresh_with_gpu_detail(snapshot, TARGET, lambda _: DETAIL)['resources']['processGpu'], DETAIL)

    def test_unexpected_programming_error_is_not_silenced(self):
        def fail(_):
            raise TypeError('programming error')
        with self.assertRaisesRegex(TypeError, 'programming error'):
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

    def test_both_reads_fail_base_failure_remains_authoritative(self):
        def fail_base():
            raise OSError('base failed')
        def fail_gpu(_):
            raise OSError('GPU failed')
        with self.assertRaisesRegex(OSError, 'base failed'):
            refresh_with_gpu_detail(fail_base, TARGET, fail_gpu)


DRM = dict(pid=42, name='worker', status='ok', clients=[{'driver': 'amdgpu'}])
NVIDIA = dict(status='ok', devices=[{'pci': '0000:01:00.0'}])


class CombinedGpuTests(unittest.TestCase):
    def test_explicit_nvidia_and_drm_overlap(self):
        started = threading.Event()
        released = threading.Event()
        owner = threading.get_ident()

        def nvidia(target):
            self.assertEqual(target, TARGET)
            self.assertNotEqual(threading.get_ident(), owner)
            started.set()
            self.assertTrue(released.wait(1))
            return NVIDIA

        def drm(target):
            self.assertEqual(target, TARGET)
            self.assertEqual(threading.get_ident(), owner)
            try:
                self.assertTrue(started.wait(1), 'NVIDIA must start before DRM completes')
                return dict(DRM)
            finally:
                released.set()

        self.assertEqual(gpu.read_process_gpu_detail(TARGET, drm, nvidia), dict(DRM, nvidia=NVIDIA))
        self.assertNotIn('nvidia', DRM)

    def test_drm_only_does_not_create_extra_worker(self):
        with patch.object(gpu, 'ThreadPoolExecutor', side_effect=AssertionError('extra worker')):
            self.assertEqual(gpu.read_process_gpu_detail(TARGET, lambda target: dict(DRM)), DRM)

    def test_drm_failure_joins_nvidia(self):
        finished = threading.Event()

        def nvidia(target):
            finished.set()
            return NVIDIA

        def drm(target):
            raise OSError('DRM failed')

        result = gpu.read_process_gpu_detail(TARGET, drm, nvidia)
        self.assertEqual(result, dict(pid=42, name='worker', status='unavailable', clients=[], nvidia=NVIDIA))
        self.assertTrue(finished.is_set())

    def test_nvidia_failure_preserves_drm_detail(self):
        def nvidia(target):
            raise OSError('NVIDIA failed')
        result = gpu.read_process_gpu_detail(TARGET, lambda target: dict(DRM), nvidia)
        self.assertEqual(result, dict(DRM, nvidia={'status': 'unavailable', 'devices': []}))
        self.assertNotIn('nvidia', DRM)


    def test_each_expected_provider_failure_preserves_the_other(self):
        for error in (OSError('read'), ValueError('parse'), RuntimeError('worker')):
            def fail(_):
                raise error
            for drm, nvidia, expected in (
                (fail, lambda _: NVIDIA, dict(pid=42, name='worker', status='unavailable', clients=[], nvidia=NVIDIA)),
                (lambda _: DRM, fail, dict(DRM, nvidia={'status': 'unavailable', 'devices': []})),
                (fail, fail, dict(pid=42, name='worker', status='unavailable', clients=[],
                                  nvidia={'status': 'unavailable', 'devices': []})),
            ):
                with self.subTest(error=type(error).__name__, expected=expected):
                    result = refresh_with_gpu_detail(snapshot, TARGET,
                        lambda target: gpu.read_process_gpu_detail(target, drm, nvidia))
                    self.assertEqual(result['resources'], {'cpuPercent': 15.0, 'processGpu': expected})

    def test_partial_result_dropped_if_process_lifetime_changed(self):
        def fail(_):
            raise OSError('DRM failed')
        for identity in (None, dict(TARGET, startTicks=13)):
            with self.subTest(identity=identity):
                result = refresh_with_gpu_detail(lambda: snapshot(identity), TARGET,
                    lambda target: gpu.read_process_gpu_detail(target, fail, lambda _: NVIDIA))
                self.assertEqual(result['resources']['processGpu'],
                                 dict(pid=42, name='worker', status='unavailable', clients=[]))

    def test_wrong_detail_target_is_never_published(self):
        for detail in (dict(DETAIL, pid=43), dict(DETAIL, name='other'), {}, []):
            with self.subTest(detail=detail):
                result = refresh_with_gpu_detail(snapshot, TARGET, lambda _: detail)
                self.assertEqual(result['resources']['processGpu'],
                                 dict(pid=42, name='worker', status='unavailable', clients=[]))

    def test_unexpected_provider_programming_error_remains_visible(self):
        def fail(_):
            raise TypeError('programming error')
        for drm, nvidia in ((fail, lambda _: NVIDIA), (lambda _: DRM, fail)):
            with self.subTest(drm=drm), self.assertRaisesRegex(TypeError, 'programming error'):
                gpu.read_process_gpu_detail(TARGET, drm, nvidia)


if __name__ == '__main__':
    unittest.main()
