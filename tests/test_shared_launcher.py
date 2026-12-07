# SPDX-License-Identifier: MIT
"""Exercise shared launcher mode boundaries without any desktop services."""
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest


SOURCE = Path(__file__).resolve().parents[1] / 'companion-shell/start.sh'


class SharedLauncherTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='mm-shared-launch-')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.shell = self.root / 'bundle/companion-shell'
        self.shell.mkdir(parents=True)
        self.launcher = self.shell / 'start.sh'
        shutil.copyfile(SOURCE, self.launcher)
        manifest = re.search(r'for file in (.*?)\s*; do\n\s*\[ -f "\$base/\$file" \]',
                             SOURCE.read_text(), re.S).group(1)
        plasma = re.search(r'^for plasma_file in (.*?); do$', SOURCE.read_text(), re.S | re.M).group(1)
        self.plasma_files = plasma.replace('\\\n', ' ').split()
        for name in manifest.replace('\\\n', ' ').split() + self.plasma_files:
            path = self.shell / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('fixture\n')
        self.tools = self.root / 'tools'
        self.tools.mkdir()
        (self.tools / 'dirname').symlink_to(shutil.which('dirname'))
        (self.tools / 'python3').symlink_to(sys.executable)
        self.log = self.root / 'calls'
        self.log.touch()
        self.env = {'PATH': str(self.tools), 'LOG': str(self.log), 'HOME': str(self.root),
                    'XDG_RUNTIME_DIR': str(self.root), 'WAYLAND_DISPLAY': 'wayland-test',
                    'XDG_SESSION_TYPE': 'wayland', 'XDG_CURRENT_DESKTOP': 'KDE'}
        wayland = socket.socket(socket.AF_UNIX)
        self.addCleanup(wayland.close)
        wayland.bind(str(self.root / 'wayland-test'))
        self.script(self.tools / 'busctl', 'printf "busctl\\n" >> "$LOG"; exit 99\n')
        self.script(self.tools / 'qs', '''printf 'qs:%s\\n' "$1" >> "$LOG"
# Allow the background sidecar to start before the launcher cleans it up.
if [ "$1" != --version ]; then /bin/sleep 0.15; fi
''')
        self.daemon = self.shell / 'bin/marshmallow-daemon'
        self.script(self.daemon, 'printf "daemon:%s\\n" "$1" >> "$LOG"\n')
        (self.shell / 'bridge.py').write_text('''import json, os, sys
with open(os.environ['LOG'], 'a') as log:
    log.write('bridge:' + sys.argv[1] + '\\n')
print(json.dumps({'ok': True, 'value': {'shortcuts': [], 'modules': [], 'notifications': False, 'pairing': False}}))
''')
        (self.shell.parent / 'touch_session.py').write_text('''import os
def stop_shells(path):
    with open(os.environ['LOG'], 'a') as log:
        log.write('restart\\n')
''')

    def script(self, path, body):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('#!/bin/sh\n' + body)
        path.chmod(0o700)

    def launch(self, mode, standalone=True, **env):
        self.log.write_text('')
        result = subprocess.run(['/bin/sh', str(self.launcher), mode],
                                env={**self.env, 'MARSHMALLOW_STANDALONE': '1' if standalone else '0',
                                     'MARSHMALLOW_DAEMON': str(self.daemon), **env},
                                capture_output=True, text=True, timeout=5)
        return result, self.log.read_text().splitlines()

    def test_shader_status_batches_hashes_and_rejects_changed_files(self):
        import hashlib
        sha = shutil.which('sha256sum')
        cat = shutil.which('cat')
        if not sha or not cat:
            self.skipTest('coreutils required')
        (self.tools / 'cat').symlink_to(cat)
        self.script(self.tools / 'sha256sum',
                    'printf "hash\\n" >> "$LOG"\nexec "' + sha + '" "$@"\n')
        shaders = self.shell / 'shaders'
        shaders.mkdir(exist_ok=True)
        names = ('liquid', 'motion-blur', 'glass', 'surface-glass')
        for name in names:
            source = shaders / (name + '.frag')
            binary = shaders / (name + '.frag.qsb')
            source.write_bytes(b'source')
            binary.write_bytes(b'binary')
            binary.with_suffix('.qsb.stamp').write_text(''.join(
                hashlib.sha256(file.read_bytes()).hexdigest() + '  -\n'
                for file in (source, binary)))
        result, calls = self.launch('--shader-status')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), [name + ': ready' for name in names])
        self.assertEqual(calls, ['hash'] * 4)
        (shaders / 'glass.frag').write_bytes(b'changed')
        (shaders / 'liquid.frag.qsb').write_bytes(b'changed')
        (shaders / 'motion-blur.frag.qsb.stamp').unlink()
        result, calls = self.launch('--shader-status')
        self.assertEqual(result.stdout.splitlines(), [
            'liquid: unavailable', 'motion-blur: unavailable',
            'glass: unavailable', 'surface-glass: ready'])
        self.assertEqual(calls, ['hash'] * 3)

    def test_version_probe_skips_site_initialization(self):
        site = self.root / 'python-site'
        site.mkdir()
        marker = self.root / 'site-loaded'
        (site / 'sitecustomize.py').write_text(
            'from pathlib import Path\nPath(' + repr(str(marker)) + ').touch()\n')
        result, calls = self.launch('--check', PYTHONPATH=str(site))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, ['qs:--version'])
        self.assertFalse(marker.exists(), 'version probe must not import sitecustomize')

    def test_standalone_preflight_never_runs_plasma_capabilities(self):
        for mode in ('--check', '--dry-run'):
            with self.subTest(mode=mode):
                result, calls = self.launch(mode)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(calls, ['qs:--version'])
                self.assertNotIn('KWin 동작:', result.stdout)
                self.assertIn('Rust', result.stdout)

    def test_trimmed_bundle_runs_only_in_standalone_mode(self):
        for name in self.plasma_files:
            (self.shell / name).unlink()
        for mode in ('--check', '--dry-run', '--run'):
            with self.subTest(mode=mode):
                result, calls = self.launch(mode)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(calls, ['qs:--no-duplicate' if mode == '--run' else 'qs:--version'])
        result, calls = self.launch('--run', standalone=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('ClockWindowState.qml', result.stderr)
        self.assertEqual(calls, [])
        (self.shell / 'window-state/WindowStateLogic.js').unlink()
        result, calls = self.launch('--check')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('WindowStateLogic.js', result.stderr)
        self.assertEqual(calls, [])

    def test_missing_switcher_layout_fails_before_starting_the_shell(self):
        # Build the dependency even on the old manifest, then remove it as a
        # damaged installation would. Test behavior, not just list membership.
        layout = self.shell / 'standalone/SwitcherLayout.js'
        layout.touch()
        result, calls = self.launch('--check')
        self.assertEqual(result.returncode, 0, result.stderr)
        layout.unlink()
        for standalone in (True, False):
            for mode in ('--check', '--dry-run', '--run'):
                with self.subTest(standalone=standalone, mode=mode):
                    result, calls = self.launch(mode, standalone=standalone)
                    self.assertNotEqual(result.returncode, 0, result.stderr)
                    self.assertIn('배포 파일을 읽을 수 없습니다: standalone/SwitcherLayout.js', result.stderr)
                    self.assertEqual(calls, [], 'must fail before invoking qs or the bridge')

    def test_standalone_preflight_requires_daemon(self):
        self.daemon.unlink()
        result, calls = self.launch('--check')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Rust', result.stderr)
        self.assertEqual(calls, [])

    def test_standalone_never_starts_shared_plasma_bus(self):
        for backend, desktop in (('kwin', 'KDE'), ('niri', 'GNOME:Plasma'), ('labwc', 'labwc')):
            with self.subTest(backend=backend):
                result, calls = self.launch('--run', MARSHMALLOW_COMPOSITOR=backend, XDG_CURRENT_DESKTOP=desktop)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(calls, ['qs:--no-duplicate'])

    def test_plasma_preflight_and_sidecar_are_preserved(self):
        result, calls = self.launch('--check', standalone=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, ['qs:--version', 'bridge:capabilities'])
        result, calls = self.launch('--run', standalone=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertCountEqual(calls, ['daemon:--shell-bus', 'qs:--no-duplicate'])

    def test_standalone_restart_rejects_cross_session_stop(self):
        result, calls = self.launch('--restart')
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(calls, [])
        result, calls = self.launch('--restart', standalone=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('restart', calls)
        self.assertIn('daemon:--shell-bus', calls)


if __name__ == '__main__':
    unittest.main()
