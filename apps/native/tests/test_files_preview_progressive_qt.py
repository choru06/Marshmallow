"""Exercise the decoder and progressive image surface with real offscreen Qt."""
import base64
import os
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch
import zlib

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('QT_QUICK_BACKEND', 'software')

try:
    from PySide6.QtCore import QByteArray, QBuffer, QIODevice, QObject, Property, Signal, Slot, Qt, QUrl, qInstallMessageHandler
    from PySide6.QtGui import QGuiApplication, QImage
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtQuickControls2 import QQuickStyle
    from PySide6.QtTest import QTest
except ImportError:
    QGuiApplication = None

from apps.native.files_preview import file_identity


def png(width, height):
    def chunk(kind, payload):
        return (struct.pack('>I', len(payload)) + kind + payload
                + struct.pack('>I', zlib.crc32(kind + payload)))
    encoder = zlib.compressobj(1)
    compressed = bytearray()
    for y in range(height):
        compressed.extend(encoder.compress(b'\0' + bytes((y % 256,)) * width))
    compressed.extend(encoder.flush())
    return (b'\x89PNG\r\n\x1a\n'
            + chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 0, 0, 0, 0))
            + chunk(b'IDAT', compressed) + chunk(b'IEND', b''))


@unittest.skipIf(QGuiApplication is None, 'PySide6 runtime required')
class ProgressiveDecoderTests(unittest.TestCase):
    def setUp(self):
        from apps.native.files_image_preview import load_preview
        self.decode = load_preview
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'texture.png'
        self.path.write_bytes(png(4100, 4100))
        self.expected = file_identity(self.path.stat())

    def test_progressive_png_bypasses_full_qt_decode_and_reports_sampling(self):
        published = []
        with patch('apps.native.files_image_preview.QImageReader', side_effect=AssertionError('full decode')):
            result = self.decode(str(self.path), self.expected, publish=published.append)
        self.assertEqual(len(published), 1)
        self.assertEqual(published[0]['imageInfo']['sampling'], 'nearest')
        self.assertEqual(result['imageInfo']['sampling'], 'box')
        self.assertEqual((result['width'], result['height']), (4100, 4100))
        self.assertEqual(result['imageInfo']['fileBytes'], self.path.stat().st_size)
        self.assertNotIn('fastSource', result)
        for frame in (published[0], result):
            decoded = QImage.fromData(base64.b64decode(frame['source'].split(',', 1)[1]))
            self.assertEqual((decoded.width(), decoded.height()), (1024, 1024))

    def test_large_thumbnail_keeps_128_edge_without_publishing_full_preview(self):
        from apps.native.files_image_preview import load_thumbnail
        with patch('apps.native.files_image_preview.QImageReader', side_effect=AssertionError('full decode')):
            result = load_thumbnail(str(self.path), self.expected)
        decoded = QImage.fromData(base64.b64decode(result['source'].split(',', 1)[1]))
        self.assertEqual((decoded.width(), decoded.height()), (128, 128))
        self.assertNotIn('imageInfo', result)

    def test_cancel_after_fast_prevents_refinement_and_keeps_input_unchanged(self):
        original = self.path.read_bytes()
        published = []
        with self.assertRaisesRegex(ValueError, 'preview cancelled'):
            self.decode(str(self.path), self.expected, publish=published.append,
                        cancelled=lambda: bool(published))
        self.assertEqual(len(published), 1)
        self.assertEqual(self.path.read_bytes(), original)

    def test_four_k_png_is_allowed_by_full_decode_policy(self):
        self.path.write_bytes(png(4096, 4096))
        result = self.decode(str(self.path), file_identity(self.path.stat()))
        self.assertEqual((result['imageInfo']['previewWidth'], result['imageInfo']['previewHeight']), (1024, 1024))


