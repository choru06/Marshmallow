#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
import importlib.util
import os
from pathlib import Path
import signal
import sys
import threading
import time
import types
import unittest
from unittest.mock import Mock, patch

SHELL = Path(__file__).resolve().parents[1] / 'companion-shell'
sys.path.insert(0, str(SHELL))
spec = importlib.util.spec_from_file_location('session_extras', SHELL / 'session_extras.py')
extras = importlib.util.module_from_spec(spec)
spec.loader.exec_module(extras)


class KeepAwakeTests(unittest.TestCase):
    def activate(self, context):
        context.start()
        self.addCleanup(context.stop)

    def setUp(self):
        extras.stopping = False
        self.addCleanup(setattr, extras, 'stopping', False)
        self.bus, self.interface = Mock(), Mock()
        self.bus.get_name_owner.return_value = ':1.5'
        self.bus.name_has_owner.return_value = True
        self.interface.Inhibit.return_value = 7
        dbus = types.SimpleNamespace(SessionBus=lambda: self.bus,
                                     Interface=lambda *_: self.interface,
                                     DBusException=RuntimeError)
        self.activate(patch.dict(sys.modules, {'dbus': dbus}))
        self.activate(patch.object(extras, 'parent_guard'))
        self.events = []
        self.activate(patch.object(extras, 'emit', side_effect=self.events.append))

    def test_indefinite_lease_waits_for_real_stop_signal(self):
        prior = signal.signal(signal.SIGTERM, extras.stop_requested)
        self.addCleanup(signal.signal, signal.SIGTERM, prior)
        reader, writer = os.pipe2(os.O_NONBLOCK | os.O_CLOEXEC)
        self.addCleanup(os.close, reader)
        self.addCleanup(os.close, writer)
        old = signal.set_wakeup_fd(writer)
        self.addCleanup(signal.set_wakeup_fd, old)
        started = threading.Event()
        def stop():
            started.wait(1)
            threading.Event().wait(.05)
            os.kill(os.getpid(), signal.SIGTERM)
        thread = threading.Thread(target=stop)
        thread.start()
        try:
            with patch.object(extras, 'emit', side_effect=lambda value: (self.events.append(value), started.set())), \
                 patch.object(extras.time, 'sleep', wraps=time.sleep) as sleep:
                extras.keep_awake(0)
            sleep.assert_not_called()
            self.assertEqual(signal.set_wakeup_fd(writer), writer)
        finally:
            thread.join()
        self.assertEqual(self.events, [{'ready': True}])
        self.interface.UnInhibit.assert_called_once_with(7, timeout=3)

    def test_owner_replacement_stops_after_five_seconds_without_quarter_second_polls(self):
        clock = [0.0]
        self.bus.get_name_owner.side_effect = [':1.5', ':1.6']
        poller = Mock()
        def poll(timeout):
            clock[0] += timeout / 1000
            return []
        poller.poll.side_effect = poll
        with patch.object(extras.time, 'monotonic', side_effect=lambda: clock[0]), \
             patch.object(extras.time, 'sleep', side_effect=lambda seconds: clock.__setitem__(0, clock[0] + seconds)) as sleep, \
             patch.object(extras.select, 'poll', return_value=poller):
            extras.keep_awake(0)
        sleep.assert_not_called()
        poller.poll.assert_called_once_with(5000)
        self.assertEqual(self.events, [{'ready': True}])
        self.interface.UnInhibit.assert_called_once_with(7, timeout=3)

    @unittest.skipUnless(hasattr(os, 'timerfd_create'), 'Python timerfd unavailable')
    def test_finite_lease_expires_using_real_boottime_timer(self):
        clock = time.clock_gettime
        deadline = clock(time.CLOCK_BOOTTIME) + .05
        first = [True]
        def read_clock(which):
            if first[0]:
                first[0] = False
                return deadline - 900
            return clock(which)
        with patch.object(extras.time, 'clock_gettime', side_effect=read_clock), \
             patch.object(extras.time, 'sleep', wraps=time.sleep) as sleep, \
             patch.object(os, 'timerfd_settime', wraps=os.timerfd_settime) as arm:
            extras.keep_awake(15)
        sleep.assert_not_called()
        arm.assert_called_once()
        self.assertEqual(arm.call_args.kwargs['flags'], os.TFD_TIMER_ABSTIME)
        self.assertAlmostEqual(arm.call_args.kwargs['initial'], deadline, places=6)
        self.assertEqual(self.events, [{'ready': True}, {'expired': True}])
        self.interface.UnInhibit.assert_called_once_with(7, timeout=3)

    def test_pipe_unavailable_keeps_bounded_stop_polling(self):
        with patch.object(os, 'pipe2', side_effect=OSError('unsupported')), \
             patch.object(extras.time, 'sleep', side_effect=lambda _: extras.stop_requested()) as sleep:
            extras.keep_awake(0)
        sleep.assert_called_once_with(.25)
        self.assertEqual(self.events, [{'ready': True}])
        self.interface.UnInhibit.assert_called_once_with(7, timeout=3)

    def test_timer_unavailable_keeps_bounded_expiry_checks(self):
        clock = [0.0]
        poller = Mock()
        def poll(timeout):
            self.assertLessEqual(timeout, 250)
            clock[0] = 900.0
            return []
        poller.poll.side_effect = poll
        with patch.object(extras.time, 'clock_gettime', side_effect=lambda _: clock[0]), \
             patch.object(extras.time, 'sleep', side_effect=lambda _: clock.__setitem__(0, 900.0)), \
             patch.object(extras.select, 'poll', return_value=poller), \
             patch.object(os, 'timerfd_create', side_effect=OSError('unsupported'), create=True):
            extras.keep_awake(15)
        poller.poll.assert_called_once_with(250)
        self.assertEqual(self.events, [{'ready': True}, {'expired': True}])
        self.interface.UnInhibit.assert_called_once_with(7, timeout=3)


if __name__ == '__main__':
    unittest.main()
