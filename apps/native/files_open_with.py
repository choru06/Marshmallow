"""Asynchronous bridge to the native session's one-time document helper."""
import json
import os
from pathlib import Path
import re

from PySide6.QtCore import QProcess, QTimer, Signal

from .core import ROOT
from .files_open import UNSAFE_PATH


def daemon_path():
    # Match standalone startup. Never search the current folder implicitly.
    override = os.environ.get("MARSHMALLOW_DAEMON")
    if not override:
        paths = (ROOT / "companion-shell/bin/marshmallow-daemon",
                 ROOT / "build/standalone-rust/release/marshmallow-daemon")
    elif os.path.isabs(override):
        paths = (Path(override),)
    elif "/" not in override:
        paths = (Path(folder) / override for folder in os.get_exec_path() if os.path.isabs(folder))
    else:
        return None
    return next((str(path) for path in paths if path.is_file() and os.access(path, os.X_OK)), None)


def choices(value):
    """Expose only validated labels and IDs to QML, not confirmation tokens."""
    rows = value.get("apps")
    if not isinstance(rows, list) or len(rows) > 128:
        raise ValueError("invalid app list")
    apps, tokens = [], {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("invalid app")
        key, name, token = row.get("id"), row.get("name"), row.get("token")
        if (not isinstance(key, str) or not key.endswith(".desktop") or "/" in key
                or len(key.encode()) > 255 or UNSAFE_PATH.search(key) or key in tokens
                or not isinstance(name, str) or not name.strip()
                or len(name.encode()) > 512 or UNSAFE_PATH.search(name)
                or not isinstance(token, str) or not re.fullmatch(r"[0-9a-fA-F]{16}", token)):
            raise ValueError("invalid app")
        apps.append({"id": key, "name": name})
        tokens[key] = token
    return apps, tokens


class OpenWithCall(QProcess):
    """A timeout may follow dispatch. Never retry or fall back."""
    replied = Signal(object, object, str)

    def __init__(self, parent):
        super().__init__(parent)
        self.setStandardInputFile(QProcess.nullDevice())
        self.setStandardErrorFile(QProcess.nullDevice())
        self._deadline = QTimer(self)
        self._deadline.setSingleShot(True)
        self._deadline.timeout.connect(self.kill)
        self.readyReadStandardOutput.connect(self._check_size)
        self.errorOccurred.connect(self._error)
        self.finished.connect(self._finished)

    def run(self, helper, *args):
        self._deadline.start(10000)
        self.start(helper, ["--helper", *args])

    def _check_size(self):
        if self.bytesAvailable() > 512 * 1024:
            self.kill()

    def _error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self._finished(-1, QProcess.ExitStatus.CrashExit)

    def _finished(self, code, status):
        valid = code in (0, 1) and status == QProcess.ExitStatus.NormalExit and self._deadline.isActive()
        self._deadline.stop()
        value, refusal = None, ''
        if valid and self.bytesAvailable() <= 512 * 1024:
            try:
                reply = json.loads(bytes(self.readAllStandardOutput()).decode())
                if isinstance(reply, dict):
                    if code == 0 and reply.get("ok") is True and isinstance(reply.get("value"), dict):
                        value = reply["value"]
                    elif code == 1 and reply.get("ok") is False and reply.get("error") in ("changed", "unavailable", "invalid"):
                        refusal = reply["error"]
            except (ValueError, RecursionError):
                pass
        self.replied.emit(self, value, refusal)
        self.deleteLater()
