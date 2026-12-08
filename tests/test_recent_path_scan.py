import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from xml.sax.saxutils import quoteattr

spec = importlib.util.spec_from_file_location('recent_files', Path(__file__).resolve().parents[1] / 'companion-shell/recent_files.py')
recent = importlib.util.module_from_spec(spec)
spec.loader.exec_module(recent)


class RecentPathScanTests(unittest.TestCase):
    def test_path_validation_preserves_character_policy(self):
        forbidden = set(range(32)) | set(range(127, 160)) | {0x61c, 0x200e, 0x200f, *range(0x202a, 0x202f), *range(0x2066, 0x206a)}
        points = set(range(256)) | forbidden | {0x61b, 0x61d, 0x200d, 0x2010, 0x2029, 0x202f, 0x2065, 0x206a, 0xac00, 0x1f600}
        for point in sorted(points):
            char = chr(point)
            # Encode even ASCII separators, so this tests the decoded-path policy.
            encoded = ''.join('%%%02X' % byte for byte in char.encode('utf-8'))
            uri = 'file:///tmp/a' + encoded + 'b.txt'
            with self.subTest(point=point):
                self.assertEqual(recent.local_path(uri), None if point in forbidden else Path('/tmp/a' + char + 'b.txt'))
                if point in forbidden:
                    self.assertIsNone(recent.local_path('file:///tmp/a' + char + 'b.txt'))
        for uri in (None, 17, 'https://localhost/tmp/a', 'file://remote/tmp/a',
                    'file:///tmp/a?query', 'file:///tmp/a#fragment', 'file:///tmp/%GG',
                    'file:///tmp/%FF', 'file:///tmp/%2e%2e/a', 'file:relative',
                    'file:////tmp/a', 'file:///' + 'a' * 8192):
            with self.subTest(uri=str(uri)[:100]):
                self.assertIsNone(recent.local_path(uri))
        self.assertEqual(recent.local_path('file://localhost/tmp/%ED%95%9C%EA%B8%80%20%23.txt'), Path('/tmp/한글 #.txt'))

    def test_safe_long_uri_avoids_python_per_character_checks(self):
        path = Path('/tmp') / ('asset_project_' * 100) / '한글😀.blend'
        with patch.object(recent, 'ord', wraps=ord, create=True) as ord_call:
            self.assertEqual(recent.local_path(path.as_uri()), path)
        ord_call.assert_not_called()

    def test_recent_and_search_preserve_privacy_and_identity(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            public = root / '한글 #.blend'
            private = root / '한글 비공개.blend'
            unsafe = root / '한글\u202e.blend'
            for path in (public, private, unsafe):
                path.write_text('fixture')
            def bookmark(uri, extra=''):
                return '<bookmark href=' + quoteattr(uri) + ' visited="2026-12-07T00:00:00Z">' + extra + '</bookmark>'
            db = root / 'recently-used.xbel'
            db.write_text('<xbel>' + bookmark(public.as_uri()) + bookmark(private.as_uri()) +
                          bookmark(unsafe.as_uri()) + bookmark(private.as_uri(), '<private/>') + '</xbel>')
            rows = recent.list_recent(db, include_properties=True)
            self.assertEqual([row['name'] for row in rows], [public.name])
            self.assertEqual(rows[0]['sizeBytes'], '7')
            found = recent.search_recent(db, 'ㅎㄱ')
            self.assertEqual([row['id'] for row in found], [rows[0]['id']])
            self.assertEqual(recent.resolve(db, rows[0]['id'], 'file', 'ㅎㄱ'), public.as_uri())
            self.assertEqual(recent.properties(db, rows[0]['id'])['sizeBytes'], '7')


if __name__ == '__main__':
    unittest.main()
