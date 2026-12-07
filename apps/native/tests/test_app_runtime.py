import unittest
from unittest.mock import patch, call
from apps.native.app_runtime import require_app_runtime


class AppRuntimeTests(unittest.TestCase):
    def test_base_apps_never_import_optional_dependencies(self):
        with patch('apps.native.app_runtime.import_module', side_effect=ImportError('absent')) as loader:
            for name in ('calculator', 'gallery', 'notes', 'processes', 'files', 'photos'):
                require_app_runtime(name)
            loader.assert_not_called()

    def test_pdf_checks_decoder_and_image_backend(self):
        with patch('apps.native.app_runtime.import_module') as loader:
            require_app_runtime('pdf')
            self.assertEqual(loader.call_args_list, [call('pypdfium2'), call('PIL.Image')])

    def test_missing_pdfium_is_app_specific(self):
        with patch('apps.native.app_runtime.import_module', side_effect=ImportError('absent')) as loader:
            with self.assertRaisesRegex(ImportError, 'pdf: pypdfium2'):
                require_app_runtime('pdf')
            loader.assert_called_once_with('pypdfium2')

    def test_broken_image_library_is_app_specific(self):
        with patch('apps.native.app_runtime.import_module', side_effect=[object(), OSError('broken library')]):
            with self.assertRaisesRegex(ImportError, r'pdf: PIL\.Image'):
                require_app_runtime('pdf')
