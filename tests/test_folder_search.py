from contextlib import contextmanager
import importlib.util
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

# Match the helper CLI: sibling modules live beside favorite_folders.py.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "companion-shell"))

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
        # Exact folder name outranks matches in a descendant's relative path.
        self.assertEqual(favorites.search_folder(str(self.scope), 'assets')['rows'],
                         [{'path': str(folder), 'kind': 'folder'}, {'path': str(target), 'kind': 'file'}])
        self.assertEqual(favorites.resolve_result(str(self.scope), str(folder), 'folder'), {'uri': folder.as_uri()})

    def test_no_hidden_symlinks_special_files_or_escape(self):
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

    def test_search_plan_reuses_query_and_relative_scope(self):
        import recent_files as recent
        folder = self.scope / '프로젝트' / 'Assets'
        folder.mkdir(parents=True)
        paths = [folder / '파일.blend', folder / '폴더.blend']
        for path in paths:
            path.touch()
        (folder / 'other.blend').touch()
        # The saved root name must not become searchable text. The actual
        # nested parent is searchable, including a literal + initials query.
        with patch.object(recent, 'initial_terms', wraps=recent.initial_terms) as plan, \
                patch.object(Path, 'relative_to', side_effect=AssertionError('per-entry relative Path')):
            result = favorites.search_folder(str(self.scope), 'assets ㅍㅇ')
        self.assertEqual(plan.call_count, 1)
        self.assertEqual(result, {'rows': [{'path': str(paths[0]), 'kind': 'file'}],
                                  'limited': False, 'skipped': 0})
        self.assertEqual(favorites.search_folder(str(self.scope), 'Work # %')['rows'], [])
        self.assertEqual(favorites.search_folder(str(self.scope), '프로젝트 ext:blend')['rows'],
                         [{'path': str(path), 'kind': 'file'} for path in
                          sorted([*paths, folder / 'other.blend'], key=lambda path: path.name)])

    def test_prepared_rank_preserves_relative_path_and_unicode(self):
        import recent_files as recent
        for query in ('ㅍㅇ', 'ㅅㅅ ㅍㅇ', '파일', 'assets 파일', 'CAFÉ', 'foo.', 'missing'):
            terms, _ = favorites.search_terms(query)
            phrase = ' '.join(terms)
            allow = any(recent.initial_query(term) for term in terms)
            rank = recent.prepare_search_rank(terms, phrase, allow_initials=allow)
            for prefix in ('', 'Assets/', '시스템/', 'Ｃａｆｅ\u0301/'):
                for name in ('파일.blend', '시스템 파일.blend', 'foo.', 'foo..blend', 'Ｃａｆｅ\u0301.blend'):
                    relative = Path(prefix + name)
                    target = self.scope / relative
                    self.assertEqual(rank(target, relative_parent=prefix),
                                     recent.search_rank(relative, terms, phrase, allow_initials=allow),
                                     (query, relative))
                    self.assertEqual(rank(target), recent.search_rank(target, terms, phrase, allow_initials=allow))

    def test_limits_ranking_and_validation(self):
        for name in ('match.txt', 'prefix match.txt', 'match-more.txt'):
            (self.scope / name).write_text('')
        with patch.object(favorites, 'SEARCH_RESULTS', 2):
            result = favorites.search_folder(str(self.scope), 'match')
        self.assertTrue(result['limited'])
        # Exact stem outranks a filename prefix, as in recent-file search.
        self.assertEqual([Path(row['path']).name for row in result['rows']], ['match.txt', 'match-more.txt'])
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


    def test_scan_budget_checks_root_before_large_subtree(self):
        cache = self.scope / '00-cache'
        cache.mkdir()
        for index in range(8):
            (cache / f'frame-{index}.png').touch()
        target = self.scope / 'zz-모델.blend'
        target.touch()
        # Fix iteration order in the fixture, not in production. The old
        # depth-first scan uses the entire budget inside 00-cache.
        scan = os.scandir

        @contextmanager
        def ordered(fd):
            with scan(fd) as entries:
                yield iter(sorted(entries, key=lambda entry: entry.name))

        with patch.object(favorites.os, 'scandir', ordered), patch.object(favorites, 'SEARCH_SCAN', 5):
            result = favorites.search_folder(str(self.scope), '모델')
        self.assertEqual(result, {'rows': [{'path': str(target), 'kind': 'file'}], 'limited': True, 'skipped': 0})

    def test_scan_budget_checks_sibling_before_deeper_subtree(self):
        deep = self.scope / '00-cache' / 'nested'
        deep.mkdir(parents=True)
        for index in range(8):
            (deep / f'frame-{index}.png').touch()
        sibling = self.scope / 'zz-assets'
        sibling.mkdir()
        target = sibling / 'model.blend'
        target.touch()
        scan = os.scandir

        @contextmanager
        def ordered(fd):
            with scan(fd) as entries:
                yield iter(sorted(entries, key=lambda entry: entry.name))

        with patch.object(favorites.os, 'scandir', ordered), patch.object(favorites, 'SEARCH_SCAN', 5):
            result = favorites.search_folder(str(self.scope), 'model')
        self.assertEqual(result, {'rows': [{'path': str(target), 'kind': 'file'}], 'limited': True, 'skipped': 0})

    def test_queued_directory_replacement_is_not_traversed(self):
        folder = self.scope / 'assets'
        folder.mkdir()
        (folder / 'original.txt').touch()
        outside = self.root / 'outside'
        outside.mkdir()
        (outside / 'match.txt').touch()
        root_inode = self.scope.stat().st_ino
        scan = os.scandir

        @contextmanager
        def replace_after_root_scan(fd):
            with scan(fd) as entries:
                yield entries
            if os.fstat(fd).st_ino == root_inode:
                folder.rename(self.root / 'original')
                outside.rename(folder)

        with patch.object(favorites.os, 'scandir', replace_after_root_scan):
            result = favorites.search_folder(str(self.scope), 'match')
        self.assertEqual(result, {'rows': [], 'limited': False, 'skipped': 1})

    def test_depth_and_exact_scan_budget(self):
        folder = self.scope / 'assets'
        folder.mkdir()
        target = folder / 'model.blend'
        target.touch()
        with patch.object(favorites, 'SEARCH_DEPTH', 0):
            result = favorites.search_folder(str(self.scope), 'model')
        self.assertEqual(result, {'rows': [], 'limited': True, 'skipped': 0})
        with patch.object(favorites, 'SEARCH_SCAN', 2):
            result = favorites.search_folder(str(self.scope), 'model')
        self.assertEqual(result, {'rows': [{'path': str(target), 'kind': 'file'}], 'limited': False, 'skipped': 0})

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
