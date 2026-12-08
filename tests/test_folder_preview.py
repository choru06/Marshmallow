import os
from pathlib import Path
import sys
import shutil
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'companion-shell'))
import favorite_folders as folders
import recent_files as recent


class FolderPreviewTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.root = self.base / 'Work'
        self.root.mkdir()
        self.target = self.root / '모델 #% .txt'
        self.target.write_text('한글\n' * 40, encoding='utf-8')

    def preview(self, path=None):
        return folders.main(['preview-result', str(self.root), str(path or self.target)])

    def test_text_preview_without_recent_history(self):
        value = self.preview()
        self.assertEqual(value['path'], str(self.target))
        self.assertEqual(value['kind'], 'text')
        self.assertTrue(value['truncated'])
        self.assertEqual(len(value['text'].split('\n')), 24)
        self.assertEqual(self.target.read_text(), '한글\n' * 40)

    def test_invalid_scope_and_unsafe_file_types(self):
        other = self.base / 'outside.txt'
        other.write_text('outside')
        hidden = self.root / '.hidden.txt'
        hidden.write_text('private')
        link = self.root / 'link.txt'
        link.symlink_to(other)
        pipe = self.root / 'pipe.txt'
        os.mkfifo(pipe)
        directory = self.root / 'directory.txt'
        directory.mkdir()
        ancestor = self.root / 'alias'
        ancestor.symlink_to(self.base, target_is_directory=True)
        executable = self.root / 'exec.txt'
        executable.write_text('not previewed')
        executable.chmod(0o700)
        unsupported = self.root / 'model.blend'
        unsupported.write_bytes(b'blend')
        for path in (other, hidden, link, pipe, directory, ancestor / 'outside.txt', executable, unsupported, self.root / 'gone.txt'):
            with self.subTest(path=path), self.assertRaises(folders.FolderError):
                self.preview(path)

    def test_replacement_before_pin_never_opens_fifo_for_reading(self):
        real_open = os.open
        flags_seen = []
        def replace(path, flags, *args, **kwargs):
            if path == self.target.name:
                self.target.unlink()
                os.mkfifo(self.target)
                flags_seen.append(flags)
            return real_open(path, flags, *args, **kwargs)
        before = len(os.listdir('/proc/self/fd'))
        with patch.object(folders.os, 'open', side_effect=replace), \
                patch.object(recent, 'text_preview') as decode, self.assertRaises(folders.FolderError):
            self.preview()
        decode.assert_not_called()
        self.assertEqual(len(flags_seen), 1)
        self.assertTrue(flags_seen[0] & os.O_PATH)
        self.assertEqual(len(os.listdir('/proc/self/fd')), before)

    def test_content_open_uses_validated_descriptor(self):
        real_open = os.open
        leaf_opens = []
        proc_opens = []
        def record(path, flags, *args, **kwargs):
            fd = real_open(path, flags, *args, **kwargs)
            if path == self.target.name:
                leaf_opens.append((fd, flags))
            elif str(path).startswith('/proc/self/fd/'):
                proc_opens.append((str(path), flags))
                self.assertEqual(os.fstat(fd).st_ino, self.target.stat().st_ino)
            return fd
        before = len(os.listdir('/proc/self/fd'))
        with patch.object(folders.os, 'open', side_effect=record):
            value = self.preview()
        self.assertEqual(value['kind'], 'text')
        self.assertEqual(len(leaf_opens), 1)
        pin, flags = leaf_opens[0]
        self.assertTrue(flags & os.O_PATH)
        self.assertEqual(len(proc_opens), 1)
        self.assertEqual(proc_opens[0][0], f'/proc/self/fd/{pin}')
        self.assertFalse(proc_opens[0][1] & os.O_PATH)
        self.assertEqual(len(os.listdir('/proc/self/fd')), before)

    def test_replacement_before_reopen_is_rejected_without_decoding(self):
        real_open = os.open
        reopened = []
        def replace(path, flags, *args, **kwargs):
            if str(path).startswith('/proc/self/fd/'):
                self.target.rename(self.root / 'retired.txt')
                os.mkfifo(self.target)
                reopened.append(True)
            return real_open(path, flags, *args, **kwargs)
        before = len(os.listdir('/proc/self/fd'))
        with patch.object(folders.os, 'open', side_effect=replace), \
                patch.object(recent, 'text_preview', return_value={'kind': 'text'}) as decode, \
                self.assertRaises(folders.FolderError):
            self.preview()
        self.assertEqual(reopened, [True])
        decode.assert_not_called()
        self.assertEqual(len(os.listdir('/proc/self/fd')), before)

    def test_reopen_failure_closes_all_descriptors(self):
        real_open = os.open
        attempted = []
        def fail(path, flags, *args, **kwargs):
            if str(path).startswith('/proc/self/fd/'):
                attempted.append(True)
                raise PermissionError('simulated reopen failure')
            return real_open(path, flags, *args, **kwargs)
        before = len(os.listdir('/proc/self/fd'))
        with patch.object(folders.os, 'open', side_effect=fail), \
                patch.object(recent, 'text_preview') as decode, self.assertRaises(folders.FolderError):
            self.preview()
        self.assertEqual(attempted, [True])
        decode.assert_not_called()
        self.assertEqual(len(os.listdir('/proc/self/fd')), before)

    def test_replacement_during_read_is_rejected(self):
        original = recent.text_preview
        def replace(stream):
            result = original(stream)
            self.target.unlink()
            self.target.write_text('replacement')
            return result
        with patch.object(recent, 'text_preview', side_effect=replace), self.assertRaises(folders.FolderError):
            self.preview()

    def test_ancestor_replacement_during_read_is_rejected(self):
        parent = self.root / 'Assets'
        parent.mkdir()
        target = parent / 'file.txt'
        target.write_text('original')
        original = recent.text_preview
        def replace(stream):
            result = original(stream)
            parent.rename(self.root / 'Moved')
            parent.mkdir()
            (parent / 'file.txt').write_text('replacement')
            return result
        with patch.object(recent, 'text_preview', side_effect=replace), self.assertRaises(folders.FolderError):
            self.preview(target)

    def test_image_and_pdf_limits_before_decoding(self):
        for suffix, decoder in (('.png', 'image_preview'), ('.pdf', 'pdf_preview')):
            path = self.root / ('large' + suffix)
            with path.open('wb') as stream:
                stream.truncate(16 * 1024 * 1024 + 1)
            with patch.object(recent, decoder) as decode, self.assertRaises(folders.FolderError):
                self.preview(path)
            decode.assert_not_called()

    def test_image_preview_reuses_existing_thumbnail(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest('Pillow unavailable')
        import base64
        import io
        path = self.root / 'render.png'
        Image.new('RGB', (640, 320), 'red').save(path)
        value = self.preview(path)
        self.assertEqual((value['kind'], value['width'], value['height']), ('image', 640, 320))
        with Image.open(io.BytesIO(base64.b64decode(value['png']))) as image:
            self.assertEqual(image.size, (320, 160))

    def test_pdf_preview_reuses_first_page_renderer(self):
        if not shutil.which('pdftoppm'):
            self.skipTest('Poppler unavailable')
        try:
            from PIL import Image
        except ImportError:
            self.skipTest('Pillow unavailable')
        path = self.root / 'document.pdf'
        Image.new('RGB', (640, 320), 'red').save(path, 'PDF', save_all=True,
                                                append_images=[Image.new('RGB', (320, 640), 'blue')])
        value = self.preview(path)
        self.assertEqual((value['kind'], value['width'], value['height']), ('pdf', 320, 160))


if __name__ == '__main__':
    unittest.main()
