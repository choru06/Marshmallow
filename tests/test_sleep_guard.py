# SPDX-License-Identifier: MIT
"""Sleep guard tests without a compositor, real logind or a system sleep."""
from contextlib import contextmanager
import fcntl
import os
from pathlib import Path
import shlex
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
import sleep_guard as guard
from standalone import compositor_ipc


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

    def test_managed_marshmallow_requires_opt_in_and_supervisor(self):
        self.env['MARSHMALLOW_COMPOSITOR'] = 'marshmallow'
        self.assertTrue(guard.enabled(self.env))
        for name in ('MARSHMALLOW_STANDALONE', 'MARSHMALLOW_SLEEP_GUARD', 'MARSHMALLOW_SESSION_CONTROL',
                     'WAYLAND_DISPLAY'):
            with self.subTest(name=name):
                self.assertFalse(guard.enabled({**self.env, name: ''}))
        with patch.dict(os.environ, self.env, clear=True), \
             patch.object(guard, 'shell_ipc', side_effect=AssertionError('unmanaged lock')):
            self.assertFalse(guard.before_sleep(self.context))

    def test_marshmallow_bridge_can_select_only_the_supported_external_locker(self):
        self.env['MARSHMALLOW_COMPOSITOR'] = 'marshmallow'
        for choice in ('', 'swaylock', 'kwin', 'other'):
            with self.subTest(choice=choice), \
                 patch.dict(os.environ, {**self.env, 'MARSHMALLOW_LOCKER': choice}, clear=True), \
                 patch.object(guard.shutil, 'which', side_effect={'swaylock': '/fixture/swaylock'}.get):
                expected = ('swaylock', '/fixture/swaylock') if choice in ('', 'swaylock') else None
                self.assertEqual(guard.bridge.standalone_locker(), expected)

    def test_command_uses_fixed_config_and_quoted_callback(self):
        argv = guard.watcher_command('/tmp/swayidle', '/tmp/python space', '/tmp/guard; test.py')
        self.assertEqual(argv[:5], ['/tmp/swayidle', '-C', '/dev/null', '-w', 'before-sleep'])
        self.assertEqual(shlex.split(argv[5]), ['/tmp/python space', '-B', '/tmp/guard; test.py', 'before-sleep'])

    def test_session_resolution_rejects_foreign_remote_and_inactive(self):
        for values, expected in (([self.context[0], self.context[1], True, False, self.context[0]], self.context),
                                 ([self.context[0], self.context[1], True, False, ':1.6'], None),
                                 ([self.context[0], self.context[1], False], None),
                                 ([self.context[0], self.context[1], True, True], None),
                                 (['org.freedesktop.login1'], None),
                                 ([self.context[0], '/wrong'], None)):
            with self.subTest(values=values), patch.object(guard, 'scalar', side_effect=values):
                self.assertEqual(guard.active_session(guard.deadline_clock() + 2), expected)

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
                      subprocess.TimeoutExpired('qs', 0.1), '', 'invalid-state'):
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

    def test_deadline_clock_includes_suspend_time(self):
        with patch.object(guard.time, 'clock_gettime', return_value=123.0) as clock:
            self.assertEqual(guard.deadline_clock(), 123.0)
            clock.assert_called_once_with(time.CLOCK_BOOTTIME)

    def test_expired_deadline_does_not_request_native_lock(self):
        with patch.object(guard, 'deadline_clock', return_value=2.0), \
             patch.object(guard, 'shell_ipc') as ipc:
            self.assertIs(guard.native_lock_before_deadline(1.0), False)
            ipc.assert_not_called()

    def test_late_logind_reply_is_not_accepted(self):
        reply = subprocess.CompletedProcess([], 0, '{"type":"b","data":[true]}', '')
        with patch.object(guard, 'deadline_clock', side_effect=[0.0, 2.0]), \
             patch.object(guard.subprocess, 'run', return_value=reply):
            with self.assertRaisesRegex(ValueError, 'deadline expired'):
                guard.scalar([], 'b', 1.0)

    def test_expired_after_session_probe_never_dispatches_locker(self):
        with patch.dict(os.environ, self.env, clear=True), \
             patch.object(guard.bridge, 'managed_session_request', return_value=True), \
             patch.object(guard, 'active_session', return_value=self.context), \
             patch.object(guard, 'deadline_clock', side_effect=[0.0, 4.0]), \
             patch.object(guard, 'native_lock_before_deadline') as native, \
             patch.object(guard, 'lock_before_deadline') as fallback:
            self.assertFalse(guard.before_sleep(self.context))
            native.assert_not_called()
            fallback.assert_not_called()

    def test_expired_after_ready_file_creation_never_spawns_locker(self):
        with patch.object(guard, 'deadline_clock', side_effect=[0.0, 2.0]), \
             patch.object(guard.subprocess, 'Popen') as spawn:
            self.assertFalse(guard.lock_before_deadline('/fixture/swaylock', 1.0))
            spawn.assert_not_called()

    def test_late_secure_reply_is_not_confirmation_within_budget(self):
        with patch.object(guard, 'shell_ipc', return_value='secure') as ipc, \
             patch.object(guard, 'deadline_clock', side_effect=[0.0, 2.0]):
            self.assertFalse(guard.native_lock_before_deadline(1.0))
            ipc.assert_called_once_with('lockForSleep', 1.0)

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

    def test_singleton_lock_survives_replaced_file(self):
        path = self.root / 'sleep-guard.lock'
        for rename in (False, True):
            with self.subTest(rename=rename):
                with guard.singleton(path):
                    if rename:
                        path.rename(self.root / 'retired.lock')
                    else:
                        path.unlink()
                    path.touch(mode=0o600)
                    with self.assertRaises(BlockingIOError):
                        with guard.singleton(path):
                            self.fail('replacement lock admitted a duplicate watcher')
                with guard.singleton(path):
                    pass  # Exclusion is released when the watcher exits.

    def test_singleton_rejects_non_private_directory(self):
        self.root.chmod(0o755)
        try:
            with self.assertRaises(ValueError):
                with guard.singleton(self.root / 'sleep-guard.lock'):
                    self.fail('non-private directory admitted')
            self.assertFalse((self.root / 'sleep-guard.lock').exists())
        finally:
            self.root.chmod(0o700)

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
            self.assertTrue(guard.lock_before_deadline('/fixture/swaylock', guard.deadline_clock() + 3))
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
             patch.object(guard, 'deadline_clock', side_effect=lambda: clock[0]):
            self.assertFalse(guard.lock_before_deadline('/fixture/swaylock', 1.0))
        child.terminate.assert_not_called()
        child.kill.assert_not_called()

    def test_initial_ipc_timeout_recovers_confirmation_without_second_request(self):
        error = subprocess.TimeoutExpired('qs', 0.1)
        with patch.object(guard, 'shell_ipc', side_effect=[error, 'pending', 'secure']) as ipc:
            self.assertIs(guard.native_lock_before_deadline(guard.deadline_clock() + 1), True)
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
                    self.assertIs(guard.native_lock_before_deadline(guard.deadline_clock() + 0.2), False)
                self.assertEqual(calls.count('lockForSleep'), 1)
                self.assertIn('lockState', calls)

    def test_initial_ipc_timeout_then_pending_never_falls_back(self):
        with patch.object(guard, 'shell_ipc', side_effect=[
                subprocess.TimeoutExpired('qs', 0.1), 'pending', 'unavailable']) as ipc:
            self.assertIs(guard.native_lock_before_deadline(guard.deadline_clock() + 1), False)
        self.assertEqual([call.args[0] for call in ipc.call_args_list],
                         ['lockForSleep', 'lockState', 'lockState'])

    def test_initial_ipc_timeout_explicit_unavailable_allows_fallback(self):
        with patch.object(guard, 'shell_ipc', side_effect=[
                subprocess.TimeoutExpired('qs', 0.1), 'unavailable']) as ipc:
            self.assertIsNone(guard.native_lock_before_deadline(guard.deadline_clock() + 1))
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
                        self.assertEqual(guard.lock_before_deadline(str(script), guard.deadline_clock() + (0.2 if mode == 'never' else 3)), mode == 'ready')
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


