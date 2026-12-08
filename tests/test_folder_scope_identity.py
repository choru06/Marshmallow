# SPDX-License-Identifier: MIT
"""Scope results and actions must describe the observed directory and object."""
from contextlib import contextmanager
import os
import resource
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'companion-shell'))
import favorite_folders as folders


class ScopeIdentityTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        self.root = self.base / 'scope'
        self.root.mkdir()
        self.parent = self.root / 'assets'
        self.parent.mkdir()
        self.target = self.parent / '모델.blend'
        self.target.write_bytes(b'original')

    def replace_root(self):
        self.root.rename(self.base / 'retired')
        self.parent.mkdir(parents=True)
        self.target.write_bytes(b'replacement')

    def test_scope_replacement_during_component_open(self):
        opened = os.open
        changed = False
        def replace(path, flags, *args, **kwargs):
            nonlocal changed
            if path == self.root.name and kwargs.get('dir_fd') is not None and not changed:
                changed = True
                self.replace_root()
            return opened(path, flags, *args, **kwargs)
        before = len(os.listdir('/proc/self/fd'))
        with patch.object(folders.os, 'open', side_effect=replace):
            with self.assertRaises(folders.FolderError):
                with folders.scope_fd(str(self.root)):
                    pass
        self.assertTrue(changed)
        self.assertEqual(len(os.listdir('/proc/self/fd')), before)

    def change_when_scan_closes(self):
        scandir = os.scandir
        inode = self.parent.stat().st_ino
        changed = False
        @contextmanager
        def replace(fd):
            nonlocal changed
            with scandir(fd) as entries:
                try:
                    yield entries
                finally:
                    if os.fstat(fd).st_ino == inode and not changed:
                        changed = True
                        self.replace_root()
        return patch.object(folders.os, 'scandir', replace)

    def test_single_scan_rejects_retired_root(self):
        before = len(os.listdir('/proc/self/fd'))
        with self.change_when_scan_closes():
            with self.assertRaises(folders.FolderError):
                folders.search_folder(str(self.root), 'ext:blend')
        self.assertEqual(len(os.listdir('/proc/self/fd')), before)
        self.assertEqual(self.target.read_bytes(), b'replacement')

    def test_multi_scan_keeps_unaffected_scope(self):
        other = self.base / 'other'
        other.mkdir()
        valid = other / 'keep.blend'
        valid.touch()
        before = len(os.listdir('/proc/self/fd'))
        with self.change_when_scan_closes():
            result = folders.search_all([str(self.root), str(other)], 'ext:blend')
        self.assertEqual(result, {'rows': [{'path': str(valid), 'kind': 'file', 'root': str(other)}],
                                  'limited': True, 'skipped': 0, 'failedRoots': 1})
        self.assertEqual(len(os.listdir('/proc/self/fd')), before)

    def test_completed_batch_is_revalidated_after_later_scope(self):
        other = self.base / 'later'
        other.mkdir()
        valid = other / 'keep.blend'
        valid.touch()
        real_scan = os.scandir
        inode = other.stat().st_ino
        changed = False
        @contextmanager
        def replace(fd):
            nonlocal changed
            with real_scan(fd) as entries:
                if os.fstat(fd).st_ino == inode and not changed:
                    changed = True
                    self.replace_root()
                yield entries
        before = len(os.listdir('/proc/self/fd'))
        # One admitted root per descriptor batch; the first scan has closed
        # before the second root is read.
        with patch.object(resource, 'getrlimit', return_value=(before + 5, before + 5)), \
                patch.object(folders.os, 'scandir', replace):
            result = folders.search_all([str(self.root), str(other)], 'ext:blend')
        self.assertTrue(changed)
        self.assertEqual(result, {'rows': [{'path': str(valid), 'kind': 'file', 'root': str(other)}],
                                  'limited': True, 'skipped': 0, 'failedRoots': 1})
        self.assertEqual(len(os.listdir('/proc/self/fd')), before)

    def test_budget_limited_scan_validates_after_generator_close(self):
        # The next entry leaves the iterator suspended when the budget ends.
        (self.parent / 'extra.blend').touch()
        before = len(os.listdir('/proc/self/fd'))
        with self.change_when_scan_closes(), patch.object(folders, 'SEARCH_SCAN', 2):
            with self.assertRaises(folders.FolderError):
                folders.search_folder(str(self.root), 'ext:blend')
        self.assertEqual(len(os.listdir('/proc/self/fd')), before)

    def test_action_rejects_replaced_leaf_parent_and_root(self):
        for case in ('leaf', 'parent', 'root'):
            with self.subTest(case=case), tempfile.TemporaryDirectory(dir=self.base) as tmp:
                root = Path(tmp) / 'scope'
                parent = root / 'assets'
                parent.mkdir(parents=True)
                target = parent / 'model.blend'
                target.write_bytes(b'original')
                old = Path(tmp) / 'old'
                real_stat = os.stat
                changed = False
                def stat_and_replace(path, *args, **kwargs):
                    nonlocal changed
                    info = real_stat(path, *args, **kwargs)
                    if path == target.name and kwargs.get('dir_fd') is not None and not changed:
                        changed = True
                        victim = {'leaf': target, 'parent': parent, 'root': root}[case]
                        victim.rename(old)
                        target.parent.mkdir(parents=True, exist_ok=True)
                        target.write_bytes(b'replacement')
                    return info
                before = len(os.listdir('/proc/self/fd'))
                with patch.object(folders.os, 'stat', side_effect=stat_and_replace):
                    with self.assertRaises(folders.FolderError):
                        folders.copy_result(str(root), str(target), 'file')
                self.assertTrue(changed)
                self.assertEqual(target.read_bytes(), b'replacement')
                self.assertEqual(len(os.listdir('/proc/self/fd')), before)

    def test_stable_actions_preserve_uri_and_never_read_contents(self):
        with patch.object(folders.os, 'open', wraps=os.open) as opened, \
                patch.object(folders.os, 'read', side_effect=AssertionError('file content read')):
            self.assertEqual(folders.resolve_result(str(self.root), str(self.target), 'file'),
                             {'uri': self.parent.as_uri()})
            self.assertEqual(folders.copy_result(str(self.root), str(self.parent), 'folder'),
                             {'path': str(self.parent), 'kind': 'folder'})
        leaf_opens = [call for call in opened.call_args_list if call.args[0] == self.target.name]
        self.assertEqual(len(leaf_opens), 1)
        self.assertEqual(leaf_opens[0].args[1], os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC)
        self.assertEqual(self.target.read_bytes(), b'original')


if __name__ == '__main__':
    unittest.main()
