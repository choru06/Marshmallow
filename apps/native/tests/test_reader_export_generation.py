"""Do not publish a subscription backup from an observed retired store."""
from contextlib import closing
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch

from apps.native.reader_core import ReaderStore
from apps.native.reader_opml import export_subscriptions, import_subscriptions, parse_opml


class ReaderExportGenerationTests(unittest.TestCase):
    def test_storage_rechecked_after_staging_fsync(self):
        for phase in ('permissions', 'file', 'directory'):
            with self.subTest(phase=phase), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                source = root / 'private' / 'reader.sqlite3'
                output = root / 'feeds.opml'
                with closing(ReaderStore(source)) as store:
                    import_subscriptions(store, [('https://example.org/feed', 'Old')])
                    sync = os.fsync
                    def retire(fd):
                        sync(fd)
                        if stat.S_ISREG(os.fstat(fd).st_mode):
                            if phase == 'permissions':
                                source.chmod(0o644)
                            elif phase == 'file':
                                source.rename(source.with_name('retired.sqlite3'))
                            else:
                                source.parent.rename(root / 'retired')
                    with patch('os.fsync', side_effect=retire), self.assertRaisesRegex(ValueError, 'unsafe-storage'):
                        export_subscriptions(store, output)
                    self.assertFalse(output.exists())
                    self.assertFalse(list(root.glob('.mallow-opml-*')))

    def test_valid_export_and_existing_destination(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            output = root / 'feeds.opml'
            with closing(ReaderStore(root / 'private' / 'reader.sqlite3')) as store:
                with self.assertRaisesRegex(ValueError, 'empty-opml'):
                    export_subscriptions(store, output)
                self.assertFalse(output.exists())
                rows = [('https://example.org/feed', '한글 & A')]
                import_subscriptions(store, rows)
                self.assertTrue(export_subscriptions(store, output))
                self.assertEqual(parse_opml(output.read_bytes()), rows)
                before = output.read_bytes()
                with self.assertRaises(FileExistsError):
                    export_subscriptions(store, output)
                self.assertEqual(output.read_bytes(), before)
                self.assertFalse(list(root.glob('.mallow-opml-*')))
