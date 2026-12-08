"""Fast document classification must retain pathlib's suffix semantics."""
import itertools
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from apps.native import files_open, files_preview
from apps.native.files import scan_directory


class SuffixTests(unittest.TestCase):
    def test_classification_matches_pathlib_and_permissions(self):
        names = ['', '.', '..', '.png', '..png', '...PNG', '.hidden.txt',
                 'a.', 'a..', 'a..PNG', '파일.blend', 'Cafe\u0301.JPEG',
                 'a.tar.gz', 'a.OBJ', 'a.glb', 'a', 'a.ＰＮＧ', 'a.ß',
                 'a\u202e.txt', 'a\x1f.txt', 'a\\.txt', 'a\udcff.txt']
        prefixes = ['', '/', '/tmp/', '/tmp//', '/tmp/../', '//tmp/']
        endings = ['', '/', '/.', '/..']
        for prefix, name, ending in itertools.product(prefixes, names, endings):
            path = prefix + name + ending
            suffix = Path(path).suffix.casefold()
            expected = ('text' if suffix in files_preview.TEXT_SUFFIXES or suffix == '.glb'
                        else 'image' if suffix in files_preview.IMAGE_SUFFIXES
                        else 'blend' if suffix == '.blend' else '')
            self.assertEqual(files_preview.preview_kind(path), expected, repr(path))
            self.assertEqual(files_preview.preview_kind(Path(path)), expected, repr(path))
            for mode in (stat.S_IFREG | 0o600, stat.S_IFREG | 0o700, stat.S_IFDIR | 0o700,
                         stat.S_IFLNK | 0o777, stat.S_IFIFO | 0o600):
                allowed = (path.startswith('/') and files_open.UNSAFE_PATH.search(path) is None
                           and stat.S_ISREG(mode) and not mode & 0o111
                           and suffix in files_open.OPEN_SUFFIXES)
                self.assertEqual(files_open.open_candidate(path, mode), allowed, repr(path))

    def test_scan_avoids_path_objects_for_ordinary_file_classification(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name in ('asset.BLEND', 'texture.png', 'scene.glb', 'README', 'notes.txt', 'script.py'):
                (root / name).touch()
            (root / 'folder').mkdir()
            with patch.object(files_preview, 'Path', wraps=Path) as preview_path, \
                 patch.object(files_open, 'Path', wraps=Path) as open_path:
                rows = scan_directory(folder)['rows']
            self.assertEqual(len(rows), 7)
            by_name = {row['name']: (row['previewKind'], row['canOpen']) for row in rows}
            self.assertEqual(by_name['asset.BLEND'], ('blend', True))
            self.assertEqual(by_name['scene.glb'], ('text', True))
            self.assertEqual(by_name['script.py'], ('text', False))
            self.assertEqual(by_name['README'], ('', False))
            preview_path.assert_not_called()
            open_path.assert_not_called()
