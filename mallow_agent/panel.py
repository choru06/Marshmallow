"""Optional QML preview host. The normal Quickshell session is untouched."""
import json
import re
import sys
from pathlib import Path

from PySide6.QtCore import QObject, Property, QProcess, QSettings, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuickControls2 import QQuickStyle
from apps.native.core import ROOT, shell_preferences
from apps.native.host import AppHost

from .openai_provider import MODEL
from .protocol import MAX_FRAME, pairs, nonfinite

ROOT = Path(__file__).resolve().parents[1]
TOKEN = re.compile(r"[A-Za-z0-9_-]{32}")
# The command documented in docs/AI-PROVIDERS.ko.md. It prompts for the key,
# so the secret itself never appears here or in the clipboard.
STORE_COMMAND = 'secret-tool store --label="Marshmallow AI OpenAI" service marshmallow-ai provider openai'
MODEL_SETTING = "openai/model"
MASCOT_STYLE_SETTING = "mascot/style"
MASCOT_COLOR_MODE_SETTING = "mascot/colorMode"
MESSAGES = {
    "credential-unavailable": "키를 읽을 수 없습니다. Secret Service와 키 등록을 확인하세요.",
    "provider-auth": "인증에 실패했습니다. API 키와 프로젝트 권한을 확인하세요.",
    "provider-rate-limit": "요청 한도에 도달했습니다. API 계정의 사용 한도를 확인하세요.",
    "provider-timeout": "응답 시간이 초과되었습니다.",
    "provider-network": "네트워크 연결에 실패했습니다.",
    "provider-rejected": "API가 요청을 거부했습니다. 모델 ID와 지원 기능을 확인하세요.",
    "provider-incomplete": "모델 응답이 완료되지 않았습니다.",
    "invalid-provider-reply": "응답 형식이 올바르지 않습니다.",
    "invalid-patch": "지원하지 않는 테마 설정이 포함되어 있습니다.",
    "invalid-color-mode": "색상 모드가 일치하지 않습니다.",
    "no-change": "현재 테마와 동일합니다.",
    "stale-revision": "테마가 변경되었습니다. 새 제안을 요청하세요.",
    "proposal-unavailable": "제안이 만료되었거나 이미 처리되었습니다.",
    "nothing-to-undo": "되돌릴 변경 사항이 없습니다.",
    "invalid-prompt": "입력 내용을 확인하세요.",
}


