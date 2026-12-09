"""The final cancellation boundary must precede path revalidation."""
import os
from pathlib import Path
import tempfile
from threading import Event
import unittest
from unittest.mock import patch

from apps.native import files_folder_copy as m
from apps.native.files_copy import CopyCancelled
from apps.native.files_mutations import directory_identity, entry_identity


class FinalBoundaryTests(unittest.TestCase):
    def run_case(self, kind):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root/'project'
            source.mkdir()
            (source/'file').write_text('old')
            dest = root/'backup'
            dest.mkdir()
            retired = root/'retired'
            cancel = Event()
            ready = called = False
            original, check = m._plan, m.check_cancel

            def plan(fd, *args):
                nonlocal ready
                result = original(fd, *args)
                if '.mallow-folder-' in os.readlink(f'/proc/self/fd/{fd}') and args[-1] is not None:
                    ready = True
                return result

            def boundary(event):
                nonlocal called
                if ready and not called:
                    called = True
                    if kind == 'destination':
                        dest.rename(retired)
                        dest.mkdir()
                    elif kind == 'source':
                        source.rename(retired)
                        source.mkdir()
                    elif kind == 'cancel':
                        cancel.set()
                return check(event)

            args = (str(source), entry_identity(source.stat()), str(dest),
                    directory_identity(dest.stat()), cancel)
            with patch.object(m, '_plan', side_effect=plan), \
                 patch.object(m, 'check_cancel', side_effect=boundary):
                if kind in ('source', 'destination'):
                    with self.assertRaisesRegex(ValueError, 'source or destination changed'):
                        m.copy_folder(*args)
                elif kind == 'cancel':
                    with self.assertRaises(CopyCancelled):
                        m.copy_folder(*args)
                else:
                    self.assertTrue(m.copy_folder(*args))
            self.assertTrue(called)
            if kind == 'normal':
                self.assertEqual((dest/'project/file').read_text(), 'old')
            else:
                self.assertFalse((dest/'project').exists())
                self.assertFalse((retired/'project').exists())
                self.assertFalse(list(dest.glob('.mallow-folder-*')))
                self.assertFalse(list(retired.glob('.mallow-folder-*')))
                original_source = retired if kind == 'source' else source
                self.assertEqual((original_source/'file').read_text(), 'old')

    def test_source_replacement(self):
        self.run_case('source')

    def test_destination_replacement(self):
        self.run_case('destination')

    def test_cancellation(self):
        self.run_case('cancel')

    def test_normal(self):
        self.run_case('normal')
