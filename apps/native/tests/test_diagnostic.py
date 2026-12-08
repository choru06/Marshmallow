import os
from pathlib import Path
import sys
import time
import tempfile
import unittest
from unittest.mock import patch
from apps.native.diagnostic import check_app, isolated_environment, run_command, MAX_OUTPUT


class DiagnosticTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def run_python(self, code, timeout=3):
        return run_command([sys.executable, '-B', '-c', code],
                           cwd=self.root, env=os.environ.copy(), timeout=timeout)

    def test_success_failure_and_plain_output(self):
        result = self.run_python("print('한글 runtime check: ok')")
        self.assertEqual(result['status'], 'ok')
        self.assertEqual(result['returncode'], 0)
        self.assertIn('한글', result['output'])
        result = self.run_python("import sys; print('\\x1b[31mfailed'); sys.exit(7)")
        self.assertEqual((result['status'], result['returncode']), ('failed', 7))
        self.assertNotIn('\x1b', result['output'])

    def test_timeout_with_open_or_closed_pipe(self):
        for code in ("import time; time.sleep(10)",
                     "import os,time; os.close(1); os.close(2); time.sleep(10)"):
            with self.subTest(code=code):
                result = self.run_python(code, timeout=1)
                self.assertEqual(result['status'], 'timeout')
                self.assertLess(result['elapsed_ms'], 4000)
                self.assertNotEqual(result['returncode'], 0)

    def test_output_limit_and_launch_error(self):
        result = self.run_python("import os; os.write(1, b'x' * (1024*1024))")
        self.assertEqual(result['status'], 'output-limit')
        self.assertEqual(len(result['output']), MAX_OUTPUT)
        result = run_command([str(self.root/'missing')], cwd=self.root,
                             env=os.environ.copy(), timeout=1)
        self.assertEqual(result['status'], 'launch-error')
        self.assertIsNone(result['returncode'])
        for timeout in (0, 61, True):
            with self.assertRaises(ValueError):
                run_command([sys.executable], cwd=self.root, env={}, timeout=timeout)

    def test_isolation_and_permissions(self):
        env = isolated_environment(self.root, {
            'HOME': '/real-home', 'XDG_DATA_HOME': '/real-data', 'DISPLAY': ':0',
            'WAYLAND_DISPLAY': 'wayland-0', 'DBUS_SESSION_BUS_ADDRESS': 'unix:path=/real',
            'QML2_IMPORT_PATH': '/unexpected', 'QT_PLUGIN_PATH': '/unexpected',
            'PATH': '/usr/bin'})
        for key in ('HOME', 'XDG_DATA_HOME', 'XDG_CONFIG_HOME', 'XDG_CACHE_HOME',
                    'XDG_STATE_HOME', 'XDG_RUNTIME_DIR'):
            path = Path(env[key])
            self.assertEqual(path.parent, self.root)
            self.assertEqual(path.stat().st_mode & 0o777, 0o700)
        for key in ('DISPLAY', 'WAYLAND_DISPLAY', 'DBUS_SESSION_BUS_ADDRESS',
                    'QML2_IMPORT_PATH', 'QT_PLUGIN_PATH'):
            self.assertNotIn(key, env)
        self.assertEqual(env['QT_QPA_PLATFORM'], 'offscreen')
        self.assertEqual(env['QT_QUICK_BACKEND'], 'software')
        self.assertEqual(env['PATH'], '/usr/bin')

    def test_app_check_uses_isolated_home_and_requires_marker(self):
        captured = []
        def run(argv, *, cwd, env, timeout):
            captured.append(Path(env['HOME']))
            self.assertTrue(captured[-1].is_dir())
            self.assertEqual(argv[-2:], ['notes', '--check-runtime'])
            self.assertEqual(cwd, self.root)
            self.assertEqual(timeout, 4)
            return dict(status='ok', returncode=0, output='not ready', elapsed_ms=1)
        with patch('apps.native.diagnostic.run_command', side_effect=run):
            result = check_app(self.root, sys.executable, 'notes', 4)
            self.assertEqual(result['status'], 'missing-success-marker')
            check_app(self.root, sys.executable, 'notes', 4)
        self.assertEqual(len(set(captured)), 2)
        self.assertTrue(all(not path.exists() for path in captured))
        with patch('apps.native.diagnostic.run_command', return_value={
            'status':'ok', 'returncode':0, 'output':'runtime check: ok\n', 'elapsed_ms':1}):
            self.assertEqual(check_app(self.root, sys.executable, 'calculator')['status'], 'ok')

    def test_exited_leader_cannot_leave_background_group_running(self):
        marker = self.root / 'late-write'
        code = ("import os,time; from pathlib import Path\n"
                "read_fd,write_fd=os.pipe()\n"
                "if os.fork()==0:\n"
                " os.close(read_fd); os.close(1); os.close(2)\n"
                " os.write(write_fd,b'x'); os.close(write_fd); time.sleep(0.4)\n"
                " Path(" + repr(str(marker)) + ").touch(); os._exit(0)\n"
                "os.close(write_fd); os.read(read_fd,1); os.close(read_fd); os._exit(0)\n")
        result = self.run_python(code)
        self.assertEqual(result['status'], 'ok')
        time.sleep(0.8)
        self.assertFalse(marker.exists(), 'diagnostic child survived leader exit')

    def test_user_plugin_and_session_overrides_are_removed(self):
        overrides = {'QT_IM_MODULE':'custom', 'QT_QUICK_CONTROLS_CONF':'/real/qt.conf',
                     'QSG_RHI_BACKEND':'vulkan', 'QML_IMPORT_TRACE':'1',
                     'PULSE_SERVER':'unix:/real/pulse', 'PIPEWIRE_REMOTE':'custom',
                     'SESSION_MANAGER':'real', 'XDG_CONFIG_DIRS':'/real/config'}
        env = isolated_environment(self.root, overrides)
        self.assertFalse(set(overrides) & set(env))

    def test_isolation_failure_is_an_app_result(self):
        with patch('apps.native.diagnostic.isolated_environment', side_effect=OSError('disk full')):
            result = check_app(self.root, sys.executable, 'tasks')
        self.assertEqual((result['app'], result['status'], result['returncode']),
                         ('tasks', 'isolation-error', None))
        self.assertIn('disk full', result['output'])

    def test_elapsed_deadline_counts_suspend(self):
        with patch('apps.native.diagnostic._clock', side_effect=[10, 12, 12]):
            result = self.run_python('import time; time.sleep(10)', timeout=1)
        self.assertEqual(result['status'], 'timeout')
        self.assertEqual(result['elapsed_ms'], 2000)
