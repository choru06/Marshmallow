#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Exercise memo persistence with real Qt input-method events, off screen."""
import argparse
import os
from pathlib import Path
import sys
import unittest

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QUICK_BACKEND"] = "software"
try:
    from PySide6.QtCore import QCoreApplication, QEvent, QObject, QUrl
    from PySide6.QtGui import QGuiApplication, QInputMethodEvent
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtTest import QTest
    HAS_QT = True
except ImportError:
    HAS_QT = False

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = b'''import QtQuick
import QtQuick.Controls
import "." as Shell
ApplicationWindow {
    id: fixture
    visible: true
    width: 480
    height: 400
    property bool showMemo: true
    property alias savedMemo: fixtureTheme.memo
    QtObject {
        id: fixtureTheme
        property string memo: ""
        property string settingsMessage: ""
        property color card: "#fff0f0"
        property color paper: "#fff8f8"
        property color secondary: "#7b5d66"
        property color ink: "#493239"
        property color berry: "#934358"
        property color tint: "#f5d1d8"
        property string fontFamily: "sans"
        property var typeScale: ({caption: 13, body: 16})
        function fontAxes(weight) { return {}; }
        function setOption(key, value) { if (key !== "memo") return false; memo = value; return true; }
    }
    QtObject { id: fixtureModel; property var theme: fixtureTheme }
    Loader {
        anchors.fill: parent
        active: fixture.showMemo
        sourceComponent: Shell.Memo { stateModel: fixtureModel }
    }
}'''


@unittest.skipUnless(HAS_QT, "PySide6 is required for actual Qt input-method events")
class MemoInputTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QGuiApplication.instance() or QGuiApplication([])

    def setUp(self):
        self.engine = QQmlApplicationEngine()
        # Memo's conditional retry action uses the shared shell TouchButton.
        self.engine.addImportPath(str(ROOT / "tests/qml/stubs"))
        self.warnings = []
        self.engine.warnings.connect(lambda errors: self.warnings.extend(error.toString() for error in errors))
        # A base URL imports the real Memo.qml without creating a fixture in the source tree.
        self.engine.loadData(FIXTURE, QUrl.fromLocalFile(str(ROOT / "companion-shell/memo-input-fixture.qml")))
        self.assertTrue(self.engine.rootObjects(), "Memo fixture failed to load")
        self.window = self.engine.rootObjects()[0]
        self.app.processEvents()
        self.note = self.window.findChild(QObject, "memoText")
        self.assertIsNotNone(self.note)

    def tearDown(self):
        self.window.setProperty("showMemo", False)
        self.window.close()
        self.engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.app.processEvents()
        self.assertEqual(self.warnings, [], "Memo emitted QML errors")

    def compose_after(self, text):
        self.note.setProperty("text", text)
        self.note.setProperty("cursorPosition", len(text))
        self.app.sendEvent(self.note, QInputMethodEvent("가", []))
        self.assertTrue(self.note.property("inputMethodComposing"))
        self.assertEqual(self.note.property("text"), text, "preedit must remain separate from committed text")

    def close_memo(self):
        self.window.setProperty("showMemo", False)
        self.app.processEvents()
        return self.window.property("savedMemo")

    def test_close_during_preedit_keeps_the_composing_syllable(self):
        self.compose_after("이미 입력한 메모 ")
        self.assertEqual(self.close_memo(), "이미 입력한 메모 가")

    def test_elapsed_save_timer_during_preedit_does_not_lose_text_on_close(self):
        self.compose_after("저장할 메모 ")
        QTest.qWait(850)  # Memo's debounce is 700 ms.
        self.assertTrue(self.note.property("inputMethodComposing"))
        self.assertEqual(self.window.property("savedMemo"), "", "regular save waits for composition")
        self.assertEqual(self.close_memo(), "저장할 메모 가")

    def test_committing_korean_preedit_before_close_saves_complete_text(self):
        self.compose_after("메모 ")
        event = QInputMethodEvent()
        event.setCommitString("가")
        self.app.sendEvent(self.note, event)
        self.assertFalse(self.note.property("inputMethodComposing"))
        self.assertEqual(self.note.property("text"), "메모 가")
        self.assertEqual(self.close_memo(), "메모 가")

    def test_close_without_composition_flushes_unsaved_text(self):
        self.note.setProperty("text", "새 메모 🍓")
        self.assertEqual(self.close_memo(), "새 메모 🍓")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--require-runtime", action="store_true")
    options, remaining = parser.parse_known_args()
    if options.require_runtime and not HAS_QT:
        sys.exit("실패: 메모 입력 검사에는 PySide6 런타임이 필요합니다.")
    unittest.main(argv=[sys.argv[0], *remaining])