@unittest.skipIf(QGuiApplication is None, 'PySide6 runtime required')
class ProgressiveSurfaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if QGuiApplication.instance() is None:
            QQuickStyle.setStyle('Basic')
        cls.app = QGuiApplication.instance() or QGuiApplication([])

    def setUp(self):
        from apps.native.host import AppHost

        class PreviewHost(AppHost):
            previewChanged = Signal()

            def __init__(self):
                super().__init__(reduced_motion=True)
                self.value = {}
                self.requests = []

            @Property('QVariantMap', notify=previewChanged)
            def preview(self):
                return self.value

            @Property(bool, notify=previewChanged)
            def previewBusy(self):
                return bool(self.value.get('refining'))

            @Slot(str, result=bool)
            def requestPreviewQuality(self, mode):
                self.requests.append(mode)
                self.value = dict(self.value, qualityMode=mode, channelSource='', channelMode='rgba')
                self.previewChanged.emit()
                return True

            @Slot(str, result=bool)
            def requestPreviewChannel(self, mode):
                return False

            @Slot()
            def stopPreviewWork(self):
                pass

            @Slot()
            def cancelPreview(self):
                pass

        self.host = PreviewHost()
        fast = self.source('#ff0000')
        self.host.value = {'kind': 'image', 'name': 'texture.png', 'source': fast,
                           'width': 8192, 'height': 8192, 'refining': True,
                           'imageInfo': {'format': 'PNG', 'fileBytes': 1000, 'aspectRatio': '1:1',
                                         'previewWidth': 16, 'previewHeight': 16,
                                         'previewHasAlpha': False, 'powerOfTwo': True, 'sampling': 'nearest'}}
        directory = Path(__file__).resolve().parents[1] / 'qml'
        self.engine = QQmlApplicationEngine()
        self.window = None
        self.addCleanup(self.close)
        self.engine.addImportPath(str(directory))
        self.engine.setInitialProperties({'host': self.host})
        self.warnings = []
        self.engine.warnings.connect(lambda errors: self.warnings.extend(e.toString() for e in errors))
        self.engine.loadData(b'''import QtQuick
import QtQuick.Controls
ApplicationWindow {
    id: root
    required property var host
    width: 840; height: 800; visible: true
    FilesPreviewDialog {
        id: dialog
        parent: Overlay.overlay
        host: root.host
        theme: root.host.theme
        Component.onCompleted: open()
    }
}''', QUrl.fromLocalFile(str(directory / 'preview-test.qml')))
        self.assertTrue(self.engine.rootObjects(), self.warnings)
        self.window = self.engine.rootObjects()[0]
        self.dialog = self.window.findChild(QObject, 'filesPreviewDialog')
        self.assertIsNotNone(self.dialog)
        self.wait(lambda: self.item('filesPreviewImage').property('previewReady'))

    def close(self):
        from apps.native.host import dispose_native_host
        if self.window is not None:
            self.window.close()
        dispose_native_host(self.host, self.engine)

    def source(self, color):
        image = QImage(16, 16, QImage.Format.Format_RGBA8888)
        image.fill(color)
        encoded = QByteArray()
        output = QBuffer(encoded)
        output.open(QIODevice.OpenModeFlag.WriteOnly)
        self.assertTrue(image.save(output, 'PNG'))
        return 'data:image/png;base64,' + bytes(encoded.toBase64()).decode('ascii')

    def item(self, name):
        result = self.dialog.findChild(QObject, name)
        self.assertIsNotNone(result, name)
        return result

    def wait(self, condition):
        for _ in range(150):
            if condition():
                return
            QTest.qWait(10)
        self.assertTrue(condition(), self.warnings)

    def update(self, **changes):
        self.host.value = dict(self.host.value, **changes)
        self.host.previewChanged.emit()
        QTest.qWait(40)

    def test_refined_swap_and_quality_choice_preserve_zoom_and_pan(self):
        viewport = self.item('filesPreviewViewport')
        viewport.forceActiveFocus()
        QTest.keyClick(self.window, Qt.Key.Key_Plus)
        QTest.keyClick(self.window, Qt.Key.Key_Plus)
        QTest.keyClick(self.window, Qt.Key.Key_Right)
        before = (viewport.property('zoom'), viewport.property('contentX'), viewport.property('contentY'))
        self.update(refining=False, refinedSource=self.source('#0000ff'),
                    imageInfo=dict(self.host.value['imageInfo'], sampling='box'))
        refined = self.item('filesPreviewRefinedImage')
        self.wait(refined.isVisible)
        self.assertFalse(self.item('filesPreviewImage').isVisible())
        self.assertEqual((viewport.property('zoom'), viewport.property('contentX'), viewport.property('contentY')), before)
        button = self.item('filesPreviewQualityMode')
        self.assertTrue(button.property('enabled'))
        button.forceActiveFocus()
        QTest.keyClick(self.window, Qt.Key.Key_Space)
        self.wait(lambda: self.host.requests == ['fast'])
        self.assertTrue(self.item('filesPreviewImage').isVisible())
        self.assertFalse(refined.isVisible())
        self.assertEqual((viewport.property('zoom'), viewport.property('contentX'), viewport.property('contentY')), before)
        self.assertFalse(self.warnings, self.warnings)

    def test_failed_refinement_keeps_fast_pixels_and_reports_fallback(self):
        self.update(refining=False, refinementFailed=True)
        self.assertTrue(self.item('filesPreviewImage').isVisible())
        self.assertIn('실패', self.item('filesPreviewSampling').property('text'))
        self.assertFalse(self.warnings, self.warnings)

    def test_invalid_refined_source_keeps_fast_pixels_and_disables_channels(self):
        messages = []
        previous = qInstallMessageHandler(lambda kind, context, message: messages.append(message))
        try:
            self.update(refining=False, refinedSource='data:image/png;base64,AAAA',
                        imageInfo=dict(self.host.value['imageInfo'], sampling='box'))
        finally:
            qInstallMessageHandler(previous)
        self.assertTrue(any('Error decoding' in message for message in messages), messages)
        self.assertTrue(self.item('filesPreviewImage').isVisible())
        self.assertFalse(self.item('filesPreviewChannelMode').property('enabled'))
        self.assertIn('실패', self.item('filesPreviewSampling').property('text'))

    def test_channel_occlusion_and_compact_resize_keep_anchor(self):
        self.update(refining=False, refinedSource=self.source('#0000ff'))
        self.wait(lambda: self.item('filesPreviewRefinedImage').isVisible())
        viewport = self.item('filesPreviewViewport')
        viewport.forceActiveFocus()
        QTest.keyClick(self.window, Qt.Key.Key_Plus)
        QTest.keyClick(self.window, Qt.Key.Key_Plus)
        before = viewport.property('centerU')
        self.update(channelSource=self.source('#808080'), channelMode='r')
        self.wait(lambda: self.item('filesPreviewChannelImage').isVisible())
        self.assertFalse(self.item('filesPreviewImage').isVisible())
        self.assertFalse(self.item('filesPreviewRefinedImage').isVisible())
        self.assertFalse(self.item('filesPreviewBackdrop').isVisible())
        self.window.resize(320, 630)
        QTest.qWait(80)
        self.assertTrue(self.item('filesPreviewSummary').isVisible())
        self.assertAlmostEqual(viewport.property('centerU'), before, delta=0.02)
        self.assertGreaterEqual(viewport.height(), 48)
        self.assertFalse(self.warnings, self.warnings)
