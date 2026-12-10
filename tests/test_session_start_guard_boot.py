#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Boot/suspend-sensitive startup guard regression tests (real private files)."""
import errno
import importlib.util
import json
import os
import stat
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
            guard._save(directory, [100.0, 101.0, 102.0], None)
        with patch.object(guard, '_now', return_value=103.0):
            self.assertEqual(guard.status(self.root, KEY), ('blocked', 3))
        # CLOCK_MONOTONIC would still be 103 after suspend; BOOTTIME is 500.
        with patch.object(guard, '_now', return_value=500.0):
            self.assertEqual(guard.status(self.root, KEY), ('ready', 0))

    def test_record_is_bound_to_boot_and_invalid_payload_still_rejected(self):
        with guard.session_directory(self.root, KEY, create=True) as directory:
            guard._save(directory, [100.0, 101.0, 102.0], None)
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


class StatePublicationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.fd = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY)
        self.addCleanup(os.close, self.fd)
        self.state = self.root / 'state.json'

    def save(self, failures, expected=None):
        guard._save(self.fd, failures, expected)

    def test_initial_update_and_reboot(self):
        self.save([10])
        first, stamp = guard._load_record(self.fd, 11)
        self.assertEqual(first, [10])
        self.save([10, 11], stamp)
        self.assertEqual(guard._load(self.fd, 12), [10, 11])
        self.assertEqual(self.state.stat().st_nlink, 1)
        self.assertEqual(stat.S_IMODE(self.state.stat().st_mode), 0o600)
        with patch.object(guard, 'boot_id', return_value=BOOT_B):
            self.assertEqual(guard._load(self.fd, 12), [])

    def test_replaced_stage_preserved(self):
        self.save([10])
        old = self.state.read_bytes()
        _, expected = guard._load_record(self.fd, 11)
        real = os.fsync
        swapped = []
        def sync(fd):
            real(fd)
            if not swapped and stat.S_ISREG(os.fstat(fd).st_mode):
                stage = next(self.root.glob('.state-*'))
                stage.rename(self.root / 'retired')
                stage.write_bytes(b'foreign')
                swapped.append(stage)
        with patch.object(guard.os, 'fsync', side_effect=sync), \
             self.assertRaisesRegex(ValueError, 'staging'):
            self.save([11], expected)
        self.assertEqual(self.state.read_bytes(), old)
        self.assertEqual(swapped[0].read_bytes(), b'foreign')

    def test_record_replaced_or_appearing_before_save(self):
        for initial in (True, False):
            with self.subTest(initial=initial):
                if not initial:
                    self.save([10], guard._current_stamp(self.fd))
                _, stamp = guard._load_record(self.fd, 11)
                replacement = self.root / 'replacement'
                replacement.write_bytes(b'foreign')
                replacement.replace(self.state)
                with self.assertRaisesRegex(ValueError, 'record changed'):
                    self.save([11], stamp)
                self.assertEqual(self.state.read_bytes(), b'foreign')
                self.assertFalse(list(self.root.glob('.state-*')))
                self.state.unlink()

    def test_hardlink_fifo_symlink_no_content_open(self):
        target = self.root / 'target'
        target.write_bytes(b'foreign')
        target.chmod(0o600)
        for kind in ('hardlink', 'fifo', 'symlink'):
            with self.subTest(kind=kind):
                if kind == 'hardlink':
                    os.link(target, self.state)
                elif kind == 'fifo':
                    os.mkfifo(self.state, 0o600)
                else:
                    self.state.symlink_to(target)
                original = os.open
                def open_(name, flags, *args, **kwargs):
                    if not flags & os.O_PATH:
                        raise AssertionError('opened contents')
                    return original(name, flags, *args, **kwargs)
                with patch.object(guard.os, 'open', side_effect=open_), \
                     self.assertRaises((ValueError, OSError)):
                    guard._load_record(self.fd, 11)
                self.state.unlink()

    def test_changed_during_decode_and_fd_cleanup(self):
        self.save([10])
        before = set(os.listdir('/proc/self/fd'))
        original = guard._decode_record
        def decode(raw, now):
            value = original(raw, now)
            replacement = self.root / 'replacement'
            replacement.write_text('{}')
            replacement.chmod(0o600)
            replacement.replace(self.state)
            return value
        with patch.object(guard, '_decode_record', side_effect=decode), \
             self.assertRaisesRegex(ValueError, 'record changed'):
            guard._load_record(self.fd, 11)
        self.assertEqual(set(os.listdir('/proc/self/fd')), before)
        self.assertEqual(self.state.read_text(), '{}')

    def test_initial_race_after_final_check(self):
        real = os.link
        def link(*args, **kwargs):
            self.state.write_text('foreign')
            return real(*args, **kwargs)
        with patch.object(guard.os, 'link', side_effect=link), self.assertRaises(FileExistsError):
            self.save([10])
        self.assertEqual(self.state.read_text(), 'foreign')
        self.assertFalse(list(self.root.glob('.state-*')))


class GuardResourceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.command = [sys.executable, '-c', 'pass']
        self.directory = self.root / KEY
        self.directory.mkdir(mode=0o700)
        self.state = self.directory / 'state.json'
        self.state.write_text(json.dumps({'version': 2, 'boot': guard.boot_id(), 'failures': []}))
        self.state.chmod(0o600)

    def test_real_lock_contention_retains_active_and_busy_contract(self):
        with guard.session_directory(self.root, KEY, create=True):
            self.assertEqual(guard.status(self.root, KEY), ('active', None))
            with patch.object(guard.subprocess, 'Popen') as spawn:
                self.assertEqual(guard.run(self.root, KEY, self.command), guard.BUSY)
                spawn.assert_not_called()
        with guard.settings_lock(self.root, exclusive=True):
            with patch.object(guard.subprocess, 'Popen') as spawn:
                self.assertEqual(guard.run(self.root, KEY, self.command), guard.BUSY)
                spawn.assert_not_called()
        self.assertEqual(guard.status(self.root, KEY), ('ready', 0))

    def test_spawn_resource_failure_is_not_reported_as_lock_contention(self):
        before = self.state.read_bytes()
        with patch.object(guard.subprocess, 'Popen', side_effect=BlockingIOError(errno.EAGAIN, 'fixture process limit')):
            with self.assertRaises(BlockingIOError):
                guard.run(self.root, KEY, self.command)
        self.assertEqual(self.state.read_bytes(), before)
        self.assertEqual(guard.status(self.root, KEY), ('ready', 0))
        self.assertEqual(guard.run(self.root, KEY, self.command), 0)

    def test_record_read_resource_failure_is_not_reported_active(self):
        with patch.object(guard, '_load_record', side_effect=BlockingIOError(errno.EAGAIN, 'fixture read')):
            with self.assertRaises(BlockingIOError):
                guard.status(self.root, KEY)
        self.assertEqual(guard.status(self.root, KEY), ('ready', 0))

    def test_stream_creation_failure_closes_content_and_pin_descriptors(self):
        before = len(os.listdir('/proc/self/fd'))
        failures = []
        payload = self.state.read_bytes()

        def fail(fd, *args, **kwargs):
            failures.append(fd)
            raise OSError(errno.ENOMEM, 'fixture stream allocation')

        try:
            with patch.object(guard.os, 'fdopen', side_effect=fail):
                for _ in range(10):
                    with self.assertRaises(OSError):
                        guard.status(self.root, KEY)
            self.assertEqual(len(os.listdir('/proc/self/fd')), before)
            self.assertEqual(self.state.read_bytes(), payload)
            self.assertEqual(guard.status(self.root, KEY), ('ready', 0))
        finally:
            for fd in set(failures):
                try:
                    os.close(fd)
                except OSError:
                    pass


if __name__ == '__main__':
    unittest.main()
