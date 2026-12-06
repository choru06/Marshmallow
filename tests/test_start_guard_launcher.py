"""Standalone launcher and recovery guard with a disposable Unix socket."""
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class LauncherGuardTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.shell = self.root / 'companion-shell'
        self.launcher = self.shell / 'standalone/start.sh'
        self.launcher.parent.mkdir(parents=True)
        for name in ('start.sh', 'session_start_guard.py'):
            shutil.copy2(ROOT / 'companion-shell/standalone' / name, self.launcher.parent / name)
        self.runtime = self.root / 'runtime'
        self.runtime.mkdir(mode=0o700)
        sock = socket.socket(socket.AF_UNIX)
        self.addCleanup(sock.close)
        sock.bind(str(self.runtime / 'wayland-0'))
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        for name in ('sh', 'dirname', 'tr', 'timeout'):
            (self.bin / name).symlink_to(shutil.which(name))
        (self.bin / 'python3').symlink_to(sys.executable)
        for name in ('qs', 'busctl', 'marshmallow-daemon'):
            self.executable(self.bin / name, 'exit 0\n')
        self.executable(self.shell / 'start.sh', 'printf "STARTED\\n"; exit 7\n')
        (self.shell / 'doctor.py').write_text('import os; print("DIAG:"+os.environ["MARSHMALLOW_STANDALONE"])\n')
        self.env = {'PATH': str(self.bin), 'XDG_RUNTIME_DIR': str(self.runtime),
                    'WAYLAND_DISPLAY': 'wayland-0', 'MARSHMALLOW_COMPOSITOR': 'labwc'}

    def executable(self, path, text):
        path.write_text('#!/bin/sh\n'+text)
        path.chmod(0o755)

    def launch(self, mode, **env):
        return subprocess.run(['/bin/sh', str(self.launcher), mode], env={**self.env, **env},
                              capture_output=True, text=True, timeout=5)

    def test_repeated_failure_and_recovery(self):
        self.assertEqual(json.loads(self.launch('--recovery-status').stdout)['earlyFailures'], 0)
        for _ in range(3):
            result = self.launch('--run')
            self.assertEqual(result.returncode, 7, result.stderr)
            self.assertIn('STARTED', result.stdout)
        self.assertEqual(json.loads(self.launch('--recovery-status').stdout)['state'], 'blocked')
        result = self.launch('--run')
        self.assertEqual(result.returncode, 76)
        self.assertNotIn('STARTED', result.stdout)
        self.executable(self.shell/'start.sh', 'printf "RECOVERED\\n"; exit 0\n')
        result = self.launch('--retry')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('RECOVERED', result.stdout)
        self.assertEqual(json.loads(self.launch('--recovery-status').stdout)['state'], 'ready')

    def test_recovery_ui_does_not_require_shell_or_daemon(self):
        for name in ('qs', 'busctl', 'marshmallow-daemon'):
            (self.bin / name).unlink()
        (self.launcher.parent / 'recovery_ui.py').write_text(
            'import os,sys; print(os.environ["MARSHMALLOW_STANDALONE"],sys.argv[1])')
        result = self.launch('--recovery-ui')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), '1 ' + str(self.runtime / 'wayland-0'))
        self.assertNotEqual(self.launch('--recovery-ui', WAYLAND_DISPLAY='').returncode, 0)
        self.assertEqual(list(self.runtime.iterdir()), [self.runtime/'wayland-0'])

    def test_diagnostics_without_graphical_session(self):
        for name in ('qs', 'busctl', 'marshmallow-daemon'):
            (self.bin / name).unlink()
        result = self.launch('--safe-mode', WAYLAND_DISPLAY='', XDG_RUNTIME_DIR='')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('DIAG:1', result.stdout)
        self.assertEqual(list(self.runtime.iterdir()), [self.runtime/'wayland-0'])
        result = self.launch('--recovery-status')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)['state'], 'ready')
        self.assertEqual(list(self.runtime.iterdir()), [self.runtime/'wayland-0'])


if __name__ == '__main__':
    unittest.main()
