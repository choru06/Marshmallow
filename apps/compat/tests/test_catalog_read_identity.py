# SPDX-License-Identifier: MIT
"""Registry reads and execution plans must refer to the same observed inode."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

from apps.compat import catalog, core
from apps.compat.identity import optional_fingerprint


class CatalogReadIdentityTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.engine = self.root / 'engine'
        self.engine.write_bytes(b'fixture')
        self.engine.chmod(0o700)
        self.store = catalog.Catalog(self.root / 'registry', planner=lambda engine, target, prefix:
                                     core.make_plan(engine, target, prefix, lookup=lambda _: str(self.engine)))
        self.app = self.store.add('App', 'steam', '123')
        self.app_id = self.app['id']
        self.path = self.store.root / (self.app_id + '.json')

    def read(self):
        fd = self.store.open_dir()
        try:
            return self.store.read(fd, self.app_id)
        finally:
            os.close(fd)

    def rewrite(self, path):
        data = path.read_bytes().replace(b'"123"', b'"456"')
        before = path.stat()
        # Wait only until the filesystem reports the expected ctime change.
        # An immediate rewrite can land in the same clock tick on WSL.
        deadline = time.monotonic() + 1
        while time.monotonic() < deadline:
            path.write_bytes(data)
            os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
            if path.stat().st_ctime_ns != before.st_ctime_ns:
                return
            time.sleep(0.001)
        self.fail('the test filesystem did not report a changed ctime')

    def after_read(self, action):
        original = os.fdopen
        @contextmanager
        def open_and_change(fd, mode):
            with original(fd, mode) as stream:
                wrapper = Mock(wraps=stream)
                def read(size):
                    data = stream.read(size)
                    action()
                    return data
                wrapper.read.side_effect = read
                yield wrapper
        return patch.object(os, 'fdopen', side_effect=open_and_change)

    def test_same_size_edit_restoring_mtime_is_rejected_before_parse(self):
        before = len(os.listdir('/proc/self/fd'))
        with self.after_read(lambda: self.rewrite(self.path)), \
             patch.object(catalog.json, 'loads', wraps=json.loads) as decode:
            with self.assertRaises(core.CompatError):
                self.read()
            decode.assert_not_called()
        self.assertEqual(len(os.listdir('/proc/self/fd')), before)
        self.assertEqual(self.read()['target'], '456')

    def test_replacement_during_read_is_not_reported_as_current(self):
        moved = self.root / 'old.json'
        def change():
            self.path.rename(moved)
            self.path.write_bytes(moved.read_bytes().replace(b'"123"', b'"456"'))
            self.path.chmod(0o600)
        with self.after_read(change):
            self.assertEqual(self.store.list(), {'apps': [], 'invalid_count': 1})
        self.assertEqual(self.read()['target'], '456')
        self.assertIn(b'"123"', moved.read_bytes())

    def replace_root(self):
        retired = self.root / 'retired'
        self.store.root.rename(retired)
        self.store.root.mkdir(mode=0o700)
        self.path.write_bytes((retired / self.path.name).read_bytes().replace(b'"123"', b'"456"'))
        self.path.chmod(0o600)

    def opened_old_directory(self):
        open_dir = self.store.open_dir
        def change(*args, **kwargs):
            fd = open_dir(*args, **kwargs)
            self.replace_root()
            return fd
        return patch.object(self.store, 'open_dir', side_effect=change)

    def test_plan_cannot_bind_old_record_to_new_directory_fingerprint(self):
        with self.opened_old_directory(), patch.object(self.store, 'planner', wraps=self.store.planner) as planner:
            with self.assertRaises(core.CompatError):
                self.store.plan(self.app_id)
            planner.assert_not_called()
        self.assertEqual(self.store.plan(self.app_id).argv[-1], '456')

    def test_list_refuses_retired_catalog_directory(self):
        with self.opened_old_directory():
            with self.assertRaises(core.CompatError):
                self.store.list()
        self.assertEqual(self.store.list(), {'apps': [self.app], 'invalid_count': 0})

    def test_recipe_refuses_retired_directory(self):
        record = json.loads(self.path.read_bytes())
        target = str(self.root / 'app.exe')
        prefix = str(self.root / 'prefix')
        record.update(engine='wine', target=target, prefix=prefix,
                      file_identity=[target] + [1] * 7, prefix_identity=[prefix] + [1] * 4)
        self.path.write_text(json.dumps(record))
        self.assertEqual(self.store.recipe(self.app_id)['revision'], self.app_id)
        with self.opened_old_directory():
            with self.assertRaises(core.CompatError):
                self.store.recipe(self.app_id)

    def test_growing_and_oversized_record_never_parsed(self):
        with self.after_read(lambda: self.path.write_bytes(b'x' * (catalog.MAX_RECORD + 1))), \
             patch.object(catalog.json, 'loads', wraps=json.loads) as decode:
            with self.assertRaises(core.CompatError):
                self.read()
            decode.assert_not_called()
        with patch.object(catalog.json, 'loads', wraps=json.loads) as decode:
            with self.assertRaises(core.CompatError):
                self.read()
            decode.assert_not_called()

    def test_invalid_records_not_opened_for_content(self):
        original = self.path.read_bytes()
        other = self.root / 'other.json'
        other.write_bytes(original)
        other.chmod(0o600)
        fd = self.store.open_dir()
        try:
            for kind in ('fifo', 'symlink', 'directory', 'hardlink', 'shared'):
                with self.subTest(kind=kind):
                    self.path.unlink(missing_ok=True)
                    if kind == 'fifo':
                        os.mkfifo(self.path, 0o600)
                    elif kind == 'symlink':
                        self.path.symlink_to(other)
                    elif kind == 'directory':
                        self.path.mkdir(mode=0o700)
                    elif kind == 'hardlink':
                        os.link(other, self.path)
                    else:
                        self.path.write_bytes(original)
                        self.path.chmod(0o644)
                    try:
                        with patch.object(os, 'open', wraps=os.open) as opened:
                            with self.assertRaises(core.CompatError):
                                self.store.read(fd, self.app_id)
                            opened.assert_called_once_with(self.path.name,
                                os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=fd)
                    finally:
                        if kind == 'directory':
                            self.path.rmdir()
                        else:
                            self.path.unlink()
        finally:
            os.close(fd)
        self.assertEqual(other.read_bytes(), original)

    def test_reopen_of_changed_inode_is_rejected(self):
        real_open = os.open
        calls = []
        def change(path, flags, *args, **kwargs):
            if str(path).startswith('/proc/self/fd/'):
                self.rewrite(self.path)
            fd = real_open(path, flags, *args, **kwargs)
            calls.append(fd)
            return fd
        directory = self.store.open_dir()
        try:
            with patch.object(os, 'open', side_effect=change):
                with self.assertRaises(core.CompatError):
                    self.store.read(directory, self.app_id)
            self.assertEqual(len(calls), 2)
            for fd in calls:
                with self.assertRaises(OSError):
                    os.fstat(fd)
        finally:
            os.close(directory)

    def test_small_read_uses_actual_size_and_closes_descriptors(self):
        size = self.path.stat().st_size
        real_open = os.fdopen
        sizes = []
        @contextmanager
        def observe(fd, mode):
            with real_open(fd, mode) as stream:
                wrapper = Mock(wraps=stream)
                def read(count):
                    sizes.append(count)
                    return stream.read(count)
                wrapper.read.side_effect = read
                yield wrapper
        before = len(os.listdir('/proc/self/fd'))
        with patch.object(os, 'fdopen', side_effect=observe):
            self.assertEqual(self.read()['target'], '123')
        self.assertEqual(sizes, [size + 1])
        self.assertEqual(len(os.listdir('/proc/self/fd')), before)

    def test_stable_plan_has_exact_registration_fingerprint_and_rejects_later_change(self):
        self.assertEqual(self.store.list(), {'apps': [self.app], 'invalid_count': 0})
        plan = self.store.plan(self.app_id)
        self.assertEqual(plan.argv[-1], '123')
        self.assertEqual(plan.identities[-1], (str(self.path), False, optional_fingerprint(self.path)))
        core.validate_plan_identity(plan)
        self.rewrite(self.path)
        with self.assertRaises(core.CompatError):
            core.validate_plan_identity(plan)
        self.assertEqual(self.store.plan(self.app_id).argv[-1], '456')


if __name__ == '__main__':
    unittest.main()
