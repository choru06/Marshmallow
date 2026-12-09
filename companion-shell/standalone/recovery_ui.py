#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Minimal ordinary Wayland recovery window, independent of Quickshell and theme settings."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import fcntl
from functools import lru_cache
import os
from pathlib import Path
import stat
import sys

sys.dont_write_bytecode = True
from recovery_ui_model import MAX_REPORT, RecoverySession, parse_report, report_copy_text, retry_command
from session_start_guard import DIR_FLAGS
from snapshot_ui_model import Selection, config_path, execute

HERE = Path(__file__).resolve().parent
DIAGNOSTIC_MS = 15000


@contextmanager
def installed_guard(root):
    # Avoid native app/theme imports; recovery should survive their failure.
    if root.parent.name != 'marshmallow-standalone':
        yield
        return
    before = root.lstat()
    fd = os.open(root.parent, DIR_FLAGS)
    try:
        fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        after = root.lstat()
        if not stat.S_ISDIR(after.st_mode) or (before.st_dev, before.st_ino) != (after.st_dev, after.st_ino):
            raise ValueError('installation changed')
        yield
    finally:
        os.close(fd)


def optional_update_controller(parent):
    # A separately released update backend may not be installed yet. Never
    # make the basic recovery window depend on it.
    root = HERE.parents[1]
    required = (root / 'touch_session.py', root / 'touch_rollback.py',
                HERE / 'update_recovery_model.py', HERE / 'update_recovery_ui.py',
                HERE / 'RecoveryUpdateStatus.qml')
    if not all(path.is_file() for path in required):
        return None
    try:
        from update_recovery_ui import UpdateRecoveryController
    except ImportError:
        print('업데이트 복구 패널을 불러오지 못했습니다.', file=sys.stderr)
        return None
    return UpdateRecoveryController(parent, root=root)


