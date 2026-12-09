"""Real PDFium callback failure must stop atomic file publication."""
import errno
from io import BytesIO
from pathlib import Path
import tempfile
import unittest
from contextlib import closing

from apps.native import pdf_core as core
from apps.native.notes_files import publish_new_file


class BrokenTarget:
    def __init__(self, target, short):
        self.target = target
        self.short = short
        self.calls = 0

    def write(self, data):
        self.calls += 1
        if self.calls == 1:
            # Write a prefix successfully, then fail this callback.
            prefix = bytes(data[:max(0,len(data)-1)])
            self.target.write(prefix)
            if self.short:
                return len(prefix)
            raise OSError(errno.ENOSPC, 'disk full')
        raise AssertionError('write continued after failure')


class CheckedExportTests(unittest.TestCase):
    def setUp(self):
        out = BytesIO()
        with core.pdfium.PdfDocument.new() as document:
            for width in (100,200,300):
                with closing(document.new_page(width,200)):
                    pass
            document.save(out)
        self.docs = (core.Document('a.pdf',out.getvalue(),3),)
        self.pages = (core.Page(0,2,1), core.Page(0,0))

    def test_real_pdfium_write_and_short_write_prevent_publication(self):
        for short in (False,True):
            with self.subTest(short=short), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp)/'result.pdf'
                with self.assertRaisesRegex(OSError,'short PDF write' if short else 'disk full'):
                    with publish_new_file(path) as target:
                        broken = BrokenTarget(target,short)
                        core.export_pdf_checked(self.docs,self.pages,broken)
                self.assertEqual(broken.calls,1)
                self.assertFalse(path.exists())
                self.assertEqual(list(Path(tmp).iterdir()),[])

    def test_successful_publication_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'result.pdf'
            with publish_new_file(path) as target:
                core.export_pdf_checked(self.docs,self.pages,target)
            before = path.read_bytes()
            with core.pdfium.PdfDocument(before) as document:
                self.assertEqual(len(document),2)
                with closing(document[0]) as page:
                    self.assertEqual(page.get_size(),(200,300))
                    self.assertEqual(page.get_rotation(),90)
            with self.assertRaises(FileExistsError):
                with publish_new_file(path) as target:
                    core.export_pdf_checked(self.docs,self.pages,target)
            self.assertEqual(path.read_bytes(),before)

    def test_error_identity_preserved_across_callback(self):
        error = OSError(errno.EIO,'first error')
        class Target:
            def write(self,data):
                raise error
        with self.assertRaises(OSError) as failure:
            core.export_pdf_checked(self.docs,self.pages,Target())
        self.assertIs(failure.exception,error)


if __name__ == '__main__':
    unittest.main()
