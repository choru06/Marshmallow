import unittest
from pathlib import Path
from apps.native.native_package import REQUIRED, native_sources


class FilesPackageTests(unittest.TestCase):
    def test_integrated_modules_are_required_and_packaged(self):
        expected = {'apps/native/' + name for name in (
            'files_properties.py', 'files_zip.py', 'files_png_box.py', 'files_png_preview.py',
            'future_delivery.py', 'worker_submission.py', 'pdf_render_cache.py', 'qml/FilesPropertiesDialog.qml')}
        self.assertTrue(expected <= REQUIRED, sorted(expected - REQUIRED))
        sources = native_sources(Path(__file__).resolve().parents[3])
        self.assertTrue(expected <= sources.keys())
        self.assertFalse(any('/tests/' in path or '__pycache__' in path for path in sources))