@lru_cache(maxsize=1)
def qt_controller():
    # Keep one Python type and Qt metaobject for the process lifetime. The
    # recovery model may be created repeatedly by Qt integration tests.
    from PySide6.QtCore import QObject, Property, QProcess, QProcessEnvironment, QTimer, Signal, Slot
    from PySide6.QtGui import QGuiApplication

    class Controller(QObject):
        changed = Signal()
        reportChanged = Signal()
        retryRequested = Signal()
        snapshotChanged = Signal()
        snapshotListChanged = Signal()

        def __init__(self, session, doctor=HERE.parent / 'doctor.py', *, snapshot_config=None, snapshot_runtime=None):
            super().__init__()
            self.session = session
            self.doctor = doctor
            self._state = ('unavailable', None)
            self._report = '환경 점검을 선택하면 필요한 파일과 서비스의 상태를 확인합니다.'
            self._report_ready = False
            self._report_copied = False
            self._busy = False
            self.requested = False
            self._raw = bytearray()
            self._failed = False
            self._selection = Selection()
            self._snapshot_config = config_path() if snapshot_config is None else snapshot_config
            self._snapshot_runtime = getattr(session, 'runtime', '') if snapshot_runtime is None else snapshot_runtime
            self._snapshot_future = None
            self._snapshot_job = None
            self._snapshot_epoch = 0
            self._snapshot_notice = '목록을 불러오거나 현재 설정을 보관할 수 있습니다.'
            self._snapshot_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='recovery-snapshot')
            self._snapshot_timer = QTimer(self)
            self._snapshot_timer.timeout.connect(self._finish_snapshot)
            self._update_recovery = optional_update_controller(self)
            if self._update_recovery is not None:
                self._update_recovery.changed.connect(self._update_changed)
            self.process = QProcess(self)
            self.process.setStandardErrorFile(QProcess.nullDevice())
            self.process.readyReadStandardOutput.connect(self._read)
            self.process.finished.connect(self._finished)
            self.process.errorOccurred.connect(self._error)
            self.deadline = QTimer(self)
            self.deadline.setSingleShot(True)
            self.deadline.timeout.connect(self._timeout)
            self.refresh()
            self.poll = QTimer(self)
            self.poll.timeout.connect(self.refresh)
            self.poll.start(2000)

        @Property(str, notify=changed)
        def stateText(self):
            state, count = self._state
            return {'ready': '일반 실행 가능', 'blocked': '반복 실패로 일반 실행 제한',
                    'active': '셸 실행 또는 시작 보호 작업 진행 중',
                    'unavailable': '세션 또는 실패 기록 확인 불가'}[state]

        @Property(str, notify=changed)
        def countText(self):
            count = self._state[1]
            return '최근 초기 종료: 미확인' if count is None else f'최근 초기 종료: {count}/3회'

        @Property(bool, notify=changed)
        def busy(self):
            return self._busy or self.snapshotBusy or bool(self._update_recovery is not None and self._update_recovery.busy)

        @Property(QObject, constant=True)
        def updateRecovery(self):
            return self._update_recovery

        def _update_changed(self):
            if self._update_recovery.busy:
                self._selection.invalidate()
            self.snapshotChanged.emit()
            self.changed.emit()

        @Property(bool, notify=changed)
        def canRetry(self):
            return not self.busy and not self.requested and self._state[0] in ('ready', 'blocked')

        @Property(str, notify=reportChanged)
        def report(self):
            return self._report

        @Property(bool, notify=reportChanged)
        def reportReady(self):
            return self._report_ready

        @Property(bool, notify=reportChanged)
        def reportCopied(self):
            return self._report_copied

        @Slot(str, result=bool)
        def copyReport(self, expected):
            text = report_copy_text(self._report, expected, self._report_ready and not self._busy)
            if text is None:
                return False
            clipboard = QGuiApplication.clipboard()
            if clipboard is None:
                return False
            clipboard.setText(text)
            self._report_copied = True
            self.reportChanged.emit()
            return True

        @Slot()
        def refresh(self):
            state = self.session.snapshot()
            if state != self._state:
                self._state = state
                self._snapshot_epoch += 1
                self._selection.invalidate()
                self.snapshotChanged.emit()
                self.changed.emit()

        def _set_report(self, text, ready=False):
            self._report = text
            self._report_ready = ready
            self._report_copied = False
            self.reportChanged.emit()

        @Slot()
        def diagnose(self):
            if self.busy or self.requested:
                return
            self._raw.clear()
            self._failed = False
            self._busy = True
            self._selection.invalidate()
            self.snapshotChanged.emit()
            self.changed.emit()
            self._set_report('환경을 점검하고 있습니다…')
            env = QProcessEnvironment.systemEnvironment()
            env.insert('MARSHMALLOW_STANDALONE', '1')
            self.process.setProcessEnvironment(env)
            self.deadline.start(DIAGNOSTIC_MS)
            self.process.start(sys.executable, ['-B', str(self.doctor), '--json'])

        def _read(self):
            remaining = MAX_REPORT + 1 - len(self._raw)
            if remaining > 0:
                self._raw.extend(bytes(self.process.read(remaining)))
            if len(self._raw) > MAX_REPORT or self.process.bytesAvailable() > 0:
                self._failed = True
                self.process.kill()

        def _timeout(self):
            self._failed = True
            self.process.kill()

        def _error(self, error):
            if error == QProcess.ProcessError.FailedToStart:
                self._failed = True
                self._complete('환경 점검을 시작하지 못했습니다. 터미널의 --safe-mode를 사용하세요.')

        def _finished(self, code, exit_status):
            self._read()
            try:
                if self._failed or exit_status != QProcess.ExitStatus.NormalExit:
                    raise ValueError('diagnostic failed')
                text = parse_report(bytes(self._raw), code)
            except ValueError:
                self._complete('환경 점검 결과를 확인하지 못했습니다. 터미널의 --safe-mode를 사용하세요.')
            else:
                self._complete(text, ready=True)

        def _complete(self, text, ready=False):
            self.deadline.stop()
            self._raw.clear()
            self._busy = False
            self.snapshotChanged.emit()
            self._set_report(text, ready)
            self.refresh()
            self.changed.emit()

        @Slot(bool)
        def requestRetry(self, confirmed):
            if not confirmed or not self.canRetry:
                return
            if not self.session.can_retry():
                self.refresh()
                return
            self.requested = True
            self._selection.invalidate()
            self.snapshotChanged.emit()
            self.changed.emit()
            self.retryRequested.emit()

        @Property(bool, notify=snapshotChanged)
        def snapshotBusy(self):
            return self._snapshot_future is not None

        @Property('QVariantList', notify=snapshotListChanged)
        def snapshotRows(self):
            return self._selection.rows

        @Property('QStringList', notify=snapshotListChanged)
        def snapshotLabels(self):
            # The chooser needs display strings only; keep the ID/eligibility
            # and selection inside the Python controller.
            return [row['label'] for row in self._selection.rows]

        def _publish_snapshot_rows(self, rows):
            try:
                self._selection.set_rows(rows)
            except (TypeError, KeyError, ValueError, OverflowError):
                self._selection.set_rows([])
                raise ValueError('invalid snapshot catalog') from None
            finally:
                self.snapshotListChanged.emit()

        @Property(str, notify=snapshotChanged)
        def snapshotSelectionLabel(self):
            return self._selection.selected_label

        @Property(int, notify=snapshotChanged)
        def snapshotIndex(self):
            return self._selection.index

        @Property(int, notify=snapshotChanged)
        def snapshotMask(self):
            return self._selection.mask

        @Property(str, notify=snapshotChanged)
        def snapshotMessage(self):
            return self._snapshot_notice

        @Property(str, notify=snapshotChanged)
        def snapshotPreview(self):
            labels = self._selection.preview_labels
            if labels is None:
                return '복원할 항목을 선택한 후 미리보기를 실행하세요.'
            if not labels:
                return '변경할 설정이 없습니다.'
            return '변경 대상: ' + ', '.join(labels)

        @Property(bool, notify=changed)
        def canEditSnapshots(self):
            return self.canRetry

        @Property(bool, notify=snapshotChanged)
        def canPreviewSnapshot(self):
            return self.canEditSnapshots and self._selection.request() is not None

        @Property(bool, notify=snapshotChanged)
        def canApplySnapshot(self):
            return self.canEditSnapshots and self._selection.applicable

        @Slot(int)
        def selectSnapshot(self, index):
            if self.busy or self.requested:
                return
            self._selection.select(index)
            self.snapshotChanged.emit()

        @Slot(int, bool)
        def setSnapshotGroup(self, bit, checked):
            if self.busy or self.requested:
                return
            self._selection.group(bit, checked)
            self.snapshotChanged.emit()

        def _start_snapshot(self, action, *args):
            if self.busy or self.requested:
                return
            if action != 'list' and not self.canEditSnapshots:
                return
            self._selection.invalidate()
            if action in ('list', 'create', 'restore'):
                self._publish_snapshot_rows([])
            self._snapshot_notice = '설정 작업을 진행하고 있습니다…'
            self._snapshot_job = (action, args, self._snapshot_epoch)
            self._snapshot_future = self._snapshot_pool.submit(
                execute, self._snapshot_config, self._snapshot_runtime, self.session, action, *args)
            self._snapshot_timer.start(50)
            self.snapshotChanged.emit()
            self.changed.emit()

        @Slot()
        def refreshSnapshots(self):
            self._start_snapshot('list')

        @Slot()
        def createSnapshot(self):
            self.refresh()
            self._start_snapshot('create')

        @Slot()
        def previewSnapshot(self):
            self.refresh()
            if self.canPreviewSnapshot:
                self._start_snapshot('preview', *self._selection.request())

        @Slot(bool)
        def restoreSnapshot(self, confirmed):
            self.refresh()
            if not self.canApplySnapshot:
                return
            args = self._selection.take(confirmed)
            if args is not None:
                self._start_snapshot('restore', *args)

        def _finish_snapshot(self):
            future = self._snapshot_future
            if future is None or not future.done():
                return
            self._snapshot_timer.stop()
            self._snapshot_future = None
            action, args, epoch = self._snapshot_job
            self._snapshot_job = None
            self.refresh()
            try:
                result = future.result()
                if action == 'list':
                    self._publish_snapshot_rows(result)
                    self._snapshot_notice = ('보관된 설정이 없습니다.' if not result else
                                             f'스냅샷 {len(result)}개 · 복원할 시점을 선택하세요.')
                elif action == 'create':
                    self._snapshot_notice = '현재 설정을 보관했습니다. 목록을 다시 불러오세요.'
                elif action == 'preview':
                    if epoch != self._snapshot_epoch or not self.canEditSnapshots or not self._selection.accept(args, result):
                        self._selection.invalidate()
                        self._snapshot_notice = '세션 상태가 바뀌었습니다. 다시 미리보세요.'
                    else:
                        self._snapshot_notice = '변경 대상만 확인합니다. 아직 설정은 바뀌지 않았습니다.'
                else:
                    self._snapshot_notice = ('원본을 보관하고 선택한 설정을 복원했습니다. 목록을 다시 불러오세요.'
                                             if result['changed'] else '변경할 설정이 없었습니다.')
            except (OSError, ValueError, RecursionError):
                self._selection.invalidate()
                self._snapshot_notice = ('설정 작업 결과를 확인하지 못했습니다. 모든 셸을 닫고 목록을 다시 확인하세요. '
                                         '설정 형식·권한·보관 한도 또는 변경된 원본이 원인일 수 있습니다.')
            self.snapshotChanged.emit()
            self.changed.emit()

        def close(self):
            self.poll.stop()
            self._snapshot_timer.stop()
            if self._update_recovery is not None:
                self._update_recovery.close()
            # Never terminate a worker while it is archiving or replacing settings.
            self._snapshot_pool.shutdown(wait=True, cancel_futures=True)
            self.deadline.stop()
            if self.process.state() != QProcess.ProcessState.NotRunning:
                self.process.kill()
                self.process.waitForFinished(1500)

    return Controller


