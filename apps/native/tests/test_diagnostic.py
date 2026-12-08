from contextlib import contextmanager, redirect_stdout
import errno
import io
import json
import os
import subprocess
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from apps.native.diagnostic import (SUPPORTED_APPS, check_app, isolated_environment,
                                    run_command, MAX_OUTPUT)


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
        result = self.run_python(f"import os; os.write(1, b'x' * {MAX_OUTPUT})")
        self.assertEqual((result['status'], len(result['output'])), ('ok', MAX_OUTPUT))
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
        self.assertEqual(Path(env['PATH']).parent, self.root)

    def test_app_check_uses_isolated_home_and_requires_marker(self):
        captured = []
        def run(argv, *, cwd, env, timeout):
            captured.append(Path(env['HOME']))
            self.assertTrue(captured[-1].is_dir())
            self.assertEqual(argv[-1], 'notes')
            self.assertEqual(argv[1:5], ['-E', '-s', '-B', '-c'])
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
        for key, value in overrides.items():
            self.assertNotEqual(env.get(key), value)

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

    def test_successful_leader_with_inherited_output_pipe(self):
        result = self.run_python(
            "import os, time\n"
            "if os.fork() == 0:\n"
            " time.sleep(10)\n"
            " os._exit(0)\n"
            "print('runtime check: ok', flush=True)\n", timeout=2)
        self.assertEqual((result['status'], result['returncode']), ('ok', 0))
        self.assertEqual(result['output'], 'runtime check: ok\n')
        self.assertLess(result['elapsed_ms'], 1600)

    def test_timeout_kills_the_entire_group(self):
        marker = self.root / 'timeout-child'
        code = (
            "import os, time\n"
            "from pathlib import Path\n"
            "if os.fork() == 0:\n"
            " print('descendant ready', flush=True)\n"
            " time.sleep(1.6)\n"
            f" Path({str(marker)!r}).touch()\n"
            " os._exit(0)\n"
            "time.sleep(10)\n")
        result = self.run_python(code, timeout=1)
        self.assertEqual((result['status'], result['returncode']), ('timeout', -9))
        self.assertIn('descendant ready', result['output'])
        self.assertLess(result['elapsed_ms'], 1500)
        time.sleep(0.7)
        self.assertFalse(marker.exists(), 'descendant survived timeout')

    def test_deadline_rechecked_after_selector_wait(self):
        with patch('apps.native.diagnostic._clock', side_effect=[10, 10, 12, 12]), \
                patch('apps.native.diagnostic.selectors.DefaultSelector') as selector:
            result = self.run_python('import time; time.sleep(10)', timeout=1)
        self.assertEqual((result['status'], result['elapsed_ms']), ('timeout', 2000))
        selector.return_value.__enter__.return_value.select.assert_called_once()
        delay, = selector.return_value.__enter__.return_value.select.call_args.args
        self.assertLessEqual(delay, 0.25)

    def test_monotonic_clock_fallback(self):
        from apps.native.diagnostic import _clock
        with patch.object(time, 'CLOCK_BOOTTIME', None), patch.object(time, 'monotonic', return_value=3.5):
            self.assertEqual(_clock(), 3.5)
        with patch.object(time, 'clock_gettime', side_effect=OSError(errno.EINVAL, 'unsupported')), \
                patch.object(time, 'monotonic', return_value=4.5):
            self.assertEqual(_clock(), 4.5)

    def test_external_environment_inputs_are_excluded(self):
        overrides = {'PATH': '/external/bin', 'LD_PRELOAD': '/external/lib.so',
                     'PYTHONPATH': '/external/modules', 'TMPDIR': '/external/tmp',
                     'http_proxy': 'http://outside.invalid', 'XDG_DATA_DIRS': '/external/data'}
        env = isolated_environment(self.root, overrides)
        self.assertNotIn('LD_PRELOAD', env)
        self.assertNotIn('PYTHONPATH', env)
        self.assertNotIn('http_proxy', env)
        for name in ('PATH', 'TMPDIR', 'XDG_DATA_DIRS'):
            self.assertEqual(Path(env[name]).parent, self.root)

    def test_list_and_invalid_selection_never_import_product(self):
        wrapper = """
import sys
from importlib.abc import MetaPathFinder
class RejectProductImports(MetaPathFinder):
    def find_spec(self, name, *args):
        if name not in ('apps', 'apps.native', 'apps.native.diagnostic') and (
                name.startswith(('PySide6', 'apps.native.', 'apps.compat', 'PIL', 'mutagen'))):
            raise AssertionError(name)
sys.meta_path.insert(0, RejectProductImports())
from apps.native import diagnostic
def fake_probe(argv, **options):
    assert argv[-1] == 'files', argv
    return dict(status='ok', returncode=0, output='runtime check: ok', elapsed_ms=1)
diagnostic.run_command = fake_probe
raise SystemExit(diagnostic.main(sys.argv[1:]))
"""
        def cli(*args):
            return subprocess.run([sys.executable, '-B', '-c', wrapper, *args],
                                  capture_output=True, text=True, timeout=5)
        report = cli('--list', '--json')
        self.assertEqual(report.returncode, 0, report.stderr)
        apps = ('calculator', 'notes', 'processes', 'files', 'compat', 'calendar',
                'tasks', 'video', 'music', 'reader', 'archive', 'reference', 'clipboard', 'disk', 'photos', 'pdf', 'fonts')
        self.assertEqual(tuple(json.loads(report.stdout)['apps']), apps)
        self.assertEqual(SUPPORTED_APPS, apps)
        self.assertEqual(cli().returncode, 2)
        selected = cli('files', '--json')
        self.assertEqual(selected.returncode, 0, selected.stderr)
        row, = json.loads(selected.stdout)['results']
        self.assertEqual((row['app'], row['status']), ('files', 'ok'))
        for missing in ('gallery', '/tmp/external'):
            with self.subTest(missing=missing):
                rejected = cli(missing, '--json')
                self.assertEqual(rejected.returncode, 2, rejected.stderr)
                self.assertIn('invalid choice', rejected.stderr)
        rejected = cli('files', '/tmp/external')
        self.assertEqual(rejected.returncode, 2, rejected.stderr)

    def test_report_continues_after_isolation_error(self):
        from apps.native.diagnostic import main
        streams = io.StringIO()
        calls = []
        def run(argv, **options):
            calls.append(argv[-1])
            return dict(status='ok', returncode=0, output='runtime check: ok\n', elapsed_ms=1)
        first = True
        def isolate(directory):
            nonlocal first
            if first:
                first = False
                raise OSError('disk full')
            return isolated_environment(directory)
        with patch('apps.native.diagnostic.isolated_environment', side_effect=isolate), \
                patch('apps.native.diagnostic.run_command', side_effect=run), \
                redirect_stdout(streams):
            self.assertEqual(main(['all', '--json']), 1)
        rows = json.loads(streams.getvalue())['results']
        self.assertEqual([row['app'] for row in rows], list(SUPPORTED_APPS))
        self.assertEqual(rows[0]['status'], 'isolation-error')
        self.assertTrue(all(row['status'] == 'ok' for row in rows[1:]))
        self.assertEqual(calls, list(SUPPORTED_APPS[1:]))

    def test_creation_and_cleanup_failures_are_isolated(self):
        temporary_directory = tempfile.TemporaryDirectory

        def failed_creation(**kwargs):
            raise OSError('cannot create storage')

        @contextmanager
        def failed_cleanup(**kwargs):
            with temporary_directory(**kwargs) as directory:
                yield directory
            raise OSError('cannot clean storage')

        for factory in (failed_creation, failed_cleanup):
            with self.subTest(factory=factory.__name__), patch(
                    'apps.native.diagnostic.tempfile.TemporaryDirectory', side_effect=factory), patch(
                    'apps.native.diagnostic.run_command',
                    return_value=dict(status='ok', returncode=0, output='runtime check: ok', elapsed_ms=1)):
                result = check_app(self.root, sys.executable, 'files')
                self.assertEqual(result['status'], 'isolation-error')
                self.assertIn('storage', result['output'])
