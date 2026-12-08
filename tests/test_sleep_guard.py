# SPDX-License-Identifier: MIT
"""Sleep guard tests without a compositor, real logind or a system sleep."""
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import threading
import types
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'companion-shell'))
# The guard needs just the existing same-UID supervisor probe.
sys.modules.setdefault('bridge', types.SimpleNamespace(managed_session_request=lambda _: False))
import sleep_guard as guard


class GuardTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='mm-sleep-')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.control = self.root / 'control'
        self.env = {'MARSHMALLOW_STANDALONE': '1', 'MARSHMALLOW_SLEEP_GUARD': '1',
                    'MARSHMALLOW_COMPOSITOR': 'niri', 'WAYLAND_DISPLAY': 'wayland-test',
                    'MARSHMALLOW_SESSION_CONTROL': str(self.control)}
        self.context = (':1.5', '/org/freedesktop/login1/session/_1')

    def test_opt_in_and_supported_backend_only(self):
        self.assertTrue(guard.enabled(self.env))
        for key, value in (('MARSHMALLOW_STANDALONE', '0'), ('MARSHMALLOW_SLEEP_GUARD', '0'),
                           ('MARSHMALLOW_COMPOSITOR', 'kwin'), ('WAYLAND_DISPLAY', ''),
                           ('MARSHMALLOW_LOCKER', 'kwin'), ('MARSHMALLOW_SESSION_CONTROL', '')):
            with self.subTest(key=key), patch.dict(self.env, {key: value}):
                self.assertFalse(guard.enabled(self.env))

    def test_command_uses_fixed_config_and_quoted_callback(self):
        import shlex
        argv = guard.watcher_command('/tmp/swayidle', '/tmp/python space', '/tmp/guard; test.py')
        self.assertEqual(argv[:5], ['/tmp/swayidle', '-C', '/dev/null', '-w', 'before-sleep'])
        self.assertEqual(shlex.split(argv[5]), ['/tmp/python space', '-B', '/tmp/guard; test.py', 'before-sleep'])

    def test_session_resolution_rejects_foreign_remote_and_inactive(self):
        for values, expected in (([self.context[0], self.context[1], True, False], self.context),
                                 ([self.context[0], self.context[1], False], None),
                                 ([self.context[0], self.context[1], True, True], None),
                                 (['org.freedesktop.login1'], None),
                                 ([self.context[0], '/wrong'], None)):
            with self.subTest(values=values), patch.object(guard, 'scalar', side_effect=values):
                self.assertEqual(guard.active_session(guard.deadline_now() + 2), expected)

    def test_event_rechecks_session_and_never_locks_foreign_session(self):
        for observed in (None, (':1.6', self.context[1]), (self.context[0], '/org/freedesktop/login1/session/_2')):
            with self.subTest(observed=observed), patch.dict(os.environ, self.env, clear=True), \
                 patch.object(guard, 'active_session', return_value=observed), \
                 patch.object(guard.bridge, 'managed_session_request', return_value=True), \
                 patch.object(guard, 'lock_before_deadline') as lock:
                self.assertFalse(guard.before_sleep(self.context))
                lock.assert_not_called()
        with patch.dict(os.environ, self.env, clear=True), patch.object(guard, 'active_session', return_value=self.context), \
             patch.object(guard.bridge, 'managed_session_request', return_value=True), \
             patch.object(guard, 'shell_ipc', return_value='unavailable'), \
             patch.object(guard.shutil, 'which', return_value='/tmp/swaylock'), \
             patch.object(guard, 'lock_before_deadline', return_value=True) as lock:
            self.assertTrue(guard.before_sleep(self.context))
            lock.assert_called_once()

    def native_event(self, answers):
        calls = []
        def ipc(method, deadline):
            calls.append(method)
            answer = answers.pop(0) if answers else 'pending'
            if isinstance(answer, Exception):
                raise answer
            return answer
        with patch.dict(os.environ, self.env, clear=True), patch.object(guard, 'active_session', return_value=self.context), \
             patch.object(guard.bridge, 'managed_session_request', return_value=True), \
             patch.object(guard, 'shell_ipc', side_effect=ipc), \
             patch.object(guard, 'BUDGET', 0.4), \
             patch.object(guard.shutil, 'which', return_value='/tmp/swaylock'), \
             patch.object(guard, 'lock_before_deadline', return_value=True) as swaylock:
            return guard.before_sleep(self.context), calls, swaylock.call_count

    def test_native_lock_waits_for_compositor_confirmation(self):
        result, calls, swaylock = self.native_event(['pending', 'pending', 'secure'])
        self.assertTrue(result)
        self.assertEqual(calls, ['lockForSleep', 'lockState', 'lockState'])
        self.assertEqual(swaylock, 0)

    def test_native_lock_unconfirmed_never_reports_locked_or_races_swaylock(self):
        result, calls, swaylock = self.native_event(['pending'])
        self.assertFalse(result)
        self.assertEqual(calls[0], 'lockForSleep')
        self.assertEqual(swaylock, 0)
        result, _, swaylock = self.native_event(['pending', 'unlocked'])
        self.assertFalse(result)
        self.assertEqual(swaylock, 0)

    def test_native_pending_retries_failed_observation_without_second_locker(self):
        for error in (OSError('IPC unavailable'), ValueError('invalid IPC'),
                      subprocess.TimeoutExpired('qs', 0.1), ''):
            with self.subTest(error=error):
                result, calls, swaylock = self.native_event(['pending', error, 'secure'])
                self.assertTrue(result)
                self.assertEqual(calls, ['lockForSleep', 'lockState', 'lockState'])
                self.assertEqual(swaylock, 0)

    def test_native_pending_persistent_ipc_error_never_falls_back(self):
        for error in (subprocess.TimeoutExpired('qs', 0.1), ''):
            with self.subTest(error=error):
                result, calls, swaylock = self.native_event(['pending'] + [error] * 20)
                self.assertFalse(result)
                self.assertGreaterEqual(len(calls), 3)
                self.assertEqual(calls.count('lockForSleep'), 1)
                self.assertTrue(all(method == 'lockState' for method in calls[1:]))
                self.assertEqual(swaylock, 0)

    def test_late_secure_reply_is_not_confirmation_within_budget(self):
        with patch.object(guard, 'shell_ipc', return_value='secure'), \
             patch.object(guard, 'deadline_now', return_value=2.0):
            self.assertFalse(guard.native_lock_before_deadline(1.0))

    def test_swaylock_provider_or_missing_shell_keeps_swaylock_path(self):
        for answer in ('unavailable', '', 'garbage', OSError('qs unavailable')):
            with self.subTest(answer=answer):
                result, calls, swaylock = self.native_event([answer])
                self.assertTrue(result)
                self.assertEqual(calls, ['lockForSleep'])
                self.assertEqual(swaylock, 1)

    def test_singleton_lock_rejects_second_instance_and_symlink(self):
        path = self.root / 'sleep-guard.lock'
        with guard.singleton(path):
            with self.assertRaises(OSError):
                with guard.singleton(path):
                    self.fail('duplicate watcher acquired')
        path.unlink()
        target = self.root / 'target'
        target.write_text('untouched')
        path.symlink_to(target)
        with self.assertRaises(OSError):
            with guard.singleton(path):
                self.fail('symlink acquired')
        self.assertEqual(target.read_text(), 'untouched')

    def test_ready_descriptor_lives_until_confirmation_and_closes_afterward(self):
        child = Mock()
        child.poll.return_value = None
        observed = []

        def spawn(args, **kwargs):
            fd, = kwargs['pass_fds']
            observed.append(fd)
            return child

        def read(fd, size, offset):
            self.assertEqual(fd, observed[0])
            os.fstat(fd)
            return b'\n'

        with patch.object(guard.subprocess, 'Popen', side_effect=spawn), \
             patch.object(guard.os, 'pread', side_effect=read):
            self.assertTrue(guard.lock_before_deadline('/fixture/swaylock', guard.deadline_now() + 3))
        with self.assertRaises(OSError):
            os.fstat(observed[0])
        child.terminate.assert_not_called()
        child.kill.assert_not_called()

    def test_late_ready_read_never_confirms_lock(self):
        child = Mock()
        child.poll.return_value = None
        clock = [0.0]

        def read(*args):
            clock[0] = 2.0
            return b'\n'

        with patch.object(guard.subprocess, 'Popen', return_value=child), \
             patch.object(guard.os, 'pread', side_effect=read), \
             patch.object(guard, 'deadline_now', side_effect=lambda: clock[0]):
            self.assertFalse(guard.lock_before_deadline('/fixture/swaylock', 1.0))
        child.terminate.assert_not_called()
        child.kill.assert_not_called()

    def test_initial_ipc_timeout_recovers_confirmation_without_second_request(self):
        error = subprocess.TimeoutExpired('qs', 0.1)
        with patch.object(guard, 'shell_ipc', side_effect=[error, 'pending', 'secure']) as ipc:
            self.assertIs(guard.native_lock_before_deadline(guard.deadline_now() + 1), True)
        self.assertEqual([call.args[0] for call in ipc.call_args_list],
                         ['lockForSleep', 'lockState', 'lockState'])

    def test_initial_ipc_timeout_without_confirmation_never_requests_fallback(self):
        error = subprocess.TimeoutExpired('qs', 0.1)
        for answer in ('pending', '', 'unlocked'):
            with self.subTest(answer=answer):
                calls = []
                def ipc(method, deadline):
                    calls.append(method)
                    if method == 'lockForSleep':
                        raise error
                    return answer
                with patch.object(guard, 'shell_ipc', side_effect=ipc):
                    self.assertIs(guard.native_lock_before_deadline(guard.deadline_now() + 0.2), False)
                self.assertEqual(calls.count('lockForSleep'), 1)
                self.assertIn('lockState', calls)

    def test_initial_ipc_timeout_then_pending_never_falls_back(self):
        with patch.object(guard, 'shell_ipc', side_effect=[
                subprocess.TimeoutExpired('qs', 0.1), 'pending', 'unavailable']) as ipc:
            self.assertIs(guard.native_lock_before_deadline(guard.deadline_now() + 1), False)
        self.assertEqual([call.args[0] for call in ipc.call_args_list],
                         ['lockForSleep', 'lockState', 'lockState'])

    def test_initial_ipc_timeout_explicit_unavailable_allows_fallback(self):
        with patch.object(guard, 'shell_ipc', side_effect=[
                subprocess.TimeoutExpired('qs', 0.1), 'unavailable']) as ipc:
            self.assertIsNone(guard.native_lock_before_deadline(guard.deadline_now() + 1))
        self.assertEqual([call.args[0] for call in ipc.call_args_list],
                         ['lockForSleep', 'lockState'])

    def test_real_child_ready_and_failure_paths_preserve_locker(self):
        script = self.root / 'locker'
        script.write_text('#!' + sys.executable + '\n' + '''import os,sys,time
fd=int(sys.argv[sys.argv.index('--ready-fd')+1])
mode=os.environ['MODE']
if mode=='exit': sys.exit(0)
if mode=='ready': os.write(fd,b'\\n')
if mode=='invalid': os.write(fd,b'x')
time.sleep(20)
''')
        script.chmod(0o700)
        real_spawn = subprocess.Popen
        children = []
        def spawn(*args, **kwargs):
            child = real_spawn(*args, **kwargs)
            children.append(child)
            return child
        try:
            with patch.object(guard.subprocess, 'Popen', side_effect=spawn):
                for mode in ('ready', 'exit', 'invalid', 'never'):
                    with self.subTest(mode=mode), patch.dict(os.environ, {'MODE': mode}):
                        self.assertEqual(guard.lock_before_deadline(str(script), guard.deadline_now() + (0.2 if mode == 'never' else 3)), mode == 'ready')
                        if mode != 'exit':
                            self.assertIsNone(children[-1].poll())
        finally:
            for child in children:
                if child.poll() is None:
                    child.kill()
                child.wait(timeout=2)

    def require_pidfd(self):
        try:
            fd = os.pidfd_open(os.getpid())
        except (AttributeError, OSError):
            self.skipTest('pidfd unavailable on this kernel')
        else:
            os.close(fd)

    def test_wait_watcher_child_exit_without_periodic_sleep(self):
        self.require_pidfd()
        with subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(.15); raise SystemExit(7)']) as child:
            with patch.object(guard.time, 'sleep', side_effect=AssertionError('periodic polling')):
                self.assertFalse(guard.wait_watcher(child, os.getppid(), lambda: False))
            self.assertEqual(child.wait(timeout=2), 7)

    def test_wait_watcher_parent_exit_does_not_kill_watcher(self):
        self.require_pidfd()
        with subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(.15)']) as parent, \
             subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(3)']) as child:
            try:
                # Simulate the session parent with a real, short-lived PID.
                with patch.object(guard.os, 'getppid', return_value=parent.pid), \
                     patch.object(guard.time, 'sleep', side_effect=AssertionError('periodic polling')):
                    self.assertTrue(guard.wait_watcher(child, parent.pid, lambda: False))
                self.assertIsNone(child.poll(), 'the caller owns watcher cleanup')
            finally:
                guard.stop_watcher(child)

    def test_wait_watcher_signal_wakes_and_restores_wakeup_fd(self):
        self.require_pidfd()
        stopped = False

        def stop(*_):
            nonlocal stopped
            stopped = True

        read_fd, write_fd = os.pipe2(os.O_NONBLOCK | os.O_CLOEXEC)
        previous_fd = signal.set_wakeup_fd(write_fd)
        previous_handler = signal.signal(signal.SIGUSR1, stop)
        timer = threading.Timer(.15, lambda: os.kill(os.getpid(), signal.SIGUSR1))
        with subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(3)']) as child:
            try:
                timer.start()
                with patch.object(guard.time, 'sleep', side_effect=AssertionError('periodic polling')):
                    self.assertTrue(guard.wait_watcher(child, os.getppid(), lambda: stopped))
                self.assertTrue(stopped)
                self.assertIsNone(child.poll())
                self.assertEqual(signal.set_wakeup_fd(write_fd), write_fd)
            finally:
                timer.cancel()
                timer.join()
                signal.set_wakeup_fd(previous_fd)
                signal.signal(signal.SIGUSR1, previous_handler)
                os.close(read_fd)
                os.close(write_fd)
                guard.stop_watcher(child)

    def test_wait_watcher_falls_back_and_closes_partial_pidfd_setup(self):
        parent_fd = os.open('/dev/null', os.O_RDONLY)
        child = types.SimpleNamespace(pid=123, poll=Mock(side_effect=[None, 7]))
        try:
            with patch.object(guard.os, 'pidfd_open', side_effect=[parent_fd, OSError('not supported')], create=True), \
                 patch.object(guard.time, 'sleep') as sleep:
                self.assertFalse(guard.wait_watcher(child, os.getppid(), lambda: False))
            sleep.assert_called_once_with(.1)
            with self.assertRaises(OSError):
                os.fstat(parent_fd)
        finally:
            try:
                os.close(parent_fd)
            except OSError:
                pass

    def test_watcher_stop_terminates_only_owned_watcher(self):
        child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'], start_new_session=True)
        try:
            guard.stop_watcher(child)
            self.assertIsNotNone(child.poll())
        finally:
            if child.poll() is None:
                child.kill(); child.wait(timeout=2)