def make_engine(controller, warning_handler=None):
    from PySide6.QtQml import QQmlApplicationEngine
    from PySide6.QtCore import QUrl
    engine = QQmlApplicationEngine()
    if warning_handler is not None:
        engine.warnings.connect(warning_handler)
    engine.setInitialProperties({'host': controller})
    engine.load(QUrl.fromLocalFile(str(HERE / 'RecoveryWindow.qml')))
    return engine


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('display', type=Path)
    args = parser.parse_args(argv)
    try:
        if os.getuid() == 0 or os.getuid() != os.geteuid() or os.environ.get('WAYLAND_SOCKET'):
            raise ValueError('ordinary desktop user with a named Wayland socket required')
        runtime = Path(os.environ.get('XDG_RUNTIME_DIR', ''))
        if not runtime.is_absolute():
            raise ValueError('absolute XDG_RUNTIME_DIR required')
        name = os.environ.get('WAYLAND_DISPLAY', '')
        if not name:
            raise ValueError('Wayland display required')
        display = Path(name) if Path(name).is_absolute() else runtime / name
        session = RecoverySession(runtime, args.display)
        if session.key != RecoverySession(runtime, display).key:
            raise ValueError('Wayland display changed')
        # Preserve the original environment for the regular shell retry.
        original_env = dict(os.environ)
        with installed_guard(HERE.parents[1]):
            from PySide6.QtGui import QGuiApplication
            from PySide6.QtQuick import QQuickWindow, QSGRendererInterface
            from PySide6.QtQuickControls2 import QQuickStyle
            QQuickStyle.setStyle('Basic')
            QQuickWindow.setGraphicsApi(QSGRendererInterface.GraphicsApi.Software)
            app = QGuiApplication([sys.argv[0], '-platform', 'wayland'])
            app.setApplicationName('Marshmallow Recovery')
            controller = qt_controller()(session)
            controller.retryRequested.connect(app.quit)
            try:
                engine = make_engine(controller)
                if not engine.rootObjects():
                    raise ValueError('recovery QML failed to load')
                result = app.exec()
            finally:
                controller.close()
            requested = controller.requested
        if requested and result == 0:
            if not session.can_retry():
                raise ValueError('session changed or another start is active')
            command = retry_command(HERE)
            os.execve(command[0], command, original_env)
        return result
    except (ImportError, OSError, ValueError) as error:
        print('그래픽 복구 화면을 열거나 재시도할 수 없습니다. --safe-mode로 점검하세요: ' + str(error), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
