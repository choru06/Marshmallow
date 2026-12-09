import tempfile
import sqlite3
import unittest
import wave
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from PIL import Image
from mutagen.wave import WAVE
from mutagen.id3 import TIT2, TPE1, TALB, APIC
from apps.native.music_core import MusicLibrary, inspect_track, inspect_batch, inspect_folder, thumbnail, SCHEMA


class MusicTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.path = self.root / 'private/library.sqlite3'
        self.library = MusicLibrary(self.path)
        self.addCleanup(self.library.close)

    def audio(self, name='clip.wav', tagged=True):
        path = self.root / name
        with wave.open(str(path), 'wb') as audio:
            audio.setparams((1, 2, 8000, 0, 'NONE', 'not compressed'))
            audio.writeframes(b'\0\0' * 8000)
        if tagged:
            media = WAVE(path)
            media.add_tags()
            media.tags.add(TIT2(encoding=3, text=['작업 음악']))
            media.tags.add(TPE1(encoding=3, text=['Artist']))
            media.tags.add(TALB(encoding=3, text=['Album']))
            art = BytesIO()
            Image.new('RGB', (300, 200), 'red').save(art, 'PNG')
            media.tags.add(APIC(encoding=3, mime='image/png', type=3, desc='', data=art.getvalue()))
            media.save()
        return path

    def test_metadata_and_embedded_art(self):
        row = inspect_track(self.audio())
        self.assertEqual((row['title'], row['artist'], row['album'], row['duration']), ('작업 음악', 'Artist', 'Album', 1000))
        with Image.open(BytesIO(row['art'])) as art:
            self.assertEqual(art.size, (256, 171))
        self.assertEqual(inspect_track(self.audio('plain.wav', False))['title'], 'plain')

    def test_reopen_and_refresh_preserves_id(self):
        path = self.audio()
        self.library.add([inspect_track(path)])
        row = self.library.rows()[0]
        other = MusicLibrary(self.path)
        self.addCleanup(other.close)
        self.assertEqual(other.rows(), [row])
        other.add([inspect_track(path)])
        self.assertEqual(other.rows()[0]['id'], row['id'])
        self.assertEqual(other.source(row['id'])[0], str(path))
        other.remove(row['id'])
        self.assertEqual(self.library.rows(), [])
        self.assertTrue(path.exists())

    def test_replaced_file_and_symlink(self):
        path = self.audio()
        self.library.add([inspect_track(path)])
        track = self.library.rows()[0]['id']
        path.write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'changed-file'):
            self.library.source(track)
        link = self.root / 'link.wav'
        link.symlink_to(path)
        with self.assertRaises(ValueError):
            inspect_track(link)
        self.assertEqual(thumbnail(b'broken'), b'')

    def test_batch_partial_failure_and_atomic_limit(self):
        a, b = self.audio('a.wav'), self.audio('b.wav')
        rows, skipped = inspect_batch([a, b, self.root / 'missing.wav', a])
        self.assertEqual((len(rows), skipped), (2, 1))
        with patch('apps.native.music_core.MAX_TRACKS', 1):
            with self.assertRaisesRegex(ValueError, 'library-limit'):
                self.library.add(rows)
        self.assertEqual(self.library.rows(), [])


    def test_named_playlists_preserve_order_and_do_not_delete_audio(self):
        a, b = self.audio('a.wav'), self.audio('b.wav')
        self.library.add([inspect_track(a), inspect_track(b)])
        ids = [r['id'] for r in self.library.rows()][::-1]
        self.library.save_playlist('작업 Mix', ids)
        with self.assertRaisesRegex(ValueError, 'duplicate-playlist'):
            self.library.save_playlist('작업 mix', ids)
        other = MusicLibrary(self.path)
        self.addCleanup(other.close)
        row = other.playlists()[0]
        self.assertEqual(row['trackIds'], ids)
        self.library.remove(ids[0])
        self.assertEqual(other.playlists()[0]['trackIds'], ids[1:])
        current = other.playlists()[0]
        other.remove_playlist(current['id'], current['name'], current['trackIds'])
        self.assertEqual(self.library.playlists(), [])
        self.assertTrue(a.exists() and b.exists())

    def test_migrate_v1_and_missing_playlist_track(self):
        legacy = self.root / 'private/old.sqlite3'
        db = sqlite3.connect(legacy)
        db.execute(SCHEMA)
        db.execute('PRAGMA user_version=1')
        db.commit()
        db.close()
        legacy.chmod(0o600)
        store = MusicLibrary(legacy)
        self.addCleanup(store.close)
        self.assertEqual(store.playlists(), [])
        with self.assertRaisesRegex(ValueError, 'missing-track'):
            store.save_playlist('missing', ['a' * 32])


    def test_folder_import_and_playlist_update(self):
        a, b = self.audio('a.wav'), self.audio('b.wav')
        (self.root / 'link.wav').symlink_to(a)
        (self.root / 'sub').mkdir()
        rows, skipped = inspect_folder(self.root)
        self.assertEqual(len(rows), 2)
        self.assertEqual(skipped, 0)
        with patch('apps.native.music_core.MAX_FOLDER_TRACKS', 1):
            with self.assertRaisesRegex(ValueError, 'folder-limit'):
                inspect_folder(self.root)
        self.library.add(rows)
        ids = [r['id'] for r in self.library.rows()]
        self.library.save_playlist('처음', ids)
        row = self.library.playlists()[0]
        self.library.update_playlist(row['id'], row['name'], row['trackIds'], '변경', ids[::-1])
        new = self.library.playlists()[0]
        self.assertEqual((new['name'], new['trackIds']), ('변경', ids[::-1]))
        with self.assertRaisesRegex(ValueError, 'conflict'):
            self.library.update_playlist(row['id'], row['name'], row['trackIds'], '다른 이름')
        self.assertTrue(a.exists() and b.exists())

    def test_snapshot_keeps_tracks_and_playlists_in_one_read_observation(self):
        self.library.db.execute('PRAGMA journal_mode=WAL')
        self.library.add([inspect_track(self.audio('old.wav'))])
        old = self.library.rows()[0]['id']
        self.library.save_playlist('Old', [old])
        other = MusicLibrary(self.path)
        self.addCleanup(other.close)
        original = self.library.rows

        def interleaved():
            rows = original()
            other.add([inspect_track(self.audio('new.wav'))])
            ids = [r['id'] for r in other.rows()]
            previous = other.playlists()[0]
            other.update_playlist(previous['id'], previous['name'], previous['trackIds'], 'New', ids)
            return rows

        with patch.object(self.library, 'rows', side_effect=interleaved):
            tracks, playlists = self.library.snapshot()
        self.assertEqual([r['id'] for r in tracks], [old])
        self.assertEqual((playlists[0]['name'], playlists[0]['trackIds']), ('Old', [old]))
        self.assertFalse(self.library.db.in_transaction)
        tracks, playlists = self.library.snapshot()
        self.assertEqual(len(tracks), 2)
        self.assertEqual(playlists[0]['name'], 'New')
        self.assertEqual(playlists[0]['trackIds'], [r['id'] for r in tracks])

    def test_snapshot_releases_on_error_without_ending_outer_transaction(self):
        self.library.db.execute('INSERT INTO playlists VALUES (?,?,?)', ('bad', 'Invalid', 'not json'))
        with self.assertRaises(ValueError):
            self.library.snapshot()
        self.assertFalse(self.library.db.in_transaction)
        self.library.db.execute('BEGIN')
        try:
            with self.assertRaises(ValueError):
                self.library.snapshot()
            self.assertTrue(self.library.db.in_transaction)
        finally:
            self.library.db.execute('ROLLBACK')
        self.library.db.execute('DELETE FROM playlists')
        self.assertEqual(self.library.snapshot(), ([], []))

    def test_current_library_opens_during_reserved_writer_lock(self):
        self.library.add([inspect_track(self.audio())])
        with self.library.transaction():
            self.library.db.execute('DELETE FROM tracks')
            other = MusicLibrary(self.path)
            try:
                self.assertFalse(other.db.in_transaction)
                self.assertEqual(len(other.rows()), 1)
            finally:
                other.close()
        self.assertEqual(self.library.rows(), [])

    def test_foreign_schema_is_never_hidden_by_like_wildcard(self):
        from apps.native.music_core import PLAYLIST_SCHEMA

        for version in (0, 1, 2):
            with self.subTest(version=version):
                path = self.path.parent / f'foreign-{version}.sqlite3'
                db = sqlite3.connect(path)
                try:
                    if version:
                        db.execute(SCHEMA)
                    if version == 2:
                        db.execute(PLAYLIST_SCHEMA)
                    db.execute(f'PRAGMA user_version={version}')
                    db.execute('CREATE TABLE sqliteXforeign(value TEXT)')
                    db.execute("INSERT INTO sqliteXforeign VALUES ('keep')")
                    db.commit()
                finally:
                    db.close()
                path.chmod(0o600)
                with self.assertRaisesRegex(ValueError, 'unsupported-schema'):
                    MusicLibrary(path)
                db = sqlite3.connect(path)
                try:
                    self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0], version)
                    self.assertEqual(db.execute('SELECT value FROM sqliteXforeign').fetchone()[0], 'keep')
                finally:
                    db.close()

    def test_concurrent_creation_and_migration_preserve_tracks(self):
        from concurrent.futures import ThreadPoolExecutor

        for version in (0, 1):
            with self.subTest(version=version):
                path = self.path.parent / f'new-{version}.sqlite3'
                if version:
                    db = sqlite3.connect(path)
                    try:
                        db.execute(SCHEMA)
                        db.execute('PRAGMA user_version=1')
                        db.execute("INSERT INTO tracks VALUES ('id','path','fingerprint','title','artist','album',1,X'')")
                        db.commit()
                    finally:
                        db.close()
                    path.chmod(0o600)

                def open_library():
                    store = MusicLibrary(path)
                    try:
                        return len(store.rows()), store.playlists()
                    finally:
                        store.close()

                with ThreadPoolExecutor(max_workers=2) as pool:
                    futures = [pool.submit(open_library) for _ in range(2)]
                    self.assertEqual([f.result() for f in futures], [(version, []), (version, [])])


    def test_playlist_snapshot_validates_shared_ids_and_does_not_mask_invalid_rows(self):
        import json
        from apps.native import music_core as core
        ids = [f'{i:032x}' for i in range(12)]
        self.library.db.executemany(
            'INSERT INTO tracks VALUES (?,?,?,?,?,?,?,?)',
            [(i, '/tmp/' + i + '.wav', 'identity', '', '', '', 0, b'') for i in ids])
        stale = 'f' * 32
        self.library.db.executemany('INSERT INTO playlists VALUES (?,?,?)',
            [(f'{i:032x}', f'목록 {i}', json.dumps(ids + [stale])) for i in range(8)])
        original = core.re.compile(r'[0-9a-f]{32}')
        with patch.object(core.re, 'compile') as compile_pattern:
            from unittest.mock import Mock
            matcher = Mock(wraps=original.fullmatch)
            compile_pattern.return_value.fullmatch = matcher
            rows = self.library.playlists()
        self.assertEqual(len(rows), 8)
        self.assertTrue(all(r['trackIds'] == ids for r in rows))
        self.assertEqual(matcher.call_count, 13)
        # No persistent cache: a deleted track disappears from the next view.
        self.library.remove(ids[0])
        self.assertTrue(all(r['trackIds'] == ids[1:] for r in self.library.playlists()))
        for invalid in ([ids[0], ids[0]], [ids[0], 'F'*32], [ids[0], []], [ids[0], None]):
            self.library.db.execute('UPDATE playlists SET trackIds=? WHERE id=?',
                                    (json.dumps(invalid), rows[-1]['id']))
            with self.assertRaisesRegex(ValueError, 'invalid-playlist'):
                self.library.playlists()

    def test_playlist_mutations_reuse_one_transaction_track_snapshot(self):
        self.library.add([inspect_track(self.audio())])
        track = self.library.rows()[0]['id']
        trace = []
        self.library.db.set_trace_callback(trace.append)
        try:
            self.library.save_playlist('작업', [track])
            self.assertEqual(sum('END AS id FROM tracks LIMIT' in q for q in trace), 1)
            row = self.library.playlists()[0]
            trace.clear()
            self.library.update_playlist(row['id'], row['name'], row['trackIds'], '수정', [track])
            self.assertEqual(sum('END AS id FROM tracks LIMIT' in q for q in trace), 1)
            with self.assertRaisesRegex(ValueError, 'conflict'):
                self.library.update_playlist(row['id'], row['name'], row['trackIds'], 'stale')
            with self.assertRaisesRegex(ValueError, 'missing-track'):
                self.library.save_playlist('missing', ['f'*32])
            self.assertEqual(self.library.playlists()[0]['name'], '수정')
        finally:
            self.library.db.set_trace_callback(None)


    def test_folder_suffix_basename_semantics_and_limits(self):
        from apps.native import music_core as core
        names = ['a.WAV', '.wav', '..wav', '.hidden.wav', 'a.wav.',
                 'a..wav', 'a\\b.WAV', '한글.wav', 'a.txt']
        for name in names:
            self.audio(name, tagged=False)
        (self.root / 'dir.wav').mkdir()
        (self.root / 'link.wav').symlink_to(self.root / 'a.WAV')
        rows, skipped = inspect_folder(self.root)
        expected = sorted(['a.WAV', '..wav', '.hidden.wav', 'a..wav',
                           'a\\b.WAV', '한글.wav'], key=lambda name: (name.casefold(), name))
        self.assertEqual([Path(row['path']).name for row in rows], expected)
        self.assertEqual(skipped, 0)
        with patch.object(core, 'MAX_FOLDER_TRACKS', len(expected) - 1):
            with self.assertRaisesRegex(ValueError, 'folder-limit'):
                inspect_folder(self.root)
        with patch.object(core, 'MAX_FOLDER_ENTRIES', 2):
            with self.assertRaisesRegex(ValueError, 'folder-limit'):
                inspect_folder(self.root)

    def test_snapshot_reuses_track_ids_and_rejects_over_limit(self):
        from apps.native import music_core as core
        self.library.add([inspect_track(self.audio())])
        track = self.library.rows()[0]['id']
        self.library.save_playlist('Mix', [track])
        trace = []
        self.library.db.set_trace_callback(trace.append)
        try:
            tracks, playlists = self.library.snapshot()
            self.assertEqual(playlists[0]['trackIds'], [tracks[0]['id']])
            self.assertFalse(any('END AS id FROM tracks LIMIT' in q for q in trace))
        finally:
            self.library.db.set_trace_callback(None)
        with patch.object(core, 'MAX_TRACKS', 0):
            with self.assertRaisesRegex(ValueError, 'library-limit'):
                self.library.playlists()

    def test_playlist_corruption_is_bounded_before_python_and_does_not_escape_snapshot(self):
        import json
        from apps.native import music_core as core
        ids = [f'{i:032x}' for i in range(core.MAX_TRACKS)]
        self.library.db.executemany('INSERT INTO tracks VALUES (?,?,?,?,?,?,?,?)',
            [(i, '/tmp/' + i + '.wav', 'identity', '', '', '', 0, b'') for i in ids])
        name = '한글😀' * 20
        playlist = 'a' * 32
        payload = json.dumps(ids)
        self.library.db.execute('INSERT INTO playlists VALUES (?,?,?)', (playlist, name, payload))
        self.assertEqual(self.library.snapshot()[1][0]['trackIds'], ids)
        observed = []
        def factory(cursor, row):
            if cursor.description and cursor.description[-1][0] == 'trackIds':
                observed.extend(len(v) for v in row if isinstance(v, (str, bytes)))
            return sqlite3.Row(cursor, row)
        self.library.db.row_factory = factory
        for value in ('[' * 15000 + ']' * 15000, 'x' * 2_000_000, b'[]', '[null]'):
            with self.subTest(size=len(value), kind=type(value)):
                self.library.db.execute('UPDATE playlists SET trackIds=?', (value,))
                observed.clear()
                with self.assertRaisesRegex(ValueError, 'invalid-playlist'):
                    self.library.snapshot()
                self.assertFalse(self.library.db.in_transaction)
                self.assertLessEqual(max(observed, default=0), core.MAX_TRACKS * 36 + 2)
                self.assertEqual(self.library.db.execute('SELECT trackIds FROM playlists').fetchone()[0], value)
        self.library.db.execute('UPDATE playlists SET trackIds=?', (payload,))
        self.assertEqual(self.library.snapshot()[1][0]['trackIds'], ids)
