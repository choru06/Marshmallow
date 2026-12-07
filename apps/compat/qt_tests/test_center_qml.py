# SPDX-License-Identifier: MIT
"""Separate Qt suite so the pure compat CI needs no PySide6."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_BACKEND", "software")
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtTest import QTest

from apps.compat.center import Center
from apps.compat.center_host import CenterHost, create_engine
from apps.compat.catalog import Catalog
from apps.compat.prefixes import PrefixManager


class CenterQmlTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        QQuickStyle.setStyle("Basic")
        cls.app = QGuiApplication.instance() or QGuiApplication([])

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.store = Catalog(root / "catalog")
        self.controller = Center(self.store, PrefixManager(root / "prefixes"))
        self.start = Mock(return_value=True)
        self.host = CenterHost(controller=self.controller, starter=self.start, reduced_motion=True)
        self.engine, url = create_engine(self.host)
        self.warnings = []
        self.engine.warnings.connect(lambda errors: self.warnings.extend(e.toString() for e in errors))
        self.engine.load(url)
        self.assertTrue(self.engine.rootObjects(), self.warnings)
        self.window = self.engine.rootObjects()[0]
        self.window.resize(360, 760)
        self.addCleanup(self.close)
        QTest.qWait(100)
        self.target = root / "demo.AppImage"
        self.target.write_bytes(b"\x7fELF" + b"\0" * 4 + b"AI\x02")
        self.target.chmod(0o700)
        self.patch = patch("apps.compat.center.general_user")
        self.patch.start()
        self.addCleanup(self.patch.stop)

    def close(self):
        self.host.shutdown()
        self.window.close()
        self.engine.deleteLater()
        QTest.qWait(30)

    def wait(self):
        for _ in range(200):
            QTest.qWait(10)
            if not self.host.busy:
                return
        self.fail("worker did not complete")

    def click(self, name):
        pending = [self.window.contentItem()]
        while pending:
            item = pending.pop()
            if item.objectName() == name:
                point = item.mapToScene(item.boundingRect().center())
                self.assertTrue(item.isVisible())
                QTest.mouseClick(self.window, Qt.MouseButton.LeftButton,
                                 Qt.KeyboardModifier.NoModifier,
                                 QPoint(round(point.x()), round(point.y())))
                QTest.qWait(20)
                return
            pending.extend(item.childItems())
        self.fail("missing visual item: " + name)

    def test_load_refresh_register_and_confirm(self):
        self.assertFalse(self.store.root.exists())
        self.click("refreshButton")
        self.wait()
        self.assertFalse(self.store.root.exists())
        self.host.registerApp("Demo", "appimage", str(self.target), "")
        self.wait()
        self.host.refresh()
        self.wait()
        row = self.host.overview["apps"][0]
        self.host.prepareApp(row["id"])
        self.wait()
        self.start.assert_not_called()
        token = self.host.proposal["token"]
        self.host.confirmApp("invalid")
        self.start.assert_not_called()
        self.click("confirmLaunch")
        self.wait()
        self.start.assert_called_once()
        self.assertIn("구동 여부는 확인되지", self.host.status)
        self.host.confirmApp(token)
        self.start.assert_called_once()
        self.assertFalse(self.warnings, self.warnings)

    def test_cancel_and_close_never_launch(self):
        self.host.registerApp("Demo", "appimage", str(self.target), "")
        self.wait()
        self.host.refresh()
        self.wait()
        self.host.prepareApp(self.host.overview["apps"][0]["id"])
        self.wait()
        token = self.host.proposal["token"]
        self.host.cancelProposal()
        self.host.confirmApp(token)
        self.assertFalse(self.host.proposal)
        self.start.assert_not_called()
        self.assertFalse(self.warnings, self.warnings)


if __name__ == "__main__":
    unittest.main()
