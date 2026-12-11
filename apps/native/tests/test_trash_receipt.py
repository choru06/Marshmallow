"""Post-rename receipt must survive directory syncs in both trash backends."""
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from apps.native import files_trash as private
from apps.native import files_standard_trash as standard
from apps.native.files_mutations import directory_identity, entry_identity


class TrashReceiptTests(unittest.TestCase):
    def test_same_size_edit_during_sync_is_unconfirmed(self):
        for backend in (private, standard):
            for restoring in (False, True):
                with self.subTest(backend=backend.__name__, restoring=restoring), tempfile.TemporaryDirectory() as tmp:
                    root = Path(tmp)
                    source = root / 'model.blend'
                    source.write_bytes(b'model')
                    store = (private.TrashStore(root / 'vault') if backend is private
                             else standard.StandardTrashStore(home=root, data_home=root / 'data'))
                    expected, parent = entry_identity(source.stat()), directory_identity(root.stat())
                    def put():
                        return store.put(str(source), expected, parent)
                    if restoring:
                        self.assertEqual(put(), 'moved')
                        record = store.list()[0][0]
                    real_sync = backend.sync_all
                    edited = []
                    def sync(*fds):
                        if not edited:
                            if restoring:
                                target = source
                            elif backend is private:
                                target = next(store.path.glob('*/payload'))
                            else:
                                target = next((store.path / 'files').iterdir())
                            before = target.stat()
                            # Filesystems need not advance ctime within 2 ms.
                            # Establish the real edit this receipt must reject.
                            deadline = time.monotonic() + 1
                            while True:
                                target.write_bytes(b'other')
                                os.utime(target, ns=(before.st_atime_ns, before.st_mtime_ns))
                                if target.stat().st_ctime_ns != before.st_ctime_ns:
                                    break
                                self.assertLess(time.monotonic(), deadline,
                                                'filesystem did not publish a new ctime')
                                time.sleep(.01)
                            self.assertEqual(entry_identity(target.stat())[:-1], entry_identity(before)[:-1])
                            self.assertNotEqual(target.stat().st_ctime_ns, before.st_ctime_ns)
                            edited.append(target)
                        return real_sync(*fds)
                    with patch.object(backend, 'sync_all', side_effect=sync):
                        status = store.restore(record) if restoring else put()
                    self.assertEqual(status, 'restored-unconfirmed' if restoring else 'moved-unconfirmed')
                    self.assertEqual(len(edited), 1)
                    self.assertEqual(edited[0].read_bytes(), b'other')
                    # Preserve recovery metadata, including after an uncertain restore.
                    metadata = list(store.path.glob('*/meta.json')) if backend is private else list((store.path / 'info').glob('*.trashinfo'))
                    self.assertEqual(len(metadata), 1)
                    self.assertEqual(source.exists(), restoring)
