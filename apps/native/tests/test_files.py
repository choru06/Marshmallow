import os
import tempfile
import unittest
from pathlib import Path

from apps.native.files import scan_directory, filter_rows


class FilesTests(unittest.TestCase):
    def test_trash_snapshot_only_single_link_regular_files(self):
        from apps.native.files_trash import TrashStore, identity, directory_identity
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / 'source'
            source.mkdir()
            regular = source / 'scene.blend'
            regular.write_bytes(b'model')
            (source / 'shared').touch()
            os.link(source / 'shared', source / 'alias')
            (source / 'link').symlink_to(regular)
            os.mkfifo(source / 'fifo')
            snapshot = scan_directory(str(source))
            self.assertEqual(snapshot['trashDirectory'], directory_identity(source.stat()))
            self.assertEqual(snapshot['trashIdentities'], {str(regular): identity(regular.stat())})
            self.assertEqual([row['path'] for row in snapshot['rows'] if row['canTrash']], [str(regular)])
            store = TrashStore(root / 'trash')
            store.put(str(regular), snapshot['trashIdentities'][str(regular)], snapshot['trashDirectory'])
            self.assertNotIn(str(regular), [row['path'] for row in scan_directory(str(source))['rows']])
            records, skipped = store.list()
            self.assertEqual(skipped, 0)
            store.restore(records[0])
            self.assertEqual(regular.read_bytes(), b'model')

    def test_order_hidden_and_links(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            (path / 'zFolder').mkdir()
            (path / 'a.txt').write_text('hello')
            (path / '.secret').touch()
            (path / 'link').symlink_to(path / 'zFolder')
            (path / 'broken').symlink_to(path / 'missing')
            os.mkfifo(path / 'pipe')
            snapshot = scan_directory(tmp)
            rows = snapshot['rows']
            self.assertEqual([r['name'] for r in rows], ['zFolder', '.secret', 'a.txt', 'broken', 'link', 'pipe'])
            self.assertEqual([r['kind'] for r in rows], ['directory', 'file', 'file', 'link', 'link', 'other'])
            self.assertEqual(rows[2]['size'], 5)
            self.assertEqual([r['name'] for r in filter_rows(rows, '', False)], ['zFolder', 'a.txt', 'broken', 'link', 'pipe'])
            self.assertEqual([r['name'] for r in filter_rows(rows, 'A.TXT', True)], ['a.txt'])

    def test_sort_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            (path / 'zFolder').mkdir()
            (path / 'aFolder').mkdir()
            for name, size, mtime in [('a.txt', 1, 100), ('b.txt', 8, 200),
                                      ('c.txt', 8, 300), ('.hidden.txt', 99, 400)]:
                file = path / name
                file.write_bytes(b'x' * size)
                os.utime(file, (mtime, mtime))
            (path / 'link').symlink_to(path / 'b.txt')
            os.mkfifo(path / 'pipe')
            rows = scan_directory(tmp)['rows']
            original = list(rows)
            def names(order, query='', hidden=False):
                return [row['name'] for row in filter_rows(rows, query, hidden, order)]
            self.assertEqual(names('name'), ['aFolder', 'zFolder', 'a.txt', 'b.txt', 'c.txt', 'link', 'pipe'])
            self.assertEqual(names('size'), ['aFolder', 'zFolder', 'b.txt', 'c.txt', 'a.txt', 'link', 'pipe'])
            self.assertEqual(names('modified'), ['aFolder', 'zFolder', 'c.txt', 'b.txt', 'a.txt', 'link', 'pipe'])
            self.assertEqual(names('size', 'TXT', True), ['.hidden.txt', 'b.txt', 'c.txt', 'a.txt'])
            self.assertEqual(names('modified', 'TXT'), ['c.txt', 'b.txt', 'a.txt'])
            self.assertEqual(rows, original)
            self.assertEqual(next(r for r in rows if r['name'] == 'c.txt')['modifiedMs'], 300000)
            with self.assertRaises(ValueError):
                names('invalid')

    def test_unicode_and_unrepresentable_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / 'Cafe\u0301 한글').touch()
            fd = os.open(os.fsencode(tmp) + b'/bad\xff', os.O_CREAT | os.O_WRONLY, 0o600)
            os.close(fd)
            snapshot = scan_directory(tmp)
            self.assertEqual(snapshot['skipped'], 1)
            self.assertEqual(len(filter_rows(snapshot['rows'], 'CAFÉ 한글', True)), 1)

    def test_bound_and_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            for n in range(5):
                (path / str(n)).touch()
            snapshot = scan_directory(tmp, limit=3)
            self.assertTrue(snapshot['limited'])
            self.assertEqual(len(snapshot['rows']), 3)
            with self.assertRaises(OSError):
                scan_directory(str(path / 'missing'))
            with self.assertRaises(OSError):
                scan_directory(str(path / '0'))
            with self.assertRaises(ValueError):
                scan_directory('relative')

    def test_exact_paths_and_parent(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            (path / ' a ').mkdir()
            (path / ' a ' / '한글').touch()
            snapshot = scan_directory(str(path / ' a '))
            self.assertEqual(snapshot['path'], str(path / ' a '))
            self.assertEqual(snapshot['parent'], str(path))
            self.assertEqual(snapshot['rows'][0]['path'], str(path / ' a ' / '한글'))
            self.assertEqual(scan_directory('/', limit=1)['parent'], '/')
