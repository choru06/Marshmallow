"""Intel PMU groups are acquired atomically and unknown engines remain visible."""
import ctypes
import errno
import os
import struct
import threading
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from apps.native import process_intel as intel


class IntelGroupTests(unittest.TestCase):
    def setUp(self):
        self.specs = [('first', 10, 11), ('second', 20, 21)]
        self.opened = []
        self.failed_configs = set()
        self.clock = 10.0
        self.reads = {}
        self.enterContext(patch.object(intel, '_text', side_effect=lambda path: {'type': '9', 'cpumask': '0'}[path.name]))
        self.enterContext(patch.object(intel, 'pmu_specs', side_effect=lambda *args: self.specs))
        self.enterContext(patch.object(intel, '_open_event', side_effect=self.open_event))
        self.enterContext(patch.object(intel, '_counter', side_effect=self.counter))
        self.pmu = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(intel, '_observation_clock', side_effect=lambda: self.clock))
        self.sleep = self.enterContext(patch.object(intel.time, 'sleep', side_effect=lambda sec: setattr(self, 'clock', self.clock + sec)))

    def open_event(self, event_type, config, cpu, group=-1, paired=False):
        if config in self.failed_configs:
            raise OSError('counter unavailable')
        # Real descriptors exercise the actual ExitStack cleanup, without GPU hardware.
        fd = os.open('/dev/null', os.O_RDONLY | os.O_CLOEXEC)
        self.opened.append((config, fd))
        return fd

    def counter(self, fd, paired):
        os.fstat(fd)
        count = self.reads.get(fd, 0)
        self.reads[fd] = count + 1
        return (10 + 20*count, 100 + 100*count, 100 + 100*count, 100 + 40*count) if paired else (10 + 20*count, 100 + 100*count, 100 + 100*count)

    def sample(self):
        return intel._sample_engines(self.pmu, 'xe', [])

    def assert_closed(self):
        for _, fd in self.opened:
            with self.assertRaises(OSError):
                os.fstat(fd)

    def test_failed_follower_releases_leader_before_next_open(self):
        self.failed_configs = {11}
        def check(*args, **kwargs):
            if args[1] == 20:
                with self.assertRaises(OSError):
                    os.fstat(self.opened[0][1])
            return self.open_event(*args, **kwargs)
        with patch.object(intel, '_open_event', side_effect=check):
            result = self.sample()
        self.assertEqual(result, [{'name': 'first', 'percent': None}, {'name': 'second', 'percent': 50.0}])
        self.assert_closed()

    def test_all_unavailable_skips_delay_and_keeps_engine_names(self):
        self.failed_configs = {10, 21}
        self.assertEqual(self.sample(), [{'name': 'first', 'percent': None}, {'name': 'second', 'percent': None}])
        self.sleep.assert_not_called()
        self.assert_closed()

    def test_valid_pair_and_single_counter_keep_expected_values(self):
        self.specs = [('first', 10, None), ('second', 20, 21)]
        self.assertEqual(self.sample(), [{'name': 'first', 'percent': 20.0}, {'name': 'second', 'percent': 50.0}])
        self.sleep.assert_called_once_with(.35)
        self.assert_closed()

    def test_invalid_interval_preserves_names_and_closes_groups(self):
        self.sleep.side_effect = lambda sec: setattr(self, 'clock', self.clock + 6)
        self.assertEqual(self.sample(), [{'name': 'first', 'percent': None}, {'name': 'second', 'percent': None}])
        self.assertEqual(sum(self.reads.values()), 2)
        self.assert_closed()

    def test_counter_read_failure_does_not_discard_other_engine(self):
        def read(fd, paired):
            if fd == self.opened[0][1]:
                raise OSError('read failed')
            return self.counter(fd, paired)
        with patch.object(intel, '_counter', side_effect=read):
            self.assertEqual(self.sample(), [{'name': 'first', 'percent': None}, {'name': 'second', 'percent': 50.0}])
        self.assert_closed()

    def test_unexpected_error_releases_partially_opened_group(self):
        def fail(*args, **kwargs):
            if args[1] == 11:
                raise RuntimeError('unexpected fixture error')
            return self.open_event(*args, **kwargs)
        with patch.object(intel, '_open_event', side_effect=fail), self.assertRaisesRegex(RuntimeError, 'unexpected'):
            self.sample()
        self.assert_closed()


class PerfBindingTests(unittest.TestCase):
    def setUp(self):
        intel._perf_syscall.cache_clear()
        self.addCleanup(intel._perf_syscall.cache_clear)

    def test_one_binding_and_exact_abi(self):
        calls = []
        def syscall(number, attr, pid, cpu, group, flags):
            calls.append((number.value, ctypes.string_at(attr, 64), pid.value,
                          cpu.value, group.value, flags.value))
            return os.open('/dev/null', os.O_RDONLY | os.O_CLOEXEC)
        with patch.object(intel.ctypes, 'CDLL', return_value=SimpleNamespace(syscall=syscall)) as load, \
             patch.object(intel.platform, 'machine', return_value='x86_64'):
            for index in range(64):
                fd = intel._open_event(9, index, 2, 17 if index%2 else -1, paired=bool(index%2))
                os.close(fd)
            load.assert_called_once_with(None, use_errno=True)
        self.assertIs(syscall.restype, ctypes.c_long)
        self.assertEqual(len(calls), 64)
        for index, (number, attr, pid, cpu, group, flags) in enumerate(calls):
            self.assertEqual((number, pid, cpu, group, flags), (298,-1,2,17 if index%2 else -1,8))
            self.assertEqual(attr, struct.pack('=IIQQQQQ',9,64,index,0,0,3|(8 if index%2 else 0),0)+bytes(16))

    def test_failed_binding_can_retry(self):
        def syscall(*args):
            ctypes.set_errno(errno.EACCES)
            return -1
        with patch.object(intel.ctypes, 'CDLL', side_effect=[OSError('load failed'),SimpleNamespace(syscall=syscall)]) as load, \
             patch.object(intel.platform, 'machine', return_value='aarch64'):
            with self.assertRaisesRegex(OSError, 'load failed'):
                intel._open_event(9,1,0)
            for _ in range(2):
                with self.assertRaises(OSError) as raised:
                    intel._open_event(9,1,0)
                self.assertEqual(raised.exception.errno, errno.EACCES)
            self.assertEqual(load.call_count, 2)

    def test_shared_binding_retains_thread_local_errno(self):
        barrier = threading.Barrier(4)
        expected = (errno.EPERM, errno.EINVAL, errno.ENODEV, errno.EACCES)
        def syscall(number, attr, *args):
            code = struct.unpack_from('=Q',ctypes.string_at(attr,64),8)[0]
            ctypes.set_errno(code)
            barrier.wait(timeout=2)
            return -1
        def observe(code):
            try:
                intel._open_event(9,code,0)
            except OSError as ex:
                return ex.errno
            raise AssertionError('unexpected descriptor')
        with patch.object(intel.ctypes, 'CDLL', return_value=SimpleNamespace(syscall=syscall)) as load, \
             patch.object(intel.platform, 'machine', return_value='x86_64'):
            intel._perf_syscall()
            with ThreadPoolExecutor(max_workers=4) as pool:
                self.assertEqual(tuple(pool.map(observe,expected)),expected)
            load.assert_called_once_with(None,use_errno=True)
