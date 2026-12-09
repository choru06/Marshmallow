"""Regression tests for durable, non-replacing note export publication."""
import errno
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch

from apps.native.notes_files import publish_new_file
from apps.native.notes_store import NotesError


class NotesPublishTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.path = self.root / "한글 backup.json"

    def publish(self):
        with publish_new_file(self.path) as stream:
            stream.write(b"complete backup")
            self.assertFalse(self.path.exists())

    def test_content_and_directory_synced_in_order(self):
        events = []
        sync = os.fsync

        def observe(fd):
            is_directory = stat.S_ISDIR(os.fstat(fd).st_mode)
            events.append(is_directory)
            if is_directory:
                self.assertEqual(os.fstat(fd).st_ino, self.root.stat().st_ino)
                self.assertEqual(self.path.read_bytes(), b"complete backup")
                self.assertFalse(list(self.root.glob(".mallow-notes-*")))
            else:
                self.assertFalse(self.path.exists())
            sync(fd)

        with patch("apps.native.notes_files.os.fsync", side_effect=observe):
            self.publish()
        self.assertEqual(events, [False, True])
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)

    def test_directory_sync_error_retains_complete_file_and_reports_uncertainty(self):
        sync = os.fsync

        def fail_directory(fd):
            if stat.S_ISDIR(os.fstat(fd).st_mode):
                raise OSError("directory sync failed")
            sync(fd)

        with patch("apps.native.notes_files.os.fsync", side_effect=fail_directory):
            with self.assertRaisesRegex(NotesError, "export-sync-failed"):
                self.publish()
        self.assertEqual(self.path.read_bytes(), b"complete backup")
        self.assertFalse(list(self.root.glob(".mallow-notes-*")))

    def test_file_sync_failure_and_existing_names_remain_non_destructive(self):
        with patch("apps.native.notes_files.os.fsync", side_effect=OSError("disk")):
            with self.assertRaises(OSError):
                self.publish()
        self.assertFalse(self.path.exists())
        self.path.write_bytes(b"keep")
        with self.assertRaises(FileExistsError):
            with publish_new_file(self.path) as stream:
                stream.write(b"replace")
        self.assertEqual(self.path.read_bytes(), b"keep")
        self.path.unlink()
        target = self.root / "existing"
        target.write_bytes(b"original")
        self.path.symlink_to(target)
        with self.assertRaises(FileExistsError):
            with publish_new_file(self.path) as stream:
                stream.write(b"replace")
        self.assertTrue(self.path.is_symlink())
        self.assertEqual(target.read_bytes(), b"original")
        self.assertFalse(list(self.root.glob(".mallow-notes-*")))

    def test_parent_replacement_before_publication_aborts_export(self):
        parent = self.root / "destination"
        moved = self.root / "moved"
        parent.mkdir()
        path = parent / self.path.name
        with self.assertRaises(OSError):
            with publish_new_file(path) as stream:
                stream.write(b"complete backup")
                parent.rename(moved)
                parent.mkdir()
                path.write_bytes(b"keep")
        self.assertEqual(path.read_bytes(), b"keep")
        self.assertEqual(list(moved.iterdir()), [])

    def test_parent_replacement_after_publication_reports_uncertainty(self):
        parent = self.root / "destination"
        moved = self.root / "moved"
        parent.mkdir()
        path = parent / self.path.name
        sync = os.fsync

        def replace_after_sync(fd):
            sync(fd)
            if stat.S_ISDIR(os.fstat(fd).st_mode):
                parent.rename(moved)
                parent.mkdir()
                path.write_bytes(b"keep")

        with patch("apps.native.notes_files.os.fsync", side_effect=replace_after_sync):
            with self.assertRaisesRegex(NotesError, "export-sync-failed"):
                with publish_new_file(path) as stream:
                    stream.write(b"complete backup")
        self.assertEqual(path.read_bytes(), b"keep")
        self.assertEqual((moved / path.name).read_bytes(), b"complete backup")
        self.assertEqual(list(moved.iterdir()), [moved / path.name])

    def test_real_document_and_backup_exports_preserve_database_on_parent_replacement(self):
        from apps.native.notes_backup import export_notes, import_notes
        from apps.native.notes_documents import export_document
        from apps.native.notes_store import NotesStore

        store = NotesStore(self.root / "notes.sqlite3")
        self.addCleanup(store.close)
        note = store.save("", 0, "한글", "본문\n😀")
        note = store.set_pinned(note["id"], note["revision"], True)
        trash = store.save("", 0, "휴지통", "keep")
        trash = store.set_trashed(trash["id"], trash["revision"], True)
        sync = os.fsync
        before = len(os.listdir("/proc/self/fd"))
        for suffix in ("txt", "md", "json"):
            for after in (False, True):
                with self.subTest(suffix=suffix, after=after):
                    parent = self.root / f"{suffix}-{after}"
                    moved = self.root / f"{suffix}-{after}-moved"
                    parent.mkdir()
                    path = parent / f"memo.{suffix}"

                    def replace_on_sync(fd):
                        sync(fd)
                        if stat.S_ISDIR(os.fstat(fd).st_mode) == after:
                            parent.rename(moved)
                            parent.mkdir()
                            path.write_bytes(b"keep")

                    with patch("apps.native.notes_files.os.fsync", side_effect=replace_on_sync):
                        error = NotesError if after else OSError
                        with self.assertRaises(error) as caught:
                            if suffix == "json":
                                export_notes(store, path)
                            else:
                                export_document(store, path, note["id"], note["revision"])
                    self.assertEqual(path.read_bytes(), b"keep")
                    self.assertEqual(store.get(note["id"]), note)
                    self.assertEqual(store.get(trash["id"]), trash)
                    self.assertFalse(store.db.in_transaction)
                    self.assertEqual(len(os.listdir("/proc/self/fd")), before)
                    if after:
                        self.assertEqual(caught.exception.code, "export-sync-failed")
                        saved = moved / path.name
                        self.assertEqual(list(moved.iterdir()), [saved])
                        if suffix == "json":
                            restored = NotesStore(self.root / "restored.sqlite3")
                            try:
                                self.assertEqual(import_notes(restored, saved), {"added": 2, "skipped": 0, "conflicts": 0})
                                self.assertEqual(restored.get(note["id"]), note)
                                self.assertEqual(restored.get(trash["id"]), trash)
                            finally:
                                restored.close()
                        else:
                            prefix = "# " if suffix == "md" else ""
                            self.assertEqual(saved.read_text(encoding="utf-8"), prefix + "한글\n\n본문\n😀")
                    else:
                        self.assertEqual(list(moved.iterdir()), [])

    def test_published_name_replacement_reports_uncertainty(self):
        sync = os.fsync
        before = len(os.listdir('/proc/self/fd'))
        for replacement in ('missing', 'regular', 'symlink'):
            with self.subTest(replacement=replacement):
                path = self.root / (replacement + '.json')
                moved = self.root / (replacement + '-saved.json')

                def replace_on_sync(fd):
                    sync(fd)
                    if stat.S_ISDIR(os.fstat(fd).st_mode):
                        path.rename(moved)
                        if replacement == 'regular':
                            path.write_bytes(b'keep')
                        elif replacement == 'symlink':
                            path.symlink_to(moved)

                with patch('apps.native.notes_files.os.fsync', side_effect=replace_on_sync):
                    with self.assertRaisesRegex(NotesError, 'export-sync-failed'):
                        with publish_new_file(path) as stream:
                            stream.write(b'complete backup')
                self.assertEqual(moved.read_bytes(), b'complete backup')
                if replacement == 'missing':
                    self.assertFalse(path.exists())
                elif replacement == 'regular':
                    self.assertEqual(path.read_bytes(), b'keep')
                else:
                    self.assertTrue(path.is_symlink())
                    self.assertEqual(path.resolve(), moved)
                self.assertFalse(list(self.root.glob('.mallow-notes-*')))
                self.assertEqual(len(os.listdir('/proc/self/fd')), before)

    def test_content_changed_during_sync_does_not_report_success(self):
        import time

        sync = os.fsync
        original = b'complete backup'
        before = len(os.listdir('/proc/self/fd'))
        for after_publication in (False, True):
            for replacement in (b'', b'changed content'):
                with self.subTest(after_publication=after_publication, replacement=replacement):
                    path = self.root / f'content-{after_publication}-{len(replacement)}.json'

                    def change_on_sync(fd):
                        sync(fd)
                        if stat.S_ISDIR(os.fstat(fd).st_mode) != after_publication:
                            return
                        target = path if after_publication else next(self.root.glob('.mallow-notes-*'))
                        info = target.stat()
                        # Allow the filesystem's ctime clock to advance.
                        time.sleep(.02)
                        target.write_bytes(replacement)
                        # Even an edit restoring mtime must not masquerade as
                        # an unchanged file: ctime captures the observed edit.
                        os.utime(target, ns=(info.st_atime_ns, info.st_mtime_ns))
                        self.assertEqual(target.stat().st_ino, info.st_ino)
                        self.assertNotEqual(target.stat().st_ctime_ns, info.st_ctime_ns)

                    with patch('apps.native.notes_files.os.fsync', side_effect=change_on_sync):
                        error = NotesError if after_publication else OSError
                        with self.assertRaises(error) as caught:
                            with publish_new_file(path) as stream:
                                stream.write(original)
                    if after_publication:
                        self.assertEqual(caught.exception.code, 'export-sync-failed')
                        self.assertEqual(path.read_bytes(), replacement)
                        path.unlink()
                    else:
                        self.assertFalse(path.exists())
                    self.assertFalse(list(self.root.glob('.mallow-notes-*')))
                    self.assertEqual(len(os.listdir('/proc/self/fd')), before)

    def test_late_collision_and_preflight_refuse_without_overwrite(self):
        with self.assertRaises(FileExistsError):
            with publish_new_file(self.path) as stream:
                stream.write(b'new')
                self.path.write_bytes(b'keep')
        self.assertEqual(self.path.read_bytes(), b'keep')
        with self.assertRaises(FileExistsError):
            with publish_new_file(self.path):
                self.fail('existing names must be detected before writing')
        self.assertEqual(list(self.root.iterdir()), [self.path])


    def test_publish_links_the_pinned_file_descriptor(self):
        real_link = os.link

        def check_source(source, destination, **kwargs):
            self.assertTrue(source.startswith("/proc/self/fd/"))
            self.assertTrue(kwargs["follow_symlinks"])
            self.assertEqual(os.fstat(int(source.rsplit("/", 1)[-1])).st_mode & 0o777, 0o600)
            return real_link(source, destination, **kwargs)

        with patch("os.link", side_effect=check_source):
            self.publish()
        self.assertEqual(self.path.read_bytes(), b"complete backup")


class NotesStagingTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.path = self.root / '한글 backup.json'

    def publish(self):
        with publish_new_file(self.path) as stream:
            stream.write(b'complete backup')

    def replace_stage(self, kind):
        stage = next(self.root.glob('.mallow-notes-*'))
        saved = self.root / 'original-staged'
        stage.rename(saved)
        if kind == 'file':
            stage.write_bytes(b'foreign')
        else:
            stage.symlink_to(saved)
        return stage, saved

    def test_replaced_stage_before_publication_is_not_deleted(self):
        sync = os.fsync
        for kind in ('file', 'symlink'):
            with self.subTest(kind=kind):
                replaced = []

                def replace(fd):
                    sync(fd)
                    if stat.S_ISREG(os.fstat(fd).st_mode):
                        replaced.extend(self.replace_stage(kind))

                with patch('os.fsync', side_effect=replace), self.assertRaises(OSError):
                    self.publish()
                stage, saved = replaced
                self.assertFalse(self.path.exists())
                self.assertEqual(saved.read_bytes(), b'complete backup')
                self.assertEqual(stage.is_symlink(), kind == 'symlink')
                self.assertEqual(stage.read_bytes(), b'foreign' if kind == 'file' else b'complete backup')
                stage.unlink()
                saved.unlink()

    def test_link_uses_pinned_inode_even_if_stage_name_changes(self):
        link = os.link
        replaced = []

        def replace(*args, **kwargs):
            replaced.extend(self.replace_stage('file'))
            return link(*args, **kwargs)

        with patch('os.link', side_effect=replace), self.assertRaisesRegex(NotesError, 'export-sync-failed'):
            self.publish()
        stage, saved = replaced
        self.assertEqual(self.path.read_bytes(), b'complete backup')
        self.assertEqual(saved.read_bytes(), b'complete backup')
        self.assertTrue(os.path.samefile(saved, self.path))
        self.assertEqual(stage.read_bytes(), b'foreign')

    def test_cleanup_error_after_link_still_syncs_and_reports_uncertainty(self):
        unlink, sync = os.unlink, os.fsync
        synced = []

        def fail_stage(path, *args, **kwargs):
            if str(path).startswith('.mallow-notes-'):
                raise OSError(errno.EIO, 'cleanup failure')
            return unlink(path, *args, **kwargs)

        def observe(fd):
            synced.append(stat.S_ISDIR(os.fstat(fd).st_mode))
            sync(fd)

        with patch('os.unlink', side_effect=fail_stage), patch('os.fsync', side_effect=observe):
            with self.assertRaisesRegex(NotesError, 'export-sync-failed'):
                self.publish()
        self.assertEqual(synced, [False, True])
        self.assertEqual(self.path.read_bytes(), b'complete backup')
        self.assertTrue(os.path.samefile(self.path, next(self.root.glob('.mallow-notes-*'))))

    def test_success_and_collision_remain_nonreplacing(self):
        self.publish()
        self.assertEqual(self.path.read_bytes(), b'complete backup')
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        with self.assertRaises(FileExistsError):
            self.publish()
        self.assertEqual(self.path.read_bytes(), b'complete backup')
        self.assertFalse(list(self.root.glob('.mallow-notes-*')))
