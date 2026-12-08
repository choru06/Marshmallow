import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from PIL import Image
from apps.native.board_core import BoardStore, inspect_batch, preview_file, layout_positions, WORLD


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

    def test_import_rejects_replaced_ancestor_path(self):
        import os
        folder = self.root / 'chosen'
        folder.mkdir()
        path = folder / 'item.png'
        raw = self.image().read_bytes()
        path.write_bytes(raw)
        real_lstat = os.lstat

        def replace(value, *args, **kwargs):
            folder.rename(self.root / 'retired')
            folder.mkdir()
            path.write_bytes(raw)
            return real_lstat(value, *args, **kwargs)

        with patch('apps.native.notes_files.os.lstat', side_effect=replace):
            with self.assertRaisesRegex(ValueError, 'changed-file'):
                preview_file(path)

    def test_import_rejects_same_size_edit_with_restored_mtime(self):
        import os
        path = self.image()
        original = path.stat()
        real_fstat = os.fstat
        calls = 0

        def edit(fd):
            nonlocal calls
            calls += 1
            if calls == 3:
                path.write_bytes(path.read_bytes())
                os.utime(path, ns=(original.st_atime_ns, original.st_mtime_ns))
            return real_fstat(fd)

        with patch('apps.native.notes_files.os.fstat', side_effect=edit):
            with self.assertRaisesRegex(ValueError, 'changed-file'):
                preview_file(path)

    def test_import_rejects_empty_and_fifo_without_opening_contents(self):
        import os
        empty = self.root / 'empty.png'
        empty.touch()
        fifo = self.root / 'pipe.png'
        os.mkfifo(fifo)
        for path in (empty, fifo):
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, 'invalid-file'):
                preview_file(path)

    def test_arrange_undo_redo_preserves_geometry_and_preview(self):
        board = self.store.create('작업')
        self.store.add(board, [preview_file(self.image('a.png')), preview_file(self.image('b.png'))])
        before = self.store.cards(board)
        self.store.edit(board, before[1]['id'], before[1]['revision'], 300, 800, 480, '의상')
        before = self.store.cards(board)
        expected = [(r['id'], r['revision']) for r in before]
        undo = self.store.arrange(board, expected, 'grid')
        arranged = self.store.cards(board)
        self.assertEqual(arranged[0]['y'], arranged[1]['y'])
        self.assertGreaterEqual(arranged[1]['x'] - arranged[0]['x'], 480)
        self.assertEqual([(r['size'], r['groupName'], r['preview']) for r in arranged],
                         [(r['size'], r['groupName'], r['preview']) for r in before])
        redo = self.store.restore_layout(board, undo)
        self.assertEqual([(r['x'], r['y']) for r in self.store.cards(board)],
                         [(r['x'], r['y']) for r in before])
        self.store.restore_layout(board, redo)
        self.assertEqual([(r['x'], r['y']) for r in self.store.cards(board)],
                         [(r['x'], r['y']) for r in arranged])

    def test_batch_conflict_is_atomic_and_group_move_clamps(self):
        board = self.store.create('A')
        self.store.add(board, [preview_file(self.image('a.png')), preview_file(self.image('b.png'))])
        before = self.store.cards(board)
        stale = [(r['id'], r['revision']) for r in before]
        second = before[1]
        other = BoardStore(self.path)
        self.addCleanup(other.close)
        other.edit(board, second['id'], second['revision'], WORLD-240, 100, 240, '')
        latest = self.store.cards(board)
        with self.assertRaisesRegex(ValueError, 'conflict'):
            self.store.arrange(board, stale, 'top')
        self.assertEqual(self.store.cards(board), latest)
        expected = [(r['id'], r['revision']) for r in latest]
        self.store.arrange(board, expected, 'move', 100, -100)
        after = self.store.cards(board)
        self.assertEqual([r['x'] for r in after], [r['x'] for r in latest])
        self.assertEqual(after[1]['y'] - after[0]['y'], latest[1]['y'] - latest[0]['y'])

    def test_rename_and_oversize_layout(self):
        a, b = self.store.create('원래'), self.store.create('다른')
        self.store.rename(a, '원래', '새 이름')
        self.assertEqual(next(r['name'] for r in self.store.boards() if r['id'] == a), '새 이름')
        with self.assertRaisesRegex(ValueError, 'conflict'):
            self.store.rename(a, '원래', '또 다른')
        with self.assertRaisesRegex(ValueError, 'board-name-or-limit'):
            self.store.rename(a, '새 이름', '다른')
        rows = [dict(id=str(i), x=0, y=0, size=720) for i in range(64)]
        with self.assertRaisesRegex(ValueError, 'layout-too-large'):
            layout_positions(rows, 'grid')
