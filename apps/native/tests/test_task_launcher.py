"""User-scoped desktop entry ownership and non-destructive lifecycle."""
import os
import fcntl
import stat
from unittest.mock import patch
from apps.native import task_launcher as launcher
from pathlib import Path
import tempfile
import unittest
from apps.native.task_launcher import desktop_entry, manage_entry, data_home, DESKTOP_ID, safe_path


class LauncherTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.data = Path(self.tmp.name) / 'data'
        self.entry = desktop_entry(Path('/opt/marshmallow'), Path('/opt/venv/bin/python'))
        self.path = self.data / 'applications' / DESKTOP_ID

    def test_entry_contract(self):
        text = self.entry.decode()
        self.assertIn('Exec=/opt/venv/bin/python -E -s -B -m apps.native processes\n', text)
        self.assertIn('Path=/opt/marshmallow\n', text)
        self.assertIn('TryExec=/opt/venv/bin/python\n', text)
        self.assertIn('Name[ko]=마시멜로 작업 관리자\n', text)
        self.assertNotIn('OnlyShowIn=', text)
        for value in ('relative', '/tmp/a%f', '/tmp/a/../b', '/tmp/한글', '/tmp/a\nb', '/tmp/a\tb', '/tmp/a\x00b', '/tmp/a"b', '/tmp/a$b', '/tmp/a\\b', '/tmp/a;b'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                desktop_entry(Path(value), Path('/usr/bin/python3'))

    def test_paths_with_spaces_are_encoded_by_key_type(self):
        import shlex
        for root, python in (('/opt/My Project', '/opt/Python Env/bin/python'),
                             ('/opt/My Project ', '/opt/Python Env/bin/python '),
                             ('/opt/My Project', '/usr/bin/python3')):
            with self.subTest(root=root, python=python):
                entry = desktop_entry(root, python).decode()
                values = dict(line.split('=', 1) for line in entry.splitlines()[1:])
                self.assertEqual(shlex.split(values['Exec']),
                                 [python, '-E', '-s', '-B', '-m', 'apps.native', 'processes'])
                self.assertEqual(values['Path'].replace('\\s', ' '), root)
                self.assertEqual(values['TryExec'].replace('\\s', ' '), python)
                self.assertEqual(values['Path'], root.replace(' ', '\\s'))
                self.assertEqual(values['TryExec'], python.replace(' ', '\\s'))
        # Raw-path consumers must not silently inherit the new quoting policy.
        with self.assertRaises(ValueError):
            safe_path('/tmp/a b')

    def test_spaced_entry_lifecycle_and_distinct_path_conflict(self):
        entry = desktop_entry('/opt/My Project', '/opt/Python Env/bin/python')
        self.assertEqual(manage_entry(self.data, entry, 'register'), 'registered')
        self.assertEqual(manage_entry(self.data, entry, 'status'), 'registered')
        self.assertEqual(manage_entry(self.data, self.entry, 'remove'), 'conflict')
        self.assertEqual(self.path.read_bytes(), entry)
        self.assertEqual(manage_entry(self.data, entry, 'remove'), 'absent')

    def test_lifecycle_and_idempotence(self):
        self.assertEqual(manage_entry(self.data, self.entry, 'status'), 'absent')
        self.assertFalse(self.data.exists())
        self.assertEqual(manage_entry(self.data, self.entry, 'register'), 'registered')
        self.assertEqual(self.path.read_bytes(), self.entry)
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o644)
        self.assertEqual(manage_entry(self.data, self.entry, 'register'), 'registered')
        self.assertEqual(manage_entry(self.data, self.entry, 'status'), 'registered')
        self.assertEqual(manage_entry(self.data, self.entry, 'remove'), 'absent')
        self.assertFalse(self.path.exists())
        self.assertEqual(manage_entry(self.data, self.entry, 'remove'), 'absent')

    def test_custom_entry_preserved(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text('user edited')
        for action in ('status', 'register', 'remove'):
            self.assertEqual(manage_entry(self.data, self.entry, action), 'conflict')
            self.assertEqual(self.path.read_text(), 'user edited')

    def test_symlink_and_directory_preserved(self):
        self.path.parent.mkdir(parents=True)
        target = self.data / 'target'
        target.write_bytes(self.entry)
        self.path.symlink_to(target)
        for action in ('register', 'remove'):
            self.assertEqual(manage_entry(self.data, self.entry, action), 'conflict')
        self.assertTrue(self.path.is_symlink())
        self.assertEqual(target.read_bytes(), self.entry)
        self.path.unlink()
        self.path.mkdir()
        self.assertEqual(manage_entry(self.data, self.entry, 'remove'), 'conflict')

    def test_other_checkout_is_conflict(self):
        manage_entry(self.data, self.entry, 'register')
        other = desktop_entry(Path('/opt/other'), Path('/opt/venv/bin/python'))
        self.assertEqual(manage_entry(self.data, other, 'remove'), 'conflict')
        self.assertEqual(self.path.read_bytes(), self.entry)

    def test_relative_xdg_fallback(self):
        self.assertEqual(data_home({'XDG_DATA_HOME':'relative'}, Path('/home/test')), Path('/home/test/.local/share'))
        self.assertEqual(data_home({'XDG_DATA_HOME':'/tmp/data'}, Path('/home/test')), Path('/tmp/data'))

    def test_symlink_app_directory_refused(self):
        self.data.mkdir()
        target = self.data / 'target'
        target.mkdir()
        (self.data/'applications').symlink_to(target, target_is_directory=True)
        with self.assertRaises(OSError):
            manage_entry(self.data, self.entry, 'register')
        self.assertFalse((target/DESKTOP_ID).exists())

    def test_unsafe_matching_entry_is_not_claimed_or_removed(self):
        manage_entry(self.data, self.entry, 'register')
        other = self.data / 'other.desktop'
        for change in ('writable', 'hardlink'):
            with self.subTest(change=change):
                if change == 'writable':
                    self.path.chmod(0o666)
                else:
                    os.link(self.path, other)
                for action in ('status', 'register', 'remove'):
                    self.assertEqual(manage_entry(self.data, self.entry, action), 'conflict')
                    self.assertEqual(self.path.read_bytes(), self.entry)
                if change == 'writable':
                    self.path.chmod(0o644)
                else:
                    other.unlink()

    def test_registration_syncs_after_staging_cleanup(self):
        sync = os.fsync
        observed = []

        def record(fd):
            if stat.S_ISDIR(os.fstat(fd).st_mode):
                observed.append(sorted(p.name for p in self.path.parent.iterdir()))
            sync(fd)

        with patch.object(launcher.os, 'fsync', side_effect=record):
            self.assertEqual(manage_entry(self.data, self.entry, 'register'), 'registered')
        self.assertEqual(observed, [[DESKTOP_ID]])

    def test_directory_replacement_during_register_is_not_success(self):
        sync = os.fsync
        retired = self.data / 'retired'

        def replace(fd):
            sync(fd)
            if stat.S_ISREG(os.fstat(fd).st_mode):
                self.path.parent.rename(retired)
                self.path.parent.mkdir()
                self.path.write_text('custom')

        with patch.object(launcher.os, 'fsync', side_effect=replace):
            with self.assertRaises(PermissionError):
                manage_entry(self.data, self.entry, 'register')
        self.assertEqual(self.path.read_text(), 'custom')
        self.assertEqual(list(retired.iterdir()), [])

    def test_directory_replacement_during_inspect_never_removes_retired_entry(self):
        manage_entry(self.data, self.entry, 'register')
        original = launcher._inspect
        retired = self.data / 'retired'

        def replace(*args):
            result = original(*args)
            self.path.parent.rename(retired)
            self.path.parent.mkdir()
            self.path.write_text('custom')
            return result

        with patch.object(launcher, '_inspect', side_effect=replace):
            with self.assertRaises(PermissionError):
                manage_entry(self.data, self.entry, 'remove')
        self.assertEqual(self.path.read_text(), 'custom')
        self.assertEqual((retired / DESKTOP_ID).read_bytes(), self.entry)

    def test_staging_replacement_is_not_published_or_deleted(self):
        sync = os.fsync
        replacements = []

        def replace(fd):
            sync(fd)
            if stat.S_ISREG(os.fstat(fd).st_mode):
                stage, = self.path.parent.glob('.mallow-task-*')
                stage.unlink()
                stage.write_text('external')
                replacements.append(stage)

        with patch.object(launcher.os, 'fsync', side_effect=replace):
            with self.assertRaises(ValueError):
                manage_entry(self.data, self.entry, 'register')
        self.assertFalse(self.path.exists())
        self.assertEqual(replacements[0].read_text(), 'external')

    def test_concurrent_custom_registration_is_preserved(self):
        sync = os.fsync

        def create(fd):
            sync(fd)
            if stat.S_ISREG(os.fstat(fd).st_mode):
                self.path.write_text('external')

        with patch.object(launcher.os, 'fsync', side_effect=create):
            self.assertEqual(manage_entry(self.data, self.entry, 'register'), 'conflict')
        self.assertEqual(self.path.read_text(), 'external')
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_replaced_publication_is_not_reported_registered(self):
        sync = os.fsync

        def replace(fd):
            sync(fd)
            if stat.S_ISDIR(os.fstat(fd).st_mode):
                other = self.path.with_suffix('.new')
                other.write_text('external')
                other.replace(self.path)

        with patch.object(launcher.os, 'fsync', side_effect=replace):
            self.assertEqual(manage_entry(self.data, self.entry, 'register'), 'conflict')
        self.assertEqual(self.path.read_text(), 'external')

    def test_link_uses_pinned_inode_even_if_staging_name_is_replaced(self):
        link = os.link
        replacements = []

        def replace(source, target, **kwargs):
            stage, = self.path.parent.glob('.mallow-task-*')
            original = self.path.parent / 'retired-stage'
            stage.rename(original)
            stage.write_text('external')
            replacements.append(stage)
            return link(source, target, **kwargs)

        with patch.object(launcher.os, 'link', side_effect=replace):
            # The original still has its retired name, so its pinned inode
            # can be linked, but the unexpected extra link is a conflict.
            self.assertEqual(manage_entry(self.data, self.entry, 'register'), 'conflict')
        self.assertEqual(self.path.read_bytes(), self.entry)
        self.assertEqual(replacements[0].read_text(), 'external')

    def test_lock_contention_returns_without_waiting(self):
        self.path.parent.mkdir(parents=True)
        fd = os.open(self.path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            for action in ('status', 'register', 'remove'):
                with self.subTest(action=action), self.assertRaises(BlockingIOError):
                    manage_entry(self.data, self.entry, action)
        finally:
            os.close(fd)
        self.assertFalse(self.path.exists())


class StageBoundaryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.data = Path(temp.name) / 'data'
        self.folder = self.data / 'applications'
        self.path = self.folder / launcher.DESKTOP_ID
        self.entry = b'[Desktop Entry]\nExec=/usr/bin/true\n'
        self.legacy = b'[Desktop Entry]\nExec=/usr/bin/false\n'
        self.edited = b'[Desktop Entry]\nExec=/usr/bin/other\n'

    def _edit_during_sync(self, prefix, *, fail=False):
        sync = os.fsync

        def edit(fd):
            sync(fd)
            if stat.S_ISREG(os.fstat(fd).st_mode):
                stage, = self.folder.glob(prefix + '*')
                stage.write_bytes(self.edited)
                if fail:
                    raise OSError('sync failed')

        return patch.object(launcher.os, 'fsync', side_effect=edit)

    def test_register_does_not_publish_edited_inode(self):
        with self._edit_during_sync('.mallow-task-'):
            try:
                result = launcher.manage_entry(self.data, self.entry, 'register')
            except (ValueError, OSError):
                result = 'conflict'
        self.assertEqual(result, 'conflict')
        self.assertFalse(self.path.exists())
        stage, = self.folder.glob('.mallow-task-*')
        self.assertEqual(stage.read_bytes(), self.edited)

    def test_failed_register_sync_preserves_edited_inode(self):
        with self._edit_during_sync('.mallow-task-', fail=True):
            with self.assertRaises(OSError):
                launcher.manage_entry(self.data, self.entry, 'register')
        self.assertFalse(self.path.exists())
        stage, = self.folder.glob('.mallow-task-*')
        self.assertEqual(stage.read_bytes(), self.edited)

    def test_upgrade_does_not_publish_edited_inode(self):
        self.assertEqual(launcher.manage_entry(self.data, self.legacy, 'register'), 'registered')
        with self._edit_during_sync('.mallow-upgrade-'):
            try:
                result = launcher.manage_entry(self.data, self.entry, 'register', legacy=(self.legacy,))
            except (ValueError, OSError):
                result = 'conflict'
        self.assertEqual(result, 'conflict')
        self.assertEqual(self.path.read_bytes(), self.legacy)
        stage, = self.folder.glob('.mallow-upgrade-*')
        self.assertEqual(stage.read_bytes(), self.edited)

    def test_failed_upgrade_sync_preserves_edited_inode(self):
        self.assertEqual(launcher.manage_entry(self.data, self.legacy, 'register'), 'registered')
        with self._edit_during_sync('.mallow-upgrade-', fail=True):
            with self.assertRaises(OSError):
                launcher.manage_entry(self.data, self.entry, 'register', legacy=(self.legacy,))
        self.assertEqual(self.path.read_bytes(), self.legacy)
        stage, = self.folder.glob('.mallow-upgrade-*')
        self.assertEqual(stage.read_bytes(), self.edited)

    def test_normal_register_upgrade_remove(self):
        self.assertEqual(launcher.manage_entry(self.data, self.legacy, 'register'), 'registered')
        self.assertEqual(launcher.manage_entry(self.data, self.entry, 'register', legacy=(self.legacy,)), 'registered')
        self.assertEqual(self.path.read_bytes(), self.entry)
        self.assertEqual(list(self.folder.iterdir()), [self.path])
        self.assertEqual(launcher.manage_entry(self.data, self.entry, 'remove'), 'absent')

    def test_clean_sync_failure_removes_owned_stage(self):
        sync = os.fsync

        def fail(fd):
            if stat.S_ISREG(os.fstat(fd).st_mode):
                raise OSError('sync failed')
            sync(fd)

        with patch.object(launcher.os, 'fsync', side_effect=fail):
            with self.assertRaisesRegex(OSError, 'sync failed'):
                launcher.manage_entry(self.data, self.entry, 'register')
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_same_size_edit_with_restored_mtime_is_detected(self):
        sync = os.fsync
        edited = self.entry.replace(b'true', b'noop')
        self.assertEqual(len(edited), len(self.entry))

        def edit(fd):
            sync(fd)
            if stat.S_ISREG(os.fstat(fd).st_mode):
                stage, = self.folder.glob('.mallow-task-*')
                before = stage.stat()
                stage.write_bytes(edited)
                os.utime(stage, ns=(before.st_atime_ns, before.st_mtime_ns))
                self.assertEqual(stage.stat().st_mtime_ns, before.st_mtime_ns)

        with patch.object(launcher.os, 'fsync', side_effect=edit):
            with self.assertRaises(ValueError):
                launcher.manage_entry(self.data, self.entry, 'register')
        self.assertFalse(self.path.exists())
        stage, = self.folder.glob('.mallow-task-*')
        self.assertEqual(stage.read_bytes(), edited)
