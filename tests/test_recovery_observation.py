"""Reject retired recovery sessions and ambiguous crash-loop records."""
import json
from pathlib import Path
import socket
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'companion-shell/standalone'))
import recovery_ui_model as model
import session_start_guard as guard


class RecoveryObservationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.display = self.root / 'wayland-0'
        self.bind()
        self.session = model.RecoverySession(self.root, self.display)

    def bind(self):
        sock = socket.socket(socket.AF_UNIX)
        self.addCleanup(sock.close)
        sock.bind(str(self.display))

    def test_replaced_display_during_status_refuses_retry(self):
        def replace(runtime, key):
            result = guard.status(runtime, key)
            self.display.unlink()
            self.bind()
            return result

        with patch.object(model, 'status', side_effect=replace):
            self.assertFalse(self.session.can_retry())
        self.assertEqual(self.session.snapshot(), ('unavailable', None))

    def test_removed_display_during_status_is_unavailable(self):
        def remove(runtime, key):
            result = guard.status(runtime, key)
            self.display.unlink()
            return result

        with patch.object(model, 'status', side_effect=remove):
            self.assertEqual(self.session.snapshot(), ('unavailable', None))

    def record(self, raw):
        with guard.session_directory(self.root, self.session.key, create=True):
            path = self.root / self.session.key / 'state.json'
            path.write_bytes(raw)
            path.chmod(0o600)
        return path

    def test_duplicate_failure_fields_cannot_bypass_crash_loop_block(self):
        now = guard._now()
        blocked = [now - 2, now - 1, now]
        boot = guard.boot_id()
        for raw in (
            f'{{"version":2,"boot":"{boot}","failures":{json.dumps(blocked)},"failures":[]}}'.encode(),
            b'{"version":2,"version":1,"failures":[]}',
            b'{"version":1,"failures":[],"\\u0066ailures":[]}',
        ):
            with self.subTest(raw=raw):
                path = self.record(raw)
                self.assertEqual(self.session.snapshot(), ('unavailable', None))
                self.assertEqual(path.read_bytes(), raw)
                with patch.object(guard, '_child') as child:
                    with self.assertRaises(ValueError):
                        guard.run(self.root, self.session.key, ['unused'])
                    child.assert_not_called()

    def test_valid_records_and_read_only_status_preserved(self):
        now = guard._now()
        raw = json.dumps({'version': 2, 'boot': guard.boot_id(),
                          'failures': [now - 2, now - 1, now]}).encode()
        path = self.record(raw)
        self.assertEqual(self.session.snapshot(), ('blocked', 3))
        self.assertTrue(self.session.can_retry())
        self.assertEqual(path.read_bytes(), raw)
        self.record(b'{"version":1,"failures":[]}')
        self.assertEqual(self.session.snapshot(), ('ready', 0))


if __name__ == '__main__':
    unittest.main()
