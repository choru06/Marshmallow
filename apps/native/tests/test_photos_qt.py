"""Photo editing and real Qt Quick smoke; run with the native Qt runtime."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_BACKEND", "software")

from pathlib import Path
import tempfile
import unittest
from PySide6.QtCore import QObject, QMetaObject, QUrl, Qt, QPoint
from PySide6.QtGui import QGuiApplication, QImage, QColor, QKeySequence
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtTest import QTest

from apps.native.host import make_host, create_engine, dispose_native_host
from apps.native.photos import list_photos, read_photo, edit_photo, save_copy, compose_crop, rotate_crop, crop_bounds


class PhotosTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        QQuickStyle.setStyle("Basic")
        cls.app = QGuiApplication.instance() or QGuiApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.path = self.folder / "한글.png"
        image = QImage(120, 80, QImage.Format.Format_ARGB32)
        image.fill(QColor(80, 100, 120, 128))
        self.assertTrue(image.save(str(self.path)))

    def test_scan_excludes_symlinks_and_other_files(self):
        (self.folder / "link.png").symlink_to(self.path)
        (self.folder / "notes.txt").touch()
        self.assertEqual(list_photos(self.folder), [self.path])

    def test_scan_suffix_case_hidden_and_multidot_names(self):
        from unittest.mock import patch
        from apps.native import photos
        names = ['A.JPG', 'a..JPEG', 'a.jpg.', '.jpg', '..jpg',
                 '.hidden.jpg', 'a\\b.PNG', 'x.webp', '한글.BMP', 'noextension']
        for name in names:
            (self.folder / name).touch()
        (self.folder / 'dir.jpg').mkdir()
        (self.folder / 'link.jpg').symlink_to(self.path)
        expected = sorted([self.path, *(self.folder / name for name in
                          ['A.JPG', 'a..JPEG', 'a\\b.PNG', 'x.webp', '한글.BMP'])],
                          key=lambda p: (p.name.casefold(), p.name))
        self.assertEqual(list_photos(self.folder), expected)
        with patch.object(photos, 'MAX_PHOTOS', len(expected) - 1):
            with self.assertRaisesRegex(ValueError, 'photo-limit'):
                list_photos(self.folder)
        with patch.object(photos, 'MAX_ENTRIES', 2):
            with self.assertRaisesRegex(ValueError, 'folder-limit'):
                list_photos(self.folder)

    def test_edit_dimensions_and_alpha_and_original(self):
        original = read_photo(self.path)
        result = edit_photo(original, 1, "square", 50)
        self.assertEqual((result.width(), result.height()), (80, 80))
        self.assertEqual(result.pixelColor(0, 0).alpha(), 128)
        self.assertGreater(result.pixelColor(0, 0).red(), original.pixelColor(0, 0).red())
        self.assertEqual((original.width(), original.height()), (120, 80))
        self.assertEqual(edit_photo(original, 1, "original", 0).width(), 80)

    def test_brightness_geometry_cache_and_image_revision(self):
        from unittest.mock import patch
        from PySide6.QtCore import QSize
        from apps.native import photos_host
        host = make_host("photos", reduced_motion=True)
        try:
            source = read_photo(self.path)
            host._photos = [self.path]
            host._set_photo(0, source)
            original = host.originalUrl
            first_preview = host.previewUrl
            host.rotate()
            host.setRatio("square")
            with patch.object(photos_host, "edit_geometry", wraps=photos_host.edit_geometry) as geometry:
                host.beginBrightness()
                for value in range(5, 101, 5):
                    host.previewBrightness(value)
                    expected = edit_photo(host._preview, 1, "square", value)
                    self.assertEqual(host.images.edited, expected)
                    self.assertEqual(host.originalUrl, original)
                host.endBrightness()
                self.assertEqual(geometry.call_count, 0)
                host.rotate()
                self.assertEqual(geometry.call_count, 1)
                host.undo()
                self.assertEqual(geometry.call_count, 2)
            stale = host.images.requestImage(first_preview.removeprefix("image://photos/"), None, QSize())
            self.assertEqual(stale.size(), QSize(1, 1))
            self.assertEqual(stale.pixelColor(0, 0).alpha(), 0)
            old_original = original.removeprefix("image://photos/")
            second = QImage(120, 80, QImage.Format.Format_ARGB32)
            second.fill(QColor("red"))
            host._set_photo(0, second)
            self.assertNotEqual(host.originalUrl, original)
            self.assertEqual(host.images.requestImage(old_original, None, QSize()).size(), QSize(1, 1))
            self.assertEqual(host.images.edited, second)
        finally:
            host.wait_for_photos()

    def test_copy_never_overwrites(self):
        before = self.path.read_bytes()
        image = edit_photo(read_photo(self.path), 0, "square", 0)
        target = self.folder / "copy.png"
        save_copy(image, target)
        self.assertEqual(read_photo(target).size(), image.size())
        with self.assertRaises(OSError):
            save_copy(image, target)
        with self.assertRaises(OSError):
            save_copy(image, self.path)
        self.assertEqual(self.path.read_bytes(), before)

    def test_bad_image_and_invalid_crop(self):
        bad = self.folder / "bad.png"
        bad.write_bytes(b"not an image")
        with self.assertRaises(ValueError):
            read_photo(bad)
        with self.assertRaises(ValueError):
            edit_photo(read_photo(self.path), 0, "invalid", 0)

    def test_corrupt_middle_entry_can_be_skipped(self):
        bad = self.folder / "a.png"
        bad.write_bytes(b"not a photo")
        other = self.folder / "z.png"
        self.assertTrue(read_photo(self.path).save(str(other)))
        host = make_host("photos", reduced_motion=True)
        try:
            def settled():
                for _ in range(200):
                    if not host.busy:
                        break
                    QTest.qWait(20)
                self.assertFalse(host.busy)

            host.openFile(QUrl.fromLocalFile(str(other)))
            settled()
            names = [entry["name"] for entry in host.photos]
            index = names.index(bad.name)
            host.select(index)
            settled()
            self.assertEqual(host.index, index)
            self.assertFalse(host.ready)
            host.select(names.index(self.path.name))
            settled()
            self.assertTrue(host.ready)
            self.assertEqual(host.filename, self.path.name)
        finally:
            host.wait_for_photos()

    def test_qml_load_navigation_edit_and_save(self):
        other = self.folder / "z.png"
        self.assertTrue(read_photo(self.path).save(str(other)))
        host = make_host("photos", reduced_motion=True)
        engine, url = create_engine("photos", host)
        warnings = []
        engine.warnings.connect(lambda errors: warnings.extend(e.toString() for e in errors))
        engine.load(url)
        self.assertTrue(engine.rootObjects(), warnings)
        window = engine.rootObjects()[0]
        try:
            def settled():
                for _ in range(200):
                    if not host.busy:
                        break
                    QTest.qWait(20)
                self.assertFalse(host.busy)
                QTest.qWait(60)

            host.openFile(QUrl.fromLocalFile(str(self.path)))
            settled()
            self.assertEqual(len(host.photos), 2)
            self.assertTrue(host.ready)
            self.assertEqual(host.filename, self.path.name)
            index = host.index
            host.rotate()
            self.assertTrue(host.dirty)
            self.assertTrue(host.canUndo)
            host.undo()
            self.assertFalse(host.dirty)
            self.assertTrue(host.canRedo)
            window.requestActivate()
            QTest.qWait(50)
            window.setProperty("showTools", True)
            window.setProperty("compare", True)
            QTest.keyClick(window, Qt.Key.Key_Escape)
            self.assertFalse(window.property("compare"))
            window.setProperty("showTools", False)
            undo = QKeySequence.keyBindings(QKeySequence.StandardKey.Undo)[0]
            # Exercise all modifier-based desktop bindings. The dedicated
            # hardware Redo key has no printable input in QtTest.
            redos = [key for key in QKeySequence.keyBindings(QKeySequence.StandardKey.Redo)
                     if key[0].keyboardModifiers() != Qt.KeyboardModifier.NoModifier]
            self.assertTrue(redos)
            for redo in redos:
                with self.subTest(redo=redo.toString()):
                    QTest.keySequence(window, redo)
                    self.assertTrue(host.dirty)
                    QTest.keySequence(window, undo)
                    self.assertFalse(host.dirty)
            QTest.keySequence(window, redos[0])
            self.assertTrue(host.dirty)
            host.select(1 - index)
            self.assertEqual(host.index, index)
            def item(name):
                pending = [window.contentItem()]
                while pending:
                    child = pending.pop()
                    if child.objectName() == name:
                        return child
                    pending.extend(child.childItems())
                self.fail("Missing visual item: " + name)

            def click(name):
                button = item(name)
                self.assertGreaterEqual(button.width(), 48)
                self.assertGreaterEqual(button.height(), 48)
                point = button.mapToScene(button.boundingRect().center())
                QTest.mouseClick(window, Qt.MouseButton.LeftButton,
                                 Qt.KeyboardModifier.NoModifier,
                                 QPoint(round(point.x()), round(point.y())))
                QTest.qWait(50)

            window.resize(1080, 760)
            QTest.qWait(60)
            view = item("photoInspectionViewport")
            click("photoZoomIn")
            click("photoZoomIn")
            self.assertEqual(window.property("zoom"), 2)
            view.setProperty("contentX", view.width() * 0.2)
            view.setProperty("contentY", view.height() * 0.7)
            def anchor():
                scale = window.property("zoom")
                return ((view.property("contentX") + view.width()/2)/scale,
                        (view.property("contentY") + view.height()/2)/scale)
            previous = anchor()
            click("photoZoomIn")
            for a, b in zip(anchor(), previous):
                self.assertAlmostEqual(a, b, delta=1)
            click("photoZoomOut")
            for a, b in zip(anchor(), previous):
                self.assertAlmostEqual(a, b, delta=1)
            click("photoZoomFit")
            self.assertEqual(window.property("zoom"), 1)
            # Dispatch a real wheel event in viewport coordinates; an
            # unmodified wheel must not change the inspection scale.
            from PySide6.QtCore import QPointF
            from PySide6.QtGui import QWheelEvent
            local = QPointF(view.width()*0.25, view.height()*0.75)
            scene = view.mapToScene(local)
            global_pos = QPointF(window.mapToGlobal(scene.toPoint()))
            for modifier, expected in ((Qt.KeyboardModifier.NoModifier, 1),
                                       (Qt.KeyboardModifier.ControlModifier, 1.25)):
                event = QWheelEvent(scene, global_pos, QPoint(), QPoint(0,120),
                                    Qt.MouseButton.NoButton, modifier, Qt.ScrollPhase.NoScrollPhase, False)
                QGuiApplication.sendEvent(window, event)
                QTest.qWait(50)
                self.assertAlmostEqual(window.property("zoom"), expected, delta=0.001)
            self.assertAlmostEqual((view.property("contentX")+local.x())/1.25,local.x(),delta=1)
            self.assertAlmostEqual((view.property("contentY")+local.y())/1.25,local.y(),delta=1)
            QTest.keyClick(window, Qt.Key.Key_0, Qt.KeyboardModifier.ControlModifier)
            QTest.qWait(50)
            self.assertEqual(window.property("zoom"), 1)
            self.assertAlmostEqual(view.property("contentX"), 0, delta=1)
            self.assertAlmostEqual(view.property("contentY"), 0, delta=1)
            window.setProperty("showTools", True)
            window.setProperty("cropMode", True)
            QTest.qWait(50)
            click("photoNext" if index == 0 else "photoPrevious")
            QTest.keyClick(window, Qt.Key.Key_Escape)
            QTest.qWait(100)
            self.assertTrue(host.dirty)
            self.assertEqual(host.index, index)
            self.assertTrue(window.property("cropMode"))
            window.setProperty("cropMode", False)
            window.setProperty("showTools", False)
            click("photoNext" if index == 0 else "photoPrevious")
            QTest.qWait(50)
            dialog = window.findChild(QObject, "photoDiscardDialog")
            self.assertIsNotNone(dialog)
            self.assertTrue(dialog.property("visible"))
            self.assertTrue(dialog.property("confirmationEnabled"))
            approved_preview = host.previewUrl
            QTest.keySequence(window, undo)
            QTest.keySequence(window, QKeySequence.keyBindings(QKeySequence.StandardKey.Open)[0])
            QTest.keySequence(window, QKeySequence.keyBindings(QKeySequence.StandardKey.SaveAs)[0])
            QTest.qWait(60)
            self.assertEqual(host.previewUrl, approved_preview)
            self.assertTrue(host.dirty)
            self.assertTrue(dialog.property("visible"))
            for picker in window.findChildren(QObject):
                if picker.property("title") in ("사진 열기", "사진 폴더 열기", "복사본 저장"):
                    self.assertFalse(picker.property("visible"))

            # An external edit invalidates the exact approval even if an
            # accept signal arrives despite the disabled confirmation button.
            host.rotate()
            current_preview = host.previewUrl
            self.assertNotEqual(current_preview, approved_preview)
            QTest.qWait(30)
            self.assertFalse(dialog.property("confirmationEnabled"))
            self.assertTrue(QMetaObject.invokeMethod(dialog, "accept"))
            QTest.qWait(100)
            self.assertEqual(host.index, index)
            self.assertTrue(host.dirty)
            self.assertEqual(host.previewUrl, current_preview)

            click("photoNext" if index == 0 else "photoPrevious")
            self.assertTrue(dialog.property("confirmationEnabled"))
            self.assertTrue(QMetaObject.invokeMethod(dialog, "accept"))
            settled()
            self.assertEqual(host.index, 1 - index)
            self.assertFalse(host.canUndo)
            self.assertFalse(host.canRedo)
            host.rotate()
            destination = self.folder / "edited.png"
            host.saveCopy(QUrl.fromLocalFile(str(destination)))
            settled()
            self.assertTrue(destination.exists())
            self.assertFalse(host.dirty)
            host.setBrightness(25)
            self.assertTrue(host.dirty)
            host.discardEdits()
            self.assertEqual(host.brightness, 0)
            self.assertFalse(host.dirty)
            self.assertFalse(host.canUndo)
            self.assertFalse(host.canRedo)
            for width, height in ((320, 700), (1000, 700)):
                window.resize(width, height)
                QTest.qWait(100)
            self.assertFalse(warnings, warnings)
        finally:
            window.close()
            dispose_native_host(host, engine)

    def test_cancelled_open_picker_keeps_unsaved_edit_and_undo(self):
        another = self.folder / "another photo.png"
        self.assertTrue(read_photo(self.path).save(str(another)))
        host = make_host("photos", reduced_motion=True)
        engine, url = create_engine("photos", host)
        warnings = []
        engine.warnings.connect(lambda errors: warnings.extend(e.toString() for e in errors))
        engine.load(url)
        self.assertTrue(engine.rootObjects(), warnings)
        window = engine.rootObjects()[0]

        def settle_photo():
            for _ in range(200):
                if not host.busy:
                    break
                QTest.qWait(20)
            self.assertFalse(host.busy)

        try:
            host.openFile(QUrl.fromLocalFile(str(self.path)))
            settle_photo()
            host.rotate()
            self.assertTrue(host.dirty)
            window.requestActivate()
            QTest.qWait(60)
            open_file = QKeySequence.keyBindings(QKeySequence.StandardKey.Open)[0]
            open_folder = QKeySequence("Ctrl+Shift+O")
            for title, shortcut in (("사진 열기", open_file), ("사진 폴더 열기", open_folder)):
                picker = next(obj for obj in window.findChildren(QObject)
                              if obj.property("title") == title and obj.metaObject().indexOfMethod("reject()") >= 0)
                QTest.keySequence(window, shortcut)
                QTest.qWait(60)
                self.assertTrue(picker.property("visible"), title)
                self.assertTrue(QMetaObject.invokeMethod(picker, "reject"))
                QTest.qWait(60)
                self.assertFalse(picker.property("visible"))
                self.assertEqual(host.filename, self.path.name)
                self.assertTrue(host.dirty)
                self.assertTrue(host.canUndo)

            # Select the real filename in Qt's offscreen file picker.
            file_dialog = next(obj for obj in window.findChildren(QObject)
                               if obj.property("title") == "사진 열기"
                               and obj.metaObject().indexOfMethod("accept()") >= 0)
            file_dialog.setProperty("currentFolder", QUrl.fromLocalFile(str(self.folder)))
            QTest.keySequence(window, open_file)
            popup = next(w for w in self.app.allWindows() if w.title() == "사진 열기" and w.isVisible())

            def visible_item(parent, matches):
                items = [parent.contentItem()]
                while items:
                    item = items.pop()
                    if item.isVisible() and matches(item):
                        return item
                    items.extend(item.childItems())
                return None

            for _ in range(40):
                filename = visible_item(popup, lambda item: item.property("text") == another.name)
                if filename is not None:
                    break
                QTest.qWait(20)
            self.assertIsNotNone(filename)
            center = filename.mapToScene(filename.boundingRect().center())
            point = QPoint(round(center.x()), round(center.y()))
            QTest.mouseClick(popup, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point)
            QTest.mouseDClick(popup, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point)
            QTest.qWait(80)
            self.assertFalse(file_dialog.property("visible"))
            confirm = visible_item(window, lambda item: item.objectName() == "confirmButton")
            self.assertIsNotNone(confirm)
            self.assertTrue(host.dirty)
            self.assertEqual(host.filename, self.path.name)
            # The offscreen platform leaves focus on the closed transient window.
            window.requestActivate()
            QTest.qWait(30)
            confirm.forceActiveFocus()
            self.assertTrue(confirm.hasActiveFocus())
            QTest.keyClick(window, Qt.Key.Key_Return)
            QTest.qWait(40)
            settle_photo()
            self.assertEqual(host.filename, another.name)
            self.assertFalse(host.dirty)
            self.assertFalse(warnings, warnings)
        finally:
            window.close()
            dispose_native_host(host, engine)

    def test_crop_contact_is_cancelled_on_resize_and_recovers(self):
        host = make_host("photos", reduced_motion=True)
        engine, url = create_engine("photos", host)
        warnings = []
        engine.warnings.connect(lambda errors: warnings.extend(e.toString() for e in errors))
        engine.load(url)
        self.assertTrue(engine.rootObjects(), warnings)
        window = engine.rootObjects()[0]
        try:
            host.openFile(QUrl.fromLocalFile(str(self.path)))
            for _ in range(200):
                if not host.busy:
                    break
                QTest.qWait(20)
            self.assertFalse(host.busy)
            self.assertTrue(host.ready)
            window.resize(1080, 760)
            window.setProperty("showTools", True)
            window.setProperty("cropMode", True)
            window.requestActivate()
            QTest.qWait(80)
            pending = [window.contentItem()]
            crop = None
            while pending:
                item = pending.pop()
                if item.objectName() == "photoCropInput":
                    crop = item
                    break
                pending.extend(item.childItems())
            self.assertIsNotNone(crop)
            self.assertGreater(crop.width(), 100)
            self.assertGreater(crop.height(), 100)

            def point(fraction):
                from PySide6.QtCore import QPointF
                scene = crop.mapToScene(QPointF(crop.width()*fraction, crop.height()*fraction))
                return QPoint(round(scene.x()), round(scene.y()))

            button = Qt.MouseButton.LeftButton
            modifiers = Qt.KeyboardModifier.NoModifier
            QTest.mousePress(window, button, modifiers, point(.2))
            QTest.mouseMove(window, point(.6))
            self.assertTrue(crop.property("pressed"))
            window.resize(900, 700)
            QTest.qWait(80)
            QTest.mouseRelease(window, button, modifiers, point(.7))
            QTest.qWait(60)
            self.assertEqual(host.ratio, "original")
            self.assertFalse(host.dirty)
            self.assertTrue(window.property("cropMode"))

            QTest.mousePress(window, button, modifiers, point(.2))
            QTest.mouseMove(window, point(.7))
            QTest.mouseRelease(window, button, modifiers, point(.7))
            QTest.qWait(60)
            self.assertEqual(host.ratio, "custom")
            self.assertTrue(host.dirty)
            self.assertTrue(host.canUndo)
            self.assertFalse(window.property("cropMode"))
            host.undo()
            self.assertEqual(host.ratio, "original")
            self.assertFalse(host.dirty)
            self.assertFalse(warnings, warnings)
        finally:
            window.close()
            dispose_native_host(host, engine)

    def test_custom_crop_and_rotation(self):
        image = read_photo(self.path)
        crop = compose_crop(120, 80, 'square', .25, .25, .5, .5)
        result = edit_photo(image, 0, crop, 0)
        self.assertEqual((result.width(), result.height()), (40, 40))
        rotated = edit_photo(image, 1, rotate_crop(crop, 120, 80), 0)
        self.assertEqual(rotated.size(), result.size())
        self.assertEqual(result.pixelColor(0, 0).alpha(), 128)
        with self.assertRaises(ValueError):
            compose_crop(120, 80, 'original', .9, .9, .2, .2)

    def test_brightness_drag_and_custom_crop_history(self):
        host = make_host("photos", reduced_motion=True)
        try:
            host.openFile(QUrl.fromLocalFile(str(self.path)))
            for _ in range(200):
                if not host.busy:
                    break
                QTest.qWait(20)
            self.assertTrue(host.ready)
            host.beginBrightness()
            host.previewBrightness(10)
            host.previewBrightness(35)
            self.assertFalse(host.canUndo)
            host.endBrightness()
            self.assertTrue(host.canUndo)
            host.undo()
            self.assertEqual(host.brightness, 0)
            self.assertFalse(host.canUndo)
            host.redo()
            self.assertEqual(host.brightness, 35)
            host.crop(.1, .1, .5, .5)
            self.assertEqual(host.ratio, 'custom')
            host.undo()
            self.assertEqual(host.ratio, 'original')
            host.redo()
            self.assertEqual(host.ratio, 'custom')
            host.discardEdits()
            self.assertFalse(host.dirty)
            self.assertEqual(host.ratio, 'original')
        finally:
            host.wait_for_photos()

    def test_rotation_keeps_exact_pixels_for_presets_and_custom_crop(self):
        from PySide6.QtGui import QTransform
        for width, height in ((120, 80), (121, 81), (80, 120), (1, 17), (17, 1), (3, 3)):
            image = QImage(width, height, QImage.Format.Format_ARGB32)
            for y in range(height):
                for x in range(width):
                    image.setPixelColor(x, y, QColor(x % 256, y % 256, (x+y) % 256, 255))
            for initial in ("original", "square", "4:3", "16:9", (.13, .17, .62, .51)):
                with self.subTest(width=width, height=height, ratio=initial):
                    ratio = initial
                    expected = edit_photo(image, 0, ratio, 0)
                    w, h = width, height
                    for turn in range(1, 5):
                        expected = expected.transformed(QTransform().rotate(90))
                        ratio = rotate_crop(ratio, w, h)
                        w, h = h, w
                        self.assertEqual(edit_photo(image, turn % 4, ratio, 0), expected)
                    self.assertEqual(crop_bounds(width, height, ratio),
                                     crop_bounds(width, height, initial))

    def test_host_rotation_preserves_cropped_area_and_undo(self):
        host = make_host("photos", reduced_motion=True)
        try:
            host.openFile(QUrl.fromLocalFile(str(self.path)))
            for _ in range(200):
                if not host.busy:
                    break
                QTest.qWait(20)
            self.assertTrue(host.ready)
            host.setRatio("16:9")
            before = host.images.edited
            host.rotate()
            self.assertEqual((host.images.edited.width(), host.images.edited.height()),
                             (before.height(), before.width()))
            self.assertEqual(host.ratio, "custom")
            host.undo()
            self.assertEqual(host.ratio, "16:9")
            self.assertEqual(host.images.edited, before)
            host.redo()
            self.assertEqual((host.images.edited.width(), host.images.edited.height()),
                             (before.height(), before.width()))
        finally:
            host.wait_for_photos()

    def test_failed_photo_can_retry_without_leaving_collection(self):
        from PySide6.QtCore import QSize
        bad = self.folder / "bad.png"
        bad.write_bytes(b"not a photo")
        host = make_host("photos", reduced_motion=True)
        engine, url = create_engine("photos", host)
        warnings = []
        engine.warnings.connect(lambda errors: warnings.extend(e.toString() for e in errors))
        engine.load(url)
        self.assertTrue(engine.rootObjects(), warnings)
        window = engine.rootObjects()[0]

        def settled():
            for _ in range(200):
                if not host.busy:
                    break
                QTest.qWait(20)
            self.assertFalse(host.busy)
            QTest.qWait(60)

        try:
            host.openFile(QUrl.fromLocalFile(str(self.path)))
            settled()
            before = host.photos
            index = next(i for i, row in enumerate(before) if row["name"] == bad.name)
            host.select(index)
            settled()
            self.assertFalse(host.ready)
            retry = window.findChild(QObject, "photoRetry")
            self.assertIsNotNone(retry)
            self.assertTrue(retry.isVisible())
            self.assertGreaterEqual(retry.height(), 48)
            def click_retry():
                center = retry.mapToScene(retry.boundingRect().center())
                QTest.mouseClick(window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                                 QPoint(round(center.x()), round(center.y())))
                settled()
            click_retry()
            self.assertFalse(host.ready)
            self.assertEqual(host.photos, before)
            self.assertTrue(read_photo(self.path).save(str(bad)))
            click_retry()
            self.assertTrue(host.ready)
            self.assertEqual(host.index, index)
            self.assertEqual(host.filename, bad.name)
            self.assertFalse(host.dirty)
            self.assertFalse(host.canUndo)
            self.assertFalse(retry.isVisible())
            self.assertNotEqual(host.photos[index]["thumb"], before[index]["thumb"])
            self.assertEqual(host.photos[1-index], before[1-index])
            old = before[index]["thumb"].removeprefix("image://photos/")
            self.assertEqual(host.images.requestImage(old, None, QSize()).size(), QSize(1, 1))
            fresh = host.photos[index]["thumb"].removeprefix("image://photos/")
            self.assertEqual(host.images.requestImage(fresh, None, QSize()).size(), QSize(120, 80))
            host.rotate()
            original = host.previewUrl
            host.select(index)
            self.assertTrue(host.dirty)
            self.assertEqual(host.previewUrl, original)
            host.discardEdits()
            self.assertFalse(warnings, warnings)
        finally:
            window.close()
            dispose_native_host(host, engine)

    def test_rejected_photo_save_never_runs_after_retry(self):
        from threading import Thread
        from unittest.mock import patch
        host = make_host("photos", reduced_motion=True)
        try:
            host._photos = [self.path]
            host._set_photo(0, read_photo(self.path))
            host.rotate()
            self.assertTrue(host.dirty)
            rejected = self.folder / "rejected.png"
            accepted = self.folder / "accepted.png"
            for error in (RuntimeError("thread"), OSError("thread")):
                with patch.object(Thread, "start", side_effect=error):
                    host.saveCopy(QUrl.fromLocalFile(str(rejected)))
                self.assertFalse(host.busy)
                self.assertTrue(host.dirty)
                self.assertIn("다시 시도", host.status)
            host.saveCopy(QUrl.fromLocalFile(str(accepted)))
            host._future.result(timeout=2)
            host._finish()
            self.assertFalse(host.busy)
            self.assertFalse(host.dirty)
            self.assertFalse(rejected.exists())
            self.assertTrue(accepted.is_file())
        finally:
            host.wait_for_photos()

    def test_result_publication_keeps_worker_ownership_until_final_changed(self):
        host = make_host("photos", reduced_motion=True)
        observations = []
        try:
            def complete(value):
                observations.append(("callback", host.busy, value))
                host._start(lambda: 3, lambda _: self.fail("nested request"), "nested")
                host._finish()
                host._status = "committed"

            def changed():
                if not host.busy and host.status == "committed":
                    observations.append(("next", host.busy))
                    host._start(lambda: 4, lambda value: observations.append(("accepted", value)), "next")

            host.changed.connect(changed)
            host._start(lambda: 1, complete, "first")
            host._future.result(timeout=2)
            host._finish()
            self.assertEqual(host.status, "next")
            host._future.result(timeout=2)
            host._finish()
            self.assertEqual(observations, [("callback", True, 1), ("next", False), ("accepted", 4)])
            self.assertFalse(host.busy)
        finally:
            host.wait_for_photos()

    def test_busy_notification_can_close_the_photo_worker(self):
        host = make_host("photos", reduced_motion=True)
        observations = []
        try:
            def changed():
                observations.append((host.busy, host._completion._future is host._future))
                host.wait_for_photos()

            host.changed.connect(changed)
            host._start(lambda: 1, lambda _: self.fail("closed callback"), "busy")
            self.assertEqual(observations, [(True, True)])
            self.assertFalse(host.busy)
            self.assertIsNone(host._callback)
            host._start(lambda: 2, lambda _: self.fail("closed submission"), "closed")
            QTest.qWait(10)
            self.assertEqual(observations, [(True, True)])
        finally:
            host.wait_for_photos()

    def test_completion_error_retires_photo_worker(self):
        host = make_host("photos", reduced_motion=True)
        try:
            def fail(_):
                raise FileExistsError()
            host._start(lambda: 1, fail, "save")
            host._future.result(timeout=2)
            host._finish()
            self.assertFalse(host.busy)
            self.assertIn("같은 이름", host.status)

            def unexpected(_):
                raise TypeError("unexpected")
            host._start(lambda: 1, unexpected, "save")
            host._future.result(timeout=2)
            with self.assertRaises(TypeError):
                host._finish()
            self.assertFalse(host.busy)
            self.assertIsNone(host._callback)
        finally:
            host.wait_for_photos()
