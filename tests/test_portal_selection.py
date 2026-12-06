# SPDX-License-Identifier: MIT
"""Image filters and local file URI validation for both selection paths."""
from fnmatch import fnmatchcase
from itertools import product
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'companion-shell'))
import portal_picker as picker


class PortalSelectionTests(unittest.TestCase):
    def test_filters_cover_every_case_without_expanding_supported_formats(self):
        for kind, extensions in (('palette', picker.EXTENSIONS),
                                 ('wallpaper', picker.EXTENSIONS + ('svg',))):
            with self.subTest(kind=kind):
                filters = picker.patterns(kind)
                expected = {'*.' + ''.join(case) for ext in extensions
                            for case in product(*[(c.lower(), c.upper()) for c in ext])}
                self.assertEqual(set(filters), expected)
                self.assertEqual(len(filters), len(expected))
                self.assertTrue(any(fnmatchcase('Photo.JpEg', rule) for rule in filters))
                self.assertFalse(any(fnmatchcase('Photo.exe', rule) for rule in filters))
                self.assertEqual(any(fnmatchcase('Vector.SvG', rule) for rule in filters),
                                 kind == 'wallpaper')

    def test_fallback_uses_same_filters_and_keeps_exact_filename(self):
        with patch.object(picker, 'portal_select', side_effect=picker.PortalUnavailable), \
                patch.object(picker.subprocess, 'run', return_value=subprocess.CompletedProcess(
                    [], 0, '/tmp/한글 100%.JpEg\n')) as run:
            self.assertEqual(picker.pick_image('palette'), Path('/tmp/한글 100%.JpEg'))
        self.assertIn('--file-filter=Images | ' + ' '.join(picker.patterns('palette')),
                      run.call_args.args[0])

    def test_malformed_escapes_rejected_by_file_and_screenshot_parser(self):
        for uri in ('file:///tmp/photo%.png', 'file:///tmp/photo%2.png',
                    'file:///tmp/photo%GG.png', 'file:///tmp/photo%FF.png'):
            with self.subTest(uri=uri):
                with self.assertRaises(ValueError):
                    picker.selected_uri((0, {'uris': [uri]}))
                with self.assertRaises(ValueError):
                    picker.screenshot_uri((0, {'uri': uri}))

    def test_valid_encoded_names_are_decoded_once_without_case_changes(self):
        for uri, expected in (
                ('file:///tmp/100%25.JpEg', '/tmp/100%.JpEg'),
                ('file://localhost/tmp/%ED%95%9C%EA%B8%80%20%2520.PnG', '/tmp/한글 %20.PnG'),
                ('file:///tmp/a%23b%3Fc.png', '/tmp/a#b?c.png')):
            with self.subTest(uri=uri):
                self.assertEqual(picker.selected_uri((0, {'uris': [uri]})), Path(expected))
                self.assertEqual(picker.screenshot_uri((0, {'uri': uri})), Path(expected))


if __name__ == '__main__':
    unittest.main()
