import os
import tempfile
import unittest
from pathlib import Path

from apps.native.files import scan_directory, filter_rows


class FilesTests(unittest.TestCase):
    def test_trash_eligible_scan_row_roundtrips_using_existing_mutation_identity(self):
        from unittest.mock import patch

        from apps.native.files_mutations import directory_identity, entry_identity
        from apps.native.files_trash import TrashStore

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "source"
            folder.mkdir()
            file = folder / " 작업 <scene>.blend "
            file.write_bytes(b"model")
            shared = folder / "shared"
            shared.touch()
            os.link(shared, folder / "alias")
            (folder / "link").symlink_to(file)
            (folder / "directory").mkdir()
            os.mkfifo(folder / "fifo")

            snapshot = scan_directory(str(folder))
            self.assertTrue(all(os.path.isabs(row["path"]) for row in snapshot["rows"]))
            rows = {row["name"]: row["canTrash"] for row in snapshot["rows"]}
            self.assertEqual(rows, {file.name: True, "shared": False, "alias": False,
                                    "link": False, "directory": False, "fifo": False})
            with patch("apps.native.files.os.getuid", return_value=os.getuid() + 1):
                self.assertFalse(any(row["canTrash"] for row in scan_directory(str(folder))["rows"]))

            identities = snapshot["mutationIdentities"]
            self.assertEqual(identities[str(shared)], entry_identity(shared.stat()))
            self.assertEqual(identities[str(file)], entry_identity(file.stat()))
            self.assertEqual(snapshot["directoryIdentity"], directory_identity(folder.stat()))
            store = TrashStore(root / "trash")
            before = file.stat()
            self.assertEqual(store.put(str(file), identities[str(file)], snapshot["directoryIdentity"]), "moved")
            self.assertNotIn(str(file), [row["path"] for row in scan_directory(str(folder))["rows"]])
            records, skipped = store.list()
            self.assertEqual(skipped, 0)
            self.assertEqual(len(records), 1)
            self.assertEqual(store.restore(records[0]), "restored")
            self.assertEqual(file.read_bytes(), b"model")
            self.assertEqual(file.stat().st_ino, before.st_ino)
            restored = next(row for row in scan_directory(str(folder))["rows"] if row["path"] == str(file))
            self.assertTrue(restored["canTrash"])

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

    def test_reverse_orders_preserve_partitions_ties_and_filters(self):
        from apps.native.files import _name_key
        def row(name, kind='file', size=0, mtime=0):
            return dict(name=name, kind=kind, hidden=name.startswith('.'), size=size, modifiedMs=mtime)
        rows = [row('folder2', 'directory'), row('folder10', 'directory'),
                row('frame2.blend', size=5, mtime=30), row('frame10.blend', size=5, mtime=10),
                row('frame3.blend', size=1, mtime=30), row('link', 'link'), row('pipe', 'other'),
                row('.frame4.blend', size=0, mtime=0)]
        rows.sort(key=lambda r: (r['kind'] != 'directory', _name_key(r['name'])))
        def names(order, query='', hidden=False, category='all'):
            return [r['name'] for r in filter_rows(rows, query, hidden, order,
                    name_ordered=True, category=category)]
        self.assertEqual(names('name-desc'), ['folder10','folder2','pipe','link','frame10.blend','frame3.blend','frame2.blend'])
        self.assertEqual(names('size-asc'), ['folder2','folder10','frame3.blend','frame2.blend','frame10.blend','link','pipe'])
        self.assertEqual(names('modified-asc'), ['folder2','folder10','frame10.blend','frame2.blend','frame3.blend','link','pipe'])
        self.assertEqual(names('size-asc','frame blend',True,'file'), ['.frame4.blend','frame3.blend','frame2.blend','frame10.blend'])

    def test_reverse_orders_agree_with_unordered_snapshot(self):
        import random
        from apps.native.files import _name_key
        rng = random.Random(17)
        rows = [dict(name=f'{i:03}-frame{i%21}.blend', kind=rng.choice(['file','directory','link','other']),
                     hidden=False, size=rng.randrange(5), modifiedMs=rng.randrange(7)) for i in range(500)]
        ordered = sorted(rows, key=lambda r: (r['kind'] != 'directory', _name_key(r['name'])))
        for order in ('name-desc','size-asc','modified-asc','size','modified'):
            for query in ('','frame','frame1 blend','"frame2.blend"','notfound'):
                self.assertEqual(filter_rows(ordered, query, True, order, name_ordered=True),
                                 filter_rows(rows, query, True, order))
                self.assertEqual(ordered, sorted(rows, key=lambda r: (r['kind'] != 'directory', _name_key(r['name']))))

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

    def test_asset_categories_compose_with_word_and_phrase_search_and_hidden(self):
        from apps.native.files import FILTER_CATEGORIES, filter_rows, index_names
        def row(name, kind='file', preview=''):
            return {'name': name, 'kind': kind, 'hidden': name.startswith('.'),
                    'previewKind': preview, 'size': 0, 'modifiedMs': 0}
        rows = [row('folder.png', 'directory'), row('scene.BLEND', preview='blend'),
                row('scene.FBX'), row('Cafe\u0301_Albedo.PNG', preview='image'),
                row('scene.exr'), row('readme.MD', preview='text'),
                row('report.PDF'), row('clip.MP4'), row('song.WAV'),
                row('pack.ZIP'), row('image.png', 'link'), row('pipe.obj', 'other'),
                row('.hidden.png', preview='image'), row('.png'), row('README')]
        expected = {
            'all': [r['name'] for r in rows if not r['hidden']],
            'folder': ['folder.png'],
            'file': ['scene.BLEND', 'scene.FBX', 'Cafe\u0301_Albedo.PNG', 'scene.exr',
                     'readme.MD', 'report.PDF', 'clip.MP4', 'song.WAV', 'pack.ZIP', 'README'],
            '3d': ['scene.BLEND', 'scene.FBX'],
            'image': ['Cafe\u0301_Albedo.PNG', 'scene.exr'],
            'document': ['readme.MD', 'report.PDF'],
            'media': ['clip.MP4', 'song.WAV'],
            'archive': ['pack.ZIP'],
            'preview': ['scene.BLEND', 'Cafe\u0301_Albedo.PNG', 'readme.MD'],
        }
        self.assertEqual(set(FILTER_CATEGORIES), set(expected))
        keys = index_names(rows)
        for category, names in expected.items():
            with self.subTest(category=category):
                self.assertEqual([r['name'] for r in filter_rows(rows, '', False,
                    category=category, name_keys=keys)], names)
        self.assertEqual([r['name'] for r in filter_rows(rows, 'CAFÉ', False, category='image')],
                         ['Cafe\u0301_Albedo.PNG'])
        self.assertEqual([r['name'] for r in filter_rows(rows, '', True, category='image')],
                         ['Cafe\u0301_Albedo.PNG', 'scene.exr', '.hidden.png'])
        self.assertEqual(filter_rows(rows, 'scene FBX', False, category='3d'), rows[2:3])
        self.assertEqual(filter_rows(rows, '"scene FBX"', False, category='3d'), [])
        self.assertEqual(filter_rows(rows, '', False, category='archive'), rows[9:10])
        with self.assertRaises(ValueError):
            filter_rows(rows, '', False, category='invalid')

    def test_scan_reuses_safe_parent_but_checks_each_name_and_keeps_preview(self):
        import stat
        from unittest.mock import patch
        from apps.native.files_open import _safe_candidate_path, open_candidate
        from apps.native.files_compat import compat_candidate
        from apps.native.files_preview import preview_kind

        with tempfile.TemporaryDirectory() as tmp:
            for parent in ('normal', 'unsafe\u202e'):
                folder = Path(tmp) / parent
                folder.mkdir()
                for name in ('plain.txt', '.hidden.png', 'file.', '..name', 'a\u202e.png',
                             'a\x01.exe', 'Cafe\u0301.BLEND', 'launch.exe', 'raw',
                             'file\x7f.txt', 'b\\a.jpg'):
                    (folder / name).touch()
                (folder / 'exec').touch()
                (folder / 'exec').chmod(0o755)
                (folder / 'dir.png').mkdir()
                (folder / 'link.png').symlink_to('plain.txt')
                os.mkfifo(folder / 'pipe.png')
                fd = os.open(os.fsencode(folder) + b'/invalid-\xff', os.O_CREAT | os.O_WRONLY, 0o600)
                os.close(fd)
                with patch('apps.native.files._safe_candidate_path', wraps=_safe_candidate_path) as check:
                    snapshot = scan_directory(str(folder))
                    check.assert_called_once_with(str(folder.resolve()))
                self.assertEqual(snapshot['skipped'], 1)
                self.assertEqual(len(snapshot['rows']), 15)
                for row in snapshot['rows']:
                    mode = os.lstat(row['path']).st_mode
                    self.assertEqual(row['canOpen'], open_candidate(row['path'], mode))
                    self.assertEqual(row['canCompat'], compat_candidate(row['path'], mode))
                    self.assertEqual(row['previewKind'], preview_kind(row['path']) if stat.S_ISREG(mode) else '')
                # A rejected path remains visible and may still have a metadata preview.
                unsafe = next(row for row in snapshot['rows'] if row['name'] == 'a\u202e.png')
                self.assertFalse(unsafe['canOpen'])
                self.assertFalse(unsafe['canCompat'])
                self.assertEqual(unsafe['previewKind'], 'image')

