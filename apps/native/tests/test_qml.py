"""Real Qt Quick offscreen smoke with actual key/click events."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_BACKEND", "software")
import unittest
import tempfile
import json
from pathlib import Path
from PySide6.QtCore import QEventLoop, QPoint, QTimer, Qt, QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtTest import QTest
from apps.native.host import make_host, create_engine, dispose_native_host
from apps.native.core import FLAVOURS, contrast

# Hosts finish their work on a worker thread, and several operations sync
# files to disk before they report back. On a shared CI disk one such
# operation was measured at over 4 s, so the loops that wait for a host poll
# every 20 ms for up to 30 s. They stop as soon as the host is idle.
SETTLE_POLLS = 1500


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
        if name in ("calendar", "tasks") and name + "_path" not in options:
            planning_temp = tempfile.TemporaryDirectory()
            self.addCleanup(planning_temp.cleanup)
            options[name + "_path"] = Path(planning_temp.name) / "private/store.sqlite3"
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
        dispose_native_host(self.host, self.engine)
        QTest.qWait(30)
        if self.notes_temp:
            self.notes_temp.cleanup()

    def test_native_teardown_destroys_engine_before_host_on_owner_thread(self):
        from threading import get_ident
        from shiboken6 import isValid

        host = make_host("gallery")
        engine, url = create_engine("gallery", host)
        engine.load(url)
        self.assertTrue(engine.rootObjects())
        events = []
        owner = get_ident()
        engine.destroyed.connect(lambda: events.append(("engine", get_ident())))
        host.destroyed.connect(lambda: events.append(("host", get_ident())))
        dispose_native_host(host, engine)
        self.assertFalse(isValid(engine))
        self.assertFalse(isValid(host))
        self.assertEqual(events, [("engine", owner), ("host", owner)])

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


    def test_fonts_preview_favorites_and_narrow_layout(self):
        storage = tempfile.TemporaryDirectory()
        self.addCleanup(storage.cleanup)
        self.load("fonts", fonts_path=Path(storage.name) / "private/favorites.sqlite3")
        names = self.host.fontFamilies
        self.assertTrue(names, "Qt must see the existing system font catalog")
        self.assertTrue(self.host.favoritesAvailable, self.host.fontStatus)
        self.window.resize(1320, 760)
        QTest.qWait(70)
        self.shortcut(Qt.Key.Key_F)
        self.assertTrue(self.item("fontSearch").hasActiveFocus())
        self.click("fontFamily0")
        self.assertEqual(self.window.property("familyA"), names[0])

        field = self.item("fontSample")
        field.setProperty("text", "한글 ABC <b>plain</b>")
        self.click("fontCompare")
        self.assertTrue(self.window.property("compare"))
        for label in ("A", "B"):
            self.assertEqual(self.item("fontSpecimen" + label).property("text"), field.property("text"))
        self.click("fontChooseB")
        self.click("fontFamily0")
        self.assertEqual(self.window.property("familyB"), names[0])
        field.setProperty("text", "x" * 511 + "😀" + "y")
        self.assertEqual(self.window.property("sample"), "x" * 511)
        field.setProperty("text", "한글 ABC <b>plain</b>")
        self.click("fontFavorite0")
        self.click("fontFavoritesFilter")

        self.window.resize(320, 520)
        QTest.qWait(70)
        font_list = self.item("fontFamilyList")
        self.assertEqual(font_list.property("count"), 1)
        self.assertGreaterEqual(font_list.height(), 48)
        end = font_list.mapToScene(font_list.boundingRect().bottomLeft()).y()
        preview = self.item("fontChooseA").parentItem().parentItem()
        start = preview.mapToScene(preview.boundingRect().topLeft()).y()
        self.assertLessEqual(end, start, "the portrait preview must not overlap the list")
        self.assertEqual(self.window.property("sample"), "한글 ABC <b>plain</b>")
        field.setProperty("text", "한글 ABC\n" * 30)
        field.forceActiveFocus()
        QTest.keyClick(self.window, Qt.Key.Key_End, Qt.KeyboardModifier.ControlModifier)
        QTest.qWait(50)
        cursor = field.property("cursorRectangle")
        cursor_bottom = field.mapToScene(cursor.bottomLeft()).y()
        size_top = self.item("fontSize").mapToScene(self.item("fontSize").boundingRect().topLeft()).y()
        self.assertLess(cursor_bottom, size_top, "the sample editor must scroll to the caret")
        self.assertFalse(self.warnings, self.warnings)


    def test_fonts_catalog_target_and_immediate_keyboard_selection(self):
        storage = tempfile.TemporaryDirectory()
        self.addCleanup(storage.cleanup)
        self.load("fonts", fonts_path=Path(storage.name) / "private/favorites.sqlite3")
        self.window.resize(1320, 820)
        QTest.qWait(70)
        original_a = self.window.property("familyA")
        original_b = self.window.property("familyB")
        query = next((name for name in reversed(self.host.fontFamilies)
                      if len(name) <= 120 and self.host.filterFonts(name, False)
                      and self.host.filterFonts(name, False)[0]["family"] != original_b), None)
        self.assertIsNotNone(query, "Qt smoke needs distinguishable font families")
        expected = self.host.filterFonts(query, False)[0]["family"]
        self.click("fontCompare")
        self.click("fontTargetB")
        self.assertTrue(self.item("fontTargetB").property("primary"))
        search = self.item("fontSearch")
        search.forceActiveFocus()
        search.setProperty("text", query)
        # No qWait: commit before the 120 ms debounce expires.
        QTest.keyClick(self.window, Qt.Key.Key_Return)
        self.assertEqual(self.window.property("familyB"), expected)
        self.assertEqual(self.window.property("familyA"), original_a)
        # Arrow selection must use the pending filter and preserve the A target.
        search.setProperty("text", "")
        QTest.keyClick(self.window, Qt.Key.Key_Down)
        all_names = [row["family"] for row in self.host.filterFonts("", False)]
        next_index = min(len(all_names) - 1, all_names.index(expected) + 1)
        self.assertEqual(self.window.property("familyB"), all_names[next_index])
        self.assertEqual(self.window.property("familyA"), original_a)
        self.assertTrue(search.hasActiveFocus())
        search.setProperty("text", query)
        QTest.keyClick(self.window, Qt.Key.Key_Return)
        self.assertEqual(self.window.property("familyB"), expected)
        self.assertTrue(search.hasActiveFocus())
        search.setProperty("text", "no-such-font-9ac781")
        QTest.keyClick(self.window, Qt.Key.Key_Return)
        self.assertEqual(self.window.property("familyB"), expected)
        search.setProperty("text", "")
        QTest.keyClick(self.window, Qt.Key.Key_Return)
        self.assertEqual(self.window.property("familyB"), expected)
        self.click("fontTargetA")
        self.assertEqual(self.window.property("target"), "A")
        self.window.resize(320, 520)
        QTest.qWait(70)
        for name in ("fontTargetA", "fontTargetB"):
            control = self.item(name)
            self.assertGreaterEqual(control.width(), 48)
            self.assertGreaterEqual(control.height(), 48)
        self.assertFalse(self.warnings, self.warnings)

    def test_fonts_phrase_search_and_immediate_keyboard_selection(self):
        storage = tempfile.TemporaryDirectory()
        self.addCleanup(storage.cleanup)
        self.load("fonts", fonts_path=Path(storage.name) / "private/favorites.sqlite3")
        self.window.resize(1320, 820)
        QTest.qWait(70)
        # Use an installed family's exact name; do not require a particular
        # Korean system font on the CI image.
        from apps.native.font_catalog import key
        family = next(name for name in self.host.fontFamilies if 0 < len(name) <= 118 and '"' not in name)
        query = '"' + family + '"'
        expected = [name for name in self.host.fontFamilies if key(family) in key(name)]
        search = self.item("fontSearch")
        search.forceActiveFocus()
        search.setProperty("text", query)
        QTest.keyClick(self.window, Qt.Key.Key_Return)
        self.assertEqual(self.window.property("familyA"), expected[0])
        self.assertEqual(self.item("fontFamilyList").property("count"), len(expected))
        self.assertTrue(search.hasActiveFocus())
        self.assertIn("초성", search.property("placeholderText"))
        self.assertFalse(self.warnings, self.warnings)

    def test_fonts_empty_filter_recovery_and_unchanged_favorites(self):
        from PySide6.QtTest import QSignalSpy

        storage = tempfile.TemporaryDirectory()
        self.addCleanup(storage.cleanup)
        self.load("fonts", fonts_path=Path(storage.name) / "private/favorites.sqlite3")
        self.window.resize(1320, 820)
        QTest.qWait(70)
        search = self.item("fontSearch")
        script = self.item("fontScript")
        original_family = self.window.property("familyA")
        original_sample = self.window.property("sample")
        spy = QSignalSpy(self.host.favoritesChanged)
        self.host.refreshFontFavorites()
        self.assertEqual(spy.count(), 0)
        self.assertTrue(self.host.setFontFavorite(original_family, True))
        self.assertEqual(spy.count(), 1)
        self.host.refreshFontFavorites()
        self.assertEqual(spy.count(), 1)
        self.click("fontFavoritesFilter")
        script.forceActiveFocus()
        QTest.keyClick(self.window, Qt.Key.Key_Down)
        self.assertNotEqual(self.window.property("script"), "all")
        search.setProperty("text", "no-such-font-9ac781")
        QTest.qWait(200)
        self.assertEqual(self.item("fontFamilyList").property("count"), 0)
        self.assertTrue(self.item("fontClearFilters").isVisible())
        self.click("fontClearFilters")
        self.assertEqual(search.property("text"), "")
        self.assertTrue(search.hasActiveFocus())
        self.assertFalse(self.window.property("onlyFavorites"))
        self.assertEqual(self.window.property("script"), "all")
        self.assertEqual(script.property("currentIndex"), 0)
        self.assertEqual(self.item("fontFamilyList").property("count"), len(self.host.fontFamilies))
        self.assertEqual(self.window.property("familyA"), original_family)
        self.assertEqual(self.window.property("sample"), original_sample)
        self.assertFalse(self.warnings, self.warnings)

    def test_fonts_hidden_specimens_are_dormant_and_keep_selection(self):
        from PySide6.QtTest import QSignalSpy

        storage = tempfile.TemporaryDirectory()
        self.addCleanup(storage.cleanup)
        self.load("fonts", fonts_path=Path(storage.name) / "private/favorites.sqlite3")
        self.window.resize(1320, 820)
        QTest.qWait(70)
        sample = self.item("fontSample")
        a, b = (self.item("fontSpecimen" + label) for label in ("A", "B"))
        title, body = self.item("fontPairTitle"), self.item("fontPairBody")
        styles = self.item("fontStyleB")
        self.assertEqual(styles.property("count"), 0)
        spies = [QSignalSpy(item.textChanged) for item in (a, b, title, body)]
        self.assertTrue(all(spy.isValid() for spy in spies))
        for i in range(32):
            sample.setProperty("text", f"한글 제목 {i}\n본문 {i}")
            self.window.setProperty("previewSize", 20 + i)
        self.assertEqual(spies[0].count(), 32)
        self.assertEqual([spy.count() for spy in spies[1:]], [0, 0, 0])
        self.assertEqual([item.property("text") for item in (b, title, body)], ["", "", ""])

        family = next((name for name in self.host.fontFamilies if len(self.host.fontStyles(name)) > 1), None)
        self.assertIsNotNone(family)
        self.window.setProperty("familyB", family)
        self.assertEqual(styles.property("count"), 0)
        self.click("fontCompare")
        self.assertEqual(b.property("text"), sample.property("text"))
        self.assertGreater(styles.property("count"), 1)
        before = styles.property("currentIndex")
        styles.forceActiveFocus()
        QTest.keyClick(self.window, Qt.Key.Key_Down if before == 0 else Qt.Key.Key_Up)
        chosen = styles.property("currentIndex")
        self.assertNotEqual(chosen, before)
        self.click("fontCompare")
        self.host.refreshFonts()
        self.assertEqual(styles.property("currentIndex"), chosen)
        sample.setProperty("text", "제목\n본문\n두 번째 줄")
        self.assertEqual(b.property("text"), "")
        self.click("fontPair")
        self.assertEqual(styles.property("currentIndex"), chosen)
        self.assertEqual(b.property("text"), sample.property("text"))
        self.assertEqual(title.property("text"), "제목")
        self.assertEqual(body.property("text"), "본문\n두 번째 줄")
        self.click("fontPair")
        self.assertEqual(title.property("text"), "")
        self.assertEqual(body.property("text"), "")
        self.assertEqual(b.property("text"), sample.property("text"))
        self.assertFalse(self.warnings, self.warnings)

    def test_fonts_presets_script_filter_and_style_refresh(self):
        storage = tempfile.TemporaryDirectory()
        self.addCleanup(storage.cleanup)
        self.load("fonts", fonts_path=Path(storage.name) / "private/favorites.sqlite3")
        self.window.resize(1320, 820)
        QTest.qWait(60)
        preset = self.item("fontPreset")
        preset.forceActiveFocus()
        QTest.keyClick(self.window, Qt.Key.Key_Down)
        self.assertIn("가나다라마바사", self.window.property("sample"))
        self.assertEqual(preset.property("currentIndex"), 0)

        script = self.item("fontScript")
        script.forceActiveFocus()
        QTest.keyClick(self.window, Qt.Key.Key_Down)
        QTest.keyClick(self.window, Qt.Key.Key_Down)
        self.assertEqual(self.window.property("script"), "latin")
        listing = self.item("fontFamilyList")
        self.assertEqual(listing.property("count"),
                         len(self.host.filterFontsByScript("", False, "latin")))
        self.assertEqual(self.host.filterFontsByScript("", False, "unknown"), [])

        family = next((name for name in self.host.fontFamilies if len(self.host.fontStyles(name)) > 1), None)
        self.assertIsNotNone(family, "Qt smoke environment needs one family with multiple styles")
        self.window.setProperty("familyA", family)
        self.window.setProperty("familyB", family)
        self.click("fontPair")
        self.assertTrue(self.window.property("compare"))
        self.assertTrue(self.window.property("pairing"))
        self.click("fontPair")
        style_a, style_b = (self.item("fontStyle" + label) for label in ("A", "B"))
        before = style_a.property("currentIndex")
        self.assertEqual(style_b.property("currentIndex"), before)
        style_a.forceActiveFocus()
        key = Qt.Key.Key_Down if before == 0 else Qt.Key.Key_Up
        QTest.keyClick(self.window, key)
        chosen = style_a.property("currentIndex")
        self.assertNotEqual(chosen, before)
        self.assertEqual(style_b.property("currentIndex"), before)

        self.click("fontCoverageCheckA")
        coverage = self.item("fontCoverageA")
        self.assertIn("고유 문자", coverage.property("text"))
        QTest.keyClick(self.window, Qt.Key.Key_F5)
        QTest.qWait(50)
        self.assertEqual(style_a.property("currentIndex"), chosen)
        self.assertEqual(style_b.property("currentIndex"), before)
        self.assertIn("시스템 대체 글꼴", coverage.property("text"))
        self.assertFalse(self.warnings, self.warnings)

    def test_clipboard_manual_capture_filters_and_expiry(self):
        from PySide6.QtCore import QMimeData
        from PySide6.QtGui import QImage, QColor

        class FixtureClipboard:
            def __init__(self):
                self.mime = QMimeData()
                self.mime.setText("<b>한글 ABC</b>")
                self.reads = 0
                self.written = None

            def mimeData(self):
                self.reads += 1
                return self.mime

            def image(self):
                raise AssertionError('image must come from the checked MIME object')

            def setText(self, text):
                self.written = text

            def setImage(self, image):
                self.written = image

        clipboard = FixtureClipboard()
        now = [0]
        self.load("clipboard", clipboard=clipboard, clipboard_clock=lambda: now[0])
        self.window.resize(960, 740)
        QTest.qWait(60)
        self.assertEqual(clipboard.reads, 0)
        self.click("clipCapture")
        self.assertEqual(clipboard.reads, 0)
        self.click("confirmButton")
        self.assertEqual(clipboard.reads, 2)
        self.assertEqual(self.item("clipRows").property("count"), 1)
        self.assertEqual(self.item("clipTextPreview").property("text"), "<b>한글 ABC</b>")
        self.click("clipPin")
        self.click("clipCopy")
        self.assertEqual(clipboard.written, "<b>한글 ABC</b>")
        self.click("clipTransform")
        self.assertEqual(self.item("clipTransformPreview").property("text"), "<b>한글 ABC</b>")
        self.assertEqual(clipboard.written, "<b>한글 ABC</b>")
        QTest.keyClick(self.window, Qt.Key.Key_Escape)
        QTest.qWait(50)
        self.click("clipTransform")
        self.click("clipTransformMode")
        QTest.keyClick(self.window, Qt.Key.Key_End)
        QTest.keyClick(self.window, Qt.Key.Key_Return)
        QTest.qWait(50)
        self.assertEqual(self.item("clipTransformPreview").property("text"), "<b>한글 abc</b>")
        self.assertEqual(clipboard.written, "<b>한글 ABC</b>")
        self.click("clipCopyTransform")
        self.assertEqual(clipboard.written, "<b>한글 abc</b>")
        self.assertEqual(self.item("clipTextPreview").property("text"), "<b>한글 ABC</b>")
        self.click("clipConceal")
        self.assertEqual(self.item("clipTextPreview").property("text"), "")
        self.assertFalse(self.item("clipSearch").isEnabled())
        self.assertFalse(self.item("clipCapture").isEnabled())
        self.assertFalse(self.item("clipCopy").isEnabled())
        self.assertFalse(self.item("clipTransform").isVisible())
        self.assertNotIn("ABC", self.item("clipRow0").property("text"))
        self.click("clipConceal")
        self.assertEqual(self.item("clipTextPreview").property("text"), "<b>한글 ABC</b>")
        clipboard.mime = QMimeData()
        clipboard.mime.setText("secret fixture")
        clipboard.mime.setData("application/x-kde-passwordManagerHint", b"1")
        self.click("clipCapture")
        self.click("confirmButton")
        self.assertEqual(self.item("clipRows").property("count"), 1)
        clipboard.mime = QMimeData()
        image = QImage(16, 12, QImage.Format.Format_ARGB32)
        image.fill(QColor("red"))
        clipboard.mime.setImageData(image)
        self.click("clipCapture")
        self.click("confirmButton")
        self.click("clipKind_image")
        self.assertEqual(self.item("clipRows").property("count"), 1)
        self.assertTrue(self.item("clipImagePreview").property("source").toString().startswith("data:image/png"))
        self.assertTrue(self.item("clipImagePreview").property("imageReady"))
        self.click("clipCopy")
        self.assertEqual(clipboard.written.size(), image.size())
        self.assertEqual(clipboard.written.pixelColor(0, 0), QColor("red"))
        self.click("clipConceal")
        self.assertFalse(self.item("clipImagePreview").property("imageReady"))
        self.assertEqual(self.item("clipImagePreview").property("source").toString(), "")
        self.assertFalse(self.item("clipCopy").property("enabled"))
        hidden = self.host.clipboardHiddenRows("all", False)
        self.assertEqual(len(hidden), 2)
        self.assertTrue(all(set(row) == {"id", "kind", "pinned"} for row in hidden))
        self.click("clipConceal")
        self.assertTrue(self.item("clipImagePreview").property("imageReady"))
        self.window.resize(320, 700)
        QTest.qWait(80)
        now[0] = 900
        QTest.qWait(600)
        self.assertEqual(self.item("clipRows").property("count"), 0)
        self.assertEqual(self.window.property("selectedId"), "")
        self.assertEqual(self.item("clipImagePreview").property("source").toString(), "")
        self.assertFalse(self.item("clipImagePreview").property("imageReady"))
        self.assertFalse(self.warnings, self.warnings)

    def test_clipboard_visible_image_reuses_payload_until_revoked(self):
        import base64
        from unittest.mock import patch
        from PySide6.QtCore import QMimeData
        from PySide6.QtGui import QImage, QColor

        class FixtureClipboard:
            def __init__(self):
                self.mime = QMimeData()
                image = QImage(512, 512, QImage.Format.Format_ARGB32)
                image.fill(QColor("red"))
                self.mime.setImageData(image)
            def mimeData(self):
                return self.mime

        now = [0]
        self.load("clipboard", clipboard=FixtureClipboard(), clipboard_clock=lambda: now[0])
        self.window.resize(960, 740)
        QTest.qWait(60)
        with patch("apps.native.clipboard_host.base64.b64encode", wraps=base64.b64encode) as encode:
            self.click("clipCapture")
            self.click("confirmButton")
            image = self.item("clipImagePreview")
            self.assertTrue(image.property("imageReady"))
            source = image.property("source").toString()
            self.assertTrue(source.startswith("data:image/png"))
            self.assertEqual(encode.call_count, 1)
            for _ in range(20):
                self.window.refresh()
            self.click("clipKind_image")
            self.click("clipPin")
            self.assertEqual(self.item("clipPin").property("text"), "★")
            self.click("clipPinnedFilter")
            self.assertEqual(image.property("source").toString(), source)
            self.assertEqual(encode.call_count, 1)
            self.click("clipConceal")
            self.assertEqual(image.property("source").toString(), "")
            self.assertEqual(self.window.property("detailGeneration"), -1)
            self.assertEqual(encode.call_count, 1)
            self.click("clipConceal")
            self.assertEqual(image.property("source").toString(), source)
            self.assertEqual(encode.call_count, 2)
            self.click("clipPinnedFilter")
            self.click("clipKind_text")
            self.assertEqual(image.property("source").toString(), "")
            self.assertEqual(self.window.property("detailGeneration"), -1)
            self.click("clipKind_image")
            self.click("clipRow0")
            self.assertEqual(encode.call_count, 3)
            now[0] = 900
            QTest.qWait(600)
            self.assertEqual(self.window.property("selectedId"), "")
            self.assertEqual(self.window.property("detailGeneration"), -1)
            self.assertEqual(image.property("source").toString(), "")
            self.assertFalse(image.property("imageReady"))
            self.assertEqual(encode.call_count, 3)
        self.assertFalse(self.warnings, self.warnings)

    def test_clipboard_expiry_and_clear_during_capture_or_transform(self):
        import hashlib
        from unittest.mock import patch
        from PySide6.QtCore import QMimeData
        from apps.native.clipboard_history import transform_text

        class FixtureClipboard:
            def __init__(self):
                self.mime = QMimeData()
                self.mime.setText("private")
                self.before_read = lambda: None
                self.written = None

            def mimeData(self):
                self.before_read()
                return self.mime

            def setText(self, text):
                self.written = text

        clipboard = FixtureClipboard()
        now = [0]
        self.load("clipboard", clipboard=clipboard, clipboard_clock=lambda: now[0])
        clears = []
        self.host.historyCleared.connect(lambda: clears.append(True))
        first = self.host.captureClipboard()
        self.assertTrue(first)
        self.assertTrue(self.host.pinClipboard(first, True))

        now[0] = 899
        original = hashlib.sha256
        def expired(data):
            now[0] = 900
            return original(data)
        with patch("apps.native.clipboard_history.hashlib.sha256", side_effect=expired):
            self.assertEqual(self.host.captureClipboard(), "")
        self.assertEqual(self.host.clipboardRows("", "all", False, False), [])
        self.assertEqual(self.host.clipboardDetail(first), {})
        self.assertEqual(len(clears), 1)

        # An explicit new capture starts a fresh session. A reentrant clear
        # while reading the platform clipboard invalidates that acquisition.
        self.assertTrue(self.host.captureClipboard())
        clipboard.before_read = self.host.clearClipboardHistory
        self.assertEqual(self.host.captureClipboard(), "")
        self.assertEqual(self.host.clipboardRows("", "all", False, False), [])
        self.assertEqual(len(clears), 2)
        clipboard.before_read = lambda: None

        current = self.host.captureClipboard()
        self.assertTrue(current)
        now[0] = 1799
        def transform(data, mode):
            now[0] = 1800
            return transform_text(data, mode)
        with patch("apps.native.clipboard_host.transform_text", side_effect=transform):
            self.assertFalse(self.host.copyClipboardTransform(current, "upper"))
        self.assertIsNone(clipboard.written)
        self.assertEqual(self.host.clipboardDetail(current), {})
        self.assertEqual(len(clears), 3)
        self.assertFalse(self.warnings, self.warnings)

    def test_clipboard_removed_selection_and_transform_are_revoked(self):
        from PySide6.QtCore import QMimeData
        class FixtureClipboard:
            def __init__(self):
                self.mime = QMimeData()
                self.written = []
            def mimeData(self):
                return self.mime
            def setText(self, text):
                self.written.append(text)
        clipboard = FixtureClipboard()
        self.load("clipboard", clipboard=clipboard, clipboard_clock=lambda: 0)
        self.window.resize(960, 740)
        QTest.qWait(60)
        for text in ("first", "second"):
            clipboard.mime.setText(text)
            self.click("clipCapture")
            self.click("confirmButton")
        selected = self.window.property("selectedId")
        button = self.item("clipCopy")
        p = button.mapToScene(button.boundingRect().center())
        point = QPoint(round(p.x()), round(p.y()))
        QTest.mousePress(self.window, Qt.MouseButton.LeftButton, pos=point)
        self.assertTrue(button.property("down"))
        self.assertTrue(self.host.removeClipboard(selected))
        QTest.mouseRelease(self.window, Qt.MouseButton.LeftButton, pos=point)
        QTest.qWait(50)
        self.assertEqual(clipboard.written, [])
        self.assertEqual(self.window.property("selectedId"), "")
        self.assertEqual(self.item("clipTextPreview").property("text"), "")
        self.assertFalse(button.isEnabled())
        self.click("clipRow0")
        self.assertEqual(self.item("clipTextPreview").property("text"), "first")
        self.click("clipTransform")
        self.assertEqual(self.item("clipTransformPreview").property("text"), "first")
        self.assertTrue(self.host.removeClipboard(self.window.property("selectedId")))
        QTest.qWait(80)
        self.assertFalse(self.item("clipCopy").isEnabled())
        self.assertEqual(self.item("clipTextPreview").property("text"), "")
        self.assertEqual(clipboard.written, [])
        self.assertFalse(self.warnings, self.warnings)

    def test_clipboard_keep_pins_clears_filtered_items_and_preserves_deadline(self):
        from PySide6.QtCore import QMimeData

        class FixtureClipboard:
            def __init__(self):
                self.mime = QMimeData()
                self.mime.setText("한글 고정")
            def mimeData(self):
                return self.mime

        clipboard = FixtureClipboard()
        now = [0]
        self.load("clipboard", clipboard=clipboard, clipboard_clock=lambda: now[0])
        self.window.resize(960, 740)
        QTest.qWait(60)
        self.click("clipCapture")
        self.click("confirmButton")
        pinned = self.window.property("selectedId")
        self.click("clipPin")
        self.assertFalse(self.item("clipKeepPinned").isEnabled())
        clipboard.mime.setText("private temporary")
        self.click("clipCapture")
        self.click("confirmButton")
        temporary = self.window.property("selectedId")
        self.item("clipSearch").setProperty("text", "private")
        QTest.qWait(160)
        self.window.resize(320, 700)
        QTest.qWait(60)
        self.click("clipKeepPinned")
        self.click("cancelButton")
        self.assertEqual(self.host.clipboardDetail(temporary)["text"], "private temporary")
        self.click("clipKeepPinned")
        self.click("confirmButton")
        self.assertEqual(self.host.clipboardDetail(temporary), {})
        self.assertEqual(self.host.clipboardDetail(pinned)["text"], "한글 고정")
        self.assertEqual(self.item("clipRows").property("count"), 0)
        self.assertEqual(self.window.property("selectedId"), "")
        self.assertEqual(self.item("clipTextPreview").property("text"), "")
        self.assertEqual(self.item("clipSearch").property("text"), "private")
        self.assertFalse(self.item("clipKeepPinned").isEnabled())
        self.assertEqual(self.host.clipboardSeconds, 900)
        self.assertEqual(clipboard.mime.text(), "private temporary")
        self.item("clipSearch").setProperty("text", "")
        QTest.qWait(160)
        self.assertEqual(self.item("clipRows").property("count"), 1)
        now[0] = 900
        QTest.qWait(600)
        self.assertEqual(self.host.clipboardDetail(pinned), {})
        self.assertFalse(self.warnings, self.warnings)

    def test_clipboard_clear_confirmation_cannot_delete_replacement_session(self):
        from PySide6.QtCore import QMimeData, QObject, QMetaObject

        class FixtureClipboard:
            def __init__(self):
                self.mime = QMimeData()
                self.mime.setText("first session")
            def mimeData(self):
                return self.mime

        clipboard = FixtureClipboard()
        now = [0]
        self.load("clipboard", clipboard=clipboard, clipboard_clock=lambda: now[0])
        self.window.resize(960, 740)
        QTest.qWait(60)
        self.click("clipCapture")
        self.click("confirmButton")
        self.click("clipClear")
        dialog = self.window.findChild(QObject, "clipClearDialog")
        self.assertIsNotNone(dialog)
        self.assertTrue(self.item("confirmButton").isEnabled())
        now[0] = 900
        # A new explicit capture after expiry is not part of the old approval.
        clipboard.mime.setText("replacement session")
        fresh = self.host.captureClipboard()
        self.assertTrue(fresh)
        QTest.qWait(60)
        self.assertFalse(self.item("confirmButton").isEnabled())
        self.assertIn("만료", dialog.property("message"))
        # Programmatic acceptance must also be harmless, not just a disabled button.
        self.assertTrue(QMetaObject.invokeMethod(dialog, "accept"))
        QTest.qWait(60)
        self.assertEqual(self.host.clipboardDetail(fresh)["text"], "replacement session")
        self.click("clipClear")
        self.click("confirmButton")
        self.assertEqual(self.host.clipboardDetail(fresh), {})
        self.assertEqual(clipboard.mime.text(), "replacement session")
        self.assertFalse(self.warnings, self.warnings)

    def test_clipboard_session_end_resets_search_filters(self):
        from PySide6.QtCore import QMimeData

        class FixtureClipboard:
            def __init__(self):
                self.mime = QMimeData()
                self.mime.setText("Mixed Case Fixture")

            def mimeData(self):
                return self.mime

        clipboard = FixtureClipboard()
        now = [0]
        self.load("clipboard", clipboard=clipboard, clipboard_clock=lambda: now[0])
        self.window.resize(960, 740)
        QTest.qWait(60)

        for action in ("clear", "expiry"):
            with self.subTest(action=action):
                self.click("clipCapture")
                self.click("confirmButton")
                self.assertEqual(self.item("clipRows").property("count"), 1)
                self.click("clipPin")
                self.click("clipKind_text")
                self.click("clipPinnedFilter")
                self.item("clipSearch").setProperty("text", "Mixed Case")
                self.window.setProperty("literal", True)
                self.assertEqual(self.window.property("kind"), "text")
                self.assertTrue(self.window.property("pinned"))
                self.assertTrue(self.window.property("literal"))
                QTest.qWait(160)
                self.assertEqual(self.item("clipRows").property("count"), 1)

                if action == "clear":
                    self.click("clipClear")
                    self.click("confirmButton")
                else:
                    now[0] = 900
                    QTest.qWait(600)

                self.assertEqual(self.item("clipRows").property("count"), 0)
                self.assertEqual(self.window.property("selectedId"), "")
                self.assertEqual(self.item("clipSearch").property("text"), "")
                self.assertEqual(
                    (self.window.property("kind"), self.window.property("pinned"),
                     self.window.property("literal")),
                    ("all", False, False),
                )
                self.assertEqual(clipboard.mime.text(), "Mixed Case Fixture")
        self.assertFalse(self.warnings, self.warnings)

    def wait_for_disk(self):
        # Parent the wait objects to the owner-thread host. A completed scan
        # must not leave an active Python-owned timer for worker-thread GC.
        loop = QEventLoop(self.host)
        timer = QTimer(loop)
        timer.setSingleShot(True)
        timer.timeout.connect(loop.quit)

        def on_state_changed():
            if not self.host.diskBusy:
                loop.quit()

        self.host.diskStateChanged.connect(on_state_changed)
        try:
            if self.host.diskBusy:
                timer.start(4000)
                loop.exec()
        finally:
            timer.stop()
            self.host.diskStateChanged.disconnect(on_state_changed)
            loop.deleteLater()
        self.assertFalse(self.host.diskBusy, self.host.diskStatus)
        QTest.qWait(30)

    def test_disk_metrics_categories_chart_and_exact_filtered_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            sub = path / "sub"
            sub.mkdir()
            (sub / "big.EXR").write_bytes(b"x" * 8192)
            exact = path / "한글\tmesh.blend"
            exact.write_bytes(b"y" * 16)
            self.load("disk")
            self.window.resize(980, 720)
            self.assertFalse(self.host.scanDisk(QUrl("https://example.invalid/")))
            self.assertTrue(self.host.scanDisk(QUrl.fromLocalFile(str(path))))
            self.wait_for_disk()
            self.assertEqual(self.host.diskResult["logical"], 8208)
            self.assertEqual(self.item("diskRows").property("count"), 2)
            self.click("diskLogicalMode")
            self.assertTrue(self.window.property("logicalMode"))
            self.click("diskTypes")
            self.assertEqual(self.item("diskRows").property("count"), 2)
            self.assertIn("이미지", self.item("diskRow0").property("text"))
            self.assertIn("3D", self.item("diskRow1").property("text"))

            # At 90 degrees clockwise from the top, the logical ring selects sub.
            ring = self.item("diskRing")
            self.assertTrue(ring.property("available"))
            point = ring.mapToScene(QPoint(round(ring.width() - 10), round(ring.height() / 2)))
            QTest.mouseClick(self.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                             QPoint(round(point.x()), round(point.y())))
            self.wait_for_disk()
            self.assertEqual(self.host.diskResult["path"], str(sub))
            self.click("diskBack")
            self.wait_for_disk()
            self.assertEqual(self.host.diskResult["path"], str(path))
            ring.forceActiveFocus()
            self.assertTrue(ring.hasActiveFocus())
            QTest.keyClick(self.window, Qt.Key.Key_End)
            self.assertEqual(ring.property("focusedSegment"), 1)
            QTest.keyClick(self.window, Qt.Key.Key_Home)
            self.assertEqual(ring.property("focusedSegment"), 0)
            QTest.keyClick(self.window, Qt.Key.Key_Return)
            self.wait_for_disk()
            self.assertEqual(self.host.diskResult["path"], str(sub))
            self.click("diskBack")
            self.wait_for_disk()
            self.assertEqual(self.host.diskResult["path"], str(path))
            self.click("diskChildren")
            self.click("diskLargest")
            self.assertEqual(self.host.diskResult["logicalFiles"][0]["name"], "big.EXR")
            self.item("diskFilter").forceActiveFocus()
            for key in (Qt.Key.Key_M, Qt.Key.Key_E, Qt.Key.Key_S, Qt.Key.Key_H):
                QTest.keyClick(self.window, key)
            QTest.qWait(30)
            self.assertEqual(self.item("diskRows").property("count"), 1)
            self.assertFalse(self.host.copyDiskPath(-1, True, True))
            self.assertIn("복사할 파일", self.item("diskStatus").property("text"))
            self.click("diskRow0")
            self.assertEqual(QGuiApplication.clipboard().text(), str(exact))
            self.assertIn("복사했습니다", self.item("diskStatus").property("text"))
            self.click("diskCopySummary")
            self.assertIn("Marshmallow Disk", QGuiApplication.clipboard().text())
            self.assertIn("8208", QGuiApplication.clipboard().text())
            self.click("diskAllocatedMode")
            self.assertFalse(self.window.property("logicalMode"))
            self.window.resize(320, 700)
            QTest.qWait(80)
            self.assertEqual(self.item("diskRows").property("count"), 1)
            self.assertFalse(self.warnings, self.warnings)

    def test_disk_row_text_follows_semantic_button_colors(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            (path / "mesh.blend").write_bytes(b"x" * 8192)
            self.load("disk")
            self.window.resize(980, 720)
            self.assertTrue(self.host.scanDisk(QUrl.fromLocalFile(str(path))))
            self.wait_for_disk()
            self.click("diskLargest")

            def verify_row(category=False):
                row = self.item("diskRow0")
                title = self.item("diskRowTitle").property("color")
                detail = self.item("diskRowDetail").property("color")
                face = row.property("background").property("color").name()
                if category:
                    self.assertEqual(title.name().lower(), self.host.theme["ink"].lower())
                    self.assertEqual(detail.name().lower(), self.host.theme["muted"].lower())
                else:
                    self.assertEqual(title, row.property("contentInk"))
                    self.assertEqual(detail, row.property("secondaryContentInk"))
                self.assertGreaterEqual(contrast(title.name(), face), 4.5)
                self.assertGreaterEqual(contrast(detail.name(), face), 4.5)

            for flavour in FLAVOURS:
                for dark in (False, True):
                    with self.subTest(flavour=flavour, dark=dark):
                        self.assertTrue(self.host.selectTheme(flavour, dark, 16, True))
                        QTest.qWait(30)
                        self.click("diskTypes")
                        self.assertFalse(self.item("diskRow0").isEnabled())
                        verify_row(category=True)
                        self.click("diskLargest")
                        verify_row()
                        self.click("diskRow0")
                        row = self.item("diskRow0")
                        self.assertTrue(row.property("primary"))
                        verify_row()
                        p = row.mapToScene(row.boundingRect().center())
                        point = QPoint(round(p.x()), round(p.y()))
                        QTest.mousePress(self.window, Qt.MouseButton.LeftButton,
                                         Qt.KeyboardModifier.NoModifier, point)
                        try:
                            self.assertTrue(row.property("down"))
                            verify_row()
                        finally:
                            QTest.mouseRelease(self.window, Qt.MouseButton.LeftButton,
                                               Qt.KeyboardModifier.NoModifier, point)
                        QTest.qWait(30)
                        self.assertEqual(QGuiApplication.clipboard().text(), str(path / "mesh.blend"))
            self.assertFalse(self.warnings, self.warnings)

    def test_disk_row_press_cannot_inherit_a_changed_filter_or_scan(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            first, second = path / "alpha.txt", path / "beta.txt"
            first.write_bytes(b"x" * 8192)
            second.write_bytes(b"y" * 4096)
            self.load("disk")
            self.window.resize(980, 720)
            self.assertTrue(self.host.scanDisk(QUrl.fromLocalFile(str(path))))
            self.wait_for_disk()
            self.click("diskLogicalMode")
            self.click("diskLargest")
            row = self.item("diskRow0")
            self.assertIn("alpha.txt", row.property("text"))
            point = row.mapToScene(row.boundingRect().center())
            point = QPoint(round(point.x()), round(point.y()))
            clipboard = QGuiApplication.clipboard()
            clipboard.setText("sentinel")
            QTest.mousePress(self.window, Qt.MouseButton.LeftButton,
                             Qt.KeyboardModifier.NoModifier, point)
            try:
                self.window.setProperty("filterText", "beta")
                QTest.qWait(30)
            finally:
                QTest.mouseRelease(self.window, Qt.MouseButton.LeftButton,
                                   Qt.KeyboardModifier.NoModifier, point)
            QTest.qWait(30)
            self.assertEqual(clipboard.text(), "sentinel")
            self.assertIn("beta.txt", self.item("diskRow0").property("text"))
            self.click("diskRow0")
            self.assertEqual(clipboard.text(), str(second))
            previous = self.host.diskResult["generation"]
            first.write_bytes(b"x")
            self.assertTrue(self.host.refreshDisk())
            self.wait_for_disk()
            self.assertGreater(self.host.diskResult["generation"], previous)
            clipboard.setText("sentinel")
            self.assertFalse(self.host.copyDiskPath(0, True, True, previous))
            self.assertEqual(clipboard.text(), "sentinel")
            self.assertFalse(self.warnings, self.warnings)

    def test_disk_search_is_scoped_to_successful_folder_navigation(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            sub = path / "subfolder"
            sub.mkdir()
            (sub / "content.txt").write_text("data")
            (path / "other.txt").write_text("other")
            self.load("disk")
            self.window.resize(980, 720)
            self.assertTrue(self.host.scanDisk(QUrl.fromLocalFile(str(path))))
            self.wait_for_disk()
            field = self.item("diskFilter")
            field.forceActiveFocus()
            for key in (Qt.Key.Key_S, Qt.Key.Key_U, Qt.Key.Key_B):
                QTest.keyClick(self.window, key)
            self.assertEqual(self.window.property("filterText").lower(), "sub")
            self.assertEqual(self.item("diskRows").property("count"), 1)
            self.click("diskCancel")  # Same-folder refresh retains search.
            self.wait_for_disk()
            self.assertEqual(self.window.property("filterText").lower(), "sub")
            self.assertEqual(self.item("diskRows").property("count"), 1)
            self.click("diskRow0")
            self.wait_for_disk()
            self.assertEqual(self.host.diskResult["path"], str(sub))
            self.assertEqual(self.window.property("filterText"), "")
            self.assertEqual(field.property("text"), "")
            self.assertEqual(self.item("diskRows").property("count"), 1)
            self.click("diskBack")
            self.wait_for_disk()
            self.assertEqual(self.host.diskResult["path"], str(path))
            self.assertEqual(self.item("diskRows").property("count"), 2)
            self.assertFalse(self.warnings, self.warnings)

    def test_disk_observation_and_replaced_root_keep_previous_result(self):
        from unittest.mock import patch
        from apps.native.disk_scan import scan

        with tempfile.TemporaryDirectory() as tmp:
            prior = Path(tmp) / "prior"
            prior.mkdir()
            child = prior / "child"
            child.mkdir()
            replaced = Path(tmp) / "replaced"
            replaced.mkdir()
            for folder in (child, replaced):
                for index in range(256):
                    (folder / str(index)).write_bytes(b"x")

            os.utime(child, ns=(1_000_000_000, 1_000_000_000))

            def observe_change(path, cancelled, progress):
                def change(count):
                    progress(count)
                    (child / "new").write_bytes(b"new")

                return scan(path, cancelled, progress=change)

            self.load("disk")
            with patch("apps.native.disk_host.scan", side_effect=observe_change):
                self.assertTrue(self.host.scanDisk(QUrl.fromLocalFile(str(prior))))
                self.wait_for_disk()
            self.assertFalse(self.host.diskResult["complete"])
            self.assertTrue(self.item("diskPartial").isVisible())
            self.assertIn("폴더 변경 감지", self.item("diskPartial").property("text"))

            def replace_root(path, cancelled, progress):
                def replace(count):
                    progress(count)
                    replaced.rename(replaced.with_name("moved"))
                    replaced.mkdir()

                return scan(path, cancelled, progress=replace)

            with patch("apps.native.disk_host.scan", side_effect=replace_root):
                self.assertTrue(self.host.scanDisk(QUrl.fromLocalFile(str(replaced))))
                self.wait_for_disk()
            self.assertEqual(self.host.diskResult["path"], str(prior))
            self.assertIn("교체되었습니다", self.item("diskStatus").property("text"))
            self.assertTrue(self.item("diskPartial").isVisible())
            self.assertFalse(self.warnings, self.warnings)

    def test_reader_subscription_flags_and_narrow(self):
        from apps.native.reader_core import parse_feed
        raw = b'<rss version="2.0"><channel><title>Fixture</title><item><guid>id</guid><title>Article</title><description>&lt;b&gt;Body&lt;/b&gt;</description></item></channel></rss>'
        calls = []

        def fixture(url):
            calls.append(url)
            return parse_feed(raw, url)

        with tempfile.TemporaryDirectory() as tmp:
            self.load("reader", reader_path=Path(tmp)/"private/feeds.sqlite3", reader_fetcher=fixture)
            self.window.resize(1060, 760)
            QTest.qWait(100)
            self.assertEqual(calls, [])
            self.click("readerSubscribe")
            field = self.item("readerFeedUrl")
            confirm = self.item("readerConfirmSubscription")
            self.assertFalse(confirm.isEnabled())
            QTest.keyClick(self.window, Qt.Key.Key_Return)
            self.assertEqual(calls, [])
            field.setProperty("text", "https://example.org/feed")
            self.assertTrue(confirm.isEnabled())
            self.click("readerConfirmSubscription")

            def settle():
                if self.host.readerBusy:
                    loop = QEventLoop()

                    def on_idle():
                        if not self.host.readerBusy:
                            loop.quit()

                    self.host.readerStateChanged.connect(on_idle)
                    QTimer.singleShot(4000, loop.quit)
                    loop.exec()
                    self.host.readerStateChanged.disconnect(on_idle)
                self.assertFalse(self.host.readerBusy, self.host.readerStatus)
                QTest.qWait(80)

            settle()
            self.assertEqual(len(calls), 1)
            self.assertEqual(self.item("readerRows").property("count"), 1)
            self.click("readerRow0")
            self.assertEqual(self.item("readerArticleBody").property("text"), "Body")
            self.click("readerStar")
            self.click("readerMarkRead")
            self.click("readerRefresh")
            settle()
            self.click("readerFilter_unread")
            self.assertEqual(self.item("readerRows").property("count"), 0)
            self.click("readerFilter_starred")
            self.assertEqual(self.item("readerRows").property("count"), 1)
            self.click("readerRow0")
            self.window.resize(320, 700)
            QTest.qWait(100)
            self.assertEqual(self.item("readerArticleBody").property("text"), "Body")
            self.window.resize(1060, 760)
            from PySide6.QtCore import QUrl
            opml = Path(tmp) / "import.opml"
            opml.write_text('<opml><body><outline text="Other" xmlUrl="https://example.com/rss"/></body></opml>')
            previous = len(calls)
            self.assertTrue(self.host.importReaderOpml(QUrl.fromLocalFile(str(opml))))
            self.assertEqual(len(calls), previous)
            self.assertEqual(len(self.host.readerFeeds), 2)
            export = Path(tmp) / "export.opml"
            self.assertTrue(self.host.exportReaderOpml(QUrl.fromLocalFile(str(export))))
            self.assertFalse(self.host.exportReaderOpml(QUrl.fromLocalFile(str(export))))
            self.assertTrue(self.host.refreshAllReader())
            settle()
            self.assertEqual(len(calls), previous + 2)
            self.assertEqual(self.item("readerRows").property("count"), 1)
            self.assertFalse(self.warnings, self.warnings)

    def test_reader_focus_entry_and_subscription_removal_recover_list(self):
        from apps.native.reader_core import ReaderStore
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "private/feeds.sqlite3"
            store = ReaderStore(path)
            try:
                store.merge("https://example.org/one", "One", [
                    dict(key="a", title="First", link="", body="Body", published="")])
                store.merge("https://example.org/two", "Two", [
                    dict(key="b", title="Second", link="", body="Body", published="")])
            finally:
                store.close()
            self.load("reader", reader_path=path)
            self.window.resize(1060, 760)
            QTest.qWait(100)
            self.assertEqual(self.window.property("selectedId"), "")
            self.click("readerFocusReading")
            self.assertTrue(self.window.property("focusReading"))
            self.assertTrue(self.window.property("selectedId"))
            self.click("readerFocusReading")
            self.window.setProperty("feed", self.host.readerFeeds[0]["id"])
            self.window.refresh(0, 0)
            QTest.qWait(50)
            self.click("readerFocusReading")
            self.click("readerRemoveFeed")
            self.click("confirmButton")
            self.assertEqual(self.window.property("feed"), "")
            self.assertEqual(self.window.property("selectedId"), "")
            self.assertFalse(self.window.property("focusReading"))
            self.assertEqual(self.window.property("pageOffset"), 0)
            self.assertEqual(self.item("readerRows").property("count"), 1)
            self.assertFalse(self.warnings, self.warnings)

    def test_reader_page_navigation_and_cross_page_reading(self):
        from apps.native.reader_core import ReaderStore
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"private/feeds.sqlite3"
            store = ReaderStore(path)
            try:
                for f in range(3):
                    store.merge(f"https://example.org/{f}", f"Feed {f}", [
                        dict(key=str(i), title=f"Article {i}", link="", body="Body", published="")
                        for i in range(200)])
            finally:
                store.close()
            self.load("reader", reader_path=path)
            self.window.resize(1060, 760)
            QTest.qWait(80)
            self.assertEqual(self.item("readerRows").property("count"), 100)
            self.assertEqual(self.window.property("pageTotal"), 600)
            self.click("readerRow0")
            self.assertFalse(self.item("readerPreviousArticle").isEnabled())
            self.assertTrue(self.item("readerNextArticle").isEnabled())
            self.assertIn("1 / 600", self.item("readerArticlePosition").property("text"))
            QTest.keyClick(self.window, Qt.Key.Key_Right, Qt.KeyboardModifier.AltModifier)
            QTest.qWait(30)
            self.assertIn("2 / 600", self.item("readerArticlePosition").property("text"))
            QTest.keyClick(self.window, Qt.Key.Key_Left, Qt.KeyboardModifier.AltModifier)
            QTest.qWait(30)
            self.assertFalse(self.item("readerPreviousArticle").isEnabled())
            self.click("readerNextPage")
            self.assertEqual(self.window.property("pageOffset"), 100)
            self.click("readerRow0")
            self.click("readerFocusReading")
            self.assertTrue(self.window.property("focusReading"))
            # A failed local page read must not interrupt focused reading or
            # make the retry fetch the remote feed instead of the intended page.
            import sqlite3
            from unittest.mock import Mock, patch
            old_article = self.window.property("selectedId")
            old_body = self.item("readerArticleBody").property("text")
            with patch.object(self.host, "_fetcher", Mock()) as fetcher:
                with patch.object(self.host._store, "article_page", side_effect=sqlite3.OperationalError("fixture")):
                    self.click("readerPreviousArticle")
                self.assertTrue(self.window.property("pageError"))
                self.assertEqual(self.window.property("pageOffset"), 100)
                self.assertEqual(self.window.property("selectedId"), old_article)
                self.assertEqual(self.item("readerArticleBody").property("text"), old_body)
                self.assertTrue(self.window.property("focusReading"))
                self.assertFalse(self.item("readerPreviousArticle").isEnabled())
                self.assertFalse(self.item("readerMarkRead").isEnabled())
                self.assertFalse(self.item("readerStar").isEnabled())
                self.assertTrue(self.item("readerRetryPage").isVisible())
                self.click("readerRetryPage")
                fetcher.assert_not_called()
            self.assertFalse(self.window.property("pageError"))
            self.assertEqual(self.window.property("pageOffset"), 0)
            self.assertTrue(self.window.property("focusReading"))
            self.assertEqual(self.window.property("selectedId"),
                             self.host.readerPage("", "all", "", False, False, 0)["rows"][-1]["id"])
            self.click("readerNextArticle")
            self.assertEqual(self.window.property("pageOffset"), 100)
            self.assertTrue(self.window.property("focusReading"))
            self.assertEqual(self.window.property("selectedId"),
                             self.host.readerPage("", "all", "", False, False, 100)["rows"][0]["id"])
            self.click("readerFocusReading")
            self.assertFalse(self.window.property("focusReading"))
            self.click("readerMarkPage")
            self.click("confirmButton")
            self.assertEqual(self.host.readerPage("", "unread", "", False, False, 0)["total"], 500)
            marked = self.host.readerPage("", "all", "", False, False, 100)["rows"]
            self.assertTrue(all(not row["unread"] for row in marked))
            self.click("readerFilter_starred")
            self.assertEqual(self.window.property("pageOffset"), 0)
            self.assertEqual(self.item("readerRows").property("count"), 0)
            self.assertFalse(self.item("readerPreviousArticle").isEnabled())
            self.assertFalse(self.item("readerNextArticle").isEnabled())
            self.assertFalse(self.warnings, self.warnings)

    def test_reader_matching_batch_pins_ids_across_pages_and_invalidates_changed_search(self):
        from apps.native.reader_core import ReaderStore

        def article(key, title):
            return dict(key=key, title=title, link="", body="", published="")

        def search(text):
            self.item("readerSearch").setProperty("text", text)
            QTest.qWait(200)

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "private" / "feeds.sqlite3"
            url = "https://example.org/feed"
            other = ReaderStore(path)
            self.addCleanup(other.close)
            other.merge(url, "Feed", [article(str(i), f"Matching {i}") for i in range(125)]
                        + [article("excluded", "Excluded")])
            starred = other.article_page(query="Matching")["rows"][0]["id"]
            other.flag(starred, "starred", True)
            self.load("reader", reader_path=path)
            self.window.resize(1060, 760)
            QTest.qWait(80)
            self.shortcut(Qt.Key.Key_F)
            self.assertTrue(self.item("readerSearch").hasActiveFocus())
            for char in "matching":
                QTest.keyClick(self.window, getattr(Qt.Key, f"Key_{char.upper()}"))
            QTest.qWait(200)
            self.assertEqual(self.window.property("pageTotal"), 125)
            self.assertEqual(self.item("readerRows").property("count"), 100)
            self.click("readerRow0")
            self.assertEqual(self.window.property("selectedId"), starred)
            search("Matching 0")
            self.assertEqual(self.window.property("selectedId"), starred)
            search("Excluded")
            self.assertEqual(self.window.property("selectedId"), "")
            search("Matching")
            self.click("readerNextPage")
            self.assertEqual(self.window.property("pageOffset"), 100)

            self.click("readerMarkMatching")
            self.assertIn("125", self.item("mallowDialogMessage").property("text"))
            search("Excluded")
            self.assertFalse(self.window.property("readerDialogVisible"))
            self.assertEqual(other.article_page(mode="unread")["total"], 126)

            search("Matching")
            self.click("readerNextPage")
            self.click("readerMarkMatching")
            self.assertTrue(self.item("cancelButton").hasActiveFocus())
            QTest.keyClick(self.window, Qt.Key.Key_Escape)
            QTest.qWait(80)
            self.assertFalse(self.window.property("readerDialogVisible"))
            self.assertEqual(other.article_page(mode="unread")["total"], 126)

            self.click("readerMarkMatching")
            self.assertIn("125", self.item("mallowDialogMessage").property("text"))
            other.merge(url, "Feed", [article("late", "Matching late")], existing=True)
            self.host.reloadReader()
            self.assertIn("125", self.item("mallowDialogMessage").property("text"))
            self.click("confirmButton")
            self.assertEqual(other.article_page(mode="unread")["total"], 2)
            self.assertEqual(other.article_page(mode="unread", query="Matching")["rows"][0]["title"],
                             "Matching late")
            self.assertTrue(other.detail(starred)["starred"])
            self.assertFalse(other.detail(starred)["unread"])
            self.assertEqual(self.window.property("pageOffset"), 100)
            self.click("readerPreviousPage")
            self.assertEqual(self.item("readerRows").property("count"), 100)
            self.assertFalse(self.warnings, self.warnings)

    def test_reader_metadata_updates_preserve_scroll_until_article_changes(self):
        from apps.native.reader_core import ReaderStore
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "private/feeds.sqlite3"
            store = ReaderStore(path)
            try:
                store.merge("https://example.org/feed", "Feed", [
                    dict(key=str(i), title=f"Article {i}", link="",
                         body="Long article paragraph. " * 400, published="")
                    for i in range(2)])
            finally:
                store.close()
            self.load("reader", reader_path=path)
            self.window.resize(1060, 760)
            QTest.qWait(100)
            self.click("readerRow0")
            flick = self.item("readerArticleScroll").property("contentItem")
            self.assertGreater(flick.property("contentHeight"), flick.height() + 100)
            scroll = self.item("readerArticleScroll")
            scroll.forceActiveFocus()
            QTest.keyClick(self.window, Qt.Key.Key_End)
            QTest.qWait(30)
            self.assertAlmostEqual(flick.property("contentY"),
                                   flick.property("originY") + flick.property("contentHeight") - flick.height(), delta=1)
            QTest.keyClick(self.window, Qt.Key.Key_Home)
            self.assertAlmostEqual(flick.property("contentY"), flick.property("originY"), delta=1)
            QTest.keyClick(self.window, Qt.Key.Key_PageDown)
            self.assertGreater(flick.property("contentY"), flick.property("originY") + 10)
            QTest.keyClick(self.window, Qt.Key.Key_Home)
            QTest.keyClick(self.window, Qt.Key.Key_Down)
            self.assertGreater(flick.property("contentY"), flick.property("originY"))
            QTest.keyClick(self.window, Qt.Key.Key_Up)
            self.assertAlmostEqual(flick.property("contentY"), flick.property("originY"), delta=1)
            flick.setProperty("contentY", 100)
            self.click("readerStar")
            self.assertAlmostEqual(flick.property("contentY"), 100, delta=1)
            self.click("readerMarkRead")
            self.assertAlmostEqual(flick.property("contentY"), 100, delta=1)
            # Programmatic flick models touch inertia without relying on the
            # offscreen platform to synthesize a native touch device.
            flick.flick(0, -1800)
            QTest.qWait(30)
            self.assertTrue(flick.property("flicking"))
            self.window.stepArticle(1)
            self.assertFalse(flick.property("flicking"))
            QTest.qWait(200)
            self.assertAlmostEqual(flick.property("contentY"), flick.property("originY"), delta=1)
            self.assertFalse(self.warnings, self.warnings)

    def test_reader_current_page_batch_clamps_unread_page(self):
        from contextlib import closing
        from apps.native.reader_core import ReaderStore

        storage = tempfile.TemporaryDirectory()
        self.addCleanup(storage.cleanup)
        path = Path(storage.name) / "private" / "feeds.sqlite3"
        with closing(ReaderStore(path)) as store:
            store.merge("https://example.org/feed", "Feed", [
                dict(key=str(i), title=f"Article {i}", link="", body="Body", published="")
                for i in range(125)])
        self.load("reader", reader_path=path)
        self.window.resize(1060, 760)
        QTest.qWait(80)
        self.click("readerFilter_unread")
        self.click("readerNextPage")
        self.assertEqual(self.item("readerPageRange").property("text"), "101–125 / 125")
        self.click("readerRow0")
        selected = self.window.property("selectedId")
        self.assertTrue(selected)
        self.click("readerStar")
        self.click("readerMarkPage")
        self.assertIn("25", self.item("mallowDialogMessage").property("text"))
        self.click("confirmButton")
        self.assertFalse(self.window.property("readerDialogVisible"))
        self.assertEqual(self.window.property("pageOffset"), 0)
        self.assertEqual(self.window.property("pageTotal"), 100)
        self.assertEqual(self.window.property("selectedId"), "")
        detail = self.host.readerDetail(selected)
        self.assertTrue(detail["starred"])
        self.assertFalse(detail["unread"])
        self.assertFalse(self.warnings, self.warnings)

    def test_reader_batch_failure_and_stop(self):
        from threading import Event
        from PySide6.QtCore import QUrl
        from apps.native.reader_core import parse_feed
        calls = []
        entered, release = Event(), Event()
        phase = ["failure"]
        raw = b'<rss><channel><title>Fixture</title><item><guid>1</guid><title>Article</title></item></channel></rss>'

        def fixture(url):
            calls.append(url)
            if phase[0] == "stop":
                entered.set()
                if not release.wait(5):
                    raise ValueError("fixture timeout")
            elif url.endswith("/a"):
                raise ValueError("fixture failure")
            return parse_feed(raw, url)

        with tempfile.TemporaryDirectory() as tmp:
            self.load("reader", reader_path=Path(tmp)/"private/feeds.sqlite3", reader_fetcher=fixture)
            try:
                opml = Path(tmp) / "subscriptions.opml"
                opml.write_text('<opml><body><outline text="A" xmlUrl="https://example.org/a"/><outline text="B" xmlUrl="https://example.org/b"/></body></opml>')
                self.assertTrue(self.host.importReaderOpml(QUrl.fromLocalFile(str(opml))))
                self.assertTrue(self.host.refreshAllReader())
                for _ in range(100):
                    if not self.host.readerBusy:
                        break
                    QTest.qWait(30)
                self.assertFalse(self.host.readerBusy)
                self.assertEqual(len(calls), 2)
                self.assertIn("성공 1 · 실패 1", self.host.readerStatus)
                phase[0] = "stop"
                calls.clear()
                self.assertTrue(self.host.refreshAllReader())
                self.assertTrue(entered.wait(2))
                self.host.stopReaderBatch()
                release.set()
                for _ in range(100):
                    if not self.host.readerBusy:
                        break
                    QTest.qWait(30)
                self.assertFalse(self.host.readerBusy)
                self.assertEqual(len(calls), 1)
                self.assertIn("미실행 1", self.host.readerStatus)
                self.assertFalse(self.warnings, self.warnings)
            finally:
                release.set()


    def test_archive_confirmation_is_bound_to_exact_selection(self):
        import zipfile
        from PySide6.QtCore import QObject
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            first = root / "first%2.txt"
            second = root / "second.txt"
            first.write_text("first")
            second.write_text("second")
            dest = root / "destination%3"
            dest.mkdir()
            self.load("archive")
            self.window.resize(900, 720)
            QTest.qWait(80)
            self.assertTrue(self.host.chooseArchiveSource(QUrl.fromLocalFile(str(first))))
            self.assertTrue(self.host.chooseArchiveDestination(QUrl.fromLocalFile(str(dest))))
            output = self.item("archiveOutput")
            output.setProperty("text", "result%4.zip")
            dialog = self.window.findChild(QObject, "archiveRunConfirm")
            self.assertIsNotNone(dialog)
            self.click("archiveRun")
            original = dialog.property("message")
            self.assertEqual(original.splitlines()[:3], [
                f"원본: {first}", f"저장 대상: {dest / 'result%4.zip'}", "방식: Deflate 압축"
            ])
            self.assertTrue(dialog.property("confirmationEnabled"))
            self.assertTrue(self.host.chooseArchiveSource(QUrl.fromLocalFile(str(second))))
            self.assertTrue(self.host.chooseArchiveSource(QUrl.fromLocalFile(str(first))))
            QTest.qWait(30)
            self.assertFalse(dialog.property("confirmationEnabled"))
            self.assertFalse(self.item("confirmButton").isEnabled())
            self.assertIn(str(first), dialog.property("message"))
            self.assertIn("다시 확인", dialog.property("message"))
            # Programmatic accept bypasses button.enabled; the slot must
            # independently reject a stale approval.
            dialog.accept()
            QTest.qWait(100)
            self.assertFalse(self.host.archiveBusy)
            self.assertFalse((dest / "result%4.zip").exists())
            self.click("archiveRun")
            output.setProperty("text", "changed.zip")
            output.setProperty("text", "result%4.zip")
            QTest.qWait(30)
            self.assertFalse(dialog.property("confirmationEnabled"))
            self.click("cancelButton")
            self.click("archiveRun")
            self.assertTrue(dialog.property("confirmationEnabled"))
            self.click("confirmButton")
            for _ in range(100):
                if not self.host.archiveBusy:
                    break
                QTest.qWait(30)
            self.assertFalse(self.host.archiveBusy)
            with zipfile.ZipFile(dest / "result%4.zip") as archive:
                self.assertEqual(archive.namelist(), [first.name])
                self.assertEqual(archive.read(first.name), b"first")
            self.assertFalse((dest / "changed.zip").exists())
            self.assertFalse(self.warnings, self.warnings)

    def test_archive_manager_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "작업.txt"
            source.write_bytes(b"hello")
            self.load("archive")
            self.window.resize(900, 720)

            def settle():
                for _ in range(100):
                    if not self.host.archiveBusy:
                        break
                    QTest.qWait(40)
                self.assertFalse(self.host.archiveBusy)
                QTest.qWait(80)

            self.assertFalse(self.host.chooseArchiveSource(QUrl("https://example.invalid/")))
            self.assertTrue(self.host.chooseArchiveSource(QUrl.fromLocalFile(str(source))))
            self.assertTrue(self.host.chooseArchiveDestination(QUrl.fromLocalFile(str(root))))
            self.item("archiveOutput").setProperty("text", "작업.zip")
            self.click("archiveRun")
            self.click("confirmButton")
            settle()
            archive = root / "작업.zip"
            self.assertTrue(archive.is_file())
            self.click("archiveExtract")
            self.assertTrue(self.host.chooseArchiveSource(QUrl.fromLocalFile(str(archive))))
            settle()
            self.assertEqual(self.item("archiveRows").property("count"), 1)
            from PySide6.QtTest import QSignalSpy
            catalog_spy = QSignalSpy(self.host.archiveCatalogChanged)
            state_spy = QSignalSpy(self.host.archiveChanged)
            search = self.item("archiveSearch")
            search.forceActiveFocus()
            QTest.keyClick(self.window, Qt.Key.Key_Z)
            QTest.qWait(50)
            self.assertEqual(self.item("archiveRows").property("count"), 0)
            self.click("archiveClearFilters")
            self.assertEqual(search.property("text"), "")
            self.assertTrue(search.hasActiveFocus())
            self.assertEqual(self.item("archiveRows").property("count"), 1)
            self.window.setProperty("query", "txt ㅈㅇ")
            QTest.qWait(50)
            self.assertEqual(self.item("archiveRows").property("count"), 1)
            self.window.setProperty("query", '"ㅈㅇ"')
            QTest.qWait(50)
            self.assertEqual(self.item("archiveRows").property("count"), 0)
            self.window.setProperty("query", "ㅈㅇ")
            QTest.qWait(50)
            self.assertEqual(self.item("archiveRows").property("count"), 1)
            self.window.setProperty("query", "txt 작업")
            QTest.qWait(50)
            self.assertEqual(self.item("archiveRows").property("count"), 1)
            self.window.setProperty("query", '"txt 작업"')
            QTest.qWait(50)
            self.assertEqual(self.item("archiveRows").property("count"), 0)
            self.click("archiveClearFilters")
            self.click("archiveFilesOnly")
            self.click("archiveVerify")
            settle()
            self.assertTrue(self.host.archiveVerified)
            self.assertGreater(state_spy.count(), 0)
            self.assertEqual(catalog_spy.count(), 0)
            self.assertTrue(self.window.property("filesOnly"))
            # A different catalog invalidates the previous view filters.
            self.assertTrue(self.host.chooseArchiveSource(QUrl.fromLocalFile(str(archive))))
            settle()
            self.assertEqual(catalog_spy.count(), 2)
            self.assertFalse(self.window.property("filesOnly"))
            self.assertEqual(self.item("archiveRows").property("count"), 1)
            self.click("archiveVerify")
            settle()
            self.assertTrue(self.host.archiveVerified)
            self.assertFalse((root / "unpacked").exists())
            self.item("archiveOutput").setProperty("text", "unpacked")
            self.click("archiveRun")
            self.click("confirmButton")
            settle()
            self.assertEqual((root / "unpacked/작업.txt").read_bytes(), b"hello")
            self.window.resize(320, 700)
            QTest.qWait(80)
            self.assertFalse(self.warnings, self.warnings)


    def _settle_archive(self):
        for _ in range(250):
            if not self.host.archiveBusy:
                break
            QTest.qWait(20)
        self.assertFalse(self.host.archiveBusy)
        QTest.qWait(60)  # Deliver layout and focus updates.

    def _archive_item_bounds(self, name, interactive=False):
        from PySide6.QtCore import QRectF

        item = self.item(name)
        bounds = item.mapRectToScene(QRectF(0, 0, item.width(), item.height()))
        self.assertTrue(item.isVisible() and not bounds.isEmpty(), name)
        window = QRectF(0, 0, self.window.width(), self.window.height())
        self.assertTrue(window.adjusted(-0.5, -0.5, 0.5, 0.5).contains(bounds),
                        (name, bounds, window))
        parent = item.parentItem()
        while parent:
            if parent.clip():
                clip = parent.mapRectToScene(QRectF(0, 0, parent.width(), parent.height()))
                self.assertTrue(clip.adjusted(-0.5, -0.5, 0.5, 0.5).contains(bounds),
                                (name, bounds, clip))
            parent = parent.parentItem()
        if interactive:
            self.assertTrue(item.isEnabled(), name)
            self.assertGreaterEqual(min(item.width(), item.height()), self.host.theme['target'], name)
        return bounds

    def _click_archive(self, name):
        self._archive_item_bounds(name, interactive=True)
        self.click(name)

    def _compact_archive(self):
        from zipfile import ZipFile

        storage = tempfile.TemporaryDirectory()
        self.addCleanup(storage.cleanup)
        directory = Path(storage.name)
        source = directory / '회의 기록.zip'
        destination = directory / '저장 폴더'
        destination.mkdir()
        files = {'기록/회의록.txt': b'meeting', '기록/일정.txt': b'calendar',
                 '사진/여름.txt': b'summer'}
        with ZipFile(source, 'w') as archive:
            archive.writestr('기록/', b'')
            archive.writestr('사진/', b'')
            for name, data in files.items():
                archive.writestr(name, data)
        self.load('archive', appearance_settings={'textScale': 1.3, 'highContrast': True,
                                                  'reduceTransparency': True})
        self.window.resize(320, 540)
        self.window.requestActivate()
        self.assertTrue(QTest.qWaitForWindowActive(self.window))
        output = self.item('archiveOutput')
        output.forceActiveFocus()
        self.shortcut(Qt.Key.Key_F)
        self.assertTrue(output.hasActiveFocus())
        self._click_archive('archiveExtract')
        output.forceActiveFocus()
        self.shortcut(Qt.Key.Key_F)
        self.assertTrue(output.hasActiveFocus())
        self.assertTrue(self.host.chooseArchiveDestination(QUrl.fromLocalFile(str(destination))))
        self.assertTrue(self.host.chooseArchiveSource(QUrl.fromLocalFile(str(source))))
        self._settle_archive()
        self.assertEqual(len(self.host.archiveCatalog['rows']), len(files) + 2)
        output.setProperty('text', '정리한 기록')
        self._settle_archive()
        self.assertTrue(self.host.archiveReady)
        return source, destination, files

    def test_archive_compact_run_stays_reachable_and_filter_never_limits_extraction(self):
        from PySide6.QtCore import QObject

        source, destination, files = self._compact_archive()
        original = source.read_bytes()
        search = self.item('archiveSearch')
        rows = self.item('archiveRows')
        self.assertEqual(rows.property('count'), len(files) + 2)
        for phase in ('loaded', 'verified', 'no matches'):
            if phase == 'verified':
                self._click_archive('archiveVerify')
                self._settle_archive()
                self.assertTrue(self.host.archiveVerified)
            if phase == 'no matches':
                search.forceActiveFocus()
                QTest.keyClick(self.window, Qt.Key.Key_Z)
                self._settle_archive()
                self.assertEqual(rows.property('count'), 0)
            for width, height in ((320, 540), (720, 540), (390, 700), (320, 540)):
                self.window.resize(width, height)
                self._settle_archive()
                with self.subTest(phase=phase, size=(width, height)):
                    self.assertEqual((self.window.width(), self.window.height()), (width, height))
                    self._archive_item_bounds('archiveRun', interactive=True)
                    self._archive_item_bounds('archiveVerify', interactive=True)
                    self._archive_item_bounds('archiveStatus')
                    self.assertEqual(self.item('archiveStatus').property('text'), self.host.archiveStatus)
                    if phase == 'no matches':
                        self._archive_item_bounds('archiveClearFilters', interactive=True)
                    else:
                        self._archive_item_bounds('archiveRows')
                    self._archive_item_bounds('archiveScope')
                    self.assertIn('전체', self.item('archiveScope').property('text'))
            self.assertEqual(list(destination.iterdir()), [])
            self.assertEqual(source.read_bytes(), original)

        self.assertEqual(rows.property('count'), 0)
        self._click_archive('archiveRun')
        dialog = self.window.findChild(QObject, 'archiveRunConfirm')
        self.assertIsNotNone(dialog)
        self.assertTrue(dialog.property('confirmationEnabled'))
        self.assertIn('전체 압축 해제', dialog.property('message'))
        self.assertEqual(list(destination.iterdir()), [])
        self.shortcut(Qt.Key.Key_F)
        self.assertTrue(dialog.property('visible'))
        self.assertFalse(search.hasActiveFocus())
        self._click_archive('cancelButton')
        self._settle_archive()
        self.assertFalse(dialog.property('visible'))
        self.assertEqual(list(destination.iterdir()), [])
        self.assertEqual(rows.property('count'), 0)

        self._click_archive('archiveRun')
        self._click_archive('confirmButton')
        self._settle_archive()
        result = destination / '정리한 기록'
        self.assertEqual({str(path.relative_to(result)): path.read_bytes()
                          for path in result.rglob('*') if path.is_file()}, files)
        self.assertEqual(source.read_bytes(), original)
        self.assertFalse(self.warnings, self.warnings)

    def test_archive_compact_setup_controls_follow_keyboard_focus(self):
        source, destination, _ = self._compact_archive()
        original = source.read_bytes()
        expected = ['archiveSourceFile', 'archiveDestination', 'archiveOutput']
        for backtab in (False, True):
            self.item('archiveSearch' if backtab else 'archiveExtract').forceActiveFocus(Qt.TabFocusReason)
            modifier = Qt.ShiftModifier if backtab else Qt.NoModifier
            focused = []
            for _ in range(16):
                QTest.keyClick(self.window, Qt.Key_Tab, modifier)
                self._settle_archive()
                item = self.window.activeFocusItem()
                if item is None or item.objectName() not in expected:
                    continue
                name = item.objectName()
                focused.append(name)
                self._archive_item_bounds(name, interactive=True)
                if len(focused) == len(expected):
                    for size in ((720, 540), (320, 540)):
                        self.window.resize(*size)
                        self._settle_archive()
                        self.assertTrue(item.hasActiveFocus(), name)
                        self._archive_item_bounds(name, interactive=True)
                        self._archive_item_bounds('archiveRun', interactive=True)
                    break
            self.assertEqual(focused, expected[::-1] if backtab else expected)
        self.assertEqual(list(destination.iterdir()), [])
        self.assertEqual(source.read_bytes(), original)
        self.assertFalse(self.warnings, self.warnings)

    def test_archive_search_shortcuts_preserve_filter_and_respect_ime(self):
        from PySide6.QtGui import QInputMethodEvent
        from PySide6.QtQml import QQmlExpression, qmlContext

        source, destination, files = self._compact_archive()
        original = source.read_bytes()
        output = self.item('archiveOutput')
        output_name = output.property('text')
        search = self.item('archiveSearch')
        rows = self.item('archiveRows')
        self._click_archive('archiveFilesOnly')
        self.assertTrue(self.window.property('filesOnly'))
        self.assertEqual(rows.property('count'), len(files))

        sort = self.item('archiveSort')
        self._click_archive('archiveSort')
        expression = QQmlExpression(qmlContext(sort), sort, 'popup.visible')
        self.assertEqual(expression.evaluate(), (True, False))
        self.shortcut(Qt.Key.Key_F)
        self.assertEqual(expression.evaluate(), (True, False))
        self.assertFalse(search.hasActiveFocus())
        QTest.keyClick(self.window, Qt.Key.Key_End)
        QTest.keyClick(self.window, Qt.Key.Key_Return)
        self._settle_archive()
        self.assertEqual(expression.evaluate(), (False, False))
        self.assertEqual(self.window.property('sortMode'), 'packed')

        # A shortcut must not steal focus from unrelated Korean composition.
        output.forceActiveFocus()
        self.app.sendEvent(output, QInputMethodEvent('결', []))
        self.assertTrue(output.property('inputMethodComposing'))
        self.shortcut(Qt.Key.Key_F)
        self.assertTrue(output.hasActiveFocus())
        self.assertTrue(output.property('inputMethodComposing'))
        self.app.sendEvent(output, QInputMethodEvent('', []))
        self.assertFalse(output.property('inputMethodComposing'))

        self.shortcut(Qt.Key.Key_F)
        self.assertTrue(search.hasActiveFocus())
        self._archive_item_bounds('archiveSearch', interactive=True)
        QTest.keyClick(self.window, Qt.Key.Key_Z)
        self._settle_archive()
        query = search.property('text')
        self.assertEqual(self.window.property('query'), query)
        self.assertTrue(query)
        self.assertEqual(rows.property('count'), 0)
        self.app.sendEvent(search, QInputMethodEvent('회', []))
        self.assertTrue(search.property('inputMethodComposing'))
        QTest.keyClick(self.window, Qt.Key.Key_Escape)
        self.assertEqual(search.property('text'), query)
        self.assertEqual(self.window.property('query'), query)

        committed = QInputMethodEvent()
        committed.setCommitString('회의', -len(query), len(query))
        self.app.sendEvent(search, committed)
        self._settle_archive()
        self.assertFalse(search.property('inputMethodComposing'))
        self.assertEqual(search.property('text'), '회의')
        self.assertEqual(self.window.property('query'), '회의')
        self.assertEqual(rows.property('count'), 1)
        QTest.keyClick(self.window, Qt.Key.Key_Escape, Qt.KeyboardModifier.ShiftModifier)
        self.assertTrue(search.property('text'))
        output.forceActiveFocus()
        QTest.keyClick(self.window, Qt.Key.Key_Escape)
        self.assertTrue(search.property('text'))

        self.shortcut(Qt.Key.Key_F)
        self.assertTrue(search.hasActiveFocus())
        QTest.keyClick(self.window, Qt.Key.Key_Escape)
        self.assertEqual(search.property('text'), '')
        self.assertEqual(self.window.property('query'), '')
        self.assertEqual(rows.property('count'), len(files))
        self.assertTrue(self.window.property('filesOnly'))
        self.assertEqual(self.window.property('sortMode'), 'packed')
        self.assertEqual(output.property('text'), output_name)
        self.assertTrue(self.host.archiveReady)
        self.assertFalse(self.window.property('runLocked'))
        self.assertEqual(list(destination.iterdir()), [])
        self.assertEqual(source.read_bytes(), original)
        self.assertFalse(self.warnings, self.warnings)

    def test_files_live_refresh_preserves_exact_selection_and_preview(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            chosen = path / "b.txt"
            chosen.write_text("original")
            self.load("files", files_home=path)
            self.window.resize(640, 760)

            def wait_until(predicate):
                for _ in range(250):
                    if predicate():
                        return
                    QTest.qWait(20)
                self.assertTrue(predicate(), self.warnings)

            wait_until(lambda: not self.host.busy and self.host.currentPath == tmp)
            self.click("fileEntry0")
            self.assertEqual(self.window.property("selectedPath"), str(chosen))
            (path / "a.txt").write_text("new")
            wait_until(lambda: len(self.host.rows) == 2)
            wait_until(lambda: self.window.property("selectedPath") == str(chosen))
            self.assertEqual(self.item("filesListing").property("currentIndex"), 1)
            self.assertFalse(self.host.busy)
            self.assertFalse(self.host.canBack)

            self.click("filesPreview")
            (path / "c.txt").write_text("while preview is open")
            QTest.qWait(700)
            self.assertEqual(len(self.host.rows), 2)
            QTest.keyClick(self.window, Qt.Key.Key_Escape)
            wait_until(lambda: len(self.host.rows) == 3)
            wait_until(lambda: self.window.property("selectedPath") == str(chosen))

            replacement = path / "replacement.tmp"
            replacement.write_text("replacement")
            replacement.replace(chosen)
            wait_until(lambda: next(row["size"] for row in self.host.rows if row["name"] == "b.txt") == 11)
            wait_until(lambda: self.item("filesListing").property("currentIndex") == -1)
            self.assertFalse(self.host.canBack)
            self.assertFalse(self.warnings, self.warnings)

    def test_files_live_refresh_updates_in_place_save(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            chosen = folder / "scene.txt"
            chosen.write_text("old")
            self.load("files", files_home=folder)

            def until(predicate):
                for _ in range(250):
                    if predicate():
                        return
                    QTest.qWait(20)
                self.assertTrue(predicate(), self.warnings)

            until(lambda: not self.host.busy and self.host.currentPath == tmp
                  and self.host._auto_future is None and not self.host._refresh.pending)
            self.assertIsNotNone(self.host._write_watch)
            before = chosen.stat().st_ino
            token = self.host.mutationToken
            self.host.setAutoRefreshBlocked(True)
            with chosen.open("a") as stream:
                stream.write(" more data")
            self.assertEqual(chosen.stat().st_ino, before)
            until(lambda: self.host._refresh.pending)
            QTest.qWait(400)
            self.assertEqual(self.host.rows[0]["size"], 3)
            self.host.setAutoRefreshBlocked(False)
            until(lambda: self.host.rows[0]["size"] == 13)
            self.assertNotEqual(self.host.mutationToken, token)
            self.assertFalse(self.host.canBack)
            watch = self.host._write_watch
            self.host.closeBrowser()
            self.assertEqual(watch.fd, -1)
            self.assertFalse(self.warnings, self.warnings)

    def test_files_live_refresh_rebinds_replaced_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "project"
            folder.mkdir()
            (folder / "old.txt").write_text("old")
            self.load("files", files_home=folder)

            def until(predicate):
                for _ in range(250):
                    if predicate():
                        return
                    QTest.qWait(20)
                self.assertTrue(predicate(), self.warnings)

            path = str(folder)
            until(lambda: not self.host.busy and self.host.currentPath == path
                  and self.host._auto_future is None and not self.host._refresh.pending)
            self.assertIn(path, self.host._watcher.directories())
            old_token = self.host.mutationToken
            # Simulate the platform dropping its directory watch after rename.
            # Deliver the corresponding event explicitly for deterministic timing.
            self.host._watcher.removePaths(self.host._watcher.directories())
            folder.rename(root / "retired")
            folder.mkdir()
            (folder / "new.txt").write_text("new")
            self.host._directory_changed(path)
            until(lambda: [row["name"] for row in self.host.rows] == ["new.txt"])
            until(lambda: path in self.host._watcher.directories()
                  and self.host._auto_future is None and not self.host._refresh.pending)
            self.assertNotEqual(self.host.mutationToken, old_token)
            # The next change must arrive through the newly registered watch.
            (folder / "added.txt").write_text("added")
            until(lambda: [row["name"] for row in self.host.rows] == ["added.txt", "new.txt"])
            self.assertFalse(self.host.canBack)
            self.assertFalse(self.warnings, self.warnings)

    def test_files_failed_refresh_retires_writes_until_recovery(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "project"
            folder.mkdir()
            (folder / "old.txt").write_text("old")
            self.load("files", files_home=folder)

            def until(predicate):
                for _ in range(250):
                    if predicate():
                        return
                    QTest.qWait(20)
                self.assertTrue(predicate(), self.warnings)

            path = str(folder)
            until(lambda: not self.host.busy and self.host.currentPath == path
                  and self.host._auto_future is None and not self.host._refresh.pending)
            before = self.host.rows
            token = self.host.mutationToken
            self.assertTrue(token)
            self.host._watcher.removePaths(self.host._watcher.directories())
            folder.rename(root / "retired")
            self.host._directory_changed(path)
            until(lambda: bool(self.host.error))
            self.assertEqual(self.host.rows, before)
            self.assertEqual(self.host.mutationToken, "")
            self.assertFalse(self.host.copyDestinationReady)
            self.assertFalse(self.host.mutateEntry(token, "", "unsafe"))
            self.assertFalse(self.host.setCopySelectionMode(True))
            folder.mkdir()
            (folder / "new.txt").write_text("new")
            self.host.refreshFiles()
            until(lambda: not self.host.busy and self.host.copyDestinationReady)
            self.assertEqual([row["name"] for row in self.host.rows], ["new.txt"])
            self.assertIn(path, self.host._watcher.directories())
            self.assertNotEqual(self.host.mutationToken, token)
            # An explicit refresh failure must also retire the new approval.
            self.host._watcher.removePaths(self.host._watcher.directories())
            folder.rename(root / "retired-again")
            self.host.refreshFiles()
            until(lambda: not self.host.busy and bool(self.host.error))
            self.assertEqual(self.host.mutationToken, "")
            self.assertFalse(self.host.copyDestinationReady)
            self.assertEqual([row["name"] for row in self.host.rows], ["new.txt"])
            self.assertFalse(self.warnings, self.warnings)

    def test_files_live_refresh_defers_file_confirmations(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            chosen = root / "b.txt"
            chosen.write_text("original")
            self.load("files", files_home=root)
            self.window.resize(640, 760)

            def until(predicate):
                for _ in range(250):
                    if predicate():
                        return
                    QTest.qWait(20)
                self.assertTrue(predicate(), self.warnings)

            until(lambda: not self.host.busy and self.host.currentPath == tmp)
            self.click("fileEntry0")
            QTest.keyClick(self.window, Qt.Key.Key_F2)
            until(lambda: self.window.property("automaticRefreshBlocked"))
            token = self.host.mutationToken
            (root / "a.txt").write_text("external")
            QTest.qWait(800)
            self.assertEqual(len(self.host.rows), 1)
            self.assertEqual(self.host.mutationToken, token)
            QTest.keyClick(self.window, Qt.Key.Key_Escape)
            until(lambda: len(self.host.rows) == 2)
            until(lambda: self.window.property("selectedPath") == str(chosen))
            self.assertNotEqual(self.host.mutationToken, token)

            dest = root / "target"
            dest.mkdir()
            until(lambda: len(self.host.rows) == 3)
            self.assertTrue(self.host.cutEntry(str(chosen)))
            self.host.openDirectory(str(dest))
            until(lambda: not self.host.busy and self.host.currentPath == str(dest))
            self.click("filesActionTools")
            self.click("filesPasteFile")
            until(lambda: self.window.property("automaticRefreshBlocked"))
            (dest / "other.txt").write_text("external")
            QTest.qWait(800)
            self.assertEqual(self.host.rows, [])
            QTest.keyClick(self.window, Qt.Key.Key_Escape)
            until(lambda: len(self.host.rows) == 1)
            self.assertTrue(chosen.exists())
            self.assertFalse((dest / chosen.name).exists())
            self.assertFalse(self.warnings, self.warnings)

    def test_files_batch_and_folder_copy_selection(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "Folder"
            folder.mkdir()
            (folder / "scene.blend").write_bytes(b"project")
            (folder / "empty").mkdir()
            dest = root / "Target"
            dest.mkdir()
            (root / "a.txt").write_text("a")
            (root / "b.txt").write_text("b")
            (dest / "b.txt").write_text("existing")
            self.load("files", files_home=root)
            self.window.resize(640, 760)

            def settled():
                for _ in range(200):
                    if not self.host.busy:
                        break
                    QTest.qWait(20)
                self.assertFalse(self.host.busy)
                QTest.qWait(50)

            settled()
            self.click("filesSelectCopy")
            self.click("filesSelectionAll")
            self.assertEqual(self.host.copySelectionPaths, [str(root / "a.txt"), str(root / "b.txt")])
            prior_buffer = self.host.copiedName
            self.click("filesCopyPath")
            self.assertEqual(self.app.clipboard().text(), str(root / "a.txt") + "\n" + str(root / "b.txt"))
            self.assertTrue(self.host.copySelectionMode)
            self.assertEqual(self.host.copiedName, prior_buffer)
            self.assertEqual(self.host.copySelectionPaths, [str(root / "a.txt"), str(root / "b.txt")])
            self.click("filesSelectionCopy")
            self.assertFalse(self.host.copySelectionMode)
            self.click("fileEntry1")
            settled()
            self.click("filesActionTools")
            self.click("filesPasteFile")
            settled()
            self.assertEqual((dest / "a.txt").read_text(), "a")
            self.assertEqual((dest / "b.txt").read_text(), "existing")
            self.assertEqual((root / "b.txt").read_text(), "b")
            self.assertIn("완료 1개", self.host.copyMessage)
            self.assertIn("중단 항목 1개", self.host.copyMessage)
            self.assertEqual(self.host.copiedName, "")
            self.host.goUp()
            settled()
            self.click("filesSelectCopy")
            self.click("fileEntry0")
            self.assertEqual(self.host.currentPath, tmp)
            self.assertEqual(self.host.copySelectionPaths, [str(folder)])
            self.click("filesSelectionCopy")
            self.click("fileEntry1")
            settled()
            self.click("filesActionTools")
            self.click("filesPasteFile")
            settled()
            self.assertEqual((dest / "Folder/scene.blend").read_bytes(), b"project")
            self.assertTrue((dest / "Folder/empty").is_dir())
            self.assertTrue((folder / "scene.blend").exists())
            self.assertFalse(self.warnings, self.warnings)

    def test_files_copy_selection_exits_on_live_refresh_but_plan_survives(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            a = root / "a.txt"
            a.write_text("a")
            dest = root / "backup"
            dest.mkdir()
            self.load("files", files_home=root)
            self.window.resize(640, 760)

            def until(predicate):
                for _ in range(250):
                    if predicate():
                        return
                    QTest.qWait(20)
                self.assertTrue(predicate(), self.warnings)

            until(lambda: not self.host.busy and self.host.currentPath == tmp)
            self.click("filesSelectCopy")
            self.click("filesSelectionAll")
            self.assertEqual(self.host.copySelectionPaths, [str(a)])
            (root / "b.txt").write_text("b")
            until(lambda: len(self.host.rows) == 3)
            self.assertFalse(self.host.copySelectionMode)
            self.assertEqual(self.host.copySelectionPaths, [])
            self.click("filesSelectCopy")
            self.click("filesSelectionAll")
            self.click("filesSelectionCopy")
            self.assertFalse(self.host.copySelectionMode)
            self.assertIn("2", self.host.copiedName)
            (root / "c.txt").write_text("c")
            until(lambda: len(self.host.rows) == 4)
            self.assertIn("2", self.host.copiedName)
            self.host.openDirectory(str(dest))
            until(lambda: not self.host.busy and self.host.currentPath == str(dest))
            self.assertTrue(self.host.pasteEntry())
            until(lambda: not self.host.busy)
            self.assertEqual(sorted(p.name for p in dest.iterdir()), ["a.txt", "b.txt"])
            self.assertEqual(self.host.copiedName, "")
            self.assertFalse(self.warnings, self.warnings)

    def test_files_cut_move_confirmation_and_progress(self):
        from unittest.mock import patch
        from apps.native.files_copy import CopyCancelled
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dest = root / "Folder"
            dest.mkdir()
            source = root / "scene.blend"
            source.write_bytes(b"12345678")
            self.load("files", files_home=root)
            self.window.resize(640, 760)

            def settled():
                for _ in range(SETTLE_POLLS):
                    if not self.host.busy:
                        break
                    QTest.qWait(20)
                self.assertFalse(self.host.busy)
                QTest.qWait(50)

            settled()
            self.click("fileEntry1")
            self.shortcut(Qt.Key.Key_X)
            self.assertTrue(self.host.cutMode)
            self.click("fileEntry0")
            settled()
            self.click("filesActionTools")
            self.click("filesPasteFile")
            QTest.keyClick(self.window, Qt.Key.Key_Escape)
            QTest.qWait(80)
            self.assertTrue(source.exists())
            self.assertFalse((dest / source.name).exists())
            self.assertFalse(self.host.pasteEntry())
            self.click("filesActionTools")
            self.click("filesPasteFile")
            self.click("confirmButton")
            settled()
            target = dest / source.name
            self.assertEqual(target.read_bytes(), b"12345678")
            self.assertFalse(source.exists())
            self.assertFalse(self.host.cutMode)
            self.assertEqual(self.host.copiedName, "")
            self.click("fileEntry0")
            self.shortcut(Qt.Key.Key_C)
            self.host.goUp()
            settled()

            def paused_copy(source, expected, destination, destination_id, cancel, progress, source_directory=None):
                progress(4)
                if not cancel.wait(3):
                    raise AssertionError("cancel not requested")
                raise CopyCancelled()
            with patch('apps.native.files_host.copy_file', side_effect=paused_copy):
                self.click("filesActionTools")
                self.click("filesPasteFile")
                self.click("confirmButton")
                self.assert_files_copy_progress(50)
                self.click("filesActionTools")
                settled()
            self.assertIn("취소", self.host.copyMessage)
            self.assertFalse(source.exists())
            self.assertEqual(target.read_bytes(), b"12345678")
            self.assertFalse(self.warnings, self.warnings)

    def test_files_operations_across_cached_tabs(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            source = path / "source.txt"
            source.write_text("original")
            dest = path / "target"
            dest.mkdir()
            self.load("files", files_home=path)
            self.window.resize(640, 760)

            def settled():
                for _ in range(SETTLE_POLLS):
                    if not self.host.busy:
                        break
                    QTest.qWait(20)
                self.assertFalse(self.host.busy)
                QTest.qWait(40)

            settled()
            old_token = self.host.mutationToken
            self.assertTrue(self.host.newTab())
            self.assertNotEqual(old_token, self.host.mutationToken)
            self.assertFalse(self.host.mutateEntry(old_token, "", "stale"))
            self.assertTrue(self.host.copyEntry(str(source)))
            self.host.openDirectory(str(dest))
            settled()
            self.assertTrue(self.host.pasteEntry())
            settled()
            self.assertEqual((dest / source.name).read_text(), "original")
            self.assertTrue(self.host.selectTab(0))
            self.assertEqual(self.host.currentPath, tmp)
            self.assertFalse(self.host.copyDestinationReady)
            self.assertFalse(self.host.mutationToken)
            self.assertFalse(self.host.copyEntry(str(source)))
            self.host.refreshFiles()
            settled()
            token = self.host.mutationToken
            self.assertTrue(self.host.mutateEntry(token, "", "new"))
            settled()
            self.assertTrue((path / "new").is_dir())
            self.assertFalse(self.host.mutateEntry(token, "", "duplicate"))
            self.assertTrue(self.host.selectTab(1))
            self.assertFalse(self.host.mutationToken)
            self.assertFalse(self.warnings, self.warnings)

    def test_files_thumbnail_completion_uses_queued_events_not_timer(self):
        from concurrent.futures import Future, ThreadPoolExecutor
        from threading import get_ident
        from unittest.mock import patch
        from PySide6.QtCore import QCoreApplication, QEvent
        from apps.native.files import scan_directory

        source = 'data:image/png;base64,AAAA'
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = [str(root / f'{name}.png') for name in 'abcd']
            for path in paths:
                Path(path).touch()
            host = make_host('files', files_home=root,
                             favorites_path=root / '.private/favorites.json')
            self.addCleanup(dispose_native_host, host)
            host._tab.commit(scan_directory(tmp), 'open')
            host._activate_tab()
            host.setGridMode(True)
            self.assertEqual([row['path'] for row in host.rows], paths)
            futures = [Future() for _ in paths]
            futures[0].set_result({'source': source})
            gui_thread = get_ident()
            notification_threads = []
            host.thumbnailsChanged.connect(lambda: notification_threads.append(get_ident()))

            def deliver():
                # Only queued calls, not timer events or a wall-clock threshold.
                QCoreApplication.sendPostedEvents(host, QEvent.Type.MetaCall.value)

            with patch.object(host._thumbnail_pool, 'submit', side_effect=futures) as submit, \
                    ThreadPoolExecutor(max_workers=1) as worker:
                host.setThumbnailRange(0, 3, True)
                self.assertEqual(submit.call_count, 1)
                self.assertEqual(host.thumbnailSource(paths[0]), '')
                # Future.add_done_callback also runs inline for a ready future.
                # Its delivery must still be queued, avoiding recursive pumps.
                deliver()
                self.assertEqual(host.thumbnailSource(paths[0]), source)
                self.assertEqual(submit.call_count, 2)

                retained_cancel = submit.call_args.kwargs['cancelled']
                self.assertFalse(retained_cancel())
                host.pauseThumbnailRequests()
                self.assertFalse(retained_cancel())
                worker.submit(futures[1].set_result, {'source': source}).result(timeout=5)
                self.assertEqual(host.thumbnailSource(paths[1]), '')
                deliver()
                self.assertEqual(host.thumbnailSource(paths[1]), source)
                self.assertEqual(submit.call_count, 2)

                host.setThumbnailRange(0, 3, True)
                self.assertEqual(submit.call_count, 3)
                retired_cancel = submit.call_args.kwargs['cancelled']
                self.assertFalse(retired_cancel())
                host.setThumbnailRange(3, 4, True)
                self.assertTrue(retired_cancel())
                self.assertEqual(submit.call_count, 3)
                worker.submit(futures[2].set_result, {'source': source}).result(timeout=5)
                deliver()
                self.assertEqual(host.thumbnailSource(paths[2]), '')
                self.assertEqual(submit.call_count, 4)
                self.assertEqual(host.thumbnailSource(paths[3]), '')

                # A completed but still queued result cannot publish on close.
                closing_cancel = submit.call_args.kwargs['cancelled']
                self.assertFalse(closing_cancel())
                worker.submit(futures[3].set_result, {'source': source}).result(timeout=5)
                host.closeBrowser()
                self.assertTrue(closing_cancel())
                epoch = host.thumbnailEpoch
                deliver()
                self.assertEqual(host.thumbnailEpoch, epoch)
                self.assertEqual(host.thumbnailSource(paths[3]), '')
                self.assertEqual(submit.call_count, 4)
                self.assertTrue(notification_threads)
                self.assertEqual(set(notification_threads), {gui_thread})

    def test_files_auto_refresh_retains_unchanged_thumbnails(self):
        import gzip
        from apps.native.tests.test_files_blend_preview import fixture
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            stable, changed = root / "stable.blend", root / "changed.blend"
            original = gzip.compress(fixture(), mtime=0)
            stable.write_bytes(original)
            changed.write_bytes(original)
            self.load("files", files_home=root)
            self.window.resize(640, 760)

            def until(predicate):
                for _ in range(250):
                    if predicate():
                        return
                    QTest.qWait(20)
                self.assertTrue(predicate(), self.warnings)

            until(lambda: not self.host.busy)
            self.host.setGridMode(True)
            until(lambda: self.host.thumbnailSource(str(stable))
                  and self.host.thumbnailSource(str(changed)))
            stable_source = self.host.thumbnailSource(str(stable))
            changed_source = self.host.thumbnailSource(str(changed))
            publications = []
            self.host.autoRefreshApplied.connect(lambda: publications.append((
                self.host.thumbnailSource(str(stable)),
                self.host.thumbnailSource(str(changed)))))
            replacement = root / "replacement.blend"
            replacement.write_bytes(gzip.compress(
                fixture(pixels=bytes.fromhex("00ff00ffffffffff")), mtime=0))
            replacement.replace(changed)
            until(lambda: (stable_source, "") in publications)
            until(lambda: self.host.thumbnailSource(str(changed))
                  not in ("", changed_source))
            self.assertEqual(self.host.thumbnailSource(str(stable)), stable_source)
            self.assertTrue(all(a == stable_source for a, _ in publications))
            self.host.refreshFiles()
            self.assertEqual(self.host.thumbnailSource(str(stable)), "")
            self.assertFalse(self.warnings, self.warnings)

    def test_files_thumbnail_after_tabbed_move(self):
        from apps.native.tests.test_files_blend_preview import fixture
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "scene.blend"
            source.write_bytes(fixture())
            target = root / "target"
            target.mkdir()
            self.load("files", files_home=root)
            self.window.resize(640, 760)

            def until(predicate):
                for _ in range(200):
                    if predicate():
                        return
                    QTest.qWait(20)
                self.assertTrue(predicate())

            until(lambda: not self.host.busy)
            self.host.setGridMode(True)
            until(lambda: bool(self.host.thumbnailSource(str(source))))
            self.assertTrue(self.host.newTab())
            self.assertEqual(self.host.thumbnailSource(str(source)), "")
            self.assertTrue(self.host.cutEntry(str(source)))
            self.host.openDirectory(str(target))
            until(lambda: not self.host.busy)
            self.host.setGridMode(True)
            approval = self.host.prepareMove()
            self.assertTrue(approval)
            self.assertTrue(self.host.confirmMove(approval))
            until(lambda: not self.host.busy)
            moved = target / source.name
            self.assertFalse(source.exists())
            self.assertTrue(moved.exists())
            until(lambda: bool(self.host.thumbnailSource(str(moved))))
            self.assertTrue(self.host.selectTab(0))
            self.assertEqual(self.host.thumbnailSource(str(moved)), "")
            self.assertEqual(self.host.thumbnailSource(str(source)), "")
            QTest.qWait(300)
            self.assertEqual(self.host.thumbnailSource(str(source)), "")
            self.assertFalse(self.warnings, self.warnings)

    def test_files_grid_thumbnails_only_visible_and_reset(self):
        import gzip
        from PySide6.QtCore import QEventLoop, QMetaObject, QTimer
        from apps.native.tests.test_files_blend_compressed import zstd
        from apps.native.tests.test_files_blend_preview import fixture
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            for index in range(120):
                data = fixture()
                (path / f"{index:03}.blend").write_bytes(gzip.compress(data) if index % 2 == 0 else zstd(data))
            self.load("files", files_home=path)
            self.window.resize(640, 760)

            def until(predicate):
                loop = QEventLoop()
                for _ in range(200):
                    if predicate():
                        return
                    # Let the Python thumbnail worker run while Qt pumps events.
                    QTimer.singleShot(20, loop.quit)
                    loop.exec()
                self.assertTrue(predicate())

            until(lambda: not self.host.busy)
            first = str(path / "000.blend")
            last = str(path / "119.blend")
            self.assertEqual(self.host.thumbnailSource(first), "")
            self.click("filesViewMode")
            until(lambda: bool(self.host.thumbnailSource(first)))
            until(lambda: bool(self.item("fileThumbnail0").property("visible")))
            self.assertEqual(self.host.thumbnailSource(last), "")
            listing = self.item("filesListing")
            # GridView may have a nonzero origin or estimated contentHeight.
            # Use Qt's layout-aware navigation instead of setting contentY.
            self.assertTrue(QMetaObject.invokeMethod(listing, "forceLayout", Qt.ConnectionType.DirectConnection))
            self.assertTrue(QMetaObject.invokeMethod(listing, "positionViewAtEnd", Qt.ConnectionType.DirectConnection))
            until(lambda: listing.property("atYEnd"))
            until(lambda: bool(self.host.thumbnailSource(last)))
            last_item = self.item("fileEntry119")
            pos = last_item.mapToItem(listing, last_item.boundingRect().center())
            self.assertGreater(pos.y() + last_item.height() / 2, 0)
            self.assertLess(pos.y() - last_item.height() / 2, listing.height())
            self.assertEqual(self.host.thumbnailSource(first), "")
            self.click("filesViewMode")
            self.assertEqual(self.host.thumbnailSource(last), "")
            self.assertFalse(self.window.property("gridMode"))
            self.assertFalse(self.warnings, self.warnings)

    def test_files_blend_thumbnail_passthrough_and_scaled_qt_output(self):
        import base64
        import gzip
        from PySide6.QtGui import QImage
        from apps.native.files_image_preview import load_thumbnail
        from apps.native.files_preview import file_identity
        from apps.native.tests.test_files_blend_preview import fixture

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "scene.blend"
            path.write_bytes(gzip.compress(fixture()))
            result = load_thumbnail(str(path), file_identity(path.stat()))
            picture = QImage.fromData(base64.b64decode(result["source"].split(",", 1)[1]))
            self.assertFalse(picture.isNull())
            self.assertEqual((picture.width(), picture.height()), (1, 2))
            self.assertEqual(picture.pixelColor(0, 0).getRgb(), (0, 0, 255, 255))
            self.assertEqual(picture.pixelColor(0, 1).getRgb(), (255, 0, 0, 255))

            # Oversized embedded images still take the existing Qt scaling path.
            path.write_bytes(fixture(width=256, height=128, pixels=b"\x12\x34\x56\xff" * (256 * 128)))
            result = load_thumbnail(str(path), file_identity(path.stat()))
            picture = QImage.fromData(base64.b64decode(result["source"].split(",", 1)[1]))
            self.assertFalse(picture.isNull())
            self.assertEqual((result["width"], result["height"]), (256, 128))
            self.assertEqual((picture.width(), picture.height()), (128, 64))
            self.assertEqual(picture.pixelColor(0, 0).getRgb(), (18, 52, 86, 255))

    def test_files_blend_preview_cached_and_changed(self):
        from apps.native.tests.test_files_blend_compressed import zstd
        from apps.native.tests.test_files_blend_preview import fixture
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "scene.blend"
            path.write_bytes(zstd(fixture()))
            self.load("files", files_home=Path(tmp))
            self.window.resize(640, 760)

            def settled():
                for _ in range(SETTLE_POLLS):
                    if not self.host.busy and not self.host.previewBusy:
                        break
                    QTest.qWait(20)
                self.assertFalse(self.host.busy)
                self.assertFalse(self.host.previewBusy)
                QTest.qWait(50)

            settled()
            for _ in range(2):
                self.click("fileEntry0")
                self.click("filesPreview")
                settled()
                self.assertEqual(self.host.preview["blendVersion"], "5.0")
                self.assertEqual(self.host.preview["blendCompression"], "zstd")
                self.assertIn("ZSTD", self.item("filesPreviewStatus").property("text"))
                self.assertIn("저장된 썸네일", self.item("filesPreviewStatus").property("text"))
                for _ in range(100):
                    if self.item("filesPreviewImage").property("previewReady"):
                        break
                    QTest.qWait(20)
                self.assertTrue(self.item("filesPreviewImage").property("previewReady"))
                QTest.keyClick(self.window, Qt.Key.Key_Escape)
                QTest.qWait(100)
                self.assertEqual(self.host.preview, {})
            path.write_bytes(b"changed")
            self.click("fileEntry0")
            self.click("filesPreview")
            settled()
            self.assertEqual(self.host.preview["kind"], "error")
            self.assertNotIn("source", self.host.preview)
            QTest.keyClick(self.window, Qt.Key.Key_Escape)
            QTest.qWait(100)
            self.assertFalse(self.warnings, self.warnings)

    def test_compat_uefi_plan_requires_confirmation(self):
        from unittest.mock import patch
        from apps.compat.catalog import Catalog
        from apps.compat.vm import make_vm_plan
        from apps.compat.vm_profiles import VMProfiles
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            binary = root / "qemu"
            binary.write_bytes(b"fixture")
            binary.chmod(0o700)
            iso = root / "boot.iso"
            iso.write_bytes(bytes(4096))
            code = root / "CODE.fd"
            code.write_bytes(bytes(1966080))
            variables = root / "guest.fd"
            variables.write_bytes(bytes(131072))
            variables.chmod(0o600)
            planner = lambda req: make_vm_plan(req, lookup=lambda _: str(binary),
                                               machine="x86_64", kvm_check=lambda: False)
            self.load("compat", compat_store=Catalog(root / "registry"))
            self.window.resize(480, 760)

            def settled():
                for _ in range(SETTLE_POLLS):
                    if not self.host.busy:
                        break
                    QTest.qWait(20)
                self.assertFalse(self.host.busy)
                QTest.qWait(40)

            settled()
            with patch("apps.native.compat_host.VMProfiles", return_value=VMProfiles(root / "profiles", planner)), patch(
                    "apps.native.compat_host.vm_status", return_value={
                        "status": "command-found", "kvm": "unavailable", "swtpm": "command-missing"}), patch(
                    "apps.native.compat_host.make_vm_plan", side_effect=planner), patch(
                    "apps.native.compat_host.start_vm") as start:
                self.click("compatVM")
                settled()
                self.assertTrue(self.host.prepareVM("", str(iso), 1024, 1, "tcg", False,
                                                    "uefi", str(code), str(variables)))
                settled()
                self.assertEqual(self.host.vmInfo["plan"]["request"]["firmware"], "uefi")
                start.assert_not_called()
                self.host.cancelVM()
                self.assertFalse(self.host.confirmVM())
                QTest.keyClick(self.window, Qt.Key.Key_Escape)
                QTest.qWait(100)
            self.assertFalse(self.warnings, self.warnings)

    def test_compat_tpm_plan_does_not_start_sidecar(self):
        from unittest.mock import patch
        from apps.compat.catalog import Catalog
        from apps.compat.vm import make_vm_plan
        from apps.compat.vm_profiles import VMProfiles
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            binary = root / "engine"
            binary.write_bytes(b"fixture")
            binary.chmod(0o700)
            iso = root / "boot.iso"
            iso.write_bytes(bytes(4096))
            code = root / "code.fd"
            code.write_bytes(bytes(1966080))
            variables = root / "vars.fd"
            variables.write_bytes(bytes(131072))
            variables.chmod(0o600)
            state = root / "tpm"
            self.load("compat", compat_store=Catalog(root / "registry"))
            self.window.resize(480, 760)

            def settled():
                for _ in range(SETTLE_POLLS):
                    if not self.host.busy:
                        break
                    QTest.qWait(20)
                self.assertFalse(self.host.busy)
                QTest.qWait(40)

            settled()
            with patch("apps.native.compat_host.VMProfiles", return_value=VMProfiles(root / "profiles")), patch(
                    "apps.native.compat_host.vm_status", return_value={"status": "command-found",
                        "kvm": "unavailable", "swtpm": "command-found"}), patch(
                    "apps.native.compat_host.make_vm_plan", side_effect=lambda req: make_vm_plan(
                        req, lookup=lambda _: str(binary), machine="x86_64", kvm_check=lambda: False)), patch(
                    "apps.compat.tpm.os.geteuid", return_value=1000), patch(
                    "apps.native.compat_host.start_vm") as start:
                self.click("compatVM")
                settled()
                self.assertTrue(self.host.createVMTpm(str(state)))
                settled()
                self.assertTrue(self.host.prepareVM("", str(iso), 2048, 2, "tcg", False,
                                                    "uefi", str(code), str(variables), str(state)))
                settled()
                self.assertTrue(self.host.vmInfo["plan"]["tpm"]["enabled"])
                start.assert_not_called()
                self.host.cancelVM()
                self.assertFalse(self.host.confirmVM())
                self.assertEqual(list(state.iterdir()), [])
                QTest.keyClick(self.window, Qt.Key.Key_Escape)
                QTest.qWait(100)
            self.assertFalse(self.warnings, self.warnings)

    def test_compat_full_backup_restore_requires_offline_and_never_launches(self):
        from unittest.mock import patch
        from apps.compat.catalog import Catalog
        from apps.compat.vm_profiles import VMProfiles
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            profile_id = "0" * 32
            profile = {"id": profile_id, "name": "Guest", "request": {}}
            store = VMProfiles(root / "profiles")
            self.load("compat", compat_store=Catalog(root / "registry"))
            self.window.resize(480, 760)

            def settled():
                for _ in range(SETTLE_POLLS):
                    if not self.host.busy:
                        break
                    QTest.qWait(20)
                self.assertFalse(self.host.busy)
                QTest.qWait(40)

            settled()
            source, target = str(root / "backup"), str(root / "recovered")
            with patch("apps.native.compat_host.VMProfiles", return_value=store), patch.object(
                    store, "list", return_value={"profiles": [profile], "invalid_count": 0}), patch(
                    "apps.native.compat_host.vm_status", return_value={"status": "command-found",
                        "qemu_img": "command-found", "kvm": "unavailable"}), patch(
                    "apps.native.compat_host.backup_vm", return_value={"path": source}) as backup, patch(
                    "apps.native.compat_host.restore_vm", return_value={"path": target}) as restore, patch(
                    "apps.native.compat_host.start_vm") as start:
                self.click("compatVM")
                settled()
                self.assertFalse(self.host.backupVMProfile(profile_id, source, False))
                self.assertFalse(self.host.backupVMProfile("unknown", source, True))
                self.assertFalse(self.host.restoreVMProfile(source, target, "Recovered", False))
                backup.assert_not_called()
                restore.assert_not_called()
                self.assertTrue(self.host.backupVMProfile(profile_id, source, True))
                settled()
                backup.assert_called_once_with(profile_id, source, offline=True)
                self.assertTrue(self.host.restoreVMProfile(source, target, "Recovered", True))
                settled()
                restore.assert_called_once_with(source, target, "Recovered", offline=True, store=store)
                self.assertIn(target, self.host.status)
                start.assert_not_called()
                QTest.keyClick(self.window, Qt.Key.Key_Escape)
                QTest.qWait(100)
            self.assertFalse(self.warnings, self.warnings)

    def test_compat_disk_copy_requires_offline_confirmation(self):
        from unittest.mock import patch
        from apps.compat.catalog import Catalog
        from apps.compat.vm_profiles import VMProfiles
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.load("compat", compat_store=Catalog(root / "registry"))
            self.window.resize(480, 760)
            def settled():
                for _ in range(SETTLE_POLLS):
                    if not self.host.busy:
                        break
                    QTest.qWait(20)
                self.assertFalse(self.host.busy)
                QTest.qWait(40)
            settled()
            source, target = str(root / "old.qcow2"), str(root / "new.qcow2")
            with patch("apps.native.compat_host.VMProfiles", return_value=VMProfiles(root / "profiles")), patch(
                    "apps.native.compat_host.vm_status", return_value={"status": "command-found",
                        "qemu_img": "command-found", "kvm": "unavailable"}), patch(
                    "apps.native.compat_host.copy_disk", return_value={"path": target}) as copy:
                self.click("compatVM")
                settled()
                self.assertFalse(self.host.copyVMDisk(source, target, False))
                copy.assert_not_called()
                self.assertTrue(self.host.copyVMDisk(source, target, True))
                settled()
                copy.assert_called_once_with(source, target)
                self.assertIn(target, self.host.status)
                QTest.keyClick(self.window, Qt.Key.Key_Escape)
                QTest.qWait(100)
            self.assertFalse(self.warnings, self.warnings)

    def test_compat_saved_vm_reopens_and_never_launches_without_approval(self):
        from unittest.mock import patch
        from apps.compat.catalog import Catalog
        from apps.compat.vm import make_vm_plan
        from apps.compat.vm_profiles import VMProfiles
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            binary = root / "qemu"
            binary.write_bytes(b"fixture")
            binary.chmod(0o700)
            disk = root / "guest.raw"
            disk.write_bytes(bytes(1024 * 1024))
            disk.chmod(0o600)
            store = VMProfiles(root / "profiles", planner=lambda req: make_vm_plan(
                req, lookup=lambda _: str(binary), machine="x86_64", kvm_check=lambda: False))
            self.load("compat", compat_store=Catalog(root / "registry"))
            self.window.resize(480, 760)

            def settled():
                for _ in range(SETTLE_POLLS):
                    if not self.host.busy:
                        break
                    QTest.qWait(20)
                self.assertFalse(self.host.busy)
                QTest.qWait(40)

            settled()
            with patch("apps.native.compat_host.VMProfiles", return_value=store), patch(
                    "apps.native.compat_host.vm_status", return_value={
                        "status": "command-found", "kvm": "unavailable"}), patch(
                    "apps.native.compat_host.start_vm") as start:
                self.click("compatVM")
                settled()
                self.assertEqual(self.host.vmInfo["profiles"], [])
                self.assertTrue(self.host.saveVMProfile("Guest", str(disk), "", 2048, 2, "tcg", True))
                settled()
                profile_id = self.host.vmInfo["profiles"][0]["id"]
                with disk.open("r+b") as stream:
                    stream.write(b"guest write")
                self.assertTrue(self.host.prepareSavedVM(profile_id))
                settled()
                self.assertEqual(self.host.vmInfo["plan"]["request"]["disk"], str(disk))
                start.assert_not_called()
                self.host.cancelVM()
                self.assertFalse(self.host.confirmVM())
                self.assertTrue(self.host.removeVMProfile(profile_id))
                settled()
                self.assertEqual(self.host.vmInfo["profiles"], [])
                self.assertTrue(disk.exists())
                start.assert_not_called()
                QTest.keyClick(self.window, Qt.Key.Key_Escape)
                QTest.qWait(100)
            self.assertFalse(self.warnings, self.warnings)

    def test_compat_vm_controls_require_running_owned_session(self):
        from unittest.mock import patch
        from apps.compat.catalog import Catalog
        from apps.compat.vm import make_vm_plan
        from apps.compat.vm_profiles import VMProfiles
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            binary = root / "qemu"
            binary.write_bytes(b"fixture")
            binary.chmod(0o700)
            iso = root / "boot.iso"
            iso.write_bytes(bytes(4096))
            self.load("compat", compat_store=Catalog(root / "registry"))
            self.window.resize(480, 760)

            def settled():
                for _ in range(SETTLE_POLLS):
                    if not self.host.busy:
                        break
                    QTest.qWait(20)
                self.assertFalse(self.host.busy)
                QTest.qWait(40)

            settled()
            self.assertFalse(self.host.controlVM("status"))
            with patch("apps.native.compat_host.VMProfiles", return_value=VMProfiles(root / "profiles")), patch(
                    "apps.native.compat_host.vm_status", return_value={"status": "command-found",
                        "kvm": "unavailable"}), patch(
                    "apps.native.compat_host.make_vm_plan", side_effect=lambda req: make_vm_plan(
                        req, lookup=lambda _: str(binary), machine="x86_64", kvm_check=lambda: False)), patch(
                    "apps.native.compat_host.start_vm") as start:
                managed = start.return_value
                managed.poll.return_value = None
                managed.control.side_effect = lambda action: {
                    "status": {"status": "running", "running": True},
                    "pause": {"status": "paused", "running": False},
                    "resume": {"status": "running", "running": True},
                    "shutdown": {"status": "shutdown-requested"}}[action]
                self.click("compatVM")
                settled()
                self.assertTrue(self.host.prepareVM("", str(iso), 2048, 2, "tcg", False))
                settled()
                self.assertTrue(self.host.confirmVM())
                self.assertFalse(self.host.controlVM("pause"))
                QTest.keyClick(self.window, Qt.Key.Key_Escape)
                QTest.qWait(100)
                self.click("compatVM")
                settled()
                self.assertEqual(self.host.vmControlInfo["status"], "running")
                self.assertFalse(self.item("compatVMReset").property("enabled"))
                self.assertFalse(self.host.controlVM("arbitrary"))
                self.assertTrue(self.host.controlVM("pause"))
                settled()
                self.assertEqual(self.host.vmControlInfo["status"], "paused")
                self.assertFalse(self.host.controlVM("shutdown"))
                self.assertTrue(self.host.controlVM("resume"))
                settled()
                self.assertTrue(self.host.controlVM("shutdown"))
                settled()
                self.assertEqual(self.host.vmControlInfo["status"], "shutdown-requested")
                self.assertTrue(self.host.running)
                self.host.closeCenter()
                managed.detach.assert_called_once()
                managed.terminate.assert_not_called()
            self.assertFalse(self.warnings, self.warnings)

    def test_compat_vm_plan_cancel_and_single_use_approval(self):
        from unittest.mock import patch
        from apps.compat.catalog import Catalog
        from apps.compat.vm import make_vm_plan
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            binary = root / "qemu"
            binary.write_bytes(b"fixture")
            binary.chmod(0o700)
            iso = root / "boot.iso"
            iso.write_bytes(bytes(4096))
            store = Catalog(root / "registry")
            self.load("compat", compat_store=store)
            self.window.resize(480, 760)

            def settled():
                for _ in range(SETTLE_POLLS):
                    if not self.host.busy:
                        break
                    QTest.qWait(20)
                self.assertFalse(self.host.busy)
                QTest.qWait(40)

            settled()
            status = {"status": "command-found", "kvm": "unavailable"}
            from apps.compat.vm_profiles import VMProfiles
            with patch("apps.native.compat_host.vm_status", return_value=status), patch(
                    "apps.native.compat_host.VMProfiles", return_value=VMProfiles(root / "profiles")), patch(
                    "apps.native.compat_host.make_vm_plan",
                    side_effect=lambda request: make_vm_plan(request, lookup=lambda _: str(binary),
                        machine="x86_64", kvm_check=lambda: False)), patch(
                    "apps.native.compat_host.start_vm") as start:
                start.return_value.poll.return_value = None
                self.click("compatVM")
                settled()
                self.assertEqual(self.host.vmInfo["status"], "command-found")
                self.assertFalse(self.host.confirmVM())
                self.assertTrue(self.host.prepareVM("", str(iso), 1024, 1, "tcg", False))
                settled()
                self.assertEqual(self.host.vmInfo["plan"]["request"]["iso"], str(iso))
                start.assert_not_called()
                self.host.cancelVM()
                self.assertFalse(self.host.confirmVM())
                self.assertTrue(self.host.prepareVM("", str(iso), 1024, 1, "tcg", False))
                settled()
                self.assertTrue(self.host.confirmVM())
                self.assertFalse(self.host.confirmVM())
                start.assert_called_once()
                QTest.keyClick(self.window, Qt.Key.Key_Escape)
                QTest.qWait(100)
            self.assertFalse(self.warnings, self.warnings)

    def test_compat_setup_diagnosis_and_prefix_guidance(self):
        from unittest.mock import patch
        from apps.compat.catalog import Catalog
        from apps.compat.setup import setup_report
        from apps.compat.prefixes import PrefixManager
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manager = PrefixManager(root / "prefixes")
            store = Catalog(root / "registry")
            result = setup_report(distro={"id": "ubuntu", "version": "24.04", "variant": ""},
                                  machine="x86_64", immutable=False,
                                  lookup=lambda c: "/usr/bin/" + c if c in ("apt", "sudo") else None)
            self.load("compat", compat_store=store)
            self.window.resize(480, 760)

            def settled():
                for _ in range(SETTLE_POLLS):
                    if not self.host.busy:
                        break
                    QTest.qWait(20)
                self.assertFalse(self.host.busy)
                QTest.qWait(40)

            settled()
            with patch("apps.native.compat_host.setup_report", return_value=result), patch(
                    "apps.native.compat_host.PrefixManager", return_value=manager), patch(
                    "apps.compat.core.subprocess.run") as run, patch(
                    "apps.compat.prefixes.os.geteuid", return_value=1000):
                self.click("compatSetup")
                settled()
                self.assertEqual(self.host.setupInfo["distribution"]["id"], "ubuntu")
                self.assertTrue(self.host.copyInstallHint("wine"))
                self.assertEqual(self.app.clipboard().text(), "sudo apt install wine")
                self.assertTrue(self.host.previewInstallPlan(["wine", "flatpak-user", "flatpak-system"]))
                self.assertEqual(self.host.setupInfo["install_plan"]["packages"], ["flatpak", "wine"])
                reviewed = self.host.setupInfo["install_plan"]["reviewed"]
                self.assertEqual(reviewed["packages"], ["flatpak", "wine"])
                if reviewed["can_apply"]:
                    self.assertTrue(self.host.copyReviewedInstall())
                    self.assertIn("runtime apply", self.app.clipboard().text())
                    self.assertIn("--digest", self.app.clipboard().text())
                self.assertTrue(self.host.copyBatchInstallHint())
                self.assertEqual(self.app.clipboard().text(), "sudo apt install flatpak wine")
                self.host.clearInstallPlan()
                self.assertFalse(self.host.copyBatchInstallHint())
                self.assertFalse(self.host.copyReviewedInstall())
                self.assertTrue(self.host.refreshPrefixes())
                settled()
                self.assertTrue(self.host.createPrefix("Creative"))
                settled()
                self.assertEqual(self.host.prefixInfo["prefixes"], [{"name": "Creative", "state": "empty"}])
                self.assertTrue(self.host.copyPrefixPath("Creative"))
                settled()
                self.assertEqual(self.app.clipboard().text(), str(manager.root / "Creative"))
                self.assertTrue(self.host.copyPrefixHint("Creative", "plan"))
                self.assertTrue(self.app.clipboard().text().endswith("plan-init Creative"))
                self.assertFalse(self.host.copyPrefixHint("Creative;sh", "initialize"))
                self.assertFalse(self.host.copyInstallHint("dotnet"))
                run.assert_not_called()
                QTest.keyClick(self.window, Qt.Key.Key_Escape)
                QTest.qWait(100)
            self.assertFalse(self.warnings, self.warnings)

    def test_compat_register_guest_sysroot_and_plan(self):
        from unittest.mock import patch
        from apps.compat.catalog import Catalog
        from apps.compat.core import make_plan
        from apps.compat.tests.test_elf_launch import elf
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            engine = root / "engine"
            engine.write_bytes(b"fixture")
            engine.chmod(0o700)
            target = root / "arm.elf"
            target.write_bytes(elf(183, interpreter="/lib/ld.so"))
            guest = root / "guest"
            (guest / "lib").mkdir(parents=True)
            (guest / "lib/ld.so").write_bytes(elf(183))
            store = Catalog(root / "registry",
                            planner=lambda e, t, p=None, **kw: make_plan(e, t, p, lookup=lambda _: str(engine), **kw))
            self.load("compat", compat_store=store)

            def settled():
                for _ in range(SETTLE_POLLS):
                    if not self.host.busy:
                        break
                    QTest.qWait(20)
                self.assertFalse(self.host.busy)
                QTest.qWait(40)

            settled()
            with patch("apps.native.compat_host.start_catalog_approved") as spawn, patch(
                    "apps.compat.core.subprocess.run") as run:
                self.assertTrue(self.host.registerApp("Guest", "qemu-aarch64", str(target), "", str(guest)))
                settled()
                app_id = self.host.apps[0]["id"]
                self.assertTrue(self.host.prepareLaunch(app_id))
                settled()
                self.assertEqual(self.host.plan["argv"][1:3], ["-L", str(guest)])
                self.assertEqual(self.host.plan["environment"]["QEMU_LD_PREFIX"], str(guest))
                self.host.discardPlan()
                spawn.assert_not_called()
                run.assert_not_called()
            self.assertFalse(self.warnings, self.warnings)

    def test_compat_registered_app_diagnostics_never_launch(self):
        from PySide6.QtCore import QObject
        from unittest.mock import patch
        from apps.compat.catalog import Catalog
        from apps.compat.core import make_plan
        from apps.compat.tests.test_binary_details import pe
        # Probe only fixture tools, not the machine's installed runtimes or slow WSL PATH mounts.
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"PATH": tmp}):
            root = Path(tmp)
            engine = root / "engine"
            engine.write_bytes(b"fixture")
            engine.chmod(0o700)
            prefix = root / "prefix"
            prefix.mkdir(mode=0o700)
            target = root / "app.exe"
            target.write_bytes(pe())
            store = Catalog(root / "registry",
                            planner=lambda e, t, p=None: make_plan(e, t, p, lookup=lambda _: str(engine)))
            app = store.add("Example", "wine", str(target), str(prefix))
            self.load("compat", compat_store=store)
            self.window.resize(640, 820)

            def settled():
                for _ in range(SETTLE_POLLS):
                    if not self.host.busy:
                        break
                    QTest.qWait(20)
                self.assertFalse(self.host.busy)
                QTest.qWait(40)

            settled()
            with patch("apps.native.compat_host.start_catalog_approved") as spawn, patch(
                    "apps.compat.core.subprocess.run") as run:
                self.click("compatDiagnostic0")
                settled()
                result = self.host.appDiagnostic
                self.assertEqual(result["id"], app["id"])
                self.assertEqual(result["inspection"]["dependencies"]["status"], "parsed")
                self.assertIn("dxvk", {row["id"] for row in result["inspection"]["dependencies"]["hints"]})
                self.assertIn("dxvk", {row["verb"] for row in result["inspection"]["dependencies"]["component_candidates"]})
                self.assertEqual(result["components"]["status"], "manual-only")
                self.assertFalse(self.host.previewComponentPlan(app["id"], "saved", ["dxvk"]))
                self.assertFalse(self.host.copyComponentApproval(app["id"], "saved", ["dxvk"]))
                self.assertFalse(self.host.plan.get("engine"))
                dialog = self.window.findChild(QObject, "compatDiagnosticDialog")
                self.assertIsNotNone(dialog)
                self.assertTrue(dialog.property("visible"))
                self.assertEqual(result["experience"]["runs"], [])
                from apps.compat.experience import History, plan_digest
                with patch("apps.compat.experience.os.geteuid", return_value=1000):
                    observation = History(store).append(app["id"], plan_digest(store.plan(app["id"])), 0, 120)
                    self.assertTrue(self.host.diagnoseApp(app["id"]))
                    settled()
                    self.assertTrue(self.host.rateAppRun(app["id"], observation["id"], "partial"))
                    settled()
                    result = self.host.appDiagnostic
                    self.assertEqual(result["experience"]["runs"][0]["verdict"], "partial")
                    self.assertTrue(result["experience"]["runs"][0]["current_plan"])
                rev = result["wine_recipe"]["revision"]
                self.assertTrue(self.host.saveWineRecipe(app["id"], rev, "builtin", "quiet", "fps", 60))
                settled()
                updated = self.host.appDiagnostic["wine_recipe"]
                self.assertNotEqual(updated["revision"], rev)
                self.assertEqual(store.recipe(app["id"])["recipe"]["graphics"], "builtin")
                self.assertFalse(self.host.saveWineRecipe(app["id"], rev, "default", "default", "default", 0))
                self.assertFalse(self.host.appDiagnostic["experience"]["runs"][0]["current_plan"])
                with patch("apps.compat.experience.os.geteuid", return_value=1000):
                    self.assertTrue(self.host.clearAppHistory(app["id"]))
                    settled()
                    self.assertEqual(self.host.appDiagnostic["experience"]["runs"], [])
                QTest.keyClick(self.window, Qt.Key.Key_Escape)
                QTest.qWait(100)
                spawn.assert_not_called()
                run.assert_not_called()
            self.assertFalse(self.warnings, self.warnings)

    def test_compat_component_approval_copies_only_current_selection(self):
        from unittest.mock import patch
        from apps.compat.catalog import Catalog
        from apps.compat.core import make_plan
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            engine = root / "engine"
            engine.write_bytes(b"fixture")
            engine.chmod(0o700)
            prefix = root / "prefix"
            prefix.mkdir(mode=0o700)
            target = root / "app.exe"
            target.write_bytes(b"fixture")
            store = Catalog(root / "registry",
                            planner=lambda e, t, p=None: make_plan(e, t, p, lookup=lambda _: str(engine)))
            app = store.add("Example", "wine", str(target), str(prefix))
            report = store.diagnose(app["id"])
            report["components"] = {"status": "reviewable", "prefix": "work", "prefix_path": str(prefix),
                                    "tools_present": {"wine": True, "wineserver": True, "winetricks": True},
                                    "components": [{"verb": "dxvk", "label": "DXVK"}], "log": {"status": "absent"}}
            plan = {"prefix": "work", "prefix_path": str(prefix), "backup": "saved", "verbs": ["dxvk"],
                    "argv": ["/usr/bin/winetricks", "dxvk"], "apply_command": "approved-command", "warning": "review"}
            self.load("compat", compat_store=store)
            def settled():
                for _ in range(SETTLE_POLLS):
                    if not self.host.busy:
                        break
                    QTest.qWait(20)
                self.assertFalse(self.host.busy)
                QTest.qWait(40)
            settled()
            with patch.object(store, "diagnose", return_value=report), patch(
                    "apps.native.compat_host.ComponentManager") as manager, patch(
                    "apps.compat.core.subprocess.run") as run:
                manager.return_value.plan.return_value = plan
                self.click("compatDiagnostic0")
                settled()
                self.assertTrue(self.host.previewComponentPlan(app["id"], "saved", ["dxvk"]))
                settled()
                manager.return_value.plan.assert_called_once_with("work", "saved", ["dxvk"])
                self.assertFalse(self.host.copyComponentApproval(app["id"], "other", ["dxvk"]))
                self.assertFalse(self.host.copyComponentApproval(app["id"], "saved", ["vkd3d"]))
                self.assertTrue(self.host.copyComponentApproval(app["id"], "saved", ["dxvk"]))
                self.assertEqual(self.app.clipboard().text(), "approved-command")
                self.host.clearComponentPlan()
                self.assertFalse(self.host.copyComponentApproval(app["id"], "saved", ["dxvk"]))
                run.assert_not_called()
                QTest.keyClick(self.window, Qt.Key.Key_Escape)
                QTest.qWait(100)
            self.assertFalse(self.warnings, self.warnings)

    def test_compat_app_launcher_opens_plan_without_invocation(self):
        from unittest.mock import patch
        from apps.compat.catalog import Catalog
        from apps.compat.core import make_plan
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            engine = root / "engine"
            engine.write_bytes(b"fixture")
            engine.chmod(0o700)
            store = Catalog(root / "registry",
                            planner=lambda e, t, p=None: make_plan(e, t, p, lookup=lambda _: str(engine)))
            app = store.add("Example", "android", "com.example.app")
            with patch("apps.native.compat_host.start_catalog_approved") as spawn:
                self.load("compat", compat_store=store, compat_app_id=app["id"])
                for _ in range(SETTLE_POLLS):
                    if not self.host.busy and self.host.plan.get("engine"):
                        break
                    QTest.qWait(20)
                self.assertEqual(self.host.plan["engine"], "android")
                spawn.assert_not_called()
                self.host.discardPlan()
                QTest.qWait(100)
                self.assertFalse(self.host.confirmLaunch())
                spawn.assert_not_called()
            self.assertFalse(self.warnings, self.warnings)

    def test_compat_center_discovery_registers_only_explicit_candidate(self):
        from unittest.mock import patch
        from apps.compat.catalog import Catalog
        from apps.compat.core import make_plan
        from apps.native.compat_discovery import register_discovered
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            engine = root / "engine"
            engine.write_bytes(b"fixture")
            engine.chmod(0o700)
            store = Catalog(root / "registry",
                            planner=lambda e, t, p=None: make_plan(e, t, p, lookup=lambda _: str(engine)))
            candidate = {"name": "Krita", "engine": "flatpak-user", "target": "app/org.kde.krita/x86_64/stable"}
            result = {"source": "flatpak", "status": "snapshot", "apps": [candidate],
                      "limited": False, "invalid_count": 0, "sources": {}, "verification": "reported-only"}
            self.load("compat", compat_store=store)
            self.window.resize(480, 760)

            def settled():
                for _ in range(SETTLE_POLLS):
                    if not self.host.busy:
                        break
                    QTest.qWait(20)
                self.assertFalse(self.host.busy)
                QTest.qWait(40)

            settled()
            with patch("apps.native.compat_host.discover", return_value=result) as query, patch(
                    "apps.native.compat_host.register_discovered",
                    side_effect=lambda s, source, e, t: register_discovered(s, source, e, t,
                        query=lambda _: result)) as register:
                self.assertFalse(self.host.registerDiscovered(candidate["engine"], candidate["target"]))
                self.click("compatDiscover")
                query.assert_not_called()
                self.assertTrue(self.host.discoverApps("flatpak"))
                settled()
                self.assertEqual(self.host.discovery["apps"], [candidate])
                self.assertEqual(self.host.apps, [])
                self.assertTrue(self.host.registerDiscovered(candidate["engine"], candidate["target"]))
                settled()
                self.assertEqual(len(self.host.apps), 1)
                register.assert_called_once()
                QTest.keyClick(self.window, Qt.Key.Key_Escape)
                QTest.qWait(100)
            self.assertFalse(self.warnings, self.warnings)

    def test_compat_waydroid_readiness_is_explicit_and_cancellable(self):
        from unittest.mock import patch
        from threading import Event
        from apps.compat.catalog import Catalog
        with tempfile.TemporaryDirectory() as tmp:
            self.load("compat", compat_store=Catalog(Path(tmp) / "registry"))
            self.window.resize(640, 820)
            def settled():
                for _ in range(SETTLE_POLLS):
                    if not self.host.busy:
                        break
                    QTest.qWait(20)
                self.assertFalse(self.host.busy)
                QTest.qWait(40)
            settled()
            report = {"engine": "waydroid", "status": "not-running-or-frozen",
                      "session": "STOPPED", "container": "RUNNING",
                      "host_hints": {"wayland": "socket-observed"},
                      "session_start_hint": "waydroid session start"}
            with patch("apps.compat.package_readiness.readiness", return_value=report) as read, patch(
                    "apps.native.compat_host.start_catalog_approved") as spawn:
                self.click("compatDiscover")
                read.assert_not_called()
                self.assertFalse(self.host.copyWaydroidSessionHint())
                self.click("compatCheckWaydroid")
                settled()
                self.assertEqual(self.host.waydroidReadiness["status"], "not-running-or-frozen")
                self.assertTrue(self.host.copyWaydroidSessionHint())
                self.assertEqual(self.host.apps, [])
                QTest.keyClick(self.window, Qt.Key.Key_Escape)
                QTest.qWait(100)
                self.assertEqual(self.host.waydroidReadiness, {})
                self.assertFalse(self.host.copyWaydroidSessionHint())
                release = Event()
                def delayed(*args):
                    release.wait(2)
                    return report
                read.side_effect = delayed
                self.assertTrue(self.host.checkWaydroid())
                try:
                    self.host.clearWaydroidReadiness()
                finally:
                    release.set()
                settled()
                self.assertEqual(self.host.waydroidReadiness, {})
                spawn.assert_not_called()
            self.assertFalse(self.warnings, self.warnings)

    def test_compat_scoped_discovery_registers_exact_candidate_and_clears_on_close(self):
        from unittest.mock import patch
        from threading import Event
        from apps.compat.catalog import Catalog
        from apps.compat.core import make_plan
        from apps.compat.scoped_inventory import register_scoped
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            engine = root / "engine"
            engine.write_bytes(b"fixture")
            engine.chmod(0o700)
            store = Catalog(root / "registry", planner=lambda e, t, p=None: make_plan(e, t, p, lookup=lambda _: str(engine)))
            row = {"name": "Work", "state": "reported", "evidence": "scope-evidence"}
            app = {"name": "Editor", "engine": "bottles", "target": "Work/Editor", "evidence": "program-evidence"}
            report = {"engine": "bottles", "selected": "Work", "status": "snapshot",
                      "environments": [row], "apps": [app], "tool_evidence": "tool", "invalid_count": 0}
            listing = dict(report, selected=None, apps=[])
            self.load("compat", compat_store=store)
            self.window.resize(640, 820)
            def settled():
                for _ in range(SETTLE_POLLS):
                    if not self.host.busy:
                        break
                    QTest.qWait(20)
                self.assertFalse(self.host.busy)
                QTest.qWait(40)
            settled()
            with patch("apps.native.compat_host.discover_scopes",
                       side_effect=lambda engine, scope: report if scope else listing) as read, patch(
                    "apps.native.compat_host.register_scoped",
                    side_effect=lambda store, snapshot, target: register_scoped(store, snapshot, target, query=lambda *a: report)) as register, patch(
                    "apps.native.compat_host.start_catalog_approved") as spawn:
                self.assertFalse(self.host.registerScoped("Work/Editor"))
                self.click("compatDiscoverScopes")
                read.assert_not_called()
                self.click("compatScopeList")
                settled()
                self.assertEqual(self.host.scopedDiscovery["environments"][0]["name"], "Work")
                self.assertNotIn("evidence", self.host.scopedDiscovery["environments"][0])
                self.assertFalse(self.host.registerScoped("Work/Editor"))
                self.assertTrue(self.host.discoverScopes("bottles", "Work"))
                settled()
                self.assertFalse(self.host.registerScoped("Work/Other"))
                self.assertTrue(self.host.registerScoped("Work/Editor"))
                settled()
                self.assertEqual(len(self.host.apps), 1)
                register.assert_called_once()
                spawn.assert_not_called()
                QTest.keyClick(self.window, Qt.Key.Key_Escape)
                QTest.qWait(100)
                self.assertFalse(self.host.scopedDiscovery.get("engine"))
                self.assertFalse(self.host.registerScoped("Work/Editor"))
                release = Event()
                def delayed(*args):
                    release.wait(2)
                    return listing
                read.side_effect = delayed
                self.assertTrue(self.host.discoverScopes("bottles", ""))
                try:
                    self.host.clearScopedDiscovery()
                finally:
                    release.set()
                settled()
                self.assertFalse(self.host.scopedDiscovery.get("engine"))
                spawn.assert_not_called()
            self.assertFalse(self.warnings, self.warnings)

    def test_compat_catalog_recovery_keeps_id_and_never_launches(self):
        from PySide6.QtCore import QObject
        from unittest.mock import patch
        from apps.compat.catalog import Catalog
        from apps.compat.core import make_plan
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            engine = root / "engine"
            engine.write_bytes(b"fixture")
            engine.chmod(0o700)
            app = root / "tool.py"
            app.write_text("print(1)")
            store = Catalog(root / "registry",
                            planner=lambda e, t, p=None: make_plan(e, t, p, lookup=lambda _: str(engine)))
            item = store.add("Tool", "python", str(app),
                             profile={"args": ["before"], "cwd": str(root), "venv": None})
            app.write_text("print(200)")
            self.load("compat", compat_store=store)
            self.window.resize(640, 820)

            def settled():
                for _ in range(SETTLE_POLLS):
                    if not self.host.busy:
                        break
                    QTest.qWait(20)
                self.assertFalse(self.host.busy)
                QTest.qWait(40)

            settled()
            with patch("apps.native.compat_host.start_catalog_approved") as spawn, patch(
                    "apps.compat.core.subprocess.run") as run, patch("apps.compat.catalog.os.geteuid", return_value=1000):
                self.assertTrue(self.host.auditRegistrations())
                settled()
                self.assertEqual(self.host.auditInfo["counts"]["needs-repair"], 1)
                self.click("compatRepair0")
                settled()
                dialog = self.window.findChild(QObject, "compatRepairDialog")
                self.assertIsNotNone(dialog)
                self.assertTrue(dialog.property("visible"))
                self.assertEqual(self.host.repairInfo["checks"]["target"], "changed")
                self.assertEqual(self.item("compatRepairTarget").property("text"), str(app))
                self.assertEqual(self.item("compatRepairProfileArguments").property("text"), '["before"]')
                self.assertEqual(self.item("compatRepairProfileCwd").property("text"), str(root))
                self.assertTrue(self.host.previewRepair(item["id"], "python", str(app), "", ""))
                settled()
                self.assertTrue(self.host.repairPlan["changed"])
                self.host.cancelRepair()
                self.assertFalse(self.host.applyRepair(item["id"]))
                self.assertTrue(self.host.openRepair(item["id"]))
                settled()
                self.assertTrue(self.host.previewRepair(item["id"], "python", str(app), "", ""))
                settled()
                self.host.discardRepairPlan()
                self.assertFalse(self.host.applyRepair(item["id"]))
                import json
                profile = json.dumps({"args": ["after", "한글 path", ""], "cwd": str(root), "venv": None})
                self.assertTrue(self.host.previewRepair(item["id"], "python", str(app), "", "", profile))
                settled()
                self.assertTrue(self.host.applyRepair(item["id"]))
                self.assertFalse(self.host.applyRepair(item["id"]))
                settled()
                self.assertEqual(self.host.apps, [item])
                self.assertEqual(self.host.auditInfo, {})
                self.assertEqual(store.plan(item["id"]).argv[-1], str(app))
                self.assertEqual(store.plan(item["id"]).arguments, ("after", "한글 path", ""))
                self.assertEqual(store.plan(item["id"]).cwd, str(root))
                self.assertTrue(self.host.prepareLaunch(item["id"]))
                settled()
                self.assertEqual(self.host.plan["argv"][-3:], ["after", "한글 path", ""])
                self.assertEqual(self.host.plan["cwd"], str(root))
                self.host.discardPlan()
                QTest.keyClick(self.window, Qt.Key.Key_Escape)
                QTest.qWait(100)
                spawn.assert_not_called()
                run.assert_not_called()
            self.assertFalse(self.warnings, self.warnings)

    def test_compat_center_catalog_and_single_use_approval(self):
        from unittest.mock import patch
        from apps.compat.catalog import Catalog
        from apps.compat.core import make_plan
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            engine = root / "engine"
            engine.write_bytes(b"fixture")
            engine.chmod(0o700)
            app = root / "app.jar"
            app.write_bytes(b"fixture")
            store = Catalog(root / "registry",
                            planner=lambda e, t, p=None: make_plan(e, t, p, lookup=lambda _: str(engine)))
            self.load("compat", compat_store=store)
            self.window.resize(480, 760)

            def settled():
                for _ in range(SETTLE_POLLS):
                    if not self.host.busy:
                        break
                    QTest.qWait(20)
                self.assertFalse(self.host.busy)
                QTest.qWait(40)

            settled()
            self.assertEqual(self.host.apps, [])
            self.assertTrue(self.host.registerApp("Java 앱", "java", str(app), ""))
            settled()
            self.assertEqual(len(self.host.apps), 1)
            self.assertEqual(self.host.apps[0]["name"], "Java 앱")
            app_id = self.host.apps[0]["id"]
            with patch("apps.native.compat_host.start_catalog_approved") as spawn:
                spawn.return_value.poll.return_value = None
                self.assertFalse(self.host.confirmLaunch())
                self.click("compatPlan0")
                settled()
                self.assertEqual(self.host.plan["engine"], "java")
                spawn.assert_not_called()
                QTest.keyClick(self.window, Qt.Key.Key_Escape)
                QTest.qWait(100)
                self.assertEqual(self.host.plan, {})
                self.click("compatPlan0")
                settled()
                self.assertEqual(self.host.plan["engine"], "java")
                self.assertTrue(self.host.confirmLaunch())
                self.assertFalse(self.host.confirmLaunch())
                spawn.assert_called_once()
            self.assertTrue(self.host.unregisterApp(app_id))
            settled()
            self.assertEqual(self.host.apps, [])
            self.assertTrue(app.exists())
            self.assertFalse(self.warnings, self.warnings)

    def files_until(self, predicate, timeout_ms=3000):
        for _ in range(timeout_ms // 20):
            if predicate():
                return
            QTest.qWait(20)
        self.assertTrue(predicate(), self.warnings)

    def test_files_split_search_sort_and_fresh_tab_reopen(self):
        from PySide6.QtCore import QPointF

        def click_field(name):
            field = self.item(name)
            self.assertGreaterEqual(field.width(), 48)
            self.assertGreaterEqual(field.height(), 48)
            # TextInput.boundingRect() includes scrolled text. Its center can
            # land on the parent-folder button instead of the visible field.
            center = field.mapToScene(QPointF(field.width() / 2, field.height() / 2))
            QTest.mouseClick(self.window, Qt.MouseButton.LeftButton,
                             Qt.KeyboardModifier.NoModifier, center.toPoint())
            self.files_until(field.hasActiveFocus)
            return field

        with tempfile.TemporaryDirectory() as tmp:
            left = Path(tmp) / ("long-folder-" * 8)
            left.mkdir()
            right = left / "other"
            right.mkdir()
            (left / "keep.png").write_bytes(b"x")
            (left / "keep.txt").write_text("text")
            (right / "match-a.txt").write_text("a")
            (right / "match-b.txt").write_text("bbbb")
            (right / "other.txt").write_text("other")
            (right / ".match-hidden.txt").write_text("hidden")
            self.load("files", files_home=left)
            self.window.resize(1060, 760)
            QTest.qWait(100)
            self.files_until(lambda: not self.host.busy)
            self.host.filterFiles("keep", False, "image")
            selected = self.item("filesListing")
            selected.setProperty("currentIndex", 0)
            self.click("filesSplit")
            self.files_until(lambda: not self.host.busy)
            folder = click_field("filesSplitPath")
            folder.setProperty("text", str(right))
            QTest.keyClick(self.window, Qt.Key.Key_Return)
            self.files_until(lambda: not self.host.busy and self.host.splitPath == str(right))
            search = click_field("filesSplitSearch")
            for key in (Qt.Key.Key_M, Qt.Key.Key_A, Qt.Key.Key_T, Qt.Key.Key_C, Qt.Key.Key_H):
                QTest.keyClick(self.window, key)
            self.assertEqual([row["name"] for row in self.host.splitRows], ["match-a.txt", "match-b.txt"])
            sort = self.item("filesSplitSort")
            sort.forceActiveFocus()
            QTest.keyClick(self.window, Qt.Key.Key_Down)
            self.assertEqual([row["name"] for row in self.host.splitRows], ["match-b.txt", "match-a.txt"])
            self.assertEqual(self.host.filterCategory, "image")
            self.assertEqual(self.host.searchQuery, "keep")
            self.assertEqual([row["name"] for row in self.host.rows], ["keep.png"])
            self.assertEqual(selected.property("currentIndex"), 0)

            self.click("filesNewTab")
            self.host.openDirectory(str(right))
            self.files_until(lambda: not self.host.busy and self.host.currentPath == str(right))
            self.host.filterFiles("match", True, "document")
            self.window.requestActivate()
            self.assertTrue(QTest.qWaitForWindowActive(self.window, 1000))
            QTest.keyClick(self.window, Qt.Key.Key_Left,
                           Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier)
            QTest.qWait(60)
            self.assertEqual(self.host.activeTab, 0)
            self.assertEqual(self.host.filterCategory, "document")
            self.click("filesCloseTab")
            (right / "fresh.txt").write_text("fresh")
            self.assertEqual(self.host.filterCategory, "image")
            QTest.keyClick(self.window, Qt.Key.Key_T,
                           Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
            self.files_until(lambda: not self.host.busy and self.host.currentPath == str(right))
            self.assertEqual(self.host.searchQuery, "match")
            self.assertEqual(self.host.filterCategory, "document")
            self.assertTrue(self.host.showHidden)
            self.assertTrue(self.host.canBack)
            # Search state is preserved; check the fresh scan before filtering.
            self.assertIn("fresh.txt", [row["name"] for row in self.host._tab.snapshot["rows"]])
            self.assertEqual(search.property("text"), "match")
            self.window.resize(600, 760)
            self.files_until(lambda: not search.isVisible())
            self.window.resize(1060, 760)
            self.files_until(search.isVisible)
            self.assertEqual(self.host.splitPath, str(right))
            self.assertFalse(self.warnings, self.warnings)

    def test_files_split_keyboard_paging_keeps_search_and_left_selection(self):
        from PySide6.QtGui import QInputMethodEvent

        with tempfile.TemporaryDirectory() as tmp:
            left = Path(tmp) / "left"
            right = Path(tmp) / "right"
            left.mkdir()
            right.mkdir()
            (left / "selected.txt").touch()
            for index in range(60):
                (right / f"match-{index:02d}.txt").touch()
            (right / "other.txt").touch()
            self.load("files", files_home=left)
            self.window.resize(1220, 1100)
            self.files_until(lambda: not self.host.busy)
            self.click("fileEntry0")
            self.click("filesSplit")
            self.files_until(lambda: not self.host.busy)
            folder = self.item("filesSplitPath")
            folder.forceActiveFocus()
            folder.setProperty("text", str(right))
            QTest.keyClick(self.window, Qt.Key.Key_Return)
            self.files_until(lambda: not self.host.busy and self.host.splitPath == str(right))

            search = self.item("filesSplitSearch")
            search.forceActiveFocus()
            QTest.keyClick(self.window, Qt.Key.Key_M)
            listing = self.item("filesSplitListing")
            self.assertEqual(listing.property("count"), 60)
            self.app.sendEvent(search, QInputMethodEvent("한", []))
            self.assertTrue(search.property("inputMethodComposing"))
            QTest.keyClick(self.window, Qt.Key.Key_Down)
            self.assertTrue(search.hasActiveFocus())
            self.app.sendEvent(search, QInputMethodEvent())
            QTest.keyClick(self.window, Qt.Key.Key_Down)
            self.assertTrue(listing.hasActiveFocus())
            self.assertEqual(listing.property("currentIndex"), 0)

            row_height = self.item("filesSplitEntry0").height()
            spacing = listing.property("spacing")
            page = max(1, int((listing.height() + spacing) / (row_height + spacing)))
            self.assertGreater(page, 1, (listing.height(), row_height, self.window.height()))
            QTest.keyClick(self.window, Qt.Key.Key_PageDown)
            self.assertEqual(listing.property("currentIndex"), page)
            QTest.keyClick(self.window, Qt.Key.Key_PageUp)
            self.assertEqual(listing.property("currentIndex"), 0)
            QTest.keyClick(self.window, Qt.Key.Key_End)
            self.assertEqual(listing.property("currentIndex"), 59)
            QTest.keyClick(self.window, Qt.Key.Key_PageDown)
            self.assertEqual(listing.property("currentIndex"), 59)
            QTest.keyClick(self.window, Qt.Key.Key_Home)
            self.assertEqual(listing.property("currentIndex"), 0)
            QTest.keyClick(self.window, Qt.Key.Key_Escape)
            self.assertTrue(search.hasActiveFocus())
            self.assertEqual(search.property("selectedText"), "m")
            self.assertEqual(listing.property("count"), 60)
            self.assertEqual(self.window.property("selectedPath"), str(left / "selected.txt"))
            self.assertEqual(self.host.currentPath, str(left))
            self.assertEqual(self.host.splitPath, str(right))
            self.assertEqual(self.host.preview, {})
            self.assertFalse(self.warnings, self.warnings)

    def test_files_reopen_failure_keeps_active_tab_and_retries(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            folder = home / "closed"
            folder.mkdir()
            (home / "active.txt").write_text("keep me")
            self.load("files", files_home=home)
            self.files_until(lambda: not self.host.busy)
            self.assertTrue(self.host.newTab())
            self.host.openDirectory(str(folder))
            self.files_until(lambda: not self.host.busy)
            self.assertTrue(self.host.closeTab())
            self.host.filterFiles("active", False, "document")
            listing = self.item("filesListing")
            listing.setProperty("currentIndex", 0)
            folder.rmdir()
            self.assertTrue(self.host.reopenTab())
            self.files_until(lambda: not self.host.busy)
            self.assertEqual(len(self.host.tabs), 1)
            self.assertEqual(self.host.currentPath, str(home))
            self.assertEqual(listing.property("currentIndex"), 0)
            self.assertEqual(self.host.filterCategory, "document")
            self.assertTrue(self.host.canReopenTab)
            self.assertTrue(self.host.openMessage)
            folder.mkdir()
            (folder / "fresh.txt").write_text("fresh")
            self.assertTrue(self.host.reopenTab())
            self.files_until(lambda: not self.host.busy)
            self.assertEqual(self.host.currentPath, str(folder))
            self.assertEqual([row["name"] for row in self.host.rows], ["fresh.txt"])
            self.assertFalse(self.host.canReopenTab)
            self.assertFalse(self.warnings, self.warnings)

    def test_files_reopen_rejects_redirect_and_skips_only_failed_entry(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            older = home / "older"
            closed = home / "closed"
            target = home / "redirect"
            for folder in (older, closed, target):
                folder.mkdir()
            (home / "active.txt").touch()
            self.load("files", files_home=home)
            self.window.resize(360, 760)
            self.files_until(lambda: not self.host.busy)
            for folder in (older, closed):
                self.assertTrue(self.host.newTab())
                self.host.openDirectory(str(folder))
                self.files_until(lambda: not self.host.busy and self.host.currentPath == str(folder))
                self.assertTrue(self.host.closeTab())
            self.assertTrue(self.host.filterFiles("active", False, "document"))
            listing = self.item("filesListing")
            listing.setProperty("currentIndex", 0)
            self.assertEqual(self.window.property("selectedPath"), str(home / "active.txt"))

            closed.rmdir()
            closed.symlink_to(target, target_is_directory=True)
            self.assertTrue(self.host.reopenTab())
            self.files_until(lambda: not self.host.busy)
            self.assertEqual(self.host.currentPath, str(home))
            self.assertEqual(len(self.host.tabs), 1)
            self.assertTrue(self.host.tabRestoreFailed)
            self.assertEqual(self.window.property("selectedPath"), str(home / "active.txt"))
            self.click("filesTabActions")
            self.click("filesDiscardFailedTab")
            self.assertFalse(self.host.tabRestoreFailed)
            self.assertTrue(self.host.canReopenTab)
            self.assertEqual(self.host.searchQuery, "active")
            self.assertEqual(self.window.property("selectedPath"), str(home / "active.txt"))
            self.assertTrue(self.host.reopenTab())
            self.files_until(lambda: not self.host.busy and self.host.currentPath == str(older))
            self.assertFalse(self.host.canReopenTab)
            self.assertEqual(self.host.searchQuery, "")
            self.assertFalse(self.warnings, self.warnings)

    def test_files_pending_reopen_locks_left_filters_and_view(self):
        from threading import Event
        from unittest.mock import patch
        from apps.native.files import scan_directory

        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            closed = home / "closed"
            closed.mkdir()
            (home / "active.txt").touch()
            self.load("files", files_home=home)
            self.window.resize(640, 820)
            self.files_until(lambda: not self.host.busy)
            self.assertTrue(self.host.newTab())
            self.host.openDirectory(str(closed))
            self.files_until(lambda: not self.host.busy and self.host.currentPath == str(closed))
            self.assertTrue(self.host.closeTab())
            self.assertTrue(self.host.filterFiles("active", False, "document"))
            self.click("filesFilterTools")
            entered, release = Event(), Event()

            def scan(path):
                if path == str(closed):
                    entered.set()
                    if not release.wait(8):
                        raise RuntimeError("reopen test was not released")
                return scan_directory(path)

            with patch("apps.native.files_host.scan_directory", side_effect=scan):
                try:
                    self.assertTrue(self.host.reopenTab())
                    self.files_until(entered.is_set)
                    self.assertFalse(self.item("filesSearch").isEnabled())
                    for name in ("filesClearSearch", "filesViewMode", "filesHidden",
                                 "filesFilterTools", "filesFilter_all", "filesResetFilters"):
                        self.assertFalse(self.item(name).isEnabled(), name)
                    self.assertFalse(self.host.filterFiles("changed", True, "all"))
                    self.host.setGridMode(True)
                    self.assertEqual(self.host.searchQuery, "active")
                    self.assertFalse(self.host.gridMode)
                finally:
                    release.set()
                self.files_until(lambda: not self.host.busy and self.host.currentPath == str(closed))
            self.assertTrue(self.item("filesSearch").isEnabled())
            self.assertTrue(self.host.selectTab(0))
            self.assertEqual(self.host.searchQuery, "active")
            self.assertEqual(self.host.filterCategory, "document")
            self.assertFalse(self.host.showHidden)
            self.assertFalse(self.host.gridMode)
            self.assertFalse(self.warnings, self.warnings)

    def test_files_passive_scan_does_not_queue_foreground_navigation(self):
        from threading import Event
        from unittest.mock import patch
        from apps.native.files import scan_directory

        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            other = Path(tmp) / "other"
            home.mkdir()
            other.mkdir()
            (other / "destination.txt").touch()
            self.load("files", files_home=home)
            self.files_until(lambda: not self.host.busy)
            entered, release, navigated = Event(), Event(), Event()

            def scan(path):
                result = scan_directory(path)
                if path == str(home):
                    entered.set()
                    if not release.wait(8):
                        raise RuntimeError("passive scan test was not released")
                elif path == str(other):
                    navigated.set()
                return result

            with patch("apps.native.files_host.scan_directory", side_effect=scan):
                try:
                    (home / "arrived.txt").touch()
                    self.files_until(entered.is_set)
                    self.assertFalse(self.host.busy)
                    self.host.openDirectory(str(other))
                    self.files_until(navigated.is_set)
                    self.files_until(lambda: not self.host.busy and self.host.currentPath == str(other))
                    self.assertFalse(release.is_set())
                finally:
                    release.set()
                self.files_until(lambda: self.host._auto_future is None)
            self.assertEqual(self.host.currentPath, str(other))
            self.assertEqual([row["name"] for row in self.host.rows], ["destination.txt"])
            self.assertFalse(self.warnings, self.warnings)

    def test_files_passive_refresh_keeps_manual_navigation_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            self.load("files", files_home=home)
            self.files_until(lambda: not self.host.busy)
            self.host.openDirectory(str(home / "missing"))
            self.files_until(lambda: not self.host.busy)
            manual_error = self.host.error
            self.assertTrue(manual_error)
            self.assertEqual(self.host.currentPath, str(home))
            (home / "arrived.txt").touch()
            self.files_until(lambda: any(row["name"] == "arrived.txt" for row in self.host.rows))
            self.assertEqual(self.host.error, manual_error)
            self.host.refreshFiles()
            self.files_until(lambda: not self.host.busy)
            self.assertEqual(self.host.error, "")
            self.assertFalse(self.warnings, self.warnings)

    def test_files_tab_switch_catches_up_once_when_watch_registration_fails(self):
        from unittest.mock import patch
        from apps.native.files import scan_directory

        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            other = Path(tmp) / "other"
            home.mkdir()
            other.mkdir()
            self.load("files", files_home=home)
            self.files_until(lambda: not self.host.busy)
            self.assertTrue(self.host.newTab())
            self.host.openDirectory(str(other))
            self.files_until(lambda: not self.host.busy and self.host.currentPath == str(other))
            (home / "missed.txt").touch()
            with patch.object(self.host._watcher, "addPath", return_value=False), patch(
                    "apps.native.files_host.scan_directory", wraps=scan_directory) as read:
                self.assertTrue(self.host.selectTab(0))
                self.files_until(lambda: [row["name"] for row in self.host.rows] == ["missed.txt"])
                self.assertFalse(self.host._refresh.pending)
                self.assertFalse(self.host._refresh_delay.isActive())
                read.assert_called_once_with(str(home))
            self.assertFalse(self.warnings, self.warnings)
    def test_files_channel_delivery_rejects_replacement_after_cache_hit(self):
        from unittest.mock import patch
        from PySide6.QtGui import QImage

        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            path = home / "texture.png"
            replacement = home / "replacement.png"
            image = QImage(64, 64, QImage.Format.Format_RGBA8888)
            image.fill(0x807F4020)
            self.assertTrue(image.save(str(path)))
            self.assertTrue(image.save(str(replacement)))
            self.load("files", files_home=home)
            self.files_until(lambda: not self.host.busy)
            self.host.setAutoRefreshBlocked(True)
            self.assertTrue(self.host.requestPreview(str(path)))
            self.files_until(lambda: not self.host.previewBusy)
            self.assertTrue(self.host.requestPreviewChannel("r"))
            self.files_until(lambda: not self.host.previewBusy)
            original = self.host._preview_cache.load_channel

            def replace_after_hit(*args, **kwargs):
                source = original(*args, **kwargs)
                replacement.replace(path)
                return source

            with (
                patch.object(self.host._preview_cache, "load_channel", side_effect=replace_after_hit),
                patch("apps.native.files_host.load_preview_channel",
                      side_effect=AssertionError("a preview cache hit must not decode")),
            ):
                self.assertTrue(self.host.requestPreviewChannel("r"))
                self.files_until(lambda: not self.host.previewBusy)
            self.assertEqual(self.host.preview.get("kind"), "error")
            self.assertNotIn("source", self.host.preview)
            self.assertNotIn("channelSource", self.host.preview)

    def test_files_image_inspector_keyboard_and_resize(self):
        from base64 import b64decode
        from PySide6.QtCore import QPointF
        from PySide6.QtGui import QImage, QWheelEvent

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            image = QImage(1600, 1200, QImage.Format.Format_RGBA8888)
            image.fill(0x807F4020)
            texture = folder / "texture.png"
            self.assertTrue(image.save(str(texture)))
            original = texture.read_bytes()
            self.load("files", files_home=folder)
            self.window.resize(840, 800)
            self.files_until(lambda: not self.host.busy)
            self.click("fileEntry0")
            QTest.keyClick(self.window, Qt.Key.Key_Space)
            self.files_until(lambda: not self.host.previewBusy and self.host.preview.get("kind") == "image")
            self.files_until(lambda: self.item("filesPreviewImage").property("previewReady"))
            info = self.host.preview["imageInfo"]
            self.assertEqual((self.host.preview["width"], self.host.preview["height"]), (1600, 1200))
            self.assertEqual((info["previewWidth"], info["previewHeight"]), (1024, 768))
            self.assertEqual(info["aspectRatio"], "4:3")
            self.assertEqual(info["format"], "PNG")
            self.assertEqual(info["fileBytes"], len(original))
            self.assertTrue(info["previewHasAlpha"])
            self.assertFalse(info["powerOfTwo"])

            preview = self.item("filesPreviewImage")
            url = preview.property("source")
            checkerboard = self.item("filesPreviewCheckerboard")
            self.assertTrue(checkerboard.isVisible())
            for color in ("#ffffff", "#202124"):
                self.click("filesPreviewBackgroundMode")
                self.assertFalse(checkerboard.isVisible())
                self.assertEqual(self.item("filesPreviewBackdrop").property("color").name(), color)
            self.click("filesPreviewBackgroundMode")
            self.assertTrue(checkerboard.isVisible())
            self.assertEqual(preview.property("source"), url)

            viewport = self.item("filesPreviewViewport")
            surface = self.item("filesPreviewSurface")
            self.assertFalse(viewport.property("interactive"))
            viewport.forceActiveFocus()
            anchor = QPointF(viewport.width() * 0.65, viewport.height() * 0.5)
            cursor = viewport.mapToScene(anchor)
            def scroll_step(delta):
                wheel = QWheelEvent(cursor, cursor, QPoint(), QPoint(0, delta),
                                    Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                                    Qt.ScrollPhase.NoScrollPhase, False)
                QGuiApplication.sendEvent(self.window, wheel)

            scroll_step(60)
            self.assertEqual(viewport.property("zoom"), 1)
            scroll_step(60)
            self.assertEqual(viewport.property("zoom"), 1.5)
            # The first increment can leave the image narrower than the view.
            # Test the horizontal anchor on the step where panning is possible.
            before_anchor = surface.mapFromItem(viewport, anchor)
            scroll_step(120)
            self.assertEqual(viewport.property("zoom"), 2)
            self.assertGreater(viewport.property("contentWidth"), viewport.width())
            after_anchor = surface.mapFromItem(viewport, anchor)
            self.assertAlmostEqual(after_anchor.x(), before_anchor.x(), delta=1)
            self.assertAlmostEqual(after_anchor.y(), before_anchor.y(), delta=1)
            for _ in range(3):
                QTest.keyClick(self.window, Qt.Key.Key_Equal)
            QTest.keyClick(self.window, Qt.Key.Key_Right)
            self.assertEqual(viewport.property("zoom"), 3.5)
            scroll_before = viewport.property("contentX")
            center = viewport.mapToScene(viewport.boundingRect().center()).toPoint()
            QTest.mousePress(self.window, Qt.MouseButton.LeftButton, pos=center)
            QTest.mouseMove(self.window, center - QPoint(40, 0), 30)
            QTest.mouseMove(self.window, center - QPoint(90, 0), 30)
            QTest.mouseRelease(self.window, Qt.MouseButton.LeftButton, pos=center - QPoint(90, 0))
            self.files_until(lambda: not viewport.property("moving"))
            self.assertGreater(viewport.property("contentX"), scroll_before)
            viewport.forceActiveFocus()

            def normalized_x():
                return (viewport.property("contentX") + viewport.width() / 2) / (
                    viewport.property("fitWidth") * viewport.property("zoom"))

            before = normalized_x()
            QTest.keyClick(self.window, Qt.Key.Key_R)
            self.files_until(lambda: self.host.preview.get("channelMode") == "r")
            channel = self.item("filesPreviewChannelImage")
            self.files_until(channel.isVisible)
            self.assertFalse(self.item("filesPreviewImage").isVisible())
            QTest.keyClick(self.window, Qt.Key.Key_P)
            self.assertFalse(channel.property("smooth"))

            source = QImage.fromData(b64decode(self.host.preview["source"].split(",", 1)[1]))
            color = source.pixelColor(3, 1)
            for key, mode, value in ((Qt.Key.Key_R, "r", color.red()), (Qt.Key.Key_G, "g", color.green()),
                                     (Qt.Key.Key_B, "b", color.blue()), (Qt.Key.Key_A, "a", color.alpha())):
                if self.host.preview.get("channelMode") != mode:
                    QTest.keyClick(self.window, key)
                self.files_until(lambda: not self.host.previewBusy
                                 and self.host.preview.get("channelMode") == mode)
                encoded = self.host.preview["channelSource"].split(",", 1)[1]
                pixels = QImage.fromData(b64decode(encoded))
                self.assertEqual(pixels.size(), source.size())
                self.assertEqual(pixels.pixelColor(3, 1).getRgb(), (value, value, value, 255))
            self.assertEqual(self.host.preview["imageInfo"], info)
            self.assertEqual(preview.property("source"), url)

            self.window.resize(320, 630)
            QTest.qWait(100)
            zoom_controls = self.item("filesPreviewZoomControls")
            self.assertEqual(zoom_controls.property("columns"), 2)
            self.assertTrue(self.item("filesPreviewSummary").isVisible())
            self.assertAlmostEqual(normalized_x(), before, delta=0.02)
            self.click("filesPreviewDetailsToggle")
            status = self.item("filesPreviewStatus")
            self.assertTrue(status.isVisible())
            for value in ("1600", "1200", "1024", "768", "PNG", "4:3"):
                self.assertIn(value, status.property("text"))
            viewport.forceActiveFocus()
            QTest.keyClick(self.window, Qt.Key.Key_C)
            self.files_until(lambda: self.host.preview.get("channelMode") == "rgba")
            self.assertTrue(self.item("filesPreviewImage").isVisible())
            self.assertFalse(self.item("filesPreviewImage").property("smooth"))
            QTest.keyClick(self.window, Qt.Key.Key_0)
            self.assertEqual(viewport.property("zoom"), 1)
            self.window.resize(320, 360)
            QTest.qWait(100)
            self.assertGreaterEqual(viewport.height(), 48)
            zoom_in = self.item("filesPreviewZoomIn")
            zoom_in.forceActiveFocus()
            QTest.qWait(30)
            self.click("filesPreviewZoomIn")
            self.assertEqual(viewport.property("zoom"), 1.5)
            QTest.keyClick(self.window, Qt.Key.Key_Escape)
            self.files_until(lambda: not self.host.preview)
            self.assertEqual(texture.read_bytes(), original)
            self.assertFalse(self.warnings, self.warnings)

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
                for _ in range(SETTLE_POLLS):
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
            self.click("filesFilterTools")
            self.click("filesHidden")
            self.click("filesFilterTools")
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
            for _ in range(SETTLE_POLLS):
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

    def test_files_refresh_keeps_selected_path_after_reorder_and_removal(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            (path / "a.txt").write_text("alpha")
            selected = path / "c.txt"
            selected.write_text("charlie")
            self.load("files", files_home=path)
            self.window.resize(640, 760)

            def settled():
                for _ in range(SETTLE_POLLS):
                    if not self.host.busy:
                        break
                    QTest.qWait(20)
                self.assertFalse(self.host.busy)
                QTest.qWait(50)

            settled()
            self.click("fileEntry1")
            self.assertEqual(self.window.property("selectedPath"), str(selected))
            (path / "b.txt").write_text("bravo")
            self.click("filesRefresh")
            settled()
            self.assertEqual(self.window.property("selectedPath"), str(selected))
            self.assertEqual(self.item("filesListing").property("currentIndex"), 2)

            QTest.keyClick(self.window, Qt.Key.Key_F5)
            settled()
            self.assertEqual(self.window.property("selectedPath"), str(selected))

            selected.unlink()
            self.click("filesRefresh")
            settled()
            self.assertEqual(self.window.property("selectedPath"), "")
            self.assertEqual(self.item("filesListing").property("currentIndex"), -1)
            # A subsequent refresh must not resurrect the removed selection.
            selected.write_text("new file")
            QTest.keyClick(self.window, Qt.Key.Key_F5)
            settled()
            self.assertEqual(self.window.property("selectedPath"), "")
            self.assertEqual(self.item("filesListing").property("currentIndex"), -1)

            self.click("fileEntry0")
            self.click("filesNewTab")
            self.assertEqual(self.window.property("selectedPath"), "")
            self.click("filesCloseTab")
            self.assertEqual(self.window.property("selectedPath"), "")
            self.assertFalse(self.warnings, self.warnings)

    def test_files_refresh_respects_filter_changed_during_scan(self):
        from threading import Event
        from unittest.mock import patch
        from apps.native.files_host import scan_directory

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            (path / "a.txt").touch()
            (path / "b.txt").touch()
            self.load("files", files_home=path)
            self.window.resize(640, 760)

            def settled():
                for _ in range(SETTLE_POLLS):
                    if not self.host.busy:
                        break
                    QTest.qWait(20)
                self.assertFalse(self.host.busy)
                QTest.qWait(50)

            settled()
            self.click("fileEntry1")
            self.assertEqual(self.window.property("selectedPath"), str(path / "b.txt"))
            gate = Event()

            def delayed(directory):
                if not gate.wait(5):
                    raise RuntimeError("test scan gate timed out")
                return scan_directory(directory)

            with patch("apps.native.files_host.scan_directory", side_effect=delayed):
                try:
                    self.click("filesRefresh")
                    self.assertTrue(self.host.busy)
                    self.host.filterFiles("a.txt", False)
                    self.assertEqual(self.host.searchQuery, "a.txt")
                finally:
                    gate.set()
                settled()
            self.assertFalse(self.host.error)
            self.assertEqual(self.item("filesListing").property("count"), 1)
            self.assertEqual(self.item("filesListing").property("currentIndex"), -1)
            self.assertEqual(self.window.property("selectedPath"), "")
            self.host.filterFiles("", False)
            QTest.qWait(50)
            self.assertEqual(self.window.property("selectedPath"), "")

            # Clearing the filter before the scan completes must not revive
            # a selection that was already excluded by the intermediate filter.
            self.click("fileEntry1")
            gate.clear()
            with patch("apps.native.files_host.scan_directory", side_effect=delayed):
                try:
                    self.click("filesRefresh")
                    self.assertTrue(self.host.busy)
                    self.host.filterFiles("a.txt", False)
                    self.host.filterFiles("", False)
                finally:
                    gate.set()
                settled()
            self.assertFalse(self.host.error)
            self.assertEqual(self.item("filesListing").property("count"), 2)
            self.assertEqual(self.item("filesListing").property("currentIndex"), -1)
            self.assertEqual(self.window.property("selectedPath"), "")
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
                for _ in range(SETTLE_POLLS):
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
                for _ in range(SETTLE_POLLS):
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

    def test_files_preview_rejects_replacement_after_worker_decode(self):
        from unittest.mock import patch
        from apps.native.files_image_preview import load_preview

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            document = root / "scene.txt"
            document.write_text("old")
            self.load("files", files_home=root)

            def until(predicate):
                for _ in range(250):
                    if predicate():
                        return
                    QTest.qWait(20)
                self.assertTrue(predicate(), self.warnings)

            until(lambda: not self.host.busy and self.host.currentPath == tmp)

            def decode_then_replace(path, expected, *, cancelled=None):
                result = load_preview(path, expected, cancelled=cancelled)
                replacement = root / "replacement"
                replacement.write_text("new")
                replacement.replace(document)
                return result

            with patch("apps.native.files_host.load_preview", side_effect=decode_then_replace):
                self.assertTrue(self.host.requestPreview(str(document)))
                until(lambda: not self.host.previewBusy)
            self.assertEqual(self.host.preview["kind"], "error")
            self.assertNotIn("text", self.host.preview)
            self.host.cancelPreview()
            self.assertEqual(self.host.preview, {})
            self.host.refreshFiles()
            until(lambda: not self.host.busy)
            self.assertTrue(self.host.requestPreview(str(document)))
            until(lambda: not self.host.previewBusy)
            self.assertEqual(self.host.preview["kind"], "text")
            self.assertEqual(self.host.preview["text"], "new")
            self.host.cancelPreview()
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
            self.window.resize(640, 820)
            opened = []
            self.host._open_url = lambda url: opened.append(url.toLocalFile()) or True

            def settled():
                for _ in range(SETTLE_POLLS):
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
                    self.assertNotIn(str(document), [row["path"] for row in self.host.rows])
                    self.host.filterFiles("", False)
                    self.assertIn(str(document), [row["path"] for row in self.host.rows])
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

    def test_files_open_rejects_replaced_snapshot_before_dispatch(self):
        from threading import Event
        from unittest.mock import patch
        from apps.native.files_open import validate_open

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "document.txt"
            path.write_text("visible", encoding="utf-8")
            self.load("files", files_home=tmp)
            self.files_until(lambda: not self.host.busy and self.host.currentPath == tmp)
            opened = []
            self.host._open_url = lambda url: opened.append(url.toLocalFile()) or True
            gate = Event()

            def wait_for_snapshot(*args):
                if not gate.wait(3):
                    raise RuntimeError("snapshot handoff timed out")
                return validate_open(*args)

            with patch("apps.native.files_host.validate_open", side_effect=wait_for_snapshot):
                try:
                    self.assertTrue(self.host.openEntry(str(path)))
                    self.host._tab.snapshot = dict(self.host._tab.snapshot)
                    self.assertIn(str(path), [row["path"] for row in self.host.rows])
                finally:
                    gate.set()
                self.files_until(lambda: not self.host.busy)
            self.assertEqual(opened, [])

    def test_files_open_rejects_replacement_after_worker_validation(self):
        from unittest.mock import patch
        from apps.native.files_open import validate_open

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            document = root / "scene.txt"
            document.write_text("original")
            self.load("files", files_home=root)
            opened = []
            self.host._open_url = lambda url: opened.append(url.toLocalFile()) or True

            def until(predicate):
                for _ in range(250):
                    if predicate():
                        return
                    QTest.qWait(20)
                self.assertTrue(predicate(), self.warnings)

            until(lambda: not self.host.busy and self.host.currentPath == tmp)

            def validate_then_replace(path, expected):
                result = validate_open(path, expected)
                replacement = root / "replacement"
                replacement.write_text("different document")
                replacement.replace(document)
                return result

            with patch("apps.native.files_host.validate_open", side_effect=validate_then_replace):
                self.assertTrue(self.host.openEntry(str(document)))
                until(lambda: not self.host.busy)
            self.assertEqual(opened, [])
            self.assertIn("새로고침", self.host.openMessage)
            self.assertEqual(document.read_text(), "different document")
            self.host.refreshFiles()
            until(lambda: not self.host.busy)
            self.assertTrue(self.host.openEntry(str(document)))
            until(lambda: not self.host.busy)
            self.assertEqual(opened, [str(document)])
            self.assertFalse(self.warnings, self.warnings)

    def test_files_compat_dialog_is_explicit_and_read_only(self):
        from unittest.mock import patch
        # Keep real discovery deterministic and independent of host/WSL PATH mounts.
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"PATH": tmp}):
            path = Path(tmp)
            exe = path / "app.exe"
            exe.write_bytes(b"MZ")
            (path / "notes.txt").write_text("hello")
            self.load("files", files_home=path)
            self.window.resize(640, 820)
            def settled():
                loop = QEventLoop()
                for _ in range(SETTLE_POLLS):
                    if not self.host.busy:
                        break
                    # Process Qt events without blocking the Python worker.
                    QTimer.singleShot(20, loop.quit)
                    loop.exec()
                self.assertFalse(self.host.busy)
                QTest.qWait(40)
            settled()
            with patch("apps.compat.core.subprocess.run") as run:
                self.click("fileEntry0")
                self.assertFalse(self.item("filesOpen").property("enabled"))
                self.click("filesCompat")
                settled()
                self.assertEqual(self.host.compatInfo["auto_engine"], "wine")
                self.assertIsNone(self.host.compatInfo["recommendation"]["engine"])
                self.assertIn("추천 보류", self.item("filesCompatRecommendation").property("text"))
                self.assertIn("wine", {c["engine"] for c in self.host.compatInfo["candidates"]})
                self.assertFalse(self.host.setCopySelectionMode(True))
                self.assertFalse(self.host.newTab())
                self.assertFalse(self.host._can_auto_refresh())
                QTest.keyClick(self.window, Qt.Key.Key_Escape)
                QTest.qWait(100)
                self.assertEqual(self.host.compatInfo, {})
                listing = self.item("filesListing")
                listing.forceActiveFocus()
                QTest.keyClick(self.window, Qt.Key.Key_Down)
                QTest.qWait(100)
                self.assertEqual(self.window.property("selectedPath"), str(path / "notes.txt"))
                self.assertFalse(self.item("filesCompat").property("enabled"))
                self.host.filterFiles("notes", False)
                self.assertFalse(self.host.requestCompat(str(exe)))
                run.assert_not_called()
            self.assertFalse(self.warnings, self.warnings)

    def test_files_apk_readiness_is_separate_from_install_approval(self):
        import zipfile
        from unittest.mock import patch
        # Keep real discovery deterministic and independent of host/WSL PATH mounts.
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"PATH": tmp}):
            path = Path(tmp)
            apk = path / "app.apk"
            with zipfile.ZipFile(apk, "w") as archive:
                archive.writestr("AndroidManifest.xml", "fixture")
            self.load("files", files_home=path)
            self.window.resize(640, 820)
            def settled():
                for _ in range(SETTLE_POLLS):
                    if not self.host.busy:
                        break
                    QTest.qWait(20)
                self.assertFalse(self.host.busy)
                QTest.qWait(40)
            settled()
            with patch("apps.native.files_host.apk_readiness", return_value={
                    "engine": "apk", "status": "reported-running",
                    "apk": {"native_abis": [], "abi_hint": "no-native-abi-reported"}}) as read, patch(
                    "apps.native.files_host.start_approved") as spawn:
                self.assertFalse(self.host.diagnoseApk())
                self.assertTrue(self.host.requestCompat(str(apk)))
                settled()
                read.assert_not_called()
                self.assertTrue(self.host.diagnoseApk())
                settled()
                self.assertEqual(self.host.compatInfo["package_readiness"]["status"], "reported-running")
                self.assertFalse(self.host.compatInfo.get("plan"))
                self.assertFalse(self.host.confirmCompat())
                self.host.cancelCompat()
                self.assertEqual(self.host.compatInfo, {})
                read.assert_called_once()
                spawn.assert_not_called()
            self.assertFalse(self.warnings, self.warnings)

    def test_files_elf_libraries_are_explicit_and_not_an_approval(self):
        from unittest.mock import patch
        from apps.compat.tests.test_elf_libraries import fixture
        # Keep real discovery deterministic and independent of host/WSL PATH mounts.
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"PATH": tmp}):
            path = Path(tmp)
            app = path / "app.elf"
            app.write_bytes(fixture(kind=2))
            self.load("files", files_home=path)
            self.window.resize(640, 820)
            def settled():
                for _ in range(SETTLE_POLLS):
                    if not self.host.busy:
                        break
                    QTest.qWait(20)
                self.assertFalse(self.host.busy)
                QTest.qWait(40)
            settled()
            with patch("apps.native.files_host.elf_library_readiness", return_value={
                    "status": "review-needed", "target": str(app), "sysroot": None,
                    "loader": {"status": "no-pt-interp"}, "objects": [], "dependencies": [],
                    "counts": {}}) as read, patch("apps.native.files_host.start_approved") as spawn:
                self.assertFalse(self.host.diagnoseElfLibraries(""))
                self.click("fileEntry0")
                self.click("filesCompat")
                settled()
                read.assert_not_called()
                self.click("filesElfLibraries")
                settled()
                self.assertEqual(self.host.compatInfo["elf_libraries"]["status"], "review-needed")
                self.assertFalse(self.host.compatInfo.get("plan"))
                self.assertFalse(self.host.confirmCompat())
                self.assertTrue(self.item("compatElfLibrariesStatus").property("visible"))
                QTest.keyClick(self.window, Qt.Key.Key_Escape)
                QTest.qWait(100)
                self.assertEqual(self.host.compatInfo, {})
                read.assert_called_once()
                spawn.assert_not_called()
            self.assertFalse(self.warnings, self.warnings)

    def test_files_compat_launch_requires_prepared_single_use_approval(self):
        from unittest.mock import patch
        from apps.native.files_compat import inspect_compat, prepare_compat
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            app = path / "app.jar"
            app.write_bytes(b"fixture")
            binary = path / "engine"
            binary.write_bytes(b"fixture")
            binary.chmod(0o700)
            lookup = lambda _: str(binary)
            self.load("files", files_home=path)

            def settled():
                loop = QEventLoop()
                for _ in range(SETTLE_POLLS):
                    if not self.host.busy:
                        break
                    # Process Qt events without blocking the Python worker.
                    QTimer.singleShot(20, loop.quit)
                    loop.exec()
                self.assertFalse(self.host.busy)
                QTest.qWait(40)

            settled()
            with patch("apps.native.files_host.inspect_compat",
                       side_effect=lambda p, e: inspect_compat(p, e, lookup)), patch(
                       "apps.native.files_host.prepare_compat",
                       side_effect=lambda p, e, n, x: prepare_compat(p, e, n, x, lookup)), patch(
                       "apps.native.files_host.start_approved") as spawn:
                spawn.return_value.poll.return_value = None
                self.assertFalse(self.host.confirmCompat())
                self.click("fileEntry0")
                self.click("filesCompat")
                settled()
                self.assertFalse(self.host.confirmCompat())
                self.assertTrue(self.host.planCompat("java", ""))
                settled()
                self.assertEqual(self.host.compatInfo["plan"]["operation"], "launch")
                spawn.assert_not_called()
                self.assertTrue(self.host.confirmCompat())
                self.assertFalse(self.host.confirmCompat())
                spawn.assert_called_once()
                self.host.cancelCompat()
            self.assertFalse(self.warnings, self.warnings)

    def test_files_navigation_does_not_wait_for_cancelled_preview(self):
        from threading import Event
        from unittest.mock import patch

        started, release = Event(), Event()

        def slow_preview(path, expected, *, cancelled=None):
            started.set()
            if not release.wait(15):
                raise RuntimeError("test preview was not released")
            return {"kind": "text", "text": "stale preview"}

        def wait_until(condition):
            for _ in range(SETTLE_POLLS):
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

    def test_files_batch_trash_filters_selection_and_confirms_standard_store(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            home.mkdir()
            data = home / ".data"
            private = root / "private"
            first, second, linked = (home / name for name in ("a.txt", "b.txt", "c.txt"))
            for path in (first, second, linked):
                path.write_text(path.stem)
            alias = home / "d.txt"
            alias.hardlink_to(linked)
            self.load("files", files_home=home, trash_root=private, standard_trash_data_home=data)
            self.window.resize(360, 760)
            self.files_until(lambda: not self.host.busy)
            self.click("filesPlaces")
            self.click("filesShowTrash")
            self.files_until(lambda: not self.host.busy)
            self.click("filesStandardTrashStore")
            self.files_until(lambda: not self.host.busy)
            QTest.keyClick(self.window, Qt.Key.Key_Escape)
            self.click("filesPlaces")

            self.click("filesSelectCopy")
            self.shortcut(Qt.Key.Key_A)
            self.assertEqual(len(self.host.copySelectionPaths), 4)
            self.assertFalse(self.item("filesSelectionTrash").isEnabled())
            self.assertFalse(self.host.prepareTrashBatch())
            self.click("filesSelectionAllTrash")
            self.assertEqual(self.host.copySelectionPaths, [str(first), str(second)])
            QTest.keyClick(self.window, Qt.Key.Key_Delete)
            message = self.item("mallowDialogMessage").property("text")
            for detail in ("파일 2개", "표준 홈 휴지통", str(home)):
                self.assertIn(detail, message)
            QTest.keyClick(self.window, Qt.Key.Key_Escape)
            self.assertTrue(first.is_file() and second.is_file())
            self.assertFalse((data / "Trash").exists())
            self.assertTrue(self.host.copySelectionMode)

            self.click("filesSelectionTrash")
            self.click("confirmButton")
            # Two durable moves include filesystem syncs, which can exceed
            # the ordinary UI wait under WSL storage load.
            self.files_until(lambda: not self.host.busy and not self.host.trashSelectionReady, timeout_ms=15000)
            self.assertFalse(self.host.copySelectionMode)
            self.assertIn("이동 2개 · 미시도 0개", self.host.trashMessage)
            self.assertFalse(first.exists() or second.exists())
            self.assertEqual((linked.read_text(), alias.read_text()), ("c", "c"))
            self.assertFalse(private.exists())
            self.assertEqual(len(list((data / "Trash" / "info").glob("*.trashinfo"))), 2)
            self.assertFalse(self.warnings, self.warnings)

    def test_files_batch_trash_cancel_preserves_committed_item_and_refreshes(self):
        from threading import Event
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            home.mkdir()
            first, second = home / "a.txt", home / "b.txt"
            first.write_text("a")
            second.write_text("b")
            self.load("files", files_home=home, trash_root=root / "private")
            self.window.resize(360, 760)
            self.files_until(lambda: not self.host.busy)
            self.assertTrue(self.host.newTab())
            self.click("filesSelectCopy")
            self.click("filesSelectionAllTrash")
            self.click("filesSelectionTrash")
            committed, release = Event(), Event()
            store = self.host._private_trash
            real_put = store.put

            def hold_after_commit(*args):
                result = real_put(*args)
                committed.set()
                if not release.wait(15):
                    raise RuntimeError("fixture did not release move")
                return result

            with patch.object(store, "put", side_effect=hold_after_commit) as put:
                try:
                    self.click("confirmButton")
                    self.files_until(committed.is_set)
                    self.assertTrue(self.host.trashBatchRunning)
                    cancel = self.item("filesActionTools")
                    self.assertIn("중단", cancel.property("text"))
                    self.click("filesActionTools")
                    self.assertTrue(self.host.trashBatchCancelPending)
                    self.assertFalse(cancel.isEnabled())
                finally:
                    release.set()
                self.files_until(lambda: not self.host.busy)
                put.assert_called_once()
            self.assertIn("이동 1개 · 미시도 1개", self.host.trashMessage)
            self.assertEqual([row["path"] for row in self.host.rows], [str(second)])
            self.assertFalse(first.exists())
            self.assertEqual(second.read_text(), "b")
            self.assertIsNone(self.host._tabs.tabs[0].snapshot["directoryIdentity"])
            rows, _ = store.list()
            self.assertEqual([row["path"] for row in rows], [str(first)])
            store.restore(rows[0])
            self.assertEqual(first.read_text(), "a")
            self.assertFalse(self.warnings, self.warnings)

    def test_files_batch_trash_approval_retires_on_selection_snapshot_and_store_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            home.mkdir()
            first, second = home / "a.txt", home / "b.txt"
            first.write_text("a")
            second.write_text("b")
            trash = root / "private"
            self.load("files", files_home=home, trash_root=trash, standard_trash_data_home=home / ".data")
            self.files_until(lambda: not self.host.busy)
            self.assertTrue(self.host.selectAllCopyFiles())
            token = self.host.prepareTrashBatch()
            self.assertTrue(token)
            self.assertTrue(self.host.toggleCopySelection(str(first)))
            self.assertTrue(self.host.toggleCopySelection(str(first)))
            self.assertFalse(self.host.confirmTrashBatch(token))

            token = self.host.prepareTrashBatch()
            self.assertTrue(token)
            self.assertTrue(self.host.filterFiles("a", False))
            self.assertTrue(self.host.selectAllCopyFiles())
            self.assertFalse(self.host.confirmTrashBatch(token))
            token = self.host.prepareTrashBatch()
            self.assertTrue(token)
            self.assertTrue(self.host.setCopySelectionMode(False))
            self.assertTrue(self.host.selectTrashStore("standard"))
            self.assertTrue(self.host.selectAllCopyFiles())
            self.assertFalse(self.host.confirmTrashBatch(token))
            self.assertFalse(trash.exists())
            self.assertEqual(first.read_text(), "a")
            self.assertEqual(second.read_text(), "b")
            self.assertFalse(self.warnings, self.warnings)

    def test_files_trash_hides_actions_for_hardlinked_file(self):
        from PySide6.QtCore import QObject

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "files"
            home.mkdir()
            file = home / "a-shared.txt"
            file.write_text("shared")
            alias = home / "b-alias.txt"
            os.link(file, alias)
            trash = root / "trash"
            self.load("files", files_home=home, trash_root=trash)
            self.window.resize(720, 820)
            self.files_until(lambda: not self.host.busy)
            self.click("fileEntry0")
            self.assertEqual(self.window.property("selectedPath"), str(file))
            self.assertFalse(self.host.trashEntry(self.host.mutationToken, str(file)))
            QTest.keyClick(self.window, Qt.Key.Key_Delete)
            dialog = self.window.findChild(QObject, "filesTrashConfirm")
            self.assertIsNotNone(dialog)
            self.assertFalse(dialog.property("visible"))
            self.click("filesActionTools")
            self.assertFalse(self.item("filesTrashEntry").isVisible())
            self.assertEqual((file.read_text(), alias.read_text()), ("shared", "shared"))
            self.assertFalse(trash.exists())
            self.assertFalse(self.warnings, self.warnings)

    def open_files_trash(self, *, store="private", scale=1.0, wide=False):
        from PySide6.QtCore import QObject

        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        home = root / "home"
        home.mkdir()
        source = home / "원고 한 장.txt"
        source.write_bytes(b"draft")
        self.load("files", files_home=home, trash_root=root / "private", standard_trash_data_home=home / ".data",
                  appearance_settings={"textScale": scale, "highContrast": scale > 1})
        self.files_until(lambda: not self.host.busy and len(self.host.rows) == 1)
        self.assertTrue(self.host.selectTrashStore(store))
        path = str(source)
        self.assertTrue(self.host.confirmTrashEntry(self.host.prepareTrashEntry(path), path))
        self.files_until(lambda: not self.host.busy and not source.exists())
        if wide:
            self.window.resize(1120, 900)
            self.files_until(lambda: self.item("filesShowTrash").isVisible())
        else:
            self.click("filesPlaces")
        self.assert_files_exposed(self.item("filesShowTrash"))
        self.click("filesShowTrash")
        self.files_until(lambda: not self.host.busy and len(self.host.trashRows) == 1)
        dialog = self.window.findChild(QObject, "filesTrashDialog")
        self.assertIsNotNone(dialog)
        self.assertTrue(dialog.property("visible"))
        self.assertEqual(self.host.trashRows[0]["path"], path)
        return source, dialog

    def test_files_trash_refresh_retires_selection_and_approval_even_for_same_id(self):
        from unittest.mock import patch
        from PySide6.QtCore import QEvent
        from PySide6.QtGui import QKeyEvent

        source, dialog = self.open_files_trash()
        key = self.host.trashRows[0]["id"]
        restore = self.item("filesRestoreTrash")
        store = self.host._trash
        for trigger in ("F5", "click", "Escape"):
            with self.subTest(trigger=trigger), patch.object(store, "list", wraps=store.list) as read:
                self.click("filesTrashRow0")
                self.assertTrue(restore.isEnabled())
                token = self.host.prepareTrashRestore(key)
                self.assertTrue(token)
                if trigger == "F5":
                    self.shortcut(Qt.Key.Key_F5)
                    self.app.sendEvent(self.window, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_F5,
                                                              Qt.KeyboardModifier.NoModifier, "", True))
                    self.assertTrue(restore.isEnabled())
                    read.assert_not_called()
                    QTest.keyClick(self.window, Qt.Key.Key_F5)
                elif trigger == "click":
                    self.assert_files_exposed(self.item("filesTrashRefresh"))
                    self.click("filesTrashRefresh")
                else:
                    QTest.keyClick(self.window, Qt.Key.Key_Escape)
                    self.files_until(lambda: not dialog.property("visible"))
                    self.assertTrue(self.item("filesShowTrash").hasActiveFocus())
                    read.assert_not_called()
                if trigger != "Escape":
                    self.files_until(lambda: not self.host.busy and read.called)
                    read.assert_called_once_with()
                    self.assertEqual(self.host.trashRows[0]["id"], key)
                    self.assertEqual(dialog.property("selectedId"), "")
                    self.assertFalse(restore.isEnabled())
                    self.assertTrue(self.item("cancelButton").hasActiveFocus())
                self.assertFalse(self.host.confirmTrashRestore(token, key))
                self.assertFalse(source.exists())
        self.assertFalse(self.warnings, self.warnings)

    def test_files_trash_short_window_keyboard_and_pointer_restore(self):
        from PySide6.QtTest import QSignalSpy

        source, dialog = self.open_files_trash(store="standard", scale=1.3, wide=True)
        for width in (320, 720):
            frame = QSignalSpy(self.window.frameSwapped)
            self.window.resize(width, 360)
            self.files_until(lambda: frame.count() > 0)
            self.assertEqual((self.window.width(), self.window.height()), (width, 360))
            self.assert_files_exposed(self.item("filesTrashRow0"))
            self.click("filesTrashRow0")
            self.assertEqual(dialog.property("selectedId"), self.host.trashRows[0]["id"])
            if width == 320:
                source.write_bytes(b"collision")
                self.click("filesRestoreTrash")
                self.files_until(lambda: not self.host.busy and "같은 이름" in self.host.trashMessage)
                self.assertEqual(source.read_bytes(), b"collision")
                self.assertEqual(self.item("filesTrashStatus").property("text"), self.host.trashMessage)
                self.assert_files_exposed(self.item("filesTrashStatusView"), control=False)
                self.assert_files_exposed(self.item("filesTrashRow0"))
                source.rename(source.with_suffix(".other"))
            for name in ("filesPrivateTrashStore", "filesStandardTrashStore", "filesRestoreTrash",
                         "filesTrashRefresh", "cancelButton"):
                button = self.item(name)
                self.assert_files_exposed(button)
                self.assertFalse(button.property("contentItem").property("truncated"), name)
            self.click("filesTrashRefresh")
            self.files_until(lambda: not self.host.busy and len(self.host.trashRows) == 1)
            self.assertEqual(self.host.trashStore, "standard")
            self.assertFalse(self.item("filesRestoreTrash").isEnabled())
            self.assertTrue(self.item("cancelButton").hasActiveFocus())

        def tab_to(name):
            for _ in range(10):
                QTest.keyClick(self.window, Qt.Key.Key_Tab)
                if self.item(name).hasActiveFocus():
                    self.assert_files_exposed(self.item(name))
                    return
            self.fail("Tab did not reach " + name)

        tab_to("filesTrashRow0")
        QTest.keyClick(self.window, Qt.Key.Key_Return)
        tab_to("filesRestoreTrash")
        QTest.keyClick(self.window, Qt.Key.Key_Return)
        self.files_until(lambda: not self.host.busy and not self.host.trashRows)
        self.assertEqual(source.read_bytes(), b"draft")
        self.assertEqual(source.with_suffix(".other").read_bytes(), b"collision")
        # The opener belongs to the wide sidebar, now hidden after resizing.
        self.assertFalse(self.item("filesShowTrash").isVisible())
        QTest.keyClick(self.window, Qt.Key.Key_Escape)
        self.files_until(lambda: self.item("filesListing").hasActiveFocus())
        self.assertFalse(self.warnings, self.warnings)

    def test_files_trash_uncertain_restore_drops_row_before_manual_reread(self):
        import errno
        from unittest.mock import patch

        source, dialog = self.open_files_trash()
        restore = self.host._trash.restore

        def interrupted(row):
            restore(row)
            raise OSError(errno.EIO, "after move")

        self.click("filesTrashRow0")
        self.assertTrue(self.item("filesRestoreTrash").isEnabled())
        with patch.object(self.host._trash, "restore", side_effect=interrupted) as attempt:
            self.click("filesRestoreTrash")
            self.files_until(lambda: not self.host.busy)
            self.assertIn("원래 위치와 휴지통", self.host.trashMessage)
            self.assertEqual(source.read_bytes(), b"draft")
            self.assertFalse(self.host.trashRows)
            self.assertEqual(dialog.property("selectedId"), "")
            self.assertFalse(self.item("filesRestoreTrash").isEnabled())
            self.click("filesTrashRefresh")
            self.files_until(lambda: not self.host.busy and "비어" in self.host.trashMessage)
            attempt.assert_called_once()
        self.assertFalse(self.warnings, self.warnings)

    def test_files_trash_confirm_cancel_conflict_and_exact_restore(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "files"
            home.mkdir()
            trash = root / "private" / "trash"
            source = home / "  한글 <%>.txt "
            source.write_bytes(b"fixture")
            original = source.stat()
            self.load("files", files_home=home, trash_root=trash)
            self.window.resize(640, 790)
            self.files_until(lambda: not self.host.busy)
            self.click("fileEntry0")
            QTest.keyClick(self.window, Qt.Key.Key_Delete)
            confirm = self.item("confirmButton")
            self.assertTrue(confirm.isVisible())
            QTest.keyClick(self.window, Qt.Key.Key_Escape)
            self.files_until(lambda: not confirm.isVisible())
            self.assertEqual(source.read_bytes(), b"fixture")
            self.assertFalse(trash.exists())

            self.click("fileEntry0")
            QTest.keyClick(self.window, Qt.Key.Key_Delete)
            self.click("confirmButton")
            self.files_until(lambda: not self.host.busy and self.item("filesListing").property("count") == 0)
            self.assertFalse(source.exists())

            self.window.resize(360, 760)
            QTest.qWait(80)
            self.click("filesPlaces")
            self.click("filesShowTrash")
            self.files_until(lambda: not self.host.busy and len(self.host.trashRows) == 1)
            self.click("filesTrashRow0")
            source.write_bytes(b"collision")
            self.click("filesRestoreTrash")
            self.files_until(lambda: not self.host.busy)
            self.assertEqual(source.read_bytes(), b"collision")
            self.assertIn("같은 이름", self.host.trashMessage)
            self.assertEqual(len(self.host.trashRows), 1)

            source.unlink()
            self.click("filesRestoreTrash")
            self.files_until(lambda: not self.host.busy and self.host.trashRows == [])
            self.assertEqual(source.read_bytes(), b"fixture")
            self.assertEqual(source.stat().st_ino, original.st_ino)
            self.assertEqual(source.stat().st_mtime_ns, original.st_mtime_ns)
            QTest.keyClick(self.window, Qt.Key.Key_Escape)
            self.click("filesPlaces")
            self.assertEqual(self.item("filesListing").property("count"), 1)
            self.assertFalse(self.warnings, self.warnings)

    def test_files_trash_uses_snapshot_approval_and_invalidates_other_tabs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "files"
            home.mkdir()
            source = home / "asset.txt"
            source.write_bytes(b"before")
            self.load("files", files_home=home, trash_root=root / "trash")
            self.files_until(lambda: not self.host.busy)
            self.assertTrue(self.host.newTab())
            stale = self.host.mutationToken
            self.assertTrue(self.host.filterFiles("asset", False))
            self.assertFalse(self.host.trashEntry(stale, str(source)))
            self.assertEqual(source.read_bytes(), b"before")
            self.assertTrue(self.host.trashEntry(self.host.mutationToken, str(source)))
            self.files_until(lambda: not self.host.busy and not self.host.rows)
            self.assertFalse(source.exists())
            self.assertIsNone(self.host._tabs.tabs[0].snapshot["directoryIdentity"])
            self.assertFalse(self.warnings, self.warnings)

    def test_files_standard_trash_store_switch_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            home.mkdir()
            data = home / ".data"
            private = root / "private"
            source = home / "한글 <%>.txt"
            source.write_bytes(b"standard")
            original_inode = source.stat().st_ino
            self.load("files", files_home=home, trash_root=private, standard_trash_data_home=data)
            self.window.resize(360, 760)
            self.files_until(lambda: not self.host.busy)
            self.assertEqual(self.host.trashStore, "private")
            self.click("filesPlaces")
            self.click("filesShowTrash")
            self.files_until(lambda: not self.host.busy)
            self.click("filesStandardTrashStore")
            self.files_until(lambda: not self.host.busy)
            self.assertEqual(self.host.trashStore, "standard")
            self.assertFalse((data / "Trash").exists())
            QTest.keyClick(self.window, Qt.Key.Key_Escape)
            self.click("filesPlaces")

            self.click("fileEntry0")
            QTest.keyClick(self.window, Qt.Key.Key_Delete)
            message = self.item("mallowDialogMessage").property("text")
            self.assertIn("표준 홈 휴지통", message)
            self.assertIn(str(source), message)
            self.assertEqual(source.read_bytes(), b"standard")
            self.assertFalse((data / "Trash").exists())
            self.click("confirmButton")
            self.files_until(lambda: not self.host.busy and not source.exists())
            info, = (data / "Trash" / "info").glob("*.trashinfo")
            self.assertTrue(info.read_text().startswith("[Trash Info]\nPath="))
            self.assertFalse(private.exists())

            self.click("filesPlaces")
            self.click("filesShowTrash")
            self.files_until(lambda: not self.host.busy and len(self.host.trashRows) == 1)
            self.click("filesTrashRow0")
            source.write_bytes(b"collision")
            self.click("filesRestoreTrash")
            self.files_until(lambda: not self.host.busy)
            self.assertEqual(source.read_bytes(), b"collision")
            self.assertIn("같은 이름", self.host.trashMessage)
            self.assertTrue(info.exists())
            source.unlink()
            self.click("filesRestoreTrash")
            self.files_until(lambda: not self.host.busy and not self.host.trashRows)
            self.assertEqual(source.read_bytes(), b"standard")
            self.assertEqual(source.stat().st_ino, original_inode)
            self.assertFalse(info.exists())

            self.click("filesPrivateTrashStore")
            self.files_until(lambda: not self.host.busy)
            QTest.keyClick(self.window, Qt.Key.Key_Escape)
            self.click("filesPlaces")
            self.click("fileEntry0")
            QTest.keyClick(self.window, Qt.Key.Key_Delete)
            self.assertIn("전용", self.item("mallowDialogMessage").property("text"))
            self.click("confirmButton")
            self.files_until(lambda: not self.host.busy and not source.exists())
            self.assertTrue(private.is_dir())

            self.click("filesPlaces")
            self.click("filesShowTrash")
            self.files_until(lambda: not self.host.busy and len(self.host.trashRows) == 1)
            self.click("filesTrashRow0")
            self.click("filesStandardTrashStore")
            self.files_until(lambda: not self.host.busy)
            self.assertFalse(self.host.trashRows)
            self.assertFalse(self.item("filesRestoreTrash").isEnabled())
            self.click("filesPrivateTrashStore")
            self.files_until(lambda: not self.host.busy and len(self.host.trashRows) == 1)
            self.click("filesTrashRow0")
            self.click("filesRestoreTrash")
            self.files_until(lambda: not self.host.busy and source.exists())
            self.assertEqual(source.read_bytes(), b"standard")
            self.assertFalse(self.warnings, self.warnings)

    def test_files_trash_approvals_are_single_use_and_bound_to_store_tab_and_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            home.mkdir()
            source = home / "source.txt"
            other = home / "other.txt"
            source.write_text("source")
            other.write_text("other")
            self.load("files", files_home=home, trash_root=root / "private",
                      standard_trash_data_home=home / ".data")
            self.files_until(lambda: not self.host.busy)
            path = str(source)
            self.assertTrue(self.host.selectTrashStore("standard"))
            token = self.host.prepareTrashEntry(path)
            self.assertTrue(token)
            self.assertFalse(self.host.confirmTrashEntry(token, str(other)))
            self.assertFalse(self.host.confirmTrashEntry(token, path))

            token = self.host.prepareTrashEntry(path)
            self.assertTrue(self.host.selectTrashStore("private"))
            self.assertTrue(self.host.selectTrashStore("standard"))
            self.assertFalse(self.host.confirmTrashEntry(token, path))
            self.assertTrue(self.host.newTab())
            token = self.host.prepareTrashEntry(path)
            self.assertTrue(token)
            self.assertTrue(self.host.selectTab(0))
            self.files_until(lambda: not self.host.busy)
            self.assertFalse(self.host.confirmTrashEntry(token, path))
            token = self.host.prepareTrashEntry(path)
            self.assertTrue(token)
            self.assertTrue(self.host.filterFiles("other", False))
            self.assertFalse(self.host.confirmTrashEntry(token, path))
            self.assertFalse(self.host.prepareTrashEntry(path))
            self.assertEqual(source.read_text(), "source")

            self.assertTrue(self.host.filterFiles("", False))
            token = self.host.prepareTrashEntry(path)
            self.assertTrue(self.host.confirmTrashEntry(token, path))
            self.assertFalse(self.host.confirmTrashEntry(token, path))
            self.files_until(lambda: not self.host.busy and not source.exists())
            self.assertTrue(self.host.listTrash())
            self.files_until(lambda: not self.host.busy and len(self.host.trashRows) == 1)
            key = self.host.trashRows[0]["id"]
            token = self.host.prepareTrashRestore(key)
            self.assertTrue(token)
            self.assertTrue(self.host.listTrash())
            self.files_until(lambda: not self.host.busy and len(self.host.trashRows) == 1)
            self.assertFalse(self.host.confirmTrashRestore(token, key))
            token = self.host.prepareTrashRestore(key)
            self.assertTrue(token)
            self.assertTrue(self.host.selectTrashStore("private"))
            self.assertTrue(self.host.selectTrashStore("standard"))
            self.assertFalse(self.host.confirmTrashRestore(token, key))
            self.assertTrue(self.host.listTrash())
            self.files_until(lambda: not self.host.busy and len(self.host.trashRows) == 1)
            token = self.host.prepareTrashRestore(key)
            self.assertTrue(token)
            self.assertTrue(self.host.selectTab(1))
            self.files_until(lambda: not self.host.busy)
            self.assertFalse(self.host.confirmTrashRestore(token, key))
            token = self.host.prepareTrashRestore(key)
            self.assertTrue(token)
            self.assertTrue(self.host.filterFiles("other", False))
            self.assertFalse(self.host.confirmTrashRestore(token, key))
            self.assertFalse(source.exists())
            self.assertEqual(other.read_text(), "other")

    def test_files_trash_private_available_with_outside_home_xdg(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            home.mkdir()
            source = home / "source.txt"
            source.write_text("private")
            trash = root / "private"
            self.load("files", files_home=home, trash_root=trash,
                      standard_trash_data_home=root / "outside")
            self.files_until(lambda: not self.host.busy)
            self.assertFalse(self.host.standardTrashAvailable)
            self.assertFalse(self.host.selectTrashStore("standard"))
            self.assertEqual(self.host.trashStore, "private")
            token = self.host.prepareTrashEntry(str(source))
            self.assertTrue(self.host.confirmTrashEntry(token, str(source)))
            self.files_until(lambda: not self.host.busy and trash.is_dir())
            self.assertFalse((root / "outside").exists())

    def test_files_create_rename_collision_and_cancel(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            (path / "a.txt").write_text("original")
            (path / "b.txt").write_text("destination")
            self.load("files", files_home=path)
            self.window.resize(320, 700)

            def settled():
                for _ in range(SETTLE_POLLS):
                    if not self.host.busy:
                        break
                    QTest.qWait(20)
                self.assertFalse(self.host.busy)
                QTest.qWait(50)

            def enter_name(name):
                field = self.item("filesNameField")
                field.forceActiveFocus()
                self.shortcut(Qt.Key.Key_A)
                self.app.clipboard().setText(name)
                self.shortcut(Qt.Key.Key_V)
                self.assertEqual(field.property("text"), name)

            settled()
            self.click("filesActionTools")
            self.click("filesNewFolder")
            enter_name("새 폴더")
            self.click("confirmButton")
            settled()
            self.assertTrue((path / "새 폴더").is_dir())
            self.assertIn("만들었습니다", self.host.mutationMessage)
            self.click("fileEntry1")
            QTest.keyClick(self.window, Qt.Key.Key_F2)
            QTest.qWait(50)
            enter_name("b.txt")
            self.click("confirmButton")
            settled()
            self.assertIn("덮어쓰지", self.host.mutationMessage)
            self.assertEqual((path / "a.txt").read_text(), "original")
            self.assertEqual((path / "b.txt").read_text(), "destination")
            self.click("fileEntry1")
            self.click("filesActionTools")
            self.click("filesRename")
            QTest.qWait(350)
            field = self.item("filesNameField")
            self.assertEqual(field.property("selectedText"), "a")
            enter_name("한" * 86)
            self.assertFalse(self.item("confirmButton").isEnabled())
            self.assertIn("258 / 255", self.item("filesNameFeedback").property("text"))
            enter_name("a/b")
            self.assertFalse(self.item("confirmButton").isEnabled())
            enter_name("a.txt")
            self.assertFalse(self.item("confirmButton").isEnabled())
            enter_name("a.blend")
            self.assertTrue(self.item("filesSuffixWarning").isVisible())
            self.assertTrue(self.item("confirmButton").isEnabled())
            enter_name("renamed.txt")
            self.assertFalse(self.item("filesSuffixWarning").isVisible())
            self.click("confirmButton")
            settled()
            self.assertEqual((path / "renamed.txt").read_text(), "original")
            self.assertFalse((path / "a.txt").exists())
            self.click("filesActionTools")
            self.click("filesNewFolder")
            enter_name("cancelled")
            QTest.keyClick(self.window, Qt.Key.Key_Escape)
            QTest.qWait(50)
            self.assertFalse((path / "cancelled").exists())
            token = self.host.mutationToken
            self.host.filterFiles("renamed", False)
            self.assertFalse(self.host.mutateEntry(token, "", "stale"))
            self.assertFalse((path / "stale").exists())
            self.assertFalse(self.warnings, self.warnings)

    def test_files_postcommit_warning_refreshes_and_retires_approval(self):
        from unittest.mock import patch
        from apps.native.files_mutations import MutationCheckRequired

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            self.load("files", files_home=path)

            def settled():
                for _ in range(SETTLE_POLLS):
                    if not self.host.busy:
                        break
                    QTest.qWait(20)
                self.assertFalse(self.host.busy)
                QTest.qWait(50)

            def created_but_unconfirmed(directory, expected, name):
                (Path(directory) / name).mkdir()
                raise MutationCheckRequired("sync failure")

            settled()
            token = self.host.mutationToken
            self.assertTrue(token)
            with patch("apps.native.files_host.create_folder", side_effect=created_but_unconfirmed):
                self.assertTrue(self.host.mutateEntry(token, "", "new"))
                settled()
            self.assertTrue((path / "new").is_dir())
            self.assertIn("작업은 실행됐지만", self.host.mutationMessage)
            self.assertNotEqual(self.host.mutationToken, token)
            self.assertFalse(self.host.mutateEntry(token, "", "stale"))
            self.assertFalse((path / "stale").exists())
            self.assertFalse(self.warnings, self.warnings)

    def test_files_copy_paste_collision_and_cancel(self):
        from unittest.mock import patch
        from apps.native.files_copy import CopyCancelled
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            dest = path / "Folder"
            dest.mkdir()
            source = path / "한글%2.blend"
            source.write_bytes(b"original")
            self.load("files", files_home=path)

            def settled():
                for _ in range(SETTLE_POLLS):
                    if not self.host.busy:
                        break
                    QTest.qWait(20)
                self.assertFalse(self.host.busy)
                QTest.qWait(50)

            settled()
            self.click("fileEntry1")
            self.shortcut(Qt.Key.Key_C)
            self.assertEqual(self.host.copiedName, source.name)
            self.click("fileEntry0")
            settled()
            self.assertEqual(self.host.currentPath, str(dest))
            self.click("filesActionTools")
            target = dest / source.name
            self.click("filesPasteFile")
            settled()
            self.assertFalse(target.exists(), "paste must wait for approval")
            details = self.item("mallowDialogMessage")
            self.assertTrue(details.property("visible"))
            self.assertIn(str(source), details.property("text"))
            self.assertIn(str(dest), details.property("text"))
            self.assertFalse(target.exists())
            QTest.keyClick(self.window, Qt.Key.Key_Escape)
            QTest.qWait(100)
            self.assertFalse(target.exists())
            self.assertEqual(self.host.copiedName, source.name)
            self.assertTrue(self.item("filesListing").hasActiveFocus())
            self.shortcut(Qt.Key.Key_V)
            self.assertTrue(self.item("mallowDialogMessage").property("visible"))
            self.assertFalse(target.exists())
            self.click("confirmButton")
            settled()
            self.assertEqual(target.read_bytes(), b"original")
            self.assertEqual(source.read_bytes(), b"original")
            self.click("filesActionTools")
            self.click("filesPasteFile")
            self.click("confirmButton")
            settled()
            self.assertIn("덮어쓰지", self.host.copyMessage)
            self.assertEqual(target.read_bytes(), b"original")
            target.unlink()
            self.click("filesRefresh")
            settled()
            def wait_for_cancel(source, expected, destination, destination_id, cancel, progress=None, source_directory=None):
                progress(4)
                if not cancel.wait(3):
                    raise AssertionError("cancel not requested")
                raise CopyCancelled()
            with patch('apps.native.files_host.copy_file', side_effect=wait_for_cancel):
                self.click("filesActionTools")
                self.click("filesPasteFile")
                self.click("confirmButton")
                self.assertTrue(self.host.copying)
                for _ in range(40):
                    if self.host.copyPercent == 50:
                        break
                    QTest.qWait(20)
                progress = self.item("filesCopyProgress")
                self.assertTrue(progress.property("visible"))
                self.assertEqual(progress.property("value"), 50)
                self.click("filesActionTools")
                settled()
            self.assertIn("취소", self.host.copyMessage)
            self.assertFalse(target.exists())
            self.assertEqual(source.read_bytes(), b"original")
            self.click("filesActionTools")
            self.click("filesClearCopy")
            self.assertEqual(self.host.copiedName, "")
            self.assertFalse(self.item("filesPasteFile").property("enabled"))
            self.assertFalse(self.warnings, self.warnings)

    def assert_files_exposed(self, item, *, control=True):
        from PySide6.QtCore import QRectF
        # TextInput's boundingRect includes horizontally scrolled text. Only
        # the field itself must fit, including inside *every* clipping parent.
        self.assertTrue(item.isVisible(), item.objectName())
        if control:
            self.assertTrue(item.isEnabled(), item.objectName())
            self.assertGreaterEqual(min(item.width(), item.height()), 48, item.objectName())
        box = item.mapRectToScene(QRectF(0, 0, item.width(), item.height()))
        self.assertTrue(self.window.contentItem().boundingRect().contains(box), (item.objectName(), box))
        parent = item.parentItem()
        while parent is not None:
            if parent.clip():
                clip = parent.mapRectToScene(parent.clipRect())
                self.assertTrue(clip.contains(box), (item.objectName(), box, clip))
            parent = parent.parentItem()

    def test_files_open_with_mouse_in_regular_footer(self):
        self.check_files_open_with((840, 760))

    def test_files_open_with_mouse_in_compact_footer(self):
        self.check_files_open_with((320, 480))

    def test_files_open_with_focused_choice_survives_short_resize(self):
        self.check_files_open_with((840, 760), resize_choice=(720, 360))

    def test_files_open_with_focused_choice_survives_narrow_resize(self):
        self.check_files_open_with((320, 720), resize_choice=(320, 360))

    def check_files_open_with(self, size, *, resize_choice=None):
        import base64
        from unittest.mock import Mock, patch
        from PySide6.QtCore import QObject
        from PySide6.QtTest import QSignalSpy
        from apps.native.files_open_with import OpenWithCall

        # Keep the real host, snapshot validation and dialog. Replace only the
        # helper boundary so no installed application or user default is used.
        apps = [{"name": "같은 이름", "id": f"org.example.{name}.desktop", "token": token * 16}
                for name, token in (("First", "a"), ("Other", "b"))]
        requests = []

        def answer(call, helper, *args):
            requests.append(args)
            reply = {"apps": apps} if args[0] == "open-with-list" else {"code": "requested"}
            QTimer.singleShot(0, lambda: call.replied.emit(call, reply, ""))

        def rendered():
            # Selection and application data can change before their controls
            # have moved out of the previous layout's hit targets.
            frame = QSignalSpy(self.window.frameSwapped)
            self.window.update()
            self.files_until(lambda: frame.count() > 0)

        def resize(width, height):
            self.window.resize(width, height)
            rendered()
            self.assertEqual((self.window.width(), self.window.height()), (width, height))

        def click_exposed(name):
            item = self.item(name)
            self.assert_files_exposed(item)
            clicks = QSignalSpy(item.clicked)
            self.click(name)
            self.assertEqual(clicks.count(), 1, name)

        with tempfile.TemporaryDirectory() as tmp, \
                patch("apps.native.files_host.daemon_path", return_value="fixture"), \
                patch.object(OpenWithCall, "run", answer):
            folder = Path(tmp)
            source = folder / "한 장.gif"
            gif = base64.b64decode("R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAkQBADs=")
            source.write_bytes(gif)
            (folder / "두 장.gif").write_bytes(gif)
            self.load("files", files_home=folder, appearance_settings={"textScale": 1.3})
            self.host._open_url = Mock(return_value=True)
            self.files_until(lambda: not self.host.busy and len(self.host.rows) == 2)
            dialog = self.window.findChild(QObject, "filesOpenWithDialog")
            self.assertIsNotNone(dialog)
            index = self.host.visibleRowIndex(str(source))
            self.assertIn(index, (0, 1))
            query = ("open-with-list", str(source))
            chosen = apps[1]
            dispatch = ("open-with", str(source), chosen["id"], chosen["token"], "--confirm")
            resize(*size)
            click_exposed("fileEntry" + str(index))
            self.assertEqual(self.window.property("selectedPath"), str(source))
            rendered()
            click_exposed("filesOpenWith")
            self.assertTrue(dialog.property("visible"))
            self.files_until(lambda: self.host.openWithInfo.get("state") in ("ready", "error"))
            self.assertEqual(self.host.openWithInfo["state"], "ready")
            rendered()
            self.assertFalse(self.item("confirmButton").isEnabled())
            self.assertEqual(self.item("filesOpenWithFile").property("text"), source.name)
            self.assertEqual(self.item("filesOpenWithId1").property("text"), chosen["id"])
            if resize_choice:
                self.assertTrue(self.item("cancelButton").hasActiveFocus())
                for i in range(2):
                    QTest.keyClick(self.window, Qt.Key.Key_Tab)
                    choice = self.item("filesOpenWithApp" + str(i))
                    self.assertTrue(choice.hasActiveFocus())
                QTest.keyClick(self.window, Qt.Key.Key_Space)
                resize(*resize_choice)
                # A resize frame may precede the deferred viewport reveal.
                # Wait for geometry, never refocus, scroll or retry the click.
                viewport = self.item("filesOpenWithViewport")
                self.files_until(lambda: viewport.clipRect().contains(
                    choice.mapRectToItem(viewport, choice.boundingRect())))
                self.assertTrue(choice.hasActiveFocus())
                self.assertTrue(choice.property("checked"))
                self.assert_files_exposed(choice)
            else:
                click_exposed("filesOpenWithApp1")
            self.assertEqual(dialog.property("selectedId"), chosen["id"])
            self.assertEqual(requests, [query])
            click_exposed("confirmButton")
            self.files_until(lambda: not dialog.property("visible") and not self.host.openWithPending)
            self.assertEqual(requests, [query, dispatch])
            self.host._open_url.assert_not_called()
            self.assertFalse(self.warnings, self.warnings)

    def test_files_short_window_keeps_fields_preedit_and_selected_row_visible(self):
        from PySide6.QtGui import QInputMethodEvent
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / ("긴 폴더 이름 " * 6)
            folder.mkdir()
            for index in range(18):
                (folder / f"자료 {index:02d}.txt").touch()
            (folder / "other.txt").touch()
            self.load("files", files_home=folder, appearance_settings={"textScale": 1.3, "highContrast": True})
            self.files_until(lambda: not self.host.busy and len(self.host.rows) == 19)
            listing = self.item("filesListing")
            location = self.item("filesPath")
            search = self.item("filesSearch")
            self.window.resize(320, 480)
            listing.forceActiveFocus()
            self.shortcut(Qt.Key.Key_L)
            self.assertTrue(location.hasActiveFocus())
            self.assert_files_exposed(location)
            QTest.keyClick(self.window, Qt.Key.Key_X)
            QTest.keyClick(self.window, Qt.Key.Key_Escape)
            self.assertEqual(location.property("text"), str(folder))
            self.shortcut(Qt.Key.Key_F)
            self.assertTrue(search.hasActiveFocus())
            self.assert_files_exposed(search)
            self.app.sendEvent(search, QInputMethodEvent("자", []))
            self.window.resize(720, 360)
            self.shortcut(Qt.Key.Key_L)
            QTest.keyClick(self.window, Qt.Key.Key_Down)
            self.assertTrue(search.hasActiveFocus() and search.property("inputMethodComposing"))
            self.assert_files_exposed(search)
            self.assertEqual(self.host.searchQuery, "")
            commit = QInputMethodEvent()
            commit.setCommitString("자료")
            self.app.sendEvent(search, commit)
            self.files_until(lambda: listing.property("count") == 18)
            for width, height in ((720, 360), (320, 480), (840, 620), (320, 700)):
                with self.subTest(size=(width, height)):
                    self.window.resize(width, height)
                    QTest.qWait(60)
                    self.assertEqual((self.window.width(), self.window.height()), (width, height))
                    self.assert_files_exposed(search)
                    QTest.keyClick(self.window, Qt.Key.Key_Down)
                    self.files_until(listing.hasActiveFocus)
                    QTest.keyClick(self.window, Qt.Key.Key_Home)
                    QTest.keyClick(self.window, Qt.Key.Key_End)
                    QTest.qWait(60)
                    self.assertEqual(self.window.property("selectedPath"), str(folder / "자료 17.txt"))
                    self.assertGreaterEqual(listing.height(), listing.property("cellHeight"))
                    self.assert_files_exposed(listing.property("currentItem"))
                    if (width, height) == (320, 480):
                        self.assert_files_exposed(self.item("filesNavigation"))
                        for name in ("Open", "OpenWith", "Properties", "Preview", "CopyPath"):
                            QTest.keyClick(self.window, Qt.Key.Key_Tab)
                            action = self.item("files" + name)
                            self.assertTrue(action.hasActiveFocus(), name)
                            self.assert_files_exposed(action)
                        listing.forceActiveFocus()
                    QTest.keyClick(self.window, Qt.Key.Key_Escape)
                    self.files_until(search.hasActiveFocus)
                    QTest.qWait(40)
                    self.assert_files_exposed(search)
                    self.assertEqual(self.host.searchQuery, "자료")
            self.assertFalse(self.warnings, self.warnings)

    def test_files_short_window_exposes_quota_and_tabbed_transfer_actions(self):
        import errno
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dest = root / "대상"
            dest.mkdir()
            source = root / "원본.txt"
            source.write_bytes(b"original")
            keep = dest / "기존.txt"
            keep.write_bytes(b"keep")
            self.load("files", files_home=root, trash_root=root / ".trash")
            self.files_until(lambda: not self.host.busy and len(self.host.rows) == 2)
            listing = self.item("filesListing")
            listing.forceActiveFocus()
            QTest.keyClick(self.window, Qt.Key.Key_End)
            self.shortcut(Qt.Key.Key_C)
            QTest.keyClick(self.window, Qt.Key.Key_Home)
            QTest.keyClick(self.window, Qt.Key.Key_Return)
            self.files_until(lambda: not self.host.busy and self.host.currentPath == str(dest))
            self.shortcut(Qt.Key.Key_V)
            with patch("apps.native.files_copy._copy_payload", side_effect=OSError(errno.EDQUOT, "quota")):
                self.click("confirmButton")
                self.files_until(lambda: not self.host.busy and "할당량" in self.host.copyMessage)
            listing.forceActiveFocus()
            QTest.keyClick(self.window, Qt.Key.Key_Home)
            self.window.resize(320, 360)
            QTest.qWait(60)
            self.assert_files_exposed(self.item("filesActionTools"))
            self.click("filesActionTools")
            status = self.item("filesOperationStatus")
            self.assertIn("할당량", status.property("text"))
            self.assertFalse(status.property("truncated"))
            self.assertLessEqual(status.property("contentHeight"), status.height() + 1)
            self.assert_files_exposed(status, control=False)
            paste = self.item("filesPasteFile")
            paste.forceActiveFocus(Qt.FocusReason.TabFocusReason)
            order = ("PasteFile", "ClearCopy", "CopyFile", "CutFile", "NewFolder", "Rename", "TrashEntry")
            for name in order:
                action = self.item("files" + name)
                if name != "PasteFile":
                    QTest.keyClick(self.window, Qt.Key.Key_Tab)
                QTest.qWait(30)
                self.assertTrue(action.hasActiveFocus(), name)
                self.assert_files_exposed(action)
                self.assertFalse(action.property("contentItem").property("truncated"), name)
            self.assertEqual(self.host.copiedName, source.name)
            for name in reversed(order[1:-1]):  # From TrashEntry back to ClearCopy.
                QTest.keyClick(self.window, Qt.Key.Key_Backtab, Qt.KeyboardModifier.ShiftModifier)
                action = self.item("files" + name)
                self.assertTrue(action.hasActiveFocus(), name)
                self.assert_files_exposed(action)
            QTest.keyClick(self.window, Qt.Key.Key_Return)
            self.files_until(listing.hasActiveFocus)
            self.assertFalse(self.host.copiedName)
            self.assertEqual(source.read_bytes(), b"original")
            self.assertEqual(list(dest.iterdir()), [keep])
            self.assertEqual(keep.read_bytes(), b"keep")
            self.assertFalse(self.warnings, self.warnings)

    def test_files_footer_drag_cannot_activate_a_hidden_command(self):
        from PySide6.QtTest import QSignalSpy
        with tempfile.TemporaryDirectory() as tmp:
            document = Path(tmp) / "문서.txt"
            document.write_text("keep")
            self.load("files", files_home=Path(tmp), appearance_settings={"textScale": 1.3})
            opened = []
            self.host._open_url = lambda url: opened.append(url.toLocalFile()) or True
            self.files_until(lambda: not self.host.busy and len(self.host.rows) == 1)
            frames = QSignalSpy(self.window.frameSwapped)
            self.window.resize(320, 480)
            self.files_until(lambda: frames.count() > 0 and self.window.property("compactHeader"))
            self.click("fileEntry0")
            default = self.item("filesOpen")
            other = self.item("filesOpenWith")
            last = self.item("filesCopyPath")
            footer = default.parentItem()
            while not footer.clip():
                footer = footer.parentItem()
            self.files_until(lambda: footer.property("contentWidth") > footer.width())
            clip = footer.mapRectToScene(footer.clipRect())

            # A pointer press on the exposed half is not keyboard navigation.
            footer.setProperty("contentX", footer.property("contentWidth") - footer.width() - last.width() / 2)
            offset = footer.property("contentX")
            tail = last.mapRectToScene(last.boundingRect())
            self.assertLess(tail.left(), clip.right())
            self.assertGreater(tail.right(), clip.right())
            point = tail.intersected(clip).center().toPoint()
            QTest.mousePress(self.window, Qt.LeftButton, Qt.NoModifier, point)
            try:
                self.assertTrue(last.property("pressed"))
                with self.subTest(press="stationary"):
                    self.assertEqual(footer.property("contentX"), offset)
            finally:
                QTest.mouseRelease(self.window, Qt.LeftButton, Qt.NoModifier, point - QPoint(0, round(last.height())))

            # Drag left entirely within the strip. A canceled press must not
            # leave Return bound to the command that scrolled out of view.
            self.item("filesListing").forceActiveFocus()
            footer.setProperty("contentX", 0)
            self.assert_files_exposed(default)
            start = default.mapToScene(default.boundingRect().center()).toPoint()
            delta = start.x() - round(clip.left())
            QTest.mousePress(self.window, Qt.LeftButton, Qt.NoModifier, start)
            for step in range(1, 6):
                QTest.mouseMove(self.window, start - QPoint(round(delta * step / 5), 0), 4)
            QTest.mouseRelease(self.window, Qt.LeftButton, Qt.NoModifier, start - QPoint(delta, 0))
            self.files_until(lambda: not footer.property("moving"))
            self.assertLess(default.mapRectToScene(default.boundingRect()).left(), clip.left())
            QTest.keyClick(self.window, Qt.Key_Return)
            self.files_until(lambda: not self.host.busy)
            self.assertFalse(opened or self.host.openWithInfo or self.host.preview or self.host.previewBusy)
            self.assertEqual(document.read_text(), "keep")
            self.assertEqual(self.window.property("selectedPath"), str(document))
            for key, modifier, button in ((Qt.Key_Tab, Qt.NoModifier, default),
                                           (Qt.Key_Tab, Qt.NoModifier, other),
                                           (Qt.Key_Backtab, Qt.ShiftModifier, default)):
                QTest.keyClick(self.window, key, modifier)
                self.assertTrue(button.hasActiveFocus(), button.objectName())
                self.assert_files_exposed(button)
            QTest.keyClick(self.window, Qt.Key_Return)
            self.files_until(lambda: not self.host.busy and bool(opened))
            self.assertEqual(opened, [str(document)])
            self.assertFalse(self.warnings, self.warnings)

    def test_files_clear_transfer_by_tab_or_click_returns_to_list_without_pasting(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "Folder").mkdir()
            (root / "a.txt").write_bytes(b"a")
            (root / "b.txt").write_bytes(b"b")
            self.load("files", files_home=root, appearance_settings={"textScale": 1.3})
            self.files_until(lambda: not self.host.busy and len(self.host.rows) == 3)
            listing = self.item("filesListing")
            for kind, expected in (("file", "a.txt"), ("folder", "Folder"),
                                   ("batch", "2개 파일"), ("cut", "a.txt")):
                with self.subTest(kind=kind):
                    if kind == "cut":
                        self.window.resize(840, 620)
                    listing.setProperty("currentIndex", 0 if kind == "folder" else 1)
                    listing.forceActiveFocus()
                    if kind == "batch":
                        self.shortcut(Qt.Key.Key_A)
                    self.shortcut(Qt.Key.Key_X if kind == "cut" else Qt.Key.Key_C)
                    self.assertEqual(self.host.copiedName, expected)
                    self.assertEqual(self.host.cutMode, kind == "cut")
                    self.click("filesActionTools")
                    clear = self.item("filesClearCopy")
                    self.assert_files_exposed(clear)
                    if kind in ("file", "cut"):
                        self.click("filesClearCopy")
                    else:
                        self.item("filesPasteFile").forceActiveFocus()
                        QTest.keyClick(self.window, Qt.Key.Key_Tab)
                        self.assertTrue(clear.hasActiveFocus())
                        QTest.keyClick(self.window, Qt.Key.Key_Return)
                    self.files_until(listing.hasActiveFocus)
                    self.assertEqual(self.host.copiedName, "")
                    self.assertFalse(self.host.cutMode)
                    self.assertFalse(self.item("filesPasteFile").isEnabled())
                    self.shortcut(Qt.Key.Key_V)
                    self.assertFalse(self.window.property("automaticRefreshBlocked"))
                    self.assertFalse(self.host.busy)
            self.assertEqual((root / "a.txt").read_bytes(), b"a")
            self.assertEqual((root / "b.txt").read_bytes(), b"b")
            self.assertEqual(list((root / "Folder").iterdir()), [])
            self.assertFalse(self.warnings, self.warnings)

    def assert_files_copy_progress(self, percent):
        self.files_until(lambda: self.host.copying and self.host.copyPercent == percent)
        bar = self.item("filesCopyProgress")
        self.assertTrue(bar.isVisible() and bar.width() > 0 and bar.height() > 0)
        self.assertEqual(bar.property("value"), max(0, percent))
        status = self.item("filesOperationStatus")
        self.assertTrue(status.isVisible())
        self.assertIn("항목 조사 중" if percent < 0 else f"{percent}%", status.property("text"))
        for item in (status, bar):
            bounds = item.mapRectToScene(item.boundingRect())
            self.assertTrue(self.window.contentItem().boundingRect().contains(bounds), bounds)

    def test_files_folder_scan_progress_then_cancel_from_compact_list(self):
        from threading import Event
        from unittest.mock import patch
        from apps.native.files_copy import CopyCancelled
        scanned = Event()

        def pause_folder(source, expected, dest, dest_id, cancel, progress):
            if not scanned.wait(6):
                raise AssertionError("folder scan not released")
            progress(4, 8)
            if not cancel.wait(6):
                raise AssertionError("cancel not requested")
            raise CopyCancelled()

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder, dest = root / "Folder", root / "Target"
            folder.mkdir()
            dest.mkdir()
            (folder / "a.txt").write_bytes(b"original")
            self.load("files", files_home=root)
            self.files_until(lambda: not self.host.busy)
            self.assertTrue(self.host.copyEntry(str(folder)))
            self.host.openDirectory(str(dest))
            self.files_until(lambda: not self.host.busy and self.host.currentPath == str(dest))
            self.item("filesListing").forceActiveFocus()
            with patch("apps.native.files_host.copy_folder", side_effect=pause_folder):
                self.shortcut(Qt.Key.Key_V)
                try:
                    self.assert_files_copy_progress(-1)
                finally:
                    scanned.set()
                self.assert_files_copy_progress(50)
                self.click("filesActionTools")
                self.files_until(lambda: not self.host.busy)
            self.assertFalse(self.item("filesCopyProgress").isVisible())
            self.assertIn("취소", self.item("filesOperationStatus").property("text"))
            self.assertEqual((folder / "a.txt").read_bytes(), b"original")
            self.assertEqual(list(dest.iterdir()), [])
            self.assertFalse(self.warnings, self.warnings)

    def test_files_batch_progress_then_space_error_keeps_partial_receipt(self):
        import errno
        from threading import Event
        from unittest.mock import patch
        from apps.native.files_copy import copy_file
        release = Event()

        def stop_second(source, *args, **kwargs):
            if Path(source).name == "b.txt":
                if not release.wait(6):
                    raise AssertionError("second file not released")
                raise OSError(errno.ENOSPC, "test")
            return copy_file(source, *args, **kwargs)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dest = root / "Target"
            dest.mkdir()
            for name, content in (("a.txt", b"1234"), ("b.txt", b"56"), ("c.txt", b"78")):
                (root / name).write_bytes(content)
            self.load("files", files_home=root)
            self.files_until(lambda: not self.host.busy)
            self.item("filesListing").forceActiveFocus()
            self.shortcut(Qt.Key.Key_A)
            self.shortcut(Qt.Key.Key_C)
            self.host.openDirectory(str(dest))
            self.files_until(lambda: not self.host.busy and self.host.currentPath == str(dest))
            with patch("apps.native.files_batch_copy.copy_file", side_effect=stop_second):
                self.click("filesActionTools")
                self.click("filesPasteFile")
                try:
                    self.assert_files_copy_progress(50)
                finally:
                    release.set()
                self.files_until(lambda: not self.host.busy)
            self.assertFalse(self.item("filesCopyProgress").isVisible())
            receipt = self.item("filesOperationStatus")
            self.assertTrue(receipt.isVisible())
            for detail in ("저장 공간", "완료 1개", "중단 항목 1개", "미시도 1개"):
                self.assertIn(detail, receipt.property("text"))
            self.assertEqual(self.host.copiedName, "")
            self.assertFalse(self.item("filesRecoverCopy").isVisible())
            self.assertEqual(list(dest.iterdir()), [dest / "a.txt"])
            self.assertEqual((dest / "a.txt").read_bytes(), b"1234")
            self.assertFalse(self.warnings, self.warnings)

    def open_files_recovery(self, label, dest, *, keyboard=False):
        from PySide6.QtCore import QObject
        button = self.item("filesRecoverCopy")
        self.assertEqual(button.property("text"), label)
        for target in (button, self.item("filesDismissRecovery")):
            self.assert_files_exposed(target)
        if keyboard:
            QTest.keyClick(self.window, Qt.Key.Key_V,
                           Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier)
        else:
            self.click("filesRecoverCopy")
        self.files_until(lambda: self.window.property("automaticRefreshBlocked"))
        self.files_until(self.item("cancelButton").hasActiveFocus)
        dialog = self.window.findChild(QObject, "filesCopyRecoveryConfirm")
        self.assertTrue(dialog.property("visible") and dialog.property("token"))
        self.assertIn(str(dest), self.item("mallowDialogMessage").property("text"))
        return dialog.property("token")

    def test_files_move_recovery_requires_fresh_explicit_copy(self):
        import errno
        from unittest.mock import patch
        from PySide6.QtCore import QObject
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dest = root / "대상"
            dest.mkdir()
            source = root / "계약서 초안.txt"
            source.write_bytes(b"original")
            self.load("files", files_home=root, appearance_settings={"textScale": 1.3})
            self.files_until(lambda: not self.host.busy and len(self.host.rows) == 2)
            self.item("filesListing").forceActiveFocus()
            QTest.keyClick(self.window, Qt.Key.Key_End)
            self.shortcut(Qt.Key.Key_X)
            self.assertTrue(self.host.cutMode)
            QTest.keyClick(self.window, Qt.Key.Key_Home)
            QTest.keyClick(self.window, Qt.Key.Key_Return)
            self.files_until(lambda: not self.host.busy and self.host.currentPath == str(dest))
            self.shortcut(Qt.Key.Key_V)
            move = self.window.findChild(QObject, "filesMoveConfirm")
            self.assertTrue(move.property("token"))
            tokens = {move.property("token")}
            with patch("apps.native.files_move._rename_noreplace",
                       side_effect=OSError(errno.EXDEV, "cross-device")) as rename:
                self.click("confirmButton")
                self.files_until(lambda: not self.host.busy)
                rename.assert_called_once()
            self.assertEqual(list(dest.iterdir()), [])

            def review():
                token = self.open_files_recovery("대신 복사", dest, keyboard=True)
                self.assertNotIn(token, tokens)
                tokens.add(token)
                message = self.item("mallowDialogMessage").property("text")
                self.assertIn(str(source), message)
                self.assertIn("원본", message)
                self.assertEqual(source.read_bytes(), b"original")
                self.assertEqual(list(dest.iterdir()), [])
                self.assertTrue(self.host.cutMode)

            for height, key in ((480, Qt.Key.Key_Return), (700, Qt.Key.Key_Escape)):
                self.window.resize(320, height)
                QTest.qWait(60)
                review()
                QTest.keyClick(self.window, key)
                self.files_until(lambda: not self.window.property("automaticRefreshBlocked"))
                self.files_until(self.item("filesRecoverCopy").hasActiveFocus)
                self.assertFalse(self.host.busy)
            review()
            QTest.keyClick(self.window, Qt.Key.Key_Tab)
            self.assertTrue(self.item("confirmButton").hasActiveFocus())
            QTest.keyClick(self.window, Qt.Key.Key_Return)
            self.files_until(lambda: not self.host.busy and (dest / source.name).exists())
            self.assertEqual(source.read_bytes(), b"original")
            self.assertEqual((dest / source.name).read_bytes(), b"original")
            self.assertFalse(self.host.cutMode)
            self.assertFalse(self.item("filesRecoverCopy").isVisible())
            self.assertFalse(self.warnings, self.warnings)

    def test_files_split_move_dismiss_recovery_preserves_other_copy(self):
        import errno
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dest = root / "Target"
            dest.mkdir()
            (root / "a.txt").write_bytes(b"original")
            (root / "b.txt").write_bytes(b"other")
            self.load("files", files_home=root, appearance_settings={"textScale": 1.3})
            self.window.resize(720, 720)
            self.files_until(lambda: not self.host.busy and self.item("filesSplit").isVisible())
            self.click("filesSplit")
            self.files_until(lambda: not self.host.busy)
            self.host.openSplit(str(dest))
            self.files_until(lambda: not self.host.busy and self.host.splitPath == str(dest))
            self.click("fileEntry2")
            self.shortcut(Qt.Key.Key_C)
            self.assertEqual(self.host.copiedName, "b.txt")
            self.click("fileEntry1")
            self.click("filesMoveToRight")
            with patch("apps.native.files_move._rename_noreplace",
                       side_effect=OSError(errno.EXDEV, "cross-device")) as rename:
                self.click("confirmButton")
                self.files_until(lambda: not self.host.busy)
                rename.assert_called_once()
            self.open_files_recovery("대신 복사", dest)
            self.assertIn(str(root / "a.txt"), self.item("mallowDialogMessage").property("text"))
            self.click("cancelButton")
            self.files_until(self.item("filesRecoverCopy").hasActiveFocus)
            self.click("filesDismissRecovery")
            self.assertFalse(self.item("filesRecoverCopy").isVisible())
            self.assertFalse(self.host.copyRecovery)
            QTest.keyClick(self.window, Qt.Key.Key_V,
                           Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier)
            self.assertFalse(self.window.property("automaticRefreshBlocked"))
            self.assertEqual(self.host.copiedName, "b.txt")
            self.assertEqual((root / "a.txt").read_bytes(), b"original")
            self.assertEqual((root / "b.txt").read_bytes(), b"other")
            self.assertEqual(list(dest.iterdir()), [])
            self.assertFalse(self.warnings, self.warnings)

    def test_files_batch_recovery_copies_only_unattempted_after_confirmation(self):
        from unittest.mock import patch
        from apps.native.files_copy import copy_file
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dest = root / "Target"
            dest.mkdir()
            # Names can contain line breaks and control characters: review
            # them unambiguously but copy the literal names without edits.
            names = ("a.txt", "b.txt", "c %2\n.txt", "d\u202e.txt")
            for name in names:
                (root / name).write_text(name)
            (dest / "b.txt").write_text("existing")
            self.load("files", files_home=root, appearance_settings={"textScale": 1.3})
            self.files_until(lambda: not self.host.busy and len(self.host.rows) == 5)
            self.item("filesListing").forceActiveFocus()
            self.shortcut(Qt.Key.Key_A)
            self.shortcut(Qt.Key.Key_C)
            self.click("fileEntry0")
            self.files_until(lambda: not self.host.busy and self.host.currentPath == str(dest))
            with patch("apps.native.files_batch_copy.copy_file", wraps=copy_file) as copy:
                self.shortcut(Qt.Key.Key_V)
                self.files_until(lambda: not self.host.busy)
                receipt = self.item("filesOperationStatus").property("text")
                for detail in ("완료 1개", "중단 항목 1개", "미시도 2개"):
                    self.assertIn(detail, receipt)
                self.assertEqual(self.host.copiedName, "")
                self.open_files_recovery("남은 2개 복사", dest)
                message = self.item("mallowDialogMessage").property("text")
                self.assertIn("2개", message)
                self.assertEqual([line for line in message.splitlines() if line.startswith("• ")],
                                 [r"• c %2\u000a.txt", r"• d\u202e.txt"])
                self.assertEqual([Path(call.args[0]).name for call in copy.call_args_list], list(names[:2]))
                self.assertEqual(sorted(p.name for p in dest.iterdir()), list(names[:2]))
                self.click("confirmButton")
                self.files_until(lambda: not self.host.busy)
                self.assertEqual([Path(call.args[0]).name for call in copy.call_args_list], list(names))
            self.assertFalse(self.item("filesRecoverCopy").isVisible())
            for name in names:
                self.assertEqual((root / name).read_text(), name)
                self.assertEqual((dest / name).read_text(), "existing" if name == "b.txt" else name)
            self.assertFalse(self.warnings, self.warnings)

    def test_files_split_progress_follows_operation_not_staged_copy(self):
        from unittest.mock import patch
        from apps.native.files_copy import CopyCancelled

        def pause_copy(source, expected, dest, dest_id, cancel, progress, **kwargs):
            progress(4)
            if not cancel.wait(6):
                raise AssertionError("copy cancel not requested")
            raise CopyCancelled()

        def pause_move(source, entry, parent, dest, dest_id, cancel):
            if not cancel.wait(6):
                raise AssertionError("move cancel not requested")
            raise CopyCancelled()

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dest = root / "Target"
            dest.mkdir()
            (root / "a.txt").write_bytes(b"original")
            (root / "b.txt").write_bytes(b"other")
            self.load("files", files_home=root)
            self.window.resize(720, 720)
            self.files_until(lambda: not self.host.busy and self.item("filesSplit").isVisible())
            self.click("filesSplit")
            self.files_until(lambda: not self.host.busy)
            self.host.openSplit(str(dest))
            self.files_until(lambda: not self.host.busy and self.host.splitPath == str(dest))
            self.assertEqual(self.host.copiedName, "")
            for action, worker, pause in (("filesCopyToRight", "copy_file", pause_copy),
                                          ("filesMoveToRight", "move_file", pause_move)):
                moving = action == "filesMoveToRight"
                if moving:
                    self.assertTrue(self.host.copyEntry(str(root / "b.txt")))
                self.click("fileEntry1")
                with patch("apps.native.files_host." + worker, side_effect=pause):
                    self.click(action)
                    self.click("confirmButton")
                    self.files_until(lambda: self.host.copying)
                    self.assertEqual(self.host.moving, moving)
                    if moving:
                        self.assertFalse(self.item("filesCopyProgress").isVisible())
                        self.assertNotIn("%", self.item("filesOperationStatus").property("text"))
                    else:
                        self.assert_files_copy_progress(50)
                    self.click("filesActionTools")
                    self.files_until(lambda: not self.host.busy)
                self.assertIn("취소", self.item("filesOperationStatus").property("text"))
                self.assertFalse(self.item("filesCopyProgress").isVisible())
            self.assertEqual(self.host.copiedName, "b.txt")
            self.assertEqual((root / "a.txt").read_bytes(), b"original")
            self.assertEqual(list(dest.iterdir()), [])
            self.assertFalse(self.warnings, self.warnings)

    def test_files_copy_approval_rejects_stale_snapshot_and_different_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "scene.blend"
            source.write_bytes(b"original")
            destination = root / "output"
            destination.mkdir()
            target = destination / source.name
            self.load("files", files_home=root)

            def settled():
                for _ in range(SETTLE_POLLS):
                    if not self.host.busy:
                        return
                    QTest.qWait(20)
                self.assertFalse(self.host.busy)

            settled()
            self.assertTrue(self.host.copyEntry(str(source)))
            self.host.openDirectory(str(destination))
            settled()
            self.assertEqual(self.host.currentPath, str(destination))
            for actual_source, actual_destination in (
                (str(root / "other.blend"), str(destination)),
                (str(source), f"{destination}/."),
            ):
                token = self.host.prepareCopy()
                self.assertTrue(token)
                self.assertFalse(self.host.confirmCopy(token, actual_source, actual_destination))
                self.assertFalse(self.host.confirmCopy(token, str(source), str(destination)))
                self.assertFalse(target.exists())

            token = self.host.prepareCopy()
            self.assertTrue(token)
            self.host.refreshFiles()
            settled()
            self.assertFalse(self.host.confirmCopy(token, str(source), str(destination)))
            self.assertFalse(target.exists())

            old_token = self.host.prepareCopy()
            token = self.host.prepareCopy()
            self.assertTrue(old_token and token and old_token != token)
            self.assertFalse(self.host.confirmCopy(old_token, str(source), str(destination)))
            self.host.cancelCopyApproval(old_token)
            self.assertTrue(self.host.confirmCopy(token, str(source), str(destination)))
            settled()
            self.assertEqual(target.read_bytes(), b"original")
            self.assertFalse(self.host.confirmCopy(token, str(source), str(destination)))
            self.assertEqual(source.read_bytes(), b"original")
            self.assertFalse(self.warnings, self.warnings)

    def test_files_failed_operations_refresh_without_watcher(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "scene.blend"
            source.write_bytes(b"original")
            dest = root / "target"
            dest.mkdir()
            self.load("files", files_home=root)

            def until(predicate):
                for _ in range(250):
                    if predicate():
                        return
                    QTest.qWait(20)
                self.assertTrue(predicate(), self.warnings)

            def names():
                return {row["name"] for row in self.host.rows}

            until(lambda: not self.host.busy and self.host.currentPath == tmp)
            # Do not let a watcher event hide a missing explicit reconciliation.
            self.host.setAutoRefreshBlocked(True)
            self.assertTrue(self.host.copyEntry(str(source)))
            self.assertTrue(self.host.newTab())
            self.host.openDirectory(str(dest))
            until(lambda: not self.host.busy and self.host.currentPath == str(dest))
            self.assertEqual(names(), set())
            old_token = self.host.mutationToken
            target = dest / source.name
            target.write_bytes(b"existing")
            self.assertTrue(self.host.pasteEntry())
            until(lambda: not self.host.busy)
            self.assertEqual(names(), {source.name})
            self.assertNotEqual(self.host.mutationToken, old_token)
            self.assertIn("덮어쓰지", self.host.copyMessage)
            self.assertEqual(self.host.copiedName, source.name)
            self.assertEqual(target.read_bytes(), b"existing")
            self.assertTrue(self.host.selectTab(0))
            self.assertFalse(self.host.copyDestinationReady)
            self.host.refreshFiles()
            until(lambda: not self.host.busy and self.host.copyDestinationReady)
            self.assertTrue(self.host.cutEntry(str(source)))
            self.assertTrue(self.host.selectTab(1))
            self.assertTrue(self.host.copyDestinationReady)
            approval = self.host.prepareMove()
            self.assertTrue(approval)
            (dest / "external.txt").write_text("external")
            self.assertTrue(self.host.confirmMove(approval))
            until(lambda: not self.host.busy)
            self.assertEqual(names(), {source.name, "external.txt"})
            self.assertTrue(self.host.cutMode)
            self.assertEqual(source.read_bytes(), b"original")
            self.assertEqual(target.read_bytes(), b"existing")
            token = self.host.mutationToken
            (dest / "new").mkdir()
            self.assertTrue(self.host.mutateEntry(token, "", "new"))
            until(lambda: not self.host.busy)
            self.assertEqual(names(), {source.name, "external.txt", "new"})
            self.assertIn("덮어쓰지", self.host.mutationMessage)
            self.assertNotEqual(self.host.mutationToken, token)
            self.assertFalse(self.host.mutateEntry(token, "", "stale"))
            self.assertFalse((dest / "stale").exists())
            self.assertFalse(self.warnings, self.warnings)

    def test_files_cancel_and_failed_staging_cleanup_reconcile(self):
        import errno
        from unittest.mock import patch
        from apps.native.files_copy import CopyCancelled

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "scene.blend"
            source.write_bytes(b"original")
            dest = root / "target"
            dest.mkdir()
            self.load("files", files_home=root)

            def until(predicate):
                for _ in range(250):
                    if predicate():
                        return
                    QTest.qWait(20)
                self.assertTrue(predicate(), self.warnings)

            until(lambda: not self.host.busy and self.host.currentPath == tmp)
            self.host.setAutoRefreshBlocked(True)
            self.assertTrue(self.host.copyEntry(str(source)))
            self.host.openDirectory(str(dest))
            until(lambda: not self.host.busy)
            self.host.filterFiles("", True)

            def cancel(*args):
                (dest / "external.txt").write_text("external")
                raise CopyCancelled()

            with patch("apps.native.files_copy._copy_payload", side_effect=cancel):
                self.assertTrue(self.host.pasteEntry())
                until(lambda: not self.host.busy)
            self.assertIn("취소", self.host.copyMessage)
            self.assertEqual([row["name"] for row in self.host.rows], ["external.txt"])
            self.assertLess(self.host.copyPercent, 100)
            real_rmdir = os.rmdir

            def refuse_cleanup(path, **kwargs):
                if str(path).startswith(".mallow-copy-") and kwargs.get("dir_fd") is not None:
                    raise OSError(errno.EIO, "staging cleanup failed")
                return real_rmdir(path, **kwargs)

            with patch("apps.native.files_copy._copy_payload", side_effect=OSError(errno.ENOSPC, "full")), \
                    patch("apps.native.files_copy.os.rmdir", side_effect=refuse_cleanup):
                self.assertTrue(self.host.pasteEntry())
                until(lambda: not self.host.busy)
            stages = list(dest.glob(".mallow-copy-*"))
            self.assertEqual(len(stages), 1)
            self.assertEqual({row["name"] for row in self.host.rows}, {stages[0].name, "external.txt"})
            self.assertIn("확인", self.host.copyMessage)
            self.assertLess(self.host.copyPercent, 100)
            self.assertFalse((dest / source.name).exists())
            self.assertEqual(source.read_bytes(), b"original")
            self.assertFalse(self.warnings, self.warnings)

    def test_files_search_workflow_page_navigation_and_path_copy(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            for n in range(120):
                (path / f"texture {n:03d}.txt").touch()
            (path / "다른 파일.txt").touch()
            (path / ".hidden.txt").touch()
            self.load("files", files_home=path)
            self.window.resize(760, 900)
            for _ in range(SETTLE_POLLS):
                if not self.host.busy:
                    break
                QTest.qWait(20)
            self.assertFalse(self.host.busy)
            QTest.qWait(50)
            listing = self.item("filesListing")
            search = self.item("filesSearch")
            listing.forceActiveFocus()
            QTest.keyClick(self.window, Qt.Key.Key_Home)
            self.assertEqual(listing.property("currentIndex"), 0)
            QTest.keyClick(self.window, Qt.Key.Key_PageDown)
            self.assertGreater(listing.property("currentIndex"), 0)
            QTest.keyClick(self.window, Qt.Key.Key_End)
            self.assertEqual(listing.property("currentIndex"), listing.property("count") - 1)
            self.assertFalse(self.host.previewBusy)
            self.assertEqual(self.host.preview, {})
            QTest.keyClick(self.window, Qt.Key.Key_Home)
            selected = self.window.property("selectedPath")
            self.assertTrue(selected.endswith("texture 000.txt"))
            self.shortcut(Qt.Key.Key_F)
            self.app.clipboard().setText("texture")
            self.shortcut(Qt.Key.Key_V)
            self.assertEqual(self.window.property("selectedPath"), selected)
            self.assertEqual(listing.property("count"), 120)

            # A preedit stays in the field until committed. Its navigation keys
            # must not move focus to the listing or the location field.
            from PySide6.QtGui import QInputMethodEvent
            self.app.sendEvent(search, QInputMethodEvent("한", []))
            self.assertTrue(search.property("inputMethodComposing"))
            self.assertEqual(self.host.searchQuery, "texture")
            QTest.keyClick(self.window, Qt.Key.Key_Down)
            self.shortcut(Qt.Key.Key_L)
            self.assertTrue(search.hasActiveFocus())
            self.app.sendEvent(search, QInputMethodEvent())
            self.assertFalse(search.property("inputMethodComposing"))

            QTest.keyClick(self.window, Qt.Key.Key_Down)
            self.assertTrue(listing.hasActiveFocus())
            self.assertEqual(self.window.property("selectedPath"), selected)
            QTest.keyClick(self.window, Qt.Key.Key_End)
            self.assertTrue(self.window.property("selectedPath").endswith("texture 119.txt"))
            QTest.keyClick(self.window, Qt.Key.Key_C,
                           Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
            self.assertEqual(self.app.clipboard().text(), str(path / "texture 119.txt"))
            self.assertIn("복사", self.item("filesResultCount").property("text"))
            QTest.keyClick(self.window, Qt.Key.Key_Escape)
            self.assertTrue(search.hasActiveFocus())
            self.assertEqual(self.host.searchQuery, "texture")
            search.selectAll()
            self.app.clipboard().setText("000")
            self.shortcut(Qt.Key.Key_V)
            self.assertEqual(listing.property("currentIndex"), -1)
            self.assertEqual(listing.property("count"), 1)
            QTest.keyClick(self.window, Qt.Key.Key_Return)
            self.assertTrue(listing.hasActiveFocus())
            self.assertEqual(self.window.property("selectedPath"), selected)
            self.assertEqual(self.host.preview, {})
            self.click("filesClearSearch")
            self.assertEqual(self.host.searchQuery, "")
            self.assertEqual(listing.property("count"), 121)
            self.assertEqual(self.window.property("selectedPath"), selected)
            self.assertTrue(search.hasActiveFocus())
            self.click("filesFilterTools")
            self.click("filesHidden")
            self.assertEqual(listing.property("count"), 122)
            self.assertEqual(self.window.property("selectedPath"), selected)
            self.click("filesHidden")
            self.click("filesFilterTools")
            self.assertEqual(listing.property("count"), 121)
            self.assertEqual(self.window.property("selectedPath"), selected)
            search.forceActiveFocus()
            self.app.clipboard().setText("no match")
            self.shortcut(Qt.Key.Key_V)
            self.assertEqual(listing.property("count"), 0)
            QTest.keyClick(self.window, Qt.Key.Key_Down)
            self.assertTrue(search.hasActiveFocus())
            QTest.keyClick(self.window, Qt.Key.Key_Escape)
            self.assertEqual(self.host.searchQuery, "")
            self.assertEqual(listing.property("currentIndex"), -1)
            listing.forceActiveFocus()
            QTest.keyClick(self.window, Qt.Key.Key_C,
                           Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
            self.assertEqual(self.app.clipboard().text(), str(path))
            self.click("filesViewMode")
            listing.forceActiveFocus()
            QTest.keyClick(self.window, Qt.Key.Key_Home)
            QTest.keyClick(self.window, Qt.Key.Key_PageDown)
            self.assertGreater(listing.property("currentIndex"), 0)
            QTest.keyClick(self.window, Qt.Key.Key_PageUp)
            self.assertEqual(listing.property("currentIndex"), 0)
            QTest.keyClick(self.window, Qt.Key.Key_End)
            self.assertEqual(listing.property("currentIndex"), listing.property("count") - 1)
            self.assertEqual(self.host.preview, {})
            self.window.resize(320, 700)
            QTest.qWait(80)
            self.assertGreaterEqual(self.item("filesClearSearch").width(), 48)
            self.assertGreaterEqual(self.item("filesClearSearch").height(), 48)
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
            self.click("filesFilterTools")
            self.click("filesHidden")
            self.click("filesFilterTools")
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

    def render_files_filter(self):
        from PySide6.QtTest import QSignalSpy
        # Geometry and its deferred reveal can land in separate frames.
        for _ in range(2):
            frame = QSignalSpy(self.window.frameSwapped)
            self.window.update()
            self.files_until(lambda: frame.count() > 0)

    def click_files_filter(self, name):
        from PySide6.QtTest import QSignalSpy
        self.render_files_filter()
        target = self.item(name)
        self.assert_files_exposed(target)
        clicks = QSignalSpy(target.clicked)
        self.click(name)
        self.assertEqual(clicks.count(), 1, name)

    def commit_files_query(self, text):
        from PySide6.QtGui import QInputMethodEvent
        search = self.item("filesSearch")
        self.assertTrue(search.hasActiveFocus())
        event = QInputMethodEvent()
        event.setCommitString(text)
        self.app.sendEvent(search, event)

    def test_files_short_filter_keeps_preedit_result_and_reset_reachable(self):
        from PySide6.QtGui import QInputMethodEvent

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for n in range(18):
                (folder / f"자료 {n:02}.gif").touch()
            (folder / "자막.gif").touch()
            (folder / "자료.txt").touch()
            self.load("files", files_home=folder, appearance_settings={"textScale": 1.3})
            self.files_until(lambda: not self.host.busy and len(self.host.rows) == 20)
            self.window.resize(840, 760)
            search = self.item("filesSearch")
            listing = self.item("filesListing")
            self.click_files_filter("filesFilterTools")
            self.click_files_filter("filesFilter_image")
            self.assertEqual(self.host.filterCategory, "image")
            self.shortcut(Qt.Key.Key_F)
            self.commit_files_query("자")
            self.files_until(lambda: listing.property("count") == 19)
            self.app.sendEvent(search, QInputMethodEvent("료", []))
            self.window.resize(320, 360)
            self.render_files_filter()
            self.shortcut(Qt.Key.Key_L)
            QTest.keyClick(self.window, Qt.Key.Key_Down)
            self.assert_files_exposed(search)
            self.assertTrue(search.hasActiveFocus() and search.property("inputMethodComposing"))
            self.assertEqual(search.property("preeditText"), "료")
            self.assertEqual(self.host.searchQuery, "자")
            self.assertEqual(listing.property("count"), 19)
            self.assertFalse(self.item("filesNavigation").isEnabled())
            self.commit_files_query("료")
            self.files_until(lambda: listing.property("count") == 18)
            QTest.keyClick(self.window, Qt.Key.Key_Down)
            self.files_until(listing.hasActiveFocus)
            QTest.keyClick(self.window, Qt.Key.Key_End)
            selected = str(folder / "자료 17.gif")
            self.assertEqual(self.window.property("selectedPath"), selected)

            # The type picker and reset action must leave room for the result,
            # not only preserve its index invisibly behind the viewport clip.
            self.click_files_filter("filesNavigation")
            self.click_files_filter("filesNavigationFilter")
            self.click_files_filter("filesFilterTools")
            for height in (360, 608, 360):
                with self.subTest(height=height):
                    self.window.resize(320, height)
                    self.render_files_filter()
                    self.assertEqual((self.window.width(), self.window.height()), (320, height))
                    self.assertEqual((self.host.searchQuery, self.host.filterCategory), ("자료", "image"))
                    self.assert_files_exposed(self.item("filesFilter_all"))
                    self.assert_files_exposed(self.item("filesResetFilters"))
                    self.assertEqual(self.window.property("selectedPath"), selected)
                    self.assert_files_exposed(listing.property("currentItem"))

            self.click_files_filter("filesResetFilters")
            self.files_until(search.hasActiveFocus)
            self.render_files_filter()
            self.assert_files_exposed(search)
            self.assertFalse(self.item("filesFilterScroll").isVisible())
            self.assertEqual((self.host.searchQuery, self.host.filterCategory), ("", "all"))
            self.assertEqual(listing.property("count"), 20)
            self.assertEqual(self.window.property("selectedPath"), selected)
            self.assert_files_exposed(listing.property("currentItem"))
            self.assertFalse(self.warnings, self.warnings)

    def test_files_short_empty_filter_and_keyboard_type_choice(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "자료.txt").touch()
            (folder / ".숨김.txt").touch()
            (folder / "자료.bin").touch()
            self.load("files", files_home=folder, appearance_settings={"textScale": 1.3})
            self.files_until(lambda: not self.host.busy and len(self.host.rows) == 2)
            self.window.resize(320, 360)
            search = self.item("filesSearch")
            listing = self.item("filesListing")
            self.click_files_filter("filesNavigation")
            self.click_files_filter("filesNavigationFilter")
            self.click_files_filter("filesHidden")
            self.files_until(lambda: listing.property("count") == 3)
            self.click_files_filter("filesFilterTools")
            preview = self.item("filesFilter_preview")
            for _ in range(12):
                QTest.keyClick(self.window, Qt.Key.Key_Tab)
                if preview.hasActiveFocus():
                    break
            for size in ((320, 360), (720, 480), (320, 360)):
                with self.subTest(size=size):
                    self.window.resize(*size)
                    self.render_files_filter()
                    self.assertEqual((self.window.width(), self.window.height()), size)
                    self.assertTrue(preview.hasActiveFocus())
                    self.assert_files_exposed(preview)
            QTest.keyClick(self.window, Qt.Key.Key_Return)
            self.files_until(lambda: self.host.filterCategory == "preview")
            self.assertTrue(self.item("filesFilterTools").hasActiveFocus())
            self.shortcut(Qt.Key.Key_F)
            self.commit_files_query("없음")
            self.files_until(lambda: listing.property("count") == 0)
            QTest.keyClick(self.window, Qt.Key.Key_Escape)
            self.files_until(lambda: listing.property("count") == 2)
            self.assertEqual((self.host.searchQuery, self.host.filterCategory), ("", "preview"))
            self.commit_files_query("없음")
            self.files_until(lambda: listing.property("count") == 0)
            self.click_files_filter("filesEmptyResetFilters")
            self.files_until(search.hasActiveFocus)
            self.render_files_filter()
            self.assert_files_exposed(search)
            self.assertEqual((self.host.searchQuery, self.host.filterCategory), ("", "all"))
            self.assertEqual(listing.property("count"), 3)
            self.assertTrue(self.item("filesHidden").property("checked"))
            self.assertFalse(self.warnings, self.warnings)

    def test_files_asset_filter_controls_and_search_selection(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            (path / "Folder.png").mkdir()
            for name in ("Albedo.png", "albedo.exr", "scene.blend", "readme.txt", ".hidden.png"):
                (path / name).write_bytes(b"fixture")
            self.load("files", files_home=path)
            self.window.resize(640, 900)
            for _ in range(SETTLE_POLLS):
                if not self.host.busy:
                    break
                QTest.qWait(20)
            self.assertFalse(self.host.busy)
            QTest.qWait(50)

            def choose(category):
                self.click("filesFilterTools")
                self.click("filesFilter_" + category)
                self.assertEqual(self.host.filterCategory, category)

            def search(value):
                self.shortcut(Qt.Key.Key_F)
                self.app.clipboard().setText(value)
                self.shortcut(Qt.Key.Key_V)

            def names():
                return {row["name"] for row in self.host.rows}

            selected = str(path / "Albedo.png")
            self.click("fileEntry" + str(self.host.visibleRowIndex(selected)))
            choose("image")
            self.assertEqual(names(), {"Albedo.png", "albedo.exr"})
            self.assertEqual(self.window.property("selectedPath"), selected)
            self.assertEqual(self.host.scannedCount, 6)
            self.assertIn("2 / 6", self.item("filesResultCount").property("text"))
            search("albedo")
            self.assertEqual(names(), {"Albedo.png", "albedo.exr"})
            self.assertEqual(self.window.property("selectedPath"), selected)
            listing = self.item("filesListing")
            listing.forceActiveFocus()
            QTest.keyClick(self.window, Qt.Key.Key_Escape)
            self.assertTrue(self.item("filesSearch").hasActiveFocus())
            self.assertEqual(self.host.searchQuery, "albedo")
            search(".exr")
            self.assertEqual(names(), {"albedo.exr"})
            self.assertEqual(listing.property("currentIndex"), -1)
            self.assertEqual(self.window.property("selectedPath"), "")
            search("unmatched")
            self.assertEqual(listing.property("count"), 0)
            self.assertTrue(self.item("filesEmptyResetFilters").isVisible())
            self.click("filesEmptyResetFilters")
            self.assertEqual(self.host.filterCategory, "all")
            self.assertEqual(self.host.searchQuery, "")
            self.assertEqual(listing.property("count"), 5)
            self.assertTrue(self.item("filesSearch").hasActiveFocus())

            choose("3d")
            self.assertEqual(names(), {"scene.blend"})
            self.click("filesViewMode")
            self.assertTrue(self.window.property("gridMode"))
            self.click("filesNewTab")
            self.assertEqual(self.host.filterCategory, "all")
            self.assertEqual(listing.property("count"), 5)
            self.click("filesTab0")
            self.assertEqual(self.host.filterCategory, "3d")
            self.assertEqual(names(), {"scene.blend"})
            self.assertTrue(self.window.property("gridMode"))
            self.assertFalse(self.host.filterFiles("", False, "invalid"))
            self.assertEqual(self.host.filterCategory, "3d")

            self.shortcut(Qt.Key.Key_L)
            self.app.clipboard().setText(str(path / "not-committed"))
            self.shortcut(Qt.Key.Key_V)
            QTest.keyClick(self.window, Qt.Key.Key_Escape)
            self.assertEqual(self.item("filesPath").property("text"), tmp)
            self.assertEqual(self.host.currentPath, tmp)

            self.window.resize(320, 700)
            QTest.qWait(80)
            self.click("filesFilterTools")
            grid = self.item("filesFilterGrid")
            scroll = self.item("filesFilterScroll")
            self.assertIn(grid.property("columns"), (1, 2, 3))
            self.assertLessEqual(scroll.height(), max(48, int(self.window.height() * 0.24)) + 1)
            for category in ("all", "folder", "file", "3d", "image", "document",
                             "media", "archive", "preview"):
                button = self.item("filesFilter_" + category)
                self.assertGreaterEqual(button.width(), 48)
                self.assertGreaterEqual(button.height(), 48)

            preview_filter = self.item("filesFilter_preview")
            self.item("filesFilterTools").forceActiveFocus()
            for _ in range(12):
                QTest.keyClick(self.window, Qt.Key.Key_Tab)
                if preview_filter.hasActiveFocus():
                    break
            self.assertTrue(preview_filter.hasActiveFocus())
            center = preview_filter.mapToScene(preview_filter.boundingRect().center())
            self.assertTrue(scroll.boundingRect().contains(scroll.mapFromScene(center)))
            QTest.keyClick(self.window, Qt.Key.Key_Return)
            self.assertEqual(self.host.filterCategory, "preview")
            self.assertTrue(self.item("filesFilterTools").hasActiveFocus())

            self.click("filesFilterTools")
            self.click("filesResetFilters")
            self.assertEqual(self.host.filterCategory, "all")
            self.assertEqual(self.host.searchQuery, "")
            self.assertFalse(self.warnings, self.warnings)

    def test_files_type_filter_scopes_actions_and_survives_in_place_save(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            shown = folder / "asset.png"
            excluded = folder / "notes.txt"
            shown.write_bytes(b"old")
            excluded.touch()
            self.load("files", files_home=folder)
            self.window.resize(640, 900)

            def until(predicate):
                for _ in range(250):
                    if predicate():
                        return
                    QTest.qWait(20)
                self.assertTrue(predicate(), self.warnings)

            until(lambda: not self.host.busy and self.host.currentPath == tmp)
            previous_token = self.host.mutationToken
            self.click("filesFilterTools")
            self.click("filesFilter_image")
            self.assertEqual([row["path"] for row in self.host.rows], [str(shown)])
            self.assertFalse(self.host.mutateEntry(previous_token, str(shown), "renamed.png"))
            self.assertFalse(self.host.mutateEntry(self.host.mutationToken, str(excluded), "renamed.txt"))
            self.assertFalse(self.host.copyEntryPath(str(excluded)))
            self.assertFalse(self.host.copyEntry(str(excluded)))

            listing = self.item("filesListing")
            listing.forceActiveFocus()
            self.shortcut(Qt.Key.Key_A)
            self.assertEqual(self.host.copySelectionPaths, [str(shown)])
            QTest.keyClick(self.window, Qt.Key.Key_End)
            self.assertEqual(self.host.copySelectionPaths, [str(shown)])
            self.app.clipboard().setText("keep clipboard")
            QTest.keyClick(self.window, Qt.Key.Key_C,
                           Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
            # Batch path copy includes only the rows in the active type filter.
            self.assertEqual(self.app.clipboard().text(), str(shown))
            QTest.keyClick(self.window, Qt.Key.Key_Escape)
            self.assertFalse(self.host.copySelectionMode)
            self.assertTrue(listing.hasActiveFocus())

            # Type-only filtering also gives Esc a route back to the search field.
            QTest.keyClick(self.window, Qt.Key.Key_Escape)
            self.assertTrue(self.item("filesSearch").hasActiveFocus())
            self.assertEqual(self.host.filterCategory, "image")
            self.assertIsNotNone(self.host._write_watch)
            shown.write_bytes(b"new content")
            until(lambda: self.host.rows[0]["size"] == len(b"new content"))
            self.assertEqual(self.host.filterCategory, "image")
            self.assertEqual([row["path"] for row in self.host.rows], [str(shown)])
            self.assertEqual(self.window.property("selectedPath"), "")
            self.assertTrue(excluded.exists())
            self.assertFalse(self.warnings, self.warnings)

    def test_files_visible_row_index_tracks_filtered_sorted_tabs(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            (path / "Folder").mkdir()
            (path / "a.txt").write_text("a")
            (path / "한글.txt").write_text("bbbb")
            (path / ".hidden").touch()
            self.load("files", files_home=path)
            for _ in range(100):
                if not self.host.busy:
                    break
                QTest.qWait(20)
            self.assertFalse(self.host.busy)
            self.assertEqual(self.host.visibleRowIndex(""), -1)
            self.assertEqual(self.host.visibleRowIndex(str(path / ".hidden")), -1)
            self.assertEqual(self.host.visibleRowIndex(str(path / "missing")), -1)
            self.assertEqual(self.host.visibleRowIndex(str(path / "Folder")), 0)
            self.assertEqual(self.host.visibleRowIndex(str(path / "한글.txt")), 2)
            self.assertTrue(self.host.sortFiles("size"))
            self.assertEqual(self.host.visibleRowIndex(str(path / "한글.txt")), 1)
            self.host.filterFiles("a.txt", False)
            self.assertEqual(self.host.visibleRowIndex(str(path / "a.txt")), 0)
            self.assertEqual(self.host.visibleRowIndex(str(path / "한글.txt")), -1)
            self.assertTrue(self.host.newTab())
            self.assertEqual(self.host.visibleRowIndex(str(path / "한글.txt")), 1)
            self.host.filterFiles("", True)
            for i, row in enumerate(self.host.rows):
                self.assertEqual(self.host.visibleRowIndex(row["path"]), i)
            self.assertTrue(self.host.selectTab(0))
            self.assertEqual(self.host.visibleRowIndex(str(path / "a.txt")), 0)
            self.assertEqual(self.host.visibleRowIndex(str(path / ".hidden")), -1)
            self.assertFalse(self.warnings, self.warnings)

    def test_files_focused_selection_survives_resize(self):
        self.check_files_selection_resize(1.0)

    def test_files_focused_selection_survives_resize_with_large_text(self):
        self.check_files_selection_resize(1.3)

    def check_files_selection_resize(self, scale):
        from time import monotonic_ns
        from PySide6.QtGui import QWheelEvent
        from PySide6.QtTest import QSignalSpy

        def rendered():
            # Cover both the layout pass and any deferred repositioning.
            for _ in range(2):
                frame = QSignalSpy(self.window.frameSwapped)
                self.window.update()
                self.files_until(lambda: frame.count() > 0)

        def resize(width, height):
            self.window.resize(width, height)
            rendered()
            self.assertEqual((self.window.width(), self.window.height()), (width, height))

        def assert_selection():
            self.assertTrue(listing.hasActiveFocus())
            self.assertEqual(self.window.property("selectedPath"), str(last))
            self.assertEqual(listing.property("currentIndex"), len(self.host.rows) - 1)

        with tempfile.TemporaryDirectory() as tmp:
            for index in range(64):
                last = Path(tmp) / f"자료 {index:02d}.txt"
                last.touch()
            self.load("files", files_home=Path(tmp), appearance_settings={"textScale": scale})
            self.files_until(lambda: not self.host.busy and len(self.host.rows) == 64)
            listing = self.item("filesListing")
            for grid in (False, True):
                resize(840, 760)
                if grid:
                    self.click("filesViewMode")
                    rendered()
                self.assertEqual(self.host.gridMode, grid)
                listing.forceActiveFocus()
                QTest.keyClick(self.window, Qt.Key.Key_Home)
                QTest.keyClick(self.window, Qt.Key.Key_End)
                rendered()
                assert_selection()
                self.assert_files_exposed(listing.property("currentItem"))

                # A deliberate wheel scroll is not a lost selection. A height
                # change must not jump back, even while the list has focus.
                center = listing.mapToScene(listing.boundingRect().center())
                before = listing.property("contentY")
                wheel = QWheelEvent(center, center, QPoint(), QPoint(0, 12 * 120),
                                    Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                                    Qt.ScrollPhase.NoScrollPhase, False)
                wheel.setTimestamp(monotonic_ns() // 1_000_000)
                self.app.sendEvent(self.window, wheel)
                self.files_until(lambda: not listing.property("moving")
                                 and listing.property("contentY") < before - listing.height())
                browsed = listing.property("contentY")
                resize(840, 700)
                assert_selection()
                self.assertAlmostEqual(listing.property("contentY"), browsed, delta=1)

                # End must reveal the same index again. No further key press
                # should be needed after resizing or changing column count.
                QTest.keyClick(self.window, Qt.Key.Key_End)
                rendered()
                assert_selection()
                self.assert_files_exposed(listing.property("currentItem"))
                for size in ((720, 360), (320, 608), (390, 640), (320, 360), (840, 760)):
                    with self.subTest(grid=grid, size=size):
                        resize(*size)
                        assert_selection()
                        self.assert_files_exposed(listing.property("currentItem"))

                # Arrow navigation animates contentY without setting moving.
                # Let the intermediate row come fully into view before resize.
                QTest.keyClick(self.window, Qt.Key.Key_Home)
                for _ in range(7):
                    QTest.keyClick(self.window, Qt.Key.Key_Down)
                index = listing.property("currentIndex")
                self.assertGreater(index, 0)
                self.assertLess(index, len(self.host.rows) - 1)
                selected = str(Path(tmp) / f"자료 {index:02d}.txt")
                entry = listing.property("currentItem")
                self.files_until(lambda: listing.clipRect().contains(
                    entry.mapRectToItem(listing, entry.boundingRect())))
                rendered()
                self.assert_files_exposed(entry)
                for size in ((840, 680), (320, 720), (840, 760)):
                    with self.subTest(grid=grid, size=size, index=index):
                        resize(*size)
                        self.assertTrue(listing.hasActiveFocus())
                        self.assertEqual(self.window.property("selectedPath"), selected)
                        self.assertEqual(listing.property("currentIndex"), index)
                        self.assert_files_exposed(listing.property("currentItem"))
            self.assertFalse(self.warnings, self.warnings)

    def test_files_view_mode_preserves_visible_row_and_selection(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            for index in range(240):
                (path / f"asset-{index:03d}.txt").touch()
            self.load("files", files_home=path)
            self.window.resize(640, 900)
            for _ in range(SETTLE_POLLS):
                if not self.host.busy:
                    break
                QTest.qWait(20)
            self.assertFalse(self.host.busy)
            QTest.qWait(50)
            listing = self.item("filesListing")
            self.assertEqual(listing.property("count"), 240)
            self.click("fileEntry0")
            selected = str(path / "asset-000.txt")
            self.assertEqual(self.window.property("selectedPath"), selected)
            # Browse well away from the selected item. A view-mode switch
            # must not jump back to that selection or change it.
            listing.setProperty("contentY", listing.property("originY")
                                + 120 * listing.property("cellHeight"))
            QTest.qWait(100)

            def visible(index):
                item = self.item("fileEntry" + str(index))
                pos = item.mapToItem(listing, item.boundingRect().center())
                return 0 <= pos.y() <= listing.height()

            self.assertTrue(visible(120))
            self.click("filesViewMode")
            QTest.qWait(100)
            self.assertTrue(self.window.property("gridMode"))
            self.assertTrue(visible(120))
            self.assertEqual(listing.property("currentIndex"), 0)
            self.assertEqual(self.window.property("selectedPath"), selected)
            self.click("filesViewMode")
            QTest.qWait(100)
            self.assertFalse(self.window.property("gridMode"))
            self.assertTrue(visible(120))
            self.assertEqual(listing.property("currentIndex"), 0)
            self.assertEqual(self.window.property("selectedPath"), selected)
            self.assertFalse(self.warnings, self.warnings)

    def test_files_type_markers_in_list_and_grid(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            (path / "folder.blend").mkdir()
            for name in ("a.BLEND", "b.EXR", "c.pdf", "d.xyz"):
                (path / name).touch()
            (path / "e.png").symlink_to(path / "b.EXR")
            self.load("files", files_home=path)
            self.window.resize(640, 760)
            for _ in range(SETTLE_POLLS):
                if not self.host.busy:
                    break
                QTest.qWait(20)
            self.assertFalse(self.host.busy)
            QTest.qWait(50)
            expected = ["", "3D", "IMG", "PDF", "", "↗"]
            for index, marker in enumerate(expected):
                self.assertEqual(self.item("fileEntry" + str(index)).property("typeMarker"), marker)
            self.click("filesViewMode")
            QTest.qWait(50)
            for index, marker in enumerate(expected):
                self.assertEqual(self.item("fileEntry" + str(index)).property("typeMarker"), marker)
            self.assertFalse(self.warnings, self.warnings)

    def test_files_readable_sizes_keep_raw_sort_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            for name, size in (("a.txt", 2000001), ("b.txt", 2000002), ("empty.txt", 0)):
                with (path / name).open("wb") as handle:
                    handle.truncate(size)
            self.load("files", files_home=path)
            self.window.resize(640, 760)
            for _ in range(SETTLE_POLLS):
                if not self.host.busy:
                    break
                QTest.qWait(20)
            self.assertFalse(self.host.busy)
            QTest.qWait(50)
            self.assertEqual(self.item("fileEntry0").property("metadata"), "파일 · 2.0 MB")
            self.assertEqual(self.item("fileEntry1").property("metadata"), "파일 · 2.0 MB")
            self.assertEqual(self.item("fileEntry2").property("metadata"), "파일 · 0 B")
            self.click("filesSortTools")
            self.click("filesSortSize")
            self.assertEqual([row["size"] for row in self.host.rows], [2000002, 2000001, 0])
            self.click("filesViewMode")
            QTest.qWait(50)
            self.assertEqual(self.item("fileEntry0").property("metadata"), "파일 · 2.0 MB")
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
            self.click("filesSortTools")
            self.click("filesSortSize")
            self.assertEqual(self.host.order, "size")
            self.assertEqual([row["name"] for row in self.host.rows], ["Folder", "b.txt", "c.txt", "a.txt"])
            self.assertEqual(self.window.property("selectedPath"), selected)
            self.click("filesCopyPath")
            self.assertEqual(self.app.clipboard().text(), selected)
            self.click("filesSortTools")
            self.click("filesSortModified")
            self.assertEqual([row["name"] for row in self.host.rows], ["Folder", "c.txt", "b.txt", "a.txt"])
            self.assertEqual(self.window.property("selectedPath"), selected)
            self.click("filesViewMode")
            self.window.resize(320, 700)
            QTest.qWait(50)
            self.click("filesSortTools")
            self.click("filesSortName")
            self.assertEqual(self.host.order, "name")
            self.assertEqual([row["name"] for row in self.host.rows], ["Folder", "a.txt", "b.txt", "c.txt"])
            self.shortcut(Qt.Key.Key_F)
            self.app.clipboard().setText(".txt")
            self.shortcut(Qt.Key.Key_V)
            self.click("filesSortTools")
            self.click("filesSortSize")
            self.assertEqual([row["name"] for row in self.host.rows], ["b.txt", "c.txt", "a.txt"])
            self.assertFalse(self.host.sortFiles("invalid"))
            self.assertEqual(self.host.order, "size")
            self.click("filesSortTools")
            self.click("filesSortSizeAsc")
            self.assertEqual([row["name"] for row in self.host.rows], ["a.txt", "c.txt", "b.txt"])
            self.assertEqual(self.window.property("selectedPath"), selected)
            self.click("filesSortTools")
            self.click("filesSortModifiedAsc")
            self.assertEqual([row["name"] for row in self.host.rows], ["a.txt", "b.txt", "c.txt"])
            self.assertIn("수정", self.item("fileEntry0").property("metadata"))
            self.click("filesSortTools")
            self.click("filesSortNameDesc")
            self.assertEqual([row["name"] for row in self.host.rows], ["c.txt", "b.txt", "a.txt"])
            self.assertEqual(self.window.property("selectedPath"), selected)
            self.assertFalse(self.warnings, self.warnings)


    def test_process_view_cache_tracks_generation(self):
        from unittest.mock import patch
        from apps.native import process_host

        rows = [dict(pid=42, name="parent", parentPid=1, rssBytes=4096,
                     cpuPercent=1.0, state="S", threads=1),
                dict(pid=43, name="worker", parentPid=42, rssBytes=8192,
                     cpuPercent=2.0, state="S", threads=1)]
        identities = {row["pid"]: dict(row, uid=1000, startTicks=row["pid"], device=1, inode=row["pid"])
                      for row in rows}
        self.load("processes", process_reader=lambda: dict(
            rows=rows, identities=identities, skipped=0, limited=False))
        for _ in range(100):
            if not self.host.busy:
                break
            QTest.qWait(20)
        self.assertFalse(self.host.busy)

        with patch.object(process_host, "select_processes", wraps=process_host.select_processes) as flat:
            self.host.sortProcesses("pid")
            _, worker = self.host.rows
            token = worker["selectionToken"]
            worker["name"] = "changed public copy"
            self.assertEqual(self.host.rows[1]["name"], "worker")
            self.host.selectProcess(43, token)
            self.assertEqual(self.host.selection["pid"], 43)
            self.assertEqual(flat.call_count, 1)

            selections = []
            def observe_selection():
                selections.append([(row["pid"], row["selectionToken"]) for row in self.host.rows])
            self.host.selectionChanged.connect(observe_selection)
            try:
                self.host.searchProcesses("parent")
            finally:
                self.host.selectionChanged.disconnect(observe_selection)
            self.assertEqual(selections, [[(42, self.host.rows[0]["selectionToken"])]])
            self.assertNotEqual(self.host.rows[0]["selectionToken"], token)
            self.assertEqual(flat.call_count, 2)
            self.host.searchProcesses("")
            self.assertEqual([row["pid"] for row in self.host.rows], [42, 43])
            self.assertEqual(flat.call_count, 3)

        with patch.object(process_host, "tree_rows", wraps=process_host.tree_rows) as tree:
            self.host.setTreeMode(True)
            first = self.host.rows
            self.assertEqual(first, self.host.rows)
            self.assertEqual(tree.call_count, 1)
            self.host.toggleBranch(42, first[0]["selectionToken"])
            self.assertEqual([row["pid"] for row in self.host.rows], [42])
            self.assertTrue(self.host.rows[0]["treeCollapsed"])
            self.assertEqual(tree.call_count, 2)
            self.host.expandAllBranches()
            self.assertEqual([row["pid"] for row in self.host.rows], [42, 43])
            self.assertEqual(tree.call_count, 3)
        self.assertFalse(self.warnings, self.warnings)

    def test_process_resource_notification_observes_committed_generation(self):
        def snapshot(cpu):
            row = dict(pid=42, name="worker", parentPid=1, rssBytes=4096,
                       cpuPercent=cpu, state="S", threads=1)
            return dict(rows=[row], identities={42: dict(row, uid=1000, startTicks=5, device=1, inode=7)},
                        skipped=0, limited=False, resources={"cpuPercent": cpu})

        pending = iter((snapshot(1.0), snapshot(2.0), OSError("fixture")))
        def reader():
            result = next(pending)
            if isinstance(result, OSError):
                raise result
            return result

        def settle():
            for _ in range(100):
                if not self.host.busy:
                    break
                QTest.qWait(20)
            self.assertFalse(self.host.busy)

        self.load("processes", process_reader=reader)
        settle()
        stale = self.host.rows[0]["selectionToken"]
        self.host.selectProcess(42, stale)
        publications = []

        def observe():
            publications.append((self.host.busy, self.host.failed, self.host.rows,
                                 self.host.selection, self.host.resources))
            # A synchronous subscriber cannot start a second refresh or a stop.
            self.host.refreshProcesses()
            publications.append(self.host.prepareStop(42, stale))

        self.host.resourcesChanged.connect(observe)
        try:
            self.host.refreshProcesses()
            settle()
            current = self.host.rows[0]["selectionToken"]
            self.assertNotEqual(current, stale)
            self.host.refreshProcesses()
            settle()
        finally:
            self.host.resourcesChanged.disconnect(observe)

        published, failed = publications[::2]
        self.assertEqual(publications[1::2], [False, False])
        self.assertTrue(published[0])
        self.assertFalse(published[1])
        self.assertEqual(published[2][0]["selectionToken"], current)
        self.assertEqual(published[3], published[2][0])
        self.assertEqual(published[4]["cpuPercent"], 2.0)
        self.assertEqual(failed, (True, True, [], {}, {}))
        self.assertFalse(self.warnings, self.warnings)

    def test_process_refresh_thread_start_failure_is_recoverable(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Thread
        from unittest.mock import patch

        calls = []
        def reader():
            calls.append(True)
            return {"rows": [{"pid": 42, "name": "worker", "state": "S",
                              "rssBytes": 4096, "cpuPercent": 5.0}],
                    "skipped": 0, "limited": False, "resources": {"cpuPercent": 5.0}}

        def settle():
            for _ in range(100):
                if not self.host.busy:
                    break
                QTest.qWait(10)
            self.assertFalse(self.host.busy)

        self.load("processes", process_reader=reader)
        settle()
        self.assertEqual(calls, [True])
        self.host._pool.shutdown(wait=True)
        self.host._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="mallow-process")
        for _ in range(8):
            with patch.object(Thread, "start", side_effect=RuntimeError("fixture thread start failure")):
                self.host.refreshProcesses()
            settle()
            self.assertTrue(self.host.failed)
            self.assertEqual(self.host.rows, [])
            self.assertEqual(self.host.resources, {})
            self.assertEqual(calls, [True])
        self.host.refreshProcesses()
        settle()
        self.assertFalse(self.host.failed)
        self.assertEqual(calls, [True, True])
        self.assertEqual(self.host.rows[0]["pid"], 42)
        self.assertEqual(self.host.resources["cpuPercent"], 5.0)
        self.assertFalse(self.warnings, self.warnings)

    def test_process_refresh_registers_delivery_and_publishes_before_idle(self):
        calls = []
        def reader():
            calls.append(True)
            return {"rows": [], "skipped": 0, "limited": False}

        self.load("processes", process_reader=reader)
        for _ in range(100):
            if not self.host.busy:
                break
            QTest.qWait(10)
        self.assertFalse(self.host.busy)
        self.assertEqual(calls, [True])
        events, nested = [], []

        def busy():
            events.append(("busy", self.host.busy))
            if events == [("busy", True)]:
                # Process the real queued completion even while the first
                # synchronous busy observer has not returned.
                for _ in range(100):
                    if not self.host.busy:
                        break
                    QTest.qWait(10)
                nested.append(not self.host.busy)

        def published():
            events.append(("snapshot", self.host.busy))
            if sum(event[0] == "snapshot" for event in events) == 1:
                self.host.refreshProcesses()

        self.host.busyChanged.connect(busy)
        self.host.snapshotChanged.connect(published)
        try:
            self.host.refreshProcesses()
            for _ in range(100):
                if not self.host.busy:
                    break
                QTest.qWait(10)
        finally:
            self.host.busyChanged.disconnect(busy)
            self.host.snapshotChanged.disconnect(published)
        self.assertEqual(nested, [True])
        self.assertEqual(events, [("busy", True), ("snapshot", True), ("busy", False)])
        self.assertFalse(self.host.busy)
        self.assertEqual(calls, [True, True])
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

    def test_process_action_groups_reflow_and_preserve_controls(self):
        row = {"pid": 42, "name": "Blender", "state": "S", "rssBytes": 8192,
               "cpuPercent": 0.0, "parentPid": 1, "threads": 4}
        identity = dict(row, uid=1000, startTicks=1, device=1, inode=2)
        self.load("processes", process_reader=lambda: {
            "rows": [row], "identities": {42: identity}, "skipped": 0, "limited": False,
            "resources": {"gpu": {"status": "ok", "devices": [
                {"vendor": "0x10de", "card": "card0"}]}}})
        self.window.resize(900, 900)
        for _ in range(SETTLE_POLLS):
            if not self.host.busy:
                break
            QTest.qWait(20)
        self.assertFalse(self.host.busy)
        QTest.qWait(50)
        live = self.item("liveRefresh")
        refresh = self.item("refreshProcesses")
        gpu = self.item("selectedGpuDetail")
        nvidia = self.item("selectedNvidiaDetail")
        stop = self.item("stopProcess")
        listing = self.item("processList")
        self.assertTrue(nvidia.property("visible"))
        # Use long translated labels to force reflow even with a different font.
        live.setProperty("text", "자동 갱신 설정 " * 3)
        gpu.setProperty("text", "선택 프로세스 그래픽 상세 " * 2)
        nvidia.setProperty("text", "NVIDIA 그래픽 상세 정보 " * 2)
        QTest.qWait(50)
        live.forceActiveFocus(Qt.FocusReason.TabFocusReason)
        self.assertEqual(self.item("processRefreshGrid").property("columns"), 2)
        self.assertEqual(self.item("processGpuActionsGrid").property("columns"), 2)
        for first, second in ((live, refresh), (gpu, nvidia)):
            self.assertAlmostEqual(first.y(), second.y(), delta=1)
            self.assertGreater(second.x(), first.x())
        wide_height = listing.height()
        self.window.resize(320, 900)
        QTest.qWait(50)
        for grid, first, second in (
            (self.item("processRefreshGrid"), live, refresh),
            (self.item("processGpuActionsGrid"), gpu, nvidia),
        ):
            self.assertEqual(grid.property("columns"), 1)
            self.assertGreater(second.y(), first.y())
            for control in (first, second):
                self.assertGreaterEqual(control.width(), 48)
                self.assertGreaterEqual(control.height(), 48)
                self.assertLessEqual(control.x() + control.width(), grid.width() + 1)
        self.assertLess(listing.height(), wide_height)
        self.assertTrue(live.property("activeFocus"))
        self.assertIs(stop, self.item("stopProcess"))
        self.window.resize(900, 900)
        QTest.qWait(50)
        self.assertEqual(self.item("processRefreshGrid").property("columns"), 2)
        self.assertEqual(self.item("processGpuActionsGrid").property("columns"), 2)
        self.assertTrue(live.property("activeFocus"))
        self.assertIs(live, self.item("liveRefresh"))
        self.assertFalse(self.warnings, self.warnings)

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

    def test_process_search_and_refresh_shortcuts_respect_modal(self):
        calls = []
        rows = [
            {"pid": 42, "name": "Blender", "state": "S", "rssBytes": 8192,
             "cpuPercent": 0.0, "parentPid": 1, "threads": 4},
            {"pid": 43, "name": "Firefox", "state": "R", "rssBytes": 4096,
             "cpuPercent": 100.0, "parentPid": 1, "threads": 2},
        ]
        identities = {row["pid"]: dict(row, uid=1000, startTicks=row["pid"],
                                      device=1, inode=row["pid"]) for row in rows}

        def reader():
            calls.append(True)
            return {"rows": rows, "identities": identities, "skipped": 0, "limited": False}

        def settled():
            for _ in range(SETTLE_POLLS):
                if not self.host.busy:
                    break
                QTest.qWait(20)
            self.assertFalse(self.host.busy)
            QTest.qWait(50)

        self.load("processes", process_reader=reader)
        self.window.resize(600, 900)
        settled()
        field = self.item("processSearch")
        listing = self.item("processList")
        field.setProperty("text", "Blender")
        self.item("sortMemory").forceActiveFocus()
        self.shortcut(Qt.Key.Key_F)
        self.assertTrue(field.property("activeFocus"))
        self.assertEqual(field.property("selectedText"), "Blender")
        QTest.keyClick(self.window, Qt.Key.Key_Down)
        self.assertTrue(listing.property("activeFocus"))
        QTest.keyClick(self.window, Qt.Key.Key_Escape)
        self.assertTrue(field.property("activeFocus"))
        self.assertEqual(field.property("text"), "Blender")
        QTest.keyClick(self.window, Qt.Key.Key_Escape)
        self.assertEqual(field.property("text"), "")
        self.assertEqual(len(self.host.rows), 2)
        count = len(calls)
        QTest.keyClick(self.window, Qt.Key.Key_F5)
        settled()
        self.assertEqual(len(calls), count + 1)
        field.setProperty("text", "Blender")
        self.click("openResources")
        count = len(calls)
        self.shortcut(Qt.Key.Key_F)
        self.assertFalse(field.property("activeFocus"))
        QTest.keyClick(self.window, Qt.Key.Key_F5)
        QTest.qWait(100)
        self.assertEqual(len(calls), count)
        QTest.keyClick(self.window, Qt.Key.Key_Escape)
        QTest.qWait(50)
        self.assertEqual(field.property("text"), "Blender")
        self.assertFalse(self.warnings, self.warnings)

    def test_process_memory_units_preserve_raw_sort_order(self):
        rows = [
            {"pid": 42, "name": "Blender", "state": "S", "rssBytes": 2**30 + 1, "cpuPercent": 0.0},
            {"pid": 43, "name": "Render", "state": "R", "rssBytes": 2**30 + 2, "cpuPercent": 100.0},
            {"pid": 44, "name": "Worker", "state": "S", "rssBytes": 4096, "cpuPercent": None},
        ]
        self.load("processes", process_reader=lambda: {
            "rows": rows, "skipped": 0, "limited": False})
        self.window.resize(640, 900)
        for _ in range(100):
            if not self.host.busy:
                break
            QTest.qWait(20)
        self.assertFalse(self.host.busy)
        QTest.qWait(50)
        self.assertEqual([row["pid"] for row in self.host.rows], [43, 42, 44])
        for pid, label in ((42, "1.0 GiB"), (43, "1.0 GiB"), (44, "4.0 KiB")):
            self.assertEqual(self.item("processRow" + str(pid)).property("memoryText"), label)
        self.assertFalse(self.warnings, self.warnings)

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

    def test_process_usage_tracks_keep_unknown_distinct_and_cpu_uncapped(self):
        rows = [
            {"pid": 42, "name": "Blender", "state": "R", "rssBytes": 2**29, "cpuPercent": 250.0},
            {"pid": 43, "name": "Worker", "state": "S", "rssBytes": 0, "cpuPercent": 0.0},
            {"pid": 44, "name": "New", "state": "S", "rssBytes": 4096, "cpuPercent": None},
        ]
        state = {"resources": {"memory": {"totalBytes": 2**30}}}

        def reader():
            return {"rows": rows, "skipped": 0, "limited": False, **state}

        def settled():
            for _ in range(SETTLE_POLLS):
                if not self.host.busy:
                    break
                QTest.qWait(20)
            self.assertFalse(self.host.busy)
            QTest.qWait(50)

        self.load("processes", process_reader=reader)
        self.window.resize(640, 1000)
        settled()
        blender = self.item("processRow42")
        self.assertEqual(blender.property("cpuFraction"), 1)
        self.assertEqual(blender.property("memoryFraction"), 0.5)
        self.assertEqual(self.item("processRow43").property("cpuFraction"), 0)
        self.assertEqual(self.item("processRow43").property("memoryFraction"), 0)
        self.assertEqual(self.item("processRow44").property("cpuFraction"), -1)
        self.assertEqual(self.host.rows[0]["cpuPercent"], 250.0)
        self.click("sortCpu")
        self.assertEqual(self.host.rows[0]["cpuPercent"], 250.0)
        state["resources"] = {}
        self.host.refreshProcesses()
        settled()
        self.assertEqual(self.item("processRow42").property("memoryFraction"), -1)
        self.assertEqual(self.item("processRow42").property("cpuFraction"), 1)
        self.assertFalse(self.warnings, self.warnings)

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
        from PySide6.QtCore import QObject
        dialog = self.window.findChild(QObject, "resourceDialog")
        self.assertIsNotNone(dialog)
        self.assertFalse(dialog.property("visible"))
        snapshot = dialog.property("historySnapshot")
        self.assertEqual(snapshot.toVariant() if hasattr(snapshot, "toVariant") else snapshot, [])
        self.click("openResources")
        QTest.qWait(50)
        self.assertTrue(dialog.property("visible"))
        cpu = self.item("systemCpuGraph")
        memory = self.item("systemMemoryGraph")
        self.assertEqual(cpu.property("sampleDelegateCount"), 1)
        self.assertEqual(memory.property("sampleDelegateCount"), 1)
        self.assertEqual(self.item("systemMemoryDetail").property("text"), "RAM 사용 512.0 MiB / 전체 1.0 GiB")
        QTest.keyClick(self.window, Qt.Key.Key_Escape)
        QTest.qWait(80)
        self.assertFalse(dialog.property("visible"))
        snapshot = dialog.property("historySnapshot")
        self.assertEqual(snapshot.toVariant() if hasattr(snapshot, "toVariant") else snapshot, [])
        self.assertEqual(cpu.property("sampleDelegateCount"), 0)
        self.assertEqual(memory.property("sampleDelegateCount"), 0)
        self.host.refreshProcesses()
        for _ in range(50):
            if not self.host.busy:
                break
            QTest.qWait(20)
        self.assertFalse(self.host.busy)
        self.assertEqual(len(self.host.resourceHistory), 2)
        snapshot = dialog.property("historySnapshot")
        self.assertEqual(snapshot.toVariant() if hasattr(snapshot, "toVariant") else snapshot, [])
        self.assertEqual(cpu.property("sampleDelegateCount"), 0)
        self.click("openResources")
        QTest.qWait(80)
        self.assertEqual(cpu.property("sampleDelegateCount"), 2)
        self.assertEqual(memory.property("sampleDelegateCount"), 2)
        self.assertEqual(self.warnings, [])

    def test_resource_graph_distinguishes_zero_and_missing_without_slot_overlap(self):
        def reader():
            return {"rows": [], "skipped": 0, "limited": False,
                    "resources": {"cpuPercent": 20.0, "memory": {"percent": 50.0}}}
        self.load("processes", process_reader=reader)
        for _ in range(100):
            if not self.host.busy:
                break
            QTest.qWait(20)
        self.click("openResources")
        QTest.qWait(80)
        graph = self.item("systemCpuGraph")
        graph.setProperty("samples", [{"cpu": 0}, {"cpu": None}, {"cpu": 25},
                                       {"cpu": 100}, {"cpu": -1}, {"cpu": 101}])
        QTest.qWait(80)
        def visual_child(root, name):
            pending = [root]
            while pending:
                item = pending.pop()
                if item.objectName() == name:
                    return item
                pending.extend(item.childItems())
            self.fail("Missing visual child: " + name)
        plot = visual_child(graph, "resourceObservationPlot")
        bars = [visual_child(plot, "resourceObservation_" + str(i)) for i in range(6)]
        self.assertEqual([b.isVisible() for b in bars], [True, False, True, True, False, False])
        self.assertEqual(bars[0].height(), 1)
        self.assertEqual(bars[3].height(), plot.height())
        self.assertNotEqual(bars[0].property("color"), bars[2].property("color"))
        # Exercise the subpixel slot on the actual production plot before
        # its parent layout can polish and restore the normal dialog width.
        plot.setWidth(24)
        self.assertAlmostEqual(plot.width(), 24)
        self.assertLess(bars[0].width(), 1)
        for left, right in zip(bars, bars[1:]):
            self.assertLessEqual(left.x() + left.width(), right.x() + 1e-6)
        self.assertLessEqual(bars[-1].x() + bars[-1].width(), plot.width() + 1e-6)
        self.window.hide()
        QTest.qWait(40)
        self.assertEqual(graph.property("sampleDelegateCount"), 0)
        self.window.show()
        QTest.qWait(80)
        self.assertFalse(self.warnings, self.warnings)

    def test_process_io_dashboard_device_selection_and_failure(self):
        state = {"failed": False, "count": 0}
        def reader():
            if state["failed"]:
                raise OSError("fixture")
            state["count"] += 1
            count = state["count"]
            return {"rows": [], "skipped": 0, "limited": False,
                    "resources": {"cpuPercent": 20.0,
                                  "memory": {"percent": 50.0},
                                  "io": {"disk": {"status": "ok", "devices": [
                                      {"id": "8:0:sda", "name": "sda", "first": 0, "second": 1024 * count},
                                      {"id": "8:16:sdb", "name": "sdb", "first": None, "second": 2048}]},
                                      "network": {"status": "ok", "devices": [
                                          {"id": "eth0", "name": "eth0", "first": 1048576, "second": 0}]}}}}
        self.load("processes", process_reader=reader)
        self.window.resize(1000, 950)
        def settle():
            for _ in range(100):
                if not self.host.busy:
                    break
                QTest.qWait(20)
            self.assertFalse(self.host.busy)
            QTest.qWait(80)
        settle()
        self.click("openResources")
        QTest.qWait(100)
        self.assertEqual(self.item("diskFirstGraph").property("currentText"), "0 B/s")
        self.assertEqual(self.item("networkFirstGraph").property("currentText"), "1.00 MiB/s")
        self.click("diskNextDevice")
        self.assertEqual(self.item("diskFirstGraph").property("currentText"), "미확인")
        self.assertEqual(self.item("diskSecondGraph").property("currentText"), "2.0 KiB/s")
        self.host.refreshProcesses()
        settle()
        self.assertTrue(self.item("diskDeviceName").property("text").startswith("sdb"))
        self.assertEqual(len(self.host.resourceHistory), 2)
        self.window.resize(320, 700)
        QTest.qWait(80)
        self.assertTrue(self.item("diskDeviceName").property("text").startswith("sdb"))
        state["failed"] = True
        self.host.refreshProcesses()
        settle()
        self.assertFalse(self.item("diskFirstGraph").property("visible"))
        self.assertEqual(self.host.resourceHistory[-1]["io"], {})
        QTest.keyClick(self.window, Qt.Key.Key_Escape)
        self.assertFalse(self.warnings, self.warnings)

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


    def test_intel_resource_warm_refresh_uses_production_sampler(self):
        from threading import Event
        from unittest.mock import patch
        # process_host binds resource_clock when first imported. Load it before
        # patching the sampler clock so later tests retain the real host clock.
        from apps.native import process_host, process_resources
        from apps.native.tests.test_process_resources import counters, observation

        clock = [1.0]
        scans = []
        overlap = []
        gpu_started, scan_observed = Event(), Event()

        def step(seconds):
            clock[0] += seconds

        def scan(include_cpu):
            self.assertTrue(include_cpu)
            scans.append(clock[0])
            if len(scans) == 3:
                overlap.append(gpu_started.wait(1))
                scan_observed.set()
            return observation(round(clock[0] * 1e9), round(clock[0] * 100))

        def read_gpu(_root=None, *, nvidia, intel):
            if intel:
                gpu_started.set()
                overlap.append(scan_observed.wait(1))
            return {"status": "ok", "devices": [
                {"vendor": "0x8086", "card": "card0", "intelSampled": intel,
                 "engines": [{"name": "rcs0", "percent": 12.0}] if intel else [],
                 "vramUsedBytes": None, "vramTotalBytes": None}]}

        def settle():
            for _ in range(120):
                if not self.host.busy:
                    break
                QTest.qWait(20)
            self.assertFalse(self.host.busy)
            self.assertFalse(self.host.failed)

        with patch.object(process_resources, "resource_clock", side_effect=lambda: clock[0]), \
                patch.object(process_resources.time, "sleep", side_effect=step) as sleep, \
                patch.object(process_resources, "_read_snapshot", side_effect=scan), \
                patch.object(process_resources, "read_cpu_rows",
                             side_effect=lambda: {"cpu": counters(round(clock[0]*100), round(clock[0]*100))}), \
                patch.object(process_resources, "read_gpus", side_effect=read_gpu) as gpu:
            self.load("processes")
            settle()
            self.assertEqual(len(scans), 2)
            step(2)
            self.click("openResources")
            button = self.item("refreshIntel")
            self.assertTrue(button.property("visible"))
            button.forceActiveFocus()
            self.assertTrue(button.hasActiveFocus())
            QTest.keyClick(self.window, Qt.Key.Key_Space)
            settle()
            self.assertEqual(overlap, [True, True])
            self.assertEqual(len(scans), 3)
            sleep.assert_called_once_with(.35)
            self.assertEqual([call.kwargs for call in gpu.call_args_list],
                             [{"nvidia": False, "intel": False}, {"nvidia": False, "intel": True}])
            self.assertEqual(self.host.resources["gpu"]["devices"][0]["engines"][0]["percent"], 12.0)
            self.assertEqual(self.host.rows[0]["pid"], 42)
            QTest.keyClick(self.window, Qt.Key.Key_Escape)
        self.assertFalse(self.warnings, self.warnings)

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

    def test_calculator_notebook_retains_editor_and_calculator_history(self):
        self.load("calculator")
        self.window.resize(880, 460)
        field = self.item("expression")
        field.setProperty("text", "2+3")
        self.host.evaluateCalculator()
        history = self.host.calculationHistory
        field.forceActiveFocus()
        QTest.keyClick(self.window, Qt.Key.Key_N,
                       Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
        QTest.qWait(50)
        editor = self.item("calculationNotebookSource")
        self.assertTrue(editor.hasActiveFocus())
        source = "가격 = 1,200원\n$가격*3\n$ans*(1-10%)"
        self.app.clipboard().setText(source)
        self.shortcut(Qt.Key.Key_V)
        QTest.qWait(230)
        self.assertEqual(self.item("notebookResult3").property("text"), "3240")
        self.click("notebookCopy3")
        self.assertEqual(self.app.clipboard().text(), "3240")
        self.click("notebookJump2")
        self.assertEqual(editor.property("selectedText"), "$가격*3")
        self.click("notebookCopyReport")
        self.assertIn("$ans*(1-10%)    = 3240", self.app.clipboard().text())

        result = self.item("notebookResult3")
        editor.setProperty("text", "가격 = 100원\n$가격*3\n$ans*(1-10%)")
        self.assertEqual(self.item("calculationNotebookResults").property("count"), 3)
        self.assertEqual(result.property("text"), "3240")
        self.assertIn("이전 결과", self.item("calculationNotebookStatus").property("text"))
        for name in ("notebookSave", "notebookCopyReport", "notebookCopy3", "notebookJump3"):
            self.assertFalse(self.item(name).isEnabled())
        QTest.qWait(230)
        self.assertIs(result, self.item("notebookResult3"))
        self.assertEqual(result.property("text"), "270")
        self.assertTrue(self.item("notebookCopy3").isEnabled())
        self.assertTrue(self.item("notebookJump3").isEnabled())

        self.window.resize(320, 620)
        QTest.qWait(80)
        self.assertEqual(editor.property("text"), "가격 = 100원\n$가격*3\n$ans*(1-10%)")
        self.window.resize(320, 360)
        QTest.qWait(80)
        close_button = self.item("closeCalculationNotebook")
        center = close_button.mapToScene(close_button.boundingRect().center())
        self.assertGreaterEqual(center.y(), 0)
        self.assertLess(center.y(), self.window.height())
        report_button = self.item("notebookCopyReport")
        report_button.forceActiveFocus()
        QTest.qWait(50)
        report_center = report_button.mapToScene(report_button.boundingRect().center())
        self.assertGreaterEqual(report_center.y(), 0)
        self.assertLess(report_center.y(), center.y() - close_button.height() / 2)
        QTest.keyClick(self.window, Qt.Key.Key_Return)
        self.assertIn("$ans*(1-10%)    = 270", self.app.clipboard().text())
        self.click("closeCalculationNotebook")
        self.assertTrue(field.hasActiveFocus())
        self.assertEqual(field.property("text"), "2+3")
        self.assertEqual(self.host.calculator["answer"], "5")
        self.assertEqual(self.host.calculationHistory, history)
        self.click("openCalculationNotebook")
        self.assertEqual(editor.property("text"), "가격 = 100원\n$가격*3\n$ans*(1-10%)")
        QTest.keyClick(self.window, Qt.Key.Key_Escape)
        QTest.qWait(60)
        self.assertTrue(field.hasActiveFocus())
        self.shortcut(Qt.Key.Key_H)
        self.assertTrue(self.item("historySearchField").hasActiveFocus())
        self.assertFalse(self.warnings, self.warnings)

    def test_calculator_window_close_protects_unsaved_notebook(self):
        self.load("calculator")
        self.window.resize(880, 620)
        field = self.item("expression")
        field.setProperty("text", "2+3")
        self.host.evaluateCalculator()
        history = self.host.calculationHistory
        self.assertTrue(history)
        self.click("openCalculationNotebook")
        editor = self.item("calculationNotebookSource")
        editor.setProperty("text", "가격 = 1200원\n$가격*3")
        QTest.qWait(230)
        self.click("closeCalculationNotebook")
        self.assertFalse(editor.isVisible())
        self.assertFalse(self.window.close())
        QTest.qWait(100)
        self.assertTrue(self.window.isVisible())
        self.assertEqual(self.host.calculationHistory, history)
        cancel = self.item("cancelButton")
        self.assertTrue(cancel.hasActiveFocus())
        self.click("cancelButton")
        QTest.qWait(100)
        self.assertTrue(editor.isVisible())
        self.assertTrue(editor.hasActiveFocus())
        self.assertEqual(editor.property("text"), "가격 = 1200원\n$가격*3")
        self.assertEqual(self.host.calculationHistory, history)
        self.assertFalse(self.window.close())
        QTest.qWait(100)
        self.click("confirmButton")
        QTest.qWait(150)
        self.assertFalse(self.window.isVisible())
        self.assertEqual(self.host.calculationHistory, [])
        self.assertFalse(self.warnings, self.warnings)

    def test_calculator_notebook_preedit_blocks_result_actions_and_close(self):
        from PySide6.QtGui import QInputMethodEvent

        self.load("calculator")
        self.click("openCalculationNotebook")
        editor = self.item("calculationNotebookSource")
        editor.setProperty("text", "2+3")
        QTest.qWait(230)
        self.assertEqual(self.item("notebookResult1").property("text"), "5")
        editor.setProperty("cursorPosition", len(editor.property("text")))
        QGuiApplication.sendEvent(editor, QInputMethodEvent("한", []))
        self.assertTrue(editor.property("inputMethodComposing"))
        self.assertFalse(self.item("closeCalculationNotebook").isEnabled())
        self.assertFalse(self.item("notebookLoad").isEnabled())
        self.assertFalse(self.item("notebookSave").isEnabled())
        self.assertFalse(self.item("notebookReport").isEnabled())
        self.assertFalse(self.item("notebookCopyReport").isEnabled())
        self.assertFalse(self.item("notebookCopy1").isEnabled())
        self.assertFalse(self.item("notebookJump1").isEnabled())
        self.assertEqual(self.item("calculationNotebookResults").property("count"), 1)
        self.assertEqual(self.item("notebookResult1").property("text"), "5")
        self.assertIn("이전 결과", self.item("calculationNotebookStatus").property("text"))
        QTest.keyClick(self.window, Qt.Key.Key_Escape)
        QTest.qWait(50)
        self.assertTrue(editor.isVisible())
        commit = QInputMethodEvent()
        commit.setCommitString("+1")
        QGuiApplication.sendEvent(editor, commit)
        QTest.qWait(230)
        self.assertFalse(editor.property("inputMethodComposing"))
        self.assertEqual(self.item("notebookResult1").property("text"), "6")
        self.click("closeCalculationNotebook")
        self.assertTrue(self.item("expression").hasActiveFocus())
        self.assertFalse(self.warnings, self.warnings)

    def test_calculator_notebook_import_and_export_preserve_existing_files(self):
        self.load("calculator")
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            original = folder / "기존 노트.txt"
            source = "가격 = 1,200원\n$가격*3\n"
            original_bytes = source.replace("\n", "\r\n").encode("utf-8-sig")
            original.write_bytes(original_bytes)
            invalid = folder / "invalid.txt"
            invalid.write_bytes(b"\xff")
            link = folder / "link.txt"
            link.symlink_to(original)
            url = QUrl.fromLocalFile
            self.assertEqual(self.host.loadNotebook(url(str(original))), {"ok": True, "source": source})
            self.assertFalse(self.host.loadNotebook(url(str(invalid)))["ok"])
            self.assertFalse(self.host.loadNotebook(url(str(link)))["ok"])
            self.assertFalse(self.host.loadNotebook(QUrl("https://example.invalid/note.txt"))["ok"])
            copy = folder / "new.txt"
            report = folder / "report.txt"
            self.assertTrue(self.host.saveNotebook(url(str(copy)), source, False)["ok"])
            self.assertEqual(copy.read_bytes(), source.encode())
            self.assertTrue(self.host.saveNotebook(url(str(report)), source, True)["ok"])
            self.assertEqual(report.read_text(), "가격 = 1,200원    = 1200\n$가격*3    = 3600\n")
            self.assertFalse(self.host.saveNotebook(url(str(original)), "3", False)["ok"])
            self.assertFalse(self.host.saveNotebook(url(str(copy)), "3", True)["ok"])
            self.assertFalse(self.host.saveNotebook(url(str(link)), "3", True)["ok"])
            self.assertEqual(original.read_bytes(), original_bytes)
            self.assertEqual(copy.read_bytes(), source.encode())
            self.assertTrue(link.is_symlink())
            self.assertFalse(list(folder.glob(".mallow-notes-*")))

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

    def test_calculator_history_actions_reflow_without_losing_focus(self):
        self.load("calculator", appearance_settings={"textScale": 1.3})
        self.window.resize(600, 700)
        field = self.item("expression")
        field.setProperty("text", "7+2")
        self.host.evaluateCalculator()
        QTest.qWait(80)
        self.click("openCalculationHistory")
        actions = self.item("historyActions0")
        buttons = [self.item(name) for name in
                   ("historyExpression0", "historyAnswer0", "historyCopy0")]
        # Simulate wider translated labels/font metrics independently of the
        # fonts installed in CI; the actual controls keep their hit targets.
        for button, width in zip(buttons, (120, 150, 80)):
            self.assertTrue(button.setProperty("implicitWidth", width))
        QTest.qWait(80)
        self.assertEqual(actions.property("columns"), 3)
        self.assertTrue(all(b.width() >= b.property("implicitWidth") for b in buttons))
        buttons[2].forceActiveFocus()
        self.window.resize(380, 700)
        QTest.qWait(80)
        self.assertEqual(actions.property("columns"), 2)
        self.assertTrue(buttons[2].hasActiveFocus())
        self.assertAlmostEqual(buttons[0].y(), buttons[1].y(), delta=1)
        self.assertGreaterEqual(buttons[2].y(), buttons[0].y() + buttons[0].height())
        self.assertAlmostEqual(buttons[2].width(), actions.width(), delta=1)
        self.window.resize(320, 700)
        QTest.qWait(80)
        self.assertEqual(actions.property("columns"), 1)
        self.assertTrue(buttons[2].hasActiveFocus())
        for i, button in enumerate(buttons):
            self.assertGreaterEqual(button.width(), 48)
            self.assertGreaterEqual(button.height(), 48)
            self.assertGreaterEqual(button.width(), button.property("implicitWidth"))
            self.assertLessEqual(button.x() + button.width(), actions.width() + 1)
            if i:
                self.assertGreaterEqual(button.y(), buttons[i-1].y() + buttons[i-1].height())
        self.app.clipboard().setText("unchanged")
        QTest.keyClick(self.window, Qt.Key.Key_Return)
        QTest.qWait(30)
        self.assertEqual(self.app.clipboard().text(), "9")
        self.assertEqual(field.property("text"), "7+2")
        self.assertEqual(len(self.host.calculationHistory), 1)
        self.window.resize(600, 700)
        QTest.qWait(80)
        self.assertEqual(actions.property("columns"), 3)
        self.assertTrue(buttons[2].hasActiveFocus())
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
        self.assertEqual(self.item("result").property("text"), "2,073,600")
        self.assertEqual(self.host.calculationHistory[0]["expression"], "1,920 × 1,080")
        self.click("copy")
        self.assertEqual(self.app.clipboard().text(), "2073600")
        self.assertEqual(self.host.calculationHistory[0]["answer"], "2073600")
        field.setProperty("cursorPosition", len(field.property("text")))
        self.click("key+")
        self.assertEqual(field.property("text"), "2073600+")
        self.assertEqual(self.item("result").property("text"), "—")
        self.click("openCalculationHistory")
        self.assertEqual(self.item("historyResult0").property("text"), "= 2,073,600")
        self.click("historyCopy0")
        self.assertEqual(self.app.clipboard().text(), "2073600")
        self.click("historyAnswer0")
        QTest.qWait(150)
        self.assertEqual(field.property("text"), "2073600")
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

    def test_calculator_history_clear_approval_cannot_delete_new_records(self):
        from PySide6.QtCore import QObject, QMetaObject
        self.load("calculator")
        field = self.item("expression")
        field.setProperty("text", "7*6")
        self.host.evaluateCalculator()
        self.click("openCalculationHistory")
        self.click("clearCalculationHistory")
        confirm = self.window.findChild(QObject, "historyClearConfirmation")
        self.assertIsNotNone(confirm)
        self.assertTrue(confirm.property("confirmationEnabled"))
        self.assertIn("1개", confirm.property("message"))
        field.setProperty("text", "3+8")
        self.host.evaluateCalculator()
        QTest.qWait(30)
        self.assertEqual(len(self.host.calculationHistory), 2)
        self.assertFalse(confirm.property("confirmationEnabled"))
        self.assertIn("기록이 바뀌었습니다", confirm.property("message"))
        # Even a direct native accept must not bypass the final guard.
        self.assertTrue(QMetaObject.invokeMethod(confirm, "accept"))
        QTest.qWait(150)
        self.assertEqual(len(self.host.calculationHistory), 2)
        self.assertIn("기록이 바뀌었습니다", self.item("historyClearFeedback").property("text"))
        self.click("clearCalculationHistory")
        self.assertTrue(confirm.property("confirmationEnabled"))
        self.assertIn("2개", confirm.property("message"))
        self.click("confirmButton")
        self.assertEqual(self.host.calculationHistory, [])
        self.assertFalse(self.warnings, self.warnings)

    def test_calculator_history_search_and_keyboard_result_copy(self):
        self.load("calculator")
        self.window.resize(600, 700)
        field = self.item("expression")
        for value in ("7*6", "1,920 × 1,080", "3+2"):
            field.setProperty("text", value)
            self.host.evaluateCalculator()
        before = self.host.calculationHistory
        field.forceActiveFocus()
        QTest.keyClick(self.window, Qt.Key.Key_C,
                       Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
        self.assertEqual(self.app.clipboard().text(), "5")
        self.shortcut(Qt.Key.Key_H)
        QTest.qWait(80)
        search = self.item("historySearchField")
        self.assertTrue(search.hasActiveFocus())
        self.app.clipboard().setText("2,073,600")
        self.shortcut(Qt.Key.Key_V)
        QTest.qWait(80)
        self.assertIn("1/3", self.item("historyCount").property("text"))
        self.assertEqual(self.item("historyResult0").property("text"), "= 2,073,600")
        # A query must not reorder or mutate the actual history.
        self.assertEqual(self.host.calculationHistory, before)
        self.click("historyCopy0")
        self.assertEqual(self.app.clipboard().text(), "2073600")
        self.assertEqual(field.property("text"), "3+2")
        search.forceActiveFocus()
        search.setProperty("text", "no match")
        QTest.qWait(80)
        self.assertIn("0/3", self.item("historyCount").property("text"))
        self.click("clearHistorySearch")
        self.assertTrue(search.hasActiveFocus())
        self.assertIn("3/3", self.item("historyCount").property("text"))
        self.app.clipboard().setText("7*6")
        self.shortcut(Qt.Key.Key_V)
        QTest.qWait(80)
        QTest.keyClick(self.window, Qt.Key.Key_Return)
        QTest.qWait(30)
        self.assertTrue(self.item("historyExpression0").hasActiveFocus())
        QTest.keyClick(self.window, Qt.Key.Key_Return)
        QTest.qWait(150)
        self.assertEqual(field.property("text"), "7*6")
        self.assertTrue(field.hasActiveFocus())
        self.assertEqual(self.host.calculationHistory, before)
        self.shortcut(Qt.Key.Key_H)
        QTest.qWait(80)
        self.assertEqual(self.item("historySearchField").property("text"), "")
        self.click("closeCalculationHistory")
        QTest.qWait(150)
        self.assertTrue(field.hasActiveFocus())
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
            self.assertEqual(result["value"], {"added": 1, "skipped": 0, "conflicts": 0})
            self.assertEqual(self.host.readNote(imported["id"])["value"], imported)
            self.assertEqual(self.host.readNote(first["id"])["value"]["body"], "old")
            self.assertEqual(body.property("text"), "unsaved draft")
            self.assertTrue(self.window.property("dirty"))
            self.assertEqual(self.window.property("noteId"), first["id"])
            from PySide6.QtCore import QMetaObject, Q_ARG
            self.assertTrue(QMetaObject.invokeMethod(self.window, "importBackup",
                            Q_ARG("QVariant", QUrl.fromLocalFile(str(backup)))))
            same_status = self.window.property("statusText")
            self.assertIn("동일 1개", same_status)
            other.save(imported["id"], imported["revision"], "restored", "divergent content")
            conflict_backup = Path(self.notes_temp.name) / "conflict.json"
            export_notes(other, conflict_backup)
            self.assertTrue(QMetaObject.invokeMethod(self.window, "importBackup",
                            Q_ARG("QVariant", QUrl.fromLocalFile(str(conflict_backup)))))
            self.assertNotEqual(self.window.property("statusText"), same_status)
            self.assertIn("다른 1개", self.window.property("statusText"))
            self.assertEqual(self.host.readNote(imported["id"])["value"], imported)
            self.assertIs(body, self.item("noteBody"))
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

    def test_notes_close_waits_for_preedit_and_revalidates_discard(self):
        from PySide6.QtGui import QInputMethodEvent
        from PySide6.QtCore import QObject
        self.load("notes")
        self.window.resize(840, 620)
        self.click("newNote")
        title = self.item("noteTitle")
        body = self.item("noteBody")
        title.setProperty("text", "초안")
        body.setProperty("text", "보존할 본문")
        self.assertTrue(self.host.checkpointDraft(title.property("text"), body.property("text"))["ok"])
        dialog = self.window.findChild(QObject, "notesCloseDialog")
        self.assertIsNotNone(dialog)
        for field in (title, body):
            field.forceActiveFocus()
            QGuiApplication.sendEvent(field, QInputMethodEvent("한", []))
            self.assertTrue(field.property("inputMethodComposing"))
            self.assertFalse(self.window.close())
            self.assertFalse(dialog.property("visible"))
            self.assertTrue(field.property("inputMethodComposing"))
            self.assertEqual(self.host._draft.snapshot["body"], "보존할 본문")
            QGuiApplication.sendEvent(field, QInputMethodEvent())
            self.assertFalse(field.property("inputMethodComposing"))

        self.assertFalse(self.window.close())
        QTest.qWait(100)
        self.assertTrue(dialog.property("confirmationEnabled"))
        body.setProperty("text", "승인 이후 변경")
        QTest.qWait(30)
        self.assertFalse(dialog.property("confirmationEnabled"))
        self.assertFalse(self.item("confirmButton").isEnabled())
        self.assertFalse(self.window.close())
        self.assertFalse(dialog.property("confirmationEnabled"))
        self.click("cancelButton")
        QTest.qWait(100)
        self.assertTrue(self.window.isVisible())
        self.assertEqual(body.property("text"), "승인 이후 변경")
        self.assertTrue(self.window.property("dirty"))
        self.assertFalse(self.window.close())
        QTest.qWait(100)
        self.assertTrue(dialog.property("confirmationEnabled"))
        self.click("confirmButton")
        QTest.qWait(100)
        self.assertFalse(self.window.isVisible())
        self.assertFalse(self.window.property("closeConfirmed"))
        self.assertIsNone(self.host._draft.snapshot)
        # Reopening the same window must not inherit a consumed approval.
        self.window.show()
        QTest.qWait(50)
        self.assertFalse(self.window.close())
        QTest.qWait(100)
        self.assertTrue(dialog.property("confirmationEnabled"))
        self.click("confirmButton")
        QTest.qWait(100)
        self.assertFalse(self.window.isVisible())
        self.assertFalse(self.warnings, self.warnings)

    def test_notes_replaced_recovery_lock_reports_uncertain_state(self):
        self.load("notes")
        self.assertTrue(self.host.checkpointDraft("keep", "original")["ok"])
        lock = self.host._draft.lock_path
        lock.rename(lock.with_name("retired.lock"))
        lock.touch(mode=0o600)
        result = self.host.checkpointDraft("new", "unsaved")
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"], self.host.draftStatus)
        self.assertIn("초안 상태를 확인하지 못했습니다", self.host.draftStatus)
        self.assertNotIn("이전 복구본은 유지됩니다", self.host.draftStatus)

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
        QTest.keyClick(self.window, Qt.Key.Key_F3)
        QTest.qWait(30)
        self.assertEqual(body.property("selectionStart"), 7)
        QTest.keyClick(self.window, Qt.Key.Key_F3)
        QTest.qWait(30)
        self.assertEqual(body.property("selectionStart"), 2)
        QTest.keyClick(self.window, Qt.Key.Key_F3, Qt.KeyboardModifier.ShiftModifier)
        QTest.qWait(30)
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

    def test_notes_long_path_and_search_reveal_preserve_editor_and_query_focus(self):
        self.load("notes")
        self.window.resize(340, 580)
        self.click("newNote")
        body = self.item("noteBody")
        source = "/work/" + "unbroken_filename_" * 30 + ".blend\n" + "첫 번째 줄\n" * 65 + "마지막표식"
        body.setProperty("text", source)
        QTest.qWait(80)
        self.assertLessEqual(body.property("contentWidth"), body.width() + 1)
        self.assertGreater(body.property("contentHeight"), body.height() * 0.5)
        self.click("openBodySearch")
        query = self.item("bodySearchField")
        query.forceActiveFocus()
        query.setProperty("text", "마지막표식")
        viewport = self.item("noteEditorViewport").property("contentItem")
        for _ in range(100):
            QTest.qWait(10)
            if viewport.property("contentY") > viewport.property("originY") + 10:
                break
        self.assertGreater(viewport.property("contentY"), viewport.property("originY") + 10)
        self.assertEqual(body.property("selectedText"), "마지막표식")
        self.assertTrue(query.hasActiveFocus())
        self.assertIs(body, self.item("noteBody"))
        self.assertEqual(body.property("text"), source)
        query.setProperty("text", "unbroken_filename_")
        QTest.qWait(100)
        self.assertLess(viewport.property("contentY"), viewport.property("originY") + 100)
        self.assertTrue(query.hasActiveFocus())
        self.assertFalse(self.warnings, self.warnings)

    def test_notes_body_search_resumes_from_editor_caret(self):
        self.load("notes")
        self.click("newNote")
        body = self.item("noteBody")
        source = "😀한글\n😀한글\nx\n한글\n한글"
        body.setProperty("text", source)
        self.click("openBodySearch")
        query = self.item("bodySearchField")
        query.setProperty("text", "한글")
        self.assertEqual(body.property("selectionStart"), 2)
        body.forceActiveFocus()
        body.setProperty("cursorPosition", 10)
        QTest.keyClick(self.window, Qt.Key.Key_F3)
        QTest.qWait(30)
        self.assertEqual(body.property("selectionStart"), 12)
        body.setProperty("cursorPosition", 10)
        QTest.keyClick(self.window, Qt.Key.Key_F3, Qt.KeyboardModifier.ShiftModifier)
        QTest.qWait(30)
        self.assertEqual(body.property("selectionStart"), 7)
        body.setProperty("cursorPosition", 13)
        self.click("nextBodyMatch")
        self.assertEqual(body.property("selectionStart"), 12)
        self.click("nextBodyMatch")
        self.assertEqual(body.property("selectionStart"), 15)
        self.assertEqual(body.property("text"), source)
        self.assertFalse(self.warnings, self.warnings)

    def test_notes_body_replace_is_literal_bounded_and_unsaved(self):
        self.load("notes")
        self.click("newNote")
        body = self.item("noteBody")
        body.setProperty("text", "😀old\nold old")
        self.app.clipboard().setText("unchanged")
        self.shortcut(Qt.Key.Key_H)
        self.assertTrue(self.window.property("bodySearchOpen"))
        self.assertTrue(self.window.property("replaceOpen"))
        query = self.item("bodySearchField")
        self.assertTrue(query.property("activeFocus"))
        for key in (Qt.Key.Key_O, Qt.Key.Key_L, Qt.Key.Key_D):
            QTest.keyClick(self.window, key)
        QTest.qWait(30)
        self.assertEqual(query.property("text"), "old")
        self.shortcut(Qt.Key.Key_H)
        field = self.item("bodyReplaceField")
        self.assertTrue(field.property("activeFocus"))
        self.assertEqual(query.property("text"), "old")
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
        body.setProperty("text", "😀foo FOO FoO")
        self.click("openBodySearch")
        query.setProperty("text", "foo")
        self.click("toggleBodyReplace")
        self.click("bodyIgnoreCase")
        self.assertTrue(self.window.property("bodyIgnoreCase"))
        self.assertEqual(body.property("selectionStart"), 2)
        self.assertIn("3개", self.item("bodySearchStatus").property("text"))
        field.setProperty("text", "foo")
        self.assertFalse(self.item("replaceBodyCurrent").isEnabled())
        self.click("nextBodyMatch")
        self.assertEqual(body.property("selectedText"), "FOO")
        self.assertTrue(self.item("replaceBodyCurrent").isEnabled())
        self.click("replaceBodyAll")
        self.click("confirmButton")
        self.assertEqual(body.property("text"), "😀foo foo foo")
        self.click("closeBodySearch")
        self.assertFalse(self.window.property("bodyIgnoreCase"))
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
            self.assertIsNotNone(self.host._palette_resolver, "QML imports must be resolved in QJSEngine")
            self.assertEqual(theme["paletteSource"], "shared")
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

    def test_initial_shell_snapshot_is_reused_only_for_matching_inputs(self):
        from unittest.mock import patch
        from apps.native.core import shell_preferences
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            initial = dict(schemaVersion=5, flavour="Mint", appearanceMode="light",
                           fontChoice="system", graphicsQuality="detail", graphicsOnBattery=True)
            path.write_text(json.dumps(initial), encoding="utf-8")
            prefs = shell_preferences(path, strict=True)
            with patch("apps.native.host.on_battery", return_value=False) as battery:
                host = make_host("gallery", prime_shell_snapshot=True, **prefs)
                try:
                    self.assertIsNotNone(host._last_shell_key)
                    before = host.theme
                    with patch.object(host, "_snapshot", wraps=host._snapshot) as build:
                        host.follow_shell(path)
                        self.assertEqual(build.call_count, 0)
                        self.assertEqual(host.theme, before)
                        battery.return_value = True
                        host.reload_shell()
                        self.assertEqual(build.call_count, 1)
                        self.assertEqual(host.theme["effectiveGraphicsQuality"], "simple")
                        path.write_text(json.dumps({**initial, "appearanceMode": "dark"}), encoding="utf-8")
                        host.reload_shell()
                        self.assertEqual(build.call_count, 2)
                        self.assertTrue(host.theme["dark"])
                finally:
                    dispose_native_host(host)

            host = make_host("gallery", prime_shell_snapshot=True, **prefs)
            try:
                self.assertTrue(host.selectTheme("Cream", False, 16, False))
                self.assertIsNone(host._last_shell_key)
                with patch.object(host, "_snapshot", wraps=host._snapshot) as build:
                    host.follow_shell(path)
                    self.assertEqual(build.call_count, 1)
                    self.assertEqual(host.theme["flavour"], "Mint")
                    self.assertTrue(host.theme["dark"])
            finally:
                dispose_native_host(host)

    def test_startup_theme_primes_only_matching_complete_shell_projection(self):
        from unittest.mock import patch
        from apps.native.core import shell_preferences
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            initial = dict(schemaVersion=5, flavour="Mint", appearanceMode="light",
                           reducedMotion=False, fontChoice="system", graphicsQuality="detail",
                           graphicsOnBattery=True, material="jelly")
            path.write_text(json.dumps(initial), encoding="utf-8")
            prefs = shell_preferences(path, strict=True)
            with patch("apps.native.host.on_battery", return_value=False) as battery:
                host = make_host("gallery", prime_shell_snapshot=True, **prefs)
                try:
                    before = host.theme
                    self.assertEqual(before["paletteSource"], "shared")
                    self.assertTrue(before["motionAvailable"])
                    self.assertIsNotNone(host._last_shell_key)
                    with patch.object(host, "_snapshot", wraps=host._snapshot) as build:
                        host.follow_shell(path)
                        self.assertEqual(build.call_count, 0)
                        self.assertEqual(host.theme, before)
                        battery.return_value = True
                        host.reload_shell()
                        self.assertEqual(build.call_count, 1)
                        self.assertEqual(host.theme["effectiveGraphicsQuality"], "simple")
                        path.write_text(json.dumps({**initial, "appearanceMode": "dark"}), encoding="utf-8")
                        host.reload_shell()
                        self.assertEqual(build.call_count, 2)
                        self.assertTrue(host.theme["dark"])
                finally:
                    dispose_native_host(host)
                battery.return_value = False
                path.write_text(json.dumps(initial), encoding="utf-8")
                host = make_host("gallery", prime_shell_snapshot=True, **prefs)
                try:
                    self.assertTrue(host.selectTheme("Cream", False, 24, True))
                    self.assertIsNone(host._last_shell_key)
                    host.follow_shell(path)
                    self.assertEqual(host.theme["flavour"], "Mint")
                finally:
                    dispose_native_host(host)

    def test_shell_theme_projection_skips_private_writes_but_not_external_inputs(self):
        from unittest.mock import patch
        self.load("gallery")
        field = self.item("sampleField")
        field.setProperty("text", "편집 중")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            initial = dict(schemaVersion=5, flavour="Mint", appearanceMode="light",
                           graphicsQuality="detail", graphicsOnBattery=True, material="jelly")
            path.write_text(json.dumps(initial), encoding="utf-8")
            with patch("apps.native.host.on_battery", return_value=False) as battery:
                self.host.follow_shell(path)
                self.assertEqual(self.host.theme["effectiveGraphicsQuality"], "detail")
                with patch.object(self.host, "_snapshot", wraps=self.host._snapshot) as build:
                    for index in range(30):
                        path.write_text(json.dumps({**initial, "memo": str(index),
                                                    "tasks": [{"id": "private", "text": str(index)}]}), encoding="utf-8")
                        self.host.reload_shell()
                    self.assertEqual(build.call_count, 0, "private-only settings never resolve the theme")
                    battery.return_value = True
                    self.host.reload_shell()
                    self.assertEqual(build.call_count, 1)
                    self.assertEqual(self.host.theme["effectiveGraphicsQuality"], "simple")
                    self.host.reload_shell()
                    self.assertEqual(build.call_count, 1)
                    path.write_text(json.dumps({**initial, "appearanceMode": "dark",
                        "surfaceMaterials": {"panel": "porcelain", "widget": "knit", "control": "honey"}}), encoding="utf-8")
                    self.host.reload_shell()
                    self.assertEqual(build.call_count, 2)
                    self.assertTrue(self.host.theme["dark"])
                    self.assertEqual(self.host.theme["paletteSource"], "shared")
                    self.assertEqual(self.host.theme["panelMaterial"], "porcelain")
                    self.assertEqual(self.host.theme["cardMaterial"], "knit")
                    self.assertEqual(self.host.theme["controlMaterial"], "honey")
                    path.write_text("{", encoding="utf-8")
                    self.host.reload_shell()
                    self.assertEqual(build.call_count, 2)
                    self.assertEqual(field.property("text"), "편집 중")
        self.assertFalse(self.warnings, self.warnings)

    def test_button_geometry_respects_padding_and_large_text(self):
        self.load("gallery", appearance_settings={"textScale": 1.3})
        self.window.resize(640, 950)
        QTest.qWait(50)
        button = self.item("paletteMint")
        label = button.property("contentItem")
        # Explicit asymmetric padding must be included in the natural size.
        for name, value in (("leftPadding", 20), ("rightPadding", 16),
                            ("topPadding", 24), ("bottomPadding", 20)):
            self.assertTrue(button.setProperty(name, value))
        QTest.qWait(50)
        self.assertAlmostEqual(button.property("implicitWidth"),
                               max(48, label.property("implicitWidth") + 36), delta=1)
        self.assertAlmostEqual(button.property("implicitHeight"),
                               max(48, label.property("implicitHeight") + 44), delta=1)
        self.assertGreaterEqual(button.height() + 1, label.property("implicitHeight") + 44)
        self.assertGreaterEqual(button.width(), 48)
        self.assertGreaterEqual(label.height() + 1, label.property("implicitHeight"))
        self.click("paletteMint")
        self.assertEqual(self.host.theme["flavour"], "Mint")
        self.assertFalse(self.warnings, self.warnings)

    def test_tab_hover_feedback_and_padding_preserve_activation(self):
        self.load("gallery", appearance_settings={"textScale": 1.3})
        self.window.resize(640, 950)
        QTest.qWait(50)
        tab = self.item("tabDialogs")
        self.assertFalse(tab.property("checked"))
        self.assertTrue(tab.property("hoverEnabled"))
        self.assertTrue(tab.setProperty("topPadding", 24))
        self.assertTrue(tab.setProperty("bottomPadding", 20))
        QTest.qWait(50)
        label = tab.property("contentItem")
        self.assertGreaterEqual(tab.property("implicitHeight") + 1,
                                label.property("implicitHeight") + 44)
        point = tab.mapToScene(tab.boundingRect().center())
        QTest.mouseMove(self.window, QPoint(round(point.x()), round(point.y())))
        QTest.qWait(50)
        self.assertTrue(tab.property("hovered"))
        self.assertEqual(tab.property("background").property("color").name().upper(),
                         self.host.theme["tint"].upper())
        self.assertFalse(tab.property("checked"))
        tab.forceActiveFocus()
        QTest.keyClick(self.window, Qt.Key.Key_Return)
        self.assertTrue(tab.property("checked"))
        self.assertFalse(self.warnings, self.warnings)

    def test_switch_wraps_label_and_preserves_track_and_keyboard(self):
        self.load("gallery", appearance_settings={"textScale": 1.3})
        switch = self.item("sampleSwitch")
        label = switch.property("contentItem")
        track = switch.property("indicator")
        long_label = "파일을 열 때 이전에 사용한 폴더를 기억하고 자동으로 복원합니다"
        switch.setProperty("text", long_label)
        QTest.qWait(100)
        self.assertEqual(label.property("text"), long_label)
        self.assertGreater(label.property("lineCount"), 1)
        self.assertGreater(switch.height(), 48)
        self.assertGreaterEqual(label.height() + 1, label.property("contentHeight"))
        self.assertFalse(label.property("truncated"))
        self.assertGreaterEqual(switch.property("minimumControlWidth"), 120)
        self.assertGreaterEqual(track.x(), 0)
        self.assertLessEqual(track.x() + track.width(), switch.width())
        self.assertGreaterEqual(track.y(), 0)
        self.assertLessEqual(track.y() + track.height(), switch.height())
        switch.forceActiveFocus()
        QTest.keyClick(self.window, Qt.Key.Key_Return)
        self.assertTrue(switch.property("checked"))
        self.window.resize(720, 700)
        QTest.qWait(100)
        self.assertTrue(switch.property("checked"))
        self.assertTrue(switch.hasActiveFocus())
        self.assertEqual(label.property("text"), long_label)
        self.assertLessEqual(track.x() + track.width(), switch.width())
        # Even a label-free switch needs its entire 48px track and padding.
        switch.setProperty("text", "")
        QTest.qWait(30)
        self.assertGreaterEqual(switch.property("minimumControlWidth"), 64)
        self.assertGreaterEqual(switch.property("implicitWidth"), track.width() + 16)
        QTest.keyClick(self.window, Qt.Key.Key_Space)
        self.assertFalse(switch.property("checked"))
        self.assertFalse(self.warnings, self.warnings)

    def test_switch_constrained_visual_track_and_nominal_minimum(self):
        self.load("gallery")
        switch = self.item("sampleSwitch")
        track = switch.property("indicator")
        thumb = self.item("switchThumb")
        # An explicit width bypasses Layout.minimumWidth, as during an
        # intermediate host resize. Use the actual geometry on each update.
        original_width = switch.width()
        switch.setProperty("text", "")
        for width in (48, 32, 24, 64):
            switch.setWidth(width)
            for checked in (False, True):
                switch.setProperty("checked", checked)
                self.assertGreaterEqual(track.x(), -0.01)
                self.assertLessEqual(track.x() + track.width(), switch.width() + 0.01)
                self.assertLessEqual(thumb.x() + thumb.width(), track.width() + 0.01)
                self.assertLessEqual(thumb.height(), track.height() + 0.01)
                self.assertGreaterEqual(switch.property("minimumControlWidth"), 64)
        switch.setWidth(original_width)
        self.assertEqual(track.width(), 48)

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
        self.assertLess(thumb.height(), 20)
        from math import pi
        w, h = max(thumb.width(), thumb.height()), min(thumb.width(), thumb.height())
        self.assertAlmostEqual((w-h)*h + pi*h*h/4, 100*pi, delta=0.01)
        self.assertAlmostEqual(thumb.y() + thumb.height()/2, 14, delta=0.01)
        self.assertGreaterEqual(thumb.x(), 4)
        self.assertLessEqual(thumb.x() + thumb.width(), 44)
        QTest.mouseRelease(self.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, switch_pos)
        QTest.qWait(settle + 100)
        for _ in range(200):
            if switch.property("paintedPosition") == switch.property("visualPosition"):
                break
            QTest.qWait(10)
        self.assertEqual(switch.property("paintedPosition"), switch.property("visualPosition"))
        self.assertEqual(thumb.width(), 20)
        self.assertAlmostEqual(thumb.height(), 20, delta=0.001)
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

    def test_switch_external_transition_stretches_and_cancels(self):
        from math import pi
        self.load("gallery", reduced_motion=False,
                  motion_settings={"motionDessert": "marshmallow", "speed": 0.5},
                  appearance_settings={"graphicsQuality": "detail", "graphicsOnBattery": False,
                                       "glossStrength": 60, "textureStrength": 45})
        switch = self.item("sampleSwitch")
        thumb = self.item("switchThumb")
        track = switch.property("indicator")
        self.assertFalse(switch.property("checked"))
        self.assertTrue(track.property("richTrack"))
        bounds = (switch.x(), switch.y(), switch.width(), switch.height())
        switch.setProperty("checked", True)
        saw_stretch = False
        for _ in range(180):
            QTest.qWait(8)
            phase = switch.property("paintedPosition")
            w, h = thumb.width(), thumb.height()
            self.assertGreaterEqual(thumb.x(), 4 - .001)
            self.assertLessEqual(thumb.x() + w, 44 + .001)
            self.assertAlmostEqual(w*h-(4-pi)*min(w,h)**2/4, 100*pi, delta=.01)
            if .1 < phase < .9 and w > 20.05:
                saw_stretch = True
                break
        self.assertTrue(saw_stretch, "external transition must deform without a held pointer")
        self.assertFalse(switch.property("pressed"))
        switch.setProperty("checked", False)
        for _ in range(200):
            QTest.qWait(10)
            if switch.property("paintedPosition") == 0:
                break
        self.assertEqual(switch.property("paintedPosition"), 0)
        self.assertAlmostEqual(thumb.width(), 20, delta=.001)
        self.assertEqual((switch.x(), switch.y(), switch.width(), switch.height()), bounds)
        switch.setProperty("checked", True)
        QTest.qWait(32)
        self.assertTrue(self.host.selectTheme("Mint", False, 16, True))
        self.assertEqual(switch.property("paintedPosition"), 1)
        self.assertAlmostEqual(thumb.width(), 20, delta=.001)
        QTest.qWait(80)
        self.assertAlmostEqual(thumb.width(), 20, delta=.001)
        switch.setProperty("enabled", False)
        self.assertFalse(track.property("richTrack"))
        self.assertFalse(self.warnings, self.warnings)

    def test_native_tabs_preserve_natural_labels_and_scroll_overflow(self):
        self.load("gallery")
        bar = self.item("galleryTabBar")
        first, second = self.item("tabControls"), self.item("tabDialogs")
        first.setProperty("text", "아주 긴 첫 번째 컨트롤 탭 " * 3)
        second.setProperty("text", "두 번째 긴 대화상자 탭 " * 3)
        QTest.qWait(50)
        self.assertGreaterEqual(first.width(), first.property("implicitWidth") - .01)
        self.assertGreaterEqual(second.width(), second.property("implicitWidth") - .01)
        self.assertGreater(bar.property("contentWidth"), bar.property("availableWidth"))
        second.forceActiveFocus()
        QTest.keyClick(self.window, Qt.Key.Key_Return)
        self.assertTrue(second.property("checked"))
        self.assertEqual(bar.property("currentIndex"), 1)
        first.setProperty("text", "첫째")
        second.setProperty("text", "둘째")
        QTest.qWait(50)
        self.assertAlmostEqual(first.width() + second.width() + bar.property("spacing"),
                               bar.property("availableWidth"), delta=1)
        self.assertEqual(bar.property("currentIndex"), 1)
        self.assertFalse(self.warnings, self.warnings)

    def test_control_radii_follow_shell_policy_and_live_tab_padding(self):
        self.load("gallery", radius=8)
        self.assertIsNotNone(self.host._palette_resolver, "shared design import must not disable the native palette")
        bar = self.item("galleryTabBar")
        controls = [self.item(name) for name in
                    ("sampleNormalButton", "sampleField", "sampleSwitch", "tabControls")]
        track = bar.property("background")
        for radius, override, expected, padding in ((8, -1, 8, 4), (14, -1, 10, 6),
                                                   (24, -1, 12, 4), (40, 8, 8, 6),
                                                   (12, 18, 18, 4), (24, 40, 40, 4)):
            with self.subTest(radius=radius, override=override, padding=padding):
                self.host._appearance_settings["surfaceRadii"] = {"control": override}
                self.assertTrue(self.host.selectTheme("Mint", False, radius, True))
                bar.setProperty("padding", padding)
                QTest.qWait(40)
                for control in controls:
                    face = control.property("background")
                    self.assertEqual(face.property("radius"), min(expected, face.width() / 2, face.height() / 2),
                                     control.objectName())
                    self.assertGreaterEqual(min(control.width(), control.height()), self.host.theme["target"])
                self.assertEqual(track.property("radius"), min(expected + padding, track.width() / 2, track.height() / 2))
                self.assertEqual(self.host.theme["surfaceRadii"]["control"], override)
                indicator = self.item("sampleSwitch").property("indicator")
                thumb = self.item("switchThumb")
                for circle in (indicator, thumb):
                    self.assertEqual(circle.property("radius"), min(circle.width(), circle.height()) / 2)
        self.assertFalse(self.warnings, self.warnings)

    def test_role_curvature_changes_faces_not_input_geometry(self):
        self.load("gallery", radius=24, appearance_settings={
            "surfaceRadii": {"widget": 36, "control": 8}, "surfaceMaterials": {"widget": "paper", "control": "jelly"}})
        button = self.item("sampleNormalButton")
        tab = self.item("tabDialogs")
        card = self.item("sampleRoleCard")
        face, tab_face = button.property("background"), tab.property("background")
        self.assertEqual(face.property("radius"), 8)
        self.assertEqual(tab_face.property("radius"), 8)
        self.assertEqual(card.property("radius"), min(36, card.width() / 2, card.height() / 2))
        bounds = (button.x(), button.y(), button.width(), button.height(),
                  tab.x(), tab.y(), tab.width(), tab.height())
        self.host._appearance_settings["surfaceRadii"] = {"widget": 12, "control": 18}
        self.assertTrue(self.host.selectTheme("Mint", False, 32, True))
        QTest.qWait(50)
        self.assertEqual(face.property("radius"), min(18, face.width() / 2, face.height() / 2))
        self.assertEqual(tab_face.property("radius"), min(18, tab_face.width() / 2, tab_face.height() / 2))
        self.assertEqual(card.property("radius"), min(12, card.width() / 2, card.height() / 2))
        self.assertEqual((button.x(), button.y(), button.width(), button.height(),
                          tab.x(), tab.y(), tab.width(), tab.height()), bounds)
        tab.forceActiveFocus()
        QTest.keyClick(self.window, Qt.Key.Key_Return)
        self.assertTrue(tab.property("checked"))
        self.assertEqual(self.host.theme["controlMaterial"], "jelly")
        self.assertEqual(self.host.theme["cardMaterial"], "paper")
        self.assertFalse(self.warnings, self.warnings)

    def test_tab_control_material_respects_roles_and_semantic_states(self):
        self.load("gallery", appearance_settings={
            "material": "milk", "surfaceMaterials": {"widget": "paper", "control": "marshmallow"},
            "graphicsQuality": "detail", "graphicsOnBattery": False,
            "glossStrength": 45, "textureStrength": 60,
            "decoration": "sparkles", "effectLayers": ["sugar"]})
        first, second = self.item("tabControls"), self.item("tabDialogs")
        selected, idle = first.property("background"), second.property("background")
        QTest.mouseMove(self.window, QPoint(1, 1))
        QTest.qWait(50)
        self.assertTrue(first.property("checked"))
        self.assertFalse(second.property("checked"))
        self.assertEqual(idle.property("material"), "marshmallow")
        self.assertEqual(idle.property("color").name().upper(), self.host.theme["controlSurface"].upper())
        self.assertFalse(idle.property("decorative"))
        self.assertFalse(idle.property("localBlurActive"))
        self.assertFalse(selected.property("finishActive"))
        self.assertTrue(selected.property("preserveContentColor"))
        self.assertEqual(selected.property("color").name().upper(), self.host.theme["accent"].upper())
        self.assertEqual(idle.property("finishActive"), idle.property("supported"))
        bounds = (second.x(), second.y(), second.width(), second.height())
        self.host._appearance_settings["surfaceMaterials"] = {"widget": "paper", "control": "jelly"}
        self.assertTrue(self.host.selectTheme("Mint", False, 16, True))
        QTest.qWait(50)
        self.assertEqual(idle.property("material"), "jelly")
        self.assertEqual(idle.property("color").name().upper(), self.host.theme["controlSurface"].upper())
        self.assertEqual(self.host.theme["cardMaterial"], "paper")
        self.assertEqual((second.x(), second.y(), second.width(), second.height()), bounds)
        point = second.mapToScene(second.boundingRect().center())
        QTest.mouseMove(self.window, QPoint(round(point.x()), round(point.y())))
        QTest.qWait(30)
        self.assertTrue(second.property("hovered"))
        self.assertTrue(idle.property("preserveContentColor"))
        self.assertFalse(idle.property("finishActive"))
        self.assertEqual(idle.property("color").name().upper(), self.host.theme["tint"].upper())
        second.forceActiveFocus()
        QTest.keyClick(self.window, Qt.Key.Key_Return)
        self.assertTrue(second.property("checked"))
        self.assertFalse(idle.property("finishActive"))
        self.host._appearance_settings.update(highContrast=True, reduceTransparency=True)
        self.assertTrue(self.host.selectTheme("Mint", False, 16, True))
        QTest.qWait(50)
        self.assertFalse(selected.property("supported"))
        self.assertFalse(idle.property("supported"))
        self.assertFalse(selected.property("finishActive"))
        self.assertFalse(idle.property("finishActive"))
        self.assertFalse(self.warnings, self.warnings)

    def test_tab_selection_seal_tracks_committed_choice_without_reflow(self):
        from PySide6.QtQuick import QQuickItem
        self.load("gallery", reduced_motion=False, motion_settings={"speed": 0.5})
        first = self.item("tabControls")
        second = self.item("tabDialogs")
        # Keep the background wrappers alive while inspecting their children.
        faces = (first.property("background"), second.property("background"))
        a, b = (face.findChild(QQuickItem, "mallowTabSeal") for face in faces)
        self.assertIsNotNone(a)
        self.assertIsNotNone(b)
        self.assertTrue(a.isVisible())
        self.assertFalse(b.isVisible())
        bounds = (second.x(), second.y(), second.width(), second.height())
        self.assertGreaterEqual(a.y(), first.height() - first.property("bottomPadding"))
        self.assertLessEqual(a.y() + a.height(), first.height())
        second.forceActiveFocus()
        QTest.keyClick(self.window, Qt.Key.Key_Return)
        self.assertTrue(second.property("checked"))
        self.assertTrue(b.isVisible())
        self.assertFalse(a.isVisible())
        self.assertEqual((second.x(), second.y(), second.width(), second.height()), bounds)
        self.assertEqual(b.property("color"), second.property("contentInk"))
        self.host._appearance_settings.update(highContrast=True)
        self.assertTrue(self.host.selectTheme("Mint", True, 16, True))
        self.assertTrue(b.isVisible())
        self.assertEqual(b.width(), 24)
        second.setProperty("enabled", False)
        self.assertTrue(b.isVisible())
        self.assertEqual(b.property("color"), second.property("contentInk"))
        self.assertFalse(self.warnings, self.warnings)

    def test_tactile_rim_preserves_input_and_obeys_accessibility(self):
        from PySide6.QtQuick import QQuickItem
        self.load("gallery", reduced_motion=False, motion_settings={"speed": 0.5},
                  appearance_settings={"graphicsQuality": "detail", "graphicsOnBattery": False,
                                       "glossStrength": 60, "textureStrength": 45})
        self.window.resize(560, 760)
        QTest.qWait(150)
        button = self.item("sampleNormalButton")
        face = button.property("background")
        rim = face.findChild(QQuickItem, "mallowTactileRim")
        self.assertIsNotNone(rim)
        primary = self.item("samplePrimaryButton").property("background")
        self.assertFalse(primary.findChild(QQuickItem, "mallowTactileRim").isVisible())
        origin = button.mapToScene(button.boundingRect().topLeft())
        size = (button.width(), button.height())
        point = button.mapToScene(button.boundingRect().center())
        pos = QPoint(round(point.x()), round(point.y()))
        QTest.mouseMove(self.window, pos)
        QTest.qWait(self.host.theme["pressMs"] + 80)
        self.assertTrue(button.property("hovered"))
        self.assertTrue(rim.isVisible())
        QTest.mousePress(self.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, pos)
        try:
            QTest.qWait(self.host.theme["pressMs"] + 80)
            self.assertTrue(button.property("down"))
            self.assertTrue(rim.isVisible())
            self.assertEqual(button.mapToScene(button.boundingRect().topLeft()), origin)
            self.assertEqual((button.width(), button.height()), size)
            self.assertTrue(self.host.selectTheme("Mint", False, 16, True))
            self.assertFalse(rim.isVisible())
            self.assertEqual(button.property("paintedScaleX"), 1)
            self.assertEqual(button.property("paintedScaleY"), 1)
        finally:
            QTest.mouseRelease(self.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, pos)
        self.assertFalse(button.property("down"))
        self.assertFalse(self.warnings, self.warnings)

    def test_native_release_retires_writers_when_motion_is_disabled(self):
        from PySide6.QtCore import QObject
        self.load("gallery", reduced_motion=False, motion_settings={"speed": 0.5})
        button = self.item("tabControls")
        motion = button.findChild(QObject, "mallowPressMotion")
        self.assertIsNotNone(motion)
        point = button.mapToScene(button.boundingRect().center())
        pos = QPoint(round(point.x()), round(point.y()))
        QTest.mousePress(self.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, pos)
        QTest.qWait(80)
        QTest.mouseRelease(self.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, pos)
        self.assertTrue(motion.property("clockRunning"))
        self.assertTrue(self.host.selectTheme("Mint", False, 16, True))
        self.assertFalse(motion.property("clockRunning"))
        self.assertFalse(motion.property("hoverClockRunning"))
        self.assertEqual(motion.property("progress"), 0)
        self.assertTrue(self.host.selectTheme("Mint", False, 16, False))
        self.assertEqual(motion.property("progress"), 0)
        self.assertEqual(button.property("paintedScaleX"), 1)
        self.assertEqual(button.property("paintedScaleY"), 1)
        self.assertFalse(self.warnings, self.warnings)

    def test_native_contact_rim_follows_real_press_without_moving_hit_plane(self):
        from PySide6.QtCore import QObject, QPointF
        from PySide6.QtQuick import QQuickItem
        self.load("gallery", reduced_motion=False, motion_settings={"speed": 0.5},
                  appearance_settings={"graphicsQuality": "detail", "graphicsOnBattery": False,
                                       "glossStrength": 60, "textureStrength": 45})
        self.window.resize(560, 760)
        QTest.qWait(150)
        button = self.item("sampleNormalButton")
        face = button.property("background")
        side = face.findChild(QQuickItem, "mallowSideContactRim")
        motion = button.findChild(QObject, "mallowPressMotion")
        self.assertIsNotNone(side)
        self.assertIsNotNone(motion)
        before = (button.x(), button.y(), button.width(), button.height())
        for fraction in (0.15, 0.85):
            p = button.mapToScene(QPointF(button.width() * fraction, button.height() / 2))
            at = QPoint(round(p.x()), round(p.y()))
            QTest.mousePress(self.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, at)
            try:
                QTest.qWait(self.host.theme["pressMs"] + 50)
                self.assertTrue(button.property("down"))
                self.assertTrue(side.isVisible())
                self.assertAlmostEqual(motion.property("contactPosition").x(), fraction, delta=.04)
                self.assertEqual((button.x(), button.y(), button.width(), button.height()), before)
            finally:
                QTest.mouseRelease(self.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, at)
            QTest.qWait(self.host.theme["releaseMs"] + 50)
        button.forceActiveFocus(Qt.FocusReason.TabFocusReason)
        QTest.keyPress(self.window, Qt.Key.Key_Space)
        try:
            QTest.qWait(self.host.theme["pressMs"] + 50)
            self.assertAlmostEqual(motion.property("contactPosition").x(), .5)
            self.assertFalse(side.isVisible())
        finally:
            QTest.keyRelease(self.window, Qt.Key.Key_Space)
        self.assertTrue(self.host.selectTheme("Mint", False, 16, True))
        self.assertFalse(side.isVisible())
        self.assertFalse(motion.property("rimAllowed"))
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

    def test_adaptive_pane_mirrors_without_rebuilding_a_draft(self):
        self.load("notes", reduced_motion=True)
        self.click("newNote")
        pane = self.item("mallowAdaptivePane")
        nav = self.item("mallowNavigationSlot")
        detail = self.item("mallowDetailSlot")
        editor = self.item("noteBody")
        editor.setProperty("text", "보존할 초안")
        editor.setProperty("cursorPosition", 2)
        self.window.resize(1000, 760)
        QTest.qWait(100)
        self.assertFalse(pane.property("compact"))
        self.assertTrue(nav.isEnabled() and detail.isEnabled())
        self.assertAlmostEqual(nav.x(), 0, delta=0.01)
        self.assertAlmostEqual(detail.x(), nav.width() + 12, delta=0.01)
        pane.setProperty("mirroredLayout", True)
        QTest.qWait(50)
        self.assertAlmostEqual(detail.x(), 0, delta=0.01)
        self.assertAlmostEqual(nav.x(), detail.width() + 12, delta=0.01)
        pane.setProperty("navigationWidth", 10000)
        QTest.qWait(50)
        self.assertGreaterEqual(detail.width(), 320)
        self.assertAlmostEqual(nav.width() + detail.width() + 12, pane.width(), delta=0.01)
        self.window.resize(500, 700)
        QTest.qWait(100)
        self.assertTrue(pane.property("compact"))
        self.assertFalse(nav.isEnabled())
        self.assertTrue(detail.isEnabled())
        self.assertIs(self.item("noteBody"), editor)
        self.assertEqual(editor.property("text"), "보존할 초안")
        self.assertEqual(editor.property("cursorPosition"), 2)

    def test_adaptive_pane_settles_old_motion_on_coordinate_system_change(self):
        from PySide6.QtCore import QObject
        self.load("notes", reduced_motion=False, motion_settings={"speed": 0.5})
        self.window.resize(500, 700)
        QTest.qWait(150)
        pane = self.item("mallowAdaptivePane")
        self.assertTrue(pane.property("compact"))
        self.click("newNote")
        editor = self.item("noteBody")
        editor.setProperty("text", "초안과 커서 보존")
        editor.setProperty("cursorPosition", 3)
        nav_motion = self.window.findChild(QObject, "adaptiveNavigationMotion")
        detail_motion = self.window.findChild(QObject, "adaptiveDetailMotion")
        self.assertIsNotNone(nav_motion)
        self.assertIsNotNone(detail_motion)
        # Start a genuine compact page transition independently of the
        # editor's editing and draft state.
        pane.setProperty("detailSelected", False)
        QTest.qWait(30)
        self.assertTrue(nav_motion.property("running") or detail_motion.property("running"))
        pane.setProperty("mirroredLayout", True)
        QTest.qWait(30)
        self.assertFalse(nav_motion.property("running") or detail_motion.property("running"))
        self.assertEqual(nav_motion.property("x"), 0)
        self.assertEqual(nav_motion.property("y"), 0)
        self.assertEqual(nav_motion.property("scale"), 1)
        self.assertFalse(pane.property("structureSettling"))
        pane.setProperty("detailSelected", True)
        QTest.qWait(30)
        self.assertTrue(nav_motion.property("running") or detail_motion.property("running"))
        self.window.resize(1000, 760)
        QTest.qWait(70)
        self.assertFalse(pane.property("compact"))
        self.assertFalse(nav_motion.property("running") or detail_motion.property("running"))
        for motion in (nav_motion, detail_motion):
            self.assertEqual(motion.property("x"), 0)
            self.assertEqual(motion.property("scale"), 1)
        self.assertIs(self.item("noteBody"), editor)
        self.assertEqual(editor.property("text"), "초안과 커서 보존")
        self.assertEqual(editor.property("cursorPosition"), 3)
        self.assertFalse(self.warnings, self.warnings)

    def test_notes_focus_mode_keeps_editor_and_compact_navigation(self):
        self.load("notes")
        self.window.resize(1200, 760)
        self.click("newNote")
        body = self.item("noteBody")
        self.item("noteTitle").setProperty("text", "작업")
        body.setProperty("text", "😀\n# 첫 번째\n본문\n## 두 번째")
        body.forceActiveFocus()
        QTest.keyClick(self.window, Qt.Key.Key_End, Qt.KeyboardModifier.ControlModifier)
        QTest.keyClick(self.window, Qt.Key.Key_Exclam)
        text = "😀\n# 첫 번째\n본문\n## 두 번째!"
        self.assertEqual(body.property("text"), text)
        cursor = body.property("cursorPosition")

        self.click("noteFocusMode")
        self.assertTrue(self.window.property("focusMode"))
        self.assertFalse(self.item("newNote").isVisible())
        pane = self.item("mallowAdaptivePane")
        nav = self.item("mallowNavigationSlot")
        detail = self.item("mallowDetailSlot")
        self.assertFalse(nav.isVisible() or nav.isEnabled())
        self.assertEqual(detail.x(), 0)
        self.assertEqual(detail.width(), pane.width())
        self.assertLessEqual(self.item("noteEditorViewport").width(), 840)
        pane.setProperty("mirroredLayout", True)
        self.assertEqual(detail.x(), 0)
        self.click("noteFocusMode")
        self.assertTrue(nav.isEnabled())
        self.assertAlmostEqual(nav.x(), detail.width() + 12, delta=0.01)
        self.click("noteFocusMode")
        self.assertFalse(nav.isEnabled())
        self.assertFalse(self.item("undoNoteBody").isVisible())
        self.assertTrue(body.hasActiveFocus())
        self.assertEqual(body.property("cursorPosition"), cursor)
        self.assertTrue(body.property("canUndo"))
        self.click("focusTools")
        self.click("undoNoteBody")
        self.assertEqual(body.property("text"), text[:-1])
        self.click("redoNoteBody")
        self.assertEqual(body.property("text"), text)

        self.window.resize(320, 700)
        QTest.qWait(100)
        self.assertTrue(body.isVisible())
        self.assertIs(self.item("noteBody"), body)
        self.click("openNoteOutline")
        self.click("outlineHeading1")
        QTest.qWait(75)
        self.assertEqual(body.property("selectedText"), "## 두 번째!")
        self.assertTrue(body.property("canUndo"))
        self.assertTrue(self.window.property("dirty"))
        self.shortcut(Qt.Key.Key_F)
        self.assertFalse(self.window.property("focusMode"))
        self.assertTrue(self.item("noteSearch").hasActiveFocus())
        self.assertFalse(detail.isEnabled())
        for _ in range(30):
            if not body.isVisible():
                break
            QTest.qWait(20)
        self.assertFalse(body.isVisible())
        self.click("resumeDraft")
        self.assertTrue(body.hasActiveFocus())
        self.assertEqual(body.property("selectedText"), "## 두 번째!")
        self.assertEqual(body.property("text"), text)
        QTest.keyClick(self.window, Qt.Key.Key_J,
                       Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
        self.assertTrue(self.window.property("focusMode"))
        QTest.keyClick(self.window, Qt.Key.Key_Escape)
        self.assertFalse(self.window.property("focusMode"))
        self.assertTrue(body.hasActiveFocus())
        self.assertEqual(body.property("selectedText"), "## 두 번째!")
        self.click("saveNote")
        self.assertFalse(self.window.property("dirty"))
        self.assertFalse(self.warnings, self.warnings)

    def test_notes_outline_keyboard_jump_scrolls_and_cancel_restores_preview(self):
        self.load("notes")
        self.click("newNote")
        body = self.item("noteBody")
        self.click("openNoteOutline")
        self.assertTrue(self.item("closeNoteOutline").hasActiveFocus())
        self.shortcut(Qt.Key.Key_F)
        self.assertTrue(self.item("closeNoteOutline").hasActiveFocus())
        QTest.keyClick(self.window, Qt.Key.Key_Escape)
        QTest.qWait(60)
        self.assertTrue(body.hasActiveFocus())
        text = "# 시작\n```\n# 코드\n```\n" + "원문\n" * 100 + "## 마지막 ##"
        body.setProperty("text", text)
        self.click("toggleNotePreview")
        self.click("openNoteOutline")
        outline = self.item("noteOutlineList")
        self.assertTrue(outline.hasActiveFocus())
        self.assertEqual(outline.property("count"), 2)
        QTest.keyClick(self.window, Qt.Key.Key_Escape)
        QTest.qWait(60)
        self.assertTrue(self.item("notePreview").hasActiveFocus())

        QTest.keyClick(self.window, Qt.Key.Key_O,
                       Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
        QTest.qWait(60)
        self.assertTrue(outline.hasActiveFocus())
        QTest.keyClick(self.window, Qt.Key.Key_Down)
        QTest.keyClick(self.window, Qt.Key.Key_Return)
        QTest.qWait(100)
        self.assertFalse(self.window.property("previewOpen"))
        self.assertTrue(body.hasActiveFocus())
        self.assertEqual(body.property("selectedText"), "## 마지막 ##")
        self.assertEqual(body.property("text"), text)
        viewport = self.item("noteEditorViewport").property("contentItem")
        self.assertGreater(viewport.property("contentY"), 0)
        self.assertTrue(self.window.property("dirty"))
        self.click("saveNote")
        self.assertFalse(self.warnings, self.warnings)

    def test_notes_outline_rejects_stale_source_and_keeps_replace_focus(self):
        from PySide6.QtGui import QInputMethodEvent

        self.load("notes")
        self.click("newNote")
        body = self.item("noteBody")
        body.setProperty("text", "# 본문\n본문")
        self.click("openBodySearch")
        search = self.item("bodySearchField")
        search.setProperty("text", "본문")
        self.click("toggleBodyReplace")
        replace = self.item("bodyReplaceField")
        replace.forceActiveFocus()
        QGuiApplication.sendEvent(replace, QInputMethodEvent("한", []))
        self.assertTrue(replace.property("inputMethodComposing"))
        self.assertFalse(self.item("openNoteOutline").isEnabled())
        self.assertFalse(self.item("noteFocusMode").isEnabled())
        QGuiApplication.sendEvent(replace, QInputMethodEvent())
        self.assertFalse(replace.property("inputMethodComposing"))
        self.click("noteFocusMode")
        self.assertTrue(replace.hasActiveFocus())
        self.click("openNoteOutline")
        body.setProperty("text", "# 바뀐 본문")
        self.click("outlineHeading0")
        QTest.qWait(70)
        self.assertTrue(replace.hasActiveFocus())
        self.assertTrue(self.window.property("replaceOpen"))
        self.assertTrue(self.window.property("bodySearchOpen"))
        self.assertEqual(search.property("text"), "본문")
        self.assertNotEqual(body.property("selectedText"), "# 바뀐 본문")
        self.assertEqual(body.property("text"), "# 바뀐 본문")
        self.click("saveNote")
        self.assertFalse(self.warnings, self.warnings)

    def test_notes_compact_navigation_restores_focus_and_draft(self):
        self.load("notes")
        self.click("newNote")
        title = self.item("noteTitle")
        editor = self.item("noteBody")
        title.setProperty("text", "작업")
        editor.setProperty("text", "abcd")
        editor.forceActiveFocus()
        editor.setProperty("cursorPosition", 2)
        QTest.keyClick(self.window, Qt.Key.Key_X)
        self.assertTrue(editor.property("canUndo"))
        self.assertTrue(self.window.property("dirty"))
        cursor = editor.property("cursorPosition")
        original = editor.property("text")
        back = self.item("backToNotes")
        back.forceActiveFocus()
        QTest.keyClick(self.window, Qt.Key.Key_Return)
        QTest.qWait(50)
        self.assertTrue(self.item("notesTab").hasActiveFocus())
        resume = self.item("resumeDraft")
        resume.forceActiveFocus()
        QTest.keyClick(self.window, Qt.Key.Key_Return)
        QTest.qWait(50)
        self.assertTrue(editor.hasActiveFocus())
        self.assertEqual(editor.property("text"), original)
        self.assertEqual(editor.property("cursorPosition"), cursor)
        self.assertTrue(editor.property("canUndo"))
        self.assertTrue(self.window.property("dirty"))
        self.click("saveNote")
        note_id = self.window.property("noteId")
        self.click("backToNotes")
        row = self.item("note_" + note_id)
        row.forceActiveFocus()
        QTest.keyClick(self.window, Qt.Key.Key_Return)
        QTest.qWait(50)
        self.assertTrue(editor.hasActiveFocus())
        self.assertEqual(editor.property("text"), original)
        self.assertEqual(self.window.property("noteId"), note_id)
        self.assertFalse(self.window.property("dirty"))
        self.assertFalse(self.warnings, self.warnings)

    def test_notes_compact_resume_keeps_preview_and_body_search(self):
        self.load("notes")
        self.click("newNote")
        editor = self.item("noteBody")
        editor.setProperty("text", "# 한글\n한글")
        self.click("toggleNotePreview")
        self.assertTrue(self.window.property("previewOpen"))
        self.click("backToNotes")
        self.click("resumeDraft")
        self.assertTrue(self.window.property("previewOpen"))
        self.assertTrue(self.item("notePreview").hasActiveFocus())
        self.click("toggleNotePreview")
        self.click("openBodySearch")
        search = self.item("bodySearchField")
        search.setProperty("text", "한글")
        self.assertTrue(self.window.property("bodySearchOpen"))
        self.click("backToNotes")
        self.click("resumeDraft")
        self.assertTrue(search.hasActiveFocus())
        self.assertEqual(search.property("text"), "한글")
        self.assertEqual(editor.property("text"), "# 한글\n한글")
        self.assertTrue(self.window.property("dirty"))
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

    def test_page_motion_hidden_changes_settle_without_replaying_on_restore(self):
        from PySide6.QtCore import QObject
        self.load("gallery", reduced_motion=False, motion_settings={"speed": 0.5})
        self.click("tabDialogs")
        motion = self.window.findChild(QObject, "galleryDialogsMotion")
        self.assertTrue(motion.property("running"))
        self.window.hide()
        self.assertFalse(motion.property("presentationActive"))
        self.assertFalse(motion.property("running"))
        self.assertEqual(motion.property("scale"), 1)
        self.assertEqual(motion.property("y"), 0)
        self.assertEqual(motion.property("opacity"), 1)
        # Logical navigation can continue while the native window is hidden.
        motion.setProperty("active", False)
        self.assertFalse(motion.property("running"))
        motion.setProperty("active", True)
        self.assertFalse(motion.property("running"))
        self.assertEqual(motion.property("scale"), 1)
        self.window.show()
        QTest.qWait(30)
        self.assertTrue(motion.property("presentationActive"))
        self.assertFalse(motion.property("running"))
        self.assertEqual(motion.property("scale"), 1)
        motion.setProperty("active", False)
        self.assertTrue(motion.property("running"), "a fresh visible change still animates")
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

    def test_native_finish_covers_the_window_during_and_after_resize(self):
        from PySide6.QtQuick import QQuickItem

        self.load("calculator", appearance_settings={
            "material": "pudding", "textureStrength": 100, "graphicsOnBattery": False})
        # Stay under the physical-pixel material budget through 2x scaling.
        self.window.resize(480, 460)
        QTest.qWait(200)
        bg = self.window.property("background")
        self.assertTrue(bg.property("finishActive"))
        finish = next(item for item in bg.findChildren(QQuickItem)
                      if item.property("rasterSize") is not None)

        def check_coverage():
            # The caramel band covers the entire top edge, above the controls.
            frame = self.window.grabWindow()
            self.assertFalse(frame.isNull())
            row = round(3 * frame.devicePixelRatio())
            base = bg.property("color")
            painted = sum(frame.pixelColor(x, row) != base for x in range(frame.width()))
            self.assertEqual(painted, frame.width())
            bounds = finish.mapRectToScene(finish.boundingRect())
            self.assertAlmostEqual(bounds.width(), bg.width(), delta=0.01)
            self.assertAlmostEqual(bounds.height(), bg.height(), delta=0.01)

        # Hold the previous raster, just as the resize throttle does, without
        # depending on the machine's paint time or racing its 90 ms timer.
        check_coverage()
        self.assertTrue(finish.setProperty("holdRaster", True))
        for width, height in ((320, 380), (540, 400)):
            self.window.resize(width, height)
            QTest.qWait(50)
            self.assertEqual(finish.property("rasterSize").width(), 480)
            check_coverage()
        self.assertTrue(finish.setProperty("holdRaster", False))
        QTest.qWait(50)
        self.assertEqual(finish.property("rasterSize").width(), 540)
        check_coverage()
        self.assertFalse(self.warnings, self.warnings)

    def test_native_material_only_allocates_contributing_channels(self):
        self.load("gallery", appearance_settings={"material": "glass", "graphicsQuality": "detail",
                  "graphicsOnBattery": False, "decoration": "none", "effectLayers": [],
                  "glossStrength": 0, "textureStrength": 0, "decorationStrength": 0, "effectStrength": 0})
        bg = self.window.property("background")
        self.assertTrue(bg.property("supported"))
        self.assertFalse(bg.property("finishActive"))
        self.assertFalse(bg.property("gpuActive"))
        self.host._appearance_settings["textureStrength"] = 45
        self.assertTrue(self.host.selectTheme("Mint", False, 16, True))
        QTest.qWait(40)
        self.assertTrue(bg.property("finishActive"))
        self.host._appearance_settings["textureStrength"] = 0
        self.assertTrue(self.host.selectTheme("Mint", False, 16, True))
        QTest.qWait(40)
        self.assertFalse(bg.property("finishActive"))
        self.host._appearance_settings.update(effectLayers=["sugar"], effectStrength=55)
        self.assertTrue(self.host.selectTheme("Mint", False, 16, True))
        QTest.qWait(40)
        self.assertTrue(bg.property("finishActive"))
        self.window.hide()
        QTest.qWait(40)
        self.assertFalse(bg.property("supported"))
        self.assertFalse(bg.property("finishActive"))
        self.window.show()
        QTest.qWait(80)
        self.assertTrue(bg.property("finishActive"))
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

    def test_input_boundaries_remain_visible_with_high_contrast(self):
        from PySide6.QtQml import QQmlProperty

        self.load("notes", reduced_motion=False, appearance_settings={
            "highContrast": True, "textScale": 1.3,
            "colorMode": "custom", "customTint": "#777777",
            "customAccent": "#888888"})
        self.click("newNote")
        title = self.item("noteTitle")
        editor = self.item("noteBody")
        title.setProperty("text", "읽을 수 있는 제목")
        editor.setProperty("text", "읽을 수 있는 본문")
        for dark in (False, True):
            self.assertTrue(self.host.selectTheme("Mint", dark, 16, False))
            QTest.qWait(30)
            for control, other in ((title, editor), (editor, title)):
                bg = control.property("background")
                border_color = QQmlProperty(bg, "border.color")
                border_width = QQmlProperty(bg, "border.width")
                other.forceActiveFocus()
                self.assertFalse(control.hasActiveFocus())
                self.assertEqual(border_color.read().name().upper(),
                                 self.host.theme["muted"].upper())
                self.assertEqual(border_width.read(), 2)
                self.assertGreaterEqual(contrast(border_color.read().name(),
                                                 bg.property("color").name()), 7)
                control.forceActiveFocus()
                self.assertTrue(control.hasActiveFocus())
                self.assertEqual(border_width.read(), 2)
                self.assertEqual(border_color.read().name().upper(),
                                 self.host.theme["accent"].upper())
                control.setProperty("enabled", False)
                self.assertEqual(control.property("color").name().upper(),
                                 self.host.theme["muted"].upper())
                self.assertEqual(border_color.read().name().upper(),
                                 self.host.theme["muted"].upper())
                control.setProperty("enabled", True)
                self.assertEqual(control.property("color").name().upper(),
                                 self.host.theme["ink"].upper())
            self.assertGreaterEqual(title.height() + 1, title.property("contentHeight")
                                    + title.property("topPadding") + title.property("bottomPadding"))
        # Read-only is not disabled: a preview remains readable/selectable.
        self.click("toggleNotePreview")
        preview = self.item("notePreview")
        self.assertTrue(preview.property("readOnly"))
        self.assertEqual(preview.property("color").name().upper(),
                         self.host.theme["ink"].upper())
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

    def test_long_confirmation_message_scrolls_without_hiding_actions(self):
        from PySide6.QtCore import QObject, QMetaObject
        self.load("gallery", reduced_motion=True, appearance_settings={"textScale": 1.3})
        self.window.resize(340, 440)
        self.click("tabDialogs")
        self.click("openConfirm")
        dialog = self.window.findChild(QObject, "galleryConfirmDialog")
        message = "변경 사항을 확인하세요. " * 140
        dialog.setProperty("message", message)
        QTest.qWait(80)
        view = self.item("mallowDialogMessageView")
        label = self.item("mallowDialogMessage")
        cancel = self.item("cancelButton")
        confirm = self.item("confirmButton")
        self.assertEqual(label.property("text"), message)
        self.assertGreater(view.property("contentHeight"), view.height())
        self.assertGreater(view.height(), 0)
        self.assertLessEqual(dialog.property("height"), self.window.height() - 32 + 1)
        for button in (cancel, confirm):
            top = button.mapToScene(button.boundingRect().topLeft())
            bottom = button.mapToScene(button.boundingRect().bottomRight())
            self.assertGreaterEqual(button.height(), 48)
            self.assertGreaterEqual(top.y(), 0)
            self.assertLessEqual(bottom.y(), self.window.height() + 1)
        self.assertTrue(cancel.property("activeFocus"))
        view.forceActiveFocus(Qt.FocusReason.TabFocusReason)
        QTest.keyClick(self.window, Qt.Key.Key_End)
        QTest.qWait(30)
        flick = view.property("contentItem")
        self.assertGreater(flick.property("contentY"), flick.property("originY"))
        QTest.keyClick(self.window, Qt.Key.Key_Home)
        QTest.qWait(30)
        self.assertAlmostEqual(flick.property("contentY"), flick.property("originY"), delta=1)
        QTest.keyClick(self.window, Qt.Key.Key_Escape)
        QTest.qWait(60)
        self.assertFalse(dialog.property("visible"))
        QMetaObject.invokeMethod(dialog, "open")
        QTest.qWait(60)
        self.assertTrue(cancel.property("activeFocus"))
        self.assertAlmostEqual(flick.property("contentY"), flick.property("originY"), delta=1)
        self.assertFalse(self.warnings, self.warnings)

    def test_confirmation_entrance_does_not_steal_explicit_focus_and_wraps_paths(self):
        from PySide6.QtCore import QObject, QMetaObject
        self.load("gallery", reduced_motion=False, motion_settings={"speed": 0.5})
        self.window.resize(340, 520)
        self.click("tabDialogs")
        QTest.qWait(1500)
        dialog = self.window.findChild(QObject, "galleryConfirmDialog")
        path = "/" + "unbroken_filename_" * 48 + ".blend"
        dialog.setProperty("message", path)
        self.assertTrue(QMetaObject.invokeMethod(dialog, "open"))
        QTest.qWait(20)
        self.assertTrue(dialog.property("presentationRunning"))
        view = self.item("mallowDialogMessageView")
        label = self.item("mallowDialogMessage")
        confirm = self.item("confirmButton")
        self.assertEqual(label.property("text"), path)
        self.assertGreater(label.property("lineCount"), 1)
        self.assertLessEqual(label.property("contentWidth"), label.width() + 1)
        self.assertGreater(view.property("contentHeight"), view.height())
        confirm.forceActiveFocus(Qt.FocusReason.TabFocusReason)
        self.assertTrue(confirm.hasActiveFocus())
        for _ in range(200):
            QTest.qWait(10)
            if dialog.property("opened"):
                break
        self.assertTrue(dialog.property("opened"))
        self.assertTrue(confirm.hasActiveFocus(), "paint completion must not override navigation")
        QTest.keyClick(self.window, Qt.Key.Key_Escape)
        for _ in range(200):
            QTest.qWait(10)
            if not dialog.property("visible"):
                break
        self.assertFalse(dialog.property("visible"))
        self.assertTrue(QMetaObject.invokeMethod(dialog, "open"))
        QTest.qWait(1500)
        self.assertTrue(self.item("cancelButton").hasActiveFocus(), "new session restores safe default")
        self.assertFalse(self.warnings, self.warnings)

    def test_confirmation_actions_reflow_without_losing_focus(self):
        from PySide6.QtCore import QObject
        self.load("gallery", appearance_settings={"textScale": 1.3})
        self.click("tabDialogs")
        self.click("openConfirm")
        dialog = self.window.findChild(QObject, "galleryConfirmDialog")
        dialog.setProperty("cancelText", "저장하지 않고 이동")
        dialog.setProperty("confirmationText", "변경 사항 저장하기")
        QTest.qWait(50)
        cancel = self.item("cancelButton")
        confirm = self.item("confirmButton")

        def verify_targets():
            for button in (cancel, confirm):
                self.assertGreaterEqual(button.width(), 48)
                self.assertGreaterEqual(button.height(), 48)
                self.assertGreaterEqual(button.width() + 1, button.property("implicitWidth"))

        # At narrow width the full labels do not fit side by side.
        self.assertGreater(confirm.y(), cancel.y())
        verify_targets()
        self.assertTrue(cancel.property("activeFocus"))
        self.window.resize(800, 700)
        QTest.qWait(50)
        self.assertAlmostEqual(confirm.y(), cancel.y(), delta=1)
        self.assertGreater(confirm.x(), cancel.x())
        verify_targets()
        self.assertTrue(cancel.property("activeFocus"))
        self.window.resize(320, 700)
        QTest.qWait(50)
        self.assertGreater(confirm.y(), cancel.y())
        self.assertTrue(cancel.property("activeFocus"))
        QTest.keyClick(self.window, Qt.Key.Key_Escape)
        QTest.qWait(50)
        self.assertEqual(self.window.property("statusText"), "취소했습니다.")
        self.assertTrue(self.item("openConfirm").property("activeFocus"))
        self.assertFalse(self.warnings, self.warnings)

    def test_native_glass_edge_items_exist_only_while_requested(self):
        from PySide6.QtQuick import QQuickItem

        self.load("gallery")
        button = self.item("sampleNormalButton")
        face = button.property("background")

        def edges():
            return (face.findChild(QQuickItem, "mallowSurfaceHairline"),
                    face.findChild(QQuickItem, "mallowSurfaceSpecularRim"))

        self.assertFalse(face.property("glassEdge"))
        self.assertEqual(edges(), (None, None))
        bounds = button.mapRectToScene(button.boundingRect())
        self.assertTrue(face.setProperty("glassEdge", True))
        edge, rim = edges()
        self.assertTrue(edge.isVisible() and rim.isVisible())
        self.assertFalse(edge.isEnabled() or rim.isEnabled())
        self.assertEqual(edge.boundingRect(), face.boundingRect())
        self.assertEqual(edge.property("radius"), face.property("radius"))
        self.assertEqual(button.mapRectToScene(button.boundingRect()), bounds)
        self.click("sampleNormalButton")
        self.assertEqual(self.window.property("statusText"), "일반 버튼을 눌렀습니다.")

        self.window.resize(700, 800)
        QTest.qWait(50)
        self.assertEqual(edge.boundingRect(), face.boundingRect())
        self.assertAlmostEqual(rim.width(), face.width() - 2 * max(2, face.property("radius") * 0.7))
        self.host._appearance_settings["highContrast"] = True
        self.assertTrue(self.host.selectTheme("Mint", True, 16, True))
        self.assertTrue(edge.isVisible())
        self.assertFalse(rim.isVisible())
        self.assertTrue(face.setProperty("glassEdge", False))
        QTest.qWait(30)
        self.assertEqual(edges(), (None, None))
        self.assertFalse(self.warnings, self.warnings)

    def test_frosted_card_and_tab_track_preserve_palette_channels(self):
        from PySide6.QtCore import QObject
        from PySide6.QtQml import QQmlProperty

        self.load("gallery")
        card = self.item("sampleField").parentItem().parentItem()
        track = self.item("galleryTabBar").property("background")
        self.assertTrue(card.property("glassEdge"))
        for dark in (False, True):
            for restricted in (False, True):
                with self.subTest(dark=dark, restricted=restricted):
                    self.host._appearance_settings.update(highContrast=restricted, reduceTransparency=restricted)
                    self.assertTrue(self.host.selectTheme("Mint", dark, 16, True))
                    QTest.qWait(30)
                    face = card.property("color")
                    self.assertEqual(face.name().upper(), self.host.theme["card"].upper())
                    self.assertAlmostEqual(face.alphaF(), 1 if restricted else 0.84, delta=0.005)
                    self.assertGreaterEqual(contrast(self.host.theme["ink"], face.name()), 7 if restricted else 4.5)
                    edge = QQmlProperty.read(track, "border.color")
                    self.assertEqual(edge.name().upper(), self.host.theme["ink"].upper())
                    expected_alpha = 1 if restricted else 0.14 if dark else 0.08
                    self.assertAlmostEqual(edge.alphaF(), expected_alpha, delta=0.005)
                    hairline = card.findChild(QObject, "mallowSurfaceHairline")
                    self.assertIsNotNone(hairline)
                    edge = QQmlProperty.read(hairline, "border.color")
                    expected_ink = self.host.theme["accent"] if restricted else "#FFFFFF" if dark else self.host.theme["ink"]
                    self.assertEqual(edge.name().upper(), expected_ink.upper())
                    self.assertAlmostEqual(edge.alphaF(), 1 if restricted else 0.10 if dark else 0.09, delta=0.005)
        self.assertFalse(self.warnings, self.warnings)

    def test_plain_button_paint_and_input_states(self):
        from PySide6.QtQml import QQmlProperty

        self.load("gallery", appearance_settings={"material": "pudding", "textureStrength": 100,
                                                 "graphicsOnBattery": False})
        self.window.resize(320, 800)
        QTest.qWait(50)
        button = self.item("samplePlainButton")
        face = button.property("background")
        self.item("sampleField").forceActiveFocus()
        QTest.mouseMove(self.window, QPoint(1, 1))
        self.assertGreaterEqual(button.width(), max(48, button.implicitWidth()))
        self.assertGreaterEqual(button.height(), 48)
        self.assertTrue(self.host.theme["materialEffectsAllowed"])
        self.assertTrue(face.property("preserveContentColor"))
        self.assertFalse(face.property("finishActive"))
        self.assertEqual(face.property("color").alpha(), 0)
        self.assertEqual(QQmlProperty.read(face, "border.width"), 0)
        center = button.mapToScene(button.boundingRect().center()).toPoint()
        QTest.mouseMove(self.window, center)
        QTest.qWait(40)
        self.assertTrue(button.property("hovered"))
        self.assertEqual(face.property("color").name().upper(), self.host.theme["tint"].upper())
        QTest.mousePress(self.window, Qt.LeftButton, Qt.NoModifier, center)
        self.assertTrue(button.property("down"))
        self.assertEqual(face.property("color").name().upper(), self.host.theme["pressed"].upper())
        self.assertEqual(button.property("paintedScale"), 1)
        QTest.mouseRelease(self.window, Qt.LeftButton, Qt.NoModifier, center)
        self.assertEqual(self.window.property("statusText"), "보조 버튼을 눌렀습니다.")
        QTest.mouseMove(self.window, QPoint(1, 1))
        self.item("sampleSwitch").forceActiveFocus()
        QTest.keyClick(self.window, Qt.Key.Key_Tab)
        self.assertTrue(button.property("visualFocus"))
        self.assertEqual(QQmlProperty.read(face, "border.width"), 2)
        self.item("sampleField").forceActiveFocus()
        button.setProperty("checked", True)
        self.assertEqual(QQmlProperty.read(face, "border.width"), 1)
        self.assertEqual(face.property("color").name().upper(), self.host.theme["tint"].upper())
        button.setProperty("checked", False)
        self.host._appearance_settings["highContrast"] = True
        self.assertTrue(self.host.selectTheme("Mint", True, 16, True))
        self.assertEqual(face.property("color").alpha(), 255)
        self.assertGreaterEqual(QQmlProperty.read(face, "border.width"), 1)
        self.assertGreaterEqual(contrast(button.property("contentInk").name(), face.property("color").name()), 7)
        self.assertFalse(self.warnings, self.warnings)

    def test_plain_action_rest_does_not_allocate_a_material_raster(self):
        self.load("gallery", appearance_settings={"graphicsQuality": "detail",
                  "graphicsOnBattery": False, "surfaceMaterials": {"control": "pudding"},
                  "glossStrength": 85, "textureStrength": 100})
        QTest.mouseMove(self.window, QPoint(5, 5))
        quiet = self.item("samplePlainButton").property("background")
        standard = self.item("sampleNormalButton").property("background")
        self.assertEqual(standard.property("material"), "pudding")
        self.assertTrue(standard.property("finishActive"))
        self.assertFalse(quiet.property("finishActive"))
        self.assertFalse(quiet.property("gpuActive"))
        self.assertFalse(self.warnings, self.warnings)

    def test_files_selection_does_not_shrink_the_listing_or_clip_the_last_row(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            for index in range(8):
                (home / f"자료 {index:02}").mkdir()
            for index in range(16):
                (home / f"파일 {index:02}.txt").touch()
            self.load("files", files_home=home)
            self.files_until(lambda: not self.host.busy)
            listing = self.item("filesListing")
            for width, height in ((320, 720), (390, 800), (840, 620)):
                with self.subTest(width=width):
                    self.window.resize(width, height)
                    listing.forceActiveFocus(Qt.FocusReason.TabFocusReason)
                    QTest.keyClick(self.window, Qt.Key.Key_Home)
                    QTest.qWait(100)
                    self.assertEqual(listing.property("currentIndex"), 0)
                    before = listing.mapRectToScene(listing.boundingRect())
                    QTest.keyClick(self.window, Qt.Key.Key_PageDown)
                    QTest.qWait(50)
                    QTest.keyClick(self.window, Qt.Key.Key_End)
                    QTest.qWait(100)
                    self.assertEqual(listing.property("currentIndex"), 23)
                    last = self.item("fileEntry23")
                    viewport = listing.mapRectToScene(listing.boundingRect())
                    self.assertTrue(viewport.contains(last.mapRectToScene(last.boundingRect())))
                    self.assertEqual(viewport, before)
                    self.assertTrue(self.item("filesOpen").isVisible())
                    self.assertTrue(self.item("filesPreview").isVisible())
                    self.assertGreaterEqual(last.height(), self.host.theme["target"])
            self.assertFalse(self.warnings, self.warnings)

    def test_files_quiet_rows_and_compact_filter_leave_room_to_search(self):
        from PySide6.QtGui import QFontMetricsF
        from PySide6.QtQml import QQmlProperty

        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            for name in ("작업.txt", "작업 2.txt", ".작업.txt"):
                (home / name).touch()
            self.load("files", files_home=home, appearance_settings={"textScale": 1.3})
            self.window.resize(320, 720)
            self.files_until(lambda: not self.host.busy)
            self.item("filesPath").forceActiveFocus()
            QTest.mouseMove(self.window, QPoint(1, 1))
            QTest.qWait(100)
            row = self.item("fileEntry1")
            self.assertFalse(row.property("primary"))
            face = row.property("background")
            self.assertEqual(face.property("color").alpha(), 0)
            self.assertEqual(QQmlProperty.read(face, "border.width"), 0)
            count = self.item("filesResultCount")
            sort = self.item("filesSortTools")
            self.assertFalse(count.property("truncated"))
            self.assertLessEqual(count.mapRectToScene(count.boundingRect()).right(),
                                 sort.mapRectToScene(sort.boundingRect()).left())
            self.assertFalse(self.item("filesHidden").isVisible())
            self.click("filesFilterTools")
            self.click("filesHidden")
            self.click("filesFilter_file")
            self.assertTrue(self.host.showHidden)
            self.assertEqual(self.host.filterCategory, "file")
            self.assertTrue(self.item("filesFilterTools").property("primary"))
            self.shortcut(Qt.Key.Key_F)
            self.app.clipboard().setText("작업")
            self.shortcut(Qt.Key.Key_V)
            self.assertEqual(self.host.searchQuery, "작업")
            self.assertEqual(self.item("filesListing").property("count"), 3)
            search = self.item("filesSearch")
            available = search.width() - search.property("leftPadding") - search.property("rightPadding")
            metrics = QFontMetricsF(search.property("font"))
            self.assertGreaterEqual(available, metrics.horizontalAdvance(search.property("text")))
            self.assertGreaterEqual(available, metrics.horizontalAdvance(search.property("placeholderText")))
            self.host._appearance_settings["highContrast"] = True
            self.assertTrue(self.host.selectTheme("Mint", True, 16, True))
            face = self.item("fileEntry1").property("background")
            self.assertEqual(face.property("color").alpha(), 255)
            self.assertGreaterEqual(QQmlProperty.read(face, "border.width"), 1)
            self.assertFalse(self.warnings, self.warnings)

    def test_files_toolbar_hierarchy_at_narrow_and_wide_sizes(self):
        from PySide6.QtQml import QQmlProperty

        with tempfile.TemporaryDirectory() as tmp:
            self.load("files", files_home=Path(tmp))
            self.files_until(lambda: not self.host.busy)
            self.item("filesPath").forceActiveFocus()
            QTest.mouseMove(self.window, QPoint(1, 1))
            for width, extra in ((320, "filesPlaces"), (900, "filesSplit")):
                self.window.resize(width, 800)
                QTest.qWait(50)
                for name in (extra, "filesHome", "filesRefresh", "filesNewTab", "filesTabActions",
                             "filesCloseTab", "filesBack", "filesForward", "filesUp", "filesGo",
                             "filesClearSearch", "filesViewMode"):
                    item = self.item(name)
                    self.assertTrue(item.isVisible() and min(item.width(), item.height()) >= 48, name)
                    face = item.property("background")
                    self.assertEqual(face.property("color").alpha(), 0, name)
                    self.assertEqual(QQmlProperty.read(face, "border.width"), 0, name)
                tab = self.item("filesTab0")
                self.assertTrue(tab.property("primary"))
                self.assertEqual(tab.property("background").property("color").name().upper(),
                                 self.host.theme["accent"].upper())
            self.assertFalse(self.warnings, self.warnings)

    def test_normal_button_face_preserves_palette_contrast(self):
        from PySide6.QtQml import QQmlProperty

        self.load("gallery")
        self.item("sampleField").forceActiveFocus()
        button = self.item("sampleNormalButton")
        for flavour in FLAVOURS:
            for dark in (False, True):
                with self.subTest(flavour=flavour, dark=dark):
                    self.assertTrue(self.host.selectTheme(flavour, dark, 16, True))
                    QTest.qWait(30)
                    face = button.property("background")
                    background = face.property("color").name()
                    self.assertGreaterEqual(contrast(button.property("contentInk").name(), background), 4.5)
                    edge = QQmlProperty.read(face, "border.color")
                    self.assertGreater(edge.alphaF(), 0)
                    self.assertEqual(edge.name().upper(), self.host.theme["ink"].upper())
        self.assertFalse(self.warnings, self.warnings)

    def test_button_checked_hover_and_keyboard_focus_are_distinct(self):
        from PySide6.QtQml import QQmlProperty

        self.load("gallery", appearance_settings={"highContrast": True})
        button = self.item("sampleNormalButton")
        primary = self.item("samplePrimaryButton")
        button.setProperty("checkable", True)
        def verify_border(control, width, role):
            face = control.property("background")
            self.assertEqual(QQmlProperty.read(face, "border.width"), width)
            if width:
                color = QQmlProperty.read(face, "border.color").name()
                self.assertEqual(color.upper(), self.host.theme[role].upper())
                self.assertGreaterEqual(contrast(color, face.property("color").name()), 7)

        field = self.item("sampleField")
        field.forceActiveFocus()
        self.assertFalse(button.property("checked"))
        verify_border(button, 0, "accent")
        # Use actual native keyboard activation, then move focus away.
        button.forceActiveFocus(Qt.FocusReason.TabFocusReason)
        QTest.keyClick(self.window, Qt.Key.Key_Space)
        self.assertTrue(button.property("checked"))
        verify_border(button, 2, "accent")
        field.forceActiveFocus()
        verify_border(button, 1, "accent")
        self.assertEqual(button.property("contentInk").name().upper(), self.host.theme["accent"].upper())
        button.setProperty("enabled", False)
        verify_border(button, 1, "muted")
        self.assertTrue(button.property("checked"))
        button.setProperty("enabled", True)
        button.forceActiveFocus(Qt.FocusReason.TabFocusReason)
        QTest.keyClick(self.window, Qt.Key.Key_Return)
        self.assertFalse(button.property("checked"))
        field.forceActiveFocus()
        verify_border(button, 0, "accent")
        # Primary actions previously had no hover paint at all.
        point = primary.mapToScene(primary.boundingRect().center())
        QTest.mouseMove(self.window, QPoint(round(point.x()), round(point.y())))
        QTest.qWait(50)
        self.assertTrue(primary.property("hovered"))
        verify_border(primary, 1, "onAccent")
        primary.forceActiveFocus(Qt.FocusReason.TabFocusReason)
        verify_border(primary, 2, "onAccent")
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

    def assert_selection_palette(self, control):
        theme = self.host.theme
        minimum = 7 if theme["highContrast"] else 4.5
        background = control.property("selectionColor").name()
        foreground = control.property("selectedTextColor").name()
        self.assertEqual(background.upper(), theme["accent"].upper())
        self.assertEqual(foreground.upper(), theme["onAccent"].upper())
        self.assertGreaterEqual(contrast(background, theme["view"]), minimum)
        self.assertGreaterEqual(contrast(foreground, background), minimum)

    def test_input_well_focus_and_accessibility_are_immediate(self):
        self.load("gallery", reduced_motion=False,
                  appearance_settings={"graphicsQuality": "detail", "graphicsOnBattery": False})
        field = self.item("sampleField")
        field.setProperty("text", "한글 ABC")
        field.forceActiveFocus()
        self.shortcut(Qt.Key.Key_A)
        well = field.property("background")
        self.assertEqual(well.property("objectName"), "mallowInputWell")
        self.assertTrue(well.property("focused"))
        self.assertEqual(well.property("outlineWidth"), 2)
        self.host._appearance_settings.update(highContrast=True)
        self.assertTrue(self.host.selectTheme("Mint", True, 16, True))
        self.assertFalse(well.property("finishAllowed"))
        self.assertFalse(well.property("animateFinish"))
        self.assertEqual(field.property("selectedText"), "한글 ABC")
        self.item("sampleNormalButton").forceActiveFocus()
        self.assertFalse(well.property("focused"))
        self.assertEqual(well.property("outlineWidth"), 2)
        self.assertFalse(self.warnings, self.warnings)

    def test_input_well_depth_stops_on_motion_and_finish_policy(self):
        self.load("gallery", reduced_motion=False,
                  motion_settings={"speed": 0.5},
                  appearance_settings={"graphicsQuality": "detail", "graphicsOnBattery": False,
                                       "glossStrength": 60, "textureStrength": 45})
        field = self.item("sampleField")
        other = self.item("sampleNormalButton")
        well = field.property("background")
        other.forceActiveFocus()
        QTest.qWait(self.host.theme["releaseMs"] + 100)
        self.assertEqual(well.property("lipDepth"), 1)
        bounds = (field.x(), field.y(), field.width(), field.height())
        field.setProperty("text", "한글 ABC")
        field.forceActiveFocus()
        self.assertEqual(well.property("outlineWidth"), 2)
        self.assertTrue(well.property("finishRunning"))
        self.shortcut(Qt.Key.Key_A)
        self.assertTrue(self.host.selectTheme("Strawberry", False, 16, True))
        self.assertFalse(well.property("finishRunning"))
        self.assertEqual(well.property("lipDepth"), 0)
        QTest.qWait(80)
        self.assertEqual(well.property("lipDepth"), 0)
        self.assertEqual(field.property("selectedText"), "한글 ABC")
        other.forceActiveFocus()
        self.assertEqual(well.property("lipDepth"), 1)
        field.setProperty("readOnly", True)
        self.assertFalse(well.property("finishAllowed"))
        self.assertEqual(well.property("lipDepth"), 0)
        field.setProperty("readOnly", False)
        self.assertEqual(well.property("lipDepth"), 1)
        self.host._appearance_settings.update(glossStrength=0, textureStrength=0)
        self.assertTrue(self.host.selectTheme("Strawberry", False, 16, True))
        self.assertFalse(well.property("finishAllowed"))
        self.assertEqual(well.property("lipDepth"), 0)
        self.assertEqual((field.x(), field.y(), field.width(), field.height()), bounds)
        self.assertFalse(self.warnings, self.warnings)

    def test_input_well_side_depth_and_policy_recovery(self):
        self.load("gallery", reduced_motion=False, motion_settings={"speed": 0.5},
                  appearance_settings={"graphicsQuality": "detail", "graphicsOnBattery": False,
                                       "glossStrength": 60, "textureStrength": 45})
        field = self.item("sampleField")
        other = self.item("sampleNormalButton")
        well = field.property("background")
        from PySide6.QtQuick import QQuickItem
        side = well.findChild(QQuickItem, "inputWellSideLip")
        self.assertIsNotNone(side)
        other.forceActiveFocus()
        QTest.qWait(self.host.theme["releaseMs"] + 80)
        self.assertTrue(side.isVisible())
        field.forceActiveFocus()
        self.assertTrue(well.property("finishRunning"))
        self.assertEqual(well.property("outlineWidth"), 2)
        QTest.qWait(self.host.theme["pressMs"] + 80)
        self.assertFalse(side.isVisible())
        other.forceActiveFocus()
        self.assertTrue(well.property("finishRunning"))
        # A live duration edit settles the old writer without changing input.
        field.setProperty("text", "보존할 입력")
        self.host._motion_settings.update(speed=2)
        self.assertTrue(self.host.selectTheme("Mint", False, 16, False))
        self.assertFalse(well.property("finishRunning"))
        self.assertEqual(well.property("lipDepth"), 1)
        self.assertTrue(side.isVisible())
        self.assertEqual(field.property("text"), "보존할 입력")
        field.setProperty("readOnly", True)
        self.assertFalse(side.isVisible())
        self.assertEqual(well.property("lipDepth"), 0)
        field.setProperty("readOnly", False)
        self.assertTrue(side.isVisible())
        self.assertFalse(well.property("finishRunning"))
        self.assertFalse(self.warnings, self.warnings)

    def test_field_selection_visible_across_live_themes(self):
        self.load("gallery")
        field = self.item("sampleField")
        field.setProperty("text", "한글 ABC")
        field.forceActiveFocus()
        self.shortcut(Qt.Key.Key_A)
        for flavour in FLAVOURS:
            for dark in (False, True):
                self.assertTrue(self.host.selectTheme(flavour, dark, 16, True))
                QTest.qWait(30)
                self.assert_selection_palette(field)
                self.assertEqual(field.property("selectedText"), "한글 ABC")
        self.host._appearance_settings.update(highContrast=True, colorMode="custom",
                                              customAccent="#888888", customTint="#777777")
        self.assertTrue(self.host.selectTheme("Mint", True, 16, True))
        QTest.qWait(30)
        self.assertTrue(self.host.theme["highContrast"])
        self.assert_selection_palette(field)
        self.assertEqual(field.property("selectedText"), "한글 ABC")
        self.assertFalse(self.warnings, self.warnings)

    def test_note_body_selection_visible_in_high_contrast(self):
        self.load("notes", appearance_settings={"highContrast": True})
        self.click("newNote")
        body = self.item("noteBody")
        body.setProperty("text", "한글 메모")
        body.forceActiveFocus()
        self.shortcut(Qt.Key.Key_A)
        self.assert_selection_palette(body)
        self.assertEqual(body.property("selectedText"), "한글 메모")
        self.assertTrue(self.host.selectTheme("Cream", True, 16, True))
        QTest.qWait(30)
        self.assert_selection_palette(body)
        self.assertEqual(body.property("selectedText"), "한글 메모")
        self.click("discardNote")
        self.assertFalse(self.warnings, self.warnings)

    def test_mallowkit_action_keeps_modified_return_and_select_from_activating(self):
        from PySide6.QtTest import QSignalSpy

        self.load("gallery")
        for name in ("sampleNormalButton", "sampleSwitch", "tabControls"):
            with self.subTest(control=name):
                control = self.item(name)
                clicked = QSignalSpy(control.clicked)
                control.forceActiveFocus(Qt.FocusReason.TabFocusReason)
                for mod in (Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.ShiftModifier,
                            Qt.KeyboardModifier.AltModifier):
                    QTest.keyClick(self.window, Qt.Key.Key_Return, mod)
                    QTest.keyClick(self.window, Qt.Key.Key_Enter, mod | Qt.KeyboardModifier.KeypadModifier)
                    QTest.keyClick(self.window, Qt.Key.Key_Select, mod)
                self.assertEqual(clicked.count(), 0)
                QTest.keyClick(self.window, Qt.Key.Key_Return)
                QTest.keyClick(self.window, Qt.Key.Key_Enter, Qt.KeyboardModifier.KeypadModifier)
                QTest.keyClick(self.window, Qt.Key.Key_Space)
                self.assertEqual(clicked.count(), 3)
                QTest.keyClick(self.window, Qt.Key.Key_Select)
                self.assertEqual(clicked.count(), 4)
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


    def test_tasks_creation_context_and_reversible_selection(self):
        self.load("tasks")
        self.window.resize(1020, 760)
        QTest.qWait(100)
        self.click("taskMode_upcoming")
        self.click("taskNew")
        self.assertEqual(self.item("taskDate").property("text"), self.host.taskDateOffset(1))
        self.item("taskTitle").setProperty("text", "예정 작업")
        self.click("taskSave")
        self.assertEqual(self.item("taskList").property("count"), 1)
        self.assertTrue(self.host.quickAddTask("두 번째", "", self.host.taskDateOffset(1))["ok"])
        QTest.keyClick(self.window, Qt.Key.Key_F5)
        QTest.qWait(50)
        self.click("taskSelectMode")
        self.click("taskSelectAll")
        self.assertEqual(self.window.property("selectedCount"), 2)
        self.click("taskSelectAll")
        self.assertEqual(self.window.property("selectedCount"), 0)
        self.assertFalse(self.warnings, self.warnings)

    def test_tasks_committed_write_and_failed_view_recover_without_duplicate(self):
        import sqlite3
        from unittest.mock import patch
        self.load("tasks")
        self.window.resize(900, 720)
        self.assertTrue(self.host.quickAddTask("기존 작업", "", "")["ok"])
        self.window.refresh()
        QTest.qWait(50)
        self.assertEqual(self.item("taskList").property("count"), 1)
        quick = self.item("taskQuickTitle")
        quick.setProperty("text", "새 작업")
        quick.forceActiveFocus()
        with patch.object(self.host._store, "view", side_effect=sqlite3.OperationalError("fixture")):
            QTest.keyClick(self.window, Qt.Key.Key_Return)
            QTest.qWait(50)
            self.assertEqual(quick.property("text"), "")
            self.assertTrue(self.window.property("viewError"))
            self.assertFalse(quick.isEnabled())
            self.assertFalse(self.item("taskDone0").isEnabled())
            self.assertFalse(self.item("taskEdit0").isEnabled())
            self.assertFalse(self.item("taskNew").isEnabled())
            self.assertEqual(self.item("taskList").property("count"), 1)
            self.assertIn("추가했습니다", self.item("taskStatus").property("text"))
            self.assertIn("다시 읽지 못했습니다", self.item("taskStatus").property("text"))
            self.assertTrue(self.item("taskRetryView").isVisible())
            quick.setProperty("text", "중복 금지")
            self.window.addQuick()
            self.assertEqual(quick.property("text"), "중복 금지")
        self.assertEqual(len(self.host.taskView("inbox", "", "")["value"]["rows"]), 2)
        self.click("taskRetryView")
        self.assertFalse(self.window.property("viewError"))
        self.assertTrue(quick.isEnabled())
        self.assertEqual(self.item("taskList").property("count"), 2)
        self.assertEqual(quick.property("text"), "중복 금지")
        # A different scope cannot present the previously observed rows.
        with patch.object(self.host._store, "view", side_effect=sqlite3.OperationalError("fixture")):
            self.click("taskMode_today")
            self.assertEqual(self.item("taskList").property("count"), 0)
            self.assertIn("다시 읽지 못했습니다", self.item("taskStatus").property("text"))
        self.click("taskRetryView")
        self.assertTrue(self.window.property("viewReady"))
        self.assertEqual(self.item("taskList").property("count"), 0)
        self.assertFalse(self.warnings, self.warnings)

    def test_tasks_planner_create_complete_restore(self):
        self.load("tasks")
        self.window.resize(900, 720)
        QTest.qWait(100)
        self.click("taskNew")
        self.item("taskTitle").setProperty("text", "캐릭터 제작")
        checklist = self.item("taskChecklist")
        checklist.setProperty("text", "- [ ] UV\n- [x] 메시")
        checklist.setProperty("cursorPosition", 0)
        self.click("taskToggleCheck")
        self.assertEqual(checklist.property("text"), "- [x] UV\n- [x] 메시")
        self.click("taskSave")
        self.assertEqual(self.item("taskList").property("count"), 1)
        self.assertEqual(self.host.taskView("inbox", "", "")["value"]["rows"][0]["checked"], 2)
        self.click("taskDone0")
        self.assertEqual(self.item("taskList").property("count"), 0)
        self.click("taskMode_done")
        self.assertEqual(self.item("taskList").property("count"), 1)
        self.click("taskDone0")
        self.click("taskMode_inbox")
        self.assertEqual(self.item("taskList").property("count"), 1)
        self.window.resize(320, 700)
        QTest.qWait(100)
        self.assertEqual(self.item("taskList").property("count"), 1)
        self.assertFalse(self.warnings, self.warnings)

    def test_task_checklist_continues_and_reuses_terminal_line(self):
        self.load("tasks")
        self.window.resize(900, 900)
        self.click("taskNew")
        self.item("taskTitle").setProperty("text", "체크리스트 작업")
        checklist = self.item("taskChecklist")
        add = self.item("taskAddChecklistItem")
        self.click("taskAddChecklistItem")
        self.assertEqual(checklist.property("text"), "- [ ] ")
        self.click("taskAddChecklistItem")
        self.assertEqual(checklist.property("text"), "- [ ] ")
        self.assertTrue(checklist.hasActiveFocus())
        checklist.setProperty("text", "- [ ] 메시")
        checklist.setProperty("cursorPosition", checklist.property("length"))
        checklist.forceActiveFocus()
        QTest.keyClick(self.window, Qt.Key.Key_Return)
        self.assertEqual(checklist.property("text"), "- [ ] 메시\n- [ ] ")
        checklist.setProperty("text", "\n".join("- [ ] " + str(i) for i in range(31)) + "\n")
        checklist.setProperty("cursorPosition", checklist.property("length"))
        self.assertTrue(add.isEnabled())
        # Invoke the real button's activation using keyboard focus; its
        # position may be below the editor's scroll viewport at 31 lines.
        add.forceActiveFocus()
        QTest.keyClick(self.window, Qt.Key.Key_Return)
        self.assertTrue(checklist.property("text").endswith("\n- [ ] "))
        self.assertEqual(len(checklist.property("text").splitlines()), 32)
        checklist.insert(checklist.property("length"), "마지막")
        self.assertFalse(add.isEnabled())
        self.click("taskSave")
        rows = self.host.taskView("inbox", "", "")["value"]["rows"]
        self.assertEqual(rows[0]["total"], 32)
        self.assertFalse(self.warnings, self.warnings)

    def test_calendar_window_close_protects_unsaved_event(self):
        self.load("calendar")
        self.window.resize(1020, 760)
        self.click("calendarNew")
        title = self.item("calendarTitle")
        title.setProperty("text", "저장 전 일정")
        self.assertFalse(self.window.close())
        QTest.qWait(60)
        self.assertTrue(self.window.isVisible())
        self.click("cancelButton")
        QTest.qWait(60)
        self.assertTrue(title.isVisible())
        self.assertEqual(title.property("text"), "저장 전 일정")
        self.assertTrue(title.hasActiveFocus())
        self.assertEqual(self.host.searchCalendar("저장 전 일정")["value"], [])
        self.assertFalse(self.window.close())
        QTest.qWait(60)
        self.click("confirmButton")
        QTest.qWait(80)
        self.assertFalse(self.window.isVisible())
        self.assertEqual(self.host.searchCalendar("저장 전 일정")["value"], [])
        self.assertFalse(self.warnings, self.warnings)

    def test_tasks_window_close_protects_unsaved_task(self):
        self.load("tasks")
        self.window.resize(900, 760)
        self.click("taskNew")
        title = self.item("taskTitle")
        title.setProperty("text", "저장 전 할 일")
        self.item("taskDetails").setProperty("text", "초안")
        self.item("taskDate").setProperty("text", "2025-02-29")
        self.assertFalse(self.item("taskSave").isEnabled())
        self.assertFalse(self.window.close())
        QTest.qWait(60)
        self.click("cancelButton")
        QTest.qWait(60)
        self.assertTrue(title.isVisible())
        self.assertEqual(title.property("text"), "저장 전 할 일")
        self.assertEqual(self.item("taskDetails").property("text"), "초안")
        self.assertEqual(self.item("taskDate").property("text"), "2025-02-29")
        self.item("taskDate").setProperty("text", "2024-02-29")
        self.click("taskSave")
        self.assertEqual(self.host.taskView("all", "", "")["value"]["rows"][0]["title"], "저장 전 할 일")
        self.assertTrue(self.window.close())
        self.assertFalse(self.warnings, self.warnings)

    def _planning_close_rejects_changed_draft(self, app_name, new_button, title_name):
        from PySide6.QtCore import QObject
        self.load(app_name)
        self.window.resize(1020, 760)
        self.click(new_button)
        title = self.item(title_name)
        title.setProperty("text", "첫 초안")
        title.forceActiveFocus()
        guard = self.window.findChild(QObject, "planningDiscardDraftDialog")
        self.assertIsNotNone(guard)
        self.assertFalse(self.window.close())
        QTest.qWait(60)
        self.assertTrue(guard.property("confirmationEnabled"))
        title.setProperty("text", "확인 후 바뀐 초안")
        self.assertFalse(guard.property("confirmationEnabled"))
        self.assertFalse(self.item("confirmButton").isEnabled())
        self.click("cancelButton")
        QTest.qWait(60)
        self.assertTrue(self.window.isVisible())
        self.assertTrue(title.hasActiveFocus())
        self.assertEqual(title.property("text"), "확인 후 바뀐 초안")

        self.assertFalse(self.window.close())
        QTest.qWait(60)
        self.assertTrue(guard.property("confirmationEnabled"))
        # Native popup acceptance can complete synchronously in reduced motion,
        # but the window close is deferred to avoid closing during exit.
        guard.accept()
        title.setProperty("text", "종료 대기 중 바뀐 초안")
        QTest.qWait(80)
        self.assertTrue(self.window.isVisible())
        self.assertEqual(title.property("text"), "종료 대기 중 바뀐 초안")
        self.assertFalse(guard.property("closeApproved"))

        self.assertFalse(self.window.close())
        QTest.qWait(60)
        self.assertTrue(guard.property("confirmationEnabled"))
        self.click("confirmButton")
        QTest.qWait(80)
        self.assertFalse(self.window.isVisible())
        self.assertFalse(guard.property("closeApproved"))
        self.assertFalse(self.warnings, self.warnings)

    def test_calendar_close_approval_is_bound_to_current_draft(self):
        self._planning_close_rejects_changed_draft("calendar", "calendarNew", "calendarTitle")

    def test_tasks_close_approval_is_bound_to_current_draft(self):
        self._planning_close_rejects_changed_draft("tasks", "taskNew", "taskTitle")

    def test_calendar_date_controls_keep_focus_and_identity_on_refresh(self):
        from shiboken6 import isValid
        self.load("calendar")
        self.window.resize(1020, 760)
        self.window.setProperty("selectedDay", "2026-12-07")
        QTest.keyClick(self.window, Qt.Key.Key_F5)
        QTest.qWait(100)
        day = self.item("calendarDay2026-12-08")
        day.forceActiveFocus()
        QTest.keyClick(self.window, Qt.Key.Key_Return)
        QTest.qWait(50)
        self.assertEqual(self.window.property("selectedDay"), "2026-12-08")
        self.assertTrue(isValid(day))
        self.assertIs(self.item("calendarDay2026-12-08"), day)
        self.assertTrue(day.property("activeFocus"))
        self.assertTrue(day.property("primary"))
        result = self.host.saveEvent("", 0, "2026-12-08", "새 일정", True, "", "", "")
        self.assertTrue(result["ok"], result)
        QTest.keyClick(self.window, Qt.Key.Key_F5)
        QTest.qWait(50)
        self.assertIs(self.item("calendarDay2026-12-08"), day)
        self.assertTrue(day.property("activeFocus"))
        self.assertEqual(day.property("eventCount"), 1)
        self.assertEqual(self.item("calendarAgenda").property("count"), 1)
        self.click("calendarWeek")
        self.assertFalse(self.warnings, self.warnings)


    def test_calendar_readback_failure_preserves_dates_and_committed_write(self):
        import sqlite3
        from unittest.mock import patch
        from shiboken6 import isValid
        self.load("calendar")
        self.window.resize(1020, 760)
        self.window.setProperty("selectedDay", "2026-12-07")
        self.assertTrue(self.host.saveEvent("", 0, "2026-12-07", "기존 일정", True, "", "", "")["ok"])
        self.window.refresh()
        QTest.qWait(50)
        day = self.item("calendarDay2026-12-07")
        day.forceActiveFocus()
        self.assertEqual(day.property("eventCount"), 1)
        self.assertEqual(self.item("calendarAgenda").property("count"), 1)
        with patch.object(self.host._store, "view", side_effect=sqlite3.OperationalError("fixture")):
            self.window.refresh()
            self.assertTrue(isValid(day))
            self.assertIs(self.item("calendarDay2026-12-07"), day)
            self.assertTrue(day.hasActiveFocus())
            self.assertEqual(day.property("eventCount"), -1)
            self.assertEqual(self.item("calendarAgenda").property("count"), 1)
            self.assertFalse(self.item("calendarEvent0").isEnabled())
            self.assertFalse(self.item("calendarNew").isEnabled())
            self.assertIn("참고용", self.item("calendarViewStatus").property("text"))
            QTest.keyClick(self.window, Qt.Key.Key_Right)
            QTest.qWait(50)
            self.assertEqual(self.window.property("selectedDay"), "2026-12-08")
            self.assertEqual(self.item("calendarAgenda").property("count"), 0)
            self.assertTrue(self.item("calendarDay2026-12-08").hasActiveFocus())
            self.click("calendarNext")
            self.assertEqual(self.window.property("selectedDay"), "2027-01-08")
            self.assertEqual(self.item("calendarDay2027-01-08").property("eventCount"), -1)
            self.assertEqual(self.item("calendarPeriod").property("text"), "2027-01")
            self.click("calendarWeek")
            self.assertTrue(self.window.property("weekly"))
            self.assertEqual(self.item("calendarDay2027-01-08").property("eventCount"), -1)

        self.click("calendarRetryView")
        self.assertTrue(self.window.property("viewReady"))
        self.assertEqual(self.item("calendarDay2027-01-08").property("eventCount"), 0)
        self.click("calendarNew")
        self.item("calendarTitle").setProperty("text", "저장된 일정")
        with patch.object(self.host._store, "view", side_effect=sqlite3.OperationalError("fixture")):
            self.click("calendarSave")
            self.assertIn("저장했습니다", self.item("calendarViewStatus").property("text"))
            self.assertIn("다시 읽지 못했습니다", self.item("calendarViewStatus").property("text"))
            self.assertFalse(self.item("calendarNew").isEnabled())
        self.assertEqual(len(self.host.searchCalendar("저장된 일정")["value"]), 1)
        self.click("calendarRetryView")
        self.assertEqual(self.item("calendarAgenda").property("count"), 1)
        self.assertTrue(self.item("calendarNew").isEnabled())
        self.assertFalse(self.warnings, self.warnings)

    def test_calendar_month_anchor_and_arrow_navigation(self):
        self.load("calendar")
        self.window.resize(1020, 760)
        self.window.setProperty("selectedDay", "2024-01-31")
        QTest.keyClick(self.window, Qt.Key.Key_F5)
        self.click("calendarNext")
        self.assertEqual(self.window.property("selectedDay"), "2024-02-29")
        self.click("calendarNext")
        self.assertEqual(self.window.property("selectedDay"), "2024-03-31")
        self.click("calendarPrevious")
        self.assertEqual(self.window.property("selectedDay"), "2024-02-29")
        self.click("calendarPrevious")
        self.assertEqual(self.window.property("selectedDay"), "2024-01-31")
        self.item("calendarDay2024-01-31").forceActiveFocus()
        QTest.keyClick(self.window, Qt.Key.Key_Right)
        QTest.qWait(60)
        self.assertEqual(self.window.property("selectedDay"), "2024-02-01")
        self.assertTrue(self.item("calendarDay2024-02-01").hasActiveFocus())
        QTest.keyClick(self.window, Qt.Key.Key_Down)
        QTest.qWait(60)
        self.assertEqual(self.window.property("selectedDay"), "2024-02-08")
        self.assertTrue(self.item("calendarDay2024-02-08").hasActiveFocus())
        self.click("calendarNext")
        self.assertEqual(self.window.property("selectedDay"), "2024-03-08")
        self.assertFalse(self.warnings, self.warnings)

    def test_calendar_pressed_date_survives_refresh_until_release(self):
        from PySide6.QtCore import QMetaObject
        from shiboken6 import isValid

        self.load("calendar")
        self.window.resize(1020, 760)
        self.window.setProperty("selectedDay", "2026-12-07")
        QTest.keyClick(self.window, Qt.Key.Key_F5)
        QTest.qWait(100)
        day = self.item("calendarDay2026-12-08")
        center = day.mapToScene(day.boundingRect().center())
        point = QPoint(round(center.x()), round(center.y()))
        QTest.mousePress(self.window, Qt.MouseButton.LeftButton, pos=point)
        self.assertTrue(day.property("down"))
        self.assertTrue(self.host.saveEvent("", 0, "2026-12-08", "새 일정", True, "", "", "")["ok"])
        self.assertTrue(QMetaObject.invokeMethod(self.window, "refresh", Qt.ConnectionType.DirectConnection))
        QTest.qWait(30)
        self.assertTrue(isValid(day))
        self.assertIs(self.item("calendarDay2026-12-08"), day)
        self.assertTrue(day.property("down"))
        QTest.mouseRelease(self.window, Qt.MouseButton.LeftButton, pos=point)
        self.assertEqual(self.window.property("selectedDay"), "2026-12-08")
        self.assertIs(self.item("calendarDay2026-12-08"), day)
        self.assertFalse(self.warnings, self.warnings)

    def test_calendar_series_view_and_editor(self):
        self.load("calendar")
        self.window.resize(1020, 760)
        QTest.qWait(100)
        result = self.host.saveEventSeries("", 0, "2026-12-07", "반복 작업", True, "", "", "",
                                           "", "daily", "2026-12-09")
        self.assertTrue(result["ok"], result)
        self.window.setProperty("selectedDay", "2026-12-08")
        QTest.keyClick(self.window, Qt.Key.Key_F5)
        QTest.qWait(100)
        self.click("calendarEvent0")
        self.assertEqual(self.item("calendarDate").property("text"), "2026-12-07")
        self.assertEqual(self.item("calendarRepeatUntil").property("text"), "2026-12-09")
        self.click("calendarCancel")
        self.click("calendarWeek")
        self.assertEqual(self.item("calendarAgenda").property("count"), 3)
        self.assertFalse(self.warnings, self.warnings)

    def test_calendar_create_edit_week_and_delete(self):
        self.load("calendar")
        self.window.resize(1020, 760)
        QTest.qWait(100)
        self.click("calendarNew")
        self.item("calendarTitle").setProperty("text", "프로젝트 회의")
        self.item("calendarDate").setProperty("text", "2026-12-07")
        self.click("calendarAllDay")
        self.item("calendarStart").setProperty("text", "10:00")
        self.item("calendarEnd").setProperty("text", "09:00")
        self.assertFalse(self.item("calendarSave").isEnabled())
        self.click("calendarSave")
        self.assertTrue(self.item("calendarEditStatus").property("visible"))
        self.assertEqual(self.host.searchCalendar("프로젝트 회의")["value"], [])
        self.item("calendarEnd").setProperty("text", "11:00")
        self.assertTrue(self.item("calendarSave").isEnabled())
        self.item("calendarDate").setProperty("text", "2025-02-29")
        self.assertFalse(self.item("calendarSave").isEnabled())
        self.item("calendarDate").setProperty("text", "2026-12-07")
        self.assertTrue(self.item("calendarSave").isEnabled())
        self.click("calendarSave")
        self.assertEqual(self.window.property("selectedDay"), "2026-12-07")
        self.assertEqual(self.item("calendarAgenda").property("count"), 1)
        self.click("calendarWeek")
        self.assertTrue(self.window.property("weekly"))
        self.click("calendarEvent0")
        self.item("calendarTitle").setProperty("text", "수정된 회의")
        self.click("calendarSave")
        self.assertEqual(self.host.calendarView("2026-12-07", True)["value"]["events"][0]["title"], "수정된 회의")
        self.click("calendarPeriod")
        self.item("calendarJumpDate").setProperty("text", "2027-01-01")
        self.click("confirmButton")
        self.assertEqual(self.window.property("selectedDay"), "2027-01-01")
        self.click("calendarPeriod")
        self.item("calendarJumpDate").setProperty("text", "2026-12-07")
        self.click("confirmButton")
        self.window.resize(320, 700)
        QTest.qWait(100)
        self.click("calendarEvent0")
        self.click("calendarAskDelete")
        self.click("calendarCancel")
        self.assertTrue(self.item("calendarAskDelete").property("visible"))
        self.click("calendarAskDelete")
        self.click("calendarConfirmDelete")
        self.assertEqual(self.item("calendarAgenda").property("count"), 0)
        self.assertFalse(self.warnings, self.warnings)

    def test_planning_quick_event_preview(self):
        self.load("calendar")
        result = self.host.previewQuickEvent("내일 오후 3시 작업")
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["value"]["start"], "15:00")
        self.assertEqual(result["value"]["end"], "16:00")
        self.assertFalse(self.host.previewQuickEvent("오늘 오후 15시 작업")["ok"])
        ranged = self.host.previewQuickEvent("오늘 14:00-15:30 작업")
        self.assertTrue(ranged["ok"], ranged)
        self.assertEqual((ranged["value"]["start"], ranged["value"]["end"]), ("14:00", "15:30"))
        self.assertFalse(self.host.previewQuickEvent("오늘 14:00 - 13:00 작업")["ok"])
        self.assertEqual(self.host.searchCalendar("작업")["value"], [])
        self.assertFalse(self.warnings, self.warnings)

    def test_tasks_date_validation_keeps_editor_and_batch_open(self):
        self.load("tasks")
        self.window.resize(900, 720)
        QTest.qWait(100)
        self.click("taskNew")
        self.item("taskTitle").setProperty("text", "날짜 검증")
        date = self.item("taskDate")
        date.setProperty("text", "2025-02-29")
        QTest.qWait(30)
        self.assertFalse(self.item("taskSave").isEnabled())
        self.assertTrue(self.item("taskDateFeedback").isVisible())
        self.assertEqual(self.host.taskView("all", "", "")["value"]["rows"], [])
        date.setProperty("text", "")
        self.assertTrue(self.item("taskSave").isEnabled())
        self.click("taskSave")
        before = self.host.taskView("all", "", "")["value"]["rows"]
        self.assertEqual(len(before), 1)
        self.click("taskSelectMode")
        self.click("taskDone0")
        self.click("taskBatchSchedule")
        field = self.item("taskBatchDate")
        field.setProperty("text", "2025-02-29")
        QTest.qWait(30)
        self.assertFalse(self.item("confirmButton").isEnabled())
        QTest.keyClick(self.window, Qt.Key.Key_Return)
        QTest.qWait(30)
        self.assertTrue(field.isVisible())
        self.assertEqual(field.property("text"), "2025-02-29")
        self.assertEqual(self.host.taskView("all", "", "")["value"]["rows"], before)
        field.setProperty("text", "2024-02-29")
        QTest.qWait(30)
        self.assertTrue(self.item("confirmButton").isEnabled())
        self.click("confirmButton")
        self.assertEqual(self.host.taskView("all", "", "")["value"]["rows"][0]["planned"], "2024-02-29")
        self.click("taskMode_all")
        self.click("taskSelectMode")
        self.click("taskDone0")
        self.click("taskBatchSchedule")
        self.item("taskBatchDate").setProperty("text", "")
        QTest.qWait(30)
        self.assertTrue(self.item("confirmButton").isEnabled())
        self.click("confirmButton")
        self.assertEqual(self.host.taskView("all", "", "")["value"]["rows"][0]["planned"], "")
        self.assertFalse(self.warnings, self.warnings)

    def test_planning_quick_task_and_batch_schedule(self):
        self.load("tasks")
        self.assertTrue(self.host.quickAddTask("텍스처 작업", "", "")["ok"])
        row = self.host.taskView("inbox", "", "")["value"]["rows"][0]
        self.assertTrue(self.host.rescheduleTasks([{"id": row["id"], "revision": row["revision"]}], "2027-01-02")["ok"])
        self.assertFalse(self.host.rescheduleTasks([{"id": row["id"], "revision": row["revision"]}], "")["ok"])
        self.assertEqual(self.host.taskView("all", "", "")["value"]["rows"][0]["planned"], "2027-01-02")
        self.assertFalse(self.warnings, self.warnings)



    def test_calendar_month_navigation_retains_explicit_day(self):
        self.load("calendar")
        self.window.resize(1020, 760)
        self.window.setProperty("selectedDay", "2024-01-31")
        QTest.keyClick(self.window, Qt.Key.Key_F5)
        QTest.qWait(100)
        self.click("calendarNext")
        self.assertEqual(self.window.property("selectedDay"), "2024-02-29")
        self.click("calendarNext")
        self.assertEqual(self.window.property("selectedDay"), "2024-03-31")
        self.click("calendarPrevious")
        self.assertEqual(self.window.property("selectedDay"), "2024-02-29")
        self.click("calendarDay2024-02-29")
        self.click("calendarNext")
        self.assertEqual(self.window.property("selectedDay"), "2024-03-29")
        self.window.setProperty("selectedDay", "2100-12-01")
        QTest.keyClick(self.window, Qt.Key.Key_F5)
        QTest.qWait(50)
        self.assertFalse(self.item("calendarNext").isEnabled())
        self.assertTrue(self.item("calendarPrevious").isEnabled())
        self.assertFalse(self.warnings, self.warnings)

    def test_calendar_jump_validity_and_initial_focus(self):
        self.load("calendar")
        self.window.resize(1020, 760)
        QTest.qWait(100)
        self.click("calendarPeriod")
        field = self.item("calendarJumpDate")
        self.assertTrue(field.property("activeFocus"))
        field.setProperty("text", "2026-02-30")
        QTest.qWait(30)
        self.assertFalse(self.item("confirmButton").property("enabled"))
        QTest.keyClick(self.window, Qt.Key.Key_Return)
        QTest.qWait(30)
        self.assertTrue(field.property("visible"))
        field.setProperty("text", "2027-01-02")
        QTest.qWait(30)
        self.assertTrue(self.item("confirmButton").property("enabled"))
        QTest.keyClick(self.window, Qt.Key.Key_Return)
        QTest.qWait(100)
        self.assertEqual(self.window.property("selectedDay"), "2027-01-02")
        self.assertFalse(self.warnings, self.warnings)

    def wait_for_planning_backup(self):
        backup = self.host.planningBackup
        for _ in range(200):
            if not backup.busy:
                return
            QTest.qWait(20)
        self.fail("Planning backup worker timed out")

    def exercise_planning_backup(self, button, list_name, path, remove):
        self.click(button)
        backup = self.host.planningBackup
        url = QUrl.fromLocalFile(str(path))
        self.assertFalse(backup.restoreInspected())
        self.assertTrue(backup.exportFile(url))
        self.wait_for_planning_backup()
        self.assertTrue(path.is_file(), backup.status)
        self.assertTrue(remove()["ok"])
        QTest.keyClick(self.window, Qt.Key.Key_Escape)
        QTest.qWait(100)
        QTest.keyClick(self.window, Qt.Key.Key_F5)
        QTest.qWait(100)
        self.assertEqual(self.item(list_name).property("count"), 0)

        self.click(button)
        self.assertTrue(backup.inspectFile(url))
        self.wait_for_planning_backup()
        self.assertEqual(backup.preview["count"], 1)
        self.click("planningRestoreInspected")
        self.wait_for_planning_backup()
        self.assertEqual(self.item(list_name).property("count"), 1)
        self.assertFalse(backup.preview)
        self.assertIn("1개 추가", backup.status)
        self.click("planningBackupClose")
        self.assertFalse(self.warnings, self.warnings)

    def test_tasks_planning_backup_dialog_and_worker(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.load("tasks")
            self.window.resize(320, 700)
            result = self.host.quickAddTask("백업할 할 일", "", "")
            self.assertTrue(result["ok"], result)
            row = self.host.taskView("inbox", "", "")["value"]["rows"][0]
            self.exercise_planning_backup("taskBackup", "taskList", Path(tmp) / "tasks.jsonl",
                                          lambda: self.host.removeTask(row["id"], row["revision"]))

    def test_calendar_planning_backup_dialog_and_worker(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.load("calendar")
            self.window.resize(1020, 560)
            day = self.window.property("selectedDay")
            result = self.host.saveEventSeries("", 0, day, "백업할 일정", True, "", "", "",
                                               "", "daily", day)
            self.assertTrue(result["ok"], result)
            row = self.host.calendarView(day, False)["value"]["events"][0]
            self.exercise_planning_backup("calendarBackup", "calendarAgenda", Path(tmp) / "calendar.jsonl",
                                          lambda: self.host.removeEvent(row["id"], row["revision"]))


if __name__ == "__main__":
    unittest.main()
