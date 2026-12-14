# SPDX-License-Identifier: MIT
"""Offscreen input contracts for the two source-tree starters."""
from contextlib import ExitStack
import os
from pathlib import Path
import tempfile
import unittest

os.environ.update(QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software", QML_DISABLE_DISK_CACHE="1")
from PySide6.QtCore import QPointF, Qt, QUrl
from PySide6.QtGui import QGuiApplication, QInputMethodEvent
from PySide6.QtQml import QQmlComponent, qmlEngine
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtTest import QTest

from run import example


class StarterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        home = tempfile.TemporaryDirectory()
        cls.addClassCleanup(home.cleanup)
        os.environ["HOME"] = home.name
        for name in ("CACHE", "CONFIG", "DATA", "STATE"):
            os.environ[f"XDG_{name}_HOME"] = str(Path(home.name) / name)
        QQuickStyle.setStyle("Basic")
        cls.app = QGuiApplication.instance() or QGuiApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def open(self, name, **options):
        warnings = []
        self.addCleanup(lambda: self.assertFalse(warnings, warnings))
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.window, self.host = stack.enter_context(
            example(name, reduced_motion=True, warnings=warnings, **options))
        self.window.resize(320, 700)
        QTest.qWait(100)

    def item(self, name):
        stack = [self.window.contentItem()]
        while stack:
            item = stack.pop()
            if item.objectName() == name:
                return item
            stack.extend(item.childItems())
        self.fail("Missing item: " + name)

    def button(self, name):
        item = self.item(name)
        self.assertTrue(item.isVisible() and item.isEnabled(), name)
        self.assertGreaterEqual(min(item.width(), item.height()), self.host.theme["target"], name)
        rect = item.mapRectToScene(item.boundingRect())
        self.assertGreaterEqual(min(rect.top(), rect.left()), 0, name)
        self.assertLessEqual(rect.right(), self.window.width(), name)
        self.assertLessEqual(rect.bottom(), self.window.height(), name)
        return item

    def click(self, name):
        button = self.button(name)
        center = button.mapToScene(button.boundingRect().center()).toPoint()
        QTest.mouseClick(self.window, Qt.LeftButton, Qt.NoModifier, center)
        QTest.qWait(50)

    def key(self, key):
        QTest.keyClick(self.window, key)
        QTest.qWait(50)

    def order(self):
        return sorted(("route", "packing", "note"),
                      key=lambda key: self.item("block-" + key).mapToScene(
                          self.item("block-" + key).boundingRect().center()).y())

    def drag(self, source, anchor, *, fraction, outside=False):
        handle = self.button("handle-" + source)
        start = handle.mapToScene(handle.boundingRect().center()).toPoint()
        block = self.item("block-" + anchor)
        point = QPointF(block.width() / 2, block.height() * fraction)
        end = block.mapToScene(point).toPoint()
        prior = self.order()
        QTest.mousePress(self.window, Qt.LeftButton, Qt.NoModifier, start)
        QTest.mouseMove(self.window, (start + end) / 2, 35)
        QTest.mouseMove(self.window, end, 35)
        QTest.qWait(40)
        marker = self.item("dropIndicator")
        viewport = self.item("editorViewport")
        self.assertTrue(marker.isVisible())
        bounds = marker.mapRectToItem(viewport, marker.boundingRect())
        self.assertGreaterEqual(bounds.top(), 0)
        self.assertLessEqual(bounds.bottom(), viewport.height())
        self.assertEqual(self.order(), prior)
        if outside:
            end = self.item("cancelLayout").mapToScene(QPointF()).toPoint()
            QTest.mouseMove(self.window, end, 35)
        QTest.mouseRelease(self.window, Qt.LeftButton, Qt.NoModifier, end)
        QTest.qWait(90)
        self.assertFalse(self.item("dropIndicator").isVisible())
        self.assertTrue(self.button("handle-" + source).hasActiveFocus())

    def test_move_cancel_apply_reset_and_resize(self):
        self.open("list-detail")
        self.click("walk-1")
        self.assertEqual(self.window.property("selected"), 1)
        self.click("packingCheck")
        self.click("walkNote")
        event = QInputMethodEvent()
        event.setCommitString("한강에서 사진 찍기")
        self.app.sendEvent(self.item("walkNote"), event)
        self.assertEqual(self.item("walkNote").property("text"), "한강에서 사진 찍기")
        self.click("editLayout")
        self.assertFalse(self.item("walkNote").isEnabled())
        self.assertTrue(self.button("handle-route").hasActiveFocus())
        self.key(Qt.Key_Return)
        self.key(Qt.Key_Down)
        self.key(Qt.Key_Down)
        self.assertEqual(self.order(), ["route", "packing", "note"])
        self.assertTrue(self.item("dropIndicator").isVisible())
        self.key(Qt.Key_Space)
        self.assertEqual(self.order(), ["packing", "note", "route"])
        self.assertTrue(self.button("handle-route").hasActiveFocus())
        self.key(Qt.Key_Escape)
        self.assertEqual(self.order(), ["route", "packing", "note"])
        self.assertTrue(self.button("editLayout").hasActiveFocus())
        self.click("editLayout")
        self.drag("note", "packing", fraction=0.25, outside=True)
        self.assertEqual(self.order(), ["route", "packing", "note"])
        self.drag("note", "packing", fraction=0.25)
        self.click("applyLayout")
        self.assertEqual(self.order(), ["route", "note", "packing"])
        self.assertTrue(self.button("editLayout").hasActiveFocus())
        self.window.resize(1100, 620)
        QTest.qWait(100)
        self.assertFalse(self.item("mallowAdaptivePane").property("compact"))
        self.assertTrue(self.button("walk-1").property("checked"))
        self.click("walk-0")
        self.assertEqual(self.item("walkNote").property("text"), "")
        self.click("walk-1")
        self.assertTrue(self.button("packingCheck").property("checked"))
        self.assertEqual(self.item("walkNote").property("text"), "한강에서 사진 찍기")
        self.click("editLayout")
        self.click("resetLayout")
        self.click("applyLayout")
        self.assertEqual(self.order(), ["route", "packing", "note"])
        self.window.resize(320, 480)
        QTest.qWait(50)
        self.click("backToWalks")
        self.assertTrue(self.button("walk-1").hasActiveFocus())

    def test_drop_line_stays_visible_when_the_last_block_is_partly_clipped(self):
        self.open("list-detail", dark=True, high_contrast=True)
        self.window.resize(320, 513)
        QTest.qWait(80)
        self.click("walk-1")
        self.click("editLayout")
        self.drag("route", "note", fraction=0.5)
        self.assertEqual(self.order(), ["packing", "note", "route"])

    def test_orientation_change_cancels_a_drag(self):
        self.open("list-detail")
        self.click("walk-1")
        self.click("editLayout")
        handle = self.button("handle-route")
        start = handle.mapToScene(handle.boundingRect().center()).toPoint()
        note = self.item("block-note")
        end = note.mapToScene(note.boundingRect().center()).toPoint()
        QTest.mousePress(self.window, Qt.LeftButton, Qt.NoModifier, start)
        QTest.mouseMove(self.window, (start + end) / 2, 35)
        QTest.mouseMove(self.window, end, 35)
        QTest.qWait(40)
        self.assertTrue(self.item("dropIndicator").isVisible())
        self.window.resize(740, 480)
        QTest.qWait(80)
        self.assertFalse(self.item("dropIndicator").isVisible())
        QTest.mouseRelease(self.window, Qt.LeftButton, Qt.NoModifier, end)
        QTest.qWait(80)
        self.assertEqual(self.order(), ["route", "packing", "note"])

    def test_finger_drag_scrolls_to_last_block_before_drop(self):
        self.open("list-detail")
        self.window.resize(320, 360)
        QTest.qWait(80)
        self.click("walk-0")
        self.click("editLayout")
        # Use Qt Quick Test's registered touch device, not synthesized mouse input.
        component = QQmlComponent(qmlEngine(self.window))
        component.setData(b"""
            import QtQuick
            import QtTest 1.2
            TestEvent {
                property var finger
                function begin(handle) {
                    finger = touchEvent(handle)
                    finger.press(0, handle, handle.width / 2, handle.height / 2)
                    finger.commit()
                }
                function move(view, x, y) { finger.move(0, view, x, y); finger.commit() }
                function drop(view, x, y) { finger.release(0, view, x, y); finger.commit() }
            }""", QUrl())
        touch = component.create()
        self.assertIsNotNone(touch, component.errorString())
        viewport = self.item("editorViewport")
        x = round(viewport.width() / 2)
        y = round(viewport.height()) - 4
        touch.begin(self.button("handle-route"))
        touch.move(viewport, x, y // 2)
        QTest.qWait(40)
        touch.move(viewport, x, y)
        for _ in range(80):
            last = self.item("block-note")
            if last.mapToItem(viewport, QPointF(0, last.height())).y() <= viewport.height():
                break
            QTest.qWait(25)
        self.assertTrue(self.item("dropIndicator").isVisible())
        self.assertEqual(self.order(), ["route", "packing", "note"])
        touch.drop(viewport, x, y)
        QTest.qWait(100)
        self.assertEqual(self.order(), ["packing", "note", "route"])
        self.assertTrue(self.button("handle-route").hasActiveFocus())

    def test_begin_wide_and_narrow_during_edit(self):
        self.open("list-detail")
        self.window.resize(1100, 620)
        QTest.qWait(80)
        self.click("editLayout")
        self.drag("route", "packing", fraction=0.75)
        self.window.resize(320, 600)
        QTest.qWait(80)
        self.assertTrue(self.button("handle-route").hasActiveFocus())
        self.click("applyLayout")
        self.assertEqual(self.order(), ["packing", "route", "note"])
        self.click("editLayout")
        self.click("resetLayout")
        self.click("cancelLayout")
        self.assertEqual(self.order(), ["packing", "route", "note"])

    def test_escape_during_preedit_does_not_leave_detail(self):
        self.open("list-detail")
        self.click("walk-1")
        self.click("walkNote")
        field = self.item("walkNote")
        self.app.sendEvent(field, QInputMethodEvent("한", []))
        self.assertTrue(field.property("inputMethodComposing"))
        self.key(Qt.Key_Escape)
        self.assertTrue(field.hasActiveFocus())
        self.assertTrue(field.isVisible())
        # Simulate the input method ending composition. Normal back works again.
        self.app.sendEvent(field, QInputMethodEvent("", []))
        self.assertFalse(field.property("inputMethodComposing"))
        self.key(Qt.Key_Escape)
        self.assertTrue(self.button("walk-1").hasActiveFocus())

    def test_short_viewport_high_contrast(self):
        self.open("list-detail", dark=True, high_contrast=True)
        self.window.resize(320, 360)
        QTest.qWait(50)
        self.assertTrue(self.host.theme["highContrast"])
        self.click("walk-0")
        self.click("editLayout")
        self.key(Qt.Key_Tab)
        self.assertTrue(self.button("handle-packing").hasActiveFocus())
        self.key(Qt.Key_Space)
        self.key(Qt.Key_Up)
        self.key(Qt.Key_Escape)
        self.assertFalse(self.item("dropIndicator").isVisible())
        self.assertTrue(self.button("handle-packing").hasActiveFocus())
        self.assertEqual(self.order(), ["route", "packing", "note"])
        self.key(Qt.Key_Backtab)
        self.assertTrue(self.button("handle-route").hasActiveFocus())
        self.key(Qt.Key_Return)
        self.key(Qt.Key_Down)
        self.key(Qt.Key_Down)
        self.key(Qt.Key_Return)
        self.assertTrue(self.button("handle-route").hasActiveFocus())
        self.assertEqual(self.order(), ["packing", "note", "route"])

    def test_form_is_local_and_keyboard_operable(self):
        self.open("settings-form", dark=True, high_contrast=True)
        self.assertTrue(self.host.theme["dark"])
        self.click("profileName")
        self.item("profileName").setProperty("text", "  ")
        self.assertFalse(self.item("applyForm").isEnabled())
        self.item("profileName").setProperty("text", "산책 모임")
        self.key(Qt.Key_Tab)
        self.assertTrue(self.button("notifySwitch").hasActiveFocus())
        self.key(Qt.Key_Space)
        self.click("applyForm")
        self.assertIn("산책 모임", self.item("formStatus").property("text"))
        self.window.resize(1100, 720)
        QTest.qWait(50)
        self.assertLessEqual(self.item("profileName").width(), self.window.property("readingWidth"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
