"""Scanner metadata hints share work without weakening approval policies."""
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch

from apps.native import files, files_preview, files_open, files_compat


class ScanHintTests(unittest.TestCase):
    def test_equivalence(self):
        suffixes = (files_open.OPEN_SUFFIXES | files_compat.COMPAT_SUFFIXES |
                    files_preview.TEXT_SUFFIXES | files_preview.IMAGE_SUFFIXES)
        names = ['asset'+s for s in sorted(suffixes)]
        names += ['.blend', '..blend', '...blend', '.hidden.BLEND', 'foo.', 'foo',
                  'asset.blend', 'asset.ＢＬＥＮＤ', '한글.blend', 'a\u202eb.blend',
                  'a\x7f.exe', 'a\n.txt', 'asset.BLEND', 'asset.tar.gz', 'a'*4090+'.blend']
        for prefix in ('/tmp/', '/tmp/\u202e/', 'relative/'):
            for name in names:
                for mode in (stat.S_IFREG|0o600, stat.S_IFREG|0o700,
                             stat.S_IFDIR|0o700, stat.S_IFLNK|0o777, stat.S_IFIFO|0o600):
                    path = prefix+name
                    expected = (files_preview.preview_kind(path) if stat.S_ISREG(mode) else '',
                                files_open.open_candidate(path, mode),
                                files_compat.compat_candidate(path, mode))
                    self.assertEqual(files._scan_hints(path, mode), expected, (path, mode))

    def test_single_suffix_parse(self):
        with patch.object(files, 'document_suffix', wraps=files.document_suffix) as suffix:
            self.assertEqual(files._scan_hints('/tmp/scene.blend', stat.S_IFREG|0o600),
                             ('blend', True, False))
            self.assertEqual(suffix.call_count, 1)
        with patch.object(files, 'document_suffix', side_effect=AssertionError('nonfile')):
            self.assertEqual(files._scan_hints('/tmp/scene.blend', stat.S_IFDIR|0o700),
                             ('', False, False))


    def test_real_directory_matches_independent_predicates_and_identities(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in ('scene.BLEND', '.hidden.png', 'mesh.obj', 'tool.exe',
                         'readme.txt', 'a\u202eb.blend', 'unknown', 'foo.'):
                (root/name).touch()
            (root/'tool.exe').chmod(0o700)
            (root/'folder.blend').mkdir()
            (root/'link.png').symlink_to(root/'scene.BLEND')
            os.mkfifo(root/'pipe.exe')
            result = files.scan_directory(directory)
            self.assertEqual(len(result['rows']), 11)
            for row in result['rows']:
                path = row['path']
                info = os.lstat(path)
                expected = (files_preview.preview_kind(path) if stat.S_ISREG(info.st_mode) else '',
                            files_open.open_candidate(path, info.st_mode),
                            files_compat.compat_candidate(path, info.st_mode))
                self.assertEqual((row['previewKind'], row['canOpen'], row['canCompat']), expected)
                if stat.S_ISREG(info.st_mode):
                    self.assertEqual(result['identities'][path], files_preview.file_identity(info))
                else:
                    self.assertNotIn(path, result['identities'])


if __name__ == '__main__':
    unittest.main()
