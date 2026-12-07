# SPDX-License-Identifier: MIT
"""Process lifecycle checks using disposable children, never a real clipboard."""
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'companion-shell'))
import session_extras as extras
import clipboard_event as worker


class ClipboardEventTests(unittest.TestCase):
    def test_stalled_input_discards_partial_text(self):
        reader, writer = os.pipe()
        os.write(writer, b'partial')
        # Close eventually even on the original implementation, so RED cannot hang.
        closer = threading.Timer(.3, os.close, args=(writer,))
        closer.start()
        try:
            with os.fdopen(reader, 'r', encoding='utf-8') as source, \
                 patch.dict(os.environ, {'CLIPBOARD_STATE': 'data'}), \
                 patch.object(worker, 'CLIPBOARD_READ_TIMEOUT', .05, create=True), \
                 patch.object(worker.sys, 'stdin', source), \
                 patch.object(worker, 'emit') as emit:
                worker.clipboard_event(emit)
                emit.assert_not_called()
        finally:
            closer.join()

    def test_complete_input_preserves_text_and_existing_limits(self):
        for raw, expected in ((b'hello\n', 'hello\n'), ('한글 😀'.encode(), '한글 😀'),
                              (b'x' * worker.MAX_TEXT, 'x' * worker.MAX_TEXT),
                              (b'x' * (worker.MAX_TEXT + 1), None), (b'', None),
                              (b'\xff', None), (b'a\x00b', None), (b' \t\n', None)):
            with self.subTest(size=len(raw)), tempfile.TemporaryFile(mode='w+', encoding='utf-8') as source:
                source.buffer.write(raw)
                source.seek(0)
                with patch.dict(os.environ, {'CLIPBOARD_STATE': 'data'}), \
                     patch.object(worker.sys, 'stdin', source), patch.object(worker, 'emit') as emit:
                    worker.clipboard_event(emit)
                    if expected is None:
                        emit.assert_not_called()
                    else:
                        emit.assert_called_once_with({'text': expected})

    def test_sensitive_and_unknown_states_do_not_access_input(self):
        for state in ('sensitive', 'nil', 'clear', 'unknown'):
            with patch.dict(os.environ, {'CLIPBOARD_STATE': state}), \
                 patch.object(worker.sys, 'stdin') as source, patch.object(worker, 'emit') as emit:
                worker.clipboard_event(emit)
                source.fileno.assert_not_called()
                source.buffer.read.assert_not_called()
                emit.assert_not_called()


