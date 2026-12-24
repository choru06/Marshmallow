# SPDX-License-Identifier: MIT
"""One unsaved Qt document inside recovery_login's private Wayland session."""
from collections import Counter
from contextlib import contextmanager
import json
import os
from pathlib import Path
import subprocess
import sys
import time

EDITOR_ID = "org.example.MallowRecoveryEditor"
_KEYS = "1234567890"
_SWITCH = "Super_L+Alt_L+Tab"
_EXPOSURE_TRANSITIONS = ("editor-title-changed", "qt-idle-011")


def _title(pid, edits, ready):
    # A bounded receipt, never document contents. Qt may append a display name.
    return f"Draft/{pid}/{edits}/{'ready' if ready else 'idle'};"


def _receipt_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("duplicate keyboard receipt fields")
    return fields


def _widget(app):
    from PySide6.QtCore import QEvent, QTimer
    from PySide6.QtWidgets import QPlainTextEdit

    class Editor(QPlainTextEdit):
        edits = 0

        def eventFilter(self, watched, event):
            # Installed after show(): any subsequent surface lifecycle event
            # means even a reused native ID cannot stand for the same surface.
            if watched is window and event.type() == QEvent.Type.PlatformSurface:
                print("EDITOR-EXIT platform-surface", file=sys.stderr, flush=True)
                app.exit(2)
            return super().eventFilter(watched, event)

        def readiness(self):
            return window.isExposed(), self.isActiveWindow(), self.hasFocus()

        def retained(self):
            # msg windows IDs are mutable stack positions. Check the actual
            # original document, QWindow and platform window ID here instead.
            return (self.windowHandle() is window and int(window.winId()) == native
                    and self.document() is document and document.isModified() == bool(self.edits)
                    and self.toPlainText() == _KEYS[:self.edits])

        def report(self):
            if not self.retained():
                print("EDITOR-EXIT not-retained handle=%s winid=%s doc=%s modified=%s edits=%s text_ok=%s" % (
                    self.windowHandle() is window, int(window.winId()) == native, self.document() is document,
                    document.isModified(), self.edits, self.toPlainText() == _KEYS[:self.edits]),
                    file=sys.stderr, flush=True)
                app.exit(2)
                return
            flags = self.readiness()
            now = time.monotonic()
            last = getattr(self, "_probe_flags", None)
            if last is not None and last[0] != flags and not all(last[0]):
                print("EDITOR-GAP flags=%s lasted_ms=%d" % (
                    "".join("1" if flag else "0" for flag in last[0]), (now - last[1]) * 1000),
                    file=sys.stderr, flush=True)
            if last is None or last[0] != flags:
                self._probe_flags = (flags, now)
            # Fixed diagnostic bits: exposed, active, keyboard focus. Never
            # include the text of the document or change the ready receipt.
            detail = "" if all(flags) else "".join("1" if flag else "0" for flag in flags)
            self.setWindowTitle(_title(os.getpid(), self.edits, all(flags)) + detail)

        def keyPressEvent(self, event):
            if event.text() and event.text().isprintable():
                exposed, active, focused = self.readiness()
                strict = os.path.exists("/tmp/probe-before")
                ready = (exposed and active and focused) if strict else (active and focused)
                if (not ready or not self.retained() or event.isAutoRepeat()
                        or event.text() != _KEYS[self.edits:self.edits + 1]):
                    print("EDITOR-EXIT key strict=%s readiness=%s retained=%s autorepeat=%s text_ok=%s edits=%s" % (
                        strict, "".join("1" if flag else "0" for flag in (exposed, active, focused)), self.retained(),
                        event.isAutoRepeat(), event.text() == _KEYS[self.edits:self.edits + 1], self.edits),
                        file=sys.stderr, flush=True)
                    app.exit(2)
                    return
                if not exposed:
                    print("EDITOR-KEY-WHILE-UNEXPOSED accepted edits=%s" % self.edits, file=sys.stderr, flush=True)
                self.edits += 1
            super().keyPressEvent(event)
            self.report()

    editor = Editor()
    document = editor.document()
    editor.show()
    window = editor.windowHandle()
    native = int(window.winId())
    window.installEventFilter(editor)
    timer = QTimer(editor)
    timer.timeout.connect(editor.report)
    timer.start(50)
    return editor


