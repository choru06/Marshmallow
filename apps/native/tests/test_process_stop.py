"""Stop requests: no signals to a PID, only a validated pinned handle."""
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch, Mock
from apps.native.process_stop import StopRequest, eligible, supported, read_identity


def identity(pid=1234, uid=1000, start=10, name='blender', inode=123):
    return dict(pid=pid, uid=uid, startTicks=start, name=name, state='S',
                device=1, inode=inode, parentPid=100, threads=4)


class StopTests(unittest.TestCase):
    def test_eligible(self):
        self.assertTrue(eligible(identity(), 1000, {10, 100}))
        for row in (identity(uid=0), identity(pid=1), identity(pid=100), identity(name='Hyprland'), identity(name='marshmallow-dae')):
            self.assertFalse(eligible(row, 1000, {10, 100}))
        self.assertFalse(eligible(identity(), 0, set()))
        self.assertFalse(eligible(dict(identity(), state='Z'), 1000, set()))

    def test_marshmallow_compositor_is_protected(self):
        for name in ('marshmallow-com', 'marshmallow-compositor', 'MARSHMALLOW-COM'):
            with self.subTest(name=name):
                row = identity(name=name)
                self.assertFalse(eligible(row, 1000, set()))
                with self.prepare(row):
                    import apps.native.process_stop as mod
                    with self.assertRaises(ValueError):
                        StopRequest.prepare(row)
                    mod._open_pidfd.assert_not_called()
        self.assertTrue(eligible(identity(name='marshmallow-cox'), 1000, set()))

    @unittest.skipUnless(os.getuid() != 0 and supported(), 'requires non-root Linux pidfd')
    def test_actual_truncated_compositor_name_is_protected(self):
        sleep = shutil.which('sleep')
        if not sleep:
            self.skipTest('sleep unavailable')
        with tempfile.TemporaryDirectory() as folder:
            executable = Path(folder) / 'marshmallow-compositor'
            shutil.copyfile(sleep, executable)
            executable.chmod(0o700)
            child = subprocess.Popen([str(executable), '30'])
            try:
                row = read_identity(child.pid)
                self.assertEqual(row['name'], 'marshmallow-com')
                self.assertFalse(eligible(row, os.getuid(), set()))
                with patch('apps.native.process_stop._open_pidfd') as open_pidfd:
                    with self.assertRaises(ValueError):
                        StopRequest.prepare(row)
                    open_pidfd.assert_not_called()
                self.assertIsNone(child.poll())
            finally:
                child.terminate()
                child.wait(timeout=5)

    def test_lease_expires_during_confirmation_revalidation(self):
        before = identity()
        with self.prepare(before), patch('apps.native.process_stop._lease_clock', side_effect=[100, 129.9, 130]):
            import apps.native.process_stop as mod
            req = StopRequest.prepare(before)
            self.assertEqual(req.confirm(), 'expired')
            mod._send_term.assert_not_called()
            mod._close.assert_called_once_with(88)
            self.assertEqual(req.confirm(), 'expired')

    def prepare(self, before, after=None):
        return patch.multiple('apps.native.process_stop', supported=Mock(return_value=True),
                              _caller_uid=Mock(return_value=1000), _ancestors=Mock(return_value={10,100}),
                              read_identity=Mock(side_effect=[before, after or before]),
                              _open_pidfd=Mock(return_value=88), _exited=Mock(return_value=False),
                              _send_term=Mock(), _close=Mock())

    def test_confirm_once(self):
        before = identity()
        with self.prepare(before) as _:
            import apps.native.process_stop as mod
            req = StopRequest.prepare(before)
            self.assertEqual(req.confirm(), 'sent')
            self.assertEqual(req.confirm(), 'expired')
            mod._send_term.assert_called_once_with(88)
            mod._close.assert_called_once_with(88)

    def test_cancel_and_stale_identity(self):
        before = identity()
        for after in (identity(start=11), identity(inode=9), identity(name='changed'), identity(uid=0)):
            with self.subTest(after=after), self.prepare(before, after):
                import apps.native.process_stop as mod
                req = StopRequest.prepare(before)
                self.assertEqual(req.confirm(), 'changed')
                mod._send_term.assert_not_called()
                mod._close.assert_called_once_with(88)
        with self.prepare(before):
            import apps.native.process_stop as mod
            req = StopRequest.prepare(before)
            req.cancel()
            self.assertEqual(req.confirm(), 'expired')
            mod._send_term.assert_not_called()

    def test_prepare_rejects_changed_target_and_closes(self):
        with self.prepare(identity(start=11)):
            import apps.native.process_stop as mod
            with self.assertRaises(ValueError):
                StopRequest.prepare(identity())
            mod._close.assert_called_once_with(88)
            mod._send_term.assert_not_called()

    def test_exit_and_send_error(self):
        before = identity()
        with self.prepare(before):
            import apps.native.process_stop as mod
            req = StopRequest.prepare(before)
            mod._exited.return_value = True
            self.assertEqual(req.confirm(), 'exited')
            mod._send_term.assert_not_called()
        with self.prepare(before):
            import apps.native.process_stop as mod
            req = StopRequest.prepare(before)
            mod._send_term.side_effect = PermissionError()
            self.assertEqual(req.confirm(), 'failed')
            mod._close.assert_called_once_with(88)

    def test_expired_lease_never_sends(self):
        before = identity()
        with self.prepare(before), patch('apps.native.process_stop._lease_clock', side_effect=[100, 131]):
            import apps.native.process_stop as mod
            req = StopRequest.prepare(before)
            self.assertEqual(req.confirm(), 'expired')
            mod._send_term.assert_not_called()
            mod._close.assert_called_once_with(88)

    def test_suspend_expires_lease_before_target_revalidation(self):
        before = identity()
        with self.prepare(before), patch('apps.native.process_stop.time.monotonic', return_value=100), \
                patch('apps.native.process_stop.time.clock_gettime', side_effect=[100, 130]) as clock:
            import apps.native.process_stop as mod
            req = StopRequest.prepare(before)
            self.assertEqual(req.confirm(), 'expired')
            self.assertEqual(mod.read_identity.call_count, 1)
            mod._send_term.assert_not_called()
            mod._close.assert_called_once_with(88)
            self.assertTrue(all(call.args == (mod.time.CLOCK_BOOTTIME,) for call in clock.call_args_list))

    def test_suspend_during_revalidation_expires_before_signal(self):
        before = identity()
        with self.prepare(before), patch('apps.native.process_stop.time.monotonic', return_value=100), \
                patch('apps.native.process_stop.time.clock_gettime', side_effect=[100, 101, 131]):
            import apps.native.process_stop as mod
            req = StopRequest.prepare(before)
            self.assertEqual(req.confirm(), 'expired')
            self.assertEqual(mod.read_identity.call_count, 2)
            mod._send_term.assert_not_called()
            mod._close.assert_called_once_with(88)

    def test_clock_failure_never_leaks_handle_or_sends(self):
        before = identity()
        with self.prepare(before), patch('apps.native.process_stop.time.clock_gettime', side_effect=OSError('clock unavailable')):
            import apps.native.process_stop as mod
            with self.assertRaises(OSError):
                StopRequest.prepare(before)
            mod._close.assert_called_once_with(88)
            mod._send_term.assert_not_called()
        with self.prepare(before), patch('apps.native.process_stop.time.clock_gettime', side_effect=[100, OSError('clock unavailable')]):
            import apps.native.process_stop as mod
            req = StopRequest.prepare(before)
            self.assertEqual(req.confirm(), 'failed')
            mod._close.assert_called_once_with(88)
            mod._send_term.assert_not_called()

    @unittest.skipUnless(os.getuid() != 0 and supported(), 'requires non-root Linux pidfd')
    def test_only_disposable_child(self):
        child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])
        try:
            row = read_identity(child.pid)
            req = StopRequest.prepare(row)
            self.assertEqual(req.confirm(), 'sent')
            self.assertEqual(child.wait(timeout=5), -signal.SIGTERM)
        finally:
            if child.poll() is None:
                child.kill()
                child.wait()


if __name__ == '__main__':
    unittest.main()