class MarshmallowEventTests(unittest.TestCase):
    """Run swayidle's two callbacks with only the external services replaced."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='mm-session-')
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        self.context = (':1.5', '/org/freedesktop/login1/session/_1')
        self.display = 'wayland-fixture'
        env = {'MARSHMALLOW_STANDALONE': '1', 'MARSHMALLOW_SLEEP_GUARD': '1',
               'MARSHMALLOW_COMPOSITOR': 'marshmallow', 'WAYLAND_DISPLAY': self.display,
               'MARSHMALLOW_SESSION_CONTROL': str(self.directory / 'control'),
               'MARSHMALLOW_GUARD_OWNER': self.context[0], 'MARSHMALLOW_GUARD_SESSION': self.context[1]}
        self.replace(patch.dict(os.environ, env, clear=True))
        self.replace(patch.object(guard.os, 'getuid', return_value=os.getuid() or 1000))
        self.replace(patch.object(guard, 'BUDGET', 0.4))
        self.replace(patch.object(guard.shutil, 'which', side_effect={'swaylock': '/fixture/swaylock'}.get))
        self.probe = self.replace(patch.object(guard.bridge, 'managed_session_request', return_value=True))
        self.session = self.replace(patch.object(guard, 'active_session', return_value=self.context))
        self.status = self.replace(patch.object(compositor_ipc, 'status', return_value=self.snapshot(False)))
        self.ipc = self.replace(patch.object(guard, 'shell_ipc', return_value='unavailable'))
        self.locker = self.replace(patch.object(guard, 'lock_before_deadline', return_value=True))

    def replace(self, replacement):
        self.addCleanup(replacement.stop)
        return replacement.start()

    def snapshot(self, locked):
        return {'ok': True, 'socket': self.display, 'locked': locked}

    def methods(self):
        return [call.args[0] for call in self.ipc.call_args_list]

    def test_watcher_quotes_a_separate_resume_callback(self):
        argv = guard.watcher_command('/bin/swayidle', '/tmp/python space', '/tmp/guard; test.py')
        self.assertEqual(argv[4::2], ['before-sleep', 'after-resume'])
        for event, callback in zip(argv[4::2], argv[5::2]):
            self.assertEqual(shlex.split(callback), ['/tmp/python space', '-B', '/tmp/guard; test.py', event])

    @contextmanager
    def menu_suspend_in_progress(self):
        # The menu and Rust helper hold only this file through Suspend.
        fd = os.open(self.directory / 'suspend.lock',
                     os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            yield
        finally:
            os.close(fd)

    def test_held_menu_suspend_lock_is_observed_without_launching_another_locker(self):
        with self.menu_suspend_in_progress():
            self.assertEqual(guard.main(['before-sleep']), 1)
        self.assertEqual(self.methods(), ['lockState'])
        self.locker.assert_not_called()

    def test_running_watcher_allows_callbacks_but_not_a_competing_locker(self):
        child = Mock()
        child.poll.return_value = None
        paths = {'swayidle': '/fixture/swayidle', 'swaylock': '/fixture/swaylock'}

        def dispatch_callbacks(process, _parent, stopping):
            self.assertIs(process, child)
            self.assertFalse(stopping())
            argv, = launch.call_args.args
            callback_env = launch.call_args.kwargs['env']
            self.assertEqual(argv[:4], [paths['swayidle'], '-C', '/dev/null', '-w'])
            self.assertEqual(argv[4::2], ['before-sleep', 'after-resume'])

            def callbacks(*, menu_active):
                for event, command in zip(argv[4::2], argv[5::2]):
                    with self.subTest(event=event, menu_active=menu_active):
                        prefix = [sys.executable, '-B', str(Path(guard.__file__).resolve())]
                        self.assertEqual(shlex.split(command), [*prefix, event])
                        self.ipc.reset_mock()
                        self.locker.reset_mock()
                        result = guard.main(shlex.split(command)[len(prefix):])
                        expected = (1, ['lockState'], 0) if menu_active else (0, ['lockForSleep'], 1)
                        self.assertEqual((result, self.methods(), self.locker.call_count), expected)

            # Use the watch entry point's environment and real fcntl locks,
            # but run each callback with the mocked external lock providers.
            with patch.dict(os.environ, callback_env, clear=True):
                self.assertEqual((os.environ['MARSHMALLOW_GUARD_OWNER'],
                                  os.environ['MARSHMALLOW_GUARD_SESSION']), self.context)
                callbacks(menu_active=False)
                with self.menu_suspend_in_progress():
                    callbacks(menu_active=True)
            return True

        with patch.object(guard.shutil, 'which', side_effect=paths.get), \
             patch.object(guard.os, 'getppid', return_value=123), \
             patch.object(guard.subprocess, 'Popen', return_value=child) as launch, \
             patch.object(guard.subprocess, 'run', side_effect=AssertionError('only fixture IPC')), \
             patch.object(guard, 'wait_watcher', side_effect=dispatch_callbacks):
            self.assertEqual(guard.main(['watch']), 0)
        launch.assert_called_once()
        child.terminate.assert_called_once_with()
        child.kill.assert_not_called()

    def test_existing_pending_lock_is_observed_until_secure_without_a_new_request(self):
        self.status.return_value = self.snapshot(True)
        self.ipc.side_effect = ['pending', 'secure', 'secure']
        self.assertEqual(guard.main(['before-sleep']), 0)
        self.assertEqual(set(self.methods()), {'lockState'})
        self.locker.assert_not_called()

    def test_locked_hint_includes_pending_and_does_not_confirm_or_race_an_external_locker(self):
        self.status.return_value = self.snapshot(True)
        for event in ('before-sleep', 'after-resume'):
            with self.subTest(event=event):
                self.assertEqual(guard.main([event]), 1)
        self.assertNotIn('lockForSleep', self.methods())
        self.locker.assert_not_called()

    def test_resume_checks_a_live_lock_and_only_retries_an_unprotected_session(self):
        self.status.return_value = self.snapshot(True)
        self.ipc.return_value = 'secure'
        self.assertEqual(guard.main(['after-resume']), 0)
        self.assertEqual(set(self.methods()), {'lockState'})
        self.ipc.reset_mock()
        self.status.side_effect = [self.snapshot(False), self.snapshot(True)]
        self.ipc.side_effect = ['pending', 'secure', 'secure']
        self.assertEqual(guard.main(['after-resume']), 0)
        self.assertEqual(self.methods().count('lockForSleep'), 1)
        self.locker.assert_not_called()

    def test_secure_shell_requires_a_final_lock_on_the_same_display(self):
        for event in ('before-sleep', 'after-resume'):
            for final in (self.snapshot(False), {**self.snapshot(True), 'socket': 'other'},
                          self.snapshot(1), {'ok': False}):
                with self.subTest(event=event, final=final):
                    self.status.side_effect = [self.snapshot(True), final]
                    self.ipc.side_effect = ['secure', 'secure']
                    self.assertEqual(guard.main([event]), 1)
        self.assertNotIn('lockForSleep', self.methods())
        self.locker.assert_not_called()

    def test_resume_never_dispatches_on_unknown_foreign_or_malformed_status(self):
        for snapshot in ({'ok': False}, self.snapshot(0), {**self.snapshot(False), 'socket': 'other'},
                         {**self.snapshot(False), 'ok': 1}):
            with self.subTest(snapshot=snapshot):
                self.status.return_value = snapshot
                self.assertEqual(guard.main(['after-resume']), 1)
        self.assertNotIn('lockForSleep', self.methods())
        self.locker.assert_not_called()

    def test_session_or_supervisor_loss_during_preparation_invalidates_confirmation(self):
        self.ipc.return_value = 'secure'
        self.status.return_value = self.snapshot(True)
        for service, first in ((self.session, self.context), (self.probe, True)):
            with self.subTest(service=service):
                service.side_effect = [first, None]
                self.assertEqual(guard.main(['before-sleep']), 1)
                service.side_effect = None
        self.locker.assert_not_called()

    def test_lost_native_lock_before_return_is_unconfirmed(self):
        self.ipc.side_effect = ['secure', 'unlocked']
        self.assertEqual(guard.main(['before-sleep']), 1)
        self.locker.assert_not_called()

    def test_a_lock_appearing_during_shell_fallback_is_not_replaced(self):
        self.status.side_effect = [self.snapshot(False), self.snapshot(True)]
        self.assertEqual(guard.main(['before-sleep']), 1)
        self.locker.assert_not_called()


class SuspendDeadlineTests(unittest.TestCase):
    def setUp(self):
        self.boot = 100.0
        boot = patch.object(guard.time, 'clock_gettime', side_effect=lambda _: self.boot)
        monotonic = patch.object(guard.time, 'monotonic', return_value=100.0)
        boot.start()
        monotonic.start()
        self.addCleanup(boot.stop)
        self.addCleanup(monotonic.stop)

    def test_expired_query_does_not_spawn_a_subprocess(self):
        self.boot = 110.0
        with patch.object(guard.subprocess, 'run') as run:
            self.assertEqual(guard.shell_ipc('lockForSleep', 103.0), '')
            with self.assertRaisesRegex(ValueError, 'deadline expired'):
                guard.scalar([], 's', 103.0)
            run.assert_not_called()

    def test_suspend_while_pending_stops_before_next_observation(self):
        def suspend(_):
            self.boot = 110.0

        with patch.object(guard, 'shell_ipc', side_effect=['pending', 'secure']) as ipc, \
             patch.object(guard.time, 'sleep', side_effect=suspend):
            self.assertIs(guard.native_lock_before_deadline(103.0), False)
            ipc.assert_called_once_with('lockForSleep', 103.0)

    def test_late_native_failure_closes_fallback(self):
        for reply in ('unavailable', '', OSError('IPC unavailable'),
                      subprocess.TimeoutExpired('qs', 1.0)):
            def ipc(method, deadline):
                self.boot = 110.0
                if isinstance(reply, Exception):
                    raise reply
                return reply

            self.boot = 100.0
            with self.subTest(reply=reply), patch.object(guard, 'shell_ipc', side_effect=ipc) as call:
                self.assertIs(guard.native_lock_before_deadline(103.0), False)
                call.assert_called_once_with('lockForSleep', 103.0)

    def test_fallback_dispatch_stops_if_budget_expires_around_executable_lookup(self):
        context = (':1.5', '/org/freedesktop/login1/session/_1')
        for expired_before_lookup in (False, True):
            def native(_):
                if expired_before_lookup:
                    self.boot = 110.0
                return None

            def lookup(_):
                self.boot = 110.0
                return '/fixture/swaylock'

            self.boot = 100.0
            with self.subTest(expired_before_lookup=expired_before_lookup), \
                 patch.object(guard, 'enabled', return_value=True), \
                 patch.object(guard.bridge, 'managed_session_request', return_value=True), \
                 patch.object(guard, 'active_session', return_value=context), \
                 patch.object(guard, 'native_lock_before_deadline', side_effect=native), \
                 patch.object(guard.shutil, 'which', side_effect=lookup) as which, \
                 patch.object(guard, 'lock_before_deadline', return_value=True) as fallback:
                self.assertIs(guard.before_sleep(context), False)
                if expired_before_lookup:
                    which.assert_not_called()
                else:
                    which.assert_called_once_with('swaylock')
                fallback.assert_not_called()


if __name__ == '__main__':
    unittest.main()
