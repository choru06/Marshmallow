"""Bound the real GNU timeout used by standalone --probe, even on ignored TERM."""
import os
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import unittest


LAUNCHER = Path(__file__).resolve().parents[1] / 'companion-shell/standalone/start.sh'


@unittest.skipUnless(sys.platform.startswith('linux'), 'Linux standalone launcher')
class ProbeDeadlineTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.runtime = self.root / 'runtime'
        self.runtime.mkdir(mode=0o700)
        sock = socket.socket(socket.AF_UNIX)
        self.addCleanup(sock.close)
        sock.bind(str(self.runtime / 'wayland-0'))
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        # Compress only the wall-clock durations for CI. Execute real GNU
        # timeout, preserving all other arguments and signal behavior.
        self.script('timeout', f'import os, sys\n'
                    f'timeout = {shutil.which("timeout")!r}\n'
                    'args = [{"20s": "1s", "--kill-after=2s": "--kill-after=0.5s"}.get(arg, arg)\n'
                    '        for arg in sys.argv[1:]]\n'
                    'os.execv(timeout, [timeout, *args])\n')
        (self.bin / 'dirname').symlink_to(shutil.which('dirname'))
        self.env = {**os.environ, 'PATH': str(self.bin),
                    'XDG_RUNTIME_DIR': str(self.runtime), 'WAYLAND_DISPLAY': 'wayland-0',
                    'MARSHMALLOW_COMPOSITOR': 'labwc',
                    'MARSHMALLOW_DAEMON': str(self.bin / 'daemon')}

    def script(self, name, code, interpreter=None):
        path = self.bin / name
        path.write_text(f'#!{interpreter or sys.executable}\n' + code, encoding='utf-8')
        path.chmod(0o755)

    def launch(self):
        # A separate session confines the fallback cleanup to this test's
        # own process group even when the old launcher never returns.
        with subprocess.Popen(['/bin/sh', str(LAUNCHER), '--probe'],
                              env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              text=True, start_new_session=True) as process:
            try:
                stdout, stderr = process.communicate(timeout=5)
                return process.returncode, stdout, stderr
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.communicate(timeout=5)
                self.fail('probe did not terminate after its deadline')

    def test_probe_deadline_enforced_if_daemon_ignores_term(self):
        self.script('daemon', "trap '' TERM\nprintf 'ready\\n'\nexec /bin/sleep 100\n", '/bin/sh')
        code, stdout, stderr = self.launch()
        self.assertEqual(stdout, 'ready\n')
        self.assertEqual(code, -signal.SIGKILL, stderr)

    def test_graceful_timeout_and_immediate_exit_status(self):
        self.script('daemon', 'exec /bin/sleep 100\n', '/bin/sh')
        code, _, stderr = self.launch()
        self.assertEqual(code, 124, stderr)
        self.script('daemon', 'exit 7\n', '/bin/sh')
        code, _, stderr = self.launch()
        self.assertEqual(code, 7, stderr)


if __name__ == '__main__':
    unittest.main()
