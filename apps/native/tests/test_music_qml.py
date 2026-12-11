"""Real Qt Quick music library import and queue interactions."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('QT_QUICK_BACKEND', 'software')
import tempfile
import sqlite3
import unittest
from unittest.mock import patch
import wave
from pathlib import Path
from PySide6.QtCore import QEventLoop, QObject, QPoint, QTimer, Qt, QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtTest import QTest
from apps.native.host import make_host, create_engine, dispose_native_host


class MusicQmlTests(unittest.TestCase):
    def test_import_queue_and_playlist(self):
        app = QGuiApplication.instance()
        if app is None:
            QQuickStyle.setStyle('Basic')
            app = QGuiApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = [root / 'first.wav', root / 'second.wav']
            for path in paths:
                with wave.open(str(path), 'wb') as audio:
                    audio.setparams((1, 2, 8000, 0, 'NONE', 'not compressed'))
                    audio.writeframes(b'\0\0' * 8000 * 4)
            host = make_host('music', music_path=root / 'private/library.sqlite3', reduced_motion=True)
            engine, url = create_engine('music', host)
            warnings = []
            engine.warnings.connect(lambda errors: warnings.extend(e.toString() for e in errors))
            engine.load(url)
            self.assertTrue(engine.rootObjects(), warnings)
            window = engine.rootObjects()[0]
            window.resize(1000, 740)
            window.show()

            def item(name):
                pending = [window.contentItem()]
                while pending:
                    candidate = pending.pop()
                    if candidate.objectName() == name:
                        return candidate
                    pending.extend(candidate.childItems())
                self.fail('missing visual item ' + name)

            def click(name):
                control = item(name)
                point = control.mapToScene(control.boundingRect().center())
                QTest.mouseClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                                 QPoint(round(point.x()), round(point.y())))
                QTest.qWait(80)

            try:
                self.assertFalse(host.importMusic([QUrl('https://example.invalid/audio.mp3')]))
                self.assertTrue(host.importMusic([QUrl.fromLocalFile(str(p)) for p in paths]))
                # A nested Qt loop releases the GIL for the metadata worker.
                if host.musicBusy:
                    loop = QEventLoop()

                    def on_idle():
                        if not host.musicBusy:
                            loop.quit()

                    host.musicStateChanged.connect(on_idle)
                    QTimer.singleShot(5000, loop.quit)
                    loop.exec()
                    host.musicStateChanged.disconnect(on_idle)
                self.assertFalse(host.musicBusy, host.musicStatus)
                QTest.qWait(100)
                self.assertEqual(item('musicTrackList').property('count'), 2)
                search = item('musicSearch')
                search.setProperty('text', 'no-such-track-71ac')
                QTest.qWait(50)
                self.assertEqual(item('musicTrackList').property('count'), 0)
                self.assertEqual(item('musicSearchCount').property('text'), '일치하는 곡이 없습니다')
                click('musicPlayPause')
                self.assertTrue(search.hasActiveFocus())
                self.assertEqual(window.property('currentId'), '')
                click('musicClearFilters')
                self.assertEqual(search.property('text'), '')
                self.assertTrue(search.hasActiveFocus())
                self.assertEqual(item('musicTrackList').property('count'), 2)
                search.setProperty('text', 'FIRST')
                QTest.qWait(50)
                self.assertEqual(item('musicTrackList').property('count'), 1)
                search.setProperty('text', '"first"')
                search.forceActiveFocus()
                QTest.keyClick(window, Qt.Key.Key_Return)
                self.assertEqual(window.findChild(QObject, 'musicPlayer').property('source').toLocalFile(), str(paths[0]))
                self.assertTrue(search.hasActiveFocus())
                self.assertEqual(item('musicTrackList').property('count'), 1)
                click('musicClearFilters')
                self.assertEqual(item('musicTrackList').property('count'), 2)
                click('musicTrack0')
                player = window.findChild(QObject, 'musicPlayer')
                self.assertEqual(player.property('source').toLocalFile(), str(paths[0]))
                for _ in range(100):
                    if player.property('hasAudio') and player.property('duration') > 0:
                        break
                    QTest.qWait(20)
                self.assertTrue(player.property('hasAudio'))
                self.assertGreater(player.property('duration'), 0)
                click('musicQueueToggle')
                self.assertEqual(item('musicTrackList').property('count'), 2)
                click('musicRepeat')
                self.assertEqual(window.property('repeatMode'), 'all')
                click('musicRepeat')
                self.assertEqual(window.property('repeatMode'), 'one')
                click('musicRepeat')
                self.assertEqual(window.property('repeatMode'), 'off')
                click('musicOpenPlaylists')
                item('musicPlaylistName').setProperty('text', '작업 음악')
                # Simulate a real committed playlist write whose observation fails.
                with patch.object(host._store, 'snapshot', side_effect=sqlite3.OperationalError('fixture readback failure')):
                    click('musicSavePlaylist')
                self.assertTrue(host.musicRefreshRequired)
                self.assertEqual(host.musicPlaylists, [])
                self.assertEqual([row['name'] for row in host._store.playlists()], ['작업 음악'])
                self.assertTrue(item('musicPlaylistRefresh').isVisible())
                self.assertIn('다시 읽지 못했습니다', item('musicPlaylistStatus').property('text'))
                self.assertEqual(item('musicPlaylistName').property('text'), '')
                item('musicPlaylistName').setProperty('text', 'retry would duplicate')
                self.assertFalse(item('musicSavePlaylist').isEnabled())
                click('musicPlaylistRefresh')
                self.assertFalse(host.musicRefreshRequired)
                self.assertFalse(item('musicPlaylistRefresh').isVisible())
                self.assertEqual(host.musicPlaylists[0]['name'], '작업 음악')
                original = host.musicPlaylists[0]
                click('musicClosePlaylist')
                with patch.object(host._store, 'snapshot', side_effect=sqlite3.OperationalError('fixture readback failure')):
                    self.assertFalse(host.refreshMusic())
                window.setProperty('playbackMessage', 'fixture playback status')
                QTest.qWait(50)
                self.assertIn('다시 읽지 못했습니다', item('musicLibraryStatus').property('text'))
                self.assertTrue(item('musicRefresh').isVisible())
                click('musicRefresh')
                self.assertFalse(host.musicRefreshRequired)
                self.assertFalse(item('musicRefresh').isVisible())
                window.setProperty('playbackMessage', '')
                click('musicOpenPlaylists')
                selector = item('musicPlaylistSelector')
                self.assertEqual(selector.property('currentValue'), original['id'])
                self.assertTrue(host.saveMusicPlaylist('AAA', original['trackIds'])['ok'])
                QTest.qWait(50)
                self.assertEqual(selector.property('currentValue'), original['id'])
                other = next(row for row in host.musicPlaylists if row['id'] != original['id'])
                self.assertTrue(host.removeMusicPlaylist(other['id'], other['name'], other['trackIds'])['ok'])
                QTest.qWait(50)
                self.assertEqual(selector.property('currentValue'), original['id'])
                click('musicClosePlaylist')
                click('musicOpenPlaylists')
                click('musicRemovePlaylist')
                old = host.musicPlaylists[0]
                self.assertTrue(host.updateMusicPlaylist(old['id'], old['name'], old['trackIds'],
                                                         '변경된 목록', [], False)['ok'])
                click('musicRemovePlaylist')
                self.assertEqual(host.musicPlaylists[0]['name'], '변경된 목록')
                click('musicRemovePlaylist')
                click('musicRemovePlaylist')
                self.assertEqual(host.musicPlaylists, [])
                self.assertTrue(all(path.exists() for path in paths))
                click('musicClosePlaylist')
                window.resize(320, 700)
                QTest.qWait(100)
                self.assertEqual(item('musicTrackList').property('count'), 2)
                # The current file may disappear from disk without disappearing
                # from the library. Next must visit the following available file.
                third = root / 'third.wav'
                third.write_bytes(paths[0].read_bytes())
                self.assertTrue(host.importMusic([QUrl.fromLocalFile(str(third))]))
                if host.musicBusy:
                    loop = QEventLoop()
                    def on_import_idle():
                        if not host.musicBusy:
                            loop.quit()
                    host.musicStateChanged.connect(on_import_idle)
                    QTimer.singleShot(5000, loop.quit)
                    loop.exec()
                    host.musicStateChanged.disconnect(on_import_idle)
                self.assertFalse(host.musicBusy, host.musicStatus)
                QTest.qWait(100)
                ids = [row['id'] for row in host.musicRows]
                self.assertEqual(len(ids), 3)
                self.assertTrue(window.startTrack(ids[0], True))
                paths[1].unlink()
                window.step(1, False)
                QTest.qWait(100)
                self.assertEqual(window.property('currentId'), ids[2])
                self.assertIn('1곡', window.property('playbackMessage'))
                queue = window.property('queue')
                self.assertEqual(queue.toVariant() if hasattr(queue, 'toVariant') else queue, ids)
                self.assertFalse(window.startTrack(ids[1], False))
                self.assertEqual(window.property('currentId'), ids[2])
                self.assertFalse(warnings, warnings)
            finally:
                window.close()
                dispose_native_host(host, engine)
                QTest.qWait(50)
