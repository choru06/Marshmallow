"""Private export receipts must retain mode and link-count invariants."""
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch

from apps.native import notes_files
from apps.native.notes_store import NotesError


class ExportPrivateReceiptTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.target = self.root / 'export.txt'
        self.foreign = self.root / 'external-link'
        self.payload = b'private fixture'

    def write(self):
        with notes_files.publish_new_file(self.target) as stream:
            stream.write(self.payload)

    def test_public_mode_during_write_rejected_before_link(self):
        with self.assertRaises(OSError):
            with notes_files.publish_new_file(self.target) as stream:
                stream.write(self.payload)
                os.fchmod(stream.fileno(), 0o644)
        self.assertFalse(self.target.exists())
        self.assertEqual(list(self.root.iterdir()), [])

    def test_extra_link_during_write_rejected_before_link(self):
        with self.assertRaises(OSError):
            with notes_files.publish_new_file(self.target) as stream:
                stream.write(self.payload)
                stage = next(self.root.glob('.mallow-notes-*'))
                os.link(stage, self.foreign)
        self.assertFalse(self.target.exists())
        self.assertEqual(self.foreign.read_bytes(), self.payload)
        self.assertEqual(list(self.root.iterdir()), [self.foreign])

    def test_link_time_mode_change_reports_uncertain_publication(self):
        real_link = os.link
        def link(*args, **kwargs):
            real_link(*args, **kwargs)
            self.target.chmod(0o644)
        with patch.object(notes_files.os, 'link', side_effect=link):
            with self.assertRaisesRegex(NotesError, 'export-sync-failed'):
                self.write()
        self.assertEqual(self.target.read_bytes(), self.payload)
        self.assertEqual(stat.S_IMODE(self.target.stat().st_mode), 0o644)
        self.assertEqual(list(self.root.iterdir()), [self.target])

    def test_link_time_extra_alias_reports_uncertain_publication(self):
        real_link = os.link
        def link(*args, **kwargs):
            real_link(*args, **kwargs)
            real_link(self.target, self.foreign)
        with patch.object(notes_files.os, 'link', side_effect=link):
            with self.assertRaisesRegex(NotesError, 'export-sync-failed'):
                self.write()
        self.assertEqual(self.target.read_bytes(), self.payload)
        self.assertEqual(self.foreign.read_bytes(), self.payload)
        self.assertEqual(self.target.stat().st_nlink, 2)

    def test_private_export_readable_with_restrictive_umask(self):
        old = os.umask(0o777)
        try:
            self.write()
        finally:
            os.umask(old)
        self.assertEqual(stat.S_IMODE(self.target.stat().st_mode), 0o600)
        self.assertEqual(self.target.stat().st_nlink, 1)
        self.assertEqual(self.target.read_bytes(), self.payload)

    def test_normal_export_preserves_private_single_link(self):
        self.write()
        self.assertEqual(stat.S_IMODE(self.target.stat().st_mode), 0o600)
        self.assertEqual(self.target.stat().st_nlink, 1)
        self.assertEqual(self.target.read_bytes(), self.payload)
        with self.assertRaises(FileExistsError):
            self.write()
        self.assertEqual(self.target.read_bytes(), self.payload)


if __name__ == '__main__':
    unittest.main()
