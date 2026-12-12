"""The native theme reader must not apply ambiguous or nonfinite snapshots."""
from contextlib import contextmanager
import errno
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from apps.native.core import SHELL_SETTINGS_LIMIT, _read_shader_file, _read_shell_settings, shell_preferences


class SettingsIntegrityTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / 'settings.json'

    def test_duplicate_keys_reject_entire_snapshot(self):
        for raw in ('{"flavour":"Mint","flavour":"Cream"}',
                    '{"schemaVersion":99,"schemaVersion":5}',
                    '{"flavour":"Mint","motionOverrides":{"speed":1,"speed":2}}',
                    r'{"flavour":"Mint","fl\u0061vour":"Cream"}',
                    '{"flavour":"Mint","unknown":[{"x":1,"x":1}]}'):
            with self.subTest(raw=raw):
                self.path.write_text(raw)
                self.assertIsNone(shell_preferences(self.path, strict=True))
                self.assertEqual(shell_preferences(self.path), {})

    def test_numeric_overflow_rejects_entire_snapshot(self):
        for value in ('NaN', 'Infinity', '-Infinity', '1e309', '-1e309'):
            for raw in ('{"flavour":"Mint","speed":%s}',
                        '{"flavour":"Mint","motionOverrides":{"distance":%s}}',
                        '{"unknown":[%s]}'):
                with self.subTest(raw=raw, value=value):
                    self.path.write_text(raw % value)
                    self.assertIsNone(shell_preferences(self.path, strict=True))
                    self.assertEqual(shell_preferences(self.path), {})

    def test_valid_snapshot_recovers_after_bad_snapshot(self):
        self.path.write_text('{"flavour":"Mint","flavour":"Cream"}')
        self.assertIsNone(shell_preferences(self.path, strict=True))
        data = {'schemaVersion': 5, 'flavour': 'Mint', 'appearanceMode': 'evening',
                'textScale': 1.2, 'speed': 1.25, 'motionOverrides': {'distance': 0.75},
                'surfaceMaterials': {'widget': 'jelly'}, 'unknown': [1e300, {'x': 1}]}
        self.path.write_text(json.dumps(data))
        prefs = shell_preferences(self.path, strict=True, hour=22)
        self.assertEqual(prefs['flavour'], 'Mint')
        self.assertTrue(prefs['dark'])
        self.assertEqual(prefs['motion_settings']['speed'], 1.25)
        self.assertEqual(prefs['motion_settings']['motionOverrides'], {'distance': 0.75})
        self.assertEqual(prefs['appearance_settings']['textScale'], 1.2)
        self.assertEqual(prefs['appearance_settings']['surfaceMaterials'], {'widget': 'jelly'})

    def test_read_bounded_to_observed_size_and_preserves_regular_symlink(self):
        raw = b'{"flavour":"Mint"}'
        self.path.write_bytes(raw)
        link = self.path.with_name('link.json')
        link.symlink_to(self.path)
        read_sizes = []
        original = os.fdopen

        @contextmanager
        def observed(fd, *args, **kwargs):
            with original(fd, *args, **kwargs) as stream:
                read = stream.read
                def record(size):
                    read_sizes.append(size)
                    return read(size)
                with patch.object(stream, 'read', side_effect=record):
                    yield stream

        with patch('apps.native.core.os.fdopen', side_effect=observed):
            self.assertEqual(_read_shell_settings(link), raw)
        self.assertEqual(read_sizes, [len(raw) + 1])

    def test_exact_limit_and_growth_during_read(self):
        raw = b'{}' + b' ' * (SHELL_SETTINGS_LIMIT - 2)
        self.path.write_bytes(raw)
        self.assertEqual(_read_shell_settings(self.path), raw)
        self.path.write_bytes(b'{}')
        original = os.fdopen

        @contextmanager
        def growing(fd, *args, **kwargs):
            with original(fd, *args, **kwargs) as stream:
                read = stream.read
                def change(size):
                    with self.path.open('ab') as writer:
                        writer.write(b' ')
                    return read(size)
                with patch.object(stream, 'read', side_effect=change):
                    yield stream

        with patch('apps.native.core.os.fdopen', side_effect=growing):
            self.assertIsNone(shell_preferences(self.path, strict=True))
        self.assertEqual(self.path.read_bytes(), b'{} ')
        self.assertIsNotNone(shell_preferences(self.path, strict=True))


class NativeReadOwnershipTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / 'input'
        self.raw = b'{"flavour":"Mint"}'
        self.path.write_bytes(self.raw)

    def readers(self):
        return (_read_shell_settings,
                lambda path: _read_shader_file(path, 256)[0],
                lambda path: _read_shader_file(path, 256, digest=True)[0])

    def test_stream_creation_failure_closes_both_descriptors(self):
        for reader in self.readers():
            with self.subTest(reader=reader):
                before = set(os.listdir('/proc/self/fd'))
                leaked = []

                def fail(fd, *args, **kwargs):
                    leaked.append(fd)
                    raise OSError(errno.ENOMEM, 'fixture stream allocation failure')

                try:
                    with patch('apps.native.core.os.fdopen', side_effect=fail):
                        for _ in range(10):
                            with self.assertRaises(OSError):
                                reader(self.path)
                    self.assertEqual(set(os.listdir('/proc/self/fd')), before)
                finally:
                    # Keep a failing regression test from leaking into later tests.
                    for fd in set(leaked):
                        try:
                            os.close(fd)
                        except OSError as error:
                            if error.errno != errno.EBADF:
                                raise
                self.assertEqual(self.path.read_bytes(), self.raw)

    def test_read_failure_after_stream_creation_closes_both_descriptors(self):
        original = os.fdopen
        for reader in self.readers():
            with self.subTest(reader=reader):
                before = set(os.listdir('/proc/self/fd'))

                @contextmanager
                def failing_read(fd, *args, **kwargs):
                    with original(fd, *args, **kwargs) as stream:
                        with patch.object(stream, 'read', side_effect=OSError(errno.EIO, 'fixture')):
                            yield stream

                with patch('apps.native.core.os.fdopen', side_effect=failing_read):
                    with self.assertRaises(OSError):
                        reader(self.path)
                self.assertEqual(set(os.listdir('/proc/self/fd')), before)

    def test_success_and_regular_symlink_preserve_bytes_digest_and_fd_count(self):
        link = self.path.with_name('link')
        link.symlink_to(self.path)
        before = set(os.listdir('/proc/self/fd'))
        for path in (self.path, link):
            self.assertEqual(_read_shell_settings(path), self.raw)
            self.assertEqual(_read_shader_file(path, 256)[0], self.raw)
            self.assertEqual(_read_shader_file(path, 256, digest=True)[0], hashlib.sha256(self.raw).hexdigest())
        self.assertEqual(set(os.listdir('/proc/self/fd')), before)