@unittest.skipUnless(hasattr(os, 'pidfd_open'), 'pidfd API unavailable')
class ClipboardWatchTests(unittest.TestCase):
    def setUp(self):
        try:
            os.close(os.pidfd_open(os.getpid()))
        except OSError:
            self.skipTest('pidfd syscall unavailable')
        self.waits, self.events, self.children = [], [], []
        self.addCleanup(self.cleanup_children)
        self.addCleanup(setattr, extras, 'stopping', extras.stopping)
        extras.stopping = False
        self.spawn = subprocess.Popen
        self.code = 'import time; time.sleep(.35); raise SystemExit(7)'
        for sig in (signal.SIGTERM, signal.SIGINT):
            self.addCleanup(signal.signal, sig, signal.getsignal(sig))
            signal.signal(sig, extras.stop_requested)
        for name, value in (('parent_guard', lambda: None), ('emit', self.events.append)):
            p = patch.object(extras, name, value)
            p.start()
            self.addCleanup(p.stop)
        p = patch.object(extras.subprocess, 'Popen', side_effect=self.launch)
        p.start()
        self.addCleanup(p.stop)

    def cleanup_children(self):
        for child in self.children:
            if child.poll() is None:
                child.kill()
                child.wait(timeout=2)

    def launch(self, args, **kwargs):
        self.assertEqual(args, ["wl-paste", "--type", "text", "--watch", sys.executable, "-B",
                                str(Path(extras.__file__).resolve().with_name("clipboard_event.py"))])
        child = self.spawn([sys.executable, '-c', self.code], **kwargs)
        self.children.append(child)
        wait = child.wait

        def record(timeout=None):
            self.waits.append(timeout)
            return wait(timeout=timeout)

        child.wait = record
        return child

    def expire_soon(self):
        real = time.clock_gettime
        first = True

        def clock(clock_id):
            nonlocal first
            now = real(clock_id)
            if first:
                first = False
                return now - 900 + .15
            return now

        return patch.object(extras.time, 'clock_gettime', side_effect=clock)

    def test_unlimited_wait_has_no_timed_child_poll(self):
        self.assertEqual(extras.watch_clipboard(0), 7)
        self.assertEqual(self.events, [{'ready': True}])
        self.assertNotIn(.5, self.waits)

    def test_finite_recording_expires_and_reaps_child(self):
        self.code = 'import time; time.sleep(5)'
        with self.expire_soon():
            self.assertEqual(extras.watch_clipboard(15), 0)
        self.assertEqual(self.events, [{'ready': True}, {'expired': True}])
        self.assertIsNotNone(self.children[0].poll())
        self.assertNotIn(.5, self.waits)

    def test_stop_signal_wakes_wait_and_restores_wakeup_fd(self):
        self.code = 'import time; time.sleep(5)'
        read_fd, write_fd = os.pipe2(os.O_NONBLOCK | os.O_CLOEXEC)
        old = signal.set_wakeup_fd(write_fd)
        timer = threading.Timer(.15, lambda: os.kill(os.getpid(), signal.SIGTERM))
        try:
            def ready(value):
                self.events.append(value)
                if value == {'ready': True}:
                    timer.start()

            with patch.object(extras, 'emit', side_effect=ready):
                self.assertEqual(extras.watch_clipboard(0), 0)
            self.assertEqual(signal.set_wakeup_fd(old), write_fd)
            self.assertEqual(self.events, [{'ready': True}])
            self.assertNotIn(.5, self.waits)
        finally:
            timer.cancel()
            if timer.ident is not None:
                timer.join()
            signal.set_wakeup_fd(old)
            os.close(read_fd)
            os.close(write_fd)

    def test_pidfd_unavailable_retains_original_wait(self):
        with patch.object(os, 'pidfd_open', side_effect=OSError('unsupported')):
            self.assertEqual(extras.watch_clipboard(0), 7)
        self.assertIn(.5, self.waits)

    @unittest.skipUnless(hasattr(os, 'timerfd_create'), 'timerfd API unavailable')
    def test_finite_timer_uses_absolute_boottime_deadline(self):
        try:
            fd = os.timerfd_create(time.CLOCK_BOOTTIME, flags=os.TFD_CLOEXEC)
            try:
                os.timerfd_settime(fd, flags=os.TFD_TIMER_ABSTIME,
                                   initial=time.clock_gettime(time.CLOCK_BOOTTIME) + 1)
            finally:
                os.close(fd)
        except OSError:
            self.skipTest('timerfd syscall unavailable')
        self.code = 'import time; time.sleep(5)'
        with patch.object(os, 'timerfd_create', wraps=os.timerfd_create) as create, \
                patch.object(os, 'timerfd_settime', wraps=os.timerfd_settime) as arm, self.expire_soon():
            self.assertEqual(extras.watch_clipboard(15), 0)
        create.assert_called_once_with(time.CLOCK_BOOTTIME, flags=os.TFD_CLOEXEC)
        self.assertEqual(arm.call_args.kwargs['flags'], os.TFD_TIMER_ABSTIME)
        self.assertEqual(self.events, [{'ready': True}, {'expired': True}])

    def test_timerfd_unavailable_retains_finite_expiry(self):
        self.code = 'import time; time.sleep(5)'
        with patch.object(os, 'timerfd_create', side_effect=OSError('unsupported'), create=True), self.expire_soon():
            self.assertEqual(extras.watch_clipboard(15), 0)
        self.assertEqual(self.events, [{'ready': True}, {'expired': True}])
        self.assertIsNotNone(self.children[0].poll())
        self.assertNotIn(.5, self.waits)


if __name__ == '__main__':
    unittest.main()
