import os
import stat
import tempfile
import unittest
from pathlib import Path

from apps.native.files import scan_directory, filter_rows, FileViewIndex, SORT_ORDERS


class FilesTests(unittest.TestCase):
    def test_scan_classification_preserves_pathlib_and_open_policy(self):
        import random
        from apps.native.files_open import OPEN_SUFFIXES, BLOCKED_PATH, open_candidate
        from apps.native.files_preview import folded_suffix, preview_kind, TEXT_SUFFIXES, IMAGE_SUFFIXES

        def blocked(c):
            return (ord(c) < 32 or 127 <= ord(c) <= 159 or
                    c in '\u061c\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069')

        # Match the exact former predicate, including all Unicode boundaries.
        self.assertTrue(all(bool(BLOCKED_PATH.search(chr(i))) == blocked(chr(i))
                            for i in range(0x110000)))
        rng = random.Random(42)
        paths = ['', '/', '//', '/a/.', '/a.txt/.', '/a.txt/', '/a.txt/..',
                 '.txt', '..txt', '...txt', 'a.txt.', 'a..txt', 'a\\b.txt']
        paths += [''.join(rng.choices('abc./한글 ß\\\n\u202e', k=rng.randrange(30)))
                  + rng.choice(['', '.txt', '.JPG', '.blend', '.md', '/', '.', '/.', '/..'])
                  for _ in range(10000)]
        for path in paths:
            suffix = Path(path).suffix.casefold()
            self.assertEqual(folded_suffix(path), suffix, repr(path))
            self.assertEqual(preview_kind(path), 'text' if suffix in TEXT_SUFFIXES else
                             'image' if suffix in IMAGE_SUFFIXES else '', repr(path))
            for mode in (stat.S_IFREG | 0o644, stat.S_IFREG | 0o755,
                         stat.S_IFDIR, stat.S_IFLNK, stat.S_IFIFO):
                expected = (os.path.isabs(path) and not any(map(blocked, path))
                            and stat.S_ISREG(mode) and not mode & 0o111 and suffix in OPEN_SUFFIXES)
                self.assertEqual(open_candidate(path, mode), expected, repr(path))
        self.assertEqual(folded_suffix(Path('/a.PNG')), '.png')

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ('.txt', '..txt', '...txt', 'a\n.txt', 'a\u202e.pdf', 'good.PNG', 'run.txt'):
                (root / name).touch()
            (root / 'run.txt').chmod(0o755)
            (root / 'folder.txt').mkdir()
            (root / 'link.png').symlink_to(root / 'good.PNG')
            os.mkfifo(root / 'fifo.txt')
            snapshot = scan_directory(tmp)
            rows = {row['name']: row for row in snapshot['rows']}
            self.assertEqual({name for name, row in rows.items() if row['canOpen']},
                             {'..txt', '...txt', 'good.PNG'})
            self.assertEqual({name for name, row in rows.items() if row['previewKind']},
                             {'..txt', '...txt', 'a\n.txt', 'good.PNG', 'run.txt'})
            self.assertEqual(set(snapshot['identities']),
                             {row['path'] for row in rows.values()
                              if row['canOpen'] or row['previewKind']})

    def test_scan_shared_parent_policy_uses_resolved_path(self):
        from apps.native.files_open import open_candidate
        from apps.native.files_preview import file_identity, preview_kind

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            safe = root / 'safe'
            blocked = root / 'blocked\u202e'
            safe.mkdir()
            blocked.mkdir()
            alias = root / 'alias'
            alias.symlink_to(blocked)
            blocked_alias = root / 'alias\u202e'
            blocked_alias.symlink_to(safe)
            for folder in (safe, blocked):
                for name in ('a.txt', 'good.PNG', 'bad\n.txt', 'bad\u202e.pdf',
                             'x.blend', '.txt', '..txt', 'a.txt.', 'run.txt'):
                    (folder / name).touch()
                (folder / 'run.txt').chmod(0o755)
                (folder / 'dir.txt').mkdir()
                (folder / 'link.txt').symlink_to(folder / 'a.txt')
                os.mkfifo(folder / 'pipe.txt')

            for path in (safe, blocked, alias, blocked_alias):
                with self.subTest(path=path):
                    snapshot = scan_directory(str(path))
                    expected_identities = {}
                    for row in snapshot['rows']:
                        info = os.lstat(row['path'])
                        self.assertEqual(row['canOpen'], open_candidate(row['path'], info.st_mode))
                        self.assertEqual(row['previewKind'],
                                         preview_kind(row['path']) if stat.S_ISREG(info.st_mode) else '')
                        if row['canOpen'] or row['previewKind']:
                            expected_identities[row['path']] = file_identity(info)
                    self.assertEqual(snapshot['identities'], expected_identities)
                    self.assertEqual(len(snapshot['rows']), 12)
                    self.assertEqual(sum(row['canOpen'] for row in snapshot['rows']),
                                     4 if path.resolve() == safe else 0)
                    self.assertEqual(sum(bool(row['previewKind']) for row in snapshot['rows']), 5)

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

    def test_view_index_preserves_reference_order_and_bounds_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            (path / 'zFolder').mkdir()
            (path / 'aFolder').mkdir()
            for name in ('Cafe\u0301.blend', 'CAFÉ.blend', 'ß.txt', 'SS.txt',
                         '.hidden.txt', '텍스처.png', 'a.txt', 'b.txt'):
                (path / name).write_text('same size')
                os.utime(path / name, (100, 100))
            (path / 'link').symlink_to(path / 'a.txt')
            os.mkfifo(path / 'pipe')
            rows = scan_directory(tmp)['rows']
            index = FileViewIndex(rows)
            initial = index.visible('', False)
            self.assertEqual(index._orders, {}, 'cold folder open needs no extra indexing')
            self.assertEqual(initial, filter_rows(rows, '', False))
            initial.clear()
            self.assertEqual(index.visible('', False), filter_rows(rows, '', False))
            for query in ('', 'café', 'CAFÉ', 'ß', 'SS', '텍스처', 'txt', 'missing'):
                for hidden in (False, True):
                    for order in SORT_ORDERS:
                        expected = filter_rows(rows, query, hidden, order)
                        actual = index.visible(query, hidden, order)
                        self.assertEqual(actual, expected)
                        self.assertTrue(all(a is b for a, b in zip(actual, expected)))
                        self.assertLessEqual(len(index._results), 8)
            self.assertEqual(set(index._orders), set(SORT_ORDERS))
            with self.assertRaises(ValueError):
                index.visible('', False, 'invalid')
