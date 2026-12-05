"""Stop requests: no signals to a PID, only a validated pinned handle."""
import os
import signal
import subprocess
import sys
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
        with self.prepare(before), patch('apps.native.process_stop.time.monotonic', side_effect=[100, 131]):
            import apps.native.process_stop as mod
            req = StopRequest.prepare(before)
            self.assertEqual(req.confirm(), 'expired')
            mod._send_term.assert_not_called()
            mod._close.assert_called_once_with(88)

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
