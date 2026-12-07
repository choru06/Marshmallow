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


if __name__ == '__main__':
    unittest.main()
