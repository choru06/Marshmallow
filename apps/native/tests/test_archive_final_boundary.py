"""Extraction must retain approval across the final staged-tree observation."""
import os
from pathlib import Path
import tempfile
from threading import Event
import unittest
from unittest.mock import patch
import zipfile

from apps.native import archive_zip as m
from apps.native.archive_fs import CopyCancelled, directory_identity, entry_identity


class ArchiveFinalBoundaryTests(unittest.TestCase):
    def exercise(self, kind):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root/'input.zip'
            with zipfile.ZipFile(source, 'w') as archive:
                archive.writestr('asset', b'original')
            dest = root/'dest'
            dest.mkdir()
            retired = root/'retired'
            ready = fired = False
            plan, check = m._plan, m.check_cancel
            cancel = Event()

            def scan(*args, **kwargs):
                nonlocal ready
                rows = plan(*args, **kwargs)
                if args[3] is not None:
                    ready = True
                return rows

            def boundary(event):
                nonlocal fired
                if ready and not fired:
                    fired = True
                    if kind == 'source':
                        source.rename(retired)
                        source.write_bytes(b'new')
                    elif kind == 'destination':
                        dest.rename(retired)
                        dest.mkdir()
                    elif kind == 'cancel':
                        cancel.set()
                return check(event)

            args = (str(source), entry_identity(source.stat()), str(dest),
                    directory_identity(dest.stat()), 'unpacked', cancel)
            before = set(os.listdir('/proc/self/fd'))
            with patch.object(m, '_plan', side_effect=scan), \
                 patch.object(m, 'check_cancel', side_effect=boundary):
                if kind in ('source', 'destination'):
                    with self.assertRaisesRegex(ValueError, 'changed'):
                        m.extract_zip(*args)
                elif kind == 'cancel':
                    with self.assertRaises(CopyCancelled):
                        m.extract_zip(*args)
                else:
                    self.assertTrue(m.extract_zip(*args))
            self.assertTrue(fired)
            self.assertEqual(set(os.listdir('/proc/self/fd')), before)
            self.assertFalse(list(dest.glob('.mallow-zip-*')))
            self.assertFalse(list(retired.glob('.mallow-zip-*')))
            if kind == 'normal':
                self.assertEqual((dest/'unpacked/asset').read_bytes(), b'original')
            else:
                self.assertFalse((dest/'unpacked').exists())
                self.assertFalse((retired/'unpacked').exists())
                with zipfile.ZipFile(retired if kind == 'source' else source) as archive:
                    self.assertEqual(archive.read('asset'), b'original')

    def test_source_replaced_after_staged_manifest(self):
        self.exercise('source')

    def test_destination_replaced_at_final_cancellation(self):
        self.exercise('destination')

    def test_cancel(self):
        self.exercise('cancel')

    def test_normal(self):
        self.exercise('normal')
