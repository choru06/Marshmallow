#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Exercise the production QML task monitor with real Qt model-change signals.

The model is a substitute for Plasma's task service, so this needs Qt but no
KWin session. No window titles or user desktop state are read.
"""
import argparse
from enum import IntEnum
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_BACKEND", "software")

try:
    from PySide6.QtCore import (QAbstractListModel, QCoreApplication, QEnum,
                               QModelIndex, QObject, Property, QRect, QRectF, Signal, Slot)
    from PySide6.QtQml import QQmlComponent, QQmlEngine, qmlRegisterType, qmlRegisterUncreatableType
except ImportError:
    if "--require-runtime" in sys.argv:
        raise SystemExit("PySide6 is required for the window-state tests")
    print("SKIP: PySide6 is unavailable; use --require-runtime in CI")
    raise SystemExit(0)


ROOT = Path(__file__).resolve().parents[1]


class AbstractTasksModel(QObject):
    class Roles(IntEnum):
        AppId = 257
        IsActive = 258
        IsFullScreen = 259
        IsMaximized = 260
        IsMinimized = 261
        ScreenGeometry = 262
        Caption = 263
        IsDemandingAttention = 264
        WinIdList = 265
        IsExcludedFromCapture = 266

    QEnum(Roles)


ROLE = AbstractTasksModel.Roles


class TasksModel(QAbstractListModel):
    """Only the published model surface consumed by ActiveWindowMonitor."""
    class Modes(IntEnum):
        GroupDisabled = 0
        SortDisabled = 1

    QEnum(Modes)
    activeTaskChanged = Signal()
    countChanged = Signal()
    instances = []

    def __init__(self, parent=None):
        super().__init__(parent)
        self.rows = []
        self.active_row = -1
        self.activated = []
        self.anchors = []
        self.read_roles = []
        self._group = 0
        self._sort = 0
        self._launchers = []
        self.instances.append(self)

    groupMode = Property(int, lambda self: self._group, lambda self, value: setattr(self, "_group", value))
    sortMode = Property(int, lambda self: self._sort, lambda self, value: setattr(self, "_sort", value))
    launcherList = Property("QVariantList", lambda self: self._launchers,
                            lambda self, value: setattr(self, "_launchers", value))
    count = Property(int, lambda self: len(self.rows), notify=countChanged)
    activeTask = Property(QModelIndex, lambda self: self.index(self.active_row, 0), notify=activeTaskChanged)

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def roleNames(self):
        return {int(role): role.name.encode() for role in ROLE}

    @Slot(QModelIndex, int, result="QVariant")
    def data(self, index, role):
        self.read_roles.append(role)
        return self.rows[index.row()].get(role) if index.isValid() else None

    @Slot(int, result=QModelIndex)
    def makeModelIndex(self, row):
        return self.index(row, 0)

    @Slot(QModelIndex)
    def requestActivate(self, index):
        if index.isValid():
            self.activated.append(index.row())

    @Slot(QModelIndex, QRect, QObject)
    def requestPublishDelegateGeometry(self, index, geometry, delegate):
        if index.isValid():
            self.anchors.append((index.row(), geometry, delegate))

    def reset_rows(self, rows, active=-1):
        self.beginResetModel()
        self.rows = [{ROLE.AppId: app_id, ROLE.IsActive: i == active,
                      ROLE.IsFullScreen: False, ROLE.IsMaximized: False,
                      ROLE.IsMinimized: False, ROLE.ScreenGeometry: QRectF(0, 0, 1280, 800),
                      ROLE.WinIdList: [str(i + 1)], ROLE.IsExcludedFromCapture: False}
                     for i, app_id in enumerate(rows)]
        self.active_row = active
        self.endResetModel()
        self.countChanged.emit()
        self.activeTaskChanged.emit()
        self.activated.clear()
        self.anchors.clear()
        self.read_roles.clear()

    def change(self, row, values, roles=None):
        self.rows[row].update(values)
        self.dataChanged.emit(self.index(row, 0), self.index(row, 0),
                              list(values) if roles is None else roles)


qmlRegisterType(TasksModel, "org.kde.taskmanager", 1, 0, "TasksModel")
qmlRegisterUncreatableType(AbstractTasksModel, "org.kde.taskmanager", 1, 0,
                          "AbstractTasksModel", "Roles only")


class WindowStateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QCoreApplication.instance() or QCoreApplication([])
        cls.folder = tempfile.TemporaryDirectory(prefix="mm-window-state-")
        work = Path(cls.folder.name)
        module = work / "state"
        module.mkdir()
        for name in ("ActiveWindowMonitor.qml", "WindowStateLogic.js"):
            shutil.copy2(ROOT / "companion-shell/window-state" / name, module)
        (module / "qmldir").write_text("singleton ActiveWindowMonitor 1.0 ActiveWindowMonitor.qml\n", encoding="utf-8")
        cls.engine = QQmlEngine()
        cls.warnings = []
        cls.engine.warnings.connect(lambda warnings: cls.warnings.extend(str(w) for w in warnings))
        cls.component = QQmlComponent(cls.engine)
        cls.component.setData(b'import QtQml\nimport "state" as State\nQtObject { property QtObject monitor: State.ActiveWindowMonitor; property QtObject delegate: QtObject { property bool visible: true; property real width: 48; property real height: 48; function mapToGlobal(x,y) { return Qt.point(100+x,700+y) } } }',
                              (work / "Harness.qml").as_uri())
        cls.harness = cls.component.create()
        if not cls.harness:
            raise AssertionError("\n".join(str(error) for error in cls.component.errors()))
        cls.monitor = cls.harness.property("monitor")
        cls.tasks = TasksModel.instances[-1]

    @classmethod
    def tearDownClass(cls):
        cls.harness.deleteLater()
        cls.engine.deleteLater()
        cls.app.processEvents()
        cls.folder.cleanup()

    def setUp(self):
        self.tasks.reset_rows([])
        self.warnings.clear()

    def tearDown(self):
        self.assertEqual(self.warnings, [], "QML emitted warnings")

    def ids(self):
        return self.monitor.property("appIds").toVariant()

    def test_inactive_window_identity_arrives_after_insertion(self):
        self.tasks.reset_rows(["org.kde.konsole", ""], active=0)
        self.assertEqual(self.ids(), ["org.kde.konsole"])
        self.tasks.change(1, {ROLE.AppId: "org.kde.dolphin.desktop"})
        self.assertEqual(self.ids(), ["org.kde.konsole", "org.kde.dolphin"])
        self.assertEqual(self.monitor.property("activeAppId"), "org.kde.konsole")
        self.assertTrue(self.monitor.activateApp("org.kde.dolphin"))
        self.assertEqual(self.tasks.activated, [1])

    def test_native_anchor_uses_only_matching_local_rows_and_finite_delegate(self):
        self.tasks.reset_rows(["org.kde.kate", "org.kde.kate", "org.kde.konsole"])
        self.tasks.change(1, {ROLE.ScreenGeometry: QRectF(1280, 0, 1280, 800)})
        delegate = self.harness.property("delegate")
        output = QRectF(0, 0, 1280, 800)
        self.assertTrue(self.monitor.publishAppAnchor("org.kde.kate", output, delegate))
        self.assertEqual([a[0] for a in self.tasks.anchors], [0])
        self.assertEqual(self.tasks.anchors[0][1], QRect(100, 700, 48, 48))
        self.assertEqual(self.tasks.anchors[0][2], delegate)
        self.assertFalse(self.monitor.publishAppAnchor("missing", output, delegate))
        delegate.setProperty("visible", False)
        self.assertFalse(self.monitor.publishAppAnchor("org.kde.kate", output, delegate))
        delegate.setProperty("visible", True)
        self.assertFalse(self.monitor.publishAppAnchor("org.kde.kate", QRectF(), delegate))
        self.assertEqual(len(self.tasks.anchors), 1)

    def test_window_key_follows_the_real_model_role(self):
        self.tasks.reset_rows(["org.kde.kate", "org.kde.kate"], active=0)
        self.assertEqual(self.monitor.property("activeKey"), "1")
        self.assertEqual(self.monitor.windowKey(1), "2")
        revision = self.monitor.property("windowRevision")
        self.tasks.change(0, {ROLE.WinIdList: ["42"]})
        self.assertEqual(self.monitor.property("activeKey"), "42")
        self.assertGreater(self.monitor.property("windowRevision"), revision)
        self.tasks.change(0, {ROLE.WinIdList: ["0xabc"]})
        self.assertEqual(self.monitor.property("activeKey"), "0xabc")
        # A grouped or malformed identity must not select one window by guess.
        self.tasks.change(0, {ROLE.WinIdList: ["0xabc", "0xdef"]})
        self.assertEqual(self.monitor.property("activeKey"), "")
        self.tasks.change(0, {ROLE.WinIdList: ["invalid"]})
        self.assertEqual(self.monitor.property("activeKey"), "")

    def test_active_window_identity_updates_without_focus_change(self):
        self.tasks.reset_rows([""], active=0)
        self.tasks.change(0, {ROLE.AppId: "org.kde.kate.desktop"})
        self.assertEqual(self.monitor.property("activeAppId"), "org.kde.kate")
        self.assertEqual(self.ids(), ["org.kde.kate"])

    def test_identity_updates_while_no_window_is_active(self):
        self.tasks.reset_rows([""])
        self.tasks.change(0, {ROLE.AppId: "org.kde.konsole"})
        self.assertEqual(self.ids(), ["org.kde.konsole"])
        self.assertEqual(self.monitor.property("activeAppId"), "")

    def test_empty_roles_refresh_identity_and_window_state(self):
        self.tasks.reset_rows(["old"], active=0)
        self.tasks.change(0, {ROLE.AppId: "new", ROLE.IsMaximized: True}, roles=[])
        self.assertEqual(self.ids(), ["new"])
        self.assertEqual(self.monitor.property("activeAppId"), "new")
        self.assertTrue(self.monitor.property("expanded"))

    def test_reassigned_identity_deduplicates_and_clears_old_id(self):
        self.tasks.reset_rows(["org.kde.kate", "unknown"], active=1)
        self.tasks.change(1, {ROLE.AppId: "org.kde.kate"})
        self.assertEqual(self.ids(), ["org.kde.kate"])
        self.assertFalse(self.monitor.activateApp("unknown"))
        self.tasks.change(1, {ROLE.AppId: ""})
        self.assertEqual(self.ids(), ["org.kde.kate"])
        self.assertEqual(self.monitor.property("activeAppId"), "")

    def test_caption_updates_do_not_read_titles_or_scan_tasks(self):
        self.tasks.reset_rows(["org.kde.kate", "org.kde.konsole"], active=0)
        self.tasks.change(0, {ROLE.Caption: "not read by the shell"})
        self.tasks.change(1, {ROLE.Caption: "also not read"})
        self.assertEqual(self.tasks.read_roles, [])

    def test_non_identity_state_updates_keep_dock_and_fullscreen_current(self):
        self.tasks.reset_rows(["org.kde.kate", "org.kde.konsole"], active=0)
        self.tasks.change(1, {ROLE.IsMaximized: True})
        self.assertFalse(self.monitor.property("expanded"))
        self.assertEqual(self.tasks.read_roles, [])
        self.tasks.change(0, {ROLE.IsFullScreen: True})
        self.assertTrue(self.monitor.property("expanded"))
        self.assertTrue(self.monitor.property("fullscreen"))
        self.assertEqual(self.ids(), ["org.kde.kate", "org.kde.konsole"])

    def test_attention_follows_only_its_own_role(self):
        self.tasks.reset_rows(["org.kde.kate", "org.kde.konsole", "org.kde.konsole"], active=0)
        self.assertEqual(self.monitor.property("attentionIds").toVariant(), [])
        self.tasks.change(1, {ROLE.IsDemandingAttention: True})
        self.tasks.change(2, {ROLE.IsDemandingAttention: True})
        self.assertEqual(self.monitor.property("attentionIds").toVariant(), ["org.kde.konsole"])
        self.tasks.read_roles.clear()
        self.tasks.change(0, {ROLE.Caption: "not read by the shell"})
        self.assertEqual(self.tasks.read_roles, [])
        self.tasks.change(1, {ROLE.IsDemandingAttention: False})
        self.assertEqual(self.monitor.property("attentionIds").toVariant(), ["org.kde.konsole"])
        self.tasks.change(2, {ROLE.IsDemandingAttention: False})
        self.assertEqual(self.monitor.property("attentionIds").toVariant(), [])
        self.tasks.change(0, {ROLE.IsDemandingAttention: True})
        self.assertEqual(self.monitor.property("attentionIds").toVariant(), ["org.kde.kate"])
        self.tasks.reset_rows([])
        self.assertEqual(self.monitor.property("attentionIds").toVariant(), [])

    def test_reset_clears_running_apps_and_active_state(self):
        self.tasks.reset_rows(["org.kde.kate"], active=0)
        self.tasks.change(0, {ROLE.IsMaximized: True})
        self.tasks.reset_rows([])
        self.assertEqual(self.ids(), [])
        self.assertEqual(self.monitor.property("activeAppId"), "")
        self.assertFalse(self.monitor.property("expanded"))
        self.assertFalse(self.monitor.property("fullscreen"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--require-runtime", action="store_true")
    options, remaining = parser.parse_known_args()
    unittest.main(argv=[sys.argv[0], *remaining])
