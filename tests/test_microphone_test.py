#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
from contextlib import contextmanager, nullcontext
import importlib.util
import json
import os
import random
from pathlib import Path
import struct
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch

spec = importlib.util.spec_from_file_location("microphone_test", Path(__file__).resolve().parents[1] / "companion-shell/microphone_test.py")
meter = importlib.util.module_from_spec(spec)
spec.loader.exec_module(meter)


class MicrophoneTest(unittest.TestCase):
    def test_exact_target_no_fallback_or_file(self):
        args = meter.command("18446744073709551615")
        self.assertEqual(args[args.index("--target")+1], "18446744073709551615")
        self.assertEqual(args[-1], "-")
        self.assertNotIn("--raw", args)
        self.assertEqual(args[args.index("--format")+1], "s16")
        self.assertEqual(args[args.index("--channels")+1], "1")
        self.assertEqual(args[args.index("--rate")+1], "16000")
        props = json.loads(args[args.index("--properties")+1])
        for key in ("node.dont-fallback", "node.dont-reconnect", "node.dont-move"):
            self.assertIs(props[key], True)
        for value in ("", "0", "auto", "01", "18446744073709551616", "--target", None):
            with self.assertRaises(ValueError):
                meter.command(value)

    def test_peak_is_pcm_not_gain_and_handles_negative_full_scale(self):
        for values, expected in [([0,0],0),([8192,-1],25),([-32768,32767],100),([16384,0],50)]:
            self.assertEqual(meter.peak_percent(struct.pack("="+"h"*len(values),*values)),expected)
        for block in (b"",b"x"):
            with self.assertRaises(ValueError):
                meter.peak_percent(block)

    def run_measure(self, code, *, duration=0.3, close=False, stop_after_sample=False):
        r,w = os.pipe()
        events=[]
        try:
            if close:
                os.close(w)
                w=None
            def emit(event):
                events.append(event)
                if stop_after_sample:
                    os.write(w,b"STOP")
            reason=meter.measure([sys.executable,"-S","-c",code],r,emit,duration=duration)
            return reason,events
        finally:
            os.close(r)
            if w is not None:
                os.close(w)

    def test_real_pipe_reads_fragmented_pcm_and_stops_on_command(self):
        code="import os,struct,time; b=struct.pack('=h',16384)*1600; os.write(1,b[:5]); os.write(1,b[5:]); time.sleep(5)"
        reason,events=self.run_measure(code,stop_after_sample=True,duration=2)
        self.assertEqual(reason,"stopped")
        self.assertEqual(events,[{"event":"level","peak":50}])

    def test_cancel_during_pcm_processing_discards_unpublished_peak(self):
        # Real control pipe and child, synthetic PCM (no microphone access).
        # Cancel after select has returned audio readiness but before emit.
        for fallback in (False, True):
            for cancel in ("command", "eof"):
                with self.subTest(fallback=fallback, cancel=cancel):
                    reader, writer = os.pipe()
                    events = []
                    real_peak = meter.peak_percent

                    def peak(block):
                        nonlocal writer
                        value = real_peak(block)
                        if cancel == "command":
                            os.write(writer, b"STOP")
                        else:
                            os.close(writer)
                            writer = None
                        return value

                    timer = (patch.object(meter, "capture_timer", return_value=nullcontext(None))
                             if fallback else nullcontext())
                    try:
                        code = ("import os,time; os.write(1,bytes(3200)); "
                                "time.sleep(5)")
                        with timer, patch.object(meter, "peak_percent", side_effect=peak) as measured:
                            reason = meter.measure([sys.executable, "-S", "-c", code],
                                                   reader, events.append, duration=2)
                        measured.assert_called_once()
                        self.assertEqual(reason, "stopped")
                        self.assertEqual(events, [])
                    finally:
                        os.close(reader)
                        if writer is not None:
                            os.close(writer)

    def test_timeout_eof_and_no_samples_are_distinct(self):
        reason,events=self.run_measure("import time; time.sleep(5)")
        self.assertEqual((reason,events),("no-samples",[]))
        reason,events=self.run_measure("pass",duration=2)
        self.assertEqual((reason,events),("disconnected",[]))
        reason,events=self.run_measure("raise SystemExit(99)",close=True)
        self.assertEqual((reason,events),("stopped",[]))
        reason,events=self.run_measure("import os,time; os.write(1,b'\\0'*3200); time.sleep(5)",duration=2)
        self.assertEqual((reason,events),("finished",[{"event":"level","peak":0}]))

    def test_deadline_after_select_or_read_discards_late_audio(self):
        for late in ("select", "read"):
            with self.subTest(late=late):
                child = Mock()
                child.stdout.fileno.return_value = 9
                clock = [0.0]
                events = []

                def ready(fds, *_):
                    if len(fds) == 1:
                        return [], [], []
                    if late == "select":
                        clock[0] = 2.0
                    return [9], [], []

                def read(*_):
                    clock[0] = 2.0
                    return bytes(meter.BLOCK)

                with patch.object(meter.subprocess, "Popen", return_value=child), \
                     patch.object(meter, "audio_clock", side_effect=lambda: clock[0]), \
                     patch.object(meter, "capture_timer", return_value=nullcontext(None)), \
                     patch.object(meter.select, "select", side_effect=ready), \
                     patch.object(meter.os, "read", side_effect=read) as audio:
                    self.assertEqual(meter.measure(["pw-record"], 0, events.append, duration=1), "no-samples")
                self.assertEqual(events, [])
                self.assertEqual(audio.call_count, 0 if late == "select" else 1)
                child.stdout.close.assert_called_once_with()

    def test_stalled_child_reap_is_bounded_and_closes_audio_pipe(self):
        child = Mock()
        child.stdout.fileno.return_value = 9

        def wait(timeout=None):
            self.assertEqual(timeout, 0.2)
            raise meter.subprocess.TimeoutExpired("pw-record", timeout)

        child.wait.side_effect = wait
        with patch.object(meter.subprocess, "Popen", return_value=child), \
             patch.object(meter, "audio_clock", side_effect=[0.0, 0.0, 2.0]), \
             patch.object(meter, "capture_timer", return_value=nullcontext(None)), \
             patch.object(meter.select, "select", return_value=([], [], [])):
            with self.assertRaises(meter.subprocess.TimeoutExpired):
                meter.measure(["pw-record"], 0, lambda _: self.fail("unexpected sample"), duration=1)
        child.kill.assert_called_once_with()
        child.wait.assert_called_once_with(timeout=0.2)
        child.stdout.close.assert_called_once_with()

    def test_suspend_expiry_discards_audio_before_read(self):
        child = Mock()
        child.stdout.fileno.return_value = 9
        now = [100.0]
        events = []

        def ready(fds, *_):
            if len(fds) == 1:
                return [], [], []
            now[0] = 111.0  # BOOTTIME jumped while monotonic did not.
            return [9], [], []

        with patch.object(meter.subprocess, "Popen", return_value=child), \
             patch.object(meter.time, "clock_gettime", side_effect=lambda _: now[0]), \
             patch.object(meter.select, "select", side_effect=ready), \
             patch.object(meter.os, "timerfd_create", side_effect=OSError("unsupported"), create=True), \
             patch.object(meter.os, "read", return_value=b"") as audio:
            self.assertEqual(meter.measure(["pw-record"], 0, events.append), "no-samples")
        audio.assert_not_called()
        self.assertEqual(events, [])
        child.kill.assert_called_once_with()

    def test_fallback_checks_expiry_with_silent_recorder(self):
        child = Mock()
        child.stdout.fileno.return_value = 9
        now = [100.0]
        waits = []

        def ready(fds, _w, _x, timeout):
            if len(fds) == 1:
                return [], [], []
            waits.append(timeout)
            now[0] = 111.0
            return [], [], []

        with patch.object(meter.subprocess, "Popen", return_value=child), \
             patch.object(meter, "audio_clock", side_effect=lambda: now[0]), \
             patch.object(meter, "capture_timer", return_value=nullcontext(None)), \
             patch.object(meter.select, "select", side_effect=ready):
            self.assertEqual(meter.measure(["pw-record"], 0, lambda _: self.fail("late audio")), "no-samples")
        self.assertEqual(waits, [meter.FALLBACK_WAIT])

    @unittest.skipUnless(hasattr(os, "timerfd_create"), "timerfd API unavailable")
    def test_absolute_boottime_timer_is_readable_and_closed(self):
        with meter.capture_timer(meter.audio_clock() + .05) as fd:
            if fd is None:
                self.skipTest("timerfd syscall unavailable")
            self.assertEqual(meter.select.select([fd], [], [], 1)[0], [fd])
            self.assertFalse(os.get_inheritable(fd))
        with self.assertRaises(OSError):
            os.fstat(fd)

    def test_expired_pcm_processing_does_not_publish_peak(self):
        child = Mock()
        child.stdout.fileno.return_value = 9
        now = [0.0]
        events = []

        def peak(_):
            now[0] = 11.0
            return 50

        def ready(fds, *_):
            return ([9] if 9 in fds else [], [], [])

        with patch.object(meter.subprocess, "Popen", return_value=child), \
             patch.object(meter, "audio_clock", side_effect=lambda: now[0]), \
             patch.object(meter, "capture_timer", return_value=nullcontext(None)), \
             patch.object(meter.select, "select", side_effect=ready), \
             patch.object(meter.os, "read", return_value=bytes(meter.BLOCK)), \
             patch.object(meter, "peak_percent", side_effect=peak) as measured:
            self.assertEqual(meter.measure(["pw-record"], 0, events.append), "no-samples")
            measured.assert_called_once()
        self.assertEqual(events, [])

    @unittest.skipUnless(hasattr(os, "timerfd_create"), "timerfd API unavailable")
    def test_silent_capture_waits_on_kernel_timer_without_periodic_polling(self):
        real_select = meter.select.select
        waits = []

        def observed(readers, writers, errors, timeout):
            if len(readers) > 1:
                waits.append((len(readers), timeout))
            return real_select(readers, writers, errors, timeout)

        with meter.capture_timer(meter.audio_clock() + .05) as fd:
            if fd is None:
                self.skipTest("timerfd syscall unavailable")
        with patch.object(meter.select, "select", side_effect=observed):
            result = self.run_measure("import time; time.sleep(5)", duration=.6)
        self.assertEqual(result, ("no-samples", []))
        self.assertEqual(len(waits), 1, waits)
        self.assertEqual(waits[0][0], 3)
        self.assertGreater(waits[0][1], .25)

    def test_timer_arm_failure_closes_descriptor_and_falls_back(self):
        r, w = os.pipe()
        try:
            with patch.object(meter.os, "timerfd_create", return_value=r, create=True), \
                 patch.object(meter.os, "TFD_CLOEXEC", 0, create=True), \
                 patch.object(meter.os, "TFD_TIMER_ABSTIME", 1, create=True), \
                 patch.object(meter.os, "timerfd_settime", side_effect=OSError("unsupported"), create=True):
                with meter.capture_timer(1) as fd:
                    self.assertIsNone(fd)
            with self.assertRaises(OSError):
                os.fstat(r)
        finally:
            os.close(w)

    def test_fast_provider_cannot_exceed_sample_budget(self):
        code="import os,time; b=bytes(3200); [os.write(1,b) for _ in range(150)]; time.sleep(5)"
        reason,events=self.run_measure(code,duration=3)
        self.assertEqual(reason,"finished")
        self.assertEqual(len(events),100)
        self.assertTrue(all(event == {"event":"level","peak":0} for event in events))



