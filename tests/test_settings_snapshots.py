import json
import os
from pathlib import Path
import sys
import socket
import subprocess
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'companion-shell/standalone'))
import settings_snapshots as snapshots
import session_start_guard as guard
from session_start_guard import settings_lock


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.config = self.root / 'config'
        self.runtime = self.root / 'runtime'
        self.config.mkdir(mode=0o700)
        self.runtime.mkdir(mode=0o700)
        self.path = self.config / snapshots.SETTINGS
        self.original = {'schemaVersion': 5, 'flavour': 'Mint', 'textScale': 1.1,
                         'reducedMotion': True, 'memo': 'old', 'lockProvider': 'native'}
        self.write(self.original)
        self.store = snapshots.Store(self.config, self.runtime)
        self.addCleanup(self.store.close)

    def write(self, value):
        self.path.write_text(json.dumps(value), encoding='utf-8')

    def test_create_and_list_private(self):
        self.assertEqual(self.store.list(), [])
        self.assertFalse((self.config / snapshots.FOLDER).exists())
        name = self.store.create()
        path = self.config / snapshots.FOLDER / name
        self.assertEqual(path.read_bytes(), self.path.read_bytes())
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(path.parent.stat().st_mode & 0o777, 0o700)
        self.assertEqual([row['id'] for row in self.store.list()], [name])

    def test_selective_restore_and_exact_before_copy(self):
        name = self.store.create()
        self.write(dict(self.original, flavour='Cream', textScale=1.2, reducedMotion=False,
                        memo='new', lockProvider='swaylock', futureField={'a': 1}))
        before = self.path.read_bytes()
        preview = self.store.preview(name, ['appearance'])
        self.assertEqual(preview['changed'], ['flavour'])
        self.assertEqual(self.path.read_bytes(), before)
        result = self.store.restore(name, ['appearance'], preview['token'])
        value = json.loads(self.path.read_bytes())
        self.assertEqual(value, dict(json.loads(before), flavour='Mint'))
        self.assertEqual((self.config / snapshots.FOLDER / result['before']).read_bytes(), before)
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)

    def test_stale_token_and_group_mismatch(self):
        name = self.store.create()
        self.write(dict(self.original, flavour='Cream'))
        preview = self.store.preview(name, ['appearance'])
        with self.assertRaises(ValueError):
            self.store.restore(name, ['accessibility'], preview['token'])
        self.write(dict(self.original, flavour='Lavender'))
        with self.assertRaises(ValueError):
            self.store.restore(name, ['appearance'], preview['token'])
        self.assertEqual(len(self.store.list()), 1)
        self.assertEqual(json.loads(self.path.read_bytes())['flavour'], 'Lavender')

    def test_invalid_json_and_schema_refused(self):
        for raw in (b'{', b'{"schemaVersion":6}', b'{"schemaVersion":true}',
                    b'{"schemaVersion":5,"memo":1,"memo":2}', b'{"schemaVersion":5,"x":1e999}'):
            self.path.write_bytes(raw)
            with self.assertRaises(ValueError):
                self.store.create()
        self.assertEqual(self.store.list(), [])

    def test_invalid_selected_value_refused(self):
        self.write(dict(self.original, textScale=100))
        name = self.store.create()
        self.write(self.original)
        with self.assertRaises(ValueError):
            self.store.preview(name, ['accessibility'])

    def test_symlink_and_path_traversal_refused(self):
        name = self.store.create()
        target = self.config / snapshots.FOLDER / name
        target.unlink()
        target.symlink_to(self.path)
        for invalid in (name, '../marshmallow-touch.json'):
            with self.assertRaises((OSError, ValueError)):
                self.store.preview(invalid, ['appearance'])
        self.assertEqual(json.loads(self.path.read_bytes()), self.original)

    def test_shared_shell_lock_blocks_mutations(self):
        name = self.store.create()
        self.write(dict(self.original, flavour='Cream'))
        preview = self.store.preview(name, ['appearance'])
        with settings_lock(self.runtime, exclusive=False):
            with self.assertRaises(BlockingIOError):
                self.store.create()
            with self.assertRaises(BlockingIOError):
                self.store.restore(name, ['appearance'], preview['token'])
        self.assertEqual(len(self.store.list()), 1)

    def test_noop_and_capacity(self):
        name = self.store.create()
        preview = self.store.preview(name, ['appearance'])
        self.assertEqual(self.store.restore(name, ['appearance'], preview['token'])['before'], None)
        self.write(dict(self.original, flavour='Cream'))
        preview = self.store.preview(name, ['appearance'])
        with patch.object(snapshots, 'MAX_SNAPSHOTS', 1):
            with self.assertRaises(ValueError):
                self.store.restore(name, ['appearance'], preview['token'])
        self.assertEqual(json.loads(self.path.read_bytes())['flavour'], 'Cream')
        self.assertEqual(len(self.store.list()), 1)

    def test_exclusive_lock_blocks_guarded_start(self):
        display = self.runtime / 'wayland-0'
        with socket.socket(socket.AF_UNIX) as sock:
            sock.bind(str(display))
            with settings_lock(self.runtime, exclusive=True):
                with patch.object(guard, '_child') as child:
                    self.assertEqual(guard.run(self.runtime, guard.session_key(display), ['fixture']), guard.BUSY)
                    child.assert_not_called()

    def assert_noop_preserves(self, name, raw):
        self.path.write_bytes(raw)
        before = snapshots._stamp(self.path.stat())
        with patch.object(snapshots, '_stage') as stage:
            preview = self.store.preview(name, ['appearance'])
            self.assertEqual(preview['changed'], [])
            self.assertEqual(self.store.restore(name, ['appearance'], preview['token']),
                             {'changed': [], 'before': None})
            stage.assert_not_called()
        self.assertEqual(self.path.read_bytes(), raw)
        self.assertEqual(snapshots._stamp(self.path.stat()), before)
        self.assertEqual(len(self.store.list()), 1)

    def test_noop_preserves_untouched_precision_and_identity(self):
        name = self.store.create()
        raw = b'{"schemaVersion":5,"flavour":"Mint","unknown":0.1234567890123456789}'
        self.assert_noop_preserves(name, raw)

    def test_noop_preserves_large_valid_unicode_settings(self):
        name = self.store.create()
        raw = json.dumps(dict(self.original, memo='한' * 700000), ensure_ascii=False).encode('utf-8')
        self.assertLess(len(raw), snapshots.LIMIT)
        self.assertGreater(len(json.dumps(json.loads(raw), ensure_ascii=True).encode('ascii')), snapshots.LIMIT)
        self.assert_noop_preserves(name, raw)
        changed = raw.replace(b'"Mint"', b'"Cream"', 1)
        self.path.write_bytes(changed)
        preview = self.store.preview(name, ['appearance'])
        self.assertEqual(preview['changed'], ['flavour'])
        self.assertEqual(self.path.read_bytes(), changed)
        result = self.store.restore(name, ['appearance'], preview['token'])
        self.assertEqual(self.path.read_bytes(), raw)
        self.assertEqual((self.config / snapshots.FOLDER / result['before']).read_bytes(), changed)

    def test_noop_still_rejects_stale_token_and_invalid_selected_values(self):
        name = self.store.create()
        preview = self.store.preview(name, ['appearance'])
        self.write(dict(self.original, memo='unrelated edit'))
        before = self.path.read_bytes()
        with self.assertRaisesRegex(ValueError, 'stale'):
            self.store.restore(name, ['appearance'], preview['token'])
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(len(self.store.list()), 1)
        self.write(dict(self.original, textScale=100))
        invalid = self.store.create()
        with self.assertRaisesRegex(ValueError, 'invalid selected field'):
            self.store.preview(invalid, ['accessibility'])

    def test_restore_preserves_untouched_precision_and_format(self):
        name = self.store.create()
        raw = (b' \n{ "schemaVersion":5, "fl\\u0061vour" : "Cream",\n'
               b' "unknown": [0.1234567890123456789, -0.0, 1e-999, '
               b'{"flavour":"Cream","memo":"} , \\""}], "memo":"\\ud800" }\r\n')
        self.path.write_bytes(raw)
        preview = self.store.preview(name, ['appearance'])
        self.assertEqual(preview['changed'], ['flavour'])
        self.assertEqual(self.path.read_bytes(), raw)
        result = self.store.restore(name, ['appearance'], preview['token'])
        self.assertEqual(self.path.read_bytes(), raw.replace(b'"Cream"', b'"Mint"', 1))
        self.assertEqual((self.config / snapshots.FOLDER / result['before']).read_bytes(), raw)

    def test_restore_inserts_missing_fields_without_rewriting_existing_values(self):
        name = self.store.create()
        raw = b'{"schemaVersion":5, "memo": {"flavour":"Cream"} \n}\n'
        self.path.write_bytes(raw)
        preview = self.store.preview(name, ['appearance', 'accessibility'])
        self.assertEqual(preview['changed'], ['flavour', 'textScale'])
        result = self.store.restore(name, ['appearance', 'accessibility'], preview['token'])
        self.assertEqual(self.path.read_bytes(),
                         b'{"schemaVersion":5, "memo": {"flavour":"Cream"}, "flavour": "Mint", "textScale": 1.1 \n}\n')
        self.assertEqual((self.config / snapshots.FOLDER / result['before']).read_bytes(), raw)

    def test_restore_multiple_existing_and_missing_fields_in_one_pass(self):
        name = self.store.create()
        raw = b'{"schemaVersion":5, "flavour":"Cream", "memo":"kept", "reducedMotion":false}'
        self.path.write_bytes(raw)
        groups = ['appearance', 'accessibility', 'graphics']
        preview = self.store.preview(name, groups)
        self.assertEqual(preview['changed'], ['flavour', 'reducedMotion', 'textScale'])
        result = self.store.restore(name, groups, preview['token'])
        self.assertEqual(self.path.read_bytes(),
                         b'{"schemaVersion":5, "flavour":"Mint", "memo":"kept", "reducedMotion":true, "textScale": 1.1}')
        self.assertEqual((self.config / snapshots.FOLDER / result['before']).read_bytes(), raw)

    def test_restore_rejects_actual_size_growth_beyond_limit(self):
        self.write(dict(self.original, flavour='Strawberry'))
        name = self.store.create()
        prefix = b'{"schemaVersion":5,"flavour":"Mint","memo":"'
        raw = prefix + b'a' * (snapshots.LIMIT - len(prefix) - 2) + b'"}'
        self.assertEqual(len(raw), snapshots.LIMIT)
        self.path.write_bytes(raw)
        with self.assertRaisesRegex(ValueError, 'size outside limit'):
            self.store.preview(name, ['appearance'])
        self.assertEqual(self.path.read_bytes(), raw)
        self.assertEqual(len(self.store.list()), 1)

    def test_missing_field_and_escaped_key_preserve_nested_values(self):
        name = self.store.create()
        raw = br' { "schemaVersion":5, "fl\u0061vour" : "Cream", "unknown":{"flavour":"Cream","list":[1e-400, "}", ","]} } ' + b'\n'
        self.path.write_bytes(raw)
        preview = self.store.preview(name, ['appearance', 'accessibility', 'graphics'])
        self.assertEqual(preview['changed'], ['flavour', 'reducedMotion', 'textScale'])
        self.store.restore(name, ['appearance', 'accessibility', 'graphics'], preview['token'])
        expected = raw.replace(b'"Cream"', b'"Mint"', 1).replace(
            b'} } ', b'}, "reducedMotion": true, "textScale": 1.1 } ')
        self.assertEqual(self.path.read_bytes(), expected)

    def test_multiple_existing_fields_preserve_interleaved_bytes(self):
        name = self.store.create()
        raw = ('{\n  "schemaVersion":5, "textScale":1.2,\n'
               '  "memo":"한글, }", "flavour":"Cream",\n'
               '  "unknown":0.1234567890123456789, "reducedMotion":false\n}\n').encode('utf-8')
        self.path.write_bytes(raw)
        groups = ['appearance', 'accessibility', 'graphics']
        preview = self.store.preview(name, groups)
        self.assertEqual(preview['changed'], ['flavour', 'reducedMotion', 'textScale'])
        result = self.store.restore(name, groups, preview['token'])
        expected = raw.replace(b'1.2,', b'1.1,', 1).replace(b'"Cream"', b'"Mint"', 1).replace(b'false', b'true', 1)
        self.assertEqual(self.path.read_bytes(), expected)
        self.assertEqual((self.config / snapshots.FOLDER / result['before']).read_bytes(), raw)

    def test_restore_output_at_size_limit(self):
        self.write(dict(self.original, flavour='Cream'))
        name = self.store.create()
        raw = b'{"schemaVersion":5,"flavour":"Mint","memo":""}'
        raw = raw[:-2] + b'a' * (snapshots.LIMIT - 1 - len(raw)) + raw[-2:]
        self.path.write_bytes(raw)
        preview = self.store.preview(name, ['appearance'])
        self.assertEqual(preview['changed'], ['flavour'])
        result = self.store.restore(name, ['appearance'], preview['token'])
        expected = raw.replace(b'"Mint"', b'"Cream"', 1)
        self.assertEqual(len(expected), snapshots.LIMIT)
        self.assertEqual(self.path.read_bytes(), expected)
        self.assertEqual((self.config / snapshots.FOLDER / result['before']).read_bytes(), raw)

    def test_restore_output_over_size_limit_preserves_original(self):
        self.write(dict(self.original, flavour='Lavender'))
        name = self.store.create()
        raw = b'{"schemaVersion":5,"flavour":"Mint","memo":""}'
        raw = raw[:-2] + b'a' * (snapshots.LIMIT - len(raw)) + raw[-2:]
        self.path.write_bytes(raw)
        stamp = snapshots._stamp(self.path.stat())
        with self.assertRaisesRegex(ValueError, 'size outside limit'):
            self.store.preview(name, ['appearance'])
        with self.assertRaisesRegex(ValueError, 'size outside limit'):
            self.store.restore(name, ['appearance'], '0' * 64)
        self.assertEqual(self.path.read_bytes(), raw)
        self.assertEqual(snapshots._stamp(self.path.stat()), stamp)
        self.assertEqual([row['id'] for row in self.store.list()], [name])

    def test_cli_requires_apply_and_token(self):
        script = Path(snapshots.__file__)
        env = {**os.environ, 'XDG_CONFIG_HOME': str(self.config), 'XDG_RUNTIME_DIR': str(self.runtime)}
        def cli(*args):
            return subprocess.run([sys.executable, '-B', str(script), *args], env=env,
                                  capture_output=True, text=True, timeout=5)
        result = cli('create')
        self.assertEqual(result.returncode, 0, result.stderr)
        name = json.loads(result.stdout)['id']
        self.write(dict(self.original, flavour='Cream'))
        result = cli('preview', name, 'appearance')
        self.assertEqual(result.returncode, 0, result.stderr)
        token = json.loads(result.stdout)['token']
        self.assertNotEqual(cli('restore', name, 'appearance', '--token', token).returncode, 0)
        result = cli('restore', name, 'appearance', '--token', token, '--apply')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(self.path.read_bytes())['flavour'], 'Mint')

    def test_archive_failure_never_overwrites(self):
        name = self.store.create()
        self.write(dict(self.original, flavour='Cream'))
        preview = self.store.preview(name, ['appearance'])
        before = self.path.read_bytes()
        with patch.object(self.store, '_archive', side_effect=OSError('fixture disk full')):
            with self.assertRaises(OSError):
                self.store.restore(name, ['appearance'], preview['token'])
        self.assertEqual(self.path.read_bytes(), before)



