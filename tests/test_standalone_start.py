"""Exercise the standalone launcher without Plasma or a graphical session."""
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest


LAUNCHER = Path(__file__).resolve().parents[1] / 'companion-shell/standalone/start.sh'


class StandaloneLauncherTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.shell = self.root / 'companion-shell'
        self.launcher = self.shell / 'standalone/start.sh'
        self.launcher.parent.mkdir(parents=True)
        shutil.copy2(LAUNCHER, self.launcher)
        shutil.copy2(LAUNCHER.with_name('session_start_guard.py'), self.launcher.with_name('session_start_guard.py'))
        self.path = self.root / 'path'
        self.path.mkdir()
        for tool in ('dirname', 'tr', 'timeout', 'sh'):
            (self.path / tool).symlink_to(shutil.which(tool))
        self.runtime = self.root / 'runtime'
        self.runtime.mkdir(mode=0o700)
        sock = socket.socket(socket.AF_UNIX)
        self.addCleanup(sock.close)
        sock.bind(str(self.runtime / 'wayland-0'))
        self.env = {'PATH': str(self.path), 'XDG_RUNTIME_DIR': str(self.runtime),
                    'WAYLAND_DISPLAY': 'wayland-0', 'MARSHMALLOW_COMPOSITOR': 'labwc'}

    def executable(self, path, content):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('#!/bin/sh\n' + content, encoding='utf-8')
        path.chmod(0o755)
        return path

    def daemon(self, path, source, status=0):
        return self.executable(path, "printf '{\"source\":\"" + source +
                               "\",\"backend\":\"%s\",\"standalone\":\"%s\",\"arg\":\"%s\"}\\n' "
                               '"$MARSHMALLOW_COMPOSITOR" "$MARSHMALLOW_STANDALONE" "$1"\n'
                               f'exit {status}\n')

    def launch(self, mode, **env):
        return subprocess.run(['/bin/sh', str(self.launcher), mode],
                              env={**self.env, **env}, capture_output=True,
                              text=True, timeout=5)

    def shell_tools(self):
        (self.path / 'python3').symlink_to(sys.executable)
        for tool in ('qs', 'busctl'):
            self.executable(self.path / tool, 'exit 0\n')

    def test_probe_bundled_daemon_without_shell_tools_and_clean_json(self):
        self.daemon(self.shell / 'bin/marshmallow-daemon', 'bundle')
        for backend in ('labwc', 'ext-toplevel', 'kwin'):
            with self.subTest(backend=backend):
                result = self.launch('--probe', MARSHMALLOW_COMPOSITOR=backend)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads(result.stdout), {'source': 'bundle',
                                 'backend': backend, 'standalone': '1', 'arg': '--probe'})

    def test_daemon_resolution_priority(self):
        bundle = self.daemon(self.shell / 'bin/marshmallow-daemon', 'bundle')
        build = self.daemon(self.root / 'build/standalone-rust/release/marshmallow-daemon', 'build')
        self.daemon(self.path / 'marshmallow-daemon', 'path')
        override = self.daemon(self.root / 'custom-daemon', 'override')
        for expected, env in [('override', {'MARSHMALLOW_DAEMON': str(override)}),
                              ('bundle', {}), ('build', {}), ('path', {})]:
            with self.subTest(expected=expected):
                result = self.launch('--probe', **env)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads(result.stdout)['source'], expected)
                if expected == 'bundle':
                    bundle.unlink()
                elif expected == 'build':
                    build.unlink()

    def test_run_exports_bundled_daemon_to_shared_launcher(self):
        self.shell_tools()
        bundle = self.daemon(self.shell / 'bin/marshmallow-daemon', 'bundle')
        self.executable(self.shell / 'start.sh',
                        'printf "RUN:%s:%s:%s:%s\\n" "$1" "$MARSHMALLOW_STANDALONE" '
                        '"$MARSHMALLOW_COMPOSITOR" "$MARSHMALLOW_DAEMON"\n')
        result = self.launch('--run')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f'RUN:--run:1:labwc:{bundle}', result.stdout)
        self.assertNotIn('spectacle', result.stdout)

    def test_check_still_requires_shell_tools(self):
        self.daemon(self.shell / 'bin/marshmallow-daemon', 'bundle')
        result = self.launch('--check')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('qs', result.stderr)
        self.shell_tools()
        result = self.launch('--check')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('grim', result.stdout)
        self.assertNotIn('spectacle', result.stdout)

    def test_generated_marshmallow_shell_reaches_shared_launcher(self):
        self.shell_tools()
        bundle = self.daemon(self.shell / 'bin/marshmallow-daemon', 'bundle')
        self.executable(self.shell / 'start.sh',
                        'echo "$1 $MARSHMALLOW_STANDALONE $MARSHMALLOW_COMPOSITOR $MARSHMALLOW_DAEMON"\n')
        for name in ('session_profile.py', 'gesture.sh', 'session_supervisor.py'):
            shutil.copy2(LAUNCHER.with_name(name), self.launcher.with_name(name))
        profile = self.root / 'profile'
        subprocess.run([sys.executable, '-B', self.launcher.with_name('session_profile.py'),
                        'marshmallow', '--output', profile], capture_output=True, check=True)
        command = json.loads((profile / 'profile.json').read_text())['command']
        shell = command[command.index('--spawn') + 1]
        result = subprocess.run([shell], env={**self.env, 'MARSHMALLOW_COMPOSITOR': 'marshmallow'},
                                capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f'--run 1 marshmallow {bundle}', result.stdout.splitlines())

    def test_probe_detects_marshmallow_desktop(self):
        self.daemon(self.shell / 'bin/marshmallow-daemon', 'bundle')
        result = self.launch('--probe', MARSHMALLOW_COMPOSITOR='', XDG_CURRENT_DESKTOP='Marshmallow')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)['backend'], 'marshmallow')

    def test_probe_preserves_failure_status_and_rejects_invalid_socket(self):
        self.daemon(self.shell / 'bin/marshmallow-daemon', 'bundle', status=7)
        result = self.launch('--probe')
        self.assertEqual(result.returncode, 7, result.stderr)
        self.assertEqual(json.loads(result.stdout)['arg'], '--probe')
        result = self.launch('--probe', WAYLAND_DISPLAY='missing')
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, '')


if __name__ == '__main__':
    unittest.main()
