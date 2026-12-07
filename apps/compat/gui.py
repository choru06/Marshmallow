# SPDX-License-Identifier: MIT
"""Independent MallowKit app. Run from a trusted repository checkout."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import sys
import os
from pathlib import Path

from PySide6.QtCore import Property, Signal, Slot, QTimer, Qt, QUrl, QProcess
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuickControls2 import QQuickStyle

from apps.native.host import AppHost
from apps.native.core import shell_preferences
from .core import CompatError
from .gui_model import ManagerModel, Approval, PrefixApproval, APPROVAL_SECONDS
from .gui_launch import ROOT


class CompatHost(AppHost):
    changed = Signal()
    completed = Signal(object)
    registered = Signal()
    prefixCreated = Signal()
    prefixBound = Signal()
    recipeChanged = Signal()

    def __init__(self, *args, model=None, starter=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.model = ManagerModel() if model is None else model
        self._starter = self._start_detached if starter is None else starter
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="mallow-compat-gui")
        self._future = None
        self._kind = None
        self._closed = False
        self._active = False
        self._epoch = 0
        self._prepared_epoch = -1
        self._snapshot = {"apps": [], "prefixes": [], "engines": [], "invalid_apps": 0, "invalid_prefixes": 0}
        self._approval = {}
        self._recipe = {}
        self._recipe_epoch = 0
        self._recipe_request_epoch = -1
        self._status = "새로고침하여 등록 앱과 엔진을 확인하세요."
        self.completed.connect(self._finish, Qt.ConnectionType.QueuedConnection)
        self._expiry = QTimer(self)
        self._expiry.setSingleShot(True)
        self._expiry.setInterval(APPROVAL_SECONDS * 1000)
        self._expiry.timeout.connect(self.cancelApproval)

    @Property("QVariantList", notify=changed)
    def apps(self):
        return self._snapshot["apps"]

    @Property("QVariantList", notify=changed)
    def wineApps(self):
        return [row for row in self._snapshot["apps"] if row["engine"] == "wine"]

    @Property("QVariantMap", notify=recipeChanged)
    def recipeEditor(self):
        return self._recipe

    @Slot()
    def clearRecipe(self):
        self._recipe_epoch += 1
        self._recipe = {}
        self.recipeChanged.emit()

    @Slot(str)
    def loadRecipe(self, app_id):
        if self._closed or self.busy or not self._active:
            return
        self._clear_approval()
        self.clearRecipe()
        row = next((row for row in self._snapshot["apps"]
                    if row["id"] == app_id and row["engine"] == "wine"), None)
        if row is None:
            self._status = "Wine 앱을 선택하고 목록을 새로고침해 주세요."
            self.changed.emit()
            return
        self._recipe_request_epoch = self._recipe_epoch
        self._start("recipe-load", self.model.load_recipe, app_id, row["name"])

    @Slot(str, str, str, str, str, int)
    def saveRecipe(self, app_id, revision, graphics, debug, hud, fps):
        if self._closed or self.busy or not self._active:
            return
        if (not self._recipe or app_id != self._recipe["id"]
                or revision != self._recipe["revision"]):
            self._status = "현재 편집한 Wine 앱 레시피를 다시 조회해 주세요."
            self.changed.emit()
            return
        self._clear_approval()
        self._recipe_request_epoch = self._recipe_epoch
        self._start("recipe-save", self.model.save_recipe, app_id, revision, graphics, debug, hud, fps)

    @Property("QVariantList", notify=changed)
    def prefixes(self):
        return self._snapshot["prefixes"]

    @Property("QVariantList", notify=changed)
    def engines(self):
        return self._snapshot["engines"]

    @Property("QVariantMap", notify=changed)
    def approval(self):
        return self._approval

    @Property(str, notify=changed)
    def status(self):
        return self._status

    @Property(bool, notify=changed)
    def busy(self):
        return self._future is not None

    def _clear_approval(self):
        self._epoch += 1
        self.model.cancel()
        self._approval = {}
        self._expiry.stop()

    @Slot(bool)
    def setActive(self, active):
        self._active = active
        if not active:
            self.cancelApproval()

    @Slot()
    def cancelApproval(self):
        self._clear_approval()
        self.changed.emit()

    def _start(self, kind, function, *args):
        if self._closed or self.busy:
            return False
        self._kind = kind
        self._status = "작업 중입니다. 창을 닫거나 다른 작업을 시작할 수 없습니다."
        self._future = self._pool.submit(function, *args)
        self._future.add_done_callback(self.completed.emit)
        self.changed.emit()
        return True

    @Slot()
    def refresh(self):
        if self._closed or self.busy:
            return
        self._clear_approval()
        self.clearRecipe()
        self._start("refresh", self.model.snapshot)

    @Slot(str)
    def prepareLaunch(self, app_id):
        if self._closed or self.busy or not self._active:
            return
        self._clear_approval()
        row = next((row for row in self._snapshot["apps"] if row["id"] == app_id), None)
        if row is None:
            self._status = "목록을 새로고침해 주세요."
            self.changed.emit()
            return
        self._prepared_epoch = self._epoch
        self._start("prepare", self.model.prepare, app_id, row["name"], row["engine"])

    @Slot(str)
    def approveLaunch(self, token):
        if self._closed or self.busy or not self._active:
            self.cancelApproval()
            return
        try:
            approved = self.model.consume(token)
            if not isinstance(approved, Approval):
                raise CompatError("앱 실행 승인이 아닙니다.")
        except CompatError as exc:
            self._clear_approval()
            self._status = str(exc)
            self.changed.emit()
            return
        self._clear_approval()
        self._start("run", self.model.detached_request, approved)

    def _register_and_refresh(self, name, engine, target, prefix):
        # Registration is committed separately. A refresh error cannot turn
        # it into a failed write or induce replay of the same registration.
        self.model.register(name, engine, target, prefix)
        try:
            return self.model.snapshot()
        except Exception:
            return None

    @Slot(str, str, str, str)
    def registerApp(self, name, engine, target, prefix):
        if self._closed or self.busy or not self._active:
            return
        self._clear_approval()
        self._start("register", self._register_and_refresh, name, engine, target, prefix)

    def _prefix_and_refresh(self, function, *args):
        result = function(*args)
        try:
            snapshot = self.model.snapshot()
        except Exception:
            snapshot = None
        return result, snapshot

    @Slot(str)
    def createPrefix(self, name):
        if self._closed or self.busy or not self._active:
            return
        self._clear_approval()
        self._start("prefix-create", self._prefix_and_refresh, self.model.create_prefix, name)

    @Slot(str, str, str)
    def preparePrefix(self, name, kind, bin_dir):
        if self._closed or self.busy or not self._active:
            return
        self._clear_approval()
        row = next((row for row in self._snapshot["prefixes"] if row["name"] == name), None)
        if row is None or row["state"] != "empty" or kind not in ("bind", "init"):
            self._status = "새 빈 Wine 환경을 선택하고 목록을 갱신해 주세요."
            self.changed.emit()
            return
        self._prepared_epoch = self._epoch
        self._start("prepare-prefix", self.model.prepare_prefix, name, kind, bin_dir)

    @Slot(str)
    def approvePrefix(self, token):
        if self._closed or self.busy or not self._active:
            self.cancelApproval()
            return
        try:
            approved = self.model.consume(token)
            if not isinstance(approved, PrefixApproval):
                raise CompatError("Wine 환경 작업 승인이 아닙니다.")
        except CompatError as exc:
            self._clear_approval()
            self._status = str(exc)
            self.changed.emit()
            return
        self._clear_approval()
        self._start("prefix-action", self._prefix_and_refresh, self.model.run_prefix, approved)

    @Slot(object)
    def _finish(self, future):
        if self._closed or future is not self._future:
            return
        kind = self._kind
        self._future = self._kind = None
        try:
            result = future.result()
        except CompatError as exc:
            self._status = str(exc)
            if kind == "recipe-save":
                self.clearRecipe()
        except Exception:
            # Do not expose tracebacks, environment or paths in the UI.
            self._status = "작업을 완료하지 못했습니다. 설치 상태와 권한을 확인해 주세요."
            if kind == "recipe-save":
                self.clearRecipe()
        else:
            if kind == "refresh":
                self._snapshot = result
                self._status = ("등록 앱 %d개 · Wine 환경 %d개 · 미확인 기록 %d개"
                                % (len(result["apps"]), len(result["prefixes"]),
                                   result["invalid_apps"] + result["invalid_prefixes"]))
            elif kind in ("prepare", "prepare-prefix"):
                if self._active and self._prepared_epoch == self._epoch and self.model.clock() < result.deadline:
                    self.model.install(result)
                    self._approval = result.public()
                    self._expiry.start()
                    self._status = "계획을 확인하고 60초 안에 작업을 승인해 주세요."
                else:
                    self._status = "실행 계획 승인이 취소되었습니다."
            elif kind == "recipe-load":
                if self._recipe_request_epoch == self._recipe_epoch:
                    self._recipe = result
                    self.recipeChanged.emit()
                    self._status = "레시피 조회 완료. 저장 전까지 변경하지 않습니다."
                else:
                    self._status = "레시피 편집을 취소했습니다."
            elif kind == "recipe-save":
                if self._recipe_request_epoch == self._recipe_epoch:
                    self._recipe = {**self._recipe, "revision": result["revision"], "recipe": result["recipe"]}
                    self.recipeChanged.emit()
                self._status = ("레시피 저장 완료 · 다음 실행부터 적용 · 실제 그래픽 동작 미확인"
                                if result["changed"] else "변경된 레시피 항목이 없습니다.")
            elif kind == "register":
                # A successful registration must not be replayed if refresh
                # fails. Keep status distinct from a later refresh failure.
                if result is not None:
                    self._snapshot = result
                    self._status = "앱 등록 완료. 목록을 갱신했습니다."
                else:
                    self._status = "앱 등록 완료. 목록 조회에 실패했습니다. 새로고침해 주세요."
                self.registered.emit()
            elif kind in ("prefix-create", "prefix-action"):
                operation, snapshot = result
                if snapshot is not None:
                    self._snapshot = snapshot
                if kind == "prefix-create":
                    self._status = "빈 Wine 환경 생성 완료."
                    self.prefixCreated.emit()
                elif "returncode" in operation:
                    self._status = ("초기화 호출 반환 코드 %d · 구조 상태 %s · 실제 앱 동작 미확인"
                                    % (operation["returncode"], operation["state"]))
                else:
                    self._status = "Wine 엔진 연결 완료. 실제 ABI 및 버전 일치 미확인."
                    self.prefixBound.emit()
                if snapshot is None:
                    self._status += " 목록 갱신 실패. 작업을 반복하지 말고 새로고침해 주세요."
            else:
                # The worker returned only a checked request. Never keep
                # the GUI busy until the actual application exits.
                try:
                    if self.model.clock() >= result.deadline:
                        self._status = "실행 승인이 만료되었습니다."
                    elif self._starter(result.argv):
                        self._status = "실행 요청 전달 · 앱 구동 여부와 반환 코드는 미확인"
                    else:
                        self._status = "실행 요청을 시작하지 못했습니다."
                except (CompatError, OSError, RuntimeError):
                    self._status = "실행 요청을 시작하지 못했습니다."
        self.changed.emit()

    @staticmethod
    def _start_detached(argv):
        if os.getuid() == 0 or os.getuid() != os.geteuid():
            raise CompatError("일반 사용자만 앱을 실행할 수 있습니다.")
        ok, _pid = QProcess.startDetached(sys.executable, list(argv), str(ROOT))
        return ok

    @Slot(result=bool)
    def requestClose(self):
        if self.busy:
            self._status = "진행 중인 호출을 강제로 종료하지 않습니다. 반환 후 창을 닫아 주세요."
            self.changed.emit()
            return False
        self.cancelApproval()
        return True

    def shutdown(self):
        self._closed = True
        self._clear_approval()
        self.clearRecipe()
        # Do not interrupt a pending prefix operation; detached apps are not killed.
        self._pool.shutdown(wait=True, cancel_futures=True)


def create_engine(host):
    directory = Path(__file__).resolve().parent
    native_qml = directory.parent / "native" / "qml"
    engine = QQmlApplicationEngine()
    engine.addImportPath(str(native_qml))
    engine.setInitialProperties({"host": host})
    return engine, QUrl.fromLocalFile(str(directory / "qml" / "CompatManager.qml"))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check-runtime", action="store_true")
    args = parser.parse_args(argv)
    QQuickStyle.setStyle("Basic")
    app = QGuiApplication([sys.argv[0]])
    app.setOrganizationName("Marshmallow")
    app.setApplicationName("Mallow Compat")
    preferences = shell_preferences(system_dark=app.styleHints().colorScheme() == Qt.ColorScheme.Dark)
    host = CompatHost(**preferences)
    try:
        host.follow_shell()
        engine, url = create_engine(host)
        warnings = []
        if args.check_runtime:
            engine.warnings.connect(lambda errors: warnings.extend(e.toString() for e in errors))
        engine.load(url)
        if not engine.rootObjects():
            return 1
        if args.check_runtime:
            QTimer.singleShot(250, app.quit)
        result = app.exec()
        if args.check_runtime and warnings:
            print("\n".join(warnings), file=sys.stderr)
            return 1
        return result
    finally:
        host.shutdown()


if __name__ == "__main__":
    raise SystemExit(main())
