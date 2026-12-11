"""Optional telemetry must not hide fresh data when a worker cannot start."""
import threading
import unittest
from unittest.mock import Mock, patch

from apps.native import process_gpu_refresh as gpu

TARGET = dict(pid=42, uid=1000, startTicks=12, device=3, inode=4, name='worker')
DRM = dict(pid=42, name='worker', status='ok', clients=[{'driver': 'amdgpu'}])
NVIDIA = dict(status='ok', devices=[])


def snapshot():
    return {'identities': {42: TARGET}, 'resources': {'cpuPercent': 18.0, 'processGpu': DRM}}


class GpuStartupTests(unittest.TestCase):
    def test_detail_thread_start_failure_preserves_fresh_base(self):
        reader = Mock(side_effect=snapshot)
        detail = Mock(return_value=DRM)
        with patch.object(threading.Thread, 'start', side_effect=RuntimeError("can't start new thread")):
            result = gpu.refresh_with_gpu_detail(reader, TARGET, detail)
        reader.assert_called_once_with()
        detail.assert_not_called()
        self.assertEqual(result['resources'], {'cpuPercent': 18.0, 'processGpu': gpu.unavailable_detail(TARGET)})

    def test_nvidia_thread_start_failure_preserves_drm(self):
        drm = Mock(return_value=DRM)
        nvidia = Mock(return_value=NVIDIA)
        with patch.object(threading.Thread, 'start', side_effect=OSError('worker unavailable')):
            result = gpu.read_process_gpu_detail(TARGET, drm, nvidia)
        drm.assert_called_once_with(TARGET)
        nvidia.assert_not_called()
        self.assertEqual(result, dict(DRM, nvidia={'status': 'unavailable', 'devices': []}))
        self.assertNotIn('nvidia', DRM)

    def test_primary_failure_remains_visible_after_start_failure(self):
        reader = Mock(side_effect=OSError('primary failed'))
        with patch.object(threading.Thread, 'start', side_effect=RuntimeError('worker unavailable')):
            with self.assertRaisesRegex(OSError, 'primary failed'):
                gpu.refresh_with_gpu_detail(reader, TARGET, Mock())
        reader.assert_called_once_with()

    def test_next_refresh_can_start_worker_and_publish(self):
        with patch.object(threading.Thread, 'start', side_effect=RuntimeError('worker unavailable')):
            gpu.refresh_with_gpu_detail(snapshot, TARGET, Mock())
        self.assertEqual(gpu.refresh_with_gpu_detail(snapshot, TARGET, lambda _: DRM)['resources']['processGpu'], DRM)

    def test_unexpected_start_error_not_silenced(self):
        reader = Mock(side_effect=snapshot)
        with patch.object(threading.Thread, 'start', side_effect=TypeError('programming error')):
            with self.assertRaisesRegex(TypeError, 'programming error'):
                gpu.refresh_with_gpu_detail(reader, TARGET, Mock())
        reader.assert_not_called()


if __name__ == '__main__':
    unittest.main()
