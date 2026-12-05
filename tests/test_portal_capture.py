# SPDX-License-Identifier: MIT
"""Copy only an explicitly returned, validated screenshot; never delete the source."""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'companion-shell'))
import portal_capture as capture
from portal_picker import PortalCancelled, PortalUnavailable

PNG = b'\x89PNG\r\n\x1a\n' + b'\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01'


def validate(fd):
    if os.pread(fd, len(PNG), 0) != PNG:
        raise ValueError('invalid PNG')
    return os.fstat(fd)


class PortalCaptureTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = self.root / 'portal-source.png'
        self.source.write_bytes(PNG)
        self.folder = self.root / 'Screenshots'

    def save(self, cancelled=lambda: False):
        return capture.save_screenshot(lambda: self.folder, validate, cancelled)

    def test_unique_private_copy_leaves_original(self):
        with patch.object(capture, 'portal_screenshot', return_value=self.source):
            first, second = self.save(), self.save()
        self.assertNotEqual(first['file'], second['file'])
        for result in (first, second):
            target = Path(result['path'])
            self.assertEqual(target.read_bytes(), PNG)
            self.assertEqual(target.stat().st_mode & 0o777, 0o600)
            self.assertEqual(result['url'], target.as_uri())
        self.assertEqual(self.source.read_bytes(), PNG)

    def test_cancel_or_unavailable_never_creates_folder(self):
        for error in (PortalCancelled, PortalUnavailable):
            with patch.object(capture, 'portal_screenshot', side_effect=error), self.assertRaises(error):
                self.save()
            self.assertFalse(self.folder.exists())

    def test_rejects_symlink_fifo_invalid_and_oversize(self):
        link = self.root / 'link.png'
        link.symlink_to(self.source)
        fifo = self.root / 'fifo.png'
        os.mkfifo(fifo)
        bad = self.root / 'bad.png'
        bad.write_bytes(b'wrong')
        for source in (link, fifo, bad, self.source):
            with patch.object(capture, 'portal_screenshot', return_value=source), \
                 patch.object(capture, 'MAX_SCREENSHOT_BYTES', len(PNG) - 1 if source == self.source else 1024), \
                 self.assertRaises((OSError, ValueError)):
                self.save()
            self.assertFalse(self.folder.exists())

    def test_cancel_while_copying_cleans_only_own_reservation(self):
        self.folder.mkdir()
        old = self.folder / 'existing.png'
        old.write_bytes(PNG)
        with patch.object(capture, 'portal_screenshot', return_value=self.source):
            with self.assertRaises(PortalCancelled):
                self.save(lambda: len(list(self.folder.iterdir())) > 1)
        self.assertEqual(list(self.folder.iterdir()), [old])
        self.assertEqual(self.source.read_bytes(), PNG)


if __name__ == '__main__':
    unittest.main()
