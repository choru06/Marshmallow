"""Verify observed publication results using real filesystem operations."""
import importlib.util
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('snap_zone_profile', Path(__file__).resolve().parents[1] / 'companion-shell/snap_zone_profile.py')
profile = importlib.util.module_from_spec(spec)
spec.loader.exec_module(profile)

ROWS = [{'name': 'main', 'bounds': [0, 0, 7000, 10000]}]
EXTERNAL = profile.encode([{'name': 'edit', 'bounds': [0, 0, 5000, 10000]}])


class PublicationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.folder = self.root / 'config'
        self.folder.mkdir()
        self.path = self.folder / 'profile.toml'

    def stage(self):
        return next(self.folder.glob('.snap-zones-*'))

    def test_stage_edit_during_file_sync_does_not_publish(self):
        sync = os.fsync
        stamp = profile._stamp
        self.assertEqual(len(EXTERNAL), len(profile.encode(ROWS)))

        def mutate(fd):
            sync(fd)
            if stat.S_ISREG(os.fstat(fd).st_mode):
                self.stage().write_bytes(EXTERNAL)

        # A same-size rewrite can fall in one filesystem timestamp tick.
        with (patch.object(profile.os, 'fsync', side_effect=mutate),
              patch.object(profile, '_stamp', side_effect=lambda info: stamp(info)[:4] + (0, 0))):
            with self.assertRaisesRegex(ValueError, 'conflict'):
                profile.save(self.path, ROWS, 'missing')
        self.assertFalse(self.path.exists())
        self.assertFalse(list(self.folder.glob('.snap-zones-*')))

    def test_replaced_stage_at_link_never_publishes_or_removes_foreign_file(self):
        link = os.link
        saved_stage = self.folder / 'approved'
        foreign = []

        def compete(*args, **kwargs):
            stage = self.stage()
            stage.rename(saved_stage)
            stage.write_bytes(EXTERNAL)
            foreign.append(stage)
            return link(*args, **kwargs)

        with patch.object(profile.os, 'link', side_effect=compete):
            with self.assertRaisesRegex(ValueError, 'conflict'):
                profile.save(self.path, ROWS, 'missing')
        self.assertEqual(foreign[0].read_bytes(), EXTERNAL)
        self.assertEqual(saved_stage.read_bytes(), profile.encode(ROWS))
        if self.path.exists():
            self.assertEqual(self.path.read_bytes(), profile.encode(ROWS))
            self.assertTrue(os.path.samefile(self.path, saved_stage))

    def test_final_name_replacement_during_directory_sync(self):
        sync = os.fsync
        for replace in (False, True):
            with self.subTest(replace=replace):
                self.path = self.folder / f"profile-{replace}.toml"
                if replace:
                    _, revision = profile.save(self.path, [], 'missing')
                else:
                    revision = 'missing'
                displaced = self.folder / f'approved-{replace}'

                def compete(fd):
                    sync(fd)
                    if stat.S_ISDIR(os.fstat(fd).st_mode):
                        self.path.rename(displaced)
                        self.path.write_bytes(EXTERNAL)

                with patch.object(profile.os, 'fsync', side_effect=compete):
                    with self.assertRaisesRegex(ValueError, 'conflict'):
                        profile.save(self.path, ROWS, revision)
                self.assertEqual(self.path.read_bytes(), EXTERNAL)
                self.assertEqual(displaced.read_bytes(), profile.encode(ROWS))
                self.path.unlink()
                displaced.unlink()

    def test_parent_replaced_during_directory_sync(self):
        sync = os.fsync
        displaced = self.root / 'old-config'

        def compete(fd):
            sync(fd)
            if stat.S_ISDIR(os.fstat(fd).st_mode):
                self.folder.rename(displaced)
                self.folder.mkdir()
                self.path.write_bytes(EXTERNAL)

        with patch.object(profile.os, 'fsync', side_effect=compete):
            with self.assertRaisesRegex(ValueError, 'conflict'):
                profile.save(self.path, ROWS, 'missing')
        self.assertEqual(self.path.read_bytes(), EXTERNAL)
        self.assertEqual((displaced / self.path.name).read_bytes(), profile.encode(ROWS))

    def test_in_place_final_edit_during_directory_sync(self):
        sync = os.fsync

        def mutate(fd):
            sync(fd)
            if stat.S_ISDIR(os.fstat(fd).st_mode):
                self.path.write_bytes(EXTERNAL)

        with patch.object(profile.os, 'fsync', side_effect=mutate):
            with self.assertRaisesRegex(ValueError, 'conflict'):
                profile.save(self.path, ROWS, 'missing')
        self.assertEqual(self.path.read_bytes(), EXTERNAL)

    def test_normal_create_replace_and_stale_revision(self):
        _, revision = profile.save(self.path, [], 'missing')
        self.assertEqual(profile.read(self.path), ([], revision))
        _, updated = profile.save(self.path, ROWS, revision)
        self.assertEqual(profile.read(self.path), (ROWS, updated))
        with self.assertRaisesRegex(ValueError, 'conflict'):
            profile.save(self.path, [], revision)
        self.assertEqual(self.path.read_bytes(), profile.encode(ROWS))
        self.assertFalse(list(self.folder.glob('.snap-zones-*')))


if __name__ == '__main__':
    unittest.main()
