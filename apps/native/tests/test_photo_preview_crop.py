"""Check preview geometry against the same full-resolution export recipe."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PySide6.QtCore import Qt, QSize
from PySide6.QtGui import QImage, QColor, QGuiApplication
from apps.native.host import make_host
from apps.native.photos import edit_geometry, edit_photo, save_copy, read_photo


class PhotoPreviewCropTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QGuiApplication.instance() or QGuiApplication([])

    def test_small_crop_uses_full_source_pixels_on_all_turns(self):
        source = QImage(3201, 103, QImage.Format.Format_ARGB32)
        source.fill(QColor(0, 0, 0, 0))
        source.setPixelColor(100, 35, QColor(255, 0, 0, 255))
        preview = source.scaled(1600, 1600, Qt.AspectRatioMode.KeepAspectRatio,
                                Qt.TransformationMode.SmoothTransformation)
        for turn in range(4):
            width, height = (103, 3201) if turn % 2 else (3201, 103)
            x, y = ((100, 35), (67, 100), (3100, 67), (35, 3100))[turn]
            ratio = (x / width, y / height, 1 / width, 1 / height)
            with self.subTest(turn=turn):
                expected = edit_geometry(source, turn, ratio)
                actual = edit_geometry(source, turn, ratio, preview=preview)
                self.assertEqual(actual.size(), QSize(1, 1))
                self.assertEqual(actual.pixelColor(0, 0), QColor("red"))
                self.assertEqual(actual, expected)

    def test_host_preview_undo_brightness_and_export(self):
        source = QImage(3201, 103, QImage.Format.Format_ARGB32)
        source.fill(QColor(30, 80, 120, 128))
        host = make_host("photos", reduced_motion=True)
        try:
            host._photos = [Path("fixture.png")]
            host._set_photo(0, source)
            host.setRatio("square")
            # This crop fits at full resolution and must not be enlarged
            # from a smaller previously downsampled thumbnail.
            self.assertEqual(host.images.edited.size(), QSize(103, 103))
            host.crop(.1, .2, .3, .4)
            host.rotate()
            expected = edit_photo(source, *host._edit())
            self.assertEqual(host.images.edited, expected)
            from apps.native import photos_host
            with patch.object(photos_host, "edit_geometry", wraps=photos_host.edit_geometry) as geometry:
                host.beginBrightness()
                host.previewBrightness(40)
                host.endBrightness()
                self.assertEqual(geometry.call_count, 0)
            expected = edit_photo(source, *host._edit())
            self.assertEqual(host.images.edited, expected)
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "export.png"
                save_copy(expected, path)
                decoded = read_photo(path)
                self.assertEqual(host.images.edited.size(), decoded.size())
                # PNG stores 8-bit unpremultiplied channels; QColor may retain
                # greater precision when reading a premultiplied preview.
                self.assertEqual(host.images.edited.pixelColor(0, 0).rgba(),
                                 decoded.pixelColor(0, 0).rgba())
            host.undo()
            self.assertEqual(host.images.edited, edit_photo(source, *host._edit()))
            host.redo()
            self.assertEqual(host.images.edited, expected)
            host.reset()
            self.assertEqual(host.images.edited, host._preview)
        finally:
            host.wait_for_photos()
