"""Real PDFium exports and source-handle lifetime regression coverage."""
from contextlib import closing
from io import BytesIO
import unittest
from unittest.mock import patch

from apps.native import pdf_core as core


def fixture(n, base):
    objects = [b'<< /Type /Catalog /Pages 2 0 R >>',
               b'<< /Type /Pages /Kids [' + b' '.join(f'{i*2+4} 0 R'.encode() for i in range(n))
               + b'] /Count ' + str(n).encode() + b' >>',
               b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>']
    for i in range(n):
        stream = (f'BT /F1 12 Tf 10 30 Td (Source {base} Page {i}) Tj ET '
                  '0.2 0.4 0.6 rg 10 50 50 40 re f').encode()
        objects.extend([f'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {100+base+i} 200] '
                        f'/Resources << /Font << /F1 3 0 R >> >> /Contents {5+i*2} 0 R >>'.encode(),
                        b'<< /Length ' + str(len(stream)).encode() + b' >>\nstream\n' + stream + b'\nendstream'])
    data = bytearray(b'%PDF-1.4\n')
    offsets = []
    for i, obj in enumerate(objects, 1):
        offsets.append(len(data))
        data.extend(f'{i} 0 obj\n'.encode() + obj + b'\nendobj\n')
    xref = len(data)
    data.extend(f'xref\n0 {len(objects)+1}\n0000000000 65535 f \n'.encode())
    data.extend(b''.join(f'{off:010d} 00000 n \n'.encode() for off in offsets))
    data.extend(f'trailer\n<< /Size {len(objects)+1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n'.encode())
    return bytes(data)


def observation(raw):
    with core.pdfium.PdfDocument(raw) as doc:
        result = []
        for i in range(len(doc)):
            with closing(doc[i]) as page, closing(page.get_textpage()) as text, closing(page.render(scale=.5)) as bitmap:
                result.append((page.get_size(), page.get_rotation(), text.get_text_range(), bitmap.to_pil().tobytes()))
        return result


def tracked_documents():
    actual = core.pdfium.PdfDocument
    counts = {'opened': 0, 'active': 0, 'peak': 0}
    def open_source(data):
        document = actual(data)
        counts['opened'] += 1
        counts['active'] += 1
        counts['peak'] = max(counts['peak'], counts['active'])
        close = document.close
        def tracked_close():
            try:
                return close()
            finally:
                counts['active'] -= 1
        document.close = tracked_close
        return document
    return patch.object(core.pdfium, 'PdfDocument', side_effect=open_source), counts, actual


class ExportReuseTests(unittest.TestCase):
    def setUp(self):
        self.docs = tuple(core.Document(str(i), fixture(5,i*100), 5) for i in range(4))

    def export(self, docs, pages, target=None):
        patcher, counts, actual = tracked_documents()
        if target is None:
            target = BytesIO()
        with patcher as factory:
            factory.new.side_effect = actual.new
            core.export_pdf(docs, pages, target)
        self.assertEqual(counts['active'],0)
        return target.getvalue(), counts

    def test_two_sources_reuse_and_duplicate_page_rotation(self):
        pages = (core.Page(0,1,1), core.Page(1,0,3), core.Page(0,1,0), core.Page(1,2,2), core.Page(0,4,3))
        raw, counts = self.export(self.docs[:2], pages)
        self.assertEqual(counts, {'opened':2,'active':0,'peak':2})
        expected = []
        for page in pages:
            with core.pdfium.PdfDocument(self.docs[page.source].data) as doc, closing(doc[page.number]) as original:
                original.set_rotation((original.get_rotation()+page.turns*90)%360)
                with closing(original.get_textpage()) as text, closing(original.render(scale=.5)) as bitmap:
                    expected.append((original.get_size(),original.get_rotation(),text.get_text_range(),bitmap.to_pil().tobytes()))
        self.assertEqual(observation(raw), expected)

    def test_grouped_and_four_sources_keep_one_handle(self):
        for docs, pages, count in [
            (self.docs[:2],tuple(core.Page(i//3,i%3) for i in range(6)),2),
            (self.docs,tuple(core.Page(i%4,i//4) for i in range(12)),12),
            (self.docs[:1],(core.Page(0,0),),1),
        ]:
            raw, counts = self.export(docs,pages)
            self.assertEqual(counts,{'opened':count,'active':0,'peak':1})
            self.assertEqual(len(observation(raw)),len(pages))

    def test_import_failure_closes_both_sources(self):
        patcher, counts, actual = tracked_documents()
        with patcher as factory:
            factory.new.side_effect = actual.new
            with self.assertRaises(Exception):
                core.export_pdf(self.docs[:2],(core.Page(0,0),core.Page(1,999),core.Page(0,1),core.Page(1,1)),BytesIO())
        self.assertEqual(counts,{'opened':2,'active':0,'peak':2})

    def test_output_failure_closes_all_sources(self):
        patcher, counts, actual = tracked_documents()
        with patcher as factory, patch.object(actual, 'save', side_effect=OSError('write failed')):
            factory.new.side_effect = actual.new
            with self.assertRaisesRegex(OSError, 'write failed'):
                core.export_pdf(self.docs[:2],(core.Page(0,0),core.Page(1,0),core.Page(0,1)),BytesIO())
        self.assertEqual(counts,{'opened':2,'active':0,'peak':2})


if __name__ == '__main__':
    unittest.main()
