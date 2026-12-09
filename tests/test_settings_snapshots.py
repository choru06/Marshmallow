import errno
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

    def test_cli_restore_requires_approval_and_publishes_exact_rollback(self):
        script = Path(snapshots.__file__)
        env = {**os.environ, 'XDG_CONFIG_HOME': str(self.config), 'XDG_RUNTIME_DIR': str(self.runtime)}
        def cli(*args):
            return subprocess.run([sys.executable, '-B', str(script), *args], env=env,
                                  capture_output=True, text=True, timeout=5)
        result = cli('create')
        self.assertEqual(result.returncode, 0, result.stderr)
        name = json.loads(result.stdout)['id']
        original = self.path.read_bytes()
        before = ('{ "schemaVersion": 5, "flavour": "Cream", "memo": "한글", '
                  '"unknown": 0.1234567890123456789 }\n').encode('utf-8')
        self.path.write_bytes(before)
        result = cli('preview', name, 'appearance')
        self.assertEqual(result.returncode, 0, result.stderr)
        token = json.loads(result.stdout)['token']
        self.assertNotEqual(cli('restore', name, 'appearance', '--token', token).returncode, 0)
        self.assertNotEqual(cli('restore', name, 'appearance', '--apply').returncode, 0)
        self.assertEqual(self.path.read_bytes(), before)
        result = cli('restore', name, 'appearance', '--token', token, '--apply')
        self.assertEqual(result.returncode, 0, result.stderr)
        restored = json.loads(result.stdout)
        self.assertEqual(restored['changed'], ['flavour'])
        folder = self.config / snapshots.FOLDER
        self.assertEqual(self.path.read_bytes(), before.replace(b'"Cream"', b'"Mint"', 1))
        self.assertEqual((folder / name).read_bytes(), original)
        self.assertEqual((folder / restored['before']).read_bytes(), before)
        self.assertCountEqual(os.listdir(folder), [name, restored['before']])
        self.assertCountEqual(os.listdir(self.config), [snapshots.SETTINGS, snapshots.FOLDER])

        rollback = cli('preview', restored['before'], 'appearance')
        self.assertEqual(rollback.returncode, 0, rollback.stderr)
        result = cli('restore', restored['before'], 'appearance', '--token',
                     json.loads(rollback.stdout)['token'], '--apply')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.path.read_bytes(), before)

    def test_archive_failure_never_overwrites(self):
        name = self.store.create()
        self.write(dict(self.original, flavour='Cream'))
        preview = self.store.preview(name, ['appearance'])
        before = self.path.read_bytes()
        with patch.object(self.store, '_archive', side_effect=OSError('fixture disk full')):
            with self.assertRaises(OSError):
                self.store.restore(name, ['appearance'], preview['token'])
        self.assertEqual(self.path.read_bytes(), before)

    def test_archive_publishes_pinned_file_and_preserves_swapped_stage(self):
        original = self.path.read_bytes()
        folder = self.config / snapshots.FOLDER
        retired = self.root / 'retired'
        foreign = []
        real_link = os.link

        def swap(*args, **kwargs):
            stage = next(folder.glob('.stage-*'))
            stage.rename(retired)
            stage.write_bytes(b'foreign')
            foreign.append(stage)
            return real_link(*args, **kwargs)

        with patch.object(snapshots.os, 'link', side_effect=swap):
            with self.assertRaises((OSError, ValueError)):
                self.store.create()
        self.assertEqual(foreign[0].read_bytes(), b'foreign')
        self.assertEqual(retired.read_bytes(), original)
        self.assertEqual([p.read_bytes() for p in folder.glob('snap-*.json')], [original])
        self.assertEqual(self.path.read_bytes(), original)

    def test_archive_sync_follows_staging_removal(self):
        folder = self.config / snapshots.FOLDER
        real_sync = os.fsync
        seen = []

        def sync(fd):
            if folder.exists() and os.path.samestat(os.fstat(fd), folder.stat()):
                seen.append(sorted(p.name for p in folder.iterdir()))
            real_sync(fd)

        with patch.object(snapshots.os, 'fsync', side_effect=sync):
            name = self.store.create()
        self.assertEqual(seen, [[name]])
        self.assertEqual((folder / name).read_bytes(), self.path.read_bytes())

    def test_restore_stage_replacement_before_rename_is_not_published_or_deleted(self):
        name = self.store.create()
        self.write(dict(self.original, flavour='Cream'))
        raw = self.path.read_bytes()
        preview = self.store.preview(name, ['appearance'])
        archive = self.store._archive
        foreign = []

        def swap(payload):
            before = archive(payload)
            stage = next(self.config.glob('.stage-*'))
            stage.rename(self.root / 'retired')
            stage.write_bytes(b'foreign')
            foreign.append(stage)
            return before

        with patch.object(self.store, '_archive', side_effect=swap):
            with self.assertRaises((OSError, ValueError)):
                self.store.restore(name, ['appearance'], preview['token'])
        self.assertEqual(self.path.read_bytes(), raw)
        self.assertEqual(foreign[0].read_bytes(), b'foreign')
        self.assertEqual(len(self.store.list()), 2)

    def test_restore_late_replacement_reports_failure_and_retains_backup(self):
        name = self.store.create()
        self.write(dict(self.original, flavour='Cream'))
        raw = self.path.read_bytes()
        preview = self.store.preview(name, ['appearance'])
        real_sync = os.fsync
        replaced = []

        def sync(fd):
            if os.path.samestat(os.fstat(fd), self.config.stat()) and not replaced:
                self.path.rename(self.root / 'retired')
                self.path.write_bytes(b'foreign')
                replaced.append(True)
            real_sync(fd)

        with patch.object(snapshots.os, 'fsync', side_effect=sync):
            with self.assertRaises((OSError, ValueError)):
                self.store.restore(name, ['appearance'], preview['token'])
        self.assertEqual(replaced, [True])
        self.assertEqual(self.path.read_bytes(), b'foreign')
        self.assertEqual(json.loads((self.root / 'retired').read_bytes())['flavour'], 'Mint')
        self.assertIn(raw, [p.read_bytes() for p in (self.config / snapshots.FOLDER).glob('snap-*.json')])

    def test_archive_rejects_replaced_directory_after_sync(self):
        folder = self.config / snapshots.FOLDER
        real_sync = os.fsync
        retired = self.root / 'retired'

        def sync(fd):
            if folder.exists() and not retired.exists() and os.path.samestat(os.fstat(fd), folder.stat()):
                folder.rename(retired)
                folder.mkdir(mode=0o700)
                (folder / 'foreign').write_bytes(b'keep')
            real_sync(fd)

        with patch.object(snapshots.os, 'fsync', side_effect=sync):
            with self.assertRaises((OSError, ValueError)):
                self.store.create()
        self.assertEqual((folder / 'foreign').read_bytes(), b'keep')
        self.assertEqual([p.read_bytes() for p in retired.glob('snap-*.json')], [self.path.read_bytes()])

    def test_read_rejects_name_swap_after_descriptor_check(self):
        original = self.path.read_bytes()
        real_fstat = os.fstat
        identity = self.path.stat()
        checked = []

        def fstat(fd):
            info = real_fstat(fd)
            if os.path.samestat(info, identity):
                checked.append(True)
                if len(checked) == 2:
                    self.path.rename(self.root / 'retired')
                    self.path.write_bytes(b'foreign')
            return info

        with patch.object(snapshots.os, 'fstat', side_effect=fstat):
            with self.assertRaises((OSError, ValueError)):
                snapshots._read(self.store.fd, snapshots.SETTINGS)
        self.assertEqual(self.path.read_bytes(), b'foreign')
        self.assertEqual((self.root / 'retired').read_bytes(), original)

    def test_restore_refuses_backup_changed_after_archive(self):
        name = self.store.create()
        self.write(dict(self.original, flavour='Cream'))
        raw = self.path.read_bytes()
        preview = self.store.preview(name, ['appearance'])
        archive = self.store._archive

        def change(payload):
            result = archive(payload)
            before = next(p for p in (self.config / snapshots.FOLDER).glob('snap-*.json') if p.name != name)
            before.write_bytes(b'foreign')
            return result

        with patch.object(self.store, '_archive', side_effect=change):
            with self.assertRaises((OSError, ValueError)):
                self.store.restore(name, ['appearance'], preview['token'])
        self.assertEqual(self.path.read_bytes(), raw)
        self.assertIn(b'foreign', [p.read_bytes() for p in (self.config / snapshots.FOLDER).glob('snap-*.json')])

    def test_restore_refuses_backup_directory_changed_after_archive(self):
        name = self.store.create()
        self.write(dict(self.original, flavour='Cream'))
        raw = self.path.read_bytes()
        preview = self.store.preview(name, ['appearance'])
        folder = self.config / snapshots.FOLDER
        retired = self.root / 'retired'
        archive = self.store._archive

        def change(payload):
            result = archive(payload)
            folder.rename(retired)
            folder.mkdir(mode=0o700)
            (folder / 'foreign').write_bytes(b'keep')
            return result

        with patch.object(self.store, '_archive', side_effect=change):
            with self.assertRaises((OSError, ValueError)):
                self.store.restore(name, ['appearance'], preview['token'])
        self.assertEqual(self.path.read_bytes(), raw)
        self.assertIn(raw, [p.read_bytes() for p in retired.glob('snap-*.json')])
        self.assertEqual((folder / 'foreign').read_bytes(), b'keep')

    def test_restore_refuses_success_if_backup_changes_during_final_sync(self):
        name = self.store.create()
        self.write(dict(self.original, flavour='Cream'))
        preview = self.store.preview(name, ['appearance'])
        real_sync = os.fsync
        changed = []

        def sync(fd):
            if os.path.samestat(os.fstat(fd), self.config.stat()) and not changed:
                before = next(p for p in (self.config / snapshots.FOLDER).glob('snap-*.json') if p.name != name)
                before.write_bytes(b'foreign')
                changed.append(True)
            real_sync(fd)

        with patch.object(snapshots.os, 'fsync', side_effect=sync):
            with self.assertRaises((OSError, ValueError)):
                self.store.restore(name, ['appearance'], preview['token'])
        self.assertEqual(changed, [True])
        self.assertEqual(json.loads(self.path.read_bytes())['flavour'], 'Mint')
        self.assertIn(b'foreign', [p.read_bytes() for p in (self.config / snapshots.FOLDER).glob('snap-*.json')])

    def test_restore_refuses_success_if_config_moves_during_final_sync(self):
        name = self.store.create()
        self.write(dict(self.original, flavour='Cream'))
        before = self.path.read_bytes()
        preview = self.store.preview(name, ['appearance'])
        real_sync = os.fsync
        retired = self.root / 'retired-config'

        def sync(fd):
            if not retired.exists() and os.path.samestat(os.fstat(fd), self.config.stat()):
                self.config.rename(retired)
                self.config.mkdir(mode=0o700)
                self.path.write_bytes(b'foreign')
            real_sync(fd)

        with patch.object(snapshots.os, 'fsync', side_effect=sync):
            with self.assertRaises((OSError, ValueError)):
                self.store.restore(name, ['appearance'], preview['token'])
        self.assertEqual(self.path.read_bytes(), b'foreign')
        self.assertEqual(json.loads((retired / snapshots.SETTINGS).read_bytes())['flavour'], 'Mint')
        self.assertIn(before, [entry.read_bytes() for entry in (retired / snapshots.FOLDER).glob('snap-*.json')])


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
                observed_fds = []

                @contextmanager
                def observe(number, mode, *, closefd=True):
                    self.assertFalse(closefd, "the production reader owns the descriptor")
                    observed_fds.append(number)
                    with fdopen(number, mode, closefd=closefd) as stream:
                        with patch.object(stream, 'read', wraps=stream.read) as read:
                            yield stream
                            requests.extend(call.args[0] for call in read.call_args_list)

                with patch.object(snapshots.os, 'fdopen', side_effect=observe):
                    self.assertEqual(snapshots._read(fd, path.name, private=True)[0], data)
                self.assertEqual(requests, [len(data) + 1])
                self.assertEqual(len(observed_fds), 1)
                with self.assertRaises(OSError) as closed:
                    os.fstat(observed_fds[0])
                self.assertEqual(closed.exception.errno, errno.EBADF)
                fstat = os.fstat
                stat = os.stat

                def underreported(info):
                    return SimpleNamespace(st_mode=info.st_mode, st_uid=info.st_uid, st_size=0,
                                           st_dev=info.st_dev, st_ino=info.st_ino,
                                           st_mtime_ns=info.st_mtime_ns, st_ctime_ns=info.st_ctime_ns)

                # Model the same underestimated size through both lookup paths.
                with (patch.object(snapshots.os, 'fstat', side_effect=lambda fd: underreported(fstat(fd))),
                      patch.object(snapshots.os, 'stat',
                                   side_effect=lambda *args, **kwargs: underreported(stat(*args, **kwargs)))):
                    with patch.object(snapshots, 'LIMIT', len(data)):
                        self.assertEqual(snapshots._read(fd, path.name)[0], data)
                    with patch.object(snapshots, 'LIMIT', len(data) - 1):
                        with self.assertRaisesRegex(ValueError, 'settings changed during read'):
                            snapshots._read(fd, path.name)
                with patch.object(snapshots, 'LIMIT', len(data) - 1):
                    with self.assertRaisesRegex(ValueError, 'unsafe settings file'):
                        snapshots._read(fd, path.name)

                @contextmanager
                def mutate(number, mode, *, closefd=True):
                    self.assertFalse(closefd)
                    observed_fds.append(number)
                    with fdopen(number, mode, closefd=closefd) as stream:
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
                self.assertEqual(len(observed_fds), 2)
                with self.assertRaises(OSError) as closed:
                    os.fstat(observed_fds[-1])
                self.assertEqual(closed.exception.errno, errno.EBADF)
            finally:
                os.close(fd)



