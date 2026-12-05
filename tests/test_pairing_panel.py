"""Real Qt event-order regressions for the pairing panel's process boundary.

Requires PySide6; Quickshell processes are replaced with a deterministic stub.
The production PairingPanel.qml and its controls are loaded without rewriting.
"""
import json
import os
from pathlib import Path
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_BACKEND", "software")

from PySide6.QtCore import QObject, QMetaObject, Q_ARG, QUrl, qInstallMessageHandler
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest

ROOT = Path(__file__).resolve().parents[1]
IDS = ["00000000-0000-0000-0000-000000000001", "00000000-0000-0000-0000-000000000002"]
APP = QGuiApplication.instance() or QGuiApplication([])


def value(obj, name):
    result = obj.property(name)
    return result.toVariant() if hasattr(result, "toVariant") else result


class PairingPanelTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="marshmallow-pair-panel-")
        self.addCleanup(temporary.cleanup)
        imports = Path(temporary.name)
        quickshell = imports / "Quickshell"
        io = quickshell / "Io"
        io.mkdir(parents=True)
        (quickshell / "qmldir").write_text("module Quickshell\nsingleton Quickshell 1.0 Quickshell.qml\n")
        (quickshell / "Quickshell.qml").write_text(
            'pragma Singleton\nimport QtQml\nQtObject { function iconPath(name, fallback) { return ""; }'
            ' function shellPath(path) { return "/fixture/" + path; } }\n')
        (io / "qmldir").write_text("module Quickshell.Io\nProcess 1.0 Process.qml\nStdioCollector 1.0 StdioCollector.qml\nFileView 1.0 FileView.qml\nsingleton TestFileStore 1.0 TestFileStore.qml\n"
                                  "singleton FileViewError 1.0 FileViewError.qml\n")
        for name in ("FileView.qml", "TestFileStore.qml", "FileViewError.qml"):
            (io / name).write_text((ROOT / "tests/qml/stubs/Quickshell/Io" / name).read_text())
        (io / "StdioCollector.qml").write_text(
            'import QtQml\nQtObject { property string text: ""; property bool waitForEnd: false }\n')
        (io / "Process.qml").write_text('''import QtQml
QtObject {
    objectName: "pairTestProcess"
    property var command: []
    property bool running: false
    property QtObject stdout
    signal exited(int code, int status)
    function complete(payload, runningFirst) {
        stdout.text = payload;
        if (runningFirst) running = false;
        exited(0, 0);
        if (!runningFirst) running = false;
    }
}
''')
        self.warnings = []
        previous = qInstallMessageHandler(lambda kind, context, message: self.warnings.append(message))
        self.addCleanup(lambda: qInstallMessageHandler(previous))
        self.view = QQuickView()
        self.addCleanup(self.view.deleteLater)
        self.view.engine().addImportPath(str(imports))
        self.view.setInitialProperties({"capability": True, "helperPath": "/fixture/pairctl.py", "reducedMotion": True})
        self.view.setSource(QUrl.fromLocalFile(str(ROOT / "companion-shell/PairingPanel.qml")))
        self.assertEqual(self.view.status(), QQuickView.Ready,
                         "\n".join(error.toString() for error in self.view.errors()))
        self.view.setResizeMode(QQuickView.SizeRootObjectToView)
        self.view.resize(760, 600)
        self.view.show()
        QTest.qWait(10)
        self.panel = self.view.rootObject()
        self.session = next(child for child in self.panel.findChildren(QObject)
                            if child.metaObject().indexOfProperty("pending") >= 0)
        self.helper = self.panel.findChild(QObject, "pairTestProcess")
        self.assertIsNotNone(self.helper)

    def complete(self, reply, running_first):
        self.assertTrue(QMetaObject.invokeMethod(self.helper, "complete",
                                                Q_ARG("QVariant", json.dumps(reply)),
                                                Q_ARG("QVariant", running_first)))
        QTest.qWait(30)

    def restore_and_refresh(self, running_first):
        self.session.setProperty("canRestore", True)
        self.session.setProperty("listed", True)
        self.session.setProperty("ratio", "2:1")
        self.session.setProperty("pending", "restore")
        self.helper.setProperty("running", True)
        self.complete({"ok": True, "canRestore": False, "message": "복원 완료"}, running_first)
        self.assertEqual(value(self.helper, "command"), ["python3", "/fixture/pairctl.py", "list", "1:1"])
        self.assertTrue(self.helper.property("running"))
        self.assertEqual(self.session.property("pending"), "list")
        self.assertTrue(self.panel.property("busy"))
        self.complete({"ok": True, "capability": True, "canRestore": False, "ratio": "1:1",
                       "windows": [], "liveIds": []}, running_first)
        self.assertEqual(self.session.property("message"), "복원 완료")
        self.assertFalse(self.panel.property("busy"))
        self.assertTrue(self.session.property("listed"))
        self.assertEqual(self.warnings, [])

    def test_exit_before_running_change_starts_one_fresh_list(self):
        self.restore_and_refresh(False)

    def test_running_change_before_exit_starts_one_fresh_list(self):
        self.restore_and_refresh(True)

    def test_survivor_keeps_restore_enabled_and_disables_swap(self):
        self.session.setProperty("pending", "list")
        self.helper.setProperty("running", True)
        self.complete({"ok": True, "capability": True, "canRestore": True,
                       "ratio": "1:1", "activeIds": IDS, "liveIds": [IDS[1]],
                       "windows": [{"id": IDS[1], "title": "남은 창", "eligible": True,
                                    "fits": [True, True], "output": "Virtual-1", "desktop": "desktop-1"}]}, False)
        swap = self.panel.findChild(QObject, "pairSwap")
        restore = self.panel.findChild(QObject, "pairRestore")
        ratio = self.panel.findChild(QObject, "pairRatio")
        self.assertFalse(swap.property("enabled"))
        self.assertFalse(ratio.property("enabled"))
        self.assertTrue(restore.property("enabled"))
        self.assertTrue(restore.property("visible"))
        self.assertFalse(self.panel.findChild(QObject, "pairApply").property("visible"))
        self.assertFalse(self.panel.findChild(QObject, "pairClear").property("visible"))
        self.assertEqual(value(self.session, "selected"), IDS)
        self.assertEqual(self.warnings, [])

    def visible_actions(self):
        return [name for name in ("pairApply", "pairRestore", "pairClear")
                if self.panel.findChild(QObject, name).property("visible")]

    def test_each_arrangement_state_shows_one_named_action(self):
        self.assertEqual(self.visible_actions(), ["pairApply"])
        self.assertEqual(self.panel.findChild(QObject, "pairApply").property("text"), "나란히 배치")
        self.session.setProperty("canRestore", True)
        self.assertEqual(self.visible_actions(), ["pairRestore"])
        self.session.setProperty("canClear", True)
        self.assertEqual(self.visible_actions(), ["pairClear"])
        clear = self.panel.findChild(QObject, "pairClear")
        self.assertEqual(clear.property("text"), "배치 기록 지우기")
        self.assertTrue(QMetaObject.invokeMethod(clear, "click"))
        self.assertEqual(value(self.helper, "command"), ["python3", "/fixture/pairctl.py", "restore"])
        self.assertEqual(self.warnings, [])

    def test_theme_type_scale_reaches_panel_text_and_buttons(self):
        self.panel.setProperty("theme", {"card": "#fff0f0", "ink": "#493239", "secondary": "#7b5d66",
                                         "tint": "#f5d1d8", "berry": "#934358", "fontFamily": "sans",
                                         "typeScale": {"caption": 20, "control": 23, "body": 24}})
        QTest.qWait(10)
        self.assertEqual(value(self.panel, "typeScale")["control"], 23)
        self.assertEqual(value(self.panel, "controlTheme")["typeScale"]["control"], 23)
        self.assertEqual(self.warnings, [])

    def test_unusable_helper_path_is_explained_plainly(self):
        self.panel.setProperty("helperPath", "pairctl.py")
        self.assertTrue(QMetaObject.invokeMethod(self.panel, "refresh"))
        self.assertEqual(self.session.property("message"),
                         "창을 나란히 놓는 기능을 시작하지 못했습니다. 다시 시도하세요.")
        self.assertFalse(self.helper.property("running"))


if __name__ == "__main__":
    unittest.main()
