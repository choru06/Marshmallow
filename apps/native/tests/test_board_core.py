import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from PIL import Image
from apps.native.board_core import BoardStore, inspect_batch, preview_file


class BoardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.path = self.root / 'private/boards.sqlite3'
        self.store = BoardStore(self.path)
        self.addCleanup(self.store.close)

    def image(self, name='reference.png'):
        path = self.root / name
        Image.new('RGBA', (1000, 500), (200, 50, 30, 128)).save(path)
        return path

    def test_preview_persistent_independent_of_source(self):
        source = self.image()
        board = self.store.create('캐릭터')
        row = preview_file(source)
        with Image.open(BytesIO(row[1])) as image:
            self.assertEqual(image.size, (512, 256))
            self.assertEqual(image.mode, 'RGB')
        self.store.add(board, [row])
        source.unlink()
        other = BoardStore(self.path)
        self.addCleanup(other.close)
        self.assertEqual(other.cards(board)[0]['preview'], row[1])

    def test_group_geometry_and_conflict(self):
        board = self.store.create('A')
        self.store.add(board, [preview_file(self.image())])
        card = self.store.cards(board)[0]
        other = BoardStore(self.path)
        self.addCleanup(other.close)
        other.edit(board, card['id'], 1, 100, 200, 480, '의상')
        with self.assertRaisesRegex(ValueError, 'conflict'):
            self.store.edit(board, card['id'], 1, 0, 0, 240, '')
        with self.assertRaises(ValueError):
            self.store.edit(board, card['id'], 2, 4000, 0, 480, '')
        row = self.store.cards(board)[0]
        self.assertEqual((row['x'], row['y'], row['size'], row['groupName']), (100, 200, 480, '의상'))
        with self.assertRaisesRegex(ValueError, 'conflict'):
            self.store.remove(board, card['id'], 1)
        self.store.remove(board, card['id'], 2)
        self.assertTrue(self.image().exists())

    def test_project_isolation_and_delete_guard(self):
        a, b = self.store.create('A'), self.store.create('B')
        self.store.add(a, [preview_file(self.image())])
        self.assertEqual(self.store.cards(b), [])
        with self.assertRaisesRegex(ValueError, 'board-not-empty'):
            self.store.remove_board(a)
        with self.assertRaisesRegex(ValueError, 'board-name-or-limit'):
            self.store.create('a')
        self.store.remove_board(b)
        self.assertEqual(len(self.store.boards()), 1)

    def test_batch_and_limit_atomicity(self):
        a, b = self.image('a.png'), self.image('b.png')
        rows, skipped = inspect_batch([a, b, self.root / 'missing.png', a])
        self.assertEqual((len(rows), skipped), (2, 1))
        board = self.store.create('A')
        with patch('apps.native.board_core.MAX_CARDS', 1):
            with self.assertRaisesRegex(ValueError, 'card-limit'):
                self.store.add(board, rows)
        self.assertEqual(self.store.cards(board), [])
        self.store.add(board, rows)
        self.assertEqual(len({(r['x'], r['y']) for r in self.store.cards(board)}), 2)

    def test_reject_links_corrupt_and_oversize(self):
        source = self.image()
        link = self.root / 'link.png'
        link.symlink_to(source)
        broken = self.root / 'broken.png'
        broken.write_bytes(b'not an image')
        self.assertEqual(inspect_batch([link, broken]), ([], 2))
        with patch('apps.native.board_core.MAX_FILE', 1):
            with self.assertRaises(ValueError):
                preview_file(source)
