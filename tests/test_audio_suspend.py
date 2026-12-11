#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Exercise the audio workers' elapsed-time limits without real audio devices."""
import importlib.util
import os
import sys
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1] / 'companion-shell'


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


meter = load('microphone_test')
speaker = load('speaker_test')


class AudioSuspendTests(unittest.TestCase):
    def setUp(self):
        # Synthetic BOOTTIME must not arm a real timer against the host clock.
        # Keep the bounded-wait fallback regression independent of Python version.
        timer = patch.object(meter.os, 'timerfd_create', side_effect=OSError('unsupported'), create=True)
        timer.start()
        self.addCleanup(timer.stop)

    def test_expired_microphone_does_not_start_recorder(self):
        now = [0.0]
        child = Mock()
        child.stdout.fileno.return_value = 9
        def ready(fds, *_):
            now[0] = 11.0
            return ([], [], []) if len(fds) == 1 else ([0], [], [])
        with patch('time.clock_gettime', side_effect=lambda _: now[0]), \
             patch('time.monotonic', return_value=0.0), \
             patch.object(meter.select, 'select', side_effect=ready), \
             patch.object(meter.subprocess, 'Popen', return_value=child) as launch:
            self.assertEqual(meter.measure(['pw-record'], 0, lambda _: self.fail('unexpected sample')), 'no-samples')
            launch.assert_not_called()

    def test_microphone_rechecks_elapsed_time_with_no_input(self):
        now = [0.0]
        waits = []
        child = Mock()
        child.stdout.fileno.return_value = 9
        def ready(fds, _w, _x, timeout):
            if len(fds) == 1:
                return [], [], []
            waits.append(timeout)
            now[0] = 11.0
            return ([], [], []) if len(waits) == 1 else ([0], [], [])
        with patch('time.clock_gettime', side_effect=lambda _: now[0]), \
             patch('time.monotonic', return_value=0.0), \
             patch.object(meter.select, 'select', side_effect=ready), \
             patch.object(meter.subprocess, 'Popen', return_value=child):
            self.assertEqual(meter.measure(['pw-record'], 0, lambda _: self.fail('unexpected sample')), 'no-samples')
        self.assertEqual(len(waits), 1)
        self.assertLessEqual(waits[0], .25)
        child.kill.assert_called_once_with()
        child.stdout.close.assert_called_once_with()

    def test_microphone_does_not_read_pcm_ready_after_suspend(self):
        now = [0.0]
        child = Mock()
        child.stdout.fileno.return_value = 9
        def ready(fds, *_):
            if len(fds) == 1:
                return [], [], []
            now[0] = 11.0
            return [9], [], []
        with patch('time.clock_gettime', side_effect=lambda _: now[0]), \
             patch('time.monotonic', return_value=0.0), \
             patch.object(meter.select, 'select', side_effect=ready), \
             patch.object(meter.subprocess, 'Popen', return_value=child), \
             patch.object(meter.os, 'read', return_value=b'') as read:
            self.assertEqual(meter.measure(['pw-record'], 0, lambda _: self.fail('unexpected sample')), 'no-samples')
            read.assert_not_called()
        child.kill.assert_called_once_with()

    def test_expired_pcm_processing_does_not_publish_peak(self):
        now = [0.0]
        child = Mock()
        child.stdout.fileno.return_value = 9
        events = []
        def ready(fds, *_):
            # Admission checks watch only the control pipe. Return PCM
            # readiness only when the capture loop is watching its fd.
            return ([9], [], []) if 9 in fds else ([], [], [])
        def peak(_):
            now[0] = 11.0
            return 50
        with patch('time.clock_gettime', side_effect=lambda _: now[0]), \
             patch('time.monotonic', side_effect=lambda: now[0]), \
             patch.object(meter.subprocess, 'Popen', return_value=child) as launch, \
             patch.object(meter.select, 'select', side_effect=ready), \
             patch.object(meter.os, 'read', return_value=bytes(meter.BLOCK)), \
             patch.object(meter, 'peak_percent', side_effect=peak) as calculate:
            self.assertEqual(meter.measure(['pw-record'], 0, events.append), 'no-samples')
            launch.assert_called_once()
            calculate.assert_called_once()
        self.assertEqual(events, [])
        child.kill.assert_called_once_with()

    def test_stop_during_pcm_processing_does_not_publish_peak(self):
        # Real control pipe, select and recorder subprocess; synthetic PCM
        # avoids touching a physical microphone. Inject stop during processing.
        r, w = os.pipe()
        events = []
        original_peak = meter.peak_percent
        def peak(block):
            result = original_peak(block)
            os.write(w, b'stop')
            return result
        argv = [sys.executable, '-I', '-S', '-c',
                f'import os, time; os.write(1, bytes({meter.BLOCK})); time.sleep(10)']
        try:
            with patch.object(meter, 'peak_percent', side_effect=peak) as calculate:
                self.assertEqual(meter.measure(argv, r, events.append, duration=3), 'stopped')
                calculate.assert_called_once()
            self.assertEqual(events, [])
        finally:
            os.close(r)
            os.close(w)

    def test_expired_speaker_does_not_start_player(self):
        now = [0.0]
        child = Mock()
        child.poll.return_value = 0
        def ready(*_):
            now[0] = 5.0
            return [], [], []
        with patch('time.clock_gettime', side_effect=lambda _: now[0]), \
             patch('time.monotonic', return_value=0.0), \
             patch.object(speaker.select, 'select', side_effect=ready), \
             patch.object(speaker.os, 'pidfd_open', side_effect=OSError('unavailable')), \
             patch.object(speaker.subprocess, 'Popen', return_value=child) as launch:
            self.assertFalse(speaker.play(['pw-play'], b'pcm', 0))
            launch.assert_not_called()

    def test_pidfd_timeout_after_suspend_with_and_without_exit(self):
        for exited in (False, True):
            with self.subTest(exited=exited):
                r, w = os.pipe()
                now = [0.0]
                waits = []
                child = Mock(pid=123)
                child.poll.return_value = 0
                poller = Mock()
                def poll(timeout):
                    waits.append(timeout)
                    now[0] = 5.0
                    return [(r, speaker.select.POLLIN)] if exited or len(waits) > 1 else []
                poller.poll.side_effect = poll
                try:
                    with patch('time.clock_gettime', side_effect=lambda _: now[0]), \
                         patch('time.monotonic', return_value=0.0), \
                         patch.object(speaker.os, 'pidfd_open', return_value=r), \
                         patch.object(speaker.select, 'poll', return_value=poller):
                        self.assertFalse(speaker.wait_playback(child, 0, 4.0))
                    self.assertEqual(len(waits), 1)
                    self.assertLessEqual(waits[0], 250)
                    with self.assertRaises(OSError):
                        os.fstat(r)
                finally:
                    for fd in (r, w):
                        try:
                            os.close(fd)
                        except OSError:
                            pass

    def test_fallback_player_exit_after_suspend_is_not_success(self):
        now = [0.0]
        child = Mock()
        child.poll.return_value = 0
        def ready(*_):
            now[0] = 5.0
            return [], [], []
        with patch('time.clock_gettime', side_effect=lambda _: now[0]), \
             patch('time.monotonic', return_value=0.0), \
             patch.object(speaker.os, 'pidfd_open', side_effect=OSError('unavailable')), \
             patch.object(speaker.select, 'select', side_effect=ready):
            self.assertFalse(speaker.wait_playback(child, 0, 4.0))


if __name__ == '__main__':
    unittest.main()
