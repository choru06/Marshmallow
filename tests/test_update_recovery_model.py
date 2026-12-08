import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'companion-shell/standalone'))
from update_recovery_model import decode_status, status_command


def report(**patch):
    value = {'schemaVersion': 1, 'journal': 'none', 'installation': 'verified',
             'checkpoint': 'verified', 'optionalDriftCount': 0, 'next': 'rollback-preview'}
    value.update(patch)
    return json.dumps(value).encode()


class UpdateRecoveryModelTests(unittest.TestCase):
    def test_rollback_advice_requires_external_distribution(self):
        result = decode_status(report())
        self.assertIn('외부 배포 폴더', result['advice'])
        self.assertIn('rollback --standalone', result['command'])
        self.assertNotIn('--apply', result['command'])
        self.assertIn('현재 설치본', result['installation'])

    def test_pending_journal_takes_priority(self):
        for journal in ('interrupted', 'cleanup'):
            result = decode_status(report(journal=journal, installation='unverified',
                checkpoint='unverified', optionalDriftCount=None, next='recover'))
            self.assertIn('recover --standalone', result['command'])
            self.assertNotIn('rollback', result['command'])
        result = decode_status(report(journal='invalid', installation='unverified',
            checkpoint='unverified', optionalDriftCount=None, next='inspect'))
        self.assertEqual(result['command'], '')
        self.assertIn('보존', result['advice'])

    def test_no_checkpoint_and_identical(self):
        self.assertIn('checkpoint --standalone', decode_status(report(checkpoint='absent', next='checkpoint'))['command'])
        self.assertEqual(decode_status(report(checkpoint='identical', next='none'))['command'], '')
        self.assertEqual(decode_status(report(installation='absent', checkpoint='verified', optionalDriftCount=None, next='none'))['command'], '')

    def test_invalid_states_and_inconsistent_advice_rejected(self):
        for raw in (b'{}', b'\xff', b'x'*16385, report(schemaVersion=True), report(journal=[]),
                    report(next='recover'), report(optionalDriftCount=True), report(optionalDriftCount=99),
                    report(installation='invalid', next='rollback-preview'), report(unexpected='secret'),
                    report(journal='interrupted', next='recover')):
            with self.subTest(raw=raw[:80]), self.assertRaises(ValueError):
                decode_status(raw)

    def test_optional_drift_never_offers_mutation(self):
        result = decode_status(report(optionalDriftCount=1))
        self.assertIn('1', result['optional'])
        self.assertNotIn('--apply', result['command'])

    def test_duplicate_status_fields_cannot_hide_interrupted_installation(self):
        # Every original field remains present and valid after the duplicate:
        # a last-key-wins decoder would incorrectly recommend rollback.
        for name, value in (('journal', 'interrupted'), ('installation', 'invalid'),
                            ('checkpoint', 'absent'), ('next', 'inspect'),
                            ('schemaVersion', 2), ('optionalDriftCount', None)):
            with self.subTest(name=name):
                prefix = json.dumps(name).encode() + b':' + json.dumps(value).encode() + b','
                with self.assertRaisesRegex(ValueError, 'invalid status JSON'):
                    decode_status(b'{' + prefix + report()[1:])

    def test_equal_and_escaped_duplicate_keys_are_also_invalid(self):
        for prefix in (b'"journal":"none",', b'"\\u006aournal":"none",'):
            with self.subTest(prefix=prefix), self.assertRaises(ValueError):
                decode_status(b'{' + prefix + report()[1:])

    def test_duplicate_status_fields_never_offer_recovery_advice(self):
        raw = report()
        for payload in (raw.replace(b'"journal": "none"', b'"journal": "invalid", "journal": "none"'),
                        raw.replace(b'"next": "rollback-preview"', b'"next": "recover", "next": "rollback-preview"'),
                        raw.replace(b'"optionalDriftCount": 0', b'"optionalDriftCount": 1, "optionalDriftCount": 0')):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                decode_status(payload)

    def test_fixed_status_argv(self):
        self.assertEqual(status_command(Path('/tmp/distribution'), '/usr/bin/python3'),
            ['/usr/bin/python3', '-E', '-s', '-B', '/tmp/distribution/touch_session.py', 'recovery-status', '--standalone'])


if __name__ == '__main__':
    unittest.main()
