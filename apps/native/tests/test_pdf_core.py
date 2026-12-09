import io
from contextlib import closing
import unittest
from pypdfium2 import PdfDocument
from apps.native.pdf_core import load_document, append_document, render_page, export_pdf, search_pages, Page, page_indices, PdfTextCache


def fixture(*sizes):
    out = io.BytesIO()
    with PdfDocument.new() as doc:
        for w, h in sizes:
            with closing(doc.new_page(w, h)):
                pass
        doc.save(out)
    return out.getvalue()


class PdfTests(unittest.TestCase):
    def test_page_operations(self):
        a = load_document('a.pdf', fixture((100, 200), (200, 300)))
        b = load_document('b.pdf', fixture((400, 500)))
        docs, pages = append_document((), (), a)
        docs, pages = append_document(docs, pages, b)
        self.assertEqual(len(pages), 3)
        data = render_page(docs, Page(0, 0, 1), 160)
        self.assertTrue(data.startswith(b'\x89PNG'))
        from PIL import Image
        self.assertEqual(Image.open(io.BytesIO(data)).size, (160, 80))
        out = io.BytesIO()
        export_pdf(docs, (pages[2], Page(0, 0, 1)), out)
        with PdfDocument(out.getvalue()) as pdf:
            self.assertEqual(len(pdf), 2)
            with closing(pdf[0]) as first, closing(pdf[1]) as second:
                self.assertEqual(first.get_size(), (400, 500))
                self.assertEqual(second.get_rotation(), 90)
                self.assertEqual(second.get_size(), (200, 100))
        self.assertEqual(search_pages(docs, pages, 'not present'), [])

    def test_reject_invalid(self):
        with self.assertRaises(ValueError):
            load_document('x.pdf', b'not PDF')
        with self.assertRaises(ValueError):
            export_pdf((), (), io.BytesIO())

    def test_text_search(self):
        stream = b'BT /F1 12 Tf 10 30 Td (Marshmallow) Tj ET'
        objects = [b'<< /Type /Catalog /Pages 2 0 R >>',
                   b'<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
                   b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 100 100] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>',
                   b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>',
                   b'<< /Length ' + str(len(stream)).encode() + b' >>\nstream\n' + stream + b'\nendstream']
        data = b'%PDF-1.4\n'
        offsets = [0]
        for i, obj in enumerate(objects, 1):
            offsets.append(len(data))
            data += str(i).encode() + b' 0 obj\n' + obj + b'\nendobj\n'
        xref = len(data)
        data += b'xref\n0 6\n0000000000 65535 f \n'
        for offset in offsets[1:]:
            data += f'{offset:010d} 00000 n \n'.encode()
        data += b'trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n' + str(xref).encode() + b'\n%%EOF\n'
        document = load_document('text.pdf', data)
        docs, pages = append_document((), (), document)
        self.assertEqual(search_pages(docs, pages, 'mallow'), [0])
        self.assertEqual(search_pages(docs, pages, 'MARSHMALLOW'), [0])
        self.assertEqual(search_pages(docs, pages, 'missing'), [])
        from unittest.mock import patch
        cache = PdfTextCache()
        docs, pages = append_document(docs, pages, load_document('blank.pdf', fixture((100, 100))))
        self.assertEqual(search_pages(docs, pages, 'mallow', cache=cache), [0])
        with patch('apps.native.pdf_core.pdfium.PdfDocument', side_effect=AssertionError('warm search reopened PDF')):
            self.assertEqual(search_pages(docs, (pages[1], Page(0, 0, 1)), 'MARSHMALLOW', cache=cache), [1])
            self.assertEqual(search_pages(docs, pages, 'missing', cache=cache), [])
        replacement, replacement_pages = append_document((), (), load_document('text.pdf', fixture((100, 100))))
        self.assertEqual(search_pages(replacement, replacement_pages, 'mallow', cache=cache), [])
        cache.clear()
        self.assertIsNone(cache._documents)
        self.assertEqual(cache._bytes, 0)

    def test_range_order_validation_and_export(self):
        document = load_document('range.pdf', fixture((100, 200), (200, 300), (300, 400), (400, 500)))
        docs, pages = append_document((), (), document)
        indices = page_indices('4, 1-2', len(pages))
        self.assertEqual(indices, (3, 0, 1))
        out = io.BytesIO()
        export_pdf(docs, tuple(pages[i] for i in indices), out)
        with PdfDocument(out.getvalue()) as result:
            self.assertEqual(len(result), 3)
            sizes = []
            for index in range(len(result)):
                with closing(result[index]) as page:
                    sizes.append(page.get_size())
            self.assertEqual(sizes, [(400, 500), (100, 200), (200, 300)])
        for spec in ('', '0', '1,1', '1-3,2', '5', '1,', '1e2', '1--2', '1' * 1025):
            with self.subTest(spec=spec), self.assertRaises(ValueError):
                page_indices(spec, 4)


    def test_named_and_reversed_page_ranges(self):
        for spec, expected in [('홀수',(0,2,4)),('짝수',(1,3)),('EVEN, odd',(1,3,0,2,4)),
                               ('last-1',(4,3,2,1,0)),('3–마지막',(2,3,4)),('마지막, 1-2',(4,0,1)),
                               ('5-3, 1',(4,3,2,0)),('last-last',(4,))]:
            self.assertEqual(page_indices(spec,5),expected,spec)

    def test_named_range_duplicates_and_invalid_counts(self):
        for spec,count in [('odd,1',5),('even,2',5),('last,5',5),('1-3,3-1',5),
                           ('even',1),('odd,even,last',5),('0-last',5),('last-6',5),
                           ('odd-last',5),('last--1',5),('1,',5),('',5),('1'*1025,5),
                           ('1',True),('1',2.5)]:
            with self.subTest(spec=spec,count=count),self.assertRaises(ValueError):
                page_indices(spec,count)

    def test_named_ranges_cover_all_supported_document_lengths(self):
        for n in range(1,201):
            self.assertEqual(page_indices('last-1',n),tuple(reversed(range(n))))
            self.assertEqual(page_indices('홀수',n),tuple(range(0,n,2)))
            if n>1:
                self.assertEqual(page_indices('짝수',n),tuple(range(1,n,2)))
            for start,end in [(1,n),(n,1),(n,n),(max(1,n//2),n),(n,max(1,n//2))]:
                step=1 if end>=start else -1
                self.assertEqual(page_indices(f'{start}-{end}',n),tuple(i-1 for i in range(start,end+step,step)))

    def test_named_ranges_export_actual_page_order(self):
        document=load_document('range.pdf',fixture(*((100+i,200+i) for i in range(1,7))))
        docs,pages=append_document((),(),document)
        for spec,expected in [('짝수,홀수',[2,4,6,1,3,5]),('last-3,1',[6,5,4,3,1]),('1-2,마지막',[1,2,6])]:
            out=io.BytesIO()
            export_pdf(docs,tuple(pages[i] for i in page_indices(spec,len(pages))),out)
            with PdfDocument(out.getvalue()) as result:
                sizes=[]
                for i in range(len(result)):
                    with closing(result[i]) as page:
                        sizes.append(page.get_size())
                self.assertEqual(sizes,[(100+i,200+i) for i in expected])

    def test_interleaved_export_keeps_order_and_rotation(self):
        docs, pages = append_document((), (), load_document('a.pdf', fixture((100, 200), (200, 300))))
        docs, pages = append_document(docs, pages, load_document('b.pdf', fixture((400, 500))))
        arranged = (Page(0, 1), Page(0, 0, 1), Page(1, 0), Page(0, 0))
        out = io.BytesIO()
        export_pdf(docs, arranged, out)
        with PdfDocument(out.getvalue()) as doc:
            self.assertEqual(len(doc), 4)
            sizes = []
            for index in range(len(doc)):
                with closing(doc[index]) as page:
                    sizes.append(page.get_size())
            self.assertEqual(sizes, [(200, 300), (200, 100), (400, 500), (100, 200)])

    def test_text_cache_budget_and_lru(self):
        from sys import getsizeof
        size = getsizeof('x' * 20)
        cache = PdfTextCache(max_bytes=size * 2)
        cache.put((0, 0), 'x' * 20)
        cache.put((0, 1), 'y' * 20)
        self.assertEqual(cache.get((0, 0)), 'x' * 20)
        cache.put((0, 2), 'z' * 20)
        self.assertIsNone(cache.get((0, 1)))
        self.assertEqual(cache.get((0, 0)), 'x' * 20)
        cache.put((0, 3), 'w' * 1000)
        self.assertIsNone(cache.get((0, 3)))
        self.assertLessEqual(cache._bytes, size * 2)
        from apps.native.pdf_core import MAX_PAGES
        bounded = PdfTextCache()
        for i in range(MAX_PAGES + 1):
            bounded.put((0, i), '')
        self.assertEqual(len(bounded._items), MAX_PAGES)
        self.assertIsNone(bounded.get((0, 0)))
