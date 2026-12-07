# SPDX-License-Identifier: MIT
"""Qt bridge using existing MallowKit tokens; no resident runtime service."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys

from PySide6.QtCore import Property, Signal, Slot, QTimer, QProcess, QUrl, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuickControls2 import QQuickStyle

from apps.native.core import shell_preferences
from apps.native.host import AppHost
from apps.native.native_package import installed_bundle_guard
from .center import Center, ROOT, REGISTER_ENGINES
from .core import CompatError


class CenterHost(AppHost):
    changed = Signal()
    completed = Signal(object, object)

    def __init__(self, *args, controller=None, starter=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.controller = Center() if controller is None else controller
        self.starter = self._start if starter is None else starter
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="mallow-compat-center")
        self.future = None
        self.closed = False
        self._busy = False
        self._overview = {"apps": [], "prefixes": [], "engines": [], "invalid_count": 0, "prefix_invalid_count": 0}
        self._proposal = {}
        self._status = "아직 조회하지 않았습니다."
        self.completed.connect(self._finished, Qt.ConnectionType.QueuedConnection)

    @Property(bool, notify=changed)
    def busy(self):
        return self._busy

    @Property("QVariantMap", notify=changed)
    def overview(self):
        return self._overview

    @Property("QVariantMap", notify=changed)
    def proposal(self):
        return self._proposal

    @Property(str, notify=changed)
    def status(self):
        return self._status

    @Property("QStringList", constant=True)
    def registrationEngines(self):
        return list(REGISTER_ENGINES)

    def _submit(self, kind, operation, *args):
        if self.closed or self._busy:
            return
        self._proposal = {}
        self._busy = True
        self._status = "확인 중…"
        self.changed.emit()
        self.future = self.pool.submit(operation, *args)
        self.future.add_done_callback(lambda future: self.completed.emit(kind, future))

    @Slot(object, object)
    def _finished(self, kind, future):
        if self.closed or future is not self.future:
            return
        self.future = None
        self._busy = False
        try:
            result = future.result()
            if kind == "refresh":
                self._overview = result
                self._status = "목록을 갱신했습니다. 엔진 상태는 명령 존재 여부입니다."
            elif kind == "register":
                self._status = "등록했습니다. 목록을 새로고침해 주세요."
            elif kind == "prepare":
                self._proposal = result
                self._status = "실행 계획을 확인하고 60초 이내에 승인해 주세요."
            elif kind == "launch":
                # startDetached returns (success, pid) in PySide6. PID is
                # intentionally not treated as an app identity or success.
                if self.starter(result):
                    self._status = "실행 요청을 전달했습니다. 앱 구동 여부는 확인되지 않았습니다."
                else:
                    self._status = "실행 요청을 시작하지 못했습니다."
        except (CompatError, OSError, RuntimeError) as exc:
            self._status = str(exc)
        except Exception:
            self._status = "작업을 완료하지 못했습니다. 다시 확인해 주세요."
        self.changed.emit()

    @staticmethod
    def _start(args):
        result = QProcess.startDetached(sys.executable, args, str(ROOT))
        return bool(result[0])

    @Slot()
    def refresh(self):
        self._submit("refresh", self.controller.overview)

    @Slot(str, str, str, str)
    def registerApp(self, name, engine, target, prefix):
        self._submit("register", self.controller.register, name, engine, target, prefix)

    @Slot(str)
    def prepareApp(self, app_id):
        self._submit("prepare", self.controller.prepare, app_id)

    @Slot()
    def cancelProposal(self):
        if self.closed or self._busy:
            return
        self.controller.cancel()
        self._proposal = {}
        self._status = "실행 확인을 취소했습니다."
        self.changed.emit()

    @Slot(str)
    def confirmApp(self, token):
        if self.closed or self._busy or not self._proposal or token != self._proposal.get("token"):
            return
        self._submit("launch", self.controller.confirm, token)

    def shutdown(self):
        self.closed = True
        self.pool.shutdown(wait=True, cancel_futures=True)
        self.controller.cancel()


def create_engine(host):
    engine = QQmlApplicationEngine()
    engine.addImportPath(str(ROOT / "apps/native/qml"))
    engine.setInitialProperties({"host": host})
    return engine, QUrl.fromLocalFile(str(Path(__file__).parent / "qml/CompatCenter.qml"))


def run_gui(check_runtime=False):
    with installed_bundle_guard(ROOT):
        QQuickStyle.setStyle("Basic")
        app = QGuiApplication([sys.argv[0]])
        app.setOrganizationName("Marshmallow")
        app.setApplicationName("Mallow Compat")
        app.setDesktopFileName("org.marshmallow.compat")
        host = CenterHost(**shell_preferences(system_dark=app.styleHints().colorScheme() == Qt.ColorScheme.Dark))
        try:
            host.follow_shell(overrides={})
            engine, url = create_engine(host)
            warnings = []
            engine.warnings.connect(lambda errors: warnings.extend(e.toString() for e in errors))
            engine.load(url)
            if not engine.rootObjects():
                return 1
            if check_runtime:
                QTimer.singleShot(150, app.quit)
            result = app.exec()
            if check_runtime and warnings:
                print("\n".join(warnings), file=sys.stderr)
                return 1
            return result
        finally:
            host.shutdown()