class AssistantHost(QObject):
    changed = Signal()
    # Emitted only for a validated, in-time chat reply.
    replySucceeded = Signal()

    def __init__(self, parent=None, settings=None):
        super().__init__(parent)
        # Holds non-secret preferences only; never credentials or prompts.
        self._settings = QSettings("Marshmallow", "mallow-ai") if settings is None else settings
        stored = self._settings.value(MODEL_SETTING, "")
        self._last_model = stored if type(stored) is str and MODEL.fullmatch(stored) else ""
        style = self._settings.value(MASCOT_STYLE_SETTING, "classic")
        color_mode = self._settings.value(MASCOT_COLOR_MODE_SETTING, "theme")
        self._mascot_style = style if type(style) is str and style in ("classic", "sd") else "classic"
        self._mascot_color_mode = color_mode if type(color_mode) is str and color_mode in ("theme", "default") else "theme"
        self._needs_credential = False
        self.chat_timeout_ms = 45000
        self.chat_grace_ms = 15000
        self._expired = False
        self._process = QProcess(self)
        self._process.setProgram(sys.executable)
        self._process.setWorkingDirectory(str(ROOT))
        self._process.started.connect(self._started)
        self._process.readyReadStandardOutput.connect(self._receive)
        self._process.readyReadStandardError.connect(self._discard_stderr)
        self._process.errorOccurred.connect(self._process_error)
        self._process.finished.connect(self._finished)
        self._process.stateChanged.connect(lambda _: self.changed.emit())
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._timed_out)
        self._kill_timer = QTimer(self)
        self._kill_timer.setSingleShot(True)
        self._kill_timer.timeout.connect(self._process.kill)
        self._serial = 0
        self._session_epoch = 0
        self._status = "오프라인 데모 또는 OpenAI 연결을 선택하세요."
        self._ready = False
        self._pending = None
        self._starting = False
        self._stopping = False
        self._buffer = b""
        self._reply = ""
        self._theme = {}
        self._revision = None
        self._proposal = None
        self._undo = 0
        self._provider = "mock"

    @Property(bool, notify=changed)
    def ready(self):
        return self._ready

    @Property(bool, notify=changed)
    def busy(self):
        return self._starting or self._stopping or self._pending is not None

    @Property(str, notify=changed)
    def status(self):
        return self._status

    @Property(str, notify=changed)
    def reply(self):
        return self._reply

    @Property(str, notify=changed)
    def provider(self):
        return self._provider

    @Property(str, notify=changed)
    def lastModel(self):
        return self._last_model

    @Property(str, notify=changed)
    def mascotStyle(self):
        return self._mascot_style

    @Property(str, notify=changed)
    def mascotColorMode(self):
        return self._mascot_color_mode

    @Slot(str)
    def setMascotStyle(self, value):
        if type(value) is not str or value not in ("classic", "sd") or value == self._mascot_style:
            return
        self._mascot_style = value
        self._settings.setValue(MASCOT_STYLE_SETTING, value)
        self._settings.sync()
        self.changed.emit()

    @Slot(str)
    def setMascotColorMode(self, value):
        if type(value) is not str or value not in ("theme", "default") or value == self._mascot_color_mode:
            return
        self._mascot_color_mode = value
        self._settings.setValue(MASCOT_COLOR_MODE_SETTING, value)
        self._settings.sync()
        self.changed.emit()

    @Property(bool, notify=changed)
    def needsCredential(self):
        return self._needs_credential

    @Property(str, constant=True)
    def storeCommand(self):
        return STORE_COMMAND

    @Slot(result=bool)
    def copyStoreCommand(self):
        clipboard = QGuiApplication.clipboard()
        if clipboard is None:
            return False
        clipboard.setText(STORE_COMMAND)
        return True

    @Property(bool, notify=changed)
    def hasProposal(self):
        return self._proposal is not None

    @Property(bool, notify=changed)
    def canUndo(self):
        return self._ready and self._undo > 0 and not self.busy and not self.hasProposal

    @Property("QVariantMap", notify=changed)
    def theme(self):
        return dict(self._theme)

    @Property("QVariantMap", notify=changed)
    def diff(self):
        return {} if self._proposal is None else self._proposal["diff"]

    @Property("QVariantMap", notify=changed)
    def candidate(self):
        return {**self._theme, **{key: change["after"] for key, change in self.diff.items()}}

    def _reset(self):
        self._session_epoch += 1
        self._timer.stop()
        self._expired = False
        self._ready = False
        self._pending = None
        self._starting = False
        self._buffer = b""
        self._reply = ""
        self._theme = {}
        self._revision = None
        self._proposal = None
        self._undo = 0

    @Slot(str, str)
    def connectSession(self, provider, model):
        if self._process.state() != QProcess.ProcessState.NotRunning or self.busy or self.ready:
            return
        if provider not in ("mock", "openai") or (provider == "openai" and not MODEL.fullmatch(model)):
            self._status = "사용 가능한 모델 ID를 입력하세요."
            self.changed.emit()
            return
        self._reset()
        epoch = self._session_epoch
        self._needs_credential = False
        self._provider = provider
        if provider == "openai":
            self._last_model = model
            self._settings.setValue(MODEL_SETTING, model)
            self._settings.sync()
        args = ["-B", "-m", "mallow_agent"]
        if provider == "openai":
            args += ["--openai-model", model]
        self._process.setArguments(args)
        self._starting = True
        self._status = "연결 중…"
        self._timer.start(8000)
        self.changed.emit()
        # Qt observers may synchronously cancel or replace this start.
        if (epoch != self._session_epoch or not self._starting or self._stopping
                or self._process.state() != QProcess.ProcessState.NotRunning):
            return
        self._process.start()

    def _started(self):
        if self._stopping or not self._starting:
            return
        self._starting = False
        self._send("hello")

    def _send(self, op, **fields):
        if self._pending is not None or self._process.state() != QProcess.ProcessState.Running:
            self._stop("세션과 연결할 수 없습니다.")
            return
        self._serial += 1
        request_id = str(self._serial)
        frame = (json.dumps({"version": 1, "id": request_id, "op": op, **fields},
                            ensure_ascii=True, separators=(",", ":")) + "\n").encode("ascii")
        if len(frame) > MAX_FRAME:
            self._stop("요청 크기가 너무 큽니다.")
            return
        pending = (request_id, op)
        self._pending = pending
        self._timer.start(self.chat_timeout_ms if op == "chat" else 8000)
        self.changed.emit()
        # The status notification is a reentrant boundary. A retired request
        # must never be written, including after a new session has started.
        if self._pending is not pending or self._stopping:
            return
        if self._expired:
            # A nested event loop may exhaust the chat budget before write.
            # Nothing was dispatched, so no late reply needs draining.
            self._timer.stop()
            self._pending = None
            self._expired = False
            self._status = "응답 시간이 초과되었습니다. 요청은 전송하지 않았으며 가상 테마는 유지됩니다."
            self.changed.emit()
            return
        if self._process.state() != QProcess.ProcessState.Running:
            self._stop("세션과 연결할 수 없습니다.")
            return
        if self._process.write(frame) != len(frame) and self._pending is pending:
            self._stop("세션에 요청을 전송하지 못했습니다.")

    @Slot(str)
    def send(self, prompt):
        if not self.ready or self.busy or self.hasProposal:
            return
        if not prompt.strip() or len(prompt) > 4096:
            self._status = "1~4096자의 요청을 입력하세요."
            self.changed.emit()
            return
        self._status = "응답 기다리는 중…"
        self._reply = ""
        self._needs_credential = False
        self._send("chat", provider=self._provider, prompt=prompt)

    @Slot()
    def accept(self):
        if self.ready and not self.busy and self._proposal is not None:
            self._send("approval.accept", proposalId=self._proposal["id"], revision=self._revision)

    @Slot()
    def reject(self):
        if self.ready and not self.busy and self._proposal is not None:
            self._send("approval.reject", proposalId=self._proposal["id"])

    @Slot()
    def undo(self):
        if self.canUndo:
            self._send("theme.undo", revision=self._revision)

    @Slot()
    def cancel(self):
        self._stop("연결을 종료했습니다. 가상 테마와 진행 중인 제안이 초기화되었습니다.")

    def _timed_out(self):
        if self._pending is not None and self._pending[1] == "chat":
            if not self._expired:
                # The virtual theme and undo history live in the agent process.
                # Keep it, and give its own deadline time to return so the late
                # reply can be discarded without ending the session.
                self._expired = True
                self._status = "응답 시간이 초과되었습니다. 가상 테마를 유지한 채 요청을 정리하는 중…"
                self._timer.start(self.chat_grace_ms)
                self.changed.emit()
                return
            self._stop("AI 프로세스가 응답하지 않아 세션을 종료했습니다. 입력한 요청은 남아 있습니다.")
            return
        self._stop("응답 시간이 초과되어 세션을 종료했습니다.")

    def _stop(self, status):
        self._reset()
        self._status = status
        self._stopping = self._process.state() != QProcess.ProcessState.NotRunning
        if self._stopping and not self._kill_timer.isActive():
            # Let the agent close its connection and reap secret-tool before
            # escalating. Never retry a request after cancellation.
            self._kill_timer.start(1200)
            self._process.terminate()
        self.changed.emit()

    def _finished(self, _code, _status):
        self._kill_timer.stop()
        was_stopping = self._stopping
        self._reset()
        self._stopping = False
        if not was_stopping:
            self._status = "비서 연결이 종료되었습니다. 다시 연결하세요."
        self.changed.emit()

    def _process_error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            was_stopping = self._stopping
            self._kill_timer.stop()
            self._reset()
            self._stopping = False
            if not was_stopping:
                self._status = "AI 프로세스를 시작하지 못했습니다."
            self.changed.emit()
        elif self._stopping:
            return
        else:
            self._stop("AI 프로세스 오류로 연결을 종료했습니다.")

    def _discard_stderr(self):
        # Do not display or persist backend diagnostics that could contain data.
        self._process.readAllStandardError()

    def _receive(self):
        chunk = bytes(self._process.readAllStandardOutput())
        if self._stopping or not chunk:
            return
        if self._pending is None or len(self._buffer) + len(chunk) > MAX_FRAME:
            self._stop("잘못된 AI 응답을 받았습니다.")
            return
        self._buffer += chunk
        if b"\n" not in self._buffer:
            return
        line, rest = self._buffer.split(b"\n", 1)
        self._buffer = b""
        if rest:
            self._stop("예상하지 못한 추가 AI 응답을 받았습니다.")
            return
        request_id, op = self._pending
        self._pending = None
        self._timer.stop()
        expired, self._expired = self._expired, False
        succeeded = False
        try:
            response = json.loads(line.decode("utf-8"), object_pairs_hook=pairs,
                                  parse_constant=nonfinite)
            if (type(response) is not dict or type(response.get("version")) is not int
                    or response["version"] != 1 or response.get("id") != request_id
                    or type(response.get("ok")) is not bool):
                raise ValueError("protocol")
            if expired:
                # Never apply a reply the user was already told had timed out.
                # Any proposal in it is left to expire inside the agent.
                self._status = "응답 시간이 초과되었습니다. 가상 테마와 되돌리기 기록은 유지됩니다."
            elif response["ok"]:
                if type(response.get("result")) is not dict:
                    raise ValueError("result")
                self._result(op, response["result"])
                succeeded = op == "chat"
            else:
                error = response.get("error")
                code = error.get("code") if type(error) is dict else None
                if type(code) is not str:
                    raise ValueError("error")
                if not self.ready:
                    self._stop("AI 연결 확인에 실패했습니다.")
                    return
                if op in ("approval.accept", "approval.reject"):
                    self._proposal = None
                self._needs_credential = code == "credential-unavailable"
                self._status = MESSAGES.get(code, "요청을 처리하지 못했습니다.")
        except (ValueError, TypeError, KeyError, RecursionError, UnicodeError):
            self._stop("AI 응답을 검증할 수 없어 연결을 종료했습니다.")
            return
        self.changed.emit()
        if succeeded:
            self.replySucceeded.emit()

    def _snapshot(self, result):
        theme, revision = result.get("theme"), result.get("revision")
        if type(theme) is not dict or type(revision) is not int or revision < 0:
            raise ValueError("snapshot")
        # Transport is private, but use the same allowlist before displaying state.
        from .core import DEFAULT, validate_patch, Rejected
        if set(theme) != set(DEFAULT):
            raise ValueError("snapshot fields")
        # Full snapshot includes inactive custom colors; validate the fields with
        # a temporary custom mode, then separately validate the actual mode.
        try:
            validate_patch({**theme, "colorMode": "custom"}, DEFAULT)
            validate_patch({"colorMode": theme["colorMode"]}, DEFAULT)
        except Rejected:
            raise ValueError("snapshot value") from None
        self._theme, self._revision = dict(theme), revision

    def _result(self, op, result):
        if op == "hello":
            providers = result.get("providers")
            if (type(providers) is not list or self._provider not in providers
                    or result.get("systemWrites") is not False):
                raise ValueError("capabilities")
            self._send("theme.snapshot")
        elif op == "theme.snapshot":
            self._snapshot(result)
            self._ready = True
            self._status = ("OpenAI 선택됨 · 인증은 첫 요청에서 확인합니다."
                            if self._provider == "openai" else "오프라인 연결됨 · 가상 테마만 변경됩니다.")
        elif op == "chat":
            if result.get("provider") != self._provider or type(result.get("text")) is not str:
                raise ValueError("reply")
            self._reply = result["text"]
            if "snapshot" in result:
                self._snapshot(result["snapshot"])
            proposal = result.get("proposal")
            if proposal is not None:
                if (type(proposal) is not dict or type(proposal.get("id")) is not str
                        or not TOKEN.fullmatch(proposal["id"])
                        or type(proposal.get("baseRevision")) is not int
                        or proposal["baseRevision"] != self._revision
                        or type(proposal.get("diff")) is not dict or not proposal["diff"]):
                    raise ValueError("proposal")
                from .core import validate_patch, Rejected
                patch = {}
                for key, change in proposal["diff"].items():
                    if (key not in self._theme or type(change) is not dict
                            or set(change) != {"before", "after"} or change["before"] != self._theme[key]):
                        raise ValueError("diff")
                    patch[key] = change["after"]
                try:
                    if validate_patch(patch, self._theme) != patch:
                        raise ValueError("normalized patch")
                except Rejected:
                    raise ValueError("patch") from None
                self._proposal = proposal
            self._status = "가상 테마 변경을 확인하세요." if self.hasProposal else "응답 완료"
        elif op in ("approval.accept", "theme.undo"):
            old_revision = self._revision
            self._snapshot(result)
            if self._revision != old_revision + 1:
                raise ValueError("revision")
            self._proposal = None
            self._undo = min(20, self._undo + 1) if op == "approval.accept" else max(0, self._undo - 1)
            self._status = "가상 테마에 적용했습니다." if op == "approval.accept" else "직전 가상 테마로 돌아갔습니다."
        elif op == "approval.reject":
            if result.get("rejected") is not True:
                raise ValueError("reject")
            self._proposal = None
            self._status = "제안을 거절했습니다."
        else:
            raise ValueError("unexpected response")

    def shutdown(self):
        self.cancel()
        if self._process.state() != QProcess.ProcessState.NotRunning:
            if not self._process.waitForFinished(1500):
                self._process.kill()
                self._process.waitForFinished(1000)


def make_engine(host, preferences=None):
    engine = QQmlApplicationEngine()
    engine.addImportPath(str(ROOT / "apps/native/qml"))
    # Local chrome follows shell preferences. The AI virtual theme remains
    # separate, and no local appearance or motion data enters its protocol.
    chrome = AppHost(**(shell_preferences() if preferences is None else preferences))
    if preferences is None:
        chrome.follow_shell()
    chrome.setParent(engine)
    engine.rootContext().setContextProperty("panelThemeHost", chrome)
    engine.rootContext().setContextProperty("assistant", host)
    engine.load(QUrl.fromLocalFile(str(Path(__file__).with_name("Panel.qml"))))
    return engine


def main():
    QQuickStyle.setStyle("Basic")
    app = QGuiApplication(sys.argv)
    app.setApplicationName("Mallow AI Preview")
    host = AssistantHost()
    engine = make_engine(host)
    if not engine.rootObjects():
        return 1
    app.aboutToQuit.connect(host.shutdown)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