class SnapshotReadAllocationTests(unittest.TestCase):
    def test_size_hint_preserves_underreported_reads_and_change_detection(self):
        from contextlib import contextmanager
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            path = folder / 'settings.json'
            data = b'{"schemaVersion":5}'
            path.write_bytes(data)
            path.chmod(0o600)
            fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
            try:
                fdopen = os.fdopen
                requests = []

                @contextmanager
                def observe(number, mode):
                    with fdopen(number, mode) as stream:
                        with patch.object(stream, 'read', wraps=stream.read) as read:
                            yield stream
                            requests.extend(call.args[0] for call in read.call_args_list)

                with patch.object(snapshots.os, 'fdopen', side_effect=observe):
                    self.assertEqual(snapshots._read(fd, path.name, private=True)[0], data)
                self.assertEqual(requests, [len(data) + 1])
                fstat = os.fstat

                def underreported(number):
                    info = fstat(number)
                    return SimpleNamespace(st_mode=info.st_mode, st_uid=info.st_uid, st_size=0,
                                           st_dev=info.st_dev, st_ino=info.st_ino,
                                           st_mtime_ns=info.st_mtime_ns, st_ctime_ns=info.st_ctime_ns)

                with patch.object(snapshots.os, 'fstat', side_effect=underreported):
                    with patch.object(snapshots, 'LIMIT', len(data)):
                        self.assertEqual(snapshots._read(fd, path.name)[0], data)
                    with patch.object(snapshots, 'LIMIT', len(data) - 1):
                        with self.assertRaisesRegex(ValueError, 'settings changed during read'):
                            snapshots._read(fd, path.name)
                with patch.object(snapshots, 'LIMIT', len(data) - 1):
                    with self.assertRaisesRegex(ValueError, 'unsafe settings file'):
                        snapshots._read(fd, path.name)

                @contextmanager
                def mutate(number, mode):
                    with fdopen(number, mode) as stream:
                        read = stream.read
                        def change(size):
                            result = read(size)
                            path.write_bytes(data + b' ')
                            return result
                        with patch.object(stream, 'read', side_effect=change):
                            yield stream

                with patch.object(snapshots.os, 'fdopen', side_effect=mutate):
                    with self.assertRaisesRegex(ValueError, 'settings changed during read'):
                        snapshots._read(fd, path.name)
            finally:
                os.close(fd)


if __name__ == '__main__':
    unittest.main()
