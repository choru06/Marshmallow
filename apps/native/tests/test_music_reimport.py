"""Repeated imports preserve track identity and skip identical row writes."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import wave

from apps.native import music_core as core


class MusicReimportTests(unittest.TestCase):
    def test_identical_and_changed_imports(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            library = core.MusicLibrary(root / 'private' / 'music.db')
            try:
                rows = []
                for i in range(32):
                    path = root / f'{i}.wav'
                    with wave.open(str(path), 'wb') as audio:
                        audio.setparams((1, 2, 8000, 0, 'NONE', 'not compressed'))
                        audio.writeframes(b'\0\0' * 8000)
                    rows.append(core.inspect_track(path))
                library.add(rows)
                tracks = library.rows()
                ids = [row['id'] for row in tracks]
                library.save_playlist('Mix', ids)
                old_playlist = library.playlists()
                before = library.db.total_changes
                library.add(rows)
                self.assertEqual(library.db.total_changes, before)
                self.assertEqual(library.rows(), tracks)
                for field, value in [('title', 'Updated'), ('artist', 'Artist'),
                                     ('album', 'Album'), ('duration', 1200), ('art', b'fixture')]:
                    rows[0][field] = value
                    before = library.db.total_changes
                    library.add(rows)
                    self.assertEqual(library.db.total_changes, before + 1)
                    self.assertEqual(library.db.execute(
                        f'SELECT {field} FROM tracks WHERE path=?',
                        (rows[0]['path'],)).fetchone()[0], value)
                path = Path(rows[0]['path'])
                path.write_bytes(b'updated')
                rows[0]['identity'] = core.fingerprint(path.stat())
                before = library.db.total_changes
                library.add(rows)
                self.assertEqual(library.db.total_changes, before + 1)
                self.assertEqual(set(ids), {row['id'] for row in library.rows()})
                self.assertEqual(library.playlists(), old_playlist)
                # Final source observation is mandatory even for a no-op.
                real = core._validate_observation
                calls = []
                def validate(row):
                    calls.append(row['path'])
                    real(row)
                    if len(calls) == len(rows) + 1:
                        raise ValueError('changed-file')
                snapshot = list(map(tuple, library.db.execute('SELECT * FROM tracks ORDER BY id')))
                rows[0]['title'] = 'Not committed'
                with patch.object(core, '_validate_observation', side_effect=validate):
                    with self.assertRaisesRegex(ValueError, 'changed-file'):
                        library.add(rows)
                self.assertEqual(list(map(tuple, library.db.execute('SELECT * FROM tracks ORDER BY id'))), snapshot)
                self.assertFalse(library.db.in_transaction)
            finally:
                library.close()
