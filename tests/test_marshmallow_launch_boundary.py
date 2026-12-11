"""Exercise the native compositor launch boundaries without graphics hardware."""
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(sys.platform.startswith('linux'), 'Linux session contracts')
class NativeLaunchBoundaryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.runtime = self.root / 'runtime'
        self.runtime.mkdir(mode=0o700)
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        self.shell = self.root / 'shell'
        self.standalone = self.shell / 'standalone'
        self.standalone.mkdir(parents=True)
        for name in ('start.sh', 'session_supervisor.py'):
            shutil.copy2(ROOT / 'companion-shell/standalone' / name, self.standalone / name)
        for name in ('dirname', 'tr', 'timeout'):
            (self.bin / name).symlink_to(shutil.which(name))
        (self.bin / 'python3').symlink_to(sys.executable)
        for name in ('qs', 'busctl'):
            self.executable(name, 'exit 0\n')
        self.executable('marshmallow-daemon',
                        'printf "DAEMON:%s:%s:%s\\n" "$MARSHMALLOW_STANDALONE" "$MARSHMALLOW_COMPOSITOR" "$1"\n')
        # Observe the exact guard handoff; the existing LauncherGuardTests
        # independently exercise the real guard and its recovery state.
        (self.standalone / 'session_start_guard.py').write_text(
            'import os,sys\nprint("GUARD:"+os.environ["MARSHMALLOW_STANDALONE"]+":"+'
            'os.environ["MARSHMALLOW_COMPOSITOR"]+":"+sys.argv[1]+":"+sys.argv[2])\n')
        sock = socket.socket(socket.AF_UNIX)
        self.addCleanup(sock.close)
        self.display = self.runtime / 'wayland-0'
        sock.bind(str(self.display))
        self.env = {'PATH': str(self.bin), 'HOME': str(self.root),
                    'XDG_RUNTIME_DIR': str(self.runtime)}

    def executable(self, name, body):
        path = self.bin / name
        path.write_text('#!/bin/sh\n' + body)
        path.chmod(0o755)

    def launch(self, mode, **extra):
        return subprocess.run(['/bin/sh', str(self.standalone / 'start.sh'), mode],
                              env={**self.env, 'WAYLAND_DISPLAY': 'wayland-0', **extra},
                              capture_output=True, text=True, timeout=5)

    def test_native_backend_reaches_check_probe_run_and_retry(self):
        for mode in ('--check', '--probe', '--run', '--retry'):
            with self.subTest(mode=mode):
                result = self.launch(mode, MARSHMALLOW_COMPOSITOR='marshmallow')
                self.assertEqual(result.returncode, 0, result.stderr)
                if mode == '--probe':
                    self.assertIn('DAEMON:1:marshmallow:--probe', result.stdout)
                elif mode == '--check':
                    self.assertIn('compositor: marshmallow', result.stdout)
                    self.assertNotIn('GUARD:', result.stdout)
                else:
                    self.assertIn('GUARD:1:marshmallow:' + mode[2:] + ':' + str(self.display), result.stdout)

    def test_native_desktop_detection_matches_rust_backend(self):
        result = self.launch('--probe', XDG_CURRENT_DESKTOP='Marshmallow:KDE')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('DAEMON:1:marshmallow:--probe', result.stdout)

    def test_unknown_backend_and_missing_socket_still_fail_closed(self):
        for env in ({'MARSHMALLOW_COMPOSITOR': 'bogus'},
                    {'MARSHMALLOW_COMPOSITOR': 'marshmallow', 'WAYLAND_DISPLAY': 'missing'}):
            with self.subTest(env=env):
                result = self.launch('--probe', **env)
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn('DAEMON:', result.stdout)

    def supervise(self, command, **extra):
        return subprocess.run([sys.executable, '-B', str(self.standalone / 'session_supervisor.py'),
                               '--', command], env={**self.env, **extra},
                              capture_output=True, text=True, timeout=5)

    @unittest.skipIf(os.getuid() == 0, 'login supervisor rejects root; run as ordinary user')
    def test_native_supervisor_executes_and_reaps_owned_compositor(self):
        self.executable('marshmallow-compositor',
                        '[ -S "$MARSHMALLOW_SESSION_CONTROL" ] || exit 9\n'
                        'printf "OWNED:%s\\n" "$MARSHMALLOW_SESSION_CONTROL"\nexit 17\n')
        result = self.supervise('marshmallow-compositor')
        self.assertEqual(result.returncode, 17, result.stderr)
        self.assertTrue(result.stdout.startswith('OWNED:'), result.stdout)
        endpoint = Path(result.stdout.strip().removeprefix('OWNED:'))
        self.assertEqual(endpoint.parent.parent, self.runtime)
        self.assertFalse(endpoint.parent.exists(), 'supervisor must remove its private socket directory')

    @unittest.skipIf(os.getuid() == 0, 'login supervisor rejects root; run as ordinary user')
    def test_supervisor_rejects_unknown_command_and_existing_desktop(self):
        self.executable('unknown', 'echo UNEXPECTED\n')
        self.executable('marshmallow-compositor', 'echo UNEXPECTED\n')
        for command, env in (('unknown', {}), ('marshmallow-compositor', {'DISPLAY': ':0'}),
                             ('marshmallow-compositor', {'WAYLAND_SOCKET': '3'})):
            with self.subTest(command=command, env=env):
                result = self.supervise(command, **env)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertNotIn('UNEXPECTED', result.stdout)
                self.assertEqual(list(self.runtime.iterdir()), [self.display])


if __name__ == '__main__':
    unittest.main()
