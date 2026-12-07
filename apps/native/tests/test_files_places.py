import fcntl
import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from apps.native.files_places import MAX_FAVORITES, PlacesStore, places_path


class PlacesTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / 'private' / 'favorites.json'
        self.store = PlacesStore(self.path)

    def test_persistence_exact_paths_and_two_windows(self):
        second = PlacesStore(self.path)
        self.assertEqual(self.store.list(), [])
        self.assertEqual(self.store.set('/작업/ a ', True), ['/작업/ a '])
        self.assertEqual(second.set('/missing', True), ['/작업/ a ', '/missing'])
        self.assertEqual(self.store.set('/작업/ a ', True), ['/작업/ a ', '/missing'])
        self.assertEqual(second.set('/작업/ a ', False), ['/missing'])
        self.assertEqual(PlacesStore(self.path).list(), ['/missing'])
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)

    def test_invalid_paths_and_limit(self):
        for path in ('relative', '/a/../b', '/a/', '//a', '/a\0b', '/\ud800', '/' + 'a' * 4096):
            with self.assertRaises(ValueError):
                self.store.set(path, True)
        for i in range(MAX_FAVORITES):
            self.store.set('/' + str(i), True)
        with self.assertRaises(ValueError):
            self.store.set('/extra', True)
        self.assertEqual(len(self.store.list()), MAX_FAVORITES)

    def test_corrupt_or_unknown_format_not_overwritten(self):
        self.store.set('/one', True)
        for data in (b'not json', b'{"version":2,"paths":[]}', b'{"version":1,"paths":["/a","/a"]}'):
            self.path.write_bytes(data)
            with self.assertRaises(ValueError):
                self.store.set('/two', True)
            self.assertEqual(self.path.read_bytes(), data)

    def test_duplicate_json_keys_never_discard_favorites(self):
        self.store.set('/one', True)
        for data in (b'{"version":1,"paths":["/one"],"paths":[]}',
                     b'{"version":2,"version":1,"paths":["/one"]}',
                     b'{"version":1,"version":1,"paths":["/one"]}'):
            with self.subTest(data=data):
                self.path.write_bytes(data)
                with self.assertRaisesRegex(ValueError, 'duplicate favorites key'):
                    self.store.list()
                with self.assertRaisesRegex(ValueError, 'duplicate favorites key'):
                    self.store.set('/two', True)
                self.assertEqual(self.path.read_bytes(), data)

    def test_changed_favorites_sync_file_then_directory_but_noop_does_not(self):
        events = []
        sync = os.fsync
        replace = os.replace

        def record_sync(fd):
            events.append('directory' if stat.S_ISDIR(os.fstat(fd).st_mode) else 'file')
            sync(fd)

        def record_replace(*args, **kwargs):
            events.append('replace')
            replace(*args, **kwargs)

        with patch('apps.native.files_places.os.fsync', side_effect=record_sync), \
             patch('apps.native.files_places.os.replace', side_effect=record_replace):
            self.assertEqual(self.store.set('/one', True), ['/one'])
            self.assertEqual(events, ['file', 'replace', 'directory'])
            events.clear()
            self.assertEqual(self.store.set('/one', True), ['/one'])
            self.assertEqual(events, [])
            self.assertEqual(self.store.set('/one', False), [])
            self.assertEqual(events, ['file', 'replace', 'directory'])
        self.assertEqual(self.store.list(), [])

    def test_unsafe_file_and_link_not_followed(self):
        self.store.set('/one', True)
        self.path.chmod(0o644)
        with self.assertRaises(ValueError):
            self.store.list()
        self.path.unlink()
        target = self.path.parent / 'target'
        target.write_text('unchanged')
        self.path.symlink_to(target)
        with self.assertRaises(OSError):
            self.store.set('/two', True)
        self.assertEqual(target.read_text(), 'unchanged')

    def test_atomic_failure_and_lock_contention(self):
        self.store.set('/one', True)
        with patch('apps.native.files_places.os.replace', side_effect=OSError('failed')):
            with self.assertRaises(OSError):
                self.store.set('/two', True)
        self.assertEqual(self.store.list(), ['/one'])
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])
        fd = os.open(self.path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.assertRaises(BlockingIOError):
                self.store.set('/two', True)
        finally:
            os.close(fd)
        self.assertEqual(self.store.list(), ['/one'])

    def test_xdg_config_absolute_only(self):
        with patch.dict(os.environ, {'XDG_CONFIG_HOME': '/tmp/mallow-config'}):
            self.assertEqual(places_path(), Path('/tmp/mallow-config/marshmallow/files/favorites.json'))
        with patch.dict(os.environ, {'XDG_CONFIG_HOME': 'relative'}):
            self.assertEqual(places_path(), Path.home() / '.config/marshmallow/files/favorites.json')
