"""Offscreen update recovery panel with a disposable read-only installer fixture."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('QT_QUICK_BACKEND', 'software')
from PySide6.QtCore import QObject, QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtTest import QTest

HERE = Path(__file__).resolve().parents[1] / 'companion-shell/standalone'
sys.path.insert(0, str(HERE))
from update_recovery_ui import UpdateRecoveryController


class UpdateRecoveryQmlTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        QQuickStyle.setStyle('Basic')
        cls.app = QGuiApplication.instance() or QGuiApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.script = self.root / 'touch_session.py'
        self.controller = UpdateRecoveryController(root=self.root, timeout_ms=1000)
        self.engine = QQmlEngine()
        self.warnings = []
        self.engine.warnings.connect(lambda errors: self.warnings.extend(e.toString() for e in errors))
        self.component = QQmlComponent(self.engine, QUrl.fromLocalFile(str(HERE / 'RecoveryUpdateStatus.qml')))
        self.panel = self.component.createWithInitialProperties({'host': self.controller, 'expanded': True})
        self.assertIsNotNone(self.panel, '\n'.join(e.toString() for e in self.component.errors()))
        self.addCleanup(self.close)

    def close(self):
        self.controller.close()
        self.panel.deleteLater()
        QTest.qWait(20)

    def wait_result(self):
        for _ in range(100):
            if not self.controller.busy:
                break
            QTest.qWait(20)
        self.assertFalse(self.controller.busy)

    def item(self, name):
        result = self.panel.findChild(QObject, name)
        self.assertIsNotNone(result, name)
        return result

    def test_valid_then_invalid_status_clears_old_command(self):
        data = {'schemaVersion': 1, 'journal': 'none', 'installation': 'verified',
                'checkpoint': 'verified', 'optionalDriftCount': 0, 'next': 'rollback-preview'}
        self.script.write_text('import sys\nassert sys.argv[1:] == ["recovery-status","--standalone"]\n'
                               + 'print(' + repr(json.dumps(data)) + ')\n')
        self.controller.refresh()
        self.assertTrue(self.controller.busy)
        self.assertFalse(self.item('refreshUpdateRecovery').property('enabled'))
        self.wait_result()
        field = self.item('updateRecoveryCommand')
        self.assertTrue(field.property('readOnly'))
        self.assertIn('rollback --standalone', field.property('text'))
        self.assertNotIn('--apply', field.property('text'))
        self.script.write_text('print("invalid")\n')
        self.controller.refresh()
        self.assertEqual(self.controller.command, '')
        self.wait_result()
        self.assertEqual(field.property('text'), '')
        self.assertEqual(self.controller.summary, '')
        self.assertIn('확인하지 못했습니다', self.controller.message)
        self.assertEqual(self.warnings, [])

    def test_timeout_clears_status(self):
        self.script.write_text('import time; time.sleep(5)\n')
        self.controller.refresh()
        self.wait_result()
        self.assertEqual(self.controller.command, '')
        self.assertIn('확인하지 못했습니다', self.controller.message)


if __name__ == '__main__':
    unittest.main()
