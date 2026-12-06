from contextlib import contextmanager
import importlib.util
import os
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

    def test_shallow_matches_survive_deep_tree_scan_limit(self):
        assets = self.scope / 'a-assets'
        nested = assets / 'a-cache'
        nested.mkdir(parents=True)
        project = self.scope / 'b-project'
        project.mkdir()
        targets = [self.scope / 'match', project / 'match.blend']
        for target in targets:
            target.touch()
        for index in range(10):
            (nested / f'noise-{index}').touch()

        scandir = os.scandir

        @contextmanager
        def ordered_scandir(fd):
            with scandir(fd) as entries:
                yield iter(sorted(entries, key=lambda entry: entry.name))

        # Real directory entries, deterministic iteration order: the deep
        # cache comes first even though the useful matches are shallower.
        with patch.object(favorites.os, 'scandir', ordered_scandir), patch.object(favorites, 'SEARCH_SCAN', 5):
            result = favorites.search_folder(str(self.scope), 'match')
        self.assertTrue(result['limited'])
        self.assertEqual(result['skipped'], 0)
        self.assertEqual(result['rows'], [{'path': str(target), 'kind': 'file'} for target in targets])

    def test_queued_directory_identity_is_revalidated(self):
        parent = self.scope / 'assets'
        nested = parent / 'nested'
        nested.mkdir(parents=True)
        (nested / 'match-old').touch()
        original_open = os.open
        opens = 0

        def replace_ancestor(path, flags, *args, **kwargs):
            nonlocal opens
            if path == 'assets':
                opens += 1
                if opens == 2:
                    parent.rename(self.root / 'original-assets')
                    (parent / 'nested').mkdir(parents=True)
                    (parent / 'nested' / 'match-replacement').touch()
            return original_open(path, flags, *args, **kwargs)

        with patch.object(favorites.os, 'open', side_effect=replace_ancestor):
            result = favorites.search_folder(str(self.scope), 'match')
        self.assertEqual(opens, 2)
        self.assertEqual(result, {'rows': [], 'limited': False, 'skipped': 1})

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
