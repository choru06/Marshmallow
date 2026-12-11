"""Offscreen production recovery window, real Qt inputs, no compositor actions."""
import os
import json
import time
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('QT_QUICK_BACKEND', 'software')
from pathlib import Path
import sys
import tempfile
import unittest

from shiboken6 import delete, isValid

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
        self.config = Path(temp.name) / 'config'
        self.runtime = Path(temp.name) / 'runtime'
        self.config.mkdir(mode=0o700)
        self.runtime.mkdir(mode=0o700)
        self.settings = self.config / 'marshmallow-touch.json'
        self.settings.write_text(json.dumps({'schemaVersion': 5, 'flavour': 'Mint', 'memo': 'private'}))
        # The snapshot store rejects group/other-writable settings files,
        # so pin the fixture to 0600 instead of inheriting the umask
        # (e.g. 0007 creates 0660 and makes every snapshot fail).
        # Later write_text calls truncate this file and keep its mode.
        os.chmod(self.settings, 0o600)
        self.host = recovery_ui.qt_controller()(self.session, doctor, snapshot_config=self.config,
                                                snapshot_runtime=self.runtime)
        self.warnings = []
        self.engine = recovery_ui.make_engine(self.host, lambda errors: self.warnings.extend(e.toString() for e in errors))
        self.addCleanup(self.close)
        self.assertTrue(self.engine.rootObjects())
        self.window = self.engine.rootObjects()[0]
        self.window.resize(320, 700)
        self.window.show()
        QTest.qWait(60)

    def close(self):
        # Stop the workers before releasing the controller, and destroy the
        # QML engine (which owns the window) while that controller is alive.
        # qWait() alone does not guarantee DeferredDelete delivery.
        if isValid(self.engine):
            self.host.close()
            delete(self.engine)
        if isValid(self.host):
            delete(self.host)
        self.app.processEvents()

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

    def test_copy_report_requires_completed_diagnosis_and_explicit_action(self):
        clipboard = QGuiApplication.clipboard()
        previous = clipboard.text()
        self.addCleanup(clipboard.setText, previous)
        clipboard.setText('unchanged')
        copy = self.item('copyRecoveryReport')
        self.assertFalse(copy.property('enabled'))
        self.assertFalse(self.host.copyReport(self.host.report))
        self.host.diagnose()
        self.assertFalse(copy.property('enabled'))
        for _ in range(100):
            if not self.host.busy:
                break
            QTest.qWait(20)
        self.assertTrue(self.host.reportReady)
        self.assertTrue(copy.property('enabled'))
        self.assertGreaterEqual(copy.height(), 48)
        self.assertEqual(clipboard.text(), 'unchanged')
        self.assertFalse(self.host.copyReport('stale report'))
        self.assertEqual(clipboard.text(), 'unchanged')
        copy.forceActiveFocus()
        QTest.keyClick(self.window, Qt.Key.Key_Space)
        QTest.qWait(20)
        self.assertEqual(clipboard.text(), self.host.report)
        self.assertTrue(self.host.reportCopied)
        self.assertIn('복사됨', copy.property('text'))
        self.host.doctor.write_text("print('invalid report')")
        self.host.diagnose()
        self.assertFalse(self.host.reportReady)
        self.assertFalse(self.host.reportCopied)
        for _ in range(100):
            if not self.host.busy:
                break
            QTest.qWait(20)
        self.assertFalse(self.host.reportReady)
        self.assertFalse(copy.property('enabled'))
        self.assertFalse(self.host.copyReport(self.host.report))
        self.assertIn('필수 확인 1', clipboard.text())
        self.assertEqual(self.warnings, [])

    def wait_snapshot(self):
        # Pump Qt completion timers while explicitly yielding the GIL to the
        # Python snapshot worker. Use a wall-clock deadline on loaded runners.
        deadline = time.monotonic() + 10
        while self.host.snapshotBusy and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.01)
        self.assertFalse(self.host.snapshotBusy, 'snapshot worker did not complete before deadline')

    def test_snapshot_preview_and_restore(self):
        self.item('openSnapshots').forceActiveFocus()
        QTest.keyClick(self.window, Qt.Key.Key_Space)
        QTest.qWait(20)
        self.assertTrue(self.item('createSnapshot').property('visible'))
        self.host.createSnapshot()
        self.assertTrue(self.host.snapshotBusy)
        self.assertFalse(self.host.canRetry)
        self.wait_snapshot()
        self.assertIn('보관했습니다', self.host.snapshotMessage)
        self.settings.write_text(json.dumps({'schemaVersion': 5, 'flavour': 'Cream', 'memo': 'private'}))
        self.host.refreshSnapshots()
        self.wait_snapshot()
        self.assertEqual(len(self.host.snapshotRows), 1)
        self.host.selectSnapshot(0)
        self.host.setSnapshotGroup(1, True)
        self.host.previewSnapshot()
        self.wait_snapshot()
        self.assertIn('테마 팔레트', self.host.snapshotPreview)
        self.assertFalse(self.item('restoreSnapshot').property('enabled'))
        self.host.restoreSnapshot(False)
        self.assertEqual(json.loads(self.settings.read_text())['flavour'], 'Cream')
        confirm = self.item('confirmSnapshot')
        confirm.forceActiveFocus()
        QTest.keyClick(self.window, Qt.Key.Key_Space)
        QTest.qWait(20)
        self.assertTrue(confirm.property('checked'))
        self.assertTrue(self.item('restoreSnapshot').property('enabled'))
        self.host.setSnapshotGroup(2, True)
        self.assertFalse(confirm.property('checked'))
        self.assertFalse(self.host.canApplySnapshot)
        self.host.previewSnapshot()
        self.wait_snapshot()
        self.host.restoreSnapshot(True)
        self.assertTrue(self.host.snapshotBusy)
        self.wait_snapshot()
        self.assertIn('복원했습니다', self.host.snapshotMessage)
        self.assertEqual(json.loads(self.settings.read_text()), {'schemaVersion': 5, 'flavour': 'Mint', 'memo': 'private'})
        self.assertEqual(self.warnings, [])

    def test_controller_metaobject_and_snapshot_catalog_have_independent_lifetimes(self):
        self.assertIs(type(self.host), recovery_ui.qt_controller())
        self.assertIs(recovery_ui.qt_controller(), recovery_ui.qt_controller())
        self.assertGreaterEqual(self.host.metaObject().indexOfSignal("snapshotChanged()"), 0)
        self.assertGreaterEqual(self.host.metaObject().indexOfSignal("snapshotListChanged()"), 0)
        catalog = QSignalSpy(self.host.snapshotListChanged)
        self.host.createSnapshot()
        self.wait_snapshot()
        self.host.refreshSnapshots()
        self.wait_snapshot()
        chooser = self.item('snapshotChooser')
        self.assertEqual(chooser.property('count'), 1)
        self.assertEqual(self.host.snapshotLabels, [self.host.snapshotRows[0]['label']])
        before = catalog.count()
        self.host.selectSnapshot(0)
        self.host.setSnapshotGroup(1, True)
        self.assertEqual(catalog.count(), before)
        self.assertEqual(chooser.property('count'), 1)
        self.assertEqual(self.warnings, [])
        # Invalid rows must not leave a partially published list or stale approval.
        with self.assertRaises(ValueError):
            self.host._publish_snapshot_rows([{'id': 'bad'}])
        self.assertEqual(self.host.snapshotLabels, [])
        self.assertEqual(self.host.snapshotIndex, -1)
        self.assertFalse(self.host.canApplySnapshot)
        self.assertEqual(chooser.property('count'), 0)

    def test_collapsing_snapshot_section_retires_confirmation(self):
        toggle = self.item('openSnapshots')
        toggle.forceActiveFocus()
        QTest.keyClick(self.window, Qt.Key.Key_Space)
        self.host.createSnapshot()
        self.wait_snapshot()
        self.settings.write_text(json.dumps({'schemaVersion': 5, 'flavour': 'Cream'}))
        self.host.refreshSnapshots()
        self.wait_snapshot()
        self.host.selectSnapshot(0)
        self.host.setSnapshotGroup(1, True)
        self.host.previewSnapshot()
        self.wait_snapshot()
        confirm = self.item('confirmSnapshot')
        confirm.forceActiveFocus()
        QTest.keyClick(self.window, Qt.Key.Key_Space)
        self.assertTrue(confirm.property('checked'))
        self.assertTrue(self.item('restoreSnapshot').property('enabled'))
        toggle.forceActiveFocus()
        QTest.keyClick(self.window, Qt.Key.Key_Space)
        self.assertFalse(confirm.property('checked'))
        self.assertFalse(self.item('restoreSnapshot').property('enabled'))
        QTest.keyClick(self.window, Qt.Key.Key_Space)
        self.assertTrue(self.host.canApplySnapshot)
        self.assertFalse(confirm.property('checked'))
        self.assertFalse(self.item('restoreSnapshot').property('enabled'))
        self.assertEqual(json.loads(self.settings.read_text())['flavour'], 'Cream')
        self.assertEqual(self.warnings, [])

    def test_snapshot_chooser_label_tracks_selection_and_refresh(self):
        chooser = self.item('snapshotChooser')
        placeholder = '복원할 시점 선택'
        self.assertEqual(chooser.property('displayText'), placeholder)
        self.host.createSnapshot()
        self.wait_snapshot()
        self.host.refreshSnapshots()
        self.wait_snapshot()
        self.app.processEvents()
        self.assertEqual(chooser.property('count'), 1)
        self.assertEqual(chooser.property('displayText'), placeholder)
        self.host.selectSnapshot(0)
        self.app.processEvents()
        self.assertEqual(chooser.property('displayText'), self.host.snapshotRows[0]['label'])
        self.host.selectSnapshot(99)
        self.app.processEvents()
        self.assertEqual(chooser.property('displayText'), placeholder)
        self.host.selectSnapshot(0)
        self.host.refreshSnapshots()
        self.app.processEvents()
        self.assertEqual(chooser.property('displayText'), placeholder)
        self.wait_snapshot()
        self.app.processEvents()
        self.assertEqual(self.host.snapshotIndex, -1)
        self.assertEqual(chooser.property('displayText'), placeholder)
        self.assertEqual(self.warnings, [])

    def test_active_session_revokes_preview(self):
        self.host.createSnapshot()
        self.wait_snapshot()
        self.settings.write_text(json.dumps({'schemaVersion': 5, 'flavour': 'Cream'}))
        self.host.refreshSnapshots()
        self.wait_snapshot()
        self.host.selectSnapshot(0)
        self.host.setSnapshotGroup(1, True)
        self.host.previewSnapshot()
        self.wait_snapshot()
        self.assertTrue(self.host.canApplySnapshot)
        self.session.state = ('active', None)
        self.host.restoreSnapshot(True)
        self.assertFalse(self.host.snapshotBusy)
        self.assertFalse(self.host.canApplySnapshot)
        self.assertEqual(json.loads(self.settings.read_text())['flavour'], 'Cream')

    def test_optional_update_panel_does_not_require_backend(self):
        loader = self.item('updateRecoveryLoader')
        available = all(path.is_file() for path in (
            recovery_ui.HERE.parents[1] / 'touch_rollback.py',
            recovery_ui.HERE.parents[1] / 'touch_session.py',
            recovery_ui.HERE / 'RecoveryUpdateStatus.qml',
            recovery_ui.HERE / 'update_recovery_model.py',
            recovery_ui.HERE / 'update_recovery_ui.py'))
        self.assertEqual(self.host.updateRecovery is not None, available)
        if available:
            self.assertTrue(loader.property('visible'))
            self.assertIsNotNone(self.item('openUpdateRecovery'))
            self.assertFalse(self.host.updateRecovery.busy)
        else:
            self.assertFalse(loader.property('visible'))
            self.assertIsNone(loader.property('item'))
        self.assertEqual(self.warnings, [])


if __name__ == '__main__':
    unittest.main()