class PinnedReadTests(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        self.fd = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY)
        self.addCleanup(os.close, self.fd)
        self.path = self.root/'data'
        self.real = os.open

    def test_no_read_open_special(self):
        for kind in ('fifo','symlink','directory'):
            with self.subTest(kind=kind):
                if kind == 'fifo':
                    os.mkfifo(self.path)
                elif kind == 'directory':
                    self.path.mkdir()
                else:
                    self.path.symlink_to('/dev/null')
                calls = []
                def trace(path, flags, *args, **kwargs):
                    if not flags & os.O_PATH:
                        calls.append(path)
                    return self.real(path, flags, *args, **kwargs)
                with patch.object(os,'open',side_effect=trace), self.assertRaises(ValueError):
                    snapshots._read(self.fd,'data')
                self.assertEqual(calls,[])
                if kind == 'directory':
                    self.path.rmdir()
                else:
                    self.path.unlink()

    def test_swap_before_read_open(self):
        self.path.write_bytes(b'original')
        self.path.chmod(0o600)
        opened = []
        def trace(path, flags, *args, **kwargs):
            if str(path).startswith('/proc/self/fd/'):
                self.path.rename(self.root/'retired')
                self.path.write_bytes(b'foreign')
                self.path.chmod(0o600)
                fd = self.real(path,flags,*args,**kwargs)
                opened.append(os.fstat(fd).st_ino)
                return fd
            return self.real(path,flags,*args,**kwargs)
        before = set(os.listdir('/proc/self/fd'))
        with patch.object(os,'open',side_effect=trace), self.assertRaisesRegex(ValueError,'changed'):
            snapshots._read(self.fd,'data')
        self.assertEqual(opened,[(self.root/'retired').stat().st_ino])
        self.assertEqual(set(os.listdir('/proc/self/fd')),before)

    def test_exact_limit_and_modes(self):
        raw = b'x'*snapshots.LIMIT
        self.path.write_bytes(raw)
        self.path.chmod(0o600)
        self.assertEqual(snapshots._read(self.fd,'data',private=True),(raw,snapshots._stamp(self.path.stat())))
        self.path.chmod(0o644)
        self.assertEqual(snapshots._read(self.fd,'data'),(raw,snapshots._stamp(self.path.stat())))
        with self.assertRaises(ValueError):
            snapshots._read(self.fd,'data',private=True)
        self.path.write_bytes(raw+b'x')
        self.path.chmod(0o600)
        with self.assertRaises(ValueError):
            snapshots._read(self.fd,'data')

    def test_read_open_failure_closes_pin(self):
        self.path.write_bytes(b'old')
        self.path.chmod(0o600)
        before = set(os.listdir('/proc/self/fd'))
        def trace(path,flags,*args,**kwargs):
            if str(path).startswith('/proc/self/fd/'):
                raise PermissionError('fixture')
            return self.real(path,flags,*args,**kwargs)
        with patch.object(os,'open',side_effect=trace), self.assertRaises(PermissionError):
            snapshots._read(self.fd,'data')
        self.assertEqual(set(os.listdir('/proc/self/fd')),before)


if __name__ == '__main__':
    unittest.main()