class _Draft:
    def __init__(self, session, proc):
        self.session = session
        self.proc = proc
        self.edits = 0
        self.pending = False
        self.samples = Counter()

    def _alive(self):
        self.session.check()
        if self.proc.poll() is not None:
            raise RuntimeError("original unsaved editor exited")

    def _sample(self, recovery):
        """Return only fixed categories, not titles, IPC payloads or process IDs."""
        self._alive()
        status = self.session.msg("status")
        listing = self.session.msg("windows")
        rows = listing["windows"]
        if status["ok"] is not True or listing["ok"] is not True or status["locked"] is not False:
            return "unavailable"
        if status["window_count"] != len(rows):
            return "count-changed"
        if len(rows) != 1 + int(recovery):
            return "window-count"
        if any(row["workspace"] != status["workspace"] or row["minimized"] is not False
               or row["scratchpad"] is not False or min(row["width"], row["height"]) <= 0
               for row in rows):
            return "not-visible"
        editors = [row for row in rows if row["app_id"] == EDITOR_ID]
        if len(editors) != 1:
            return "wrong-editor"
        draft = editors[0]
        if recovery:
            other = next(row for row in rows if row is not draft)
            if not other["title"].startswith("마시멜로 복구"):
                return "wrong-recovery"
        focused = [row for row in rows if row["focused"] is True]
        if not focused:
            # No focused app can also mean a layer owns focus. Only the
            # compositor's own transition trace distinguishes those cases.
            return "focus-changed" if status["focused_app_id"] else "no-app-focus"
        if len(focused) != 1:
            return "ambiguous-focus"
        if status["focused_app_id"] != focused[0]["app_id"]:
            return "focus-changed"
        ready = focused[0] is draft
        status_title, listed_title = status["focused_title"], focused[0]["title"]
        if status_title != listed_title:
            # These are separate IPC snapshots. Re-observe only when both
            # carry the exact current editor receipt, with no evidence that
            # Qt lost activation or keyboard focus. Never dispatch from them.
            current = (_title(self.proc.pid, self.edits, True),
                       _title(self.proc.pid, self.edits, False) + "011")
            if ready and all(isinstance(value, str) and value.startswith(current)
                             for value in (status_title, listed_title)):
                return "editor-title-changed"
            return "title-changed"
        title = draft["title"]
        if title.startswith(_title(self.proc.pid, self.edits, ready)):
            return "editor" if ready else "recovery"
        idle = _title(self.proc.pid, self.edits, False)
        if ready and title.startswith(idle):
            flags = title[len(idle):len(idle) + 3]
            if len(flags) == 3 and set(flags) <= {"0", "1"} and flags != "111":
                return "qt-idle-" + flags
            return "qt-idle"
        return "wrong-receipt"

    def _observe(self, recovery, phase):
        result = self._sample(recovery)
        self.samples[phase + ":" + result] += 1
        return result

    def _focus(self, recovery, phase):
        result = self._observe(recovery, phase)
        return result if result in ("editor", "recovery") else None

    def _headless_target(self):
        """Validate the private output and readiness without sending input."""
        session = self.session
        self._alive()
        env, work = session.env, session.work
        daemon = session.shell.parent / "bin/marshmallow-daemon"
        if (session.display is not None or env.get("WAYLAND_DISPLAY") != "mm-recovery"
                or env.get("XDG_RUNTIME_DIR") != str(work / "runtime")
                or env.get("DBUS_SESSION_BUS_ADDRESS") != f"unix:path={work}/bus"
                or any(name in env for name in ("DISPLAY", "XAUTHORITY", "WAYLAND_SOCKET"))
                or env.get("MARSHMALLOW_DAEMON") != str(daemon) or not daemon.is_relative_to(work)
                or daemon.resolve() != daemon or not daemon.is_file()):
            raise RuntimeError("virtual keyboard requires the disposable headless login")

        status = session.msg("status")
        reply = session.msg("outputs")
        rows = reply["outputs"]
        if (status["ok"] is not True or status["socket"] != "mm-recovery"
                or status["backend"] != "headless" or status["output_count"] != 1
                or reply["ok"] is not True or len(rows) != 1
                or any(rows[0].get(key) != value for key, value in (
                    ("name", "HEADLESS-1"), ("make", "Marshmallow"), ("model", "Headless")))
                or rows[0]["primary"] is not True or min(rows[0]["width"], rows[0]["height"]) <= 0):
            raise RuntimeError("virtual keyboard requires exactly the private HEADLESS-1 output")
        # Check the original process, socket and actual client keyboard
        # focus again after the output observation. No focus repair.
        return daemon, self._observe(False, "dispatch")

    def _headless_key(self, daemon):
        """Dispatch once, using only the validated disposable keyboard."""
        env, work = self.session.env, self.session.work
        serial = self.edits + 1
        body = {"kind": "key", "name": _KEYS[self.edits], "id": serial}
        expected = {"version": 1, "kind": "virtual-keyboard", "ok": True}
        try:
            result = subprocess.run([daemon, "--virtual-keyboard"], cwd=work, env=env,
                                    input=json.dumps(body) + "\n", stdout=subprocess.PIPE,
                                    stderr=subprocess.DEVNULL, text=True, errors="replace", timeout=5)
            if result.returncode or len(result.stdout) > 1024:
                raise ValueError("virtual keyboard helper failed")
            records = [json.loads(line, object_pairs_hook=_receipt_fields) for line in result.stdout.splitlines()]
            wanted = [dict(expected, ready=True), dict(expected, id=serial)]
            if json.dumps(records, sort_keys=True) != json.dumps(wanted, sort_keys=True):
                raise ValueError("unexpected keyboard receipt")
        except (OSError, subprocess.SubprocessError, ValueError):
            raise RuntimeError("one-shot virtual key not acknowledged") from None

    def verify(self, *, recovery=False):
        """Send each key once, only with compositor *and* Qt focus."""
        if self.pending or self.edits >= len(_KEYS):
            raise RuntimeError("no further edit authorized after a lost receipt or exhausted keys")
        display = self.session.display
        if recovery and display is None:
            raise RuntimeError("headless trial does not send the fallback switch shortcut")
        self.samples.clear()
        started = time.monotonic()
        stage = "first" if not self.edits else "continued"
        try:
            self._edit(display, recovery)
        finally:
            if display is None:
                elapsed = round((time.monotonic() - started) * 1000)
                print(f"editor {stage} elapsed_ms={elapsed} samples={dict(self.samples)}", flush=True)

    def _edit(self, display, recovery):
        wait = self.session.wait
        if recovery and wait("editor and recovery window", lambda: self._focus(True, "fallback")) == "recovery":
            # The new fallback window may legitimately take focus. Never
            # repair lost focus after an ordinary daemon or shell restart.
            self._alive()
            self.pending = True
            display._send(self.session.compositor, _SWITCH)

        # A single matching IPC pair can land mid-transition at startup or
        # as the Settings layer closes. Use consecutive observations within
        # the existing wait budget. Never repair focus or retry dispatch.
        consecutive = 0

        def retained():
            nonlocal consecutive
            observation = self._observe(recovery, "before")
            ready = observation == "editor"
            if display is None and self.pending and not ready and observation not in _EXPOSURE_TRANSITIONS:
                raise RuntimeError("private headless editor changed during dispatch observation")
            consecutive = consecutive + 1 if ready else 0
            if display is not None:
                return ready
            if consecutive < 2:
                return None
            self.pending = True
            daemon, final = self._headless_target()
            if final == "editor":
                return daemon
            # Wayland may briefly suspend Qt exposure without changing
            # keyboard focus; the two IPC reads can straddle its new title.
            # Within the existing deadline require two fresh good samples and
            # revalidate the output. No key has been sent at this point.
            if final in _EXPOSURE_TRANSITIONS:
                consecutive = 0
                return None
            raise RuntimeError("private headless editor not confirmed at dispatch")

        target = wait("retained editor focus", retained)
        self.pending = True
        if display is None:
            self._headless_key(target)
        else:
            self._alive()
            display._send(self.session.compositor, _KEYS[self.edits])
        self.edits += 1
        wait("fresh unsaved edit", lambda: self._focus(recovery, "after") == "editor")
        self._alive()
        self.pending = False


@contextmanager
def editor(session):
    from folder_nested import running

    session.check()
    with running(session.work, session.env, sys.executable, "-I", "-B",
                 Path(__file__).resolve(), "--private-editor") as proc:
        draft = _Draft(session, proc)
        draft.verify()
        yield draft


if __name__ == "__main__":
    if (sys.argv[1:] != ["--private-editor"] or os.environ.get("WAYLAND_SOCKET")
            or Path.cwd() / "runtime" != Path(os.environ.get("XDG_RUNTIME_DIR", ""))
            or os.environ.get("WAYLAND_DISPLAY") != "mm-recovery"
            or os.environ.get("DBUS_SESSION_BUS_ADDRESS") != f"unix:path={Path.cwd()}/bus"):
        sys.exit(2)
    from PySide6.QtWidgets import QApplication

    app = QApplication(["editor", "-platform", "wayland"])
    app.setDesktopFileName(EDITOR_ID)
    if app.platformName() != "wayland":
        sys.exit(2)
    widget = _widget(app)
    sys.exit(app.exec())
