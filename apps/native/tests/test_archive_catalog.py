import tempfile
import unittest
import zipfile
from pathlib import Path
from threading import Event
from apps.native.archive_catalog import capture, inspect_zip, verify_zip, output_name
from apps.native.files_copy import CopyCancelled


class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.path = self.root / 'sample.zip'
        self.cancel = Event()

    def make(self, name='한글/scene.blend'):
        with zipfile.ZipFile(self.path, 'w') as archive:
            archive.writestr(name, b'abc', compress_type=zipfile.ZIP_DEFLATED)
            archive.writestr('empty/', b'')
        return capture(str(self.path), False)

    def test_catalog_without_extraction(self):
        expected = self.make()
        result = inspect_zip(str(self.path), expected, self.cancel)
        self.assertEqual((result['count'], result['total'], result['directories']), (2, 3, 2))
        self.assertEqual(result['rows'][0]['name'], '한글/scene.blend')
        self.assertEqual(result['rows'][0]['method'], 'Deflate')
        self.assertEqual(result['rows'][1]['method'], 'Stored')
        self.assertEqual(list(self.root.iterdir()), [self.path])

    def test_invalid_path_and_replaced_archive(self):
        expected = self.make('../outside')
        with self.assertRaises(ValueError):
            inspect_zip(str(self.path), expected, self.cancel)
        expected = self.make()
        self.path.write_bytes(b'replaced')
        with self.assertRaisesRegex(ValueError, 'source changed'):
            inspect_zip(str(self.path), expected, self.cancel)

    def test_capture_links_and_names(self):
        self.make()
        link = self.root / 'link.zip'
        link.symlink_to(self.path)
        with self.assertRaises(ValueError):
            capture(str(link), False)
        self.assertEqual(output_name('작업.zip', True), '작업.zip')
        for name in ('../escape', 'x/y', 'C:x', ' x', 'x'):
            with self.assertRaises(ValueError):
                output_name(name, True)
        self.assertEqual(output_name('추출', False), '추출')

    def test_cancel(self):
        expected = self.make()
        self.cancel.set()
        with self.assertRaises(CopyCancelled):
            inspect_zip(str(self.path), expected, self.cancel)


    def test_verify_without_extraction_and_crc_failure(self):
        with zipfile.ZipFile(self.path, 'w') as archive:
            archive.writestr('data.txt', b'UNIQUE_PAYLOAD', compress_type=zipfile.ZIP_STORED)
        expected = capture(str(self.path), False)
        progress = []
        self.assertEqual(verify_zip(str(self.path), expected, self.cancel, lambda a,b: progress.append((a,b))), 1)
        self.assertEqual(progress[-1], (14,14))
        self.assertEqual(list(self.root.iterdir()), [self.path])
        self.path.write_bytes(self.path.read_bytes().replace(b'UNIQUE_PAYLOAD', b'BROKEN_PAYLOAD'))
        with self.assertRaises(zipfile.BadZipFile):
            verify_zip(str(self.path), capture(str(self.path), False), self.cancel)
        self.cancel.set()
        with self.assertRaises(CopyCancelled):
            verify_zip(str(self.path), capture(str(self.path), False), self.cancel)
