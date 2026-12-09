import tempfile
import time
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from PIL import Image
from apps.native import files_preview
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
        real_verify = files_preview.verify_path_identity

        def replace(value, expected):
            folder.rename(self.root / 'retired')
            folder.mkdir()
            path.write_bytes(raw)
            return real_verify(value, expected)

        with patch.object(files_preview, 'verify_path_identity', side_effect=replace):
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
                time.sleep(.02)  # Linux ctime is coarse-grained.
                path.write_bytes(path.read_bytes())
                os.utime(path, ns=(original.st_atime_ns, original.st_mtime_ns))
            return real_fstat(fd)

        with patch('apps.native.board_core.os.fstat', side_effect=edit):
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

    def test_add_reads_only_existing_geometry_and_blob_lengths(self):
        board = self.store.create('A')
        preview = b'x' * (128 * 1024)
        self.store.add(board, [('old', preview), ('second', preview)])
        before = self.store.cards(board)
        self.store.edit(board, before[0]['id'], 1, 100, 100, 240, '')
        with patch.object(self.store, 'cards', side_effect=AssertionError('full preview read')):
            self.store.add(board, [('new', b'new'), ('another', b'new')])
        after = self.store.cards(board)
        self.assertEqual([(r['x'], r['y']) for r in after], [(100,100),(296,32),(560,32),(824,32)])
        self.assertEqual([r['preview'] for r in after[:2]], [preview, preview])

    def test_add_keeps_preview_limits_and_legacy_dynamic_types(self):
        from apps.native.board_core import MAX_PREVIEW
        board = self.store.create('A')
        self.store.add(board, [('old', b'x')])
        card = self.store.cards(board)[0]['id']
        for invalid in (b'x' * (MAX_PREVIEW+1), 'x\0' + 'y'*MAX_PREVIEW):
            self.store.db.execute('UPDATE cards SET preview=? WHERE id=?', (invalid,card))
            with self.assertRaisesRegex(ValueError, 'card-limit'):
                self.store.add(board, [('new', b'new')])
            self.assertEqual(self.store.db.execute('SELECT count(*) FROM cards').fetchone()[0], 1)
        self.store.db.execute('UPDATE cards SET preview=? WHERE id=?', ('legacy\0text',card))
        self.store.add(board, [('new', b'new')])
        self.assertEqual(self.store.cards(board)[0]['preview'], 'legacy\0text')
        before = self.store.cards(board)
        with self.assertRaisesRegex(ValueError, 'image-limit'):
            self.store.add(board, [('valid', b'yes'), ('invalid', b'')])
        self.assertEqual(self.store.cards(board), before)

    def test_mixed_sizes_fallback_preserves_order_gap_and_margin(self):
        rows = [dict(id=f'{i:03}', x=0, y=0, size=720 if i == 0 else 120)
                for i in range(64)]
        for mode, selected in [('grid', rows), ('horizontal', rows[:20]), ('vertical', rows[:20])]:
            with self.subTest(mode=mode):
                positions = layout_positions(selected, mode)
                self.assertEqual(positions, layout_positions(selected, mode))
                self.assertEqual(positions, sorted(positions, key=lambda point: (point[1], point[0])))
                for i, ((x, y), row) in enumerate(zip(positions, selected)):
                    size = row['size']
                    self.assertTrue(32 <= x <= 4096-32-size)
                    self.assertTrue(32 <= y <= 4096-32-size)
                    for (other_x, other_y), other in zip(positions[:i], selected[:i]):
                        other_size = other['size']
                        self.assertTrue(x+size+24 <= other_x or other_x+other_size+24 <= x
                                        or y+size+24 <= other_y or other_y+other_size+24 <= y)

    def test_uniform_layout_unchanged_and_oversize_still_rejected(self):
        rows = [dict(id=f'{i:03}', x=0, y=0, size=120) for i in range(4)]
        self.assertEqual(layout_positions(rows, 'grid'), [(32,32), (176,32), (32,176), (176,176)])
        with self.assertRaisesRegex(ValueError, 'layout-too-large'):
            layout_positions([dict(id=str(i), x=0, y=0, size=720) for i in range(64)], 'grid')

    def test_layout_reads_selected_metadata_once_in_selection_order(self):
        board = self.store.create('A')
        other = self.store.create('B')
        for _ in range(4):
            self.store.add(board, [('reference', b'x' * 131072)] * 16)
        self.store.add(other, [('outside', b'y')])
        before = self.store.cards(board)
        selected = [(row['id'], row['revision']) for row in reversed(before)]
        trace = []
        self.store.db.set_trace_callback(trace.append)
        try:
            with self.store.transaction():
                rows = self.store._layout_rows(board, selected)
            self.assertEqual([r['id'] for r in rows], [r[0] for r in selected])
            reads = [sql for sql in trace if sql.startswith('SELECT')]
            self.assertEqual(len(reads), 1)
            self.assertNotIn('preview', reads[0])
        finally:
            self.store.db.set_trace_callback(None)
        outside = self.store.cards(other)[0]
        for invalid in ([(selected[0][0], 2)], [(outside['id'], 1)],
                        [('f' * 32, 1)], selected[:1] * 2):
            with self.assertRaises(ValueError):
                self.store.arrange(board, invalid, 'move', 1, 1)
            self.assertEqual(self.store.cards(board), before)
            self.assertFalse(self.store.db.in_transaction)
        undo = self.store.arrange(board, selected, 'move', 1, 1)
        self.assertEqual([item[0] for item in undo], [item[0] for item in selected])
        self.store.restore_layout(board, undo)
        self.assertEqual([(r['id'], r['x'], r['y'], r['preview']) for r in self.store.cards(board)],
                         [(r['id'], r['x'], r['y'], r['preview']) for r in before])

    def test_noop_edit_preserves_revision_and_other_window_approval(self):
        board = self.store.create('A')
        self.store.add(board, [('reference', b'preview')])
        before = self.store.cards(board)[0]
        card = before['id']
        other = BoardStore(self.path)
        self.addCleanup(other.close)
        self.store.edit(board, card, 1, before['x'], before['y'], before['size'], '  ')
        self.assertEqual(self.store.cards(board), [before])
        other.edit(board, card, 1, before['x'] + 1, before['y'], before['size'], 'group')
        changed = self.store.cards(board)[0]
        self.assertEqual(changed['revision'], 2)
        with self.assertRaisesRegex(ValueError, 'conflict'):
            self.store.edit(board, card, 1, changed['x'], changed['y'], changed['size'], 'group')
        self.assertEqual(self.store.cards(board), [changed])

    def test_final_revision_remains_removable_but_cannot_advance(self):
        board = self.store.create('A')
        self.store.add(board, [('reference', b'preview')])
        row = self.store.cards(board)[0]
        card = row['id']
        final = 2**53 - 1
        self.store.db.execute('UPDATE cards SET revision=? WHERE id=?', (final, card))
        with self.assertRaisesRegex(ValueError, 'invalid-revision'):
            self.store.edit(board, card, final, row['x'] + 1, row['y'], row['size'], '')
        with self.assertRaisesRegex(ValueError, 'conflict'):
            self.store.remove(board, card, final - 1)
        self.store.remove(board, card, final)
        self.assertEqual(self.store.cards(board), [])
