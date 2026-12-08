"""Real filesystem races at the bookmark publication boundaries."""
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from apps.native.files_places import PlacesStore


class PublicationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / 'private' / 'favorites.json'
        self.store = PlacesStore(self.path)
        self.external = b'{"version":1,"paths":["/external"]}'

    def replace(self, path):
        replacement = path.with_name('replacement')
        replacement.write_bytes(self.external)
        replacement.chmod(0o600)
        replacement.replace(path)

    def test_staging_replacement_is_not_published_or_unlinked(self):
        for existing in (False, True):
            with self.subTest(existing=existing):
                if existing:
                    self.store.set('/one', True)
                sync = os.fsync
                replaced = []

                def intervene(fd):
                    sync(fd)
                    if stat.S_ISREG(os.fstat(fd).st_mode):
                        stage = next(self.path.parent.glob('.favorites-*'))
                        self.replace(stage)
                        replaced.append(stage)

                with patch.object(os, 'fsync', side_effect=intervene), self.assertRaises((ValueError, OSError)):
                    self.store.set('/two', True)
                self.assertEqual(replaced[0].read_bytes(), self.external)
                replaced[0].unlink()
                self.assertEqual(self.store.list(), ['/one'] if existing else [])

    def test_staging_rewrite_is_not_published(self):
        self.store.set('/one', True)
        sync = os.fsync

        def intervene(fd):
            sync(fd)
            if stat.S_ISREG(os.fstat(fd).st_mode):
                stage = next(self.path.parent.glob('.favorites-*'))
                stage.write_bytes(self.external)

        with patch.object(os, 'fsync', side_effect=intervene), self.assertRaises((ValueError, OSError)):
            self.store.set('/two', True)
        self.assertEqual(self.store.list(), ['/one'])
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_publication_change_during_directory_sync_never_reports_success(self):
        for existing in (False, True):
            for change in ('replace', 'rewrite', 'remove'):
                with self.subTest(existing=existing, change=change):
                    self.path.unlink(missing_ok=True)
                    if existing:
                        self.store.set('/one', True)
                    sync = os.fsync

                    def intervene(fd):
                        sync(fd)
                        if stat.S_ISDIR(os.fstat(fd).st_mode):
                            if change == 'replace':
                                self.replace(self.path)
                            elif change == 'rewrite':
                                self.path.write_bytes(self.external)
                            else:
                                self.path.unlink()

                    with patch.object(os, 'fsync', side_effect=intervene), self.assertRaises((ValueError, OSError)):
                        self.store.set('/two', True)
                    if change == 'remove':
                        self.assertFalse(self.path.exists())
                    else:
                        self.assertEqual(self.path.read_bytes(), self.external)
                    self.assertEqual(list(self.path.parent.glob('.favorites-*')), [])

    def test_normal_first_save_replace_and_noop(self):
        self.assertEqual(self.store.set('/one', True), ['/one'])
        self.assertEqual(self.store.set('/two', True), ['/one', '/two'])
        self.assertEqual(self.store.set('/two', True), ['/one', '/two'])
        self.assertEqual(self.store.set('/one', False), ['/two'])
        self.assertEqual(self.store.list(), ['/two'])
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])
