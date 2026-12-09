import importlib.util
from pathlib import Path
import tempfile
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "companion-shell"))

spec = importlib.util.spec_from_file_location('favorite_folders', Path(__file__).resolve().parents[1] / 'companion-shell/favorite_folders.py')
favorites = importlib.util.module_from_spec(spec)
spec.loader.exec_module(favorites)


class FavoriteFolderTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_unmatched_scan_skips_sort_keys_and_unrequested_extension(self):
        from unittest.mock import patch
        import recent_files
        for name in ('a.blend', 'b.txt', '한글.ＰＮＧ'):
            (self.root / name).write_text('data')
        with patch.object(recent_files, 'search_rank', return_value=None) as rank, \
                patch.object(favorites.unicodedata, 'normalize', wraps=favorites.unicodedata.normalize) as normalize:
            rows, limited, skipped = favorites.scan_folder(str(self.root), ['missing'], None, 10)
        self.assertEqual((rows, limited, skipped), ([], False, 0))
        self.assertEqual(rank.call_count, 3)
        for call in rank.call_args_list:
            self.assertIs(call.kwargs['allow_initials'], False)
            self.assertIsNone(call.kwargs['initials_plan'])
        normalize.assert_not_called()
        self.assertEqual(self.search('ext:png')['rows'], [
            {'path': str(self.root / '한글.ＰＮＧ'), 'kind': 'file'}])

    def test_scan_validates_entry_paths_without_rebuilding_path_objects(self):
        from unittest.mock import patch
        for index in range(20):
            (self.root / f'model-{index}.blend').touch()
        for name in ('bad\n.blend', 'bad\u202e.blend'):
            (self.root / name).touch()
        with patch.object(favorites, 'Path', wraps=Path) as constructor:
            rows, limited, skipped = favorites.scan_folder(str(self.root), [], '.blend', 100)
        self.assertEqual(len(rows), 20)
        self.assertFalse(limited)
        self.assertEqual(skipped, 2)
        self.assertEqual(constructor.call_count, 1)

    def test_child_validation_matches_full_path_and_byte_limits(self):
        names = ('x', 'a.blend', 'a.ＢＬＥＮＤ', 'a..blend', 'a.', '한글', 'é',
                 'bad\n', 'bad\u202e', 'bad\udcff', '\x00', 'a' * 4094,
                 '한' * 1364, '한' * 1365)
        for prefix in ('/', '/a/', '/한글/', '/' + 'a' * 4000 + '/'):
            for name in names:
                with self.subTest(prefix=prefix[:20], name=name[:20]):
                    try:
                        expected = favorites._checked_path_text(prefix + name)
                    except favorites.FolderError:
                        with self.assertRaises(favorites.FolderError):
                            favorites._checked_child_text(prefix, len(prefix.encode()), name)
                    else:
                        self.assertEqual(favorites._checked_child_text(prefix, len(prefix.encode()), name), expected)

    def test_extension_only_scan_preserves_literal_unicode_paths_and_excludes_special_files(self):
        import os
        nested = self.root / '프로젝트'
        nested.mkdir()
        for name in ('a.blend', 'a..blend', 'a.ＢＬＥＮＤ', 'a.', 'bad\n.blend', 'bad\u202e.blend'):
            (nested / name).touch()
        (nested / 'link.blend').symlink_to(nested / 'a.blend')
        os.mkfifo(nested / 'fifo.blend')
        fd = os.open(os.fsencode(nested) + b'/bad\xff.blend', os.O_WRONLY | os.O_CREAT, 0o600)
        os.close(fd)
        result = self.search('ext:blend')
        self.assertEqual({row['path'] for row in result['rows']}, {
            str(nested / name) for name in ('a.blend', 'a..blend', 'a.ＢＬＥＮＤ')
        })
        self.assertEqual(result['skipped'], 3)
        self.assertFalse(result['limited'])

    def test_valid_folder_and_uri_preserve_literal_special_characters(self):
        folder = self.root / '작업 #?% 😀 '
        folder.mkdir()
        self.assertEqual(favorites.validate(str(folder) + '/'), {'path': str(folder)})
        self.assertEqual(favorites.resolve(str(folder)), {'uri': folder.as_uri()})

    def test_registration_resolves_alias_but_open_rejects_retargeted_path(self):
        folder = self.root / 'folder'
        folder.mkdir()
        alias = self.root / 'alias'
        alias.symlink_to(folder, target_is_directory=True)
        self.assertEqual(favorites.validate(str(alias)), {'path': str(folder)})
        folder.rmdir()
        other = self.root / 'other'
        other.mkdir()
        folder.symlink_to(other, target_is_directory=True)
        with self.assertRaises(favorites.FolderError):
            favorites.resolve(str(folder))

    def test_rejects_non_directory_missing_and_invalid_paths(self):
        file = self.root / 'file.txt'
        file.write_text('keep')
        for value in [str(file), str(self.root / 'missing'), 'file:///tmp', '//host/path', 'relative', '/tmp/../tmp', '/tmp/./a', '/tmp//a', '/tmp/a\n', '/tmp/a\u202e', '/tmp/a\ud800']:
            with self.subTest(value=value), self.assertRaises(favorites.FolderError):
                favorites.validate(value)
        self.assertEqual(file.read_text(), 'keep')
        self.assertFalse((self.root / 'missing').exists())

    def test_removed_folder_is_not_opened_or_recreated(self):
        folder = self.root / 'gone'
        folder.mkdir()
        self.assertEqual(favorites.validate(str(folder)), {'path': str(folder)})
        folder.rmdir()
        with self.assertRaises(favorites.FolderError):
            favorites.resolve(str(folder))
        self.assertFalse(folder.exists())


    def search(self, query):
        return favorites.search_folder(str(self.root), query)

    def make_file(self, relative):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('content is not a search term')
        return path

    def test_name_ranking_precedes_relative_path_and_initials(self):
        exact = self.make_file('model')
        stem = self.make_file('model.blend')
        prefix = self.make_file('model-v2.blend')
        contains = self.make_file('old-model.blend')
        nested = self.make_file('model-assets/mesh.blend')
        results = [row['path'] for row in self.search('model')['rows'] if row['kind'] == 'file']
        self.assertEqual(results, list(map(str, (exact, stem, prefix, contains, nested))))

    def test_hangul_initials_and_mixed_parent_terms(self):
        model = self.make_file('Assets/캐릭터 모델.blend')
        other = self.make_file('Archive/캐릭터 모델.blend')
        literal = self.make_file('Assets/ㅋㄹㅌㅁㄷ.blend')
        self.assertEqual([row['path'] for row in self.search('ㅋㄹㅌㅁㄷ assets ext:blend')['rows']],
                         [str(literal), str(model)])
        self.assertEqual([row['path'] for row in self.search('ㅋㄹㅌ ㅁㄷ ext:blend')['rows']],
                         [str(literal), str(other), str(model)])
        self.assertEqual([row['path'] for row in self.search('ㅁ ext:blend')['rows']], [str(literal)])

    def test_extension_filter_is_exact_and_file_only(self):
        upper = self.make_file('nested/Render.BLEND')
        lower = self.make_file('scene.blend')
        self.make_file('scene.blend1')
        self.make_file('scene.blend.backup')
        (self.root / 'folder.blend').mkdir()
        self.assertEqual([row['path'] for row in self.search('ＥＸＴ：．ＢＬＥＮＤ')['rows']],
                         [str(upper), str(lower)])
        self.assertEqual([row['path'] for row in self.search('nested ext:blend')['rows']], [str(upper)])
        for query in ('ext:', 'ext:..blend', 'ext:blend/png', 'ext:blend ext:png', 'ext:*', 'ext:한글'):
            with self.subTest(query=query), self.assertRaises(favorites.FolderError):
                self.search(query)

    def test_relative_parent_matching_does_not_search_root_or_contents(self):
        hit = self.make_file('Textures/Ｃａｆｅ\u0301.png')
        self.make_file('Other/Café.png')
        self.assertEqual([row['path'] for row in self.search('textures CAFÉ ext:png')['rows']], [str(hit)])
        self.assertEqual(self.search(self.root.name)['rows'], [])
        self.assertEqual(self.search('content is not a search term')['rows'], [])

    def test_result_limits_and_hidden_link_exclusions_remain(self):
        from unittest.mock import patch
        for i in range(45):
            self.make_file(f'model-{i:02}.blend')
        exact = self.make_file('model.blend')
        hidden = self.make_file('.private/model.blend')
        (self.root / 'alias.blend').symlink_to(exact)
        (self.root / 'link').symlink_to(hidden.parent, target_is_directory=True)
        result = self.search('model ext:blend')
        self.assertEqual(len(result['rows']), 40)
        self.assertEqual(result['rows'][0]['path'], str(exact))
        self.assertTrue(result['limited'])
        self.assertTrue(all('.private' not in row['path'] and '/alias.blend' not in row['path'] for row in result['rows']))
        with patch.object(favorites, 'SEARCH_SCAN', 2):
            result = self.search('ext:blend')
            self.assertTrue(result['limited'])
            self.assertLessEqual(len(result['rows']), 2)


    def test_all_search_combines_ranking_and_deduplicates_nested_roots(self):
        a = self.root / 'A'
        b = self.root / 'B'
        first = self.make_file('A/model-assets/mesh.blend')
        exact = self.make_file('B/model.blend')
        nested = self.make_file('A/model-assets/model-v2.blend')
        roots = [str(a), str(b), str(first.parent)]
        value = favorites.main(['search-all', 'model ext:blend', *roots])
        self.assertEqual([row['path'] for row in value['rows']], list(map(str, (exact, nested, first))))
        self.assertEqual(value['rows'][0]['root'], str(b))
        self.assertEqual(value['rows'][1]['root'], str(first.parent))
        self.assertEqual(value['rows'][2]['root'], str(a))
        self.assertFalse(value['limited'])

    def test_all_search_reuses_unused_budget_in_either_root_order(self):
        from unittest.mock import patch
        for i in range(12):
            self.make_file(f'A/item-{i}.png')
        hit = self.make_file('B/item.png')
        roots = [str(self.root / 'A'), str(hit.parent)]
        with patch.object(favorites, 'SEARCH_SCAN', 6):
            for order in (roots, roots[::-1]):
                with self.subTest(order=order):
                    value = favorites.search_all(order, 'ext:png')
                    self.assertEqual(len(value['rows']), 6)
                    self.assertIn(str(hit), [row['path'] for row in value['rows']])
                    self.assertTrue(value['limited'])

    def test_all_search_late_exact_match_with_empty_and_unavailable_roots(self):
        from contextlib import contextmanager
        import os
        from unittest.mock import patch
        empty = self.root / 'empty'
        empty.mkdir()
        for i in range(5):
            self.make_file(f'Work/cache-{i}.png')
        hit = self.make_file('Work/zz-캐릭터 모델.blend')
        roots = [str(hit.parent), str(empty), str(self.root / 'missing')]
        scan = os.scandir

        @contextmanager
        def ordered(fd):
            with scan(fd) as entries:
                yield iter(sorted(entries, key=lambda entry: entry.name))

        with patch.object(favorites.os, 'scandir', ordered), patch.object(favorites, 'SEARCH_SCAN', 6):
            value = favorites.search_all(roots, 'ㅋㄹㅌㅁㄷ ext:blend')
        self.assertEqual(value, {'rows': [{'path': str(hit), 'kind': 'file', 'root': str(hit.parent)}],
                                 'limited': True, 'skipped': 0, 'failedRoots': 1})

    def test_all_search_busy_roots_share_budget_and_release_descriptors(self):
        import os
        from unittest.mock import patch
        roots = []
        for name in ('A', 'B', 'C'):
            for i in range(8):
                self.make_file(f'{name}/item-{i}.png')
            roots.append(str(self.root / name))
        before = len(os.listdir('/proc/self/fd'))
        with patch.object(favorites, 'SEARCH_SCAN', 7):
            value = favorites.search_all(roots, 'ext:png')
        self.assertEqual(len(value['rows']), 7)
        self.assertEqual([sum(row['root'] == root for row in value['rows']) for root in roots], [3, 2, 2])
        self.assertTrue(value['limited'])
        self.assertEqual(len(os.listdir('/proc/self/fd')), before)

    def test_all_search_exact_budget_is_not_reported_as_partial(self):
        from unittest.mock import patch
        hits = [self.make_file(f'A/item-{i}.png') for i in range(5)]
        hits.append(self.make_file('B/item.png'))
        roots = [str(hits[0].parent), str(hits[-1].parent)]
        with patch.object(favorites, 'SEARCH_SCAN', 6):
            value = favorites.search_all(roots, 'ext:png')
        self.assertEqual({row['path'] for row in value['rows']}, set(map(str, hits)))
        self.assertFalse(value['limited'])
        self.assertEqual(value['failedRoots'], 0)

    def test_all_search_unavailable_root_is_reported_without_losing_results(self):
        hit = self.make_file('Work/캐릭터 모델.blend')
        alias = self.root / 'alias'
        alias.symlink_to(hit.parent, target_is_directory=True)
        value = favorites.search_all([str(self.root / 'missing'), str(alias), str(hit.parent)], 'ㅋㄹㅌㅁㄷ ext:blend')
        self.assertEqual(value['rows'], [{'path': str(hit), 'kind': 'file', 'root': str(hit.parent)}])
        self.assertEqual(value['failedRoots'], 2)
        self.assertTrue(value['limited'])

    def test_all_search_adapts_to_low_descriptor_limit(self):
        import os
        import resource
        from unittest.mock import patch
        roots = []
        hits = []
        for index in range(20):
            hit = self.make_file(f'root-{index:02}/assets/model.blend')
            roots.append(str(hit.parent.parent))
            hits.append(str(hit))
        expected = favorites.search_all(roots, 'ext:blend')
        soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
        if soft != resource.RLIM_INFINITY and soft < 32:
            self.skipTest('requires a descriptor limit of at least 32')
        before = len(os.listdir('/proc/self/fd'))
        try:
            for limit in (16, 32):
                resource.setrlimit(resource.RLIMIT_NOFILE, (limit, hard))
                with self.subTest(limit=limit), patch.object(favorites, 'SEARCH_SCAN', 40):
                    result = favorites.search_all(roots, 'ext:blend')
                    self.assertEqual(result, expected)
                    self.assertEqual(len(result['rows']), len(hits))
                    self.assertFalse(result['limited'])
                    self.assertEqual(len(os.listdir('/proc/self/fd')), before)
        finally:
            resource.setrlimit(resource.RLIMIT_NOFILE, (soft, hard))

    def test_all_search_low_descriptor_limit_preserves_budget_and_later_roots(self):
        import os
        import resource
        from contextlib import contextmanager
        from unittest.mock import patch
        roots = []
        for index in range(20):
            for entry in range(4):
                hit = self.make_file(f'root-{index:02}/model-{entry}.blend')
            roots.append(str(hit.parent))
        soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
        if soft != resource.RLIM_INFINITY and soft < 32:
            self.skipTest('requires a descriptor limit of at least 32')
        scan = os.scandir
        inspected = []

        class Entry:
            def __init__(self, entry):
                self.name = entry.name
                self.entry = entry

            def stat(self, *, follow_symlinks):
                inspected.append(self.name)
                return self.entry.stat(follow_symlinks=follow_symlinks)

        @contextmanager
        def tracked(fd):
            with scan(fd) as entries:
                yield (Entry(entry) for entry in entries)

        before = len(os.listdir('/proc/self/fd'))
        try:
            resource.setrlimit(resource.RLIMIT_NOFILE, (32, hard))
            with patch.object(favorites, 'SEARCH_SCAN', 40), patch.object(favorites.os, 'scandir', tracked):
                result = favorites.search_all(roots, 'ext:blend')
            self.assertEqual(len(inspected), 40)
            self.assertEqual(len(result['rows']), 40)
            self.assertTrue(result['limited'])
            self.assertEqual(result['failedRoots'], 0)
            self.assertEqual(result['skipped'], 0)
            self.assertEqual({row['root'] for row in result['rows']}, set(roots))
            self.assertEqual(len(os.listdir('/proc/self/fd')), before)
        finally:
            resource.setrlimit(resource.RLIMIT_NOFILE, (soft, hard))

    def test_search_deadline_preserves_partial_results_and_releases_descriptors(self):
        import os
        from contextlib import contextmanager
        from unittest.mock import patch
        roots = []
        for index in range(3):
            for entry in range(8):
                hit = self.make_file(f'root-{index}/model-{entry}.blend')
            roots.append(str(hit.parent))
        scan = os.scandir
        now = [0.0]
        started = []

        class Entry:
            def __init__(self, entry):
                self.name = entry.name
                self.entry = entry

            def stat(self, *, follow_symlinks):
                started.append(now[0])
                now[0] += 0.25
                return self.entry.stat(follow_symlinks=follow_symlinks)

        @contextmanager
        def slow(fd):
            with scan(fd) as entries:
                yield (Entry(entry) for entry in entries)

        before = len(os.listdir('/proc/self/fd'))
        for all_roots in (False, True):
            now[0] = 0.0
            started.clear()
            with self.subTest(all_roots=all_roots), \
                    patch.object(favorites, '_search_clock', side_effect=lambda: now[0]), \
                    patch.object(favorites, 'SEARCH_SECONDS', 1.0, create=True), \
                    patch.object(favorites.os, 'scandir', slow):
                result = (favorites.search_all(roots, 'ext:blend') if all_roots else
                          favorites.search_folder(roots[0], 'ext:blend'))
                self.assertEqual(len(started), 4)
                self.assertTrue(all(start < 1.0 for start in started))
                self.assertTrue(result['limited'])
                self.assertEqual(len(result['rows']), 4)
                self.assertEqual(result['skipped'], 0)
                if all_roots:
                    self.assertEqual(result['failedRoots'], 0)
                    self.assertEqual({row['root'] for row in result['rows']}, set(roots))
                self.assertEqual(len(os.listdir('/proc/self/fd')), before)

    def test_search_deadline_is_shared_across_descriptor_batches(self):
        import os
        import resource
        from contextlib import contextmanager
        from unittest.mock import patch
        roots = []
        for index in range(20):
            for entry in range(4):
                hit = self.make_file(f'root-{index:02}/model-{entry}.blend')
            roots.append(str(hit.parent))
        scan = os.scandir
        now = [0.0]
        started = []
        opened = []

        class Entry:
            def __init__(self, entry):
                self.name = entry.name
                self.entry = entry

            def stat(self, *, follow_symlinks):
                started.append(now[0])
                now[0] += 0.25
                return self.entry.stat(follow_symlinks=follow_symlinks)

        @contextmanager
        def slow(fd):
            opened.append(now[0])
            with scan(fd) as entries:
                yield (Entry(entry) for entry in entries)

        before = len(os.listdir('/proc/self/fd'))
        with patch.object(resource, 'getrlimit', return_value=(16, 16)), \
                patch.object(favorites, '_search_clock', side_effect=lambda: now[0]), \
                patch.object(favorites, 'SEARCH_SECONDS', 1.0, create=True), \
                patch.object(favorites, 'SEARCH_SCAN', 40), \
                patch.object(favorites.os, 'scandir', slow):
            result = favorites.search_all(roots, 'ext:blend')
        self.assertEqual(len(started), 4)
        self.assertTrue(all(start < 1.0 for start in started + opened))
        self.assertEqual(len(result['rows']), 4)
        self.assertTrue(result['limited'])
        self.assertEqual(result['failedRoots'], 0)
        self.assertEqual(len(os.listdir('/proc/self/fd')), before)

    def test_search_keeps_first_root_hit_when_later_root_open_is_slow(self):
        import os
        from contextlib import contextmanager
        from unittest.mock import patch
        fast = self.make_file('fast/model.blend')
        slow = self.make_file('slow/model.blend')
        roots = [str(fast.parent), str(slow.parent)]
        scope = favorites.scope_fd
        now = [0.0]

        @contextmanager
        def delayed(root):
            if root == roots[1]:
                now[0] += 1.25
            with scope(root) as opened:
                yield opened

        before = len(os.listdir('/proc/self/fd'))
        with patch.object(favorites, 'scope_fd', delayed), \
                patch.object(favorites, '_search_clock', side_effect=lambda: now[0]), \
                patch.object(favorites, 'SEARCH_SECONDS', 1.0):
            result = favorites.search_all(roots, 'ext:blend')
        self.assertEqual(result, {
            'rows': [{'path': str(fast), 'kind': 'file', 'root': roots[0]}],
            'limited': True, 'skipped': 0, 'failedRoots': 0})
        self.assertEqual(len(os.listdir('/proc/self/fd')), before)

    def test_search_budget_includes_suspend_and_keeps_partial_results(self):
        import os
        import time
        from contextlib import contextmanager
        from unittest.mock import patch
        roots = []
        for index in range(3):
            root = self.root / str(index)
            root.mkdir()
            for entry in range(4):
                (root / f'model-{entry}.blend').touch()
            roots.append(str(root))
        scan = os.scandir
        boot = [0.0]
        started = []

        def clock(clock_id):
            self.assertEqual(clock_id, time.CLOCK_BOOTTIME)
            return boot[0]

        class Entry:
            def __init__(self, entry):
                self.entry = entry
                self.name = entry.name

            def stat(self, *, follow_symlinks):
                started.append(boot[0])
                info = self.entry.stat(follow_symlinks=follow_symlinks)
                boot[0] += 60.0  # suspend; monotonic does not advance
                return info

        @contextmanager
        def suspended(fd):
            with scan(fd) as entries:
                yield (Entry(entry) for entry in entries)

        before = len(os.listdir('/proc/self/fd'))
        for all_roots in (False, True):
            boot[0] = 0.0
            started.clear()
            with self.subTest(all_roots=all_roots), \
                    patch.object(time, 'monotonic', return_value=0.0), \
                    patch.object(time, 'clock_gettime', side_effect=clock), \
                    patch.object(favorites.os, 'scandir', suspended):
                result = (favorites.search_all(roots, 'ext:blend') if all_roots else
                          favorites.search_folder(roots[0], 'ext:blend'))
                self.assertEqual(started, [0.0])
                self.assertTrue(result['limited'])
                self.assertEqual(len(result['rows']), 1)
                self.assertEqual(result['skipped'], 0)
                if all_roots:
                    self.assertEqual(result['failedRoots'], 0)
                    self.assertEqual(result['rows'][0]['root'], roots[0])
                self.assertEqual(len(os.listdir('/proc/self/fd')), before)

    def test_all_search_rejects_invalid_root_lists_before_scanning(self):
        for roots in ([], [str(self.root)] * 2, [str(self.root / str(i)) for i in range(21)], ['relative'], [str(self.root) + '/']):
            with self.subTest(roots=roots), self.assertRaises(favorites.FolderError):
                favorites.search_all(roots, 'model')
        with self.assertRaises(favorites.FolderError):
            favorites.search_all([str(self.root)], 'ext:')

    def test_all_search_applies_global_result_limit_after_ranking(self):
        for i in range(45):
            self.make_file(f'A/model-{i:02}.blend')
        exact = self.make_file('B/model.blend')
        value = favorites.search_all([str(self.root / 'A'), str(exact.parent)], 'model ext:blend')
        self.assertEqual(len(value['rows']), 40)
        self.assertEqual(value['rows'][0]['path'], str(exact))
        self.assertTrue(value['limited'])


    def test_copy_result_checks_current_scope_without_reading(self):
        import os
        with tempfile.TemporaryDirectory() as base:
            root = Path(base) / 'Assets'
            root.mkdir()
            target = root / '모델 #%.blend'
            target.write_bytes(b'original')
            self.assertEqual(favorites.copy_result(str(root), str(target), 'file'), {'path': str(target), 'kind': 'file'})
            self.assertEqual(target.read_bytes(), b'original')
            folder = root / 'Models'
            folder.mkdir()
            self.assertEqual(favorites.copy_result(str(root), str(folder), 'folder'), {'path': str(folder), 'kind': 'folder'})
            outside = Path(base) / 'outside.txt'
            outside.touch()
            alias = root / 'alias.txt'
            alias.symlink_to(outside)
            hidden = root / '.hidden.txt'
            hidden.touch()
            fifo = root / 'fifo.txt'
            os.mkfifo(fifo)
            target.unlink()
            for path, kind in ((outside, 'file'), (alias, 'file'), (hidden, 'file'), (fifo, 'file'), (target, 'file'), (folder, 'file'), (root, 'folder')):
                with self.subTest(path=path, kind=kind), self.assertRaises(favorites.FolderError):
                    favorites.copy_result(str(root), str(path), kind)


if __name__ == '__main__':
    unittest.main()
