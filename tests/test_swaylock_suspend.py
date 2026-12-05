# SPDX-License-Identifier: MIT
"""Exercise swaylock readiness and lifetime with a harmless child process."""
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('bridge_swaylock', ROOT / 'companion-shell/bridge.py')
bridge = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(bridge)


class SwaylockSuspendTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='mm-swaylock-')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.executable = self.root / 'swaylock'
        self.executable.write_text('#!' + sys.executable + '\n' + '''import os, sys, time
args = sys.argv[1:]
if '--daemonize' in args:
    # Legacy command reports success but exposes no persistent child.
    sys.exit(0)
assert args[args.index('--config') + 1] == '/dev/null'
assert args[args.index('--color') + 1] == 'f9eef1'
fd = int(args[args.index('--ready-fd') + 1])
mode = os.environ['TEST_LOCK_MODE']
if mode == 'exit':
    sys.exit(0)
if mode == 'ready':
    os.write(fd, b'\\n')
elif mode == 'invalid':
    os.write(fd, b'x')
time.sleep(60)
''')
        self.executable.chmod(0o700)
        self.env = {'MARSHMALLOW_STANDALONE': '1', 'MARSHMALLOW_COMPOSITOR': 'niri',
                    'WAYLAND_DISPLAY': 'wayland-test', 'MARSHMALLOW_SESSION_CONTROL': str(self.root / 'control'),
                    'TEST_LOCK_MODE': 'ready'}
        self.context = (':1.42', '/org/freedesktop/login1/session/_32')
        self.children = []
        real_popen = subprocess.Popen

        def spawn(*args, **kwargs):
            child = real_popen(*args, **kwargs)
            self.children.append(child)
            return child

        self.patch(bridge.subprocess, 'Popen', side_effect=spawn)
        self.addCleanup(self.reap)
        environment = patch.dict(os.environ, self.env, clear=True)
        environment.start()
        self.addCleanup(environment.stop)
        self.env = os.environ
        self.patch(bridge, 'standalone_locker', return_value=('swaylock', str(self.executable)))
        self.patch(bridge, 'managed_session_request', return_value=True)
        self.patch(bridge, 'suspend_context', return_value=self.context)
        self.patch(bridge, 'SWAYLOCK_READY_TIMEOUT', 3, create=True)
        self.power = self.patch(bridge, 'output')

    def patch(self, obj, name, *args, **kwargs):
        p = patch.object(obj, name, *args, **kwargs)
        self.addCleanup(p.stop)
        return p.start()

    def reap(self):
        for child in self.children:
            if child.poll() is None:
                child.kill()
            child.wait(timeout=2)

    def test_ready_signal_and_live_child_allow_one_suspend(self):
        bridge.lock_and_suspend()
        self.power.assert_called_once()
        self.assertEqual(self.power.call_args.args[0][-3:], ['Suspend', 'b', 'false'])
        self.assertEqual(len(self.children), 1)
        self.assertIsNone(self.children[0].poll())

    def test_zero_exit_without_ready_cannot_suspend(self):
        self.env['TEST_LOCK_MODE'] = 'exit'
        with self.assertRaises(bridge.BridgeError):
            bridge.lock_and_suspend()
        self.power.assert_not_called()
        self.assertEqual(len(self.children), 1)
        self.assertEqual(self.children[0].wait(timeout=2), 0)

    def test_invalid_ready_and_timeout_never_suspend_or_kill_locker(self):
        for mode in ('invalid', 'never'):
            with self.subTest(mode=mode):
                self.env['TEST_LOCK_MODE'] = mode
                with patch.object(bridge, 'SWAYLOCK_READY_TIMEOUT', 0.2 if mode == 'never' else 3), \
                     self.assertRaises(bridge.BridgeError):
                    bridge.lock_and_suspend()
                self.power.assert_not_called()
                self.assertIsNone(self.children[-1].poll())

    def test_unlock_during_session_recheck_refuses_suspend(self):
        checks = []
        def recheck():
            checks.append(True)
            if self.children:
                self.children[0].terminate()
                self.children[0].wait(timeout=2)
            return self.context

        with patch.object(bridge, 'suspend_context', side_effect=recheck):
            with self.assertRaises(bridge.BridgeError):
                bridge.lock_and_suspend()
        self.power.assert_not_called()
        self.assertEqual(len(checks), 2)
        self.assertIsNotNone(self.children[0].poll())

    def test_session_change_preserves_locker(self):
        with patch.object(bridge, 'suspend_context', side_effect=[self.context, None]):
            with self.assertRaises(bridge.BridgeError):
                bridge.lock_and_suspend()
        self.power.assert_not_called()
        self.assertIsNone(self.children[0].poll())

    def test_bad_colors_do_not_start_locker(self):
        with self.assertRaises(bridge.BridgeError):
            bridge.lock_and_suspend('--image', 'abcdef')
        self.power.assert_not_called()
        self.assertEqual(self.children, [])


if __name__ == '__main__':
    unittest.main()
