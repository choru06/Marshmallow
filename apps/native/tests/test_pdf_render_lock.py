"""Exercise the real PDFium renderer and its PNG ownership boundary."""
import io
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Event
import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw
from pypdfium2 import PdfDocument
from apps.native.pdf_core import Page, load_document, render_page


def fixture():
    image = Image.new('RGB', (131, 203), '#bcdafa')
    try:
        draw = ImageDraw.Draw(image)
        draw.rectangle((7, 11, 90, 50), fill='#ef3456')
        draw.ellipse((24, 66, 111, 180), fill='#25a461')
        out = io.BytesIO()
        image.save(out, format='PDF')
        return out.getvalue()
    finally:
        image.close()


def reference_png(document, page, longest):
    with PdfDocument(document.data) as pdf, closing(pdf[page.number]) as source:
        w, h = source.get_size()
        with closing(source.render(scale=longest / max(w, h), rotation=page.turns * 90,
                                   may_draw_forms=False)) as bitmap:
            out = io.BytesIO()
            bitmap.to_pil().save(out, format='PNG')
            return out.getvalue()


class PdfRenderLockTests(unittest.TestCase):
    def setUp(self):
        self.data = fixture()
        self.document = load_document('color.pdf', self.data)

    def test_document_load_can_finish_while_png_encoding_is_paused(self):
        entered, resume = Event(), Event()
        save = Image.Image.save
        expected = reference_png(self.document, Page(0, 0), 1600)

        def paused(image, *args, **kwargs):
            entered.set()
            if not resume.wait(10):
                raise AssertionError('PNG gate timeout')
            return save(image, *args, **kwargs)

        with patch.object(Image.Image, 'save', paused):
            with ThreadPoolExecutor(max_workers=2) as pool:
                rendered = pool.submit(render_page, (self.document,), Page(0, 0), 1600)
                try:
                    self.assertTrue(entered.wait(5))
                    loaded = pool.submit(load_document, 'second.pdf', self.data)
                    self.assertEqual(loaded.result(timeout=2).count, 1)
                finally:
                    resume.set()
                self.assertEqual(rendered.result(timeout=5), expected)

    def test_png_bytes_match_locked_reference_for_all_turns_and_sizes(self):
        for turns in range(4):
            for longest in (32, 160, 257, 1600, 2000):
                with self.subTest(turns=turns, longest=longest):
                    page = Page(0, 0, turns)
                    self.assertEqual(render_page((self.document,), page, longest),
                                     reference_png(self.document, page, longest))

    def test_encoding_failure_does_not_prevent_next_render(self):
        page = Page(0, 0)
        expected = reference_png(self.document, page, 160)
        with patch.object(Image.Image, 'save', side_effect=OSError('encode failure')):
            with self.assertRaisesRegex(OSError, 'encode failure'):
                render_page((self.document,), page, 160)
        self.assertEqual(render_page((self.document,), page, 160), expected)