class SuspendDeadlineTests(unittest.TestCase):
    def setUp(self):
        self.boot = 100.0
        clock = patch.object(guard.time, 'clock_gettime', side_effect=lambda _: self.boot)
        mono = patch.object(guard.time, 'monotonic', return_value=100.0)
        clock.start()
        mono.start()
        self.addCleanup(clock.stop)
        self.addCleanup(mono.stop)

    def test_native_secure_after_suspend_rejected(self):
        def ipc(method, deadline):
            self.boot = 110.0
            return 'secure'
        with patch.object(guard, 'shell_ipc', side_effect=ipc):
            self.assertIs(guard.native_lock_before_deadline(103.0), False)

    def test_pending_stops_before_late_poll(self):
        def suspend(_):
            self.boot = 110.0
        with patch.object(guard, 'shell_ipc', side_effect=['pending', 'secure']) as ipc, \
                patch.object(guard.time, 'sleep', side_effect=suspend):
            self.assertIs(guard.native_lock_before_deadline(103.0), False)
            ipc.assert_called_once_with('lockForSleep', 103.0)

    def test_session_check_crossed_suspend_never_launches_locker(self):
        expected = (':1.2', '/org/freedesktop/login1/session/_32')
        def active(deadline):
            self.boot = 110.0
            return expected
        with patch.object(guard, 'enabled', return_value=True), \
                patch.object(guard.bridge, 'managed_session_request', return_value=True), \
                patch.object(guard, 'active_session', side_effect=active), \
                patch.object(guard, 'native_lock_before_deadline', return_value=True) as native, \
                patch.object(guard, 'lock_before_deadline') as fallback:
            self.assertFalse(guard.before_sleep(expected))
            native.assert_not_called()
            fallback.assert_not_called()

    def test_ready_after_suspend_is_not_confirmation(self):
        child = Mock()
        child.poll.return_value = None
        def ready(*args):
            self.boot = 110.0
            return b'\n'
        with patch.object(guard.subprocess, 'Popen', return_value=child), \
                patch.object(guard.os, 'pread', side_effect=ready):
            self.assertFalse(guard.lock_before_deadline('/fixture/swaylock', 103.0))
        child.terminate.assert_not_called()
        child.kill.assert_not_called()

    def test_expired_query_does_not_spawn(self):
        self.boot = 110.0
        with patch.object(guard.subprocess, 'run', return_value=types.SimpleNamespace(returncode=0, stdout='{}')) as run:
            self.assertEqual(guard.shell_ipc('lockForSleep', 103.0), '')
            with self.assertRaisesRegex(ValueError, 'deadline expired'):
                guard.scalar([], 's', 103.0)
            run.assert_not_called()

    def test_late_logind_reply_is_not_accepted(self):
        def reply(*args, **kwargs):
            self.boot = 110.0
            return types.SimpleNamespace(stdout='{"type":"s","data":":1.2"}')
        with patch.object(guard.subprocess, 'run', side_effect=reply):
            with self.assertRaisesRegex(ValueError, 'deadline expired'):
                guard.scalar([], 's', 103.0)

    def test_late_native_unavailable_does_not_start_fallback(self):
        expected = (':1.2', '/org/freedesktop/login1/session/_32')
        def ipc(method, deadline):
            self.boot = 110.0
            return 'unavailable'
        with patch.object(guard, 'enabled', return_value=True), \
                patch.object(guard.bridge, 'managed_session_request', return_value=True), \
                patch.object(guard, 'active_session', return_value=expected), \
                patch.object(guard, 'shell_ipc', side_effect=ipc), \
                patch.object(guard.shutil, 'which', return_value='/fixture/swaylock'), \
                patch.object(guard, 'lock_before_deadline', return_value=True) as fallback:
            self.assertFalse(guard.before_sleep(expected))
            fallback.assert_not_called()

    def test_on_time_native_success_and_fallback_unchanged(self):
        with patch.object(guard, 'shell_ipc', return_value='secure'):
            self.assertIs(guard.native_lock_before_deadline(103.0), True)
        with patch.object(guard, 'shell_ipc', return_value='unavailable'):
            self.assertIsNone(guard.native_lock_before_deadline(103.0))


if __name__ == '__main__':
    unittest.main()
