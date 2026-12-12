"""Only explicit local absolute PDF paths can reach worker I/O."""
from pathlib import Path
from contextlib import contextmanager
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from PySide6.QtCore import QUrl
from apps.native import pdf_host as module


class HostHarness:
    openPdf = module.PdfHost.openPdf
    _save = module.PdfHost._save

    def __init__(self):
        self.busy = False
        self._status = 'unchanged'
        self.changed = Mock()
        self._start = Mock()
        self._documents = ('document',)
        self._pages = ('page',)
        self._dirty = True


class PdfLocalPathTests(unittest.TestCase):
    def test_ambiguous_file_urls_never_submit_work(self):
        for value in ('file:relative.pdf', 'file://server/tmp/example.pdf',
                      'file:///tmp/example.pdf?token=1', 'file:///tmp/example.pdf#page=2',
                      'file:////server/tmp/example.pdf', 'https://example.org/example.pdf',
                      'file:///tmp/example%00.pdf', 'file:///tmp/example.pdf?',
                      'file:///tmp/example.pdf#'):
            for action in ('open', 'save'):
                with self.subTest(url=value, action=action):
                    host = HostHarness()
                    url = QUrl(value)
                    if action == 'open':
                        host.openPdf(url, False)
                    else:
                        host._save(url, host._pages, False)
                    host._start.assert_not_called()
                    host.changed.emit.assert_called_once()
                    self.assertIn('로컬', host._status)
                    self.assertTrue(host._dirty)

    def test_literal_reserved_characters_preserved_for_open_and_save(self):
        with TemporaryDirectory() as directory:
            source = Path(directory) / '한글 #?%.PDF'
            output = Path(directory) / '다른 #?%.pdf'
            source.write_bytes(b'original')
            host = HostHarness()
            with patch.object(module, 'read_regular_file', side_effect=lambda p, *args: p.read_bytes()) as read, \
                    patch.object(module, 'load_document', return_value='loaded'), \
                    patch.object(module, 'append_document', return_value=('docs', 'pages')):
                host.openPdf(QUrl.fromLocalFile(str(source)), False)
                work, _, _ = host._start.call_args.args
                self.assertEqual(work(), ('docs', 'pages'))
                self.assertEqual(read.call_args.args[0], source)
            host._start.reset_mock()

            @contextmanager
            def publish(path):
                self.assertEqual(path, output)
                with path.open('xb') as stream:
                    yield stream

            with patch.object(module, 'publish_new_file', side_effect=publish), \
                    patch.object(module, 'export_pdf_checked', side_effect=lambda d, p, f: f.write(b'export')):
                host._save(QUrl.fromLocalFile(str(output)), host._pages, False)
                work, done, _ = host._start.call_args.args
                work()
                done(None)
            self.assertEqual(output.read_bytes(), b'export')
            self.assertEqual(source.read_bytes(), b'original')
            self.assertFalse(host._dirty)

    def test_extension_and_busy_contracts_remain(self):
        host = HostHarness()
        url = QUrl.fromLocalFile('/tmp/example.txt')
        host.openPdf(url, False)
        self.assertEqual(host._status, 'PDF 파일을 선택하세요.')
        host._save(url, host._pages, False)
        self.assertEqual(host._status, 'PDF 확장자로 저장하세요.')
        host._start.assert_not_called()
        host.changed.reset_mock()
        host.busy = True
        host.openPdf(QUrl('file:relative.pdf'), False)
        host._save(QUrl('file:relative.pdf'), host._pages, False)
        host.changed.emit.assert_not_called()
        host.busy = False
        host._save(QUrl('file:relative.pdf'), (), False)
        host.changed.emit.assert_not_called()
        host._start.assert_not_called()
