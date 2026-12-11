"""Verify that compositor session launch and msg IPC use one executable selection."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SESSION = ROOT / 'companion-shell/standalone/marshmallow-session.sh'
IPC = ROOT / 'companion-shell/standalone/compositor_ipc.py'


@unittest.skipUnless(sys.platform.startswith('linux'), 'Linux compositor launcher')
class CompositorBinaryIdentityTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        self.other = self.root / 'different working directory'
        self.other.mkdir()
        self.shell = self.root / 'shell'
        self.shell.mkdir()
        (self.shell / 'start.sh').write_text('#!/bin/sh\nexit 0\n')
        self.env = {**os.environ, 'HOME': str(self.root),
                    'PATH': str(self.bin) + os.pathsep + os.environ['PATH'],
                    'MARSHMALLOW_SHELL_DIR': str(self.shell),
                    'MARSHMALLOW_COMPOSITOR': 'marshmallow',
                    'TEST_PYTHON': sys.executable, 'TEST_IPC': str(IPC),
                    'TEST_OTHER': str(self.other)}
        self.env.pop('MARSHMALLOW_COMPOSITOR_BIN', None)
        self.executable(self.bin / 'marshmallow-compositor', 'stale')
        self.custom = self.root / 'custom build' / 'compositor'
        self.executable(self.custom, 'selected')

    def executable(self, path, label):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('#!/bin/sh\nif [ "$1" = msg ]; then\n'
                        f'    printf \'{{"ok":true,"source":"{label}"}}\\n\'\n'
                        '    exit 0\nfi\n'
                        'cd "$TEST_OTHER" || exit 9\n'
                        'exec "$TEST_PYTHON" "$TEST_IPC" status\n')
        path.chmod(0o755)

    def ipc(self, **env):
        return subprocess.run([sys.executable, '-B', str(IPC), 'status'],
                              cwd=self.root, env={**self.env, **env},
                              capture_output=True, text=True, timeout=5)

    def launch(self, override, **env):
        return subprocess.run(['/bin/sh', str(SESSION), '--nested', '--no-xwayland'],
                              cwd=self.root,
                              env={**self.env, 'MARSHMALLOW_COMPOSITOR_BIN': override, **env},
                              capture_output=True, text=True, timeout=5)

    def test_explicit_selection_wins_over_path(self):
        result = self.ipc(MARSHMALLOW_COMPOSITOR_BIN=str(self.custom))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)['source'], 'selected')

    def test_invalid_selection_fails_closed(self):
        not_executable = self.root / 'not-executable'
        not_executable.touch(mode=0o600)
        for invalid in (self.root / 'missing', self.custom.parent, not_executable):
            with self.subTest(invalid=invalid):
                result = self.ipc(MARSHMALLOW_COMPOSITOR_BIN=str(invalid))
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertFalse(json.loads(result.stdout)['ok'])

    def test_relative_custom_binary_survives_working_directory_change(self):
        result = self.launch('./custom build/compositor')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)['source'], 'selected')

    def test_path_selected_binary_survives_working_directory_change(self):
        relative_bin = self.root / 'relative-bin'
        self.executable(relative_bin / 'custom-compositor', 'selected')
        result = self.launch('custom-compositor', PATH='relative-bin' + os.pathsep + self.env['PATH'])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)['source'], 'selected')

    def test_default_binary_selection_survives_working_directory_change(self):
        relative_bin = self.root / 'relative-bin'
        self.executable(relative_bin / 'marshmallow-compositor', 'selected')
        result = self.launch('', PATH='relative-bin' + os.pathsep + self.env['PATH'])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)['source'], 'selected')

    def test_backend_label_is_not_executable_override(self):
        self.executable(self.root / 'marshmallow', 'wrong')
        result = self.ipc(PATH=str(self.root) + os.pathsep + self.env['PATH'])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)['source'], 'stale')

    def test_legacy_explicit_path_and_default_lookup_preserved(self):
        result = self.ipc(MARSHMALLOW_COMPOSITOR=str(self.custom))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)['source'], 'selected')
        result = self.ipc()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)['source'], 'stale')


if __name__ == '__main__':
    unittest.main()
