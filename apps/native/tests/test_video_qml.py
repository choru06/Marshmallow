"""Decode a generated silent fixture in the actual Qt Quick player."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('QT_QUICK_BACKEND', 'software')
import subprocess
import tempfile
import unittest
from pathlib import Path
from PySide6.QtCore import QObject, QUrl, Qt, QPoint
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtMultimedia import QMediaPlayer
from PySide6.QtTest import QTest
from apps.native.host import make_host, create_engine, dispose_native_host


class VideoQmlTests(unittest.TestCase):
    def test_local_decode_controls_and_queue(self):
        app = QGuiApplication.instance()
        if app is None:
            QQuickStyle.setStyle('Basic')
            app = QGuiApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'clip.avi'
            subprocess.run(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-f', 'lavfi',
                            '-i', 'color=c=red:s=64x48:r=12:d=4', '-an', '-c:v', 'mjpeg',
                            '-threads', '1', str(path)], check=True, timeout=20)
            host = make_host('video', reduced_motion=True)
            engine, url = create_engine('video', host)
            warnings = []
            engine.warnings.connect(lambda errors: warnings.extend(e.toString() for e in errors))
            engine.load(url)
            self.assertTrue(engine.rootObjects(), warnings)
            window = engine.rootObjects()[0]
            window.show()
            QTest.qWait(80)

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
                center = control.boundingRect().center()
                scroll = window.findChild(QObject, 'videoReviewScroll')
                flickable = scroll.property('contentItem')
                content = flickable.property('contentItem')
                parent = control.parentItem()
                while parent is not None and parent is not content:
                    parent = parent.parentItem()
                if parent is content:
                    point = control.mapToItem(content, center)
                    end = max(0, flickable.property('contentHeight') - flickable.height())
                    flickable.setProperty('contentY', max(0, min(end, point.y() - flickable.height() / 2)))
                    QTest.qWait(30)
                pos = control.mapToScene(center)
                QTest.mouseClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                                 QPoint(round(pos.x()), round(pos.y())))
                QTest.qWait(50)

            try:
                self.assertFalse(host.addVideoFiles([QUrl('https://example.invalid/video.mp4')])['ok'])
                self.assertTrue(host.addVideoFiles([QUrl.fromLocalFile(str(path))])['ok'])
                QTest.qWait(100)
                player = window.findChild(QObject, 'videoPlayer')
                sink = item('videoOutput').property('videoSink')
                frames = []
                sink.videoFrameChanged.connect(lambda frame: frames.append(frame.isValid()))
                click('videoPlay0')
                for _ in range(100):
                    if any(frames) and player.property('position') > 0:
                        break
                    QTest.qWait(40)
                self.assertTrue(any(frames), 'No decoded video frame')
                self.assertGreater(player.property('duration'), 0)
                self.assertTrue(player.property('hasVideo'))
                click('videoPlayPause')
                self.assertFalse(player.property('playing'))
                srt = Path(tmp) / 'clip.srt'
                srt.write_text('1\n00:00:00,000 --> 00:00:04,000\n한글 <b>평문</b>\n\n2\n00:00:02,000 --> 00:00:03,000\n겹치는 자막\n', encoding='utf-8')
                result = host.openSubtitles(QUrl.fromLocalFile(str(srt)))
                self.assertTrue(result['ok'], result)
                # Exercise the same rendered text binding with the validated host result.
                window.setProperty('subtitleName', result['value'])
                window.setProperty('subtitleRevision', window.property('subtitleRevision') + 1)
                QTest.qWait(50)
                self.assertEqual(item('videoExternalSubtitle').property('text'), '한글 <b>평문</b>')
                player.setProperty('position', 2200)
                QTest.qWait(100)
                self.assertEqual(item('videoExternalSubtitle').property('text'), '한글 <b>평문</b>\n겹치는 자막')
                click('videoReview')
                click('videoDelayLater')
                self.assertEqual(window.property('subtitleDelay'), 500)
                player.setProperty('position', 100)
                QTest.qWait(100)
                self.assertEqual(item('videoExternalSubtitle').property('text'), '')
                click('videoDelayReset')
                self.assertEqual(window.property('subtitleDelay'), 0)
                player.setProperty('position', 0)
                QTest.qWait(100)
                click('videoReviewForward')
                QTest.qWait(100)
                self.assertEqual(player.property('position'), 500)
                click('videoMarkA')
                self.assertEqual(window.property('loopStart'), player.property('position'))
                player.setProperty('position', 2500)
                QTest.qWait(100)
                click('videoMarkB')
                self.assertTrue(window.property('loopActive'))
                click('videoCloseReview')
                player.play()
                QTest.qWait(2600)
                self.assertTrue(window.property('loopActive'))
                self.assertLess(player.property('position'), 2500)
                player.pause()
                click('videoReview')
                click('videoClearLoop')
                self.assertFalse(window.property('loopActive'))
                click('videoCloseReview')
                click('videoSubtitleToggle')
                self.assertEqual(window.property('subtitleName'), '')
                self.assertEqual(host.subtitleAt(1000), '')
                vtt = Path(tmp) / 'clip.vtt'
                vtt.write_text('WEBVTT\n\n00:00.000 --> 00:02.000\n<v Ada>한글 &amp; &lt;b&gt;\n', encoding='utf-8')
                self.assertTrue(window.loadExternalSubtitle(QUrl.fromLocalFile(str(vtt)), window.property('generation')))
                player.setProperty('position', 500)
                QTest.qWait(100)
                self.assertEqual(item('videoExternalSubtitle').property('text'), 'Ada: 한글 & <b>')
                click('videoSubtitleToggle')
                self.assertEqual(host.subtitleAt(1000), '')
                click('videoSpeed')
                self.assertEqual(window.property('speedIndex'), 3)
                self.assertEqual(player.property('playbackRate'), 1.25)
                def markers():
                    value = window.property('markers')
                    return value.toVariant() if hasattr(value, 'toVariant') else value
                second = Path(tmp) / 'second.avi'
                second.write_bytes(path.read_bytes())
                self.assertTrue(host.addVideoFiles([QUrl.fromLocalFile(str(second))])['ok'])
                click('videoReview')
                marker = item('videoMarkerLabel')
                timecode = item('videoTimecodeField')
                marker.setProperty('text', '다음 검토 메모')
                timecode.setProperty('text', '00:00:01.000')
                player.setProperty('position', max(0, player.property('duration') - 500))
                player.play()
                for _ in range(150):
                    if player.property('mediaStatus') == QMediaPlayer.MediaStatus.EndOfMedia:
                        break
                    QTest.qWait(20)
                self.assertEqual(player.property('mediaStatus'), QMediaPlayer.MediaStatus.EndOfMedia)
                QTest.qWait(100)
                self.assertEqual(window.property('currentIndex'), 0)
                self.assertEqual(marker.property('text'), '다음 검토 메모')
                self.assertIn('검토 중인 영상', window.property('statusText'))
                timecode.forceActiveFocus()
                QTest.keyClick(window, Qt.Key.Key_Return)
                QTest.qWait(80)
                self.assertEqual(player.property('position'), 1000)
                marker.forceActiveFocus()
                QTest.keyClick(window, Qt.Key.Key_Return)
                QTest.qWait(50)
                self.assertEqual(len(markers()), 1)
                self.assertEqual(marker.property('text'), '')
                QGuiApplication.clipboard().setText('previous')
                click('videoCopyMarkers')
                self.assertEqual(QGuiApplication.clipboard().text(),
                    '영상: clip.avi\n검토 마커 1개\n00:00:01.000\t다음 검토 메모')
                self.assertFalse(host.copyVideoReviewText('x' * 65537))
                self.assertIn('복사', window.property('statusText'))
                player.setProperty('position', 1500)
                marker.setProperty('text', '두 번째 검토')
                window.addReviewMarker()
                self.assertEqual(len(markers()), 2)
                player.setProperty('position', 0)
                self.assertTrue(window.stepReviewMarker(1))
                self.assertEqual(player.property('position'), 1000)
                self.assertTrue(window.stepReviewMarker(1))
                self.assertEqual(player.property('position'), 1500)
                self.assertFalse(window.stepReviewMarker(1))
                self.assertTrue(window.stepReviewMarker(-1))
                self.assertEqual(player.property('position'), 1000)
                self.assertFalse(window.stepReviewMarker(-1))
                marker.setProperty('text', '이전 영상 초안')
                click('videoCloseReview')
                click('videoPlay1')
                QTest.qWait(100)
                self.assertEqual(window.property('currentIndex'), 1)
                click('videoReview')
                self.assertEqual(marker.property('text'), '')
                self.assertEqual(timecode.property('text'), '')
                self.assertEqual(markers(), [])
                self.assertFalse(item('videoCopyMarkers').isEnabled())
                click('videoCloseReview')
                player.pause()
                window.resize(320, 700)
                QTest.qWait(100)
                self.assertEqual(window.property('currentIndex'), 1)
                self.assertFalse(warnings, warnings)
                # An explicit re-selection of an updated current video retires
                # the old playback and all of its per-video review state.
                window.resize(1040, 720)
                marker.setProperty('text', '갱신 전 초안')
                timecode.setProperty('text', '00:00:01.000')
                # Metadata-only change is enough to invalidate the identity.
                info = second.stat()
                os.utime(second, ns=(info.st_atime_ns, info.st_mtime_ns + 1_000_000_000))
                self.assertFalse(host.videoSource(1)['ok'])
                window.addFiles([QUrl.fromLocalFile(str(second))])
                QTest.qWait(100)
                self.assertEqual(window.property('currentIndex'), -1)
                self.assertFalse(player.property('playing'))
                self.assertEqual(marker.property('text'), '')
                self.assertEqual(timecode.property('text'), '')
                self.assertEqual(markers(), [])
                self.assertEqual(len(host.videoQueue), 2)
                self.assertTrue(host.videoSource(1)['ok'])
                third = Path(tmp) / 'third.avi'
                third.write_bytes(path.read_bytes())
                self.assertTrue(host.addVideoFiles([QUrl.fromLocalFile(str(third))])['ok'])
                second.unlink()
                self.assertTrue(window.playIndex(0))
                self.assertFalse(window.playIndex(1))
                self.assertEqual(window.property('currentIndex'), 0)
                self.assertTrue(window.step(1, False))
                for _ in range(100):
                    if window.property('currentIndex') == 2:
                        break
                    QTest.qWait(20)
                self.assertEqual(window.property('currentIndex'), 2)
                self.assertIn('1개', window.property('statusText'))
                self.assertEqual(len(host.videoQueue), 3)
                self.assertTrue(window.step(-1, False))
                for _ in range(100):
                    if window.property('currentIndex') == 0:
                        break
                    QTest.qWait(20)
                self.assertEqual(window.property('currentIndex'), 0)
                self.assertEqual(len(host.videoQueue), 3)
                self.assertFalse(warnings, warnings)
            finally:
                window.close()
                dispose_native_host(host, engine)
                QTest.qWait(50)
