"""Central-directory validation is bounded, cancellable and preserves path policy."""
from io import BytesIO
from threading import Event
import unittest
from unittest.mock import patch
import warnings
import zipfile

from apps.native import archive_zip as archive
from apps.native.archive_fs import CopyCancelled


def fixture(names):
    stream = BytesIO()
    with warnings.catch_warnings(), zipfile.ZipFile(stream, 'w') as output:
        warnings.simplefilter('ignore', UserWarning)
        for name in names:
            output.writestr(name, b'' if name.endswith('/') else b'x')
    return stream.getvalue()


class ArchivePreflightTests(unittest.TestCase):
    def test_normalizes_each_component_at_most_once_per_entry(self):
        names = ['/'.join(['한글'] * 20 + [f'file{i}']) for i in range(50)]
        with zipfile.ZipFile(BytesIO(fixture(names))) as source:
            with patch.object(archive.unicodedata, 'normalize', wraps=archive.unicodedata.normalize) as normalize:
                entries, directories, total = archive._extract_plan(source, len(names))
        self.assertEqual(len(entries), len(names))
        self.assertEqual(len(directories), 20)
        self.assertEqual(total, len(names))
        self.assertLessEqual(normalize.call_count, 21 * len(names))

    def test_cancel_during_central_validation_stops_before_next_header(self):
        data = fixture([f'file{i}' for i in range(20)])
        cancel = Event()
        headers = []

        class Stream(BytesIO):
            def read(self, count=-1):
                result = super().read(count)
                if result.startswith(b'PK\x01\x02'):
                    headers.append(result)
                    cancel.set()
                return result

        with self.assertRaises(CopyCancelled):
            archive._central(Stream(data), len(data), cancel=cancel)
        self.assertEqual(len(headers), 1)

    def test_cancel_during_path_plan_stops_before_next_entry(self):
        names = [f'folder/file{i}' for i in range(20)]
        cancel = Event()
        real = archive._parts
        seen = []

        def parts(*args):
            seen.append(args)
            cancel.set()
            return real(*args)

        with zipfile.ZipFile(BytesIO(fixture(names))) as source, patch.object(archive, '_parts', side_effect=parts):
            with self.assertRaises(CopyCancelled):
                archive._extract_plan(source, len(names), cancel=cancel)
        self.assertEqual(len(seen), 1)

    def test_valid_plan_and_conflicts(self):
        names = ['한글/a', '한글/b', '한글/', 'empty/']
        raw = fixture(names)
        self.assertEqual(archive._central(BytesIO(raw), len(raw)), len(names))
        with zipfile.ZipFile(BytesIO(raw)) as source:
            entries, directories, total = archive._extract_plan(source, len(names))
        self.assertEqual([info.filename for _, info in entries], names)
        self.assertEqual(directories, [('empty',), ('한글',)])
        self.assertEqual(total, 2)
        for names in (['A/a', 'a/b'], ['é/a', 'e\u0301/b'], ['a', 'a/b'], ['a/b', 'a'], ['a', 'a']):
            with self.subTest(names=names), zipfile.ZipFile(BytesIO(fixture(names))) as source:
                with self.assertRaises(ValueError):
                    archive._extract_plan(source, len(names))

    def test_cancel_empty_archive_and_last_entry(self):
        empty = fixture([])
        cancel = Event()
        cancel.set()
        with self.assertRaises(CopyCancelled):
            archive._central(BytesIO(empty), len(empty), cancel=cancel)
        with zipfile.ZipFile(BytesIO(empty)) as source, self.assertRaises(CopyCancelled):
            archive._extract_plan(source, 0, cancel=cancel)
        cancel.clear()
        data = fixture(['file'])
        real = archive._parts
        def last(*args):
            cancel.set()
            return real(*args)
        with zipfile.ZipFile(BytesIO(data)) as source, patch.object(archive, '_parts', side_effect=last):
            with self.assertRaises(CopyCancelled):
                archive._extract_plan(source, 1, cancel=cancel)

    def test_public_catalog_and_crc_operations_stop_planning_on_cancel(self):
        import os
        from pathlib import Path
        import tempfile
        from apps.native.archive_catalog import capture, inspect_zip, verify_zip

        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'project.zip'
            path.write_bytes(fixture([f'folder/file{i}' for i in range(20)]))
            expected = capture(str(path), False)
            real = archive._parts
            for operation in (inspect_zip, verify_zip):
                with self.subTest(operation=operation.__name__):
                    cancel, seen = Event(), []
                    def parts(*args):
                        seen.append(args)
                        cancel.set()
                        return real(*args)
                    before = len(os.listdir('/proc/self/fd'))
                    with patch.object(archive, '_parts', side_effect=parts), self.assertRaises(CopyCancelled):
                        operation(str(path), expected, cancel)
                    self.assertEqual(len(seen), 1)
                    self.assertEqual(len(os.listdir('/proc/self/fd')), before)
                    self.assertEqual(list(Path(temp).iterdir()), [path])

    def test_known_deep_parent_preserves_exact_path_and_type_conflicts(self):
        names = ['한글/A/b/x', 'other/folder/z', '한글/A/b/y',
                 '한글/A/b/nested/a', '한글/A/b/', '한글/A/b/nested/',
                 '한글/A/b/nested/c']
        with zipfile.ZipFile(BytesIO(fixture(names))) as source:
            entries, directories, total = archive._extract_plan(source, len(names))
            self.assertEqual([info.filename for _, info in entries], names)
        self.assertEqual(directories, sorted([
            ('한글',), ('한글', 'A'), ('한글', 'A', 'b'), ('한글', 'A', 'b', 'nested'),
            ('other',), ('other', 'folder')]))
        self.assertEqual(total, 5)
        for names in (['a/b/c', 'a/b/d', 'A/b/e'],
                      ['a/b/c', 'a/b/d', 'a/B/e'],
                      ['a/b/c', 'a/b/d', 'a/b/C'],
                      ['a/b/c', 'a/b/d', 'a/b/c/'],
                      ['a/b/c', 'a/b/d', 'a/b/c/e'],
                      ['a/b/c', 'a/b/d', 'a/b'],
                      ['é/b/c', 'é/b/d', 'e\u0301/b/e'],
                      ['a/b/c', 'a/b/d', 'a/b/c']):
            with self.subTest(names=names), zipfile.ZipFile(BytesIO(fixture(names))) as source:
                with self.assertRaisesRegex(ValueError, 'conflicting ZIP paths|duplicate ZIP entry'):
                    archive._extract_plan(source, len(names))

    def test_known_parent_preserves_implicit_directory_budget(self):
        # Three implicit directories and 4,997 files exactly fill the budget.
        names = [f'a/b/c/{i}' for i in range(4997)]
        with zipfile.ZipFile(BytesIO(fixture(names))) as source:
            entries, directories, total = archive._extract_plan(source, len(names))
        self.assertEqual((len(entries), len(directories), total), (4997, 3, 4997))
        names.append('a/b/c/extra')
        with zipfile.ZipFile(BytesIO(fixture(names))) as source:
            with self.assertRaisesRegex(ValueError, 'ZIP entry limit'):
                archive._extract_plan(source, len(names))

