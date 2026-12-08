import os
import tempfile
import unittest
from pathlib import Path
from threading import Event

from apps.native.files import scan_directory, filter_rows
from apps.native.files_mutations import create_folder, rename_entry
from apps.native.files_copy import copy_file, CopyCancelled


class IntegrationTests(unittest.TestCase):
    def test_snapshot_and_workflow(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / '작업.blend'
            source.write_bytes(b'BLENDER' + b'x' * 1500000)
            other = root / 'other.unknown'
            other.write_bytes(b'x')
            (root / 'link').symlink_to(source)
            snapshot = scan_directory(tmp)
            self.assertIn(str(other), snapshot['identities'])
            self.assertNotIn(str(root / 'link'), snapshot['identities'])
            self.assertNotIn(str(root / 'link'), snapshot['mutationIdentities'])
            self.assertEqual(filter_rows(snapshot['rows'], '', False, 'size')[0]['name'], source.name)
            self.assertTrue(next(r for r in snapshot['rows'] if r['path'] == str(source))['canOpen'])
            create_folder(tmp, snapshot['directoryIdentity'], '대상')
            dest = root / '대상'
            target = scan_directory(str(dest))
            self.assertTrue(copy_file(str(source), snapshot['identities'][str(source)],
                                      str(dest), target['directoryIdentity'], Event()))
            copied = dest / source.name
            self.assertEqual(copied.read_bytes(), source.read_bytes())
            with self.assertRaises(FileExistsError):
                copy_file(str(source), snapshot['identities'][str(source)], str(dest), target['directoryIdentity'], Event())
            target = scan_directory(str(dest))
            rename_entry(str(dest), target['directoryIdentity'], copied.name,
                         target['mutationIdentities'][str(copied)], '복사본.blend')
            self.assertEqual((dest / '복사본.blend').read_bytes(), source.read_bytes())
            self.assertTrue(source.exists())
            self.assertEqual([p.name for p in dest.iterdir()], ['복사본.blend'])

    def test_source_change_and_cancel(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / 'original.txt'
            src.write_text('initial')
            # Give the same-size write a distinct mtime even on a coarse filesystem.
            os.utime(src, (1, 1))
            before = src.stat()
            dest = root / 'dest'
            dest.mkdir()
            snapshot = scan_directory(tmp)
            target = scan_directory(str(dest))
            cancel = Event()
            cancel.set()
            with self.assertRaises(CopyCancelled):
                copy_file(str(src), snapshot['identities'][str(src)], str(dest), target['directoryIdentity'], cancel)
            self.assertEqual(list(dest.iterdir()), [])
            src.write_text('changed')
            after = src.stat()
            self.assertTrue(os.path.samestat(before, after))
            self.assertEqual(after.st_size, before.st_size)
            self.assertNotEqual(after.st_mtime_ns, before.st_mtime_ns)
            with self.assertRaises(ValueError):
                copy_file(str(src), snapshot['identities'][str(src)], str(dest), target['directoryIdentity'], Event())
            with self.assertRaises(ValueError):
                rename_entry(tmp, snapshot['directoryIdentity'], src.name,
                             snapshot['mutationIdentities'][str(src)], 'renamed.txt')
            self.assertEqual(src.read_text(), 'changed')
            self.assertEqual(list(dest.iterdir()), [])

    def test_replaced_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / 'original.txt'
            src.write_text('original')
            dest = root / 'dest'
            dest.mkdir()
            snapshot = scan_directory(tmp)
            target = scan_directory(str(dest))
            dest.rename(root / 'old')
            dest.mkdir()
            with self.assertRaises(ValueError):
                copy_file(str(src), snapshot['identities'][str(src)], str(dest), target['directoryIdentity'], Event())
            with self.assertRaises(ValueError):
                create_folder(str(dest), target['directoryIdentity'], 'new')
            self.assertEqual(list(dest.iterdir()), [])
            self.assertEqual(list((root / 'old').iterdir()), [])
