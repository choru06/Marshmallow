# SPDX-License-Identifier: MIT
"""Copy only an explicitly returned, validated screenshot; never delete the source."""
import errno
import os
import stat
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

    def test_invalid_source_is_rejected_before_content_open(self):
        fifo = self.root / 'fifo.png'
        os.mkfifo(fifo)
        link = self.root / 'link.png'
        link.symlink_to(self.source)
        directory = self.root / 'directory.png'
        directory.mkdir()
        empty = self.root / 'empty.png'
        empty.touch()
        hard = self.root / 'hard.png'
        hard.write_bytes(PNG)
        os.link(hard, self.root / 'alias.png')
        for source in (fifo, link, directory, empty, hard, self.source):
            with self.subTest(source=source.name), \
                 patch.object(capture, 'portal_screenshot', return_value=source), \
                 patch.object(capture, 'MAX_SCREENSHOT_BYTES', len(PNG) - 1 if source == self.source else 1024), \
                 patch.object(capture.os, 'open', wraps=os.open) as opened:
                with self.assertRaises((OSError, ValueError)):
                    self.save()
                opened.assert_called_once_with(source, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC)
                self.assertFalse(self.folder.exists())

    def test_reopen_uses_pinned_inode_and_closes_descriptors(self):
        real_open = os.open
        descriptors = []

        def record(path, flags, *args, **kwargs):
            fd = real_open(path, flags, *args, **kwargs)
            descriptors.append((path, flags, fd))
            return fd

        with patch.object(capture, 'portal_screenshot', return_value=self.source), \
             patch.object(capture.os, 'open', side_effect=record):
            result = self.save()
        self.assertEqual(Path(result['path']).read_bytes(), PNG)
        self.assertEqual(descriptors[0][:2], (self.source, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC))
        self.assertEqual(descriptors[1][:2], (f'/proc/self/fd/{descriptors[0][2]}',
                                              os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC))
        for _, _, fd in descriptors:
            with self.assertRaises(OSError):
                os.fstat(fd)
        self.assertEqual(self.source.read_bytes(), PNG)

    def test_source_changed_before_reopen_is_rejected(self):
        real_open = os.open
        descriptors = []

        def change(path, flags, *args, **kwargs):
            if descriptors:
                self.source.write_bytes(PNG + b'changed')
            fd = real_open(path, flags, *args, **kwargs)
            descriptors.append(fd)
            return fd

        with patch.object(capture, 'portal_screenshot', return_value=self.source), \
             patch.object(capture.os, 'open', side_effect=change):
            with self.assertRaisesRegex(ValueError, 'Screenshot changed'):
                self.save()
        self.assertFalse(self.folder.exists())
        self.assertEqual(self.source.read_bytes(), PNG + b'changed')
        self.assertEqual(len(descriptors), 2)
        for fd in descriptors:
            with self.assertRaises(OSError):
                os.fstat(fd)

    def test_cancel_while_copying_cleans_only_own_reservation(self):
        self.folder.mkdir()
        old = self.folder / 'existing.png'
        old.write_bytes(PNG)
        with patch.object(capture, 'portal_screenshot', return_value=self.source):
            with self.assertRaises(PortalCancelled):
                self.save(lambda: len(list(self.folder.iterdir())) > 1)
        self.assertEqual(list(self.folder.iterdir()), [old])
        self.assertEqual(self.source.read_bytes(), PNG)


    def test_replaced_capture_name_survives_failure(self):
        for replacement in ('regular', 'symlink'):
            with self.subTest(replacement=replacement):
                self.folder = self.root / replacement
                self.folder.mkdir()
                saved = self.root / (replacement + '-moved.png')
                unrelated = self.root / (replacement + '-unrelated.png')
                unrelated.write_bytes(b'keep')
                names = []
                before = len(os.listdir('/proc/self/fd'))

                def replace_on_validation(fd):
                    info = validate(fd)
                    if not os.path.samestat(info, self.source.stat()):
                        target = next(self.folder.iterdir())
                        names.append(target)
                        target.rename(saved)
                        if replacement == 'regular':
                            target.write_bytes(b'keep')
                        else:
                            target.symlink_to(unrelated)
                    return info

                with patch.object(capture, 'portal_screenshot', return_value=self.source):
                    with self.assertRaisesRegex(ValueError, 'Saved screenshot changed'):
                        capture.save_screenshot(lambda: self.folder, replace_on_validation, lambda: False)
                self.assertEqual(len(names), 1)
                self.assertEqual(names[0].read_bytes(), b'keep')
                self.assertEqual(names[0].is_symlink(), replacement == 'symlink')
                self.assertEqual(saved.read_bytes(), PNG)
                self.assertEqual(unrelated.read_bytes(), b'keep')
                self.assertEqual(self.source.read_bytes(), PNG)
                self.assertEqual(len(os.listdir('/proc/self/fd')), before)

    def test_moved_destination_cancellation_cleans_original_not_replacement(self):
        self.folder.mkdir()
        moved = self.root / 'Moved'
        names = []
        before = len(os.listdir('/proc/self/fd'))

        def cancelled():
            if not names and list(self.folder.iterdir()):
                target = next(self.folder.iterdir())
                names.append(target)
                self.folder.rename(moved)
                self.folder.mkdir()
                target.write_bytes(b'keep')
                return True
            return False

        with patch.object(capture, 'portal_screenshot', return_value=self.source):
            with self.assertRaises(PortalCancelled):
                self.save(cancelled)
        self.assertEqual(len(names), 1)
        self.assertEqual(names[0].read_bytes(), b'keep')
        self.assertEqual(list(moved.iterdir()), [])
        self.assertEqual(self.source.read_bytes(), PNG)
        self.assertEqual(len(os.listdir('/proc/self/fd')), before)

    def test_destination_changed_at_final_cancel_check_is_rejected(self):
        self.folder.mkdir()
        moved = self.root / 'Moved'
        names = []
        before = len(os.listdir('/proc/self/fd'))

        def cancelled():
            if not names:
                for target in self.folder.iterdir():
                    if target.read_bytes() == PNG:
                        names.append(target)
                        self.folder.rename(moved)
                        self.folder.mkdir()
                        target.write_bytes(b'keep')
            return False

        with patch.object(capture, 'portal_screenshot', return_value=self.source):
            with self.assertRaisesRegex(ValueError, 'Saved screenshot changed'):
                self.save(cancelled)
        self.assertEqual(len(names), 1)
        self.assertEqual(names[0].read_bytes(), b'keep')
        self.assertEqual(list(moved.iterdir()), [])
        self.assertEqual(self.source.read_bytes(), PNG)
        self.assertEqual(len(os.listdir('/proc/self/fd')), before)


class PublicationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = self.root / 'portal.png'
        self.source.write_bytes(PNG + b'x' * (2 * 1024 * 1024))
        self.folder = self.root / 'Screenshots'
        self.folder.mkdir()
        portal = patch.object(capture, 'portal_screenshot', return_value=self.source)
        portal.start()
        self.addCleanup(portal.stop)

    def save(self, cancelled=lambda: False, validator=validate):
        return capture.save_screenshot(lambda: self.folder, validator, cancelled)

    def test_no_public_png_before_copy_completes(self):
        def observe():
            self.assertEqual(list(self.folder.glob('marshmallow-*.png')), [])
            return False
        result = self.save(observe)
        self.assertEqual(Path(result['path']).read_bytes(), self.source.read_bytes())
        self.assertEqual(list(self.folder.iterdir()), [Path(result['path'])])

    def test_file_sync_precedes_exclusive_link_and_directory_sync(self):
        events = []
        sync, link = os.fsync, os.link
        def sync_record(fd):
            events.append('dir' if stat.S_ISDIR(os.fstat(fd).st_mode) else 'file')
            sync(fd)
        def link_record(*args, **kwargs):
            events.append('link')
            self.assertTrue(str(args[0]).startswith('/proc/self/fd/'))
            link(*args, **kwargs)
        with patch.object(os, 'fsync', side_effect=sync_record), patch.object(os, 'link', side_effect=link_record):
            result = self.save()
        self.assertEqual(events, ['file', 'link', 'dir'])
        self.assertEqual(Path(result['path']).stat().st_nlink, 1)

    def test_new_parent_directories_are_synced(self):
        self.folder = self.root / 'Pictures' / 'Screenshots'
        directories = []
        sync = os.fsync
        def record(fd):
            if stat.S_ISDIR(os.fstat(fd).st_mode):
                directories.append(Path(os.readlink(f'/proc/self/fd/{fd}')))
            sync(fd)
        with patch.object(os, 'fsync', side_effect=record):
            self.save()
        self.assertEqual(directories, [self.folder, self.folder.parent, self.root])

    def test_file_sync_failure_never_publishes(self):
        with patch.object(os, 'fsync', side_effect=OSError('disk error')):
            with self.assertRaises(OSError):
                self.save()
        self.assertEqual(list(self.folder.iterdir()), [])
        self.assertTrue(self.source.exists())

    def test_directory_sync_failure_preserves_completed_file(self):
        sync = os.fsync
        def fail(fd):
            if stat.S_ISDIR(os.fstat(fd).st_mode):
                raise OSError('directory sync failed')
            sync(fd)
        with patch.object(os, 'fsync', side_effect=fail):
            with self.assertRaises(OSError):
                self.save()
        files = list(self.folder.iterdir())
        self.assertEqual(len(files), 1)
        self.assertEqual(files[0].suffix, '.png')
        self.assertEqual(files[0].read_bytes(), self.source.read_bytes())

    def test_stage_replaced_during_link_never_publishes_foreign_data(self):
        real_link = os.link
        moved = self.root / 'moved.png'
        def replace_stage(*args, **kwargs):
            stage = next(self.folder.iterdir())
            stage.rename(moved)
            stage.write_bytes(b'foreign')
            real_link(*args, **kwargs)
        with patch.object(os, 'link', side_effect=replace_stage):
            with self.assertRaises((OSError, ValueError)):
                self.save()
        self.assertEqual(moved.read_bytes(), self.source.read_bytes())
        files = list(self.folder.iterdir())
        self.assertTrue(any(p.read_bytes() == b'foreign' for p in files))
        self.assertTrue(all(p.read_bytes() != b'foreign' for p in self.folder.glob('marshmallow-*.png')))

    def test_destination_replaced_after_publication_is_not_success(self):
        sync = os.fsync
        retired = self.root / 'retired'
        def replace_folder(fd):
            sync(fd)
            if stat.S_ISDIR(os.fstat(fd).st_mode):
                self.folder.rename(retired)
                self.folder.mkdir()
        with patch.object(os, 'fsync', side_effect=replace_folder):
            with self.assertRaises((OSError, ValueError)):
                self.save()
        self.assertEqual(list(self.folder.iterdir()), [])
        files = list(retired.iterdir())
        self.assertEqual(len(files), 1)
        self.assertEqual(files[0].read_bytes(), self.source.read_bytes())

    def test_published_name_replaced_during_sync_is_not_success(self):
        sync = os.fsync
        moved = self.root / 'saved.png'
        def replace_output(fd):
            sync(fd)
            if stat.S_ISDIR(os.fstat(fd).st_mode):
                public = next(self.folder.glob('marshmallow-*.png'))
                public.rename(moved)
                public.write_bytes(b'foreign')
        with patch.object(os, 'fsync', side_effect=replace_output):
            with self.assertRaises((OSError, ValueError)):
                self.save()
        self.assertEqual(moved.read_bytes(), self.source.read_bytes())
        self.assertEqual(next(self.folder.iterdir()).read_bytes(), b'foreign')


class CaptureFaultTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = self.root / 'portal.png'
        self.source.write_bytes(b'fixture screenshot')
        self.folder = self.root / 'Screenshots'
        self.folder.mkdir()
        self.enterContext(patch.object(capture, 'portal_screenshot', return_value=self.source))

    def save(self, cancelled=lambda: False):
        return capture.save_screenshot(lambda: self.folder, os.fstat, cancelled)

    def test_failed_source_wrapper_closes_both_descriptors(self):
        before = len(os.listdir('/proc/self/fd'))
        for _ in range(10):
            with patch.object(os, 'fdopen', side_effect=OSError(errno.ENOMEM, 'fixture')):
                with self.assertRaises(OSError):
                    self.save()
        self.assertEqual(len(os.listdir('/proc/self/fd')), before)
        self.assertEqual(list(self.folder.iterdir()), [])
        self.assertEqual(self.source.read_bytes(), b'fixture screenshot')
        result = self.save()
        self.assertEqual(Path(result['path']).read_bytes(), self.source.read_bytes())

    def test_cancel_during_final_directory_check_prevents_publication(self):
        original = capture.check_directory
        retired = False

        def check(*args):
            nonlocal retired
            original(*args)
            retired = True

        with patch.object(capture, 'check_directory', side_effect=check):
            with self.assertRaises(PortalCancelled):
                self.save(lambda: retired)
        self.assertEqual(list(self.folder.iterdir()), [])
        self.assertEqual(self.source.read_bytes(), b'fixture screenshot')

    def test_cancel_after_publication_preserves_completed_file(self):
        original = os.link
        retired = False

        def link(*args, **kwargs):
            nonlocal retired
            original(*args, **kwargs)
            retired = True

        with patch.object(os, 'link', side_effect=link):
            result = self.save(lambda: retired)
        self.assertEqual(Path(result['path']).read_bytes(), self.source.read_bytes())
        self.assertEqual(list(self.folder.iterdir()), [Path(result['path'])])


if __name__ == '__main__':
    unittest.main()
