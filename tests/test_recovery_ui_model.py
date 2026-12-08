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

    def test_duplicate_report_fields_rejected_at_any_depth(self):
        raw = report('pass', True)
        for payload in (raw.replace(b'"ok": true', b'"ok": false, "ok": true'),
                        raw.replace(b'"status": "pass"', b'"status": "fail", "status": "pass"'),
                        raw.replace(b'"counts": {}', b'"counts": {"fail": 1, "fail": 0}')):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                model.parse_report(payload, 0)

    def test_invalid_report_display_characters_rejected(self):
        for field in ('title', 'message', 'hint'):
            for character in ('\u007f', '\u0085', '\u2028', '\u2029', '\u202e', '\u2067', '\ud800'):
                value = json.loads(report())
                value['checks'][0][field] = '앞' + character + '뒤'
                with self.subTest(field=field, character=repr(character)), self.assertRaises(ValueError):
                    model.parse_report(json.dumps(value).encode(), 1)

    def test_valid_multilingual_report_preserves_display_text(self):
        value = json.loads(report())
        value['checks'][0]['title'] = '한글 · العربية · 👩\u200d💻'
        self.assertIn(value['checks'][0]['title'], model.parse_report(json.dumps(value).encode(), 1))

    def test_nonstandard_json_and_noninteger_exit_code_rejected(self):
        for constant in (b'NaN', b'Infinity', b'-Infinity'):
            with self.subTest(constant=constant), self.assertRaises(ValueError):
                model.parse_report(report().replace(b'"counts": {}', b'"counts": ' + constant), 1)
        for code in (True, 1.0):
            with self.subTest(code=code), self.assertRaises(ValueError):
                model.parse_report(report(), code)

    def test_retry_command_fixed(self):
        self.assertEqual(model.retry_command(self.root), ['/bin/sh', str(self.root / 'start.sh'), '--retry'])


if __name__ == '__main__':
    unittest.main()