class PeakWorkTests(unittest.TestCase):
    def test_native_pcm_peak_no_unpack_and_releases_buffer(self):
        rng = random.Random(2026)
        fixtures = [[-32768], [32767], [0], [-1, 0], [8192, -16384]]
        fixtures += [[rng.randrange(-32768, 32768) for _ in range(n)]
                     for n in (1, 2, 3, 16, 1600) for _ in range(10)]
        for samples in fixtures:
            pcm = struct.pack('=' + 'h' * len(samples), *samples)
            peak = max(map(abs, samples))
            expected = min(100, (peak * 100 + 16384) // 32768)
            with patch.object(meter.struct, 'iter_unpack', side_effect=AssertionError('tuple allocation')):
                self.assertEqual(meter.peak_percent(pcm), expected)
                mutable = bytearray(pcm)
                self.assertEqual(meter.peak_percent(mutable), expected)
                mutable.clear()
            # Other buffer objects retain the previous general buffer contract.
            self.assertEqual(meter.peak_percent(memoryview(pcm)), expected)



class MicrophoneAdmissionTests(unittest.TestCase):
    def test_cancel_or_eof_during_timer_setup_never_spawns(self):
        for cancel in ('command', 'eof'):
            with self.subTest(cancel=cancel):
                reader, writer = os.pipe()
                try:
                    real_timer = meter.capture_timer

                    @contextmanager
                    def cancelled_timer(deadline):
                        nonlocal writer
                        with real_timer(deadline) as timer:
                            if cancel == 'command':
                                os.write(writer, b'STOP')
                            else:
                                os.close(writer)
                                writer = None
                            yield timer

                    with patch.object(meter, 'capture_timer', cancelled_timer), \
                            patch.object(meter.subprocess, 'Popen', wraps=subprocess.Popen) as spawn:
                        reason = meter.measure([sys.executable, '-c', 'import time; time.sleep(10)'],
                                               reader, lambda _: self.fail('unexpected audio'))
                    self.assertEqual(reason, 'stopped')
                    self.assertEqual(spawn.call_count, 0)
                finally:
                    os.close(reader)
                    if writer is not None:
                        os.close(writer)

    def test_expiry_during_recorder_preparation_never_spawns(self):
        reader, writer = os.pipe()
        now = [100.0]
        real_cdll = meter.ctypes.CDLL

        def resumed(*args, **kwargs):
            value = real_cdll(*args, **kwargs)
            now[0] += 11
            return value

        try:
            with patch.object(meter, 'audio_clock', side_effect=lambda: now[0]), \
                    patch.object(meter.ctypes, 'CDLL', side_effect=resumed), \
                    patch.object(meter.subprocess, 'Popen', wraps=subprocess.Popen) as spawn:
                reason = meter.measure([sys.executable, '-c', 'import time; time.sleep(10)'],
                                       reader, lambda _: self.fail('unexpected audio'))
            self.assertEqual(reason, 'no-samples')
            self.assertEqual(spawn.call_count, 0)
        finally:
            os.close(reader)
            os.close(writer)


if __name__ == "__main__":
    unittest.main()
