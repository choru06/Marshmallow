import hashlib
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import touch_rollback as rollback


def signature(path):
    if path.is_symlink():
        raise ValueError('symlink')
    if not path.is_dir():
        raise ValueError('not directory')
    files = sorted(path.rglob('*'))
    if any(p.is_symlink() or not (p.is_dir() or p.is_file()) for p in files):
        raise ValueError('unsafe file')
    return {'contents': {p.relative_to(path).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                         for p in files if p.is_file()},
            'modes': {'.': path.stat().st_mode & 0o7777, **{p.relative_to(path).as_posix(): p.stat().st_mode & 0o7777 for p in files}}}


class RollbackTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        base = root / 'data' / 'marshmallow-standalone'
        bundle = base / '0.1.0'
        bundle.mkdir(parents=True)
        self.layout = SimpleNamespace(standalone=True, base=base, bundle=bundle,
                                      config=root / 'config', journal=base / 'journal', receipt=base / 'receipt')
        self.api = SimpleNamespace(VERSION='0.1.0', present=lambda p: p.exists() or p.is_symlink(),
                                   check_parent=Mock(), recorded=lambda x: x, signature=signature,
                                   valid_item=lambda x: isinstance(x, dict) and set(x) == {'contents', 'modes'},
                                   source_item=signature, check_shell_stopped=Mock(),
                                   require_distribution=Mock(), flush_stores=Mock(), sync_directory=Mock(),
                                   ConfigurationMismatch=type('ConfigurationMismatch', (ValueError,), {}),
                                   DamagedJournal=type('DamagedJournal', (ValueError,), {}))
        self.api.write_synced = lambda p, data: p.write_bytes(data)
        self.api.move_new = self.move_new
        self.api.load_receipt = self.load_receipt
        self.api.receipt_drift = lambda layout, units: {}
        self.api.recover = Mock(return_value=None)
        self.api.transact = Mock()
        self.payload = bundle / 'app'
        self.install('old')

    def move_new(self, source, dest):
        if dest.exists() or dest.is_symlink():
            raise FileExistsError(dest)
        source.rename(dest)

    def install(self, text):
        self.payload.write_text(text)
        self.units = {'bundle': signature(self.layout.bundle), 'task-manager': {'fixture': True}}
        self.layout.receipt.write_text(json.dumps(self.units))

    def load_receipt(self, layout):
        if not layout.receipt.exists():
            return {}, None
        if self.units['bundle'] != signature(layout.bundle):
            raise ValueError('drift')
        return self.units, layout.receipt.read_bytes()

    def test_checkpoint_preview_and_no_replace(self):
        preview = rollback.checkpoint(self.api, self.layout, apply=False)
        self.assertEqual(preview['state'], 'ready')
        self.assertFalse(rollback.target(self.layout).exists())
        rollback.checkpoint(self.api, self.layout, apply=True)
        self.api.flush_stores.assert_called_once_with(self.layout, set())
        path = rollback.target(self.layout)
        self.assertEqual((path / 'bundle/app').read_text(), 'old')
        self.assertEqual(path.stat().st_mode & 0o777, 0o700)
        self.assertEqual((path / 'manifest.json').stat().st_mode & 0o777, 0o600)
        self.install('new')
        with self.assertRaises(ValueError):
            rollback.checkpoint(self.api, self.layout, apply=True)
        self.assertEqual((path / 'bundle/app').read_text(), 'old')

    def test_rollback_token_and_bundle_only_transaction(self):
        rollback.checkpoint(self.api, self.layout, apply=True)
        self.install('new')
        preview = rollback.rollback(self.api, self.layout, apply=False)
        self.assertEqual(preview['state'], 'ready')
        self.api.transact.assert_not_called()
        with self.assertRaises(ValueError):
            rollback.rollback(self.api, self.layout, apply=True, token='0'*64)
        rollback.rollback(self.api, self.layout, apply=True, token=preview['token'])
        layout, added, removed, units, raw = self.api.transact.call_args.args
        self.assertEqual(set(added), {'bundle'})
        self.assertEqual(removed, ['bundle'])
        self.assertIn('task-manager', units)
        self.assertEqual(self.payload.read_text(), 'new')  # fixture does not perform transaction
        self.assertTrue(rollback.target(self.layout).exists())

    def test_stale_and_modified_checkpoint_rejected(self):
        rollback.checkpoint(self.api, self.layout, apply=True)
        self.install('new')
        token = rollback.rollback(self.api, self.layout, apply=False)['token']
        self.install('newer')
        with self.assertRaises(ValueError):
            rollback.rollback(self.api, self.layout, apply=True, token=token)
        (rollback.target(self.layout) / 'bundle/app').write_text('tampered')
        with self.assertRaises(ValueError):
            rollback.rollback(self.api, self.layout, apply=False)
        self.api.transact.assert_not_called()

    def test_pending_journal_has_priority(self):
        self.layout.journal.touch()
        self.api.recover.return_value = {'committed': False, 'steps': [{'key': 'bundle'}]}
        status = rollback.diagnose(self.api, self.layout)
        self.assertEqual(status['journal'], 'interrupted')
        self.assertEqual(status['next'], 'recover')
        self.assertEqual(status['checkpoint'], 'unverified')
        with self.assertRaises(ValueError):
            rollback.checkpoint(self.api, self.layout, apply=True)
        with self.assertRaises(ValueError):
            rollback.rollback(self.api, self.layout, apply=True, token='0'*64)
        self.api.transact.assert_not_called()

    def test_damaged_and_committed_journal(self):
        self.layout.journal.touch()
        self.api.recover.side_effect = self.api.DamagedJournal('private path')
        self.assertEqual(rollback.diagnose(self.api, self.layout)['journal'], 'invalid')
        self.api.recover.side_effect = None
        self.api.recover.return_value = {'committed': True, 'steps': []}
        self.assertEqual(rollback.diagnose(self.api, self.layout)['journal'], 'cleanup')

    def test_shell_guard_and_copy_failure(self):
        self.api.check_shell_stopped.side_effect = ValueError('running')
        with self.assertRaises(ValueError):
            rollback.checkpoint(self.api, self.layout, apply=True)
        self.assertFalse(rollback.target(self.layout).exists())
        self.api.check_shell_stopped.side_effect = None
        self.api.flush_stores.side_effect = OSError('disk full')
        with self.assertRaises(OSError):
            rollback.checkpoint(self.api, self.layout, apply=True)
        self.assertFalse(rollback.target(self.layout).exists())
        self.assertEqual(self.payload.read_text(), 'old')

    def test_drift_and_identical(self):
        rollback.checkpoint(self.api, self.layout, apply=True)
        self.assertEqual(rollback.rollback(self.api, self.layout, apply=False)['state'], 'unchanged')
        self.payload.write_text('user change')
        self.assertEqual(rollback.diagnose(self.api, self.layout)['installation'], 'invalid')
        with self.assertRaises(ValueError):
            rollback.rollback(self.api, self.layout, apply=False)

    def test_symlink_checkpoint_refused(self):
        target = rollback.target(self.layout)
        target.symlink_to(self.layout.bundle)
        self.assertEqual(rollback.diagnose(self.api, self.layout)['checkpoint'], 'invalid')
        with self.assertRaises(ValueError):
            rollback.checkpoint(self.api, self.layout, apply=True)


    def assert_changed_staged_data_rejected(self, relative):
        def mutate(*_):
            stage = next(self.layout.base.glob('.rollback-stage-*'))
            (stage / relative).write_text('changed')
        self.api.flush_stores.side_effect = mutate
        with self.assertRaises(ValueError):
            rollback.checkpoint(self.api, self.layout, apply=True)
        self.assertFalse(rollback.target(self.layout).exists())
        self.assertEqual(list(self.layout.base.glob('.rollback-stage-*')), [])
        self.assertEqual(self.payload.read_text(), 'old')

    def test_checkpoint_refuses_changed_staged_bundle(self):
        self.assert_changed_staged_data_rejected('bundle/app')

    def test_checkpoint_refuses_changed_staged_manifest(self):
        self.assert_changed_staged_data_rejected('manifest.json')

    def test_checkpoint_preserves_replaced_staging_directory(self):
        displaced = self.layout.base / 'displaced'
        replacements = []
        def replace(*_):
            stage = next(self.layout.base.glob('.rollback-stage-*'))
            stage.rename(displaced)
            stage.mkdir(mode=0o700)
            marker = stage / 'unrelated'
            marker.write_text('keep')
            replacements.append(marker)
        self.api.flush_stores.side_effect = replace
        with self.assertRaises(ValueError):
            rollback.checkpoint(self.api, self.layout, apply=True)
        self.assertFalse(rollback.target(self.layout).exists())
        self.assertEqual(replacements[0].read_text(), 'keep')
        self.assertEqual((displaced / 'bundle/app').read_text(), 'old')

    def test_checkpoint_checks_published_data_after_sync(self):
        path = rollback.target(self.layout)
        def mutate(_):
            (path / 'bundle/app').write_text('changed')
        self.api.sync_directory.side_effect = mutate
        with self.assertRaises(ValueError):
            rollback.checkpoint(self.api, self.layout, apply=True)
        self.assertEqual((path / 'bundle/app').read_text(), 'changed')
        self.assertEqual(self.payload.read_text(), 'old')

    def test_checkpoint_never_removes_reused_stage_after_publication(self):
        replacements = []
        def move(source, dest):
            self.move_new(source, dest)
            source.mkdir(mode=0o700)
            marker = source / 'unrelated'
            marker.write_text('keep')
            replacements.append(marker)
        self.api.move_new = move
        self.assertEqual(rollback.checkpoint(self.api, self.layout, apply=True)['state'], 'created')
        self.assertEqual(replacements[0].read_text(), 'keep')
        self.assertEqual((rollback.target(self.layout) / 'bundle/app').read_text(), 'old')


if __name__ == '__main__':
    unittest.main()
