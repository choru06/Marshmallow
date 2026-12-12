"""Do not adopt or delete a replacement staging directory."""
import os
from pathlib import Path
import tempfile
from threading import Event
import unittest
from unittest.mock import patch

from apps.native import files_folder_copy as module
from apps.native.files_mutations import directory_identity, entry_identity


class StageTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.source = self.root / 'source'
        self.source.mkdir()
        (self.source / 'empty').mkdir()
        self.dest = self.root / 'dest'
        self.dest.mkdir()
        self.target = self.dest / self.source.name

    def copy(self):
        return module.copy_folder(str(self.source), entry_identity(self.source.stat()),
                                  str(self.dest), directory_identity(self.dest.stat()), Event())

    def replace_stage(self, *, nonempty):
        old = self.root / 'retired'
        replacement = []
        real_open = os.open

        def opened(path, flags, *args, **kwargs):
            if isinstance(path, str) and path.startswith('.mallow-folder-') and not replacement:
                stage = self.dest / path
                stage.rename(old)
                stage.mkdir(mode=0o700)
                if nonempty:
                    (stage / 'keep').write_text('foreign')
                replacement.append(stage)
            return real_open(path, flags, *args, **kwargs)

        with patch.object(module.os, 'open', side_effect=opened):
            with self.assertRaises((OSError, ValueError)):
                self.copy()
        self.assertTrue(old.is_dir())
        self.assertEqual(list(old.iterdir()), [])
        self.assertTrue(replacement[0].is_dir())
        self.assertFalse(self.target.exists())
        self.assertTrue((self.source / 'empty').is_dir())
        return replacement[0]

    def test_replaced_empty_stage_is_not_adopted_or_deleted(self):
        stage = self.replace_stage(nonempty=False)
        self.assertEqual(list(stage.iterdir()), [])

    def test_replaced_nonempty_stage_is_preserved(self):
        stage = self.replace_stage(nonempty=True)
        self.assertEqual([entry.name for entry in stage.iterdir()], ['keep'])
        self.assertEqual((stage / 'keep').read_text(), 'foreign')

    def test_normal_folder_published_and_stage_cleaned(self):
        self.assertTrue(self.copy())
        self.assertTrue((self.target / 'empty').is_dir())
        self.assertEqual(list(self.dest.iterdir()), [self.target])

    def test_unopened_stage_directory_is_not_removed(self):
        real_open = os.open

        def fail(path, flags, *args, **kwargs):
            if isinstance(path, str) and path.startswith('.mallow-folder-'):
                raise OSError('staging open failed')
            return real_open(path, flags, *args, **kwargs)

        with patch.object(module.os, 'open', side_effect=fail), self.assertRaises(OSError):
            self.copy()
        self.assertFalse(self.target.exists())
        stages = list(self.dest.glob('.mallow-folder-*'))
        self.assertEqual(len(stages), 1)
        self.assertEqual(list(stages[0].iterdir()), [])
