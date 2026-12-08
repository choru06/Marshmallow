#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Boot/suspend-sensitive startup guard regression tests (real private files)."""
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

MODULE = Path(__file__).resolve().parents[1] / 'companion-shell/standalone/session_start_guard.py'
spec = importlib.util.spec_from_file_location('guard', MODULE)
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)
BOOT_A = '11111111-1111-4111-8111-111111111111'
BOOT_B = '22222222-2222-4222-8222-222222222222'
KEY = 'mm-start-' + 'a' * 32


class BootClockTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.directory = self.root / KEY
        self.directory.mkdir(mode=0o700)
        boot_patch = patch.object(guard, 'boot_id', return_value=BOOT_A)
        boot_patch.start()
        self.addCleanup(boot_patch.stop)

    def write_state(self, payload):
        state = self.directory / 'state.json'
        state.write_text(json.dumps(payload), encoding='ascii')
        state.chmod(0o600)

    def read_state(self):
        return json.loads((self.directory / 'state.json').read_text(encoding='ascii'))

    def test_actual_clock_source_includes_suspend(self):
        with patch.object(guard.time, 'clock_gettime', return_value=123.5) as clock:
            self.assertEqual(guard._now(), 123.5)
            clock.assert_called_once_with(guard.time.CLOCK_BOOTTIME)

    def test_boottime_expiry_after_suspend_without_monotonic_progress(self):
        # Three recent shell crashes block startup, even when the wall clock changes.
        with guard.session_directory(self.root, KEY, create=True) as directory:
            guard._save(directory, [100.0, 101.0, 102.0])
        with patch.object(guard, '_now', return_value=103.0):
            self.assertEqual(guard.status(self.root, KEY), ('blocked', 3))
        # CLOCK_MONOTONIC would still be 103 after suspend; BOOTTIME is 500.
        with patch.object(guard, '_now', return_value=500.0):
            self.assertEqual(guard.status(self.root, KEY), ('ready', 0))

    def test_record_is_bound_to_boot_and_invalid_payload_still_rejected(self):
        with guard.session_directory(self.root, KEY, create=True) as directory:
            guard._save(directory, [100.0, 101.0, 102.0])
        payload = self.read_state()
        self.assertEqual(payload, {'version': 2, 'boot': BOOT_A, 'failures': [100.0, 101.0, 102.0]})
        with patch.object(guard, '_now', return_value=103.0):
            self.assertEqual(guard.status(self.root, KEY), ('blocked', 3))
            with patch.object(guard, 'boot_id', return_value=BOOT_B):
                self.assertEqual(guard.status(self.root, KEY), ('ready', 0))
                payload['failures'] = ['not a number']
                self.write_state(payload)
                with self.assertRaises(ValueError):
                    guard.status(self.root, KEY)

    def test_legacy_monotonic_state_converts_within_boot(self):
        self.write_state({'version': 1, 'failures': [10.0, 11.0, 12.0]})
        with patch.object(guard.time, 'monotonic', return_value=13.0):
            with patch.object(guard, '_now', return_value=100.0):
                self.assertEqual(guard.status(self.root, KEY), ('blocked', 3))
                with guard.session_directory(self.root, KEY, create=True) as directory:
                    self.assertEqual(guard._load(directory, 100.0), [97.0, 98.0, 99.0])

    def test_run_rate_limit_and_reboot_recovery_with_real_child(self):
        command = [sys.executable, '-c', 'raise SystemExit(7)']
        for _ in range(3):
            self.assertEqual(guard.run(self.root, KEY, command), 7)
        self.assertEqual(guard.status(self.root, KEY), ('blocked', 3))
        with patch.object(guard.subprocess, 'Popen') as spawn:
            self.assertEqual(guard.run(self.root, KEY, command), guard.BLOCKED)
            spawn.assert_not_called()
        with patch.object(guard, 'boot_id', return_value=BOOT_B):
            self.assertEqual(guard.status(self.root, KEY), ('ready', 0))
            self.assertEqual(guard.run(self.root, KEY, [sys.executable, '-c', 'pass']), 0)
            self.assertEqual(guard.status(self.root, KEY), ('ready', 0))

    def test_invalid_v1_or_v2_record_is_not_silently_cleared(self):
        for payload in (
                {'version': 1, 'failures': [20, 10]},
                {'version': 2, 'boot': BOOT_A, 'failures': [1, 'bad']},
                {'version': 2, 'boot': 'malformed', 'failures': []},
                {'version': 2, 'boot': BOOT_A, 'failures': [], 'unexpected': True}):
            with self.subTest(payload=payload):
                self.write_state(payload)
                with self.assertRaises(ValueError):
                    guard.status(self.root, KEY)

    def test_old_future_timestamps_do_not_disable_startup_after_clock_reset(self):
        # Legacy v1 can outlive a restarted monotonic epoch in atypical persistent runtimes.
        self.write_state({'version': 1, 'failures': [400.0, 401.0, 402.0]})
        with patch.object(guard.time, 'monotonic', return_value=5.0):
            with patch.object(guard, '_now', return_value=10.0):
                self.assertEqual(guard.status(self.root, KEY), ('ready', 0))


if __name__ == '__main__':
    unittest.main()
