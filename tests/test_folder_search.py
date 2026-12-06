import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('favorite_folders', Path(__file__).resolve().parents[1] / 'companion-shell/favorite_folders.py')
favorites = importlib.util.module_from_spec(spec)
spec.loader.exec_module(favorites)


class FolderSearchTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.scope = self.root / 'Work # %'
        self.scope.mkdir()

    def test_search_nested_names_unicode_and_no_content_read(self):
        folder = self.scope / 'Assets'
        folder.mkdir()
        target = folder / 'Ｃａｆｅ\u0301 모델.blend'
        target.write_text('not a search term')
        (self.scope / 'other.txt').write_text('Café 모델')
        with patch.object(Path, 'open', side_effect=AssertionError('content read')):
            result = favorites.search_folder(str(self.scope), 'CAFÉ 모델')
        self.assertEqual(result, {'rows': [{'path': str(target), 'kind': 'file'}], 'limited': False, 'skipped': 0})
        self.assertEqual(favorites.resolve_result(str(self.scope), str(target), 'file'), {'uri': folder.as_uri()})
        self.assertEqual(favorites.search_folder(str(self.scope), 'assets')['rows'], [{'path': str(folder), 'kind': 'folder'}])
        self.assertEqual(favorites.resolve_result(str(self.scope), str(folder), 'folder'), {'uri': folder.as_uri()})

    def test_no_hidden_symlinks_special_files_or_escape(self):
        import os
        outside = self.root / 'outside'
        outside.mkdir()
        (outside / 'match.txt').write_text('private')
        (self.scope / 'link-match').symlink_to(outside, target_is_directory=True)
        (self.scope / 'match-link.txt').symlink_to(outside / 'match.txt')
        (self.scope / '.match.txt').write_text('hidden')
        (self.scope / '.hidden').mkdir()
        (self.scope / '.hidden' / 'match.txt').write_text('hidden')
        os.mkfifo(self.scope / 'match-fifo')
        self.assertEqual(favorites.search_folder(str(self.scope), 'match')['rows'], [])
        for path, kind in [(outside / 'match.txt', 'file'), (self.scope / 'link-match' / 'match.txt', 'file'),
                           (self.scope / '.match.txt', 'file'), (self.scope / 'match-link.txt', 'file'),
                           (self.scope / 'match-fifo', 'file'), (self.scope, 'folder')]:
            with self.subTest(path=path), self.assertRaises(favorites.FolderError):
                favorites.resolve_result(str(self.scope), str(path), kind)

    def test_limits_ranking_and_validation(self):
        for name in ('match.txt', 'prefix match.txt', 'match-more.txt'):
            (self.scope / name).write_text('')
        with patch.object(favorites, 'SEARCH_RESULTS', 2):
            result = favorites.search_folder(str(self.scope), 'match')
        self.assertTrue(result['limited'])
        self.assertEqual([Path(row['path']).name for row in result['rows']], ['match-more.txt', 'match.txt'])
        with patch.object(favorites, 'SEARCH_SCAN', 1):
            self.assertTrue(favorites.search_folder(str(self.scope), 'match')['limited'])
        for query in ('', '  ', 'x' * 121, 'a\n', 'a\u202e'):
            with self.assertRaises(favorites.FolderError):
                favorites.search_folder(str(self.scope), query)

    def test_stale_directory_and_kind_revalidated(self):
        folder = self.scope / 'assets'
        folder.mkdir()
        target = folder / 'match.txt'
        target.write_text('')
        self.assertEqual(len(favorites.search_folder(str(self.scope), 'match')['rows']), 1)
        with self.assertRaises(favorites.FolderError):
            favorites.resolve_result(str(self.scope), str(target), 'folder')
        target.unlink()
        folder.rmdir()
        outside = self.root / 'outside'
        outside.mkdir()
        (outside / 'match.txt').write_text('')
        folder.symlink_to(outside, target_is_directory=True)
        with self.assertRaises(favorites.FolderError):
            favorites.resolve_result(str(self.scope), str(target), 'file')
        self.assertEqual(favorites.search_folder(str(self.scope), 'match')['rows'], [])
        folder.unlink()
        self.scope.rmdir()
        self.scope.symlink_to(outside, target_is_directory=True)
        with self.assertRaises(favorites.FolderError):
            favorites.search_folder(str(self.scope), 'match')


if __name__ == '__main__':
    unittest.main()
