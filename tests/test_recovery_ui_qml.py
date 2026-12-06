"""Offscreen production recovery window, real Qt inputs, no compositor actions."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('QT_QUICK_BACKEND', 'software')
from pathlib import Path
import sys
import tempfile
import unittest

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtTest import QTest, QSignalSpy

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'companion-shell/standalone'))
import recovery_ui


class Session:
    state = ('blocked', 3)
    def snapshot(self):
        return self.state
    def can_retry(self):
        return self.state[0] in ('ready', 'blocked')


class RecoveryQmlTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        QQuickStyle.setStyle('Basic')
        cls.app = QGuiApplication.instance() or QGuiApplication([])

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        doctor = Path(temp.name) / 'doctor.py'
        doctor.write_text('import json; print(json.dumps({"schema_version":1,"ok":False,"checks":'
                          '[{"title":"qs","message":"missing","hint":"install","status":"fail"}]}));raise SystemExit(1)')
        self.session = Session()
        self.host = recovery_ui.qt_controller()(self.session, doctor)
        self.engine = recovery_ui.make_engine(self.host)
        self.assertTrue(self.engine.rootObjects())
        self.window = self.engine.rootObjects()[0]
        self.window.resize(320, 700)
        self.window.show()
        self.warnings = []
        self.engine.warnings.connect(lambda errors: self.warnings.extend(e.toString() for e in errors))
        QTest.qWait(60)
        self.addCleanup(self.close)

    def close(self):
        self.window.close()
        self.host.close()
        self.engine.deleteLater()
        QTest.qWait(20)

    def item(self, name):
        from PySide6.QtCore import QObject
        item = self.window.findChild(QObject, name)
        self.assertIsNotNone(item, name)
        return item

    def test_diagnosis_and_retry_gate(self):
        spy = QSignalSpy(self.host.retryRequested)
        self.assertFalse(self.item('retryRecovery').property('enabled'))
        self.host.requestRetry(False)
        self.assertEqual(spy.count(), 0)
        self.host.diagnose()
        self.assertFalse(self.host.canRetry)
        for _ in range(100):
            if not self.host.busy:
                break
            QTest.qWait(20)
        self.assertFalse(self.host.busy)
        self.assertIn('필수 확인 1', self.host.report)
        checkbox = self.item('confirmRetry')
        self.assertGreaterEqual(checkbox.height(), 48)
        checkbox.forceActiveFocus()
        QTest.keyClick(self.window, Qt.Key.Key_Space)
        QTest.qWait(20)
        self.assertTrue(checkbox.property('checked'))
        self.assertTrue(self.item('retryRecovery').property('enabled'))
        self.session.state = ('active', None)
        self.host.requestRetry(True)
        self.assertEqual(spy.count(), 0)
        self.assertFalse(checkbox.property('checked'))
        self.session.state = ('ready', 0)
        self.host.refresh()
        self.host.requestRetry(True)
        self.host.requestRetry(True)
        self.assertEqual(spy.count(), 1)
        self.assertEqual(self.warnings, [])


if __name__ == '__main__':
    unittest.main()
