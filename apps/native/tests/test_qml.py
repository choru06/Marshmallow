"""Real Qt Quick offscreen smoke with actual key/click events."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_BACKEND", "software")
import unittest
import tempfile
import json
from pathlib import Path
from PySide6.QtCore import Qt, QPoint
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtTest import QTest
from apps.native.host import make_host, create_engine
from apps.native.core import FLAVOURS, contrast


class QmlTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        QQuickStyle.setStyle("Basic")
        cls.app = QGuiApplication.instance() or QGuiApplication([])

    def load(self, name, **options):
        seed_draft = options.pop("seed_draft", None)
        self.notes_temp = tempfile.TemporaryDirectory() if name == "notes" else None
        if seed_draft is not None:
            from apps.native.notes_drafts import DraftStore
            from contextlib import closing
            with closing(DraftStore(Path(self.notes_temp.name) / "draft-recovery.sqlite3")) as store:
                store.checkpoint(*seed_draft)
        if name == "files" and "favorites_path" not in options:
            favorites_temp = tempfile.TemporaryDirectory()
            self.addCleanup(favorites_temp.cleanup)
            options["favorites_path"] = Path(favorites_temp.name) / "private/favorites.json"
        self.host = make_host(name, reduced_motion=options.pop("reduced_motion", True), **options,
                              notes_path=Path(self.notes_temp.name) / "notes.sqlite3" if self.notes_temp else None)
        self.engine, url = create_engine(name, self.host)
        self.warnings = []
        self.engine.warnings.connect(lambda errors: self.warnings.extend(e.toString() for e in errors))
        self.engine.load(url)
        self.assertTrue(self.engine.rootObjects(), self.warnings)
        self.window = self.engine.rootObjects()[0]
        self.window.resize(320, 700)
        self.window.show()
        QTest.qWait(150)
        self.addCleanup(self.close)

    def close(self):
        self.window.close()
        if hasattr(self.host, "wait_for_monitor"):
            self.host.wait_for_monitor()
        if hasattr(self.host, "wait_for_scan"):
            self.host.wait_for_scan()
        self.engine.deleteLater()
        QTest.qWait(30)
        if self.notes_temp:
            self.host.close_store()
            self.notes_temp.cleanup()

    def item(self, name):
        # Repeater delegates are visual children of the layout, not necessarily
        # QObject descendants of the root window. Search the real visual tree.
        pending = [self.window.contentItem()]
        while pending:
            item = pending.pop()
            if item.objectName() == name:
                return item
            pending.extend(item.childItems())
        self.fail("Missing visual item: " + name)

    def shortcut(self, key):
        QTest.keyClick(self.window, key, Qt.KeyboardModifier.ControlModifier)
        QTest.qWait(50)

    def click(self, name):
        item = self.item(name)
        p = item.mapToScene(item.boundingRect().center())
        self.assertGreaterEqual(item.width(), 48)
        self.assertGreaterEqual(item.height(), 48)
        QTest.mouseClick(self.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(round(p.x()), round(p.y())))
        QTest.qWait(30)

    def test_files_tabs_preserve_navigation_and_filters(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            folder = path / "작업"
            folder.mkdir()
            (folder / "scene.txt").write_text("text")
            (folder / ".hidden").touch()
            self.load("files", files_home=path)
            self.window.resize(640, 760)

            def settled():
                for _ in range(150):
                    if not self.host.busy:
                        break
                    QTest.qWait(20)
                self.assertFalse(self.host.busy)
                QTest.qWait(50)

            settled()
            self.assertEqual(len(self.host.tabs), 1)
            self.click("fileEntry0")
            settled()
            self.assertEqual(self.host.currentPath, str(folder))
            self.assertTrue(self.host.canBack)
            self.click("filesHidden")
            self.click("filesViewMode")
            self.shortcut(Qt.Key.Key_F)
            self.app.clipboard().setText("scene")
            self.shortcut(Qt.Key.Key_V)
            self.assertEqual(self.host.searchQuery, "scene")
            self.assertEqual(self.item("filesListing").property("count"), 1)
            self.click("filesNewTab")
            self.assertEqual(self.host.activeTab, 1)
            self.assertEqual(self.host.currentPath, str(folder))
            self.assertFalse(self.host.busy)
            self.assertFalse(self.host.canBack)
            self.assertFalse(self.host.showHidden)
            self.assertFalse(self.window.property("gridMode"))
            self.assertEqual(self.item("filesSearch").property("text"), "")
            self.click("filesUp")
            settled()
            self.assertEqual(self.host.currentPath, tmp)
            self.assertTrue(self.host.canBack)
            self.click("filesTab0")
            self.assertEqual(self.host.activeTab, 0)
            self.assertEqual(self.host.currentPath, str(folder))
            self.assertEqual(self.host.searchQuery, "scene")
            self.assertEqual(self.item("filesSearch").property("text"), "scene")
            self.assertTrue(self.item("filesHidden").property("checked"))
            self.assertTrue(self.window.property("gridMode"))
            self.assertFalse(self.host.busy)
            self.click("fileEntry0")
            self.click("filesPreview")
            self.assertFalse(self.item("filesNewTab").property("enabled"))
            self.assertFalse(self.host.newTab())
            QTest.keyClick(self.window, Qt.Key.Key_Escape)
            for _ in range(150):
                if not self.host.previewBusy:
                    break
                QTest.qWait(20)
            QTest.qWait(100)
            self.assertFalse(self.host.previewBusy)
            self.shortcut(Qt.Key.Key_Tab)
            self.assertEqual(self.host.activeTab, 1)
            self.assertEqual(self.host.currentPath, tmp)
            self.click("filesCloseTab")
            self.assertEqual(len(self.host.tabs), 1)
            self.assertEqual(self.host.currentPath, str(folder))
            self.assertFalse(self.item("filesCloseTab").property("enabled"))
            self.window.resize(320, 700)
            QTest.qWait(50)
            self.assertGreaterEqual(self.item("filesNewTab").width(), 48)
            self.assertGreaterEqual(self.item("filesTab0").width(), 48)
            self.assertFalse(self.warnings, self.warnings)

    def test_files_places_responsive_persistent_and_missing(self):
        from apps.native.files_places import PlacesStore
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            folder = path / "작업"
            folder.mkdir()
            storage = path / "private" / "favorites.json"
            self.load("files", files_home=path, favorites_path=storage)

            def settled():
                for _ in range(150):
                    if not self.host.busy:
                        break
                    QTest.qWait(20)
                self.assertFalse(self.host.busy)
                QTest.qWait(50)

            settled()
            self.assertFalse(self.item("filesPlacesPanel").property("visible"))
            self.click("filesPlaces")
            self.assertTrue(self.item("filesPlacesPanel").property("visible"))
            self.assertFalse(self.item("filesListing").property("visible"))
            self.click("filesToggleFavorite")
            self.assertTrue(self.host.currentFavorite)
            self.assertEqual(PlacesStore(storage).list(), [tmp])
            self.click("filesPlaces")
            self.assertTrue(self.item("filesListing").property("visible"))
            self.window.resize(1000, 700)
            QTest.qWait(50)
            self.assertTrue(self.item("filesPlacesPanel").property("visible"))
            self.assertTrue(self.item("filesListing").property("visible"))
            PlacesStore(storage).set(str(folder), True)
            self.click("filesReloadPlaces")
            self.click("favoriteOpen1")
            settled()
            self.assertEqual(self.host.currentPath, str(folder))
            self.assertTrue(self.host.currentFavorite)
            self.click("favoriteOpen0")
            settled()
            self.assertEqual(self.host.currentPath, tmp)
            folder.rmdir()
            self.click("favoriteOpen1")
            settled()
            self.assertTrue(self.host.error)
            self.assertEqual(self.host.currentPath, tmp)
            scroll = self.item("filesPlacesScroll").property("contentItem")
            scroll.setProperty("contentY", max(0.0, scroll.property("contentHeight") - scroll.height()))
            QTest.qWait(30)
            self.click("favoriteRemove1")
            self.assertEqual(PlacesStore(storage).list(), [tmp])
            self.assertFalse(self.warnings, self.warnings)

    def test_files_preview_text_image_and_replaced_file(self):
        from PySide6.QtGui import QImage
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            source = path / "a.txt"
            source.write_text("<b>한글 😀</b>", encoding="utf-8")
            image = QImage(1200, 600, QImage.Format.Format_RGB32)
            image.fill(0xffac6080)
            self.assertTrue(image.save(str(path / "b.png")))
            self.load("files", files_home=path)
            self.window.resize(640, 700)

            def settled():
                for _ in range(150):
                    if not self.host.busy and not self.host.previewBusy:
                        break
                    QTest.qWait(20)
                self.assertFalse(self.host.busy)
                self.assertFalse(self.host.previewBusy)
                QTest.qWait(50)

            settled()
            self.click("fileEntry0")
            self.click("filesPreview")
            settled()
            self.assertEqual(self.host.preview["kind"], "text")
            self.assertEqual(self.item("filesPreviewText").property("text"), "<b>한글 😀</b>")
            self.assertTrue(self.item("filesPreviewText").property("readOnly"))
            QTest.keyClick(self.window, Qt.Key.Key_Escape)
            QTest.qWait(100)
            self.assertEqual(self.host.preview, {})
            self.click("fileEntry1")
            QTest.keyClick(self.window, Qt.Key.Key_Space)
            settled()
            self.assertEqual(self.host.preview["kind"], "image")
            self.assertEqual(self.host.preview["width"], 1200)
            for _ in range(100):
                if self.item("filesPreviewImage").property("previewReady"):
                    break
                QTest.qWait(20)
            self.assertTrue(self.item("filesPreviewImage").property("previewReady"))
            QTest.keyClick(self.window, Qt.Key.Key_Escape)
            QTest.qWait(100)
            source.write_text("changed after scan", encoding="utf-8")
            self.click("fileEntry0")
            self.click("filesPreview")
            settled()
            self.assertEqual(self.host.preview["kind"], "error")
            self.assertNotIn("text", self.host.preview)
            QTest.keyClick(self.window, Qt.Key.Key_Escape)
            QTest.qWait(100)
            self.assertFalse(self.warnings, self.warnings)

    def test_files_preview_transparency_background(self):
        from PySide6.QtGui import QImage, QColor
        from PySide6.QtCore import QObject
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            source = path / "a-alpha.png"
            image = QImage(640, 320, QImage.Format.Format_ARGB32)
            image.fill(QColor(0, 0, 0, 0))
            image.setPixelColor(10, 10, QColor(255, 255, 255))
            self.assertTrue(image.save(str(source)))
            original_bytes = source.read_bytes()
            (path / "b.txt").write_text("text", encoding="utf-8")
            self.load("files", files_home=path)
            self.window.resize(640, 900)

            def settled():
                for _ in range(150):
                    if not self.host.busy and not self.host.previewBusy:
                        break
                    QTest.qWait(20)
                self.assertFalse(self.host.busy)
                self.assertFalse(self.host.previewBusy)
                QTest.qWait(50)

            settled()
            self.click("fileEntry0")
            self.click("filesPreview")
            settled()
            preview = self.item("filesPreviewImage")
            backdrop = self.item("filesPreviewBackdrop")
            checker = self.item("filesPreviewCheckerboard")
            mode_button = self.item("filesPreviewBackgroundMode")
            dialog = self.window.findChild(QObject, "filesPreviewDialog")
            self.assertIsNotNone(dialog)
            for _ in range(100):
                if preview.property("previewReady"):
                    break
                QTest.qWait(20)
            self.assertTrue(preview.property("previewReady"))
            self.assertTrue(checker.isVisible())
            self.assertEqual(dialog.property("imageBackgroundMode"), 0)
            self.assertAlmostEqual(backdrop.width(), preview.property("paintedWidth"), delta=1)
            self.assertAlmostEqual(backdrop.height(), preview.property("paintedHeight"), delta=1)
            source_url = preview.property("source")
            for mode, color in ((1, "#ffffff"), (2, "#202124"), (0, "#ffffff")):
                self.click("filesPreviewBackgroundMode")
                self.assertEqual(dialog.property("imageBackgroundMode"), mode)
                self.assertEqual(checker.isVisible(), mode == 0)
                self.assertEqual(backdrop.property("color").name(), color)
                self.assertEqual(preview.property("source"), source_url)
                self.assertFalse(self.host.previewBusy)
            self.click("filesPreviewBackgroundMode")
            self.assertEqual(dialog.property("imageBackgroundMode"), 1)
            self.window.resize(320, 700)
            QTest.qWait(80)
            self.assertGreaterEqual(mode_button.width(), 48)
            self.assertAlmostEqual(backdrop.width(), preview.property("paintedWidth"), delta=1)
            self.assertAlmostEqual(backdrop.height(), preview.property("paintedHeight"), delta=1)
            QTest.keyClick(self.window, Qt.Key.Key_Escape)
            QTest.qWait(100)
            self.assertEqual(self.host.preview, {})
            self.click("fileEntry1")
            self.click("filesPreview")
            settled()
            self.assertEqual(self.host.preview["kind"], "text")
            self.assertFalse(mode_button.isVisible())
            QTest.keyClick(self.window, Qt.Key.Key_Escape)
            QTest.qWait(100)
            self.click("fileEntry0")
            self.click("filesPreview")
            settled()
            self.assertEqual(dialog.property("imageBackgroundMode"), 1)
            self.assertEqual(source.read_bytes(), original_bytes)
            QTest.keyClick(self.window, Qt.Key.Key_Escape)
            QTest.qWait(100)
            self.assertFalse(self.warnings, self.warnings)

    def test_files_preview_zoom_pan_and_reset(self):
        from PySide6.QtGui import QImage, QColor
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            source = path / "texture.png"
            image = QImage(800, 400, QImage.Format.Format_ARGB32)
            image.fill(QColor(0, 0, 0, 0))
            image.setPixelColor(40, 40, QColor(255, 255, 255))
            self.assertTrue(image.save(str(source)))
            original = source.read_bytes()
            self.load("files", files_home=path)
            self.window.resize(640, 900)

            def settled():
                for _ in range(150):
                    if not self.host.busy and not self.host.previewBusy:
                        break
                    QTest.qWait(20)
                self.assertFalse(self.host.busy)
                self.assertFalse(self.host.previewBusy)
                QTest.qWait(50)

            settled()
            self.click("fileEntry0")
            self.click("filesPreview")
            settled()
            preview = self.item("filesPreviewImage")
            viewport = self.item("filesPreviewViewport")
            surface = self.item("filesPreviewSurface")
            checker = self.item("filesPreviewCheckerboard")
            for _ in range(100):
                if preview.property("previewReady"):
                    break
                QTest.qWait(20)
            self.assertTrue(preview.property("previewReady"))
            self.assertEqual(viewport.property("zoom"), 1)
            self.assertFalse(viewport.property("interactive"))
            source_url = preview.property("source")
            self.assertFalse(self.item("filesPreviewZoomOut").property("enabled"))
            self.click("filesPreviewZoomIn")
            self.assertEqual(viewport.property("zoom"), 1.5)
            self.assertEqual(surface.property("scale"), 1.5)
            for _ in range(5):
                self.click("filesPreviewZoomIn")
            self.assertEqual(viewport.property("zoom"), 4)
            self.assertFalse(self.item("filesPreviewZoomIn").property("enabled"))
            self.assertTrue(viewport.property("interactive"))
            self.assertAlmostEqual(checker.width(), surface.width(), delta=1)
            self.assertAlmostEqual(checker.height(), surface.height(), delta=1)
            self.assertLess(checker.width(), viewport.property("contentWidth"))
            # Drag inside the enlarged image; Flickable moves the image and
            # the checkerboard together without changing the source.
            before = viewport.property("contentX")
            center = viewport.mapToScene(viewport.boundingRect().center())
            pos = QPoint(round(center.x()), round(center.y()))
            QTest.mousePress(self.window, Qt.MouseButton.LeftButton,
                             Qt.KeyboardModifier.NoModifier, pos)
            QTest.mouseMove(self.window, pos - QPoint(40, 0), 30)
            QTest.mouseMove(self.window, pos - QPoint(90, 0), 30)
            QTest.mouseRelease(self.window, Qt.MouseButton.LeftButton,
                               Qt.KeyboardModifier.NoModifier, pos - QPoint(90, 0))
            QTest.qWait(100)
            self.assertGreater(viewport.property("contentX"), before)
            self.assertEqual(preview.property("source"), source_url)
            self.assertFalse(self.host.previewBusy)
            self.click("filesPreviewZoomFit")
            self.assertEqual(viewport.property("zoom"), 1)
            self.assertEqual(viewport.property("contentX"), 0)
            self.assertEqual(viewport.property("contentY"), 0)
            self.click("filesPreviewZoomIn")
            self.click("filesPreviewZoomIn")
            self.click("filesPreviewZoomOut")
            self.assertEqual(viewport.property("zoom"), 1.5)
            QTest.keyClick(self.window, Qt.Key.Key_Escape)
            QTest.qWait(100)
            self.assertEqual(self.host.preview, {})
            self.click("fileEntry0")
            self.click("filesPreview")
            settled()
            self.assertEqual(viewport.property("zoom"), 1)
            self.assertEqual(source.read_bytes(), original)
            self.assertFalse(self.warnings, self.warnings)

    def test_files_preview_keyboard_zoom_and_pan(self):
        from PySide6.QtGui import QImage, QColor
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            source = path / "texture.png"
            image = QImage(800, 400, QImage.Format.Format_ARGB32)
            image.fill(QColor(255, 255, 255, 128))
            self.assertTrue(image.save(str(source)))
            original = source.read_bytes()
            self.load("files", files_home=path)
            self.window.resize(640, 900)
            for _ in range(150):
                if not self.host.busy:
                    break
                QTest.qWait(20)
            self.assertFalse(self.host.busy)
            QTest.qWait(50)
            self.click("fileEntry0")
            self.click("filesPreview")
            preview = self.item("filesPreviewImage")
            for _ in range(150):
                if not self.host.previewBusy and preview.property("previewReady"):
                    break
                QTest.qWait(20)
            self.assertTrue(preview.property("previewReady"))
            QTest.qWait(50)
            viewport = self.item("filesPreviewViewport")
            focus_ring = self.item("filesPreviewFocusRing")
            self.assertTrue(viewport.property("activeFocusOnTab"))
            self.item("filesPreviewZoomIn").forceActiveFocus()
            QTest.keyClick(self.window, Qt.Key.Key_Tab)
            self.assertTrue(viewport.hasActiveFocus())
            self.assertTrue(focus_ring.isVisible())
            source_url = preview.property("source")
            QTest.keyClick(self.window, Qt.Key.Key_Plus, Qt.KeyboardModifier.ShiftModifier)
            self.assertEqual(viewport.property("zoom"), 1.5)
            QTest.keyClick(self.window, Qt.Key.Key_Equal)
            self.assertEqual(viewport.property("zoom"), 2)
            for _ in range(4):
                QTest.keyClick(self.window, Qt.Key.Key_Equal)
            self.assertEqual(viewport.property("zoom"), 4)
            QTest.keyClick(self.window, Qt.Key.Key_Equal)
            self.assertEqual(viewport.property("zoom"), 4)
            x, y = viewport.property("contentX"), viewport.property("contentY")
            QTest.keyClick(self.window, Qt.Key.Key_Right)
            self.assertGreater(viewport.property("contentX"), x)
            QTest.keyClick(self.window, Qt.Key.Key_Down)
            self.assertGreater(viewport.property("contentY"), y)
            QTest.keyClick(self.window, Qt.Key.Key_Left)
            self.assertAlmostEqual(viewport.property("contentX"), x, delta=1)
            QTest.keyClick(self.window, Qt.Key.Key_Up)
            self.assertAlmostEqual(viewport.property("contentY"), y, delta=1)
            QTest.keyClick(self.window, Qt.Key.Key_Left, Qt.KeyboardModifier.ShiftModifier)
            self.assertAlmostEqual(viewport.property("contentX"), x, delta=1)
            for _ in range(40):
                QTest.keyClick(self.window, Qt.Key.Key_Right)
                QTest.keyClick(self.window, Qt.Key.Key_Down)
            self.assertAlmostEqual(viewport.property("contentX"),
                                   viewport.property("contentWidth") - viewport.width(), delta=1)
            self.assertAlmostEqual(viewport.property("contentY"),
                                   viewport.property("contentHeight") - viewport.height(), delta=1)
            QTest.keyClick(self.window, Qt.Key.Key_Minus)
            self.assertEqual(viewport.property("zoom"), 3.5)
            QTest.keyClick(self.window, Qt.Key.Key_0)
            self.assertEqual(viewport.property("zoom"), 1)
            self.assertEqual(viewport.property("contentX"), 0)
            self.assertEqual(viewport.property("contentY"), 0)
            self.assertEqual(preview.property("source"), source_url)
            self.assertFalse(self.host.previewBusy)
            self.item("filesPreviewZoomIn").forceActiveFocus()
            self.assertFalse(focus_ring.isVisible())
            QTest.keyClick(self.window, Qt.Key.Key_Equal)
            self.assertEqual(viewport.property("zoom"), 1)
            QTest.keyClick(self.window, Qt.Key.Key_Escape)
            QTest.qWait(100)
            self.assertEqual(self.host.preview, {})
            self.assertEqual(source.read_bytes(), original)
            self.assertFalse(self.warnings, self.warnings)

    def test_files_preview_wheel_keeps_pointer_anchor_and_drag(self):
        from PySide6.QtCore import QCoreApplication, QPointF
        from PySide6.QtGui import QImage, QColor, QWheelEvent
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            source = path / "texture.png"
            image = QImage(800, 400, QImage.Format.Format_ARGB32)
            image.fill(QColor(255, 255, 255, 128))
            self.assertTrue(image.save(str(source)))
            original = source.read_bytes()
            self.load("files", files_home=path)
            self.window.resize(640, 900)
            for _ in range(150):
                if not self.host.busy:
                    break
                QTest.qWait(20)
            self.assertFalse(self.host.busy)
            QTest.qWait(50)
            self.click("fileEntry0")
            self.click("filesPreview")
            preview = self.item("filesPreviewImage")
            for _ in range(150):
                if not self.host.previewBusy and preview.property("previewReady"):
                    break
                QTest.qWait(20)
            self.assertTrue(preview.property("previewReady"))
            QTest.qWait(50)
            viewport = self.item("filesPreviewViewport")
            surface = self.item("filesPreviewSurface")
            checker = self.item("filesPreviewCheckerboard")
            source_url = preview.property("source")
            anchor = QPointF(viewport.width() * 0.65, viewport.height() * 0.5)

            def wheel(delta, horizontal=0, modifiers=Qt.KeyboardModifier.NoModifier):
                scene = viewport.mapToScene(anchor)
                global_pos = QPointF(self.window.mapToGlobal(scene.toPoint()))
                event = QWheelEvent(scene, global_pos, QPoint(0, 0),
                                    QPoint(horizontal, delta),
                                    Qt.MouseButton.NoButton, modifiers,
                                    Qt.ScrollPhase.NoScrollPhase, False)
                QCoreApplication.sendEvent(self.window, event)
                QTest.qWait(30)

            def image_point():
                return surface.mapFromItem(viewport, anchor)

            initial = image_point()
            wheel(60)
            self.assertEqual(viewport.property("zoom"), 1)
            wheel(60)
            self.assertEqual(viewport.property("zoom"), 1.5)
            self.assertAlmostEqual(image_point().x(), initial.x(), delta=1)
            wheel(120)
            self.assertEqual(viewport.property("zoom"), 2)
            self.assertAlmostEqual(image_point().x(), initial.x(), delta=1)
            self.assertAlmostEqual(image_point().y(), initial.y(), delta=1)
            wheel(0, horizontal=120)
            self.assertEqual(viewport.property("zoom"), 2)
            wheel(120, modifiers=Qt.KeyboardModifier.ControlModifier)
            self.assertEqual(viewport.property("zoom"), 2)
            wheel(-120)
            self.assertEqual(viewport.property("zoom"), 1.5)
            wheel(1200)
            self.assertEqual(viewport.property("zoom"), 4)
            wheel(60)
            self.assertEqual(viewport.property("wheelRemainder"), 0)
            wheel(-120)
            self.assertEqual(viewport.property("zoom"), 3.5)
            # The wheel-only overlay must not intercept a left-button drag.
            self.click("filesPreviewZoomFit")
            wheel(720)
            self.assertEqual(viewport.property("zoom"), 4)
            before = viewport.property("contentX")
            pos = viewport.mapToScene(viewport.boundingRect().center()).toPoint()
            QTest.mousePress(self.window, Qt.MouseButton.LeftButton,
                             Qt.KeyboardModifier.NoModifier, pos)
            QTest.mouseMove(self.window, pos - QPoint(40, 0), 30)
            QTest.mouseMove(self.window, pos - QPoint(90, 0), 30)
            QTest.mouseRelease(self.window, Qt.MouseButton.LeftButton,
                               Qt.KeyboardModifier.NoModifier, pos - QPoint(90, 0))
            QTest.qWait(100)
            self.assertGreater(viewport.property("contentX"), before)
            self.assertAlmostEqual(checker.width(), surface.width(), delta=1)
            self.assertEqual(preview.property("source"), source_url)
            self.assertFalse(self.host.previewBusy)
            wheel(-1200)
            self.assertEqual(viewport.property("zoom"), 1)
            self.assertEqual(viewport.property("contentX"), 0)
            self.assertEqual(viewport.property("contentY"), 0)
            wheel(60)
            self.assertEqual(viewport.property("wheelRemainder"), 60)
            QTest.keyClick(self.window, Qt.Key.Key_Escape)
            QTest.qWait(100)
            self.assertEqual(viewport.property("wheelRemainder"), 0)
            self.assertEqual(self.host.preview, {})
            self.assertEqual(source.read_bytes(), original)
            self.assertFalse(self.warnings, self.warnings)

    def test_files_preview_texture_channels(self):
        from PySide6.QtGui import QImage, QColor
        from base64 import b64decode
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "texture.png"
            image = QImage(7, 3, QImage.Format.Format_RGBA8888)
            image.fill(QColor(32, 96, 192, 128))
            self.assertTrue(image.save(str(source)))
            original = source.read_bytes()
            self.load("files", files_home=Path(tmp))
            self.window.resize(640, 900)

            def settled():
                for _ in range(150):
                    if not self.host.busy and not self.host.previewBusy:
                        break
                    QTest.qWait(20)
                self.assertFalse(self.host.busy)
                self.assertFalse(self.host.previewBusy)
                QTest.qWait(50)

            settled()
            self.click("fileEntry0")
            self.click("filesPreview")
            settled()
            preview = self.item("filesPreviewImage")
            viewport = self.item("filesPreviewViewport")
            original_url = preview.property("source")
            composite = QImage.fromData(b64decode(self.host.preview["source"].split(",", 1)[1]))
            pixel = composite.pixelColor(3, 1)
            overlay = self.item("filesPreviewChannelImage")
            backdrop = self.item("filesPreviewBackdrop")
            self.assertFalse(overlay.isVisible())
            self.click("filesPreviewZoomIn")
            for mode, sample in (("r", pixel.red()), ("g", pixel.green()),
                                 ("b", pixel.blue()), ("a", pixel.alpha())):
                self.click("filesPreviewChannelMode")
                settled()
                self.assertEqual(self.host.preview["channelMode"], mode)
                data = b64decode(self.host.preview["channelSource"].split(",", 1)[1])
                channel = QImage.fromData(data)
                self.assertFalse(channel.isNull())
                self.assertEqual(channel.size(), image.size())
                self.assertEqual(channel.pixelColor(3, 1), QColor(sample, sample, sample, 255))
                for _ in range(100):
                    if overlay.isVisible():
                        break
                    QTest.qWait(20)
                self.assertTrue(overlay.isVisible())
                self.assertFalse(preview.isVisible())
                self.assertFalse(backdrop.isVisible())
                self.assertEqual(preview.property("source"), original_url)
                self.assertEqual(viewport.property("zoom"), 1.5)
            self.click("filesPreviewChannelMode")
            self.assertEqual(self.host.preview["channelMode"], "rgba")
            self.assertNotIn("channelSource", self.host.preview)
            QTest.qWait(30)
            self.assertFalse(overlay.isVisible())
            self.assertTrue(preview.isVisible())
            self.assertTrue(backdrop.isVisible())
            self.assertFalse(self.host.requestPreviewChannel("invalid"))
            self.assertTrue(self.host.requestPreviewChannel("a"))
            self.assertFalse(self.host.requestPreviewChannel("b"))
            QTest.keyClick(self.window, Qt.Key.Key_Escape)
            settled()
            self.assertEqual(self.host.preview, {})
            self.assertEqual(source.read_bytes(), original)
            self.assertFalse(self.warnings, self.warnings)

    def test_files_preview_image_metadata_original_and_decoded(self):
        from PySide6.QtGui import QImage, QColor
        from base64 import b64decode
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            source = path / "a-texture.png"
            image = QImage(2048, 1024, QImage.Format.Format_RGBA8888)
            image.fill(QColor(32, 96, 192, 128))
            self.assertTrue(image.save(str(source)))
            original = source.read_bytes()
            jpeg = path / "b-photo.jpg"
            photo = QImage(600, 400, QImage.Format.Format_RGB32)
            photo.fill(QColor(32, 96, 192))
            self.assertTrue(photo.save(str(jpeg)))
            (path / "c.txt").write_text("plain text", encoding="utf-8")
            self.load("files", files_home=path)
            self.window.resize(640, 900)

            def settled():
                for _ in range(150):
                    if not self.host.busy and not self.host.previewBusy:
                        break
                    QTest.qWait(20)
                self.assertFalse(self.host.busy)
                self.assertFalse(self.host.previewBusy)
                QTest.qWait(50)

            settled()
            self.click("fileEntry0")
            self.click("filesPreview")
            settled()
            info = self.host.preview["imageInfo"]
            self.assertEqual((self.host.preview["width"], self.host.preview["height"]), (2048, 1024))
            self.assertEqual((info["previewWidth"], info["previewHeight"]), (1024, 512))
            self.assertEqual(info["fileBytes"], len(original))
            self.assertEqual(info["format"], "PNG")
            self.assertEqual(info["aspectRatio"], "2:1")
            self.assertTrue(info["previewHasAlpha"])
            self.assertTrue(info["powerOfTwo"])
            decoded = QImage.fromData(b64decode(self.host.preview["source"].split(",", 1)[1]))
            self.assertEqual((decoded.width(), decoded.height()), (info["previewWidth"], info["previewHeight"]))
            label = self.item("filesPreviewStatus")
            for part in ("2048", "1024", "512", "PNG", "2:1", info["fileSizeLabel"], str(len(original))):
                self.assertIn(part, label.property("text"))
            self.click("filesPreviewZoomIn")
            self.click("filesPreviewChannelMode")
            settled()
            self.assertEqual(self.host.preview["imageInfo"], info)
            self.window.resize(320, 700)
            QTest.qWait(80)
            self.assertGreaterEqual(self.item("filesPreviewViewport").height(), 48)
            self.assertGreaterEqual(self.item("filesPreviewChannelMode").width(), 48)
            self.assertEqual(source.read_bytes(), original)
            QTest.keyClick(self.window, Qt.Key.Key_Escape)
            settled()
            self.click("fileEntry1")
            self.click("filesPreview")
            settled()
            info = self.host.preview["imageInfo"]
            self.assertEqual(info["format"], "JPEG")
            self.assertEqual(info["aspectRatio"], "3:2")
            self.assertFalse(info["previewHasAlpha"])
            self.assertFalse(info["powerOfTwo"])
            self.assertEqual(info["fileBytes"], jpeg.stat().st_size)
            self.assertNotIn("2048", label.property("text"))
            QTest.keyClick(self.window, Qt.Key.Key_Escape)
            settled()
            self.click("fileEntry2")
            self.click("filesPreview")
            settled()
            self.assertNotIn("imageInfo", self.host.preview)
            self.assertNotIn("PNG", label.property("text"))
            self.assertFalse(self.warnings, self.warnings)

    def test_files_bounded_high_resolution_previews(self):
        from PySide6.QtGui import QImage, QImageWriter
        from apps.native.files_image_preview import load_preview
        from apps.native.files_preview import file_identity
        from base64 import b64decode
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)

            def preview(source, width, height, alpha):
                result = load_preview(str(source), file_identity(source.stat()))
                self.assertEqual((result["width"], result["height"]), (width, height))
                self.assertEqual(result["imageInfo"]["fileBytes"], source.stat().st_size)
                self.assertEqual(result["imageInfo"]["previewHasAlpha"], alpha)
                decoded = QImage.fromData(b64decode(result["source"].split(",", 1)[1]))
                self.assertFalse(decoded.isNull())
                self.assertEqual((decoded.width(), decoded.height()), (1024, 1024))

            png = path / "texture.png"
            image = QImage(4096, 4096, QImage.Format.Format_RGBA8888)
            image.fill(0x80808080)
            self.assertTrue(image.save(str(png)))
            del image
            preview(png, 4096, 4096, True)

            jpeg = path / "baseline.jpg"
            image = QImage(8192, 8192, QImage.Format.Format_Grayscale8)
            image.fill(128)
            writer = QImageWriter(str(jpeg), b"jpeg")
            writer.setProgressiveScanWrite(False)
            self.assertTrue(writer.write(image))
            preview(jpeg, 8192, 8192, False)
            progressive = path / "progressive.jpg"
            writer = QImageWriter(str(progressive), b"jpeg")
            writer.setProgressiveScanWrite(True)
            self.assertTrue(writer.write(image))
            with self.assertRaisesRegex(ValueError, "image dimensions"):
                load_preview(str(progressive), file_identity(progressive.stat()))
            large_png = path / "texture8k.png"
            self.assertTrue(image.save(str(large_png)))
            del image
            preview(large_png, 8192, 8192, False)
            # The 8K path must bypass the original-size Qt image reader.
            from unittest.mock import patch
            with patch('apps.native.files_image_preview.QImageReader',
                       side_effect=AssertionError("full-size Qt decode")):
                result = load_preview(str(large_png), file_identity(large_png.stat()))
            self.assertEqual(result["imageInfo"]["sampling"], "box")
            decoded = QImage.fromData(b64decode(result["source"].split(",", 1)[1]))
            self.assertEqual(decoded.pixelColor(0, 0).red(), 128)
            self.assertEqual(decoded.pixelColor(1023, 1023).red(), 128)

            # Oversized headers are rejected before allocating any raster.
            import struct
            import zlib
            oversized = path / "oversized.png"
            header = b'IHDR' + struct.pack('>IIBBBBB', 8193, 8192, 8, 6, 0, 0, 0)
            oversized.write_bytes(b'\x89PNG\r\n\x1a\n' + struct.pack('>I', 13)
                                  + header + struct.pack('>I', zlib.crc32(header)))
            with self.assertRaisesRegex(ValueError, "image dimensions"):
                load_preview(str(oversized), file_identity(oversized.stat()))

    def test_files_progressive_preview_preserves_view_and_discards_late_result(self):
        from PySide6.QtCore import QByteArray, QBuffer, QIODevice
        from PySide6.QtGui import QImage, QColor
        from threading import Event
        from unittest.mock import patch

        def image_url(color):
            image = QImage(64, 64, QImage.Format.Format_RGBA8888)
            image.fill(QColor(color))
            data = QByteArray()
            buffer = QBuffer(data)
            self.assertTrue(buffer.open(QIODevice.OpenModeFlag.WriteOnly))
            self.assertTrue(image.save(buffer, "PNG"))
            return "data:image/png;base64," + bytes(data.toBase64()).decode("ascii")

        fast, refined = image_url("#800000ff"), image_url("#80ff0000")
        def result(url, sampling):
            return {"kind": "image", "width": 8192, "height": 8192, "source": url,
                    "imageInfo": {"format": "PNG", "fileBytes": 1000, "fileSizeLabel": "1 KB",
                                  "aspectRatio": "1:1", "previewWidth": 64, "previewHeight": 64,
                                  "previewHasAlpha": True, "powerOfTwo": True, "sampling": sampling}}

        def wait_until(condition):
            for _ in range(150):
                if condition():
                    return
                QTest.qWait(20)
            self.assertTrue(condition(), "operation did not settle")

        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "texture.png"
            source.write_bytes(b"fixture")
            self.load("files", files_home=Path(tmp))
            self.window.resize(640, 900)
            wait_until(lambda: not self.host.busy)
            QTest.qWait(50)
            for outcome in ("success", "failure", "cancel", "replaced"):
                # Each case must exercise a fresh identity, not the success cache.
                source.write_text(outcome, encoding="utf-8")
                self.host.refreshFiles()
                wait_until(lambda: not self.host.busy)
                QTest.qWait(50)
                self.click("fileEntry0")
                release, stopped = Event(), Event()

                def staged(path, expected, *, publish, cancelled):
                    publish(result(fast, "nearest"))
                    if not release.wait(10):
                        raise RuntimeError("test preview was not released")
                    if cancelled():
                        stopped.set()
                        # Return a late success deliberately to test the host guard.
                    if outcome == "failure":
                        raise ValueError("refinement failed")
                    return result(refined, "box")

                with patch("apps.native.files_host.load_preview", side_effect=staged):
                    try:
                        self.click("filesPreview")
                        wait_until(lambda: self.host.preview.get("refining", False))
                        self.assertTrue(self.host.previewBusy)
                        self.assertFalse(self.host.requestPreviewChannel("r"))
                        image = self.item("filesPreviewImage")
                        overlay = self.item("filesPreviewRefinedImage")
                        viewport = self.item("filesPreviewViewport")
                        wait_until(lambda: image.property("previewReady"))
                        self.assertTrue(image.isVisible())
                        self.assertFalse(overlay.isVisible())
                        for _ in range(4):
                            self.click("filesPreviewZoomIn")
                        viewport.setProperty("contentX", 30)
                        viewport.setProperty("contentY", 40)
                        viewport.forceActiveFocus()
                        QTest.qWait(30)
                        before = (viewport.property("zoom"), viewport.property("contentX"),
                                  viewport.property("contentY"))
                        if outcome == "cancel":
                            QTest.keyClick(self.window, Qt.Key.Key_Escape)
                            wait_until(lambda: not self.host.preview)
                        if outcome == "replaced":
                            source.write_bytes(b"changed during refinement")
                        release.set()
                        wait_until(lambda: not self.host.previewBusy)
                        if outcome == "replaced":
                            self.assertEqual(self.host.preview["kind"], "error")
                            self.assertNotIn("source", self.host.preview)
                            QTest.keyClick(self.window, Qt.Key.Key_Escape)
                            wait_until(lambda: not self.host.preview)
                            continue
                        if outcome == "cancel":
                            self.assertTrue(stopped.is_set())
                            self.assertEqual(self.host.preview, {})
                            continue
                        self.assertFalse(self.host.preview.get("refining", False))
                        if outcome == "success":
                            wait_until(lambda: overlay.isVisible())
                            self.assertFalse(image.isVisible())
                            self.assertEqual(self.host.preview["refinedSource"], refined)
                            self.assertEqual(self.host.preview["imageInfo"]["sampling"], "box")
                        else:
                            self.assertTrue(self.host.preview["refinementFailed"])
                            self.assertTrue(image.isVisible())
                            self.assertFalse(overlay.isVisible())
                        self.assertEqual(self.host.preview["source"], fast)
                        self.assertEqual(before, (viewport.property("zoom"), viewport.property("contentX"),
                                                  viewport.property("contentY")))
                        self.assertTrue(viewport.hasActiveFocus())
                        self.assertTrue(self.item("filesPreviewChannelMode").property("enabled"))
                        QTest.keyClick(self.window, Qt.Key.Key_Escape)
                        wait_until(lambda: not self.host.preview)
                    finally:
                        release.set()
            self.assertFalse(self.warnings, self.warnings)

    def test_files_preview_cache_reopen_channels_and_stale_identity(self):
        from PySide6.QtGui import QImage, QColor
        from unittest.mock import patch
        from apps.native.files_image_preview import load_preview, load_preview_channel

        def wait_until(condition):
            for _ in range(150):
                if condition():
                    return
                QTest.qWait(20)
            self.assertTrue(condition(), "operation did not settle")

        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "texture.png"
            image = QImage(32, 32, QImage.Format.Format_RGBA8888)
            image.fill(QColor(32, 96, 192, 128))
            self.assertTrue(image.save(str(source)))
            self.load("files", files_home=Path(tmp))
            self.window.resize(640, 900)
            wait_until(lambda: not self.host.busy)
            QTest.qWait(50)
            self.click("fileEntry0")

            def reopen():
                self.click("filesPreview")
                wait_until(lambda: not self.host.previewBusy)
                self.assertEqual(self.host.preview["kind"], "image")
                QTest.qWait(50)

            def close_preview():
                QTest.keyClick(self.window, Qt.Key.Key_Escape)
                wait_until(lambda: not self.host.preview)
                QTest.qWait(50)

            with patch("apps.native.files_host.load_preview", wraps=load_preview) as decode, \
                    patch("apps.native.files_host.load_preview_channel", wraps=load_preview_channel) as channel:
                reopen()
                original = self.host.preview["source"]
                self.assertFalse(self.host.requestPreview(str(source)))
                self.click("filesPreviewChannelMode")
                wait_until(lambda: not self.host.previewBusy)
                red = self.host.preview["channelSource"]
                close_preview()
                reopen()
                self.assertEqual(self.host.preview["source"], original)
                self.assertNotIn("channelSource", self.host.preview)
                self.click("filesPreviewChannelMode")
                wait_until(lambda: not self.host.previewBusy)
                self.assertEqual(self.host.preview["channelSource"], red)
                self.assertEqual(decode.call_count, 1)
                self.assertEqual(channel.call_count, 1)
                close_preview()

                # Changed file under an old directory snapshot must not hit.
                image.fill(QColor(255, 0, 0, 255))
                self.assertTrue(image.save(str(source)))
                self.click("filesPreview")
                wait_until(lambda: not self.host.previewBusy)
                self.assertEqual(self.host.preview["kind"], "error")
                self.assertEqual(decode.call_count, 1)
                close_preview()

                self.host.refreshFiles()
                wait_until(lambda: not self.host.busy)
                QTest.qWait(50)
                self.click("fileEntry0")
                reopen()
                self.assertNotEqual(self.host.preview["source"], original)
                self.assertEqual(decode.call_count, 2)
                self.click("filesPreviewChannelMode")
                wait_until(lambda: not self.host.previewBusy)
                self.assertNotEqual(self.host.preview["channelSource"], red)
                self.assertEqual(channel.call_count, 2)
                close_preview()
            self.assertFalse(self.warnings, self.warnings)

    def test_files_preview_channel_keys_and_adaptive_controls(self):
        from PySide6.QtGui import QImage, QColor
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "texture.png"
            image = QImage(32, 32, QImage.Format.Format_RGBA8888)
            image.fill(QColor(32, 96, 192, 128))
            self.assertTrue(image.save(str(path)))
            self.load("files", files_home=Path(tmp))
            self.window.resize(760, 900)

            def wait_until(condition):
                for _ in range(150):
                    if condition():
                        return
                    QTest.qWait(20)
                self.assertTrue(condition())

            wait_until(lambda: not self.host.busy)
            QTest.qWait(50)
            self.click("fileEntry0")
            self.click("filesPreview")
            wait_until(lambda: not self.host.previewBusy)
            viewport = self.item("filesPreviewViewport")
            image_item = self.item("filesPreviewImage")
            wait_until(lambda: image_item.property("previewReady"))
            controls = self.item("filesPreviewAppearanceControls")
            self.assertEqual(controls.property("columns"), 2)
            self.assertGreaterEqual(viewport.height(), 48)
            viewport.forceActiveFocus()
            for key, mode in ((Qt.Key.Key_A, "a"), (Qt.Key.Key_R, "r"),
                              (Qt.Key.Key_B, "b"), (Qt.Key.Key_G, "g"),
                              (Qt.Key.Key_C, "rgba")):
                QTest.keyClick(self.window, key)
                wait_until(lambda: not self.host.previewBusy)
                self.assertEqual(self.host.preview["channelMode"], mode)
                self.assertTrue(viewport.hasActiveFocus())
            QTest.keyClick(self.window, Qt.Key.Key_R, Qt.KeyboardModifier.ControlModifier)
            self.assertEqual(self.host.preview["channelMode"], "rgba")
            self.window.resize(320, 700)
            QTest.qWait(100)
            self.assertGreaterEqual(viewport.height(), 48)
            for name in ("filesPreviewChannelMode", "filesPreviewBackgroundMode"):
                button = self.item(name)
                self.assertGreaterEqual(button.width(), 48)
                self.assertGreaterEqual(button.height(), 48)
            # A derived channel must not continue displaying a replaced file.
            path.write_bytes(b"replacement")
            viewport.forceActiveFocus()
            QTest.keyClick(self.window, Qt.Key.Key_A)
            wait_until(lambda: not self.host.previewBusy)
            self.assertEqual(self.host.preview["kind"], "error")
            self.assertNotIn("source", self.host.preview)
            self.assertNotIn("channelSource", self.host.preview)
            QTest.keyClick(self.window, Qt.Key.Key_Escape)
            wait_until(lambda: not self.host.preview)
            self.assertFalse(self.warnings, self.warnings)

    def test_files_preview_stop_work_keeps_exit_pose_and_rejects_late_update(self):
        from threading import Event
        from unittest.mock import patch
        started, release, stopped = Event(), Event(), Event()

        def delayed(path, expected, *, cancelled):
            started.set()
            if not release.wait(10):
                raise RuntimeError("test worker not released")
            if cancelled():
                stopped.set()
            return {"kind": "text", "text": "late"}

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "a.txt"
            path.write_text("fixture")
            self.load("files", files_home=Path(tmp))
            for _ in range(150):
                if not self.host.busy:
                    break
                QTest.qWait(20)
            self.assertFalse(self.host.busy)
            with patch("apps.native.files_host.load_preview", side_effect=delayed):
                try:
                    self.assertTrue(self.host.requestPreview(str(path)))
                    self.assertTrue(started.wait(2))
                    before = dict(self.host.preview)
                    self.host.stopPreviewWork()
                    self.assertEqual(self.host.preview, before)
                    release.set()
                    for _ in range(150):
                        if not self.host.previewBusy:
                            break
                        QTest.qWait(20)
                    self.assertFalse(self.host.previewBusy)
                    self.assertTrue(stopped.is_set())
                    self.assertEqual(self.host.preview, before)
                    self.assertFalse(self.host.requestPreview(str(path)))
                    self.host.cancelPreview()
                    self.assertEqual(self.host.preview, {})
                finally:
                    release.set()

    def test_files_preview_compact_details_pixel_filter_and_resize_anchor(self):
        from PySide6.QtCore import QPointF
        from PySide6.QtGui import QImage, QColor
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "texture.png"
            image = QImage(512, 512, QImage.Format.Format_RGBA8888)
            image.fill(QColor(32, 96, 192, 128))
            self.assertTrue(image.save(str(source)))
            original = source.read_bytes()
            self.load("files", files_home=Path(tmp))
            self.window.resize(760, 900)

            def wait_until(condition):
                for _ in range(150):
                    if condition():
                        return
                    QTest.qWait(20)
                self.assertTrue(condition())

            wait_until(lambda: not self.host.busy)
            QTest.qWait(50)
            self.click("fileEntry0")
            self.click("filesPreview")
            wait_until(lambda: not self.host.previewBusy)
            dialog = self.window.findChild(QObject, "filesPreviewDialog")
            self.assertIsNotNone(dialog)
            viewport = self.item("filesPreviewViewport")
            surface = self.item("filesPreviewSurface")
            preview = self.item("filesPreviewImage")
            channel = self.item("filesPreviewChannelImage")
            refined = self.item("filesPreviewRefinedImage")
            status = self.item("filesPreviewStatus")
            summary = self.item("filesPreviewSummary")
            wait_until(lambda: preview.property("previewReady"))
            self.assertTrue(dialog.property("detailsExpanded"))
            self.assertEqual(self.item("filesPreviewZoomControls").property("columns"), 4)
            self.assertTrue(status.isVisible())
            self.assertFalse(summary.isVisible())
            source_url = preview.property("source")
            self.click("filesPreviewPixelFilter")
            for item in (preview, refined, channel):
                self.assertFalse(item.property("smooth"))
            self.assertTrue(dialog.property("pixelated"))
            for _ in range(6):
                self.click("filesPreviewZoomIn")
            self.assertEqual(viewport.property("zoom"), 4)
            viewport.setProperty("contentX", viewport.property("contentWidth") * 0.36 - viewport.width() / 2)
            viewport.setProperty("contentY", viewport.property("contentHeight") * 0.62 - viewport.height() / 2)
            QTest.qWait(50)

            def center():
                point = surface.mapFromItem(viewport, QPointF(viewport.width() / 2, viewport.height() / 2))
                return point.x() / surface.width(), point.y() / surface.height()

            before = center()
            self.click("filesPreviewDetailsToggle")
            QTest.qWait(80)
            self.assertFalse(status.isVisible())
            self.assertTrue(summary.isVisible())
            self.assertIn("512", summary.property("text"))
            after = center()
            self.assertAlmostEqual(after[0], before[0], delta=0.025)
            self.assertAlmostEqual(after[1], before[1], delta=0.025)
            self.window.resize(320, 700)
            QTest.qWait(100)
            self.assertGreaterEqual(viewport.height(), 48)
            self.assertEqual(viewport.property("zoom"), 4)
            self.assertIn(self.item("filesPreviewZoomControls").property("columns"), (2, 4))
            for name in ("filesPreviewDetailsToggle", "filesPreviewPixelFilter",
                         "filesPreviewZoomOut", "filesPreviewZoomFit", "filesPreviewZoomIn"):
                item = self.item(name)
                self.assertGreaterEqual(item.width(), 48)
                self.assertGreaterEqual(item.height(), 48)
            self.assertFalse(status.isVisible())
            viewport.forceActiveFocus()
            QTest.keyClick(self.window, Qt.Key.Key_P)
            self.assertFalse(dialog.property("pixelated"))
            self.assertTrue(preview.property("smooth"))
            self.assertTrue(viewport.hasActiveFocus())
            QTest.keyClick(self.window, Qt.Key.Key_R)
            wait_until(lambda: not self.host.previewBusy)
            self.assertEqual(self.host.preview["channelMode"], "r")
            self.assertEqual(preview.property("source"), source_url)
            self.assertEqual(viewport.property("zoom"), 4)
            self.click("filesPreviewZoomFit")
            self.assertEqual(viewport.property("zoom"), 1)
            self.assertEqual(viewport.property("contentX"), 0)
            self.assertEqual(viewport.property("contentY"), 0)
            QTest.keyClick(self.window, Qt.Key.Key_Escape)
            wait_until(lambda: not self.host.preview)
            self.assertEqual(source.read_bytes(), original)
            self.assertFalse(self.warnings, self.warnings)

    def test_files_open_explicit_local_url_and_stale_target(self):
        from unittest.mock import patch
        from threading import Event
        from apps.native.files_open import validate_open

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            document = path / "a 한글 # %.txt"
            document.write_text("hello")
            blocked = path / "b.desktop"
            blocked.write_text("[Desktop Entry]")
            self.load("files", files_home=path)
            self.window.resize(320, 700)
            opened = []
            self.host._open_url = lambda url: opened.append(url.toLocalFile()) or True

            def settled():
                for _ in range(150):
                    if not self.host.busy and not self.host.previewBusy:
                        break
                    QTest.qWait(20)
                self.assertFalse(self.host.busy)
                QTest.qWait(40)

            settled()
            self.click("fileEntry0")
            self.assertEqual(opened, [])
            self.click("filesOpen")
            settled()
            self.assertEqual(opened, [str(document)])
            self.assertIn("전달", self.host.openMessage)
            self.shortcut(Qt.Key.Key_O)
            settled()
            self.assertEqual(opened, [str(document)] * 2)
            self.click("fileEntry1")
            self.assertFalse(self.item("filesOpen").property("enabled"))
            self.assertFalse(self.host.openEntry(str(blocked)))
            self.click("fileEntry0")
            self.host._open_url = lambda url: False
            self.click("filesOpen")
            settled()
            self.assertIn("연결", self.host.openMessage)
            self.host._open_url = lambda url: opened.append(url.toLocalFile()) or True
            gate = Event()
            def delayed(*args):
                gate.wait(2)
                return validate_open(*args)
            with patch('apps.native.files_host.validate_open', side_effect=delayed):
                try:
                    self.assertTrue(self.host.openEntry(str(document)))
                    self.host.filterFiles("b.desktop", False)
                finally:
                    gate.set()
                settled()
            self.assertEqual(opened, [str(document)] * 2)
            self.host.filterFiles("", False)
            document.write_text("changed")
            self.click("fileEntry0")
            self.click("filesOpen")
            settled()
            self.assertEqual(opened, [str(document)] * 2)
            self.assertIn("새로고침", self.host.openMessage)
            self.assertFalse(self.warnings, self.warnings)

    def test_files_navigation_does_not_wait_for_cancelled_preview(self):
        from threading import Event
        from unittest.mock import patch

        started, release = Event(), Event()

        def slow_preview(path, expected, **kwargs):
            started.set()
            if not release.wait(15):
                raise RuntimeError("test preview was not released")
            return {"kind": "text", "text": "stale preview"}

        def wait_until(condition):
            for _ in range(150):
                if condition():
                    return
                QTest.qWait(20)
            self.assertTrue(condition(), "operation did not settle")

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            folder = path / "Folder"
            folder.mkdir()
            source = path / "a.txt"
            source.write_text("old", encoding="utf-8")
            target = folder / "b.txt"
            target.write_text("new", encoding="utf-8")
            self.load("files", files_home=path)
            self.window.resize(640, 700)
            wait_until(lambda: not self.host.busy)
            QTest.qWait(50)
            with patch("apps.native.files_host.load_preview", side_effect=slow_preview):
                try:
                    self.click("fileEntry1")
                    self.click("filesPreview")
                    self.assertTrue(started.wait(2))
                    QTest.keyClick(self.window, Qt.Key.Key_Escape)
                    wait_until(lambda: not self.host.preview)
                    self.assertTrue(self.host.previewBusy)

                    # The old decode is deliberately still blocked. Both
                    # navigation directions must complete without releasing it.
                    self.host.openDirectory(str(folder))
                    wait_until(lambda: not self.host.busy)
                    self.assertEqual(self.host.currentPath, str(folder))
                    self.assertEqual([r["name"] for r in self.host.rows], ["b.txt"])
                    self.assertTrue(self.host.canBack)
                    self.assertTrue(self.host.previewBusy)
                    self.assertFalse(self.host.requestPreview(str(target)))
                    self.host.goBack()
                    wait_until(lambda: not self.host.busy)
                    self.assertEqual(self.host.currentPath, tmp)
                    self.host.goForward()
                    wait_until(lambda: not self.host.busy)
                    self.assertEqual(self.host.currentPath, str(folder))
                    self.assertTrue(self.host.previewBusy)
                finally:
                    release.set()
                wait_until(lambda: not self.host.previewBusy)
                self.assertEqual(self.host.preview, {})

            # No stale payload leaks; a fresh preview uses the new snapshot.
            self.assertTrue(self.host.requestPreview(str(target)))
            wait_until(lambda: not self.host.previewBusy)
            self.assertEqual(self.host.preview["kind"], "text")
            self.assertEqual(self.host.preview["text"], "new")
            self.assertFalse(self.warnings, self.warnings)

    def test_files_navigation_search_grid_and_failed_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            (path / "Folder").mkdir()
            (path / "Folder" / "nested.txt").touch()
            (path / "한글.txt").write_text("data")
            (path / ".hidden").touch()
            self.load("files", files_home=path)
            self.window.resize(640, 700)

            def settled():
                for _ in range(100):
                    if not self.host.busy:
                        break
                    QTest.qWait(20)
                self.assertFalse(self.host.busy)
                QTest.qWait(40)

            settled()
            self.assertEqual(self.host.currentPath, tmp)
            self.assertEqual(self.item("filesListing").property("count"), 2)
            self.click("fileEntry0")
            settled()
            self.assertEqual(self.host.currentPath, str(path / "Folder"))
            self.click("filesBack")
            settled()
            self.assertEqual(self.host.currentPath, tmp)
            self.click("filesForward")
            settled()
            self.assertEqual(self.host.currentPath, str(path / "Folder"))
            self.click("filesUp")
            settled()
            self.click("filesHidden")
            self.assertEqual(self.item("filesListing").property("count"), 3)
            self.click("filesViewMode")
            self.assertTrue(self.window.property("gridMode"))
            self.shortcut(Qt.Key.Key_F)
            self.app.clipboard().setText("한글")
            self.shortcut(Qt.Key.Key_V)
            self.assertEqual(self.item("filesListing").property("count"), 1)
            self.click("fileEntry0")
            self.click("filesCopyPath")
            self.assertEqual(self.app.clipboard().text(), str(path / "한글.txt"))
            self.shortcut(Qt.Key.Key_L)
            self.app.clipboard().setText(str(path / "missing"))
            self.shortcut(Qt.Key.Key_V)
            QTest.keyClick(self.window, Qt.Key.Key_Return)
            settled()
            self.assertTrue(self.host.error)
            self.assertEqual(self.host.currentPath, tmp)
            self.assertEqual(self.item("filesListing").property("count"), 1)
            self.window.resize(320, 700)
            QTest.qWait(50)
            self.assertGreaterEqual(self.item("fileEntry0").width(), 48)
            self.assertFalse(self.warnings, self.warnings)

    def test_files_sort_keeps_selected_path_and_search(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            (path / "Folder").mkdir()
            (path / "a.txt").write_text("a")
            (path / "b.txt").write_text("bbbbbbbb")
            (path / "c.txt").write_text("cccc")
            os.utime(path / "a.txt", (100, 100))
            os.utime(path / "b.txt", (200, 200))
            os.utime(path / "c.txt", (300, 300))
            self.load("files", files_home=path)
            self.window.resize(640, 700)
            for _ in range(100):
                if not self.host.busy:
                    break
                QTest.qWait(20)
            self.assertFalse(self.host.busy)
            QTest.qWait(40)
            self.assertEqual(self.host.order, "name")
            self.click("fileEntry1")
            selected = str(path / "a.txt")
            self.assertEqual(self.window.property("selectedPath"), selected)
            self.click("filesSortSize")
            self.assertEqual(self.host.order, "size")
            self.assertEqual([row["name"] for row in self.host.rows], ["Folder", "b.txt", "c.txt", "a.txt"])
            self.assertEqual(self.window.property("selectedPath"), selected)
            self.click("filesCopyPath")
            self.assertEqual(self.app.clipboard().text(), selected)
            self.click("filesSortModified")
            self.assertEqual([row["name"] for row in self.host.rows], ["Folder", "c.txt", "b.txt", "a.txt"])
            self.assertEqual(self.window.property("selectedPath"), selected)
            self.click("filesViewMode")
            self.window.resize(320, 700)
            QTest.qWait(50)
            self.click("filesSortName")
            self.assertEqual(self.host.order, "name")
            self.assertEqual([row["name"] for row in self.host.rows], ["Folder", "a.txt", "b.txt", "c.txt"])
            self.shortcut(Qt.Key.Key_F)
            self.app.clipboard().setText(".txt")
            self.shortcut(Qt.Key.Key_V)
            self.click("filesSortSize")
            self.assertEqual([row["name"] for row in self.host.rows], ["b.txt", "c.txt", "a.txt"])
            self.assertFalse(self.host.sortFiles("invalid"))
            self.assertEqual(self.host.order, "size")
            self.assertFalse(self.warnings, self.warnings)

    def test_process_manager(self):
        calls = []
        def reader():
            calls.append(True)
            return {"rows": [{"pid": 42, "name": "Blender", "state": "S", "rssBytes": 1048576, "cpuPercent": 0.0},
                             {"pid": 43, "name": "Firefox", "state": "R", "rssBytes": 4096, "cpuPercent": 150.0}],
                    "skipped": 0, "limited": False}
        self.load("processes", process_reader=reader)
        for _ in range(50):
            if not self.host.busy:
                break
            QTest.qWait(20)
        self.assertFalse(self.host.busy)
        self.assertEqual(self.item("processList").property("count"), 2)
        self.assertEqual(self.host.rows[0]["pid"], 42)
        self.click("sortCpu")
        self.assertEqual(self.host.rows[0]["pid"], 43)
        self.assertEqual(self.host.order, "cpu")
        self.click("sortMemory")
        self.assertEqual(self.host.rows[0]["pid"], 42)
        self.item("processSearch").forceActiveFocus()
        for key in (Qt.Key.Key_B, Qt.Key.Key_L, Qt.Key.Key_E, Qt.Key.Key_N,
                    Qt.Key.Key_D, Qt.Key.Key_E, Qt.Key.Key_R):
            QTest.keyClick(self.window, key)
        QTest.qWait(30)
        self.assertEqual(self.item("processList").property("count"), 1)
        QTest.keyClick(self.window, Qt.Key.Key_Escape)
        QTest.qWait(30)
        self.assertEqual(self.item("processList").property("count"), 2)
        self.click("refreshProcesses")
        for _ in range(50):
            if not self.host.busy:
                break
            QTest.qWait(20)
        self.assertEqual(len(calls), 2)
        self.assertFalse(self.host.busy)
        self.assertEqual(self.warnings, [])

    def test_process_shutdown_waits_for_running_reader(self):
        from threading import Event, Thread
        started, release, finished = Event(), Event(), Event()
        def reader():
            started.set()
            release.wait(5)
            return {"rows": [], "skipped": 0, "limited": False}
        self.load("processes", process_reader=reader)
        try:
            self.assertTrue(started.wait(1))
            self.host.closeMonitor()
            def drain():
                self.host.wait_for_monitor()
                finished.set()
            worker = Thread(target=drain)
            worker.start()
            try:
                self.assertFalse(finished.wait(0.05))
            finally:
                release.set()
                worker.join(5)
            self.assertTrue(finished.is_set())
        finally:
            release.set()

    def test_process_live_refresh_and_failure(self):
        calls = []
        def reader():
            calls.append(True)
            if len(calls) >= 2:
                raise OSError("fixture failure")
            return {"rows": [], "skipped": 0, "limited": False}
        self.load("processes", process_reader=reader)
        for _ in range(50):
            if not self.host.busy:
                break
            QTest.qWait(20)
        self.assertFalse(self.window.property("liveRefresh"))
        self.click("liveRefresh")
        self.assertTrue(self.window.property("liveRefresh"))
        self.window.hide()
        QTest.qWait(2200)
        self.assertFalse(self.window.property("liveRunning"))
        self.assertEqual(len(calls), 1)
        self.window.show()
        QTest.qWait(30)
        self.host.refreshProcesses()
        for _ in range(50):
            if not self.host.busy:
                break
            QTest.qWait(20)
        self.assertTrue(self.host.failed)
        self.assertFalse(self.window.property("liveRefresh"))
        self.assertFalse(self.window.property("liveRunning"))
        self.assertEqual(self.warnings, [])

    def test_process_selection_survives_refresh_only_for_same_identity(self):
        from unittest.mock import patch

        row = {"pid": 42, "name": "Blender", "state": "S", "rssBytes": 8192,
               "cpuPercent": 0.0, "parentPid": 1, "threads": 4}
        other = dict(row, pid=43, name="Firefox", rssBytes=4096)
        state = {"rows": [row, other], "identities": {
            42: dict(row, uid=1000, startTicks=10, device=1, inode=42),
            43: dict(other, uid=1000, startTicks=11, device=1, inode=43)}}

        def reader():
            return dict(state, skipped=0, limited=False)

        def wait_for_snapshot():
            for _ in range(100):
                if not self.host.busy:
                    break
                QTest.qWait(20)
            self.assertFalse(self.host.busy)
            QTest.qWait(30)

        self.load("processes", process_reader=reader)
        self.window.resize(600, 900)
        wait_for_snapshot()
        self.click("processRow42")
        self.assertEqual(self.window.property("selectedPid"), 42)
        old_token = self.window.property("selectedToken")

        # CPU/RSS changes and reordering do not identify a different process.
        state["rows"] = [dict(row, rssBytes=1024, cpuPercent=30.0), other]
        self.host.refreshProcesses()
        wait_for_snapshot()
        self.assertEqual(self.host.rows[0]["pid"], 43)
        self.assertEqual(self.window.property("selectedPid"), 42)
        self.assertTrue(self.item("processRow42").property("highlighted"))
        fresh_token = self.window.property("selectedToken")
        self.assertNotEqual(fresh_token, old_token)
        self.assertEqual(fresh_token, self.host.rows[1]["selectionToken"])
        with patch("apps.native.process_host.StopRequest.prepare") as prepare:
            self.assertFalse(self.host.prepareStop(42, old_token))
            prepare.assert_not_called()

        # PID reuse, even with the same name, must never inherit selection.
        state["identities"] = dict(state["identities"])
        state["identities"][42] = dict(state["identities"][42], startTicks=99)
        self.host.refreshProcesses()
        wait_for_snapshot()
        self.assertEqual(self.window.property("selectedPid"), -1)
        self.assertEqual(self.window.property("selectedToken"), "")
        self.assertFalse(self.item("stopProcess").property("enabled"))
        self.assertFalse(self.item("selectedGpuDetail").property("enabled"))

        self.click("processRow42")
        self.assertEqual(self.window.property("selectedPid"), 42)
        self.host.searchProcesses("Firefox")
        QTest.qWait(30)
        self.assertEqual(self.window.property("selectedPid"), -1)
        self.host.searchProcesses("")
        QTest.qWait(30)
        self.assertEqual(self.window.property("selectedPid"), -1)
        self.click("processRow42")
        self.assertEqual(self.window.property("selectedPid"), 42)
        state["rows"] = [other]
        state["identities"] = {43: state["identities"][43]}
        self.host.refreshProcesses()
        wait_for_snapshot()
        self.assertEqual(self.window.property("selectedPid"), -1)
        self.assertEqual(self.warnings, [])

    def test_process_keyboard_selection_and_sort_continuity(self):
        from unittest.mock import patch

        rows = [
            {"pid": 42, "name": "Blender", "state": "S", "rssBytes": 8192,
             "cpuPercent": 0.0, "parentPid": 1, "threads": 4},
            {"pid": 43, "name": "Firefox", "state": "R", "rssBytes": 4096,
             "cpuPercent": 100.0, "parentPid": 1, "threads": 2},
        ]
        identities = {row["pid"]: dict(row, uid=1000, startTicks=row["pid"],
                                      device=1, inode=row["pid"]) for row in rows}

        def reader():
            return {"rows": rows, "identities": identities, "skipped": 0, "limited": False}

        self.load("processes", process_reader=reader)
        self.window.resize(600, 900)
        for _ in range(100):
            if not self.host.busy:
                break
            QTest.qWait(20)
        self.assertFalse(self.host.busy)
        QTest.qWait(30)
        listing = self.item("processList")
        self.item("processSearch").forceActiveFocus()
        QTest.keyClick(self.window, Qt.Key.Key_Down)
        QTest.qWait(30)
        self.assertTrue(listing.property("activeFocus"))
        self.assertEqual(listing.property("currentIndex"), 0)
        self.assertEqual(self.window.property("selectedPid"), -1)

        QTest.keyClick(self.window, Qt.Key.Key_Down)
        QTest.qWait(30)
        self.assertEqual(listing.property("currentIndex"), 1)
        self.assertEqual(self.window.property("selectedPid"), -1)
        QTest.keyClick(self.window, Qt.Key.Key_Return)
        QTest.qWait(30)
        self.assertEqual(self.window.property("selectedPid"), 43)
        self.assertTrue(self.item("processRow43").property("highlighted"))
        original_token = self.window.property("selectedToken")
        self.click("sortCpu")
        self.assertEqual(self.host.rows[0]["pid"], 43)
        self.assertEqual(self.window.property("selectedPid"), 43)
        self.assertEqual(self.window.property("selectedToken"), self.host.rows[0]["selectionToken"])
        self.assertNotEqual(original_token, self.window.property("selectedToken"))
        self.assertTrue(self.item("processRow43").property("highlighted"))

        with patch("apps.native.process_host.StopRequest.prepare") as prepare:
            self.assertFalse(self.host.prepareStop(43, original_token))
            self.item("processSearch").forceActiveFocus()
            QTest.keyClick(self.window, Qt.Key.Key_Down)
            QTest.keyClick(self.window, Qt.Key.Key_Down)
            QTest.keyClick(self.window, Qt.Key.Key_Space)
            QTest.qWait(30)
            self.assertEqual(self.window.property("selectedPid"), 42)
            prepare.assert_not_called()
        self.assertEqual(self.warnings, [])

    def test_process_name_pid_sort_and_exact_search(self):
        rows = [
            {"pid": 42, "name": "Zulu Render", "state": "S", "rssBytes": 8192,
             "cpuPercent": 1.0, "parentPid": 1, "threads": 4},
            {"pid": 142, "name": "Alpha Render", "state": "R", "rssBytes": 4096,
             "cpuPercent": 100.0, "parentPid": 1, "threads": 2},
            {"pid": 7, "name": "Worker", "state": "S", "rssBytes": 1024,
             "cpuPercent": None, "parentPid": 1, "threads": 1},
        ]
        identities = {row["pid"]: dict(row, uid=1000, startTicks=row["pid"],
                                      device=1, inode=row["pid"]) for row in rows}
        self.load("processes", process_reader=lambda: {
            "rows": rows, "identities": identities, "skipped": 0, "limited": False})
        self.window.resize(320, 900)
        for _ in range(100):
            if not self.host.busy:
                break
            QTest.qWait(20)
        self.assertFalse(self.host.busy)
        QTest.qWait(30)
        grid = self.item("processSortGrid")
        self.assertEqual(grid.property("columns"), 2)
        for name in ("sortMemory", "sortCpu", "sortName", "sortPid"):
            item = self.item(name)
            self.assertGreaterEqual(item.width(), 48)
            self.assertGreaterEqual(item.height(), 48)
            self.assertLessEqual(item.x() + item.width(), grid.width() + 1)
        self.click("sortName")
        self.assertEqual([row["pid"] for row in self.host.rows], [142, 7, 42])
        self.assertEqual(self.host.order, "name")
        self.click("processRow142")
        self.assertEqual(self.window.property("selectedPid"), 142)
        old_token = self.window.property("selectedToken")
        self.item("sortPid").forceActiveFocus()
        QTest.keyClick(self.window, Qt.Key.Key_Return)
        QTest.qWait(30)
        self.assertEqual([row["pid"] for row in self.host.rows], [7, 42, 142])
        self.assertEqual(self.host.order, "pid")
        self.assertEqual(self.window.property("selectedPid"), 142)
        self.assertNotEqual(old_token, self.window.property("selectedToken"))
        self.assertEqual(self.window.property("selectedToken"), self.host.rows[2]["selectionToken"])
        self.window.resize(640, 900)
        QTest.qWait(50)
        self.assertEqual(grid.property("columns"), 4)
        field = self.item("processSearch")
        field.setProperty("text", "render PID:42")
        QTest.qWait(30)
        self.assertEqual([row["pid"] for row in self.host.rows], [42])
        self.assertEqual(self.window.property("selectedPid"), -1)
        self.host.sortProcesses("unknown")
        self.assertEqual(self.host.order, "pid")
        self.assertEqual(self.warnings, [])

    def test_process_sort_clears_selection_outside_visible_limit(self):
        rows = [{"pid": pid, "name": "worker", "state": "S", "rssBytes": pid,
                 "cpuPercent": float(1000 - pid), "parentPid": 1, "threads": 1}
                for pid in range(2, 515)]
        identities = {row["pid"]: dict(row, uid=1000, startTicks=row["pid"],
                                      device=1, inode=row["pid"]) for row in rows}

        def reader():
            return {"rows": rows, "identities": identities, "skipped": 0, "limited": False}

        self.load("processes", process_reader=reader)
        self.window.resize(600, 900)
        for _ in range(100):
            if not self.host.busy:
                break
            QTest.qWait(20)
        self.assertFalse(self.host.busy)
        QTest.qWait(30)
        self.click("processRow514")
        self.assertEqual(self.window.property("selectedPid"), 514)
        self.click("sortCpu")
        self.assertEqual(len(self.host.rows), 512)
        self.assertNotIn(514, [row["pid"] for row in self.host.rows])
        self.assertEqual(self.window.property("selectedPid"), -1)
        self.assertFalse(self.item("stopProcess").property("enabled"))
        self.click("sortMemory")
        self.assertEqual(self.window.property("selectedPid"), -1)
        self.assertEqual(self.warnings, [])

    def test_process_selection_clears_on_refresh_failure(self):
        row = {"pid": 42, "name": "Blender", "state": "S", "rssBytes": 8192,
               "cpuPercent": 0.0, "parentPid": 1, "threads": 4}
        calls = []

        def reader():
            calls.append(True)
            if len(calls) > 1:
                raise OSError("fixture failure")
            return {"rows": [row], "identities": {
                42: dict(row, uid=1000, startTicks=10, device=1, inode=42)},
                "skipped": 0, "limited": False}

        self.load("processes", process_reader=reader)
        self.window.resize(600, 900)
        for _ in range(100):
            if not self.host.busy:
                break
            QTest.qWait(20)
        self.assertFalse(self.host.busy)
        QTest.qWait(30)
        self.click("processRow42")
        self.assertEqual(self.window.property("selectedPid"), 42)
        self.host.refreshProcesses()
        for _ in range(100):
            if not self.host.busy:
                break
            QTest.qWait(20)
        self.assertTrue(self.host.failed)
        self.assertEqual(self.window.property("selectedPid"), -1)
        self.assertEqual(self.window.property("selectedToken"), "")
        self.assertFalse(self.item("stopProcess").property("enabled"))
        self.assertFalse(self.item("selectedGpuDetail").property("enabled"))
        self.assertEqual(self.warnings, [])

    def test_process_resource_view(self):
        def reader():
            return {"rows": [], "skipped": 0, "limited": False,
                    "resources": {"cpuPercent": 20.0,
                                  "memory": {"totalBytes": 2**30, "usedBytes": 2**29, "percent": 50.0},
                                  "gpu": {"status": "ok", "devices": [
                                      {"card": "card0", "vendor": "0x1002", "device": "0x1234",
                                       "busyPercent": 0, "vramUsedBytes": 0, "vramTotalBytes": 2**30}]} }}
        self.load("processes", process_reader=reader)
        for _ in range(50):
            if not self.host.busy:
                break
            QTest.qWait(20)
        self.assertFalse(self.host.busy)
        self.assertEqual(self.host.resources["cpuPercent"], 20.0)
        self.assertEqual(self.host.resourceHistory[-1]["memory"], 50.0)
        self.click("openResources")
        QTest.qWait(50)
        # Popup is a QObject rather than a QQuickWindow; find by QObject.
        from PySide6.QtCore import QObject
        dialog = self.window.findChild(QObject, "resourceDialog")
        self.assertIsNotNone(dialog)
        self.assertTrue(dialog.property("visible"))
        QTest.keyClick(self.window, Qt.Key.Key_Escape)
        QTest.qWait(50)
        self.assertFalse(dialog.property("visible"))
        self.assertEqual(self.warnings, [])

    def test_process_tree_view_and_context_stop_guard(self):
        from unittest.mock import patch
        rows = [{"pid": 42, "parentPid": 1, "name": "parent", "rssBytes": 4096,
                 "cpuPercent": 1.0, "state": "S", "threads": 1},
                {"pid": 43, "parentPid": 42, "name": "Blender", "rssBytes": 8192,
                 "cpuPercent": 10.0, "state": "S", "threads": 4}]
        identities = {row["pid"]: dict(row, uid=1000, startTicks=row["pid"], device=1, inode=row["pid"])
                      for row in rows}
        def reader():
            return {"rows": rows, "identities": identities, "skipped": 0, "limited": False}
        self.load("processes", process_reader=reader)
        for _ in range(50):
            if not self.host.busy:
                break
            QTest.qWait(20)
        self.assertFalse(self.host.busy)
        self.assertEqual(self.host.rows[0]["pid"], 43)
        token = self.host.rows[0]["selectionToken"]
        self.click("toggleProcessTree")
        self.assertTrue(self.host.treeMode)
        self.assertEqual([(r["pid"], r["treeDepth"]) for r in self.host.rows], [(42, 0), (43, 1)])
        self.click("branchToggle42")
        self.assertEqual([r["pid"] for r in self.host.rows], [42])
        self.assertTrue(self.host.rows[0]["treeCollapsed"])
        self.click("expandAllBranches")
        self.assertEqual([r["pid"] for r in self.host.rows], [42, 43])
        with patch("apps.native.process_host.StopRequest.prepare") as prepare:
            self.assertFalse(self.host.prepareStop(43, token))
            self.host.searchProcesses("Blender")
            QTest.qWait(50)
            self.assertEqual(self.item("processList").property("count"), 2)
            parent = self.host.rows[0]
            self.assertTrue(parent["contextOnly"])
            self.assertFalse(parent["stopAllowed"])
            self.assertFalse(self.host.prepareStop(42, parent["selectionToken"]))
            prepare.assert_not_called()
        self.click("toggleProcessTree")
        self.assertFalse(self.host.treeMode)
        self.assertEqual([r["pid"] for r in self.host.rows], [43])
        self.assertEqual(self.warnings, [])

    def test_process_gpu_detail_selection_guard(self):
        from unittest.mock import patch
        row = {"pid": 42, "name": "worker", "state": "S", "rssBytes": 4096,
               "cpuPercent": 0.0, "parentPid": 1, "threads": 1}
        identity = dict(row, uid=1000, startTicks=1, device=1, inode=2)
        def reader():
            return {"rows": [row], "identities": {42: identity}, "skipped": 0, "limited": False}
        self.load("processes", process_reader=reader)
        for _ in range(50):
            if not self.host.busy:
                break
            QTest.qWait(20)
        token = self.host.rows[0]["selectionToken"]
        detail = {"pid": 42, "name": "worker", "status": "ok", "clients": [
            {"driver": "xe", "pci": "0000:01:00.0", "engines": [{"name": "rcs", "percent": 25.0}],
             "memory": [{"region": "vram0", "bytes": 1048576}]}]}
        with patch("apps.native.process_host.os.getuid", return_value=1000), \
                patch("apps.native.process_host.os.geteuid", return_value=1000), \
                patch("apps.native.process_host.sample_client_gpu", return_value=detail) as read_gpu:
            self.assertFalse(self.host.refreshProcessGpu(42, "stale"))
            self.assertFalse(self.host.refreshProcessGpu(43, token))
            self.assertTrue(self.host.refreshProcessGpu(42, token))
            for _ in range(100):
                if not self.host.busy:
                    break
                QTest.qWait(20)
            self.assertEqual(self.host.resources["processGpu"], detail)
            read_gpu.assert_called_once_with(identity)
            self.assertFalse(self.host.refreshProcessGpu(42, token))
        self.click("openResources")
        QTest.qWait(50)
        QTest.keyClick(self.window, Qt.Key.Key_Escape)
        QTest.qWait(50)
        self.host.refreshProcesses()
        for _ in range(50):
            if not self.host.busy:
                break
            QTest.qWait(20)
        self.assertNotIn("processGpu", self.host.resources)
        self.assertEqual(self.warnings, [])

    def test_process_nvidia_explicit_only(self):
        from unittest.mock import patch
        row = {"pid": 42, "name": "worker", "state": "S", "rssBytes": 4096,
               "cpuPercent": 0.0, "parentPid": 1, "threads": 1}
        identity = dict(row, uid=1000, startTicks=1, device=1, inode=2)
        def reader():
            return {"rows": [row], "identities": {42: identity}, "skipped": 0, "limited": False,
                    "resources": {"gpu": {"status": "ok", "devices": [{"vendor": "0x10de", "card": "card0"}]}}}
        self.load("processes", process_reader=reader)
        for _ in range(50):
            if not self.host.busy:
                break
            QTest.qWait(20)
        with patch("apps.native.process_host.os.getuid", return_value=1000), \
                patch("apps.native.process_host.os.geteuid", return_value=1000), \
                patch("apps.native.process_host.sample_client_gpu", side_effect=lambda _: {"pid": 42, "name": "worker", "status": "empty", "clients": []}), \
                patch("apps.native.process_host.sample_nvidia_process", return_value={"status": "ok", "devices": []}) as read_gpu:
            token = self.host.rows[0]["selectionToken"]
            self.assertFalse(self.host.refreshProcessNvidia(42, "stale"))
            self.assertTrue(self.host.refreshProcessGpu(42, token))
            for _ in range(100):
                if not self.host.busy:
                    break
                QTest.qWait(20)
            read_gpu.assert_not_called()
            self.assertTrue(self.host.refreshProcessNvidia(42, self.host.rows[0]["selectionToken"]))
            for _ in range(100):
                if not self.host.busy:
                    break
                QTest.qWait(20)
            read_gpu.assert_called_once_with(identity)
            self.assertEqual(self.host.resources["processGpu"]["nvidia"]["status"], "ok")
            self.host.refreshProcesses()
            for _ in range(100):
                if not self.host.busy:
                    break
                QTest.qWait(20)
            self.assertNotIn("processGpu", self.host.resources)
            self.assertEqual(read_gpu.call_count, 1)
        self.assertEqual(self.warnings, [])

    def test_intel_resource_detail_button(self):
        calls = []
        def reader():
            calls.append(True)
            return {"rows": [], "skipped": 0, "limited": False,
                    "resources": {"gpu": {"status": "ok", "devices": [
                        {"card": "card0", "vendor": "0x8086", "intelSampled": len(calls) > 1,
                         "engines": [{"name": "rcs0", "percent": 0.0}] if len(calls) > 1 else [],
                         "vramUsedBytes": None, "vramTotalBytes": 1048576}]}}}
        self.load("processes", process_reader=reader)
        for _ in range(100):
            if not self.host.busy:
                break
            QTest.qWait(20)
        self.click("openResources")
        QTest.qWait(50)
        button = self.item("refreshIntel")
        self.assertTrue(button.property("visible"))
        self.host.refreshIntel()
        for _ in range(100):
            if not self.host.busy:
                break
            QTest.qWait(20)
        self.assertEqual(len(calls), 2)
        self.assertEqual(self.host.resources["gpu"]["devices"][0]["engines"][0]["percent"], 0.0)
        self.assertIsNone(self.host.resources["gpu"]["devices"][0]["vramUsedBytes"])
        QTest.keyClick(self.window, Qt.Key.Key_Escape)
        self.assertEqual(self.warnings, [])

    def test_process_stop_requires_fresh_selection(self):
        from unittest.mock import Mock, patch
        row = {"pid": 42, "name": "Blender", "state": "S", "rssBytes": 4096,
               "cpuPercent": 0.0, "parentPid": 5, "threads": 4}
        identity = dict(row, uid=1000, startTicks=1, device=1, inode=1)
        def reader():
            return {"rows": [row], "identities": {42: identity}, "skipped": 0, "limited": False}
        self.load("processes", process_reader=reader)
        for _ in range(50):
            if not self.host.busy:
                break
            QTest.qWait(20)
        self.assertFalse(self.host.busy)
        token = self.host.rows[0]["selectionToken"]
        request = Mock()
        request.confirm.return_value = "sent"
        with patch("apps.native.process_host.StopRequest.prepare", return_value=request) as prepare:
            self.assertFalse(self.host.prepareStop(42, "stale"))
            prepare.assert_not_called()
            self.assertTrue(self.host.prepareStop(42, token))
            self.assertTrue(self.host.stopPending)
            self.host.refreshProcesses()
            self.assertFalse(self.host.busy)
            self.host.cancelStop()
            request.cancel.assert_called_once()
            request.confirm.assert_not_called()
            self.assertTrue(self.host.prepareStop(42, token))
            self.host.confirmStop()
            request.confirm.assert_called_once()
            self.host.confirmStop()
            request.confirm.assert_called_once()
            self.assertIn("신호를 전달", self.host.stopMessage)
            self.assertFalse(self.host.prepareStop(42, token))
            self.assertFalse(self.host.prepareStop(42, self.host.rows[0]["selectionToken"]))
            self.assertEqual(prepare.call_count, 2)
        self.assertEqual(self.warnings, [])

    def test_calculator_adapts_to_landscape_without_resetting_input(self):
        self.load("calculator")
        field = self.item("expression")
        keypad = self.item("calculatorKeypad")
        display = self.item("calculatorDisplay")
        self.assertGreaterEqual(keypad.mapToScene(keypad.boundingRect().topLeft()).y(),
                                display.mapToScene(display.boundingRect().bottomLeft()).y())
        field.forceActiveFocus()
        QTest.keyClick(self.window, Qt.Key.Key_7)
        QTest.keyClick(self.window, Qt.Key.Key_Plus)
        self.window.resize(720, 460)
        QTest.qWait(100)
        self.assertTrue(self.window.property("wideLayout"))
        self.assertGreaterEqual(keypad.mapToScene(keypad.boundingRect().topLeft()).x(),
                                display.mapToScene(display.boundingRect().topRight()).x())
        self.assertEqual(field.property("text"), "7+")
        self.click("key2")
        self.click("key=")
        self.assertEqual(self.item("result").property("text"), "9")
        self.window.resize(320, 700)
        QTest.qWait(100)
        self.assertFalse(self.window.property("wideLayout"))
        self.assertGreaterEqual(keypad.mapToScene(keypad.boundingRect().topLeft()).y(),
                                display.mapToScene(display.boundingRect().bottomLeft()).y())
        self.assertEqual(field.property("text"), "7+2")
        self.assertEqual(self.item("result").property("text"), "9")
        self.assertFalse(self.warnings, self.warnings)

    def test_calculator_history_dialog_is_created_only_while_in_use(self):
        self.load("calculator")
        loader = self.item("calculatorHistoryLoader")
        self.assertFalse(loader.property("active"))
        field = self.item("expression")
        field.forceActiveFocus()
        QTest.keyClick(self.window, Qt.Key.Key_7)
        QTest.keyClick(self.window, Qt.Key.Key_Return)
        QTest.qWait(30)
        self.assertFalse(loader.property("active"))
        self.assertEqual(len(self.host.calculationHistory), 1)
        self.click("openCalculationHistory")
        self.assertTrue(loader.property("active"))
        self.click("historyCopy0")
        self.assertEqual(self.app.clipboard().text(), "7")
        self.click("closeCalculationHistory")
        QTest.qWait(150)
        self.assertFalse(loader.property("active"))
        self.assertTrue(self.item("openCalculationHistory").hasActiveFocus())
        self.click("openCalculationHistory")
        self.click("historyAnswer0")
        QTest.qWait(150)
        self.assertFalse(loader.property("active"))
        self.assertTrue(field.hasActiveFocus())
        self.assertEqual(field.property("text"), "7")
        self.assertEqual(len(self.host.calculationHistory), 1)
        self.assertFalse(self.warnings, self.warnings)

    def test_calculator(self):
        self.load("calculator")
        field = self.item("expression")
        field.forceActiveFocus()
        for key in (Qt.Key.Key_0, Qt.Key.Key_Period, Qt.Key.Key_1, Qt.Key.Key_Plus,
                    Qt.Key.Key_0, Qt.Key.Key_Period, Qt.Key.Key_2):
            QTest.keyClick(self.window, key)
        self.assertEqual(field.property("text"), "0.1+0.2")
        QTest.keyClick(self.window, Qt.Key.Key_Return)
        QTest.qWait(30)
        self.assertEqual(self.item("result").property("text"), "0.3")
        self.assertFalse(self.item("assistantCard").property("visible"))
        self.assertFalse(self.item("copyFeedback").property("visible"))
        self.click("copy")
        self.assertEqual(self.app.clipboard().text(), "0.3")
        self.assertEqual(self.item("copyFeedback").property("text"), "복사했습니다")
        QTest.qWait(2200)
        self.assertFalse(self.item("copyFeedback").property("visible"))
        self.assertFalse(self.host.copyText(""))
        self.assertFalse(self.host.copyText("x" * 257))
        self.assertEqual(self.app.clipboard().text(), "0.3")
        field.setProperty("text", "")
        self.click("key7")
        self.click("key+")
        self.click("key2")
        self.click("key=")
        self.assertEqual(self.item("result").property("text"), "9")
        field.setProperty("text", "1/0")
        field.forceActiveFocus()
        QTest.keyClick(self.window, Qt.Key.Key_Return)
        QTest.qWait(30)
        self.assertTrue(self.item("error").property("text"))
        self.assertFalse(self.item("copy").property("enabled"))
        self.assertFalse(self.warnings, self.warnings)

    def test_calculator_grouped_input_keyboard_result_and_history(self):
        self.load("calculator")
        field = self.item("expression")
        field.forceActiveFocus()
        self.app.clipboard().setText("1,920 × 1,080")
        QTest.keyClick(self.window, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(field.property("text"), "1,920 × 1,080")
        QTest.keyClick(self.window, Qt.Key.Key_Return)
        QTest.qWait(30)
        self.assertEqual(self.item("result").property("text"), "2073600")
        self.assertEqual(self.host.calculationHistory[0]["expression"], "1,920 × 1,080")
        self.click("copy")
        self.assertEqual(self.app.clipboard().text(), "2073600")
        field.setProperty("text", "1,2")
        field.forceActiveFocus()
        QTest.keyClick(self.window, Qt.Key.Key_Return)
        QTest.qWait(30)
        self.assertTrue(self.item("error").property("text"))
        self.assertFalse(self.item("copy").property("enabled"))
        self.assertEqual(len(self.host.calculationHistory), 1)
        self.assertFalse(self.warnings, self.warnings)

    def test_calculator_percent_key_and_keyboard(self):
        self.load("calculator")
        field = self.item("expression")
        field.setProperty("text", "200×10")
        field.setProperty("cursorPosition", 6)
        self.click("key%")
        self.assertEqual(field.property("text"), "200×10%")
        self.click("key=")
        self.assertEqual(self.item("result").property("text"), "20")
        self.click("copy")
        self.assertEqual(self.app.clipboard().text(), "20")

        field.setProperty("text", "25")
        field.setProperty("cursorPosition", 2)
        field.forceActiveFocus()
        QTest.keyClick(self.window, Qt.Key.Key_Percent)
        QTest.keyClick(self.window, Qt.Key.Key_Return)
        QTest.qWait(30)
        self.assertEqual(field.property("text"), "25%")
        self.assertEqual(self.item("result").property("text"), "0.25")
        self.assertFalse(self.warnings, self.warnings)

    def test_calculator_continues_result_with_touch_and_keyboard(self):
        self.load("calculator")
        field = self.item("expression")
        field.setProperty("text", "2+3")
        field.setProperty("cursorPosition", 3)
        self.click("key=")
        self.assertEqual(self.item("result").property("text"), "5")
        self.click("key×")
        self.assertEqual(field.property("text"), "5×")
        self.assertEqual(self.item("result").property("text"), "—")
        self.click("key4")
        self.click("key=")
        self.assertEqual(self.item("result").property("text"), "20")
        field.forceActiveFocus()
        field.setProperty("cursorPosition", len(field.property("text")))
        QTest.keyClick(self.window, Qt.Key.Key_Minus)
        self.assertEqual(field.property("text"), "20-")
        QTest.keyClick(self.window, Qt.Key.Key_3)
        QTest.keyClick(self.window, Qt.Key.Key_Return)
        QTest.qWait(30)
        self.assertEqual(self.item("result").property("text"), "17")
        self.assertEqual([row["answer"] for row in self.host.calculationHistory],
                         ["17", "20", "5"])
        # Continuing from a result must leave the field following the host:
        # an entry reused from the history replaces what the field shows.
        self.click("openCalculationHistory")
        self.click("historyExpression2")
        QTest.qWait(150)
        self.assertEqual(field.property("text"), "2+3")
        self.click("key=")
        self.assertEqual(self.item("result").property("text"), "5")
        self.click("useCalculatorResult")
        self.assertEqual(field.property("text"), "5")
        # Re-evaluating 2+3 moved it to the top; 20-3 is next.
        self.click("openCalculationHistory")
        self.click("historyExpression1")
        QTest.qWait(150)
        self.assertEqual(field.property("text"), "20-3")
        self.assertFalse(self.warnings, self.warnings)

    def test_calculator_continuation_keeps_explicit_expression_edits(self):
        self.load("calculator")
        field = self.item("expression")
        field.setProperty("text", "2+3")
        field.setProperty("cursorPosition", 3)
        self.host.evaluateCalculator()
        field.forceActiveFocus()
        field.setProperty("cursorPosition", 1)
        QTest.keyClick(self.window, Qt.Key.Key_Minus)
        self.assertEqual(field.property("text"), "2-+3")

        field.setProperty("text", "2+3")
        self.host.evaluateCalculator()
        field.setProperty("cursorPosition", 3)
        QTest.keyClick(self.window, Qt.Key.Key_Left, Qt.KeyboardModifier.ShiftModifier)
        QTest.keyClick(self.window, Qt.Key.Key_4)
        self.assertEqual(field.property("text"), "2+4")
        self.host.evaluateCalculator()
        QTest.keyClick(self.window, Qt.Key.Key_Percent)
        self.assertEqual(field.property("text"), "2+4%")
        self.assertFalse(self.warnings, self.warnings)

    def test_calculator_history_reuse_and_clear(self):
        self.load("calculator")
        field = self.item("expression")
        self.app.clipboard().setText("unchanged")
        field.setProperty("text", "7*6")
        self.host.evaluateCalculator()
        field.setProperty("text", "2+3")
        self.host.evaluateCalculator()
        field.setProperty("text", "1/0")
        self.host.evaluateCalculator()
        self.assertEqual(len(self.host.calculationHistory), 2)
        self.click("openCalculationHistory")
        self.click("historyAnswer0")
        QTest.qWait(150)
        self.assertEqual(field.property("text"), "5")
        self.assertTrue(field.hasActiveFocus())
        self.assertEqual(self.item("result").property("text"), "—")
        self.assertEqual(self.app.clipboard().text(), "unchanged")
        self.click("openCalculationHistory")
        self.click("historyExpression1")
        self.assertEqual(field.property("text"), "7*6")
        self.host.evaluateCalculator()
        self.click("openCalculationHistory")
        self.click("clearCalculationHistory")
        self.click("cancelButton")
        self.assertEqual(len(self.host.calculationHistory), 2)
        self.click("clearCalculationHistory")
        self.click("confirmButton")
        self.assertEqual(self.host.calculationHistory, [])
        self.click("closeCalculationHistory")
        QTest.qWait(150)
        self.assertEqual(field.property("text"), "7*6")
        self.assertEqual(self.item("result").property("text"), "42")
        self.assertTrue(self.item("openCalculationHistory").hasActiveFocus())
        QTest.keyClick(self.window, Qt.Key.Key_Space)
        QTest.qWait(150)
        self.assertTrue(self.item("closeCalculationHistory").hasActiveFocus())
        QTest.keyClick(self.window, Qt.Key.Key_Escape)
        QTest.qWait(150)
        self.assertTrue(self.item("openCalculationHistory").hasActiveFocus())
        self.assertFalse(self.warnings, self.warnings)

    def test_calculator_history_copy_keeps_current_input_and_history(self):
        self.load("calculator")
        field = self.item("expression")
        field.setProperty("text", "7*6")
        self.host.evaluateCalculator()
        field.setProperty("text", "2+3")
        self.host.evaluateCalculator()
        field.setProperty("text", "1/0")
        self.host.evaluateCalculator()
        before = self.host.calculationHistory
        error = self.item("error").property("text")
        self.app.clipboard().setText("unchanged")
        self.click("openCalculationHistory")
        self.assertEqual(self.app.clipboard().text(), "unchanged")
        self.click("historyCopy1")
        self.assertEqual(self.app.clipboard().text(), "42")
        self.assertEqual(self.item("historyCopyFeedback").property("text"), "결과를 복사했습니다")
        self.assertTrue(self.item("closeCalculationHistory").property("visible"))
        first = self.item("historyCopy0")
        first.forceActiveFocus()
        QTest.keyClick(self.window, Qt.Key.Key_Return)
        QTest.qWait(30)
        self.assertEqual(self.app.clipboard().text(), "5")
        self.assertEqual(self.host.calculationHistory, before)
        self.click("closeCalculationHistory")
        self.assertEqual(field.property("text"), "1/0")
        self.assertEqual(self.item("error").property("text"), error)
        self.click("openCalculationHistory")
        self.assertFalse(self.item("historyCopyFeedback").property("visible"))
        self.assertFalse(self.warnings, self.warnings)

    def test_ai_calculator(self):
        self.load("calculator", ai_demo=True)
        self.window.resize(390, 1100)
        QTest.qWait(80)
        self.assertTrue(self.item("assistantCard").property("visible"))
        field = self.item("expression")
        field.setProperty("text", "12+1")
        self.click("toggleAssistant")
        hello = self.host.intent_hello()
        scope = hello["sessionId"]
        revision = self.host.intent_observe(scope)["revision"]
        self.host.intent_prepare(scope, revision, "calculator.preview", {"expression":"5*6"})
        QTest.qWait(80)
        self.assertEqual(field.property("text"), "12+1")
        self.assertEqual(self.item("proposalText").property("text"), "5*6 = 30")
        self.click("acceptProposal")
        self.assertEqual(field.property("text"), "5*6")
        self.assertEqual(self.item("result").property("text"), "30")
        self.host.intent_prepare(scope, self.host.intent_observe(scope)["revision"],
                                 "calculator.preview", {"expression":"8*8"})
        QTest.qWait(50)
        self.click("rejectProposal")
        self.assertEqual(field.property("text"), "5*6")
        self.host.intent_prepare(scope, self.host.intent_observe(scope)["revision"],
                                 "calculator.preview", {"expression":"7*7"})
        field.setProperty("text", "3+4")
        QTest.qWait(50)
        self.assertFalse(self.item("proposalText").property("visible"))
        self.click("toggleAssistant")
        self.assertFalse(self.host.assistant["active"])
        self.assertFalse(self.warnings, self.warnings)

    def test_note_management_keeps_editor_space_and_protects_draft(self):
        self.load("notes")
        self.click("newNote")
        self.assertFalse(self.item("manageNote").property("visible"))
        body = self.item("noteBody")
        body.setProperty("text", "원본")
        self.click("saveNote")
        note_id = self.window.property("noteId")
        viewport = self.item("noteEditorViewport")
        original_height = viewport.height()
        self.assertGreater(original_height, 0)
        self.click("manageNote")
        self.assertEqual(viewport.height(), original_height)
        self.assertTrue(self.item("pinNote").property("enabled"))
        self.assertTrue(self.item("exportNoteDocument").property("enabled"))
        self.assertTrue(self.item("moveTrash").property("enabled"))
        self.assertTrue(self.item("cancelButton").property("activeFocus"))
        QTest.keyClick(self.window, Qt.Key.Key_N, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(self.window.property("noteId"), note_id)
        QTest.keyClick(self.window, Qt.Key.Key_Escape)
        QTest.qWait(80)
        self.assertTrue(self.item("manageNote").property("activeFocus"))
        self.assertEqual(body.property("text"), "원본")
        body.setProperty("text", "미저장")
        self.click("manageNote")
        for name in ("editNoteTags", "pinNote", "exportNoteDocument", "moveTrash"):
            self.assertFalse(self.item(name).property("enabled"), name)
        self.click("cancelButton")
        self.assertTrue(self.window.property("dirty"))
        self.assertEqual(body.property("text"), "미저장")
        self.click("discardNote")
        self.click("manageNote")
        self.click("moveTrash")
        QTest.qWait(80)
        self.click("cancelButton")
        self.assertFalse(self.window.property("noteTrashed"))
        self.assertEqual(self.host.readNote(note_id)["value"]["body"], "원본")
        self.assertFalse(self.warnings, self.warnings)

    def test_notes(self):
        self.load("notes")
        self.assertFalse(hasattr(self.host, "intent_prepare"))
        self.click("newNote")
        title = self.item("noteTitle")
        body = self.item("noteBody")
        title.setProperty("text", "프로젝트")
        body.setProperty("text", "작업 초안")
        self.assertTrue(self.window.property("dirty"))
        self.window.resize(840, 700)
        QTest.qWait(50)
        self.assertEqual(body.property("text"), "작업 초안")
        self.window.resize(320, 700)
        QTest.qWait(50)
        self.assertEqual(body.property("text"), "작업 초안")
        self.click("saveNote")
        self.assertFalse(self.window.property("dirty"))
        note_id = self.window.property("noteId")
        self.assertEqual(self.host.readNote(note_id)["value"]["body"], "작업 초안")
        body.setProperty("text", "미저장")
        self.assertTrue(self.window.property("dirty"))
        self.assertTrue(self.item("newNote").property("enabled"))
        self.assertTrue(self.item("backToNotes").property("enabled"))
        self.click("discardNote")
        self.assertEqual(body.property("text"), "작업 초안")
        self.click("manageNote")
        self.click("moveTrash")
        self.click("confirmButton")
        self.assertEqual(self.host.listNotes("", True)["value"][0]["id"], note_id)
        self.click("restoreNote")
        self.assertEqual(self.host.listNotes("", False)["value"][0]["id"], note_id)
        self.click("backToNotes")
        self.click("note_" + note_id)
        self.assertEqual(body.property("text"), "작업 초안")
        # Another process updates the saved note. Our draft is preserved and
        # can be saved as a separate note, never silently overwrite it.
        from apps.native.notes_store import NotesStore
        other = NotesStore(Path(self.notes_temp.name) / "notes.sqlite3")
        try:
            latest = other.get(note_id)
            other.save(note_id, latest["revision"], latest["title"], "외부 수정")
            body.setProperty("text", "내 초안")
            self.click("saveNote")
            self.assertEqual(body.property("text"), "내 초안")
            self.assertTrue(self.window.property("dirty"))
            self.assertEqual(other.get(note_id)["body"], "외부 수정")
            self.click("saveCopy")
            self.assertFalse(self.window.property("dirty"))
            self.assertNotEqual(self.window.property("noteId"), note_id)
            self.assertEqual(other.get(self.window.property("noteId"))["body"], "내 초안")
        finally:
            other.close()
        self.assertFalse(self.warnings, self.warnings)

    def test_notes_backup_keeps_editor_and_existing_notes(self):
        from PySide6.QtCore import QUrl
        from apps.native.notes_store import NotesStore
        self.load("notes")
        first = self.host.saveNote("", 0, "saved", "old")["value"]
        self.shortcut(Qt.Key.Key_F)
        QTest.keyClick(self.window, Qt.Key.Key_Return)
        QTest.qWait(50)
        self.click("openNotesBackup")
        self.assertTrue(self.item("importNotesBackup").property("visible"))
        self.click("cancelButton")
        self.click("note_" + first["id"])
        body = self.item("noteBody")
        body.setProperty("text", "unsaved draft")
        path = Path(self.notes_temp.name) / "backup.json"
        url = QUrl.fromLocalFile(str(path))
        self.assertTrue(self.host.exportNotes(url)["ok"])
        self.assertFalse(self.host.exportNotes(url)["ok"])
        self.assertFalse(self.host.importNotes(QUrl("https://example.invalid/backup.json"))["ok"])
        other = NotesStore(Path(self.notes_temp.name) / "other.sqlite3")
        try:
            imported = other.save("", 0, "restored", "content")
            from apps.native.notes_backup import export_notes
            backup = Path(self.notes_temp.name) / "other.json"
            export_notes(other, backup)
            result = self.host.importNotes(QUrl.fromLocalFile(str(backup)))
            self.assertTrue(result["ok"])
            self.assertEqual(result["value"], {"added": 1, "skipped": 0})
            self.assertEqual(self.host.readNote(imported["id"])["value"], imported)
            self.assertEqual(self.host.readNote(first["id"])["value"]["body"], "old")
            self.assertEqual(body.property("text"), "unsaved draft")
            self.assertTrue(self.window.property("dirty"))
            self.assertEqual(self.window.property("noteId"), first["id"])
        finally:
            other.close()
        self.click("discardNote")
        self.assertFalse(self.warnings, self.warnings)

    def test_notes_close_is_never_blocked_by_a_failing_draft_store(self):
        import sqlite3
        self.load("notes")
        self.assertTrue(self.host.draftAvailable)

        def broken(*_args):
            raise sqlite3.OperationalError("disk is full")

        # A full or read-only disk: the recovery copy can no longer be removed.
        self.host._draft.clear = broken
        self.window.close()
        QTest.qWait(50)
        self.assertFalse(self.window.isVisible(), "a clean window must close")

        self.window.show()
        QTest.qWait(50)
        self.window.setProperty("closeConfirmed", False)
        self.click("newNote")
        self.item("noteBody").setProperty("text", "unsaved")
        self.assertTrue(self.window.property("dirty"))
        self.window.close()
        QTest.qWait(200)
        self.assertTrue(self.window.isVisible(), "unsaved text still asks first")
        self.click("confirmButton")
        QTest.qWait(200)
        self.assertFalse(self.window.isVisible(), "discarding must close the window")

    def test_notes_markdown_format_selection_and_checklist(self):
        self.load("notes")
        self.click("newNote")
        body = self.item("noteBody")
        body.setProperty("text", "한글 😀")
        body.forceActiveFocus()
        QTest.keyClick(self.window, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
        self.app.clipboard().setText("unchanged")
        self.click("openNoteFormat")
        self.click("format_bold")
        self.click("confirmButton")
        self.assertEqual(body.property("text"), "**한글 😀**")
        self.assertEqual(body.property("selectedText"), "한글 😀")
        self.assertTrue(body.property("activeFocus"))
        self.assertTrue(body.property("canUndo"))
        self.assertEqual(self.app.clipboard().text(), "unchanged")
        # Qt's native remove/insert history may require two undo steps.
        for _ in range(2):
            if body.property("text") == "한글 😀":
                break
            self.click("undoNoteBody")
        self.assertEqual(body.property("text"), "한글 😀")
        body.setProperty("text", "first\n- second\n- [x] third")
        body.forceActiveFocus()
        QTest.keyClick(self.window, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
        self.click("openNoteFormat")
        self.click("format_checklist")
        self.click("confirmButton")
        self.assertEqual(body.property("text"), "- [ ] first\n- [ ] second\n- [x] third")
        self.click("openNoteFormat")
        self.click("format_toggleTask")
        self.click("confirmButton")
        self.assertEqual(body.property("text"), "- [x] first\n- [x] second\n- [x] third")
        self.click("openNoteFormat")
        self.click("format_toggleTask")
        self.click("confirmButton")
        self.assertEqual(body.property("text"), "- [ ] first\n- [ ] second\n- [ ] third")
        self.click("openNoteFormat")
        self.click("cancelButton")
        self.assertEqual(body.property("text"), "- [ ] first\n- [ ] second\n- [ ] third")
        self.assertEqual(self.host.listNotes("", False)["value"], [])
        self.click("toggleNotePreview")
        self.assertIn("☐", self.window.property("previewHtml"))
        self.assertFalse(self.item("openNoteFormat").property("visible"))
        self.click("toggleNotePreview")
        self.click("discardNote")
        self.assertFalse(self.window.property("dirty"))
        self.assertFalse(self.warnings, self.warnings)

    def test_notes_markdown_preview_preserves_source_and_undo(self):
        self.load("notes")
        self.click("newNote")
        body = self.item("noteBody")
        source = "# 한글 😀\n\n**강조**\n\n- 항목\n\n[링크](https://example.invalid)\n\n![대체](file:///private)\n\n<img src='https://example.invalid/pixel'>"
        body.setProperty("text", source)
        body.forceActiveFocus()
        QTest.keyClick(self.window, Qt.Key.Key_End)
        QTest.keyClick(self.window, Qt.Key.Key_X)
        edited = body.property("text")
        self.assertTrue(body.property("canUndo"))
        self.app.clipboard().setText("unchanged")
        self.click("toggleNotePreview")
        self.assertTrue(self.window.property("previewOpen"))
        self.assertTrue(self.item("notePreview").property("readOnly"))
        html = self.window.property("previewHtml")
        self.assertIn("<h1", html)
        self.assertIn("한글", html)
        self.assertIn("강조", html)
        self.assertIn("<ul", html)
        self.assertIn("링크", html)
        self.assertIn("[이미지", html)
        # Escaped raw HTML may appear as literal text; no active resource
        # attributes or link elements may reach the preview renderer.
        from html.parser import HTMLParser

        class Check(HTMLParser):
            def handle_starttag(self, tag, attrs):
                if tag in ("a", "img", "script", "iframe", "object", "svg"):
                    raise AssertionError("Unexpected active element: " + tag)
                if any(key != "style" for key, _ in attrs):
                    raise AssertionError("Unexpected attribute: " + str(attrs))

        Check().feed(html)
        self.assertNotIn("file:///private", html)
        self.assertEqual(body.property("text"), edited)
        self.assertTrue(self.window.property("dirty"))
        self.assertEqual(self.host.listNotes("", False)["value"], [])
        self.assertEqual(self.app.clipboard().text(), "unchanged")
        self.click("toggleNotePreview")
        self.assertFalse(self.window.property("previewOpen"))
        self.assertTrue(body.property("activeFocus"))
        self.assertTrue(body.property("canUndo"))
        self.shortcut(Qt.Key.Key_Z)
        self.assertEqual(body.property("text"), source)
        self.click("toggleNotePreview")
        QTest.keyClick(self.window, Qt.Key.Key_Escape)
        QTest.qWait(50)
        self.assertFalse(self.window.property("previewOpen"))
        self.click("discardNote")
        self.assertFalse(self.window.property("dirty"))
        self.assertFalse(self.warnings, self.warnings)

    def test_notes_preview_limit_and_trash_read_only(self):
        self.load("notes")
        self.assertFalse(self.host.previewMarkdown("x" * 65537)["ok"])
        note = self.host.saveNote("", 0, "saved", "# Heading")["value"]
        self.host.trashNote(note["id"], note["revision"], True)
        self.shortcut(Qt.Key.Key_F)
        self.click("trashTab")
        self.click("note_" + note["id"])
        self.click("toggleNotePreview")
        self.assertTrue(self.window.property("previewOpen"))
        self.assertTrue(self.item("notePreview").property("readOnly"))
        self.assertFalse(self.window.property("dirty"))
        self.click("toggleNotePreview")
        self.assertTrue(self.item("noteBody").property("readOnly"))
        self.assertFalse(self.warnings, self.warnings)

    def test_notes_tags_filter_and_draft_protection(self):
        self.load("notes")
        first = self.host.saveNote("", 0, "Zulu", "shared")["value"]["id"]
        second = self.host.saveNote("", 0, "Alpha", "shared")["value"]["id"]
        self.shortcut(Qt.Key.Key_F)
        QTest.keyClick(self.window, Qt.Key.Key_Return)
        QTest.qWait(50)
        self.click("note_" + first)
        self.click("manageNote")
        self.click("editNoteTags")
        field = self.item("noteTagsField")
        field.setProperty("text", "작업, Café, café")
        self.click("confirmButton")
        self.assertEqual(self.window.property("noteTags"), "작업, Café")
        self.assertEqual(self.host.readNote(first)["value"]["tags"], "작업, Café")
        self.assertFalse(self.window.property("dirty"))
        body = self.item("noteBody")
        body.setProperty("text", "unsaved")
        self.click("manageNote")
        self.assertFalse(self.item("editNoteTags").property("enabled"))
        self.click("cancelButton")
        self.click("backToNotes")
        self.click("openTagFilter")
        self.item("tagFilterField").setProperty("text", "CAFÉ")
        self.click("confirmButton")
        self.assertEqual(self.window.property("tagFilter"), "CAFÉ")
        self.assertEqual(self.item("notesList").property("count"), 1)
        self.assertTrue(self.window.property("dirty"))
        self.assertEqual(body.property("text"), "unsaved")
        self.click("clearTagFilter")
        self.assertEqual(self.item("notesList").property("count"), 2)
        self.assertEqual(self.window.property("tagFilter"), "")
        self.click("resumeDraft")
        self.click("discardNote")
        self.click("manageNote")
        self.click("editNoteTags")
        self.item("noteTagsField").setProperty("text", "")
        self.click("confirmButton")
        self.assertEqual(self.host.readNote(first)["value"]["tags"], "")
        self.assertEqual(self.host.readNote(second)["value"]["tags"], "")
        self.assertFalse(self.warnings, self.warnings)

    def test_notes_recovery_checkpoint_and_explicit_save(self):
        self.load("notes")
        self.click("newNote")
        self.item("noteTitle").setProperty("text", "recoverable")
        self.item("noteBody").setProperty("text", "한글 😀")
        QTest.qWait(950)
        self.assertEqual(self.host.draftStatus, "복구용 초안 보관됨 · 메모는 미저장")
        self.assertEqual(self.host._draft.snapshot, {"title": "recoverable", "body": "한글 😀"})
        self.assertEqual(self.host.listNotes("", False)["value"], [])
        self.click("saveNote")
        self.assertIsNone(self.host._draft.snapshot)
        self.assertFalse(self.window.property("dirty"))
        self.assertEqual(self.host.listNotes("", False)["value"][0]["title"], "recoverable")
        self.item("noteBody").setProperty("text", "second edit")
        QTest.qWait(950)
        self.assertIsNotNone(self.host._draft.snapshot)
        self.click("discardNote")
        self.assertIsNone(self.host._draft.snapshot)
        self.assertEqual(self.item("noteBody").property("text"), "한글 😀")
        self.assertFalse(self.warnings, self.warnings)

    def test_notes_recovery_deferral_then_restore_as_new(self):
        self.load("notes", seed_draft=("old draft", "recover this"))
        self.assertTrue(self.host.draftPending)
        self.click("openDraftRecovery")
        self.click("cancelButton")
        self.assertTrue(self.host.draftPending)
        self.click("newNote")
        self.item("noteBody").setProperty("text", "other draft")
        QTest.qWait(950)
        self.assertEqual(self.host._draft.snapshot["body"], "recover this")
        self.assertFalse(self.item("openDraftRecovery").property("enabled"))
        self.click("discardNote")
        self.click("openDraftRecovery")
        self.click("confirmButton")
        self.assertFalse(self.host.draftPending)
        self.assertEqual(self.window.property("noteId"), "")
        self.assertTrue(self.window.property("dirty"))
        self.assertEqual(self.item("noteBody").property("text"), "recover this")
        self.assertEqual(self.host.listNotes("", False)["value"], [])
        self.click("saveNote")
        self.assertIsNone(self.host._draft.snapshot)
        self.assertEqual(self.host.listNotes("", False)["value"][0]["title"], "old draft")
        self.assertFalse(self.warnings, self.warnings)

    def test_notes_recovery_discard_requires_confirmation(self):
        self.load("notes", seed_draft=("draft", "keep"))
        self.click("openDraftRecovery")
        self.click("discardPendingDraft")
        self.click("cancelButton")
        self.assertTrue(self.host.draftPending)
        self.click("openDraftRecovery")
        self.click("discardPendingDraft")
        self.click("confirmButton")
        self.assertFalse(self.host.draftPending)
        self.assertIsNone(self.host._draft.snapshot)
        self.assertEqual(self.host.listNotes("", False)["value"], [])
        self.assertFalse(self.warnings, self.warnings)

    def test_notes_editor_undo_redo_and_identical_document_history(self):
        self.load("notes")
        first = self.host.saveNote("", 0, "same", "same")["value"]["id"]
        second = self.host.saveNote("", 0, "same", "same")["value"]["id"]
        self.shortcut(Qt.Key.Key_F)
        QTest.keyClick(self.window, Qt.Key.Key_Return)
        QTest.qWait(50)
        self.click("note_" + first)
        body = self.item("noteBody")
        body.forceActiveFocus()
        QTest.keyClick(self.window, Qt.Key.Key_End)
        QTest.keyClick(self.window, Qt.Key.Key_X)
        self.assertTrue(self.item("undoNoteBody").property("enabled"))
        self.assertTrue(self.window.property("dirty"))
        self.click("undoNoteBody")
        self.assertEqual(body.property("text"), "same")
        self.assertFalse(self.window.property("dirty"))
        self.assertTrue(self.item("redoNoteBody").property("enabled"))
        self.click("redoNoteBody")
        self.assertNotEqual(body.property("text"), "same")
        self.shortcut(Qt.Key.Key_Z)
        self.assertEqual(body.property("text"), "same")
        self.assertTrue(body.property("canRedo"))

        title = self.item("noteTitle")
        title.forceActiveFocus()
        QTest.keyClick(self.window, Qt.Key.Key_End)
        QTest.keyClick(self.window, Qt.Key.Key_X)
        self.shortcut(Qt.Key.Key_Z)
        self.assertEqual(title.property("text"), "same")
        self.assertTrue(title.property("canRedo"))
        self.click("backToNotes")
        self.click("note_" + second)
        self.assertEqual(self.window.property("noteId"), second)
        self.assertFalse(body.property("canUndo"))
        self.assertFalse(body.property("canRedo"))
        self.assertFalse(title.property("canRedo"))
        self.assertFalse(self.window.property("dirty"))
        self.assertFalse(self.warnings, self.warnings)

    def test_notes_body_search_unicode_count_and_draft(self):
        self.load("notes")
        self.click("newNote")
        body = self.item("noteBody")
        body.setProperty("text", "😀한글\n😀한글")
        self.assertEqual(self.window.property("bodyCharacterCount"), 7)
        self.assertIn("7 / 65536", self.item("bodyCharacterCount").property("text"))
        self.click("openBodySearch")
        query = self.item("bodySearchField")
        query.setProperty("text", "한글")
        self.assertEqual(body.property("selectionStart"), 2)
        self.assertEqual(body.property("selectedText"), "한글")
        self.assertEqual(self.item("bodySearchStatus").property("text"), "1 / 2개")
        self.click("nextBodyMatch")
        self.assertEqual(body.property("selectionStart"), 7)
        self.click("nextBodyMatch")
        self.assertEqual(body.property("selectionStart"), 2)
        self.click("previousBodyMatch")
        self.assertEqual(body.property("selectionStart"), 7)
        query.setProperty("text", "없는 말")
        self.assertFalse(self.item("nextBodyMatch").property("enabled"))
        self.assertEqual(self.item("bodySearchStatus").property("text"), "검색 결과가 없습니다.")
        query.setProperty("text", "한글")
        body.setProperty("text", "한글")
        self.assertEqual(self.item("bodySearchStatus").property("text"), "1개 일치")
        self.click("nextBodyMatch")
        self.assertEqual(body.property("selectionStart"), 0)
        self.click("closeBodySearch")
        self.assertFalse(self.window.property("bodySearchOpen"))
        self.assertTrue(body.property("activeFocus"))
        self.assertEqual(body.property("text"), "한글")
        self.assertTrue(self.window.property("dirty"))
        body.setProperty("text", "x" * 65537)
        self.assertIn("한도 초과", self.item("bodyCharacterCount").property("text"))
        self.click("discardNote")
        self.assertFalse(self.window.property("dirty"))
        self.assertFalse(self.warnings, self.warnings)

    def test_notes_body_replace_is_literal_bounded_and_unsaved(self):
        self.load("notes")
        self.click("newNote")
        body = self.item("noteBody")
        body.setProperty("text", "😀old\nold old")
        self.app.clipboard().setText("unchanged")
        self.click("openBodySearch")
        self.item("bodySearchField").setProperty("text", "old")
        self.click("toggleBodyReplace")
        field = self.item("bodyReplaceField")
        field.setProperty("text", "새")
        self.click("replaceBodyCurrent")
        self.assertEqual(body.property("text"), "😀새\nold old")
        self.assertEqual(body.property("selectedText"), "old")
        self.click("replaceBodyAll")
        self.click("cancelButton")
        self.assertEqual(body.property("text"), "😀새\nold old")
        self.click("replaceBodyAll")
        field.setProperty("text", "다른 값")
        self.click("confirmButton")
        self.assertEqual(body.property("text"), "😀새\nold old")
        field.setProperty("text", "새")
        self.click("replaceBodyAll")
        self.click("confirmButton")
        self.assertEqual(body.property("text"), "😀새\n새 새")
        self.assertTrue(body.property("canUndo"))
        self.assertTrue(self.window.property("dirty"))
        self.assertEqual(self.host.listNotes("", False)["value"], [])
        self.assertEqual(self.app.clipboard().text(), "unchanged")
        self.click("closeBodySearch")
        self.assertFalse(self.window.property("replaceOpen"))
        self.assertEqual(field.property("text"), "")
        for _ in range(2):
            if body.property("text") == "😀새\nold old":
                break
            self.click("undoNoteBody")
        self.assertEqual(body.property("text"), "😀새\nold old")
        self.assertFalse(self.warnings, self.warnings)

    def test_notes_document_exchange_preserves_draft_and_revision(self):
        from PySide6.QtCore import QUrl
        self.load("notes")
        first = self.host.saveNote("", 0, "saved", "original")["value"]
        self.shortcut(Qt.Key.Key_F)
        QTest.keyClick(self.window, Qt.Key.Key_Return)
        QTest.qWait(50)
        self.click("openNotesBackup")
        self.assertTrue(self.item("importNoteDocument").property("visible"))
        self.click("cancelButton")
        self.click("note_" + first["id"])
        self.click("manageNote")
        self.assertTrue(self.item("exportNoteDocument").property("enabled"))
        self.click("cancelButton")
        body = self.item("noteBody")
        body.setProperty("text", "draft")
        self.click("manageNote")
        self.assertFalse(self.item("exportNoteDocument").property("enabled"))
        self.click("cancelButton")
        path = Path(self.notes_temp.name) / "external.md"
        path.write_text("# Heading", encoding="utf-8")
        imported = self.host.importNoteDocument(QUrl.fromLocalFile(str(path)))
        self.assertTrue(imported["ok"])
        self.assertEqual(imported["value"]["title"], "external")
        self.assertEqual(body.property("text"), "draft")
        self.assertTrue(self.window.property("dirty"))
        self.assertEqual(self.window.property("noteId"), first["id"])
        self.click("discardNote")
        self.click("manageNote")
        self.assertTrue(self.item("exportNoteDocument").property("enabled"))
        self.click("cancelButton")
        target = Path(self.notes_temp.name) / "saved.txt"
        url = QUrl.fromLocalFile(str(target))
        self.assertTrue(self.host.exportNoteDocument(url, first["id"], 1)["ok"])
        self.assertEqual(target.read_text(encoding="utf-8"), "saved\n\noriginal")
        self.assertFalse(self.host.exportNoteDocument(url, first["id"], 1)["ok"])
        self.host.saveNote(first["id"], 1, "new", "updated")
        stale = Path(self.notes_temp.name) / "stale.txt"
        self.assertFalse(self.host.exportNoteDocument(QUrl.fromLocalFile(str(stale)), first["id"], 1)["ok"])
        self.assertFalse(stale.exists())
        self.assertFalse(self.host.importNoteDocument(QUrl("https://example.invalid/note.md"))["ok"])
        self.assertFalse(self.warnings, self.warnings)

    def test_notes_sort_pin_and_draft_protection(self):
        self.load("notes")
        first = self.host.saveNote("", 0, "Zulu", "shared")["value"]["id"]
        second = self.host.saveNote("", 0, "Alpha", "shared")["value"]["id"]
        self.shortcut(Qt.Key.Key_F)
        search = self.item("noteSearch")
        for key in (Qt.Key.Key_S, Qt.Key.Key_H):
            QTest.keyClick(self.window, key)
        QTest.keyClick(self.window, Qt.Key.Key_Return)
        QTest.qWait(50)
        def displayed_ids():
            entries = self.window.property("entries")
            if hasattr(entries, "toVariant"):
                entries = entries.toVariant()
            return [n["id"] for n in entries]

        self.click("sortOldest")
        self.assertEqual(self.window.property("sortMode"), "oldest")
        self.assertEqual(displayed_ids(), [first, second])
        self.click("sortTitle")
        self.assertEqual(self.window.property("sortMode"), "title")
        self.assertEqual(displayed_ids(), [second, first])
        self.click("note_" + first)
        body = self.item("noteBody")
        body.setProperty("text", "unsaved")
        self.click("manageNote")
        self.assertFalse(self.item("pinNote").property("enabled"))
        self.click("cancelButton")
        self.click("discardNote")
        self.click("manageNote")
        self.click("pinNote")
        self.assertTrue(self.window.property("notePinned"))
        self.assertEqual(body.property("text"), "shared")
        self.assertFalse(self.window.property("dirty"))
        self.click("manageNote")
        self.assertEqual(self.item("pinNote").property("text"), "고정 해제")
        self.click("cancelButton")
        self.click("backToNotes")
        self.assertEqual(displayed_ids(), [first, second])
        self.assertEqual(search.property("text"), "sh")
        self.click("sortOldest")
        self.assertEqual(self.window.property("sortMode"), "oldest")
        self.click("note_" + first)
        self.click("manageNote")
        self.click("pinNote")
        self.assertFalse(self.window.property("notePinned"))
        self.assertEqual(self.host.readNote(first)["value"]["pinned"], 0)
        self.assertFalse(self.warnings, self.warnings)

    def test_notes_search_coalesces_edits_and_recovers_empty_results(self):
        self.load("notes")
        first = self.host.saveNote("", 0, "Alpha", "Project")["value"]["id"]
        self.host.saveNote("", 0, "Beta", "Other")
        search = self.item("noteSearch")
        results = self.item("notesList")
        search.forceActiveFocus()
        calls = []

        def record():
            calls.append(True)

        self.host.notesChanged.connect(record)
        try:
            for key in (Qt.Key.Key_A, Qt.Key.Key_L, Qt.Key.Key_P):
                QTest.keyClick(self.window, key)
            self.assertEqual(len(calls), 0)
            self.assertFalse(results.property("enabled"))
            for _ in range(100):
                if calls:
                    break
                QTest.qWait(10)
            self.assertEqual(len(calls), 1)
            self.assertEqual(results.property("count"), 1)
            self.assertTrue(results.property("enabled"))
            self.assertTrue(self.item("note_" + first).property("enabled"))
            self.assertFalse(self.item("notesListStatus").property("visible"))

            self.shortcut(Qt.Key.Key_A)
            QTest.keyClick(self.window, Qt.Key.Key_Z)
            QTest.keyClick(self.window, Qt.Key.Key_Return)
            self.assertEqual(len(calls), 2)
            self.assertEqual(results.property("count"), 0)
            self.assertEqual(self.item("notesListStatus").property("text"), "검색 결과가 없습니다.")
            self.click("clearNoteSearch")
            self.assertEqual(search.property("text"), "")
            self.assertTrue(search.property("activeFocus"))
            self.assertEqual(results.property("count"), 2)
            self.assertEqual(len(calls), 3)
            QTest.qWait(250)
            self.assertEqual(len(calls), 3, "Enter and clear must cancel queued searches")
        finally:
            self.host.notesChanged.disconnect(record)
        self.assertFalse(self.warnings, self.warnings)

    def test_notes_shortcuts_and_unsaved_switching(self):
        self.load("notes")
        title = lambda: self.item("noteTitle")
        body = lambda: self.item("noteBody")

        def stored(note_id):
            return self.host.readNote(note_id)["value"]["body"]

        self.shortcut(Qt.Key.Key_N)
        title().setProperty("text", "첫째")
        body().setProperty("text", "하나")
        self.shortcut(Qt.Key.Key_S)
        first = self.window.property("noteId")
        self.assertEqual(stored(first), "하나")
        self.assertEqual(self.item("noteState").property("text"), "저장됨")
        self.shortcut(Qt.Key.Key_N)
        title().setProperty("text", "둘째")
        body().setProperty("text", "둘")
        self.shortcut(Qt.Key.Key_S)
        second = self.window.property("noteId")
        self.assertNotEqual(first, second)

        # Find leaves the compact editor and focuses the search field.
        self.shortcut(Qt.Key.Key_F)
        self.assertTrue(self.item("noteSearch").property("activeFocus"))
        self.assertRegex(self.item("noteDate_" + first).property("text"),
                         r"^20\d\d\. \d{1,2}\. \d{1,2}\. \d\d:\d\d$")
        self.click("note_" + first)

        # Cancel keeps the draft and returns to it.
        body().setProperty("text", "하나 수정")
        self.click("backToNotes")
        self.assertTrue(self.item("note_" + second).property("enabled"))
        self.click("note_" + second)
        self.click("cancelButton")
        self.assertEqual(self.window.property("noteId"), first)
        self.assertEqual(body().property("text"), "하나 수정")
        self.assertTrue(body().property("visible"))

        # Choosing the edited note again needs no confirmation.
        self.click("backToNotes")
        self.click("note_" + first)
        self.assertEqual(body().property("text"), "하나 수정")
        self.assertTrue(self.window.property("dirty"))

        self.click("backToNotes")
        self.click("note_" + second)
        self.click("discardAndMove")
        self.assertEqual(self.window.property("noteId"), second)
        self.assertEqual(body().property("text"), "둘")
        self.assertEqual(stored(first), "하나")

        body().setProperty("text", "둘 수정")
        self.click("backToNotes")
        self.click("note_" + first)
        self.click("confirmButton")
        self.assertEqual(stored(second), "둘 수정")
        self.assertEqual(self.window.property("noteId"), first)
        self.assertFalse(self.window.property("dirty"))

        body().setProperty("text", "하나 저장")
        self.shortcut(Qt.Key.Key_N)
        self.click("confirmButton")
        self.assertEqual(stored(first), "하나 저장")
        self.assertEqual(self.window.property("noteId"), "")
        self.assertFalse(self.window.property("dirty"))

        # An unsaved new note stays reachable from the compact list.
        body().setProperty("text", "새 초안")
        self.click("backToNotes")
        self.click("resumeDraft")
        self.assertEqual(body().property("text"), "새 초안")
        self.click("newNote")
        self.click("discardAndMove")
        self.assertEqual(body().property("text"), "")

        # A failed save must not move away from or lose the draft.
        self.click("backToNotes")
        self.click("note_" + first)
        latest = self.host.readNote(first)["value"]
        body().setProperty("text", "내 초안")
        self.assertTrue(self.host.saveNote(first, latest["revision"], latest["title"], "외부")["ok"])
        self.shortcut(Qt.Key.Key_N)
        self.click("confirmButton")
        self.assertEqual(self.window.property("noteId"), first)
        self.assertEqual(body().property("text"), "내 초안")
        self.assertTrue(self.window.property("dirty"))
        self.assertEqual(stored(first), "외부")
        self.assertFalse(self.warnings, self.warnings)

    def test_live_shell_theme_atomic_replace_preserves_input_and_overrides(self):
        self.load("gallery", reduced_motion=False)
        field = self.item("sampleField")
        field.setProperty("text", "편집 중")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            def save(data):
                staged = path.with_suffix(".tmp")
                staged.write_text(json.dumps(data), encoding="utf-8")
                staged.replace(path)
            save(dict(schemaVersion=5, flavour="Mint", appearanceMode="dark", reducedMotion=False))
            self.host.follow_shell(path, overrides={"radius": 28})
            self.assertEqual(self.host.theme["flavour"], "Mint")
            self.assertEqual(self.host.theme["radius"], 28)
            save(dict(schemaVersion=5, flavour="Cream", appearanceMode="light",
                      reducedMotion=True, surfaceRoundness=12, colorMode="custom", customTint="#0044FF",
                      customAccent="#FFFF00", material="glass", surfaceMaterials={"widget": "jelly"},
                      highContrast=True, textScale=1.2))
            for _ in range(30):
                QTest.qWait(50)
                if self.host.theme["flavour"] == "Cream":
                    break
            theme = self.host.theme
            self.assertEqual(theme["flavour"], "Cream")
            self.assertEqual(theme["radius"], 28)
            self.assertTrue(theme["reducedMotion"])
            self.assertEqual(theme["panelMaterial"], "glass")
            self.assertEqual(theme["cardMaterial"], "jelly")
            self.assertNotEqual(theme["accent"], "#86522C")
            for background in ("window", "view", "card", "controlSurface", "tint"):
                self.assertGreaterEqual(contrast(theme["ink"], theme[background]), 7)
            self.assertEqual(field.property("text"), "편집 중")
            path.write_text("{", encoding="utf-8")
            QTest.qWait(300)
            self.assertEqual(self.host.theme, theme)
            self.assertIs(field, self.item("sampleField"))
        self.assertFalse(self.warnings, self.warnings)

    def test_switch_and_tab_use_shared_motion_and_real_input(self):
        self.load("gallery", reduced_motion=False, motion_settings={"speed": 0.5},
                  appearance_settings={"pressResponse": "squish"})
        switch = self.item("sampleSwitch")
        self.assertFalse(switch.property("checked"))
        self.assertEqual(switch.property("paintedPosition"), 0)
        switch.forceActiveFocus()
        QTest.keyClick(self.window, Qt.Key.Key_Space)
        self.assertTrue(switch.property("checked"))
        self.assertLess(switch.property("paintedPosition"), 1)
        for _ in range(200):
            QTest.qWait(10)
            if switch.property("paintedPosition") == 1:
                break
        self.assertEqual(switch.property("paintedPosition"), 1)
        thumb = self.item("switchThumb")
        switch_point = switch.mapToScene(switch.boundingRect().center())
        switch_pos = QPoint(round(switch_point.x()), round(switch_point.y()))
        QTest.mousePress(self.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, switch_pos)
        settle = self.host.theme["releaseMs"]
        QTest.qWait(settle + 100)
        self.assertGreater(thumb.width(), 20)
        QTest.mouseRelease(self.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, switch_pos)
        QTest.qWait(settle + 100)
        self.assertEqual(thumb.width(), 20)
        tab = self.item("tabDialogs")
        point = tab.mapToScene(tab.boundingRect().center())
        pos = QPoint(round(point.x()), round(point.y()))
        QTest.mousePress(self.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, pos)
        QTest.qWait(self.host.theme["pressMs"] + 80)
        self.assertGreater(tab.property("paintedScaleX"), 1)
        self.assertLess(tab.property("paintedScaleY"), 1)
        self.assertTrue(self.host.selectTheme("Mint", False, 16, True))
        self.assertEqual(tab.property("paintedScaleX"), 1)
        self.assertEqual(tab.property("paintedScaleY"), 1)
        self.assertEqual(tab.property("paintedY"), 0)
        QTest.mouseRelease(self.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, pos)
        self.assertFalse(self.warnings, self.warnings)

    def test_page_transition_retains_field_and_settles_on_reduction(self):
        from PySide6.QtCore import QObject
        self.load("gallery", reduced_motion=False, motion_settings={"speed": 0.5})
        field = self.item("sampleField")
        field.setProperty("text", "보존할 입력")
        self.click("tabDialogs")
        motion = self.window.findChild(QObject, "galleryDialogsMotion")
        self.assertIsNotNone(motion)
        self.assertTrue(motion.property("running"))
        previous = self.item("galleryControlsPage")
        current = self.item("galleryDialogsPage")
        self.assertTrue(previous.property("visible"), "outgoing page is actually painted")
        self.assertFalse(previous.property("enabled"), "outgoing page cannot receive input")
        self.assertTrue(current.property("enabled"))
        self.assertLess(motion.property("scale"), 1)
        self.assertGreater(abs(motion.property("x")) + abs(motion.property("y")), 0)
        self.assertTrue(self.host.selectTheme("Mint", False, 16, True))
        QTest.qWait(20)
        self.assertFalse(motion.property("running"))
        self.assertEqual(motion.property("scale"), 1)
        self.assertEqual(motion.property("x"), 0)
        self.assertEqual(motion.property("y"), 0)
        self.assertFalse(previous.property("visible"))
        self.click("tabControls")
        self.assertEqual(self.item("sampleField").property("text"), "보존할 입력")
        self.assertIs(field, self.item("sampleField"))
        self.assertLessEqual(self.host.theme["pageFadeMs"], 120)
        self.assertFalse(self.warnings, self.warnings)

    def test_notes_compact_back_animates_only_the_navigation_slot(self):
        from PySide6.QtCore import QObject
        self.load("notes", reduced_motion=False, motion_settings={"speed": 0.5})
        nav = self.window.findChild(QObject, "adaptiveNavigationMotion")
        listing = self.window.findChild(QObject, "notesListMotion")
        self.click("newNote")
        QTest.qWait(1200)
        self.click("backToNotes")
        QTest.qWait(40)
        # The slot already carries the page entry; the list must not stack a
        # second entry pose on top of it.
        self.assertTrue(nav.property("running"))
        self.assertFalse(listing.property("running"))
        QTest.qWait(1200)
        # Switching between notes and trash still replays the list itself.
        self.click("trashTab")
        QTest.qWait(40)
        self.assertTrue(listing.property("running"))
        self.assertFalse(nav.property("running"))
        QTest.qWait(1200)
        self.assertFalse(self.warnings, self.warnings)

    def test_page_reversal_keeps_pose_and_dialog_exit_is_modal(self):
        from PySide6.QtCore import QObject, QMetaObject
        self.load("gallery", reduced_motion=False, motion_settings={"speed": 0.5})
        self.click("tabDialogs")
        motion = self.window.findChild(QObject, "galleryDialogsMotion")
        self.assertTrue(motion.property("running"))
        y = motion.property("y")
        scale = motion.property("scale")
        # Retarget synchronously, before the next animation tick.
        motion.setProperty("active", False)
        self.assertAlmostEqual(motion.property("y"), y, delta=0.1)
        self.assertAlmostEqual(motion.property("scale"), scale, delta=0.002)
        self.assertTrue(motion.property("kineticActive"))
        motion.setProperty("active", True)
        QTest.qWait(40)
        self.assertTrue(motion.property("running"))
        QTest.qWait(1000)
        self.click("openConfirm")
        dialog = self.window.findChild(QObject, "galleryConfirmDialog")
        self.assertTrue(dialog.property("visible"))
        self.assertTrue(dialog.property("presentationRunning"))
        QTest.qWait(1000)
        self.assertTrue(self.item("cancelButton").property("activeFocus"))
        QMetaObject.invokeMethod(dialog, "reject")
        self.assertFalse(dialog.property("presentationRequested"))
        self.assertTrue(dialog.property("visible"), "exit holds the real modal popup")
        self.assertTrue(dialog.property("presentationRunning"))
        # A frame callback is not guaranteed within a fixed 20ms on CI.
        # Require a real exit pose before Qt releases the modal surface.
        moving = False
        for _ in range(30):
            QTest.qWait(10)
            if dialog.property("visible") and dialog.property("presentationScale") < 0.999:
                moving = True
                break
        self.assertTrue(moving, "exit includes real spatial scale")
        QTest.qWait(1700)
        self.assertFalse(dialog.property("visible"))
        self.assertEqual(self.window.property("statusText"), "취소했습니다.")
        self.assertFalse(self.warnings, self.warnings)

    def test_live_font_press_and_power_policy(self):
        from unittest.mock import patch
        with patch("apps.native.host.on_battery", return_value=True):
            self.load("gallery", reduced_motion=False, appearance_settings={
                "fontChoice": "system", "pressResponse": "squish",
                "pressColorMode": "custom", "customPressColor": "#0055FF",
                "graphicsQuality": "detail", "graphicsOnBattery": True})
            self.assertEqual(self.host.theme["effectiveGraphicsQuality"], "simple")
            self.assertEqual(self.host.theme["fontFamily"], QGuiApplication.font().family())
            button = self.item("paletteMint")
            def press():
                point = button.mapToScene(button.boundingRect().center())
                position = QPoint(round(point.x()), round(point.y()))
                QTest.mousePress(self.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, position)
                QTest.qWait(self.host.theme["pressMs"] + 80)
                self.assertTrue(button.property("down"))
                return position
            position = press()
            self.assertGreater(button.property("paintedScaleX"), 1)
            self.assertLess(button.property("paintedScaleY"), 1)
            self.assertGreaterEqual(contrast(self.host.theme["pressed"], self.host.theme["onPressed"]), 4.5)
            self.assertEqual(button.property("background").property("color").name().upper(), self.host.theme["pressed"].upper())
            QTest.mouseRelease(self.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, position)
            self.host._appearance_settings.update(fontChoice="suit", pressResponse="tilt",
                                                  graphicsOnBattery=False)
            self.assertTrue(self.host.selectTheme("Cream", False, 16, False))
            self.assertEqual(self.host.theme["effectiveGraphicsQuality"], "detail")
            self.assertEqual(self.host.theme["fontChoice"], "suit")
            self.assertIn("suit", self.host.theme["fontFamily"].lower())
            position = press()
            self.assertLess(button.property("paintedRotation"), 0)
            self.assertTrue(self.host.selectTheme("Cream", False, 16, True))
            self.assertEqual(button.property("paintedRotation"), 0)
            self.assertEqual(button.property("paintedScaleX"), 1)
            self.assertEqual(button.property("paintedScaleY"), 1)
            self.assertEqual(button.property("paintedY"), 0)
            QTest.mouseRelease(self.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, position)
            self.assertFalse(self.warnings, self.warnings)

    def test_material_fallback_respects_accessibility(self):
        self.load("gallery", appearance_settings={"material": "glass", "graphicsQuality": "detail",
                  "graphicsOnBattery": False, "decoration": "sparkles"})
        bg = self.window.property("background")
        self.assertEqual(bg.property("material"), "glass")
        self.assertFalse(bg.property("gpuActive"), "software rendering never loads a GPU effect")
        self.assertFalse(bg.property("localBlurActive"))
        self.assertTrue(self.host.theme["materialEffectsAllowed"])
        self.assertTrue(bg.property("finishActive"))
        self.host._appearance_settings["highContrast"] = True
        self.assertTrue(self.host.selectTheme("Mint", False, 16, True))
        QTest.qWait(40)
        self.assertFalse(bg.property("finishActive"))
        self.assertFalse(bg.property("gpuActive"))
        self.assertFalse(self.warnings, self.warnings)

    def test_shared_motion_resolver_and_reduced_motion(self):
        self.load("gallery", reduced_motion=False, motion_settings={
            "motionDessert": "jelly", "speed": 0.5, "motionOverrides": {"curve": "spring", "stretch": 1.5}})
        theme = self.host.theme
        self.assertTrue(theme["motionAvailable"])
        self.assertTrue(theme["motionSpatial"])
        self.assertLess(theme["pressedScale"], 0.97)
        self.assertGreater(theme["releaseMs"], 280)
        button = self.item("paletteMint")
        self.assertTrue(button.property("motionSpatial"))
        self.assertTrue(self.host.selectTheme("Mint", False, 16, True))
        QTest.qWait(30)
        self.assertFalse(button.property("motionSpatial"))
        self.assertEqual(button.property("paintedScale"), 1)
        self.assertEqual(button.property("paintedY"), 0)
        self.assertEqual(self.host.theme["releaseMs"], 0)
        self.assertFalse(self.warnings, self.warnings)

    def test_disabled_controls_keep_opaque_semantic_contrast(self):
        self.load("gallery", appearance_settings={"highContrast": True})
        for dark in (False, True):
            self.assertTrue(self.host.selectTheme("Mint", dark, 16, True))
            QTest.qWait(30)
            for name in ("paletteMint", "paletteStrawberry", "tabDialogs", "sampleSwitch"):
                control = self.item(name)
                control.setProperty("enabled", False)
                QTest.qWait(20)
                text = control.property("contentItem")
                background = control.property("background")
                self.assertEqual(text.property("opacity"), 1.0, name)
                self.assertEqual(text.property("color").name().upper(),
                                 self.host.theme["muted"].upper(), name)
                self.assertGreaterEqual(contrast(text.property("color").name(),
                                                 background.property("color").name()), 7, name)
                control.setProperty("enabled", True)
        self.assertFalse(self.warnings, self.warnings)

    def test_notes_custom_row_tracks_pressed_and_selected_ink(self):
        self.load("notes", appearance_settings={"highContrast": True,
                  "pressColorMode": "custom", "customPressColor": "#0055FF"})
        self.window.resize(840, 820)
        QTest.qWait(50)
        note = self.host.saveNote("", 0, "읽기 쉬운 제목", "body")["value"]
        self.shortcut(Qt.Key.Key_F)
        QTest.keyClick(self.window, Qt.Key.Key_Return)
        QTest.qWait(50)
        row = self.item("note_" + note["id"])
        title = self.item("noteTitle_" + note["id"])
        metadata = self.item("noteDate_" + note["id"])

        def assert_ink(title_role, metadata_role):
            theme = self.host.theme
            background = row.property("background").property("color").name()
            for label, role in ((title, title_role), (metadata, metadata_role)):
                color = label.property("color").name()
                self.assertEqual(color.upper(), theme[role].upper())
                self.assertGreaterEqual(contrast(color, background), 7)

        self.assertFalse(row.property("primary"))
        assert_ink("ink", "muted")
        for selected in (False, True):
            self.assertEqual(row.property("primary"), selected)
            point = row.mapToScene(row.boundingRect().center())
            pos = QPoint(round(point.x()), round(point.y()))
            QTest.mousePress(self.window, Qt.MouseButton.LeftButton,
                             Qt.KeyboardModifier.NoModifier, pos)
            QTest.qWait(30)
            self.assertTrue(row.property("down"))
            role = "onPressedStrong" if selected else "onPressed"
            assert_ink(role, role)
            QTest.mouseRelease(self.window, Qt.MouseButton.LeftButton,
                               Qt.KeyboardModifier.NoModifier, pos)
            QTest.qWait(30)
            self.assertTrue(row.property("primary"))
            assert_ink("onAccent", "onAccent")
        self.assertEqual(self.window.property("noteId"), note["id"])
        self.assertFalse(self.warnings, self.warnings)

    def test_keyboard_activation_focus_and_high_contrast_fallback(self):
        self.load("gallery", appearance_settings={"highContrast": True, "colorMode": "custom",
            "customTint": "#777777", "customAccent": "#888888"})
        # Exercise the fallback, not only the normal shared palette path.
        self.host._palette_resolver = None
        self.assertTrue(self.host.selectTheme("Mint", False, 16, True))
        theme = self.host.theme
        self.assertTrue(theme["highContrast"])
        self.assertFalse(theme["materialEffectsAllowed"])
        for foreground in ("ink", "muted", "accent"):
            for bg in ("window", "view", "card", "controlSurface", "tint"):
                self.assertGreaterEqual(contrast(theme[foreground], theme[bg]), 7)
        switch = self.item("sampleSwitch")
        switch.forceActiveFocus()
        QTest.keyClick(self.window, Qt.Key.Key_Return)
        self.assertTrue(switch.property("checked"))
        QTest.keyClick(self.window, Qt.Key.Key_Enter)
        self.assertFalse(switch.property("checked"))
        self.item("tabDialogs").forceActiveFocus()
        QTest.keyClick(self.window, Qt.Key.Key_Return)
        QTest.qWait(50)
        origin = self.item("openConfirm")
        origin.forceActiveFocus()
        QTest.keyClick(self.window, Qt.Key.Key_Return)
        QTest.qWait(50)
        self.assertTrue(self.item("cancelButton").property("activeFocus"))
        QTest.keyClick(self.window, Qt.Key.Key_Escape)
        QTest.qWait(50)
        self.assertTrue(origin.property("activeFocus"), "Esc restores the opener")
        self.assertEqual(self.window.property("statusText"), "취소했습니다.")
        self.assertFalse(self.warnings, self.warnings)

    def test_gallery(self):
        self.load("gallery")
        self.click("paletteMint")
        self.assertEqual(self.host.theme["flavour"], "Mint")
        self.click("toggleDark")
        self.assertTrue(self.host.theme["dark"])
        for flavour in FLAVOURS:
            self.click("palette" + flavour)
            self.assertEqual(self.host.theme["flavour"], flavour)
            self.click("toggleDark")
            self.assertFalse(self.host.theme["dark"])
            self.click("toggleDark")
            self.assertTrue(self.host.theme["dark"])
        before = self.host.theme["reducedMotion"]
        self.click("toggleMotion")
        self.assertEqual(self.host.theme["reducedMotion"], not before)
        self.click("toggleMotion")
        self.assertEqual(self.host.theme["reducedMotion"], before)
        self.click("tabDialogs")
        self.click("openConfirm")
        self.assertTrue(self.item("cancelButton").property("activeFocus"))
        self.click("confirmButton")
        self.assertEqual(self.window.property("statusText"), "계속하기를 선택했습니다.")
        self.click("openConfirm")
        QTest.keyClick(self.window, Qt.Key.Key_Escape)
        QTest.qWait(50)
        # Escape closes the popup; accepted callback must not run.
        self.click("openConfirm")
        self.click("cancelButton")
        self.assertEqual(self.window.property("statusText"), "취소했습니다.")
        self.click("tabControls")
        previous = self.host.theme
        self.assertFalse(self.host.selectTheme("invalid", False, 16, False))
        self.assertEqual(self.host.theme, previous)
        self.assertFalse(self.warnings, self.warnings)


if __name__ == "__main__":
    unittest.main()
