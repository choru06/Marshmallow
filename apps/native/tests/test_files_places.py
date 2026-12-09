import fcntl
import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from apps.native import files_places as places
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
        link = os.link

        def record_sync(fd):
            events.append('directory' if stat.S_ISDIR(os.fstat(fd).st_mode) else 'file')
            sync(fd)

        def record_replace(*args, **kwargs):
            events.append('replace')
            replace(*args, **kwargs)

        def record_link(*args, **kwargs):
            events.append('link')
            link(*args, **kwargs)

        with patch('apps.native.files_places.os.fsync', side_effect=record_sync), \
             patch('apps.native.files_places.os.replace', side_effect=record_replace), \
             patch('apps.native.files_places.os.link', side_effect=record_link):
            self.assertEqual(self.store.set('/one', True), ['/one'])
            self.assertEqual(events, ['file', 'link', 'directory'])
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

    def test_external_edit_before_publish_is_not_overwritten(self):
        external = b'{"version":1,"paths":["/external"]}'
        sync = os.fsync
        for change in ('rewrite', 'replace', 'remove'):
            with self.subTest(change=change):
                self.store.set('/one', True)

                def intervene(fd):
                    sync(fd)
                    if not stat.S_ISREG(os.fstat(fd).st_mode):
                        return
                    if change == 'rewrite':
                        self.path.write_bytes(external)
                    elif change == 'replace':
                        other = self.path.with_name('external.json')
                        other.write_bytes(external)
                        other.chmod(0o600)
                        other.replace(self.path)
                    else:
                        self.path.unlink()

                with patch('apps.native.files_places.os.fsync', side_effect=intervene):
                    with self.assertRaises((OSError, ValueError)):
                        self.store.set('/two', True)
                if change == 'remove':
                    self.assertFalse(self.path.exists())
                else:
                    self.assertEqual(self.path.read_bytes(), external)
                    self.assertEqual(self.store.list(), ['/external'])
                    self.path.unlink()
                self.assertEqual(list(self.path.parent.iterdir()), [])

    def test_first_save_staging_swap_at_link_preserves_verified_bytes(self):
        link, sync = os.link, os.fsync
        synced = []
        def swap(*args, **kwargs):
            stage = next(self.path.parent.glob('.favorites-*'))
            stage.rename(self.path.parent / 'retired')
            stage.write_bytes(b'foreign')
            return link(*args, **kwargs)
        def observe(fd):
            synced.append(stat.S_ISDIR(os.fstat(fd).st_mode))
            sync(fd)
        with patch.object(os, 'link', side_effect=swap), patch.object(os, 'fsync', side_effect=observe):
            with self.assertRaises(ValueError):
                self.store.set('/first', True)
        self.assertEqual(json.loads(self.path.read_bytes()), {'version': 1, 'paths': ['/first']})
        self.assertTrue(os.path.samefile(self.path, self.path.parent / 'retired'))
        self.assertEqual(next(self.path.parent.glob('.favorites-*')).read_bytes(), b'foreign')
        self.assertEqual(synced, [False, True])

    def test_first_save_cleanup_failure_attempts_directory_sync(self):
        unlink, sync = os.unlink, os.fsync
        synced = []
        def fail(name, **kwargs):
            if str(name).startswith('.favorites-'):
                raise OSError('fixture cleanup failure')
            return unlink(name, **kwargs)
        def observe(fd):
            synced.append(stat.S_ISDIR(os.fstat(fd).st_mode))
            sync(fd)
        with patch.object(os, 'unlink', side_effect=fail), patch.object(os, 'fsync', side_effect=observe):
            with self.assertRaises(ValueError):
                self.store.set('/first', True)
        self.assertEqual(json.loads(self.path.read_bytes()), {'version': 1, 'paths': ['/first']})
        self.assertEqual(synced, [False, True])

    def test_first_save_does_not_replace_concurrent_creation(self):
        external = b'{"version":1,"paths":["/external"]}'
        sync = os.fsync

        def intervene(fd):
            sync(fd)
            if stat.S_ISREG(os.fstat(fd).st_mode):
                self.path.write_bytes(external)
                self.path.chmod(0o600)

        with patch('apps.native.files_places.os.fsync', side_effect=intervene):
            with self.assertRaises((OSError, ValueError)):
                self.store.set('/first', True)
        self.assertEqual(self.path.read_bytes(), external)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])
        self.assertEqual(self.store.set('/first', True), ['/external', '/first'])

    def test_read_rejects_changed_file_before_parsing(self):
        from contextlib import contextmanager
        from unittest.mock import Mock
        self.store.set('/one', True)
        external = b'{"version":1,"paths":["/external"]}'
        fdopen = os.fdopen

        @contextmanager
        def changing(fd, mode, **kwargs):
            with fdopen(fd, mode, **kwargs) as source:
                def read(size):
                    data = source.read(size)
                    self.path.write_bytes(external)
                    return data
                wrapper = Mock(wraps=source)
                wrapper.read.side_effect = read
                yield wrapper

        with patch('apps.native.files_places.os.fdopen', side_effect=changing):
            with self.assertRaisesRegex(ValueError, 'favorites changed'):
                self.store.list()
        self.assertEqual(self.path.read_bytes(), external)
        self.assertEqual(self.store.list(), ['/external'])

    def test_xdg_config_absolute_only(self):
        with patch.dict(os.environ, {'XDG_CONFIG_HOME': '/tmp/mallow-config'}):
            self.assertEqual(places_path(), Path('/tmp/mallow-config/marshmallow/files/favorites.json'))
        with patch.dict(os.environ, {'XDG_CONFIG_HOME': 'relative'}):
            self.assertEqual(places_path(), Path.home() / '.config/marshmallow/files/favorites.json')


class PlacesPathTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.parent = self.root / 'private'
        self.path = self.parent / 'favorites.json'
        self.store = places.PlacesStore(self.path)

    def swap_parent(self):
        self.parent.rename(self.root / 'retired')
        self.parent.mkdir(mode=0o700)
        (self.parent / 'favorites.json').write_bytes(b'{"version":1,"paths":["/external"]}')
        self.path.chmod(0o600)

    def test_parent_replacement_before_publish(self):
        self.store.set('/one', True)
        sync = os.fsync
        def swap(fd):
            sync(fd)
            if stat.S_ISREG(os.fstat(fd).st_mode):
                self.swap_parent()
        with patch.object(os, 'fsync', side_effect=swap), self.assertRaises(ValueError):
            self.store.set('/two', True)
        self.assertEqual(self.store.list(), ['/external'])
        retired = self.root / 'retired' / 'favorites.json'
        self.assertEqual(places.PlacesStore(retired).list(), ['/one'])
        self.assertEqual(list(retired.parent.iterdir()), [retired])

    def test_parent_replacement_after_publish_reports_failure(self):
        self.store.set('/one', True)
        sync = os.fsync
        def swap(fd):
            sync(fd)
            if stat.S_ISDIR(os.fstat(fd).st_mode):
                self.swap_parent()
        with patch.object(os, 'fsync', side_effect=swap), self.assertRaises(ValueError):
            self.store.set('/two', True)
        self.assertEqual(self.store.list(), ['/external'])
        self.assertEqual(places.PlacesStore(self.root / 'retired' / 'favorites.json').list(), ['/one', '/two'])

    def test_read_and_noop_check_current_parent(self):
        self.store.set('/one', True)
        read = self.store._read
        def swap(fd):
            result = read(fd)
            self.swap_parent()
            return result
        for operation in (self.store.list, lambda: self.store.set('/one', True)):
            with self.subTest(operation=operation):
                try:
                    with patch.object(self.store, '_read', side_effect=swap), self.assertRaises(ValueError):
                        operation()
                finally:
                    self.path.unlink()
                    self.parent.rmdir()
                    (self.root / 'retired').rename(self.parent)

    def test_small_read_uses_size_hint(self):
        from contextlib import contextmanager
        from unittest.mock import Mock
        self.store.set('/one', True)
        expected = self.path.stat().st_size
        real = os.fdopen
        sizes = []
        @contextmanager
        def observe(fd, mode, **kwargs):
            with real(fd, mode, **kwargs) as source:
                wrapper = Mock(wraps=source)
                def read(size):
                    sizes.append(size)
                    return source.read(size)
                wrapper.read.side_effect = read
                yield wrapper
        with patch.object(os, 'fdopen', side_effect=observe):
            self.assertEqual(self.store.list(), ['/one'])
        self.assertEqual(sizes, [expected + 1])

    def test_unsafe_entries_are_never_opened_for_content(self):
        self.parent.mkdir(mode=0o700)
        real = os.open
        for kind in ('fifo', 'directory', 'symlink', 'hardlink', 'public'):
            with self.subTest(kind=kind):
                if kind == 'fifo':
                    os.mkfifo(self.path, 0o600)
                elif kind == 'directory':
                    self.path.mkdir(mode=0o700)
                elif kind == 'symlink':
                    self.path.symlink_to('/dev/null')
                elif kind == 'hardlink':
                    target = self.parent / 'target'
                    target.write_bytes(b'keep')
                    target.chmod(0o600)
                    os.link(target, self.path)
                else:
                    self.path.write_bytes(b'keep')
                    self.path.chmod(0o644)
                calls = []

                def observe(path, flags, *args, **kwargs):
                    calls.append((str(path), flags))
                    return real(path, flags, *args, **kwargs)

                try:
                    with patch.object(os, 'open', side_effect=observe), self.assertRaises((OSError, ValueError)):
                        self.store.list()
                    self.assertTrue(any(name == self.path.name and flags & os.O_PATH for name, flags in calls))
                    self.assertFalse(any(name.startswith('/proc/self/fd/') for name, _ in calls))
                finally:
                    self.path.rmdir() if kind == 'directory' else self.path.unlink()

    def test_replacement_after_pin_is_not_read(self):
        self.store.set('/one', True)
        real = os.open
        retired = self.parent / 'retired'

        def swap(path, flags, *args, **kwargs):
            fd = real(path, flags, *args, **kwargs)
            if path == self.path.name and flags & os.O_PATH:
                self.path.rename(retired)
                self.path.write_bytes(b'{"version":1,"paths":["/replacement"]}')
                self.path.chmod(0o600)
            return fd

        with patch.object(os, 'open', side_effect=swap), self.assertRaisesRegex(ValueError, 'favorites changed'):
            self.store.list()
        self.assertEqual(self.store.list(), ['/replacement'])
        self.assertEqual(json.loads(retired.read_bytes())['paths'], ['/one'])

    def test_fdopen_failure_releases_both_descriptors(self):
        self.store.set('/one', True)
        before = len(os.listdir('/proc/self/fd'))
        for _ in range(10):
            with patch.object(os, 'fdopen', side_effect=OSError('fixture')), self.assertRaises(OSError):
                self.store.list()
        self.assertEqual(len(os.listdir('/proc/self/fd')), before)
        self.assertEqual(self.store.list(), ['/one'])
