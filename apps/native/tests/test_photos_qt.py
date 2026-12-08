"""Photo engine and real QML smoke (run with the native Qt runtime)."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_BACKEND", "software")
from pathlib import Path
import tempfile
import unittest

from PySide6.QtCore import QUrl
from PySide6.QtGui import QColor, QGuiApplication, QImage
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtTest import QTest

from apps.native.host import make_host, create_engine
from apps.native.photos_host import read_photo, render_photo, export_copy, scan_folder, subcrop, rotate_crop


class PhotosTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        QQuickStyle.setStyle("Basic")
        cls.app = QGuiApplication.instance() or QGuiApplication([])

    def fixture(self, folder):
        path = folder / "original.png"
        image = QImage(80, 40, QImage.Format.Format_RGBA8888)
        image.fill(QColor(40, 60, 80, 120))
        self.assertTrue(image.save(str(path)))
        return path

    def test_edit_and_safe_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            path = self.fixture(folder)
            before = path.read_bytes()
            original = read_photo(path)
            edited = render_photo(original, (1, (0, 0, .5, 1), 10))
            self.assertEqual((edited.width(), edited.height()), (20, 80))
            color = edited.pixelColor(0, 0)
            self.assertEqual(color.alpha(), 120)
            self.assertGreater(color.red(), 40)
            collision = folder / "original-edited.png"
            collision.write_bytes(b"keep")
            result = export_copy(edited, folder, path.stem)
            self.assertEqual(result.name, "original-edited-2.png")
            self.assertEqual(collision.read_bytes(), b"keep")
            self.assertEqual(path.read_bytes(), before)
            self.assertEqual(read_photo(result).size(), edited.size())
            self.assertFalse(list(folder.glob(".mallow-photo-*")))

    def test_scan_and_invalid_inputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            path = self.fixture(folder)
            (folder / "a.jpg").write_text("not an image")
            (folder / "link.png").symlink_to(path)
            os.mkfifo(folder / "pipe.png")
            paths, truncated = scan_folder(folder)
            self.assertEqual([p.name for p in paths], ["a.jpg", "original.png"])
            self.assertFalse(truncated)
            with self.assertRaises(ValueError):
                read_photo(folder / "a.jpg")
            with self.assertRaises(OSError):
                read_photo(folder / "link.png")
            with self.assertRaises(ValueError):
                read_photo(folder / "pipe.png")
            self.assertEqual(subcrop((0, 0, 1, 1), .25, .25, .5, .5), (.25, .25, .5, .5))
            self.assertEqual(rotate_crop((.25, .25, .5, .5)), (.25, .25, .5, .5))

    def test_host_and_qml(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            path = self.fixture(folder)
            (folder / "second.png").write_bytes(path.read_bytes())
            host = make_host("photos", reduced_motion=True)
            engine, url = create_engine("photos", host)
            warnings = []
            engine.warnings.connect(lambda errors: warnings.extend(e.toString() for e in errors))
            engine.load(url)
            self.assertTrue(engine.rootObjects(), warnings)
            window = engine.rootObjects()[0]
            try:
                self.assertTrue(host.openFolder(QUrl.fromLocalFile(tmp)))
                self.assertEqual(host.photos["count"], 2)
                host.setBrightness(20)
                host.rotatePhoto()
                host.cropPhoto(.1, .1, .8, .8)
                host.selectPhoto(1)
                self.assertEqual(host.photos["brightness"], 0)
                host.selectPhoto(0)
                self.assertEqual(host.photos["brightness"], 20)
                self.assertTrue(host.saveCopy(QUrl.fromLocalFile(tmp)))
                host.resetPhoto()
                self.assertFalse(host.photos["dirty"])
                window.resize(320, 700)
                QTest.qWait(150)
                window.resize(1100, 740)
                QTest.qWait(150)
                self.assertFalse(warnings, warnings)
            finally:
                window.close()
                engine.deleteLater()
                QTest.qWait(50)


if __name__ == "__main__":
    unittest.main()
