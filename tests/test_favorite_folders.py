import importlib.util
from pathlib import Path
import tempfile
import unittest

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


if __name__ == '__main__':
    unittest.main()
