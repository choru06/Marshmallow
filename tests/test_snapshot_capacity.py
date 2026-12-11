"""Recovery snapshots must remain discoverable at every publication boundary."""
from contextlib import contextmanager
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'companion-shell/standalone'))
import settings_snapshots as snapshots


class SnapshotCapacityTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.config = root / 'config'
        self.runtime = root / 'runtime'
        self.config.mkdir(mode=0o700)
        self.runtime.mkdir(mode=0o700)
        self.folder = self.config / snapshots.FOLDER
        self.folder.mkdir(mode=0o700)
        self.path = self.config / snapshots.SETTINGS
        self.path.write_bytes(b'{"schemaVersion":5,"flavour":"Mint"}')
        self.store = snapshots.Store(self.config, self.runtime)
        self.addCleanup(self.store.close)

    def fill(self, count):
        for i in range(count):
            (self.folder / f'foreign-{i}').write_bytes(b'keep')

    def test_full_directory_refuses_create_without_hiding_existing_snapshots(self):
        name = self.store.create()
        self.fill(255)
        before = self.store.list()
        with self.assertRaisesRegex(ValueError, 'directory entry limit'):
            self.store.create()
        self.assertEqual(self.store.list(), before)
        self.assertEqual([row['id'] for row in before], [name])
        self.assertEqual(len(list(self.folder.iterdir())), 256)
        self.assertEqual((self.folder / 'foreign-0').read_bytes(), b'keep')

    def test_restore_refuses_when_rollback_cannot_be_listed(self):
        name = self.store.create()
        self.fill(255)
        self.path.write_bytes(b'{"schemaVersion":5,"flavour":"Cream"}')
        before = self.path.read_bytes()
        plan = self.store.preview(name, ['appearance'])
        with self.assertRaisesRegex(ValueError, 'directory entry limit'):
            self.store.restore(name, ['appearance'], plan['token'])
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual([row['id'] for row in self.store.list()], [name])
        self.assertEqual(list(self.config.glob('.stage-*')), [])

    def test_two_slots_keep_link_and_stage_discoverable(self):
        self.fill(254)
        real_link = os.link
        observed = []

        def link(*args, **kwargs):
            real_link(*args, **kwargs)
            observed.append(len(list(self.folder.iterdir())))
            self.assertEqual(len(self.store.list()), 1)

        with patch.object(snapshots.os, 'link', side_effect=link):
            name = self.store.create()
        self.assertEqual(observed, [256])
        self.assertEqual(len(list(self.folder.iterdir())), 255)
        self.assertEqual([row['id'] for row in self.store.list()], [name])
        with self.assertRaisesRegex(ValueError, 'directory entry limit'):
            self.store.create()
        self.assertEqual(len(list(self.folder.iterdir())), 255)

    def test_foreign_growth_during_staging_is_rejected_before_link(self):
        self.fill(254)
        real_stage = snapshots._stage

        @contextmanager
        def grow(folder, raw):
            with real_stage(folder, raw) as result:
                (self.folder / 'concurrent').write_bytes(b'keep')
                yield result

        with patch.object(snapshots, '_stage', side_effect=grow), \
                patch.object(snapshots.os, 'link', wraps=os.link) as link:
            with self.assertRaisesRegex(ValueError, 'directory entry limit'):
                self.store.create()
            link.assert_not_called()
        self.assertEqual(self.store.list(), [])
        self.assertEqual(len(list(self.folder.iterdir())), 255)
        self.assertEqual((self.folder / 'concurrent').read_bytes(), b'keep')

    def test_growth_after_archive_blocks_settings_replacement(self):
        name = self.store.create()
        self.fill(253)
        self.path.write_bytes(b'{"schemaVersion":5,"flavour":"Cream"}')
        before = self.path.read_bytes()
        plan = self.store.preview(name, ['appearance'])
        real_archive = self.store._archive

        def grow(raw):
            result = real_archive(raw)
            (self.folder / 'concurrent-1').write_bytes(b'keep')
            (self.folder / 'concurrent-2').write_bytes(b'keep')
            return result

        with patch.object(self.store, '_archive', side_effect=grow):
            with self.assertRaisesRegex(ValueError, 'directory entry limit'):
                self.store.restore(name, ['appearance'], plan['token'])
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(list(self.config.glob('.stage-*')), [])
        self.assertEqual((self.folder / 'concurrent-1').read_bytes(), b'keep')
        (self.folder / 'concurrent-1').unlink()
        (self.folder / 'concurrent-2').unlink()
        self.assertEqual(len(self.store.list()), 2)
        self.assertIn(before, [p.read_bytes() for p in self.folder.glob('snap-*.json')])

    def test_noop_restore_at_full_capacity_needs_no_backup(self):
        name = self.store.create()
        self.fill(255)
        before = self.path.stat()
        plan = self.store.preview(name, ['appearance'])
        self.assertEqual(self.store.restore(name, ['appearance'], plan['token']),
                         {'changed': [], 'before': None})
        self.assertEqual(self.path.stat().st_ino, before.st_ino)
        self.assertEqual(len(self.store.list()), 1)


if __name__ == '__main__':
    unittest.main()
