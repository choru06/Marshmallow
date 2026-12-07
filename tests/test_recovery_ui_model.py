import json
import os
from pathlib import Path
import socket
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'companion-shell/standalone'))
import recovery_ui_model as model
import session_start_guard as guard


def report(status='fail', ok=False):
    return json.dumps({'schema_version': 1, 'ok': ok, 'counts': {}, 'checks': [
        {'id': 'command-qs', 'group': '필수 실행 환경', 'title': 'qs', 'status': status,
         'message': '명령을 찾지 못했습니다.', 'hint': 'Quickshell을 확인하세요.'}
    ]}, ensure_ascii=False).encode()


class RecoveryModelTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.display = self.root / 'wayland-0'
        self.sock = socket.socket(socket.AF_UNIX)
        self.addCleanup(self.sock.close)
        self.sock.bind(str(self.display))
        self.session = model.RecoverySession(self.root, self.display)

    def test_status_read_only(self):
        self.assertEqual(self.session.snapshot(), ('ready', 0))
        self.assertEqual(list(self.root.iterdir()), [self.display])
        self.assertTrue(self.session.can_retry())

    def test_busy_refuses_retry(self):
        with guard.session_directory(self.root, self.session.key, create=True):
            self.assertEqual(self.session.snapshot(), ('active', None))
            self.assertFalse(self.session.can_retry())

    def test_corrupt_record_refuses_retry(self):
        with guard.session_directory(self.root, self.session.key, create=True):
            pass
        path = self.root / self.session.key / 'state.json'
        path.write_text('bad json')
        path.chmod(0o600)
        self.assertEqual(self.session.snapshot(), ('unavailable', None))
        self.assertFalse(self.session.can_retry())
        self.assertEqual(path.read_text(), 'bad json')

    def test_socket_replaced_refuses_retry(self):
        self.display.unlink()
        other = socket.socket(socket.AF_UNIX)
        self.addCleanup(other.close)
        other.bind(str(self.display))
        self.assertEqual(self.session.snapshot(), ('unavailable', None))
        self.assertFalse(self.session.can_retry())

    def test_failed_checks_are_valid_diagnostics(self):
        result = model.parse_report(report(), 1)
        self.assertIn('qs', result)
        self.assertIn('Quickshell', result)
        self.assertIn('필수 확인 1', result)

    def test_malformed_or_oversized_report_rejected(self):
        for raw, code in [(b'{}', 0), (b'x' * (model.MAX_REPORT + 1), 1), (report(), 0),
                          (report('unknown'), 1), (report([]), 1), (report(), 9), (b'\xff', 1)]:
            with self.subTest(code=code), self.assertRaises(ValueError):
                model.parse_report(raw, code)

    def test_report_does_not_use_untrusted_counts(self):
        value = json.loads(report('pass', True))
        value['counts'] = {'fail': 1000}
        self.assertIn('필수 확인 0', model.parse_report(json.dumps(value).encode(), 0))

    def test_copy_uses_only_the_exact_validated_report(self):
        text = model.parse_report(report(), 1)
        self.assertEqual(model.report_copy_text(text, text, True), text)
        for current, expected, ready in [(text, text, False), (text, text, 1),
                                         (text, text + ' ', True), (text, None, True),
                                         ('', '', True), (None, None, True)]:
            with self.subTest(expected=expected, ready=ready):
                self.assertIsNone(model.report_copy_text(current, expected, ready))

    def test_retry_command_fixed(self):
        self.assertEqual(model.retry_command(self.root), ['/bin/sh', str(self.root / 'start.sh'), '--retry'])


if __name__ == '__main__':
    unittest.main()
