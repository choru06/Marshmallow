#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Recover from native marshmallow-compositor start failures instead of a silent login loop.

``marshmallow-session --native`` runs the compositor through this helper. It
records how each start ended in ``$XDG_STATE_HOME/marshmallow/session-recovery.json``:

* A start that fails within ``EARLY_SECONDS`` is retried once, in the same
  login, in safe mode: built-in default settings instead of the user's
  ``compositor.toml``, no XWayland, a software cursor and (when the
  compositor offers it) a single display.
* After ``SAFE_AFTER`` consecutive early failures of the normal mode, the next
  logins go straight to safe mode for ``SAFE_HOLD_SECONDS`` or until
  ``--reset-recovery``.
* When safe mode fails too, the helper exits with the compositor's status so
  the display manager shows its greeter again, and the next successful login
  says what happened.

The log of every failed start is kept beside the session log, so the next
retry cannot rotate it away. Once the shell's notification service is up, one
desktop notification explains the fallback and where the log is. Nothing here
changes or deletes the user's settings.
"""
import argparse
import fcntl
import json
import os
from pathlib import Path
import shlex
import signal
import subprocess
import sys
import threading
import time

EARLY_SECONDS = 30.0
SAFE_AFTER = 2
SAFE_HOLD_SECONDS = 24 * 60 * 60
MAX_FAILURES = 3
MAX_RECORD = 16 * 1024
KEEP_LOG_BYTES = 4 * 1024 * 1024
HELP_TIMEOUT = 5
NOTICE_WAIT = 120.0
POLL_INTERVAL = 1.0
BUSCTL_TIMEOUT = 5
# Seconds a recorded wall-clock timestamp may lie in the future (clock
# adjustment after boot) before it is treated as stale.
CLOCK_SKEW = 300.0
STOP_SIGNALS = (signal.SIGTERM, signal.SIGHUP, signal.SIGINT)
STOP_CODES = {-sig for sig in STOP_SIGNALS} | {128 + sig for sig in STOP_SIGNALS}
SAFE_ENV = {"MARSHMALLOW_SOFTWARE_CURSOR": "1", "MARSHMALLOW_SESSION_SAFE_MODE": "1"}
SAFE_CONFIG_TEXT = (
    "# Marshmallow safe mode: the compositor's built-in defaults.\n"
    "# Recreated on every safe-mode start; your compositor.toml is not used or changed.\n"
)
NOTIFICATIONS = "org.freedesktop.Notifications"
NOTIFICATIONS_PATH = "/org/freedesktop/Notifications"
BUS = "org.freedesktop.DBus"
BUS_PATH = "/org/freedesktop/DBus"


def state_dir(environ=None):
    environ = os.environ if environ is None else environ
    base = environ.get("XDG_STATE_HOME", "")
    if not base or not os.path.isabs(base):
        home = environ.get("HOME", "")
        if not home or not os.path.isabs(home):
            raise ValueError("HOME must be an absolute path")
        base = os.path.join(home, ".local", "state")
    return Path(base) / "marshmallow"


def empty_record():
    return {"version": 1, "normal_failures": [], "pending": None}


def _valid_time(value):
    # JSON integers can overflow float(), and even a finite float can
    # overflow the platform clock when formatting a pending notification.
    if type(value) not in (int, float) or value < 0:
        return False
    try:
        time.localtime(float(value))
    except (OSError, OverflowError, ValueError):
        return False
    return True


def _valid_text(value, limit):
    # json.loads accepts isolated surrogate escapes. The status JSON and
    # notification arguments need UTF-8, and argv cannot contain NUL.
    if not isinstance(value, str) or len(value) > limit or "\0" in value:
        return False
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _clean_failure(value):
    if not isinstance(value, dict):
        return None
    mode, status, seconds, at = (value.get(key) for key in ("mode", "status", "seconds", "at"))
    if (mode not in ("normal", "safe") or not _valid_text(status, 64)
            or not _valid_time(seconds) or not _valid_time(at)):
        return None
    log = value.get("log")
    if log is not None and (not _valid_text(log, 4096) or not os.path.isabs(log)):
        log = None
    kind = value.get("kind")
    if kind not in ("early", "crash", "both"):
        return None
    return {"mode": mode, "kind": kind, "status": status, "seconds": float(seconds),
            "at": float(at), "log": log}


def decode_record(raw):
    """A validated record; anything unexpected yields a fresh record, never an error."""
    try:
        value = json.loads(raw)
    except (ValueError, RecursionError):
        return empty_record()
    if not isinstance(value, dict) or value.get("version") != 1:
        return empty_record()
    failures = value.get("normal_failures")
    if not isinstance(failures, list) or not all(_valid_time(item) for item in failures):
        failures = []
    pending = _clean_failure(value.get("pending"))
    return {"version": 1, "normal_failures": sorted(float(item) for item in failures)[-MAX_FAILURES:],
            "pending": pending}


def recent_failures(record, now):
    """Consecutive early normal-mode failures still inside the hold window."""
    return [stamp for stamp in record["normal_failures"]
            if stamp <= now + CLOCK_SKEW and now - stamp <= SAFE_HOLD_SECONDS]


def plan(record, now, force_safe=False):
    """``(mode, reason)`` for the next start: normal unless safe mode is due."""
    if force_safe:
        return "safe", "requested"
    if len(recent_failures(record, now)) >= SAFE_AFTER:
        return "safe", "repeated"
    return "normal", None


def describe_status(code):
    if code < 0 or code > 128 and code - 128 < 65:
        number = -code if code < 0 else code - 128
        try:
            return "signal " + signal.Signals(number).name
        except ValueError:
            return "signal %d" % number
    return "exit %d" % code


def classify(code, seconds, interrupted):
    """``clean``, ``stopped`` (logout or session end), ``early`` or ``crash``."""
    if interrupted or code in STOP_CODES:
        return "stopped"
    if code == 0:
        return "clean"
    return "early" if seconds <= EARLY_SECONDS else "crash"


def safe_command(argv, safe_config, single_output=False):
    """The normal compositor command with safe-mode options; ``--spawn`` values are kept."""
    command = [argv[0], "--config", str(safe_config)]
    if single_output:
        command.append("--native-single-output")
    index = 1
    while index < len(argv):
        arg = argv[index]
        if arg in ("--config", "--spawn", "--transform") and index + 1 < len(argv):
            if arg != "--config":
                command.extend(argv[index:index + 2])
            index += 2
            continue
        if arg not in ("--xwayland-satellite", "--native-single-output"):
            command.append(arg)
        index += 1
    return command


def offers_single_output(compositor, run=subprocess.run):
    """True when this compositor build accepts ``--native-single-output``."""
    try:
        result = run([compositor, "--help"], stdin=subprocess.DEVNULL, capture_output=True,
                     text=True, timeout=HELP_TIMEOUT)
    except (OSError, subprocess.SubprocessError):
        return False
    return "--native-single-output" in (result.stdout or "")


class Store:
    """The recovery record, read and written under an advisory lock."""

    def __init__(self, directory):
        self.directory = Path(directory)
        self.path = self.directory / "session-recovery.json"

    def _open_lock(self):
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(self.directory / "session-recovery.lock",
                     os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        fcntl.flock(fd, fcntl.LOCK_EX)
        return fd

    def load(self):
        try:
            fd = os.open(self.path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK)
        except FileNotFoundError:
            return empty_record()
        except OSError:
            return empty_record()
        try:
            with os.fdopen(fd, "rb") as stream:
                raw = stream.read(MAX_RECORD + 1)
        except OSError:
            return empty_record()
        if len(raw) > MAX_RECORD:
            return empty_record()
        return decode_record(raw)

    def update(self, change, *, require_write=False):
        """Recording is best effort during login; an explicit reset must persist."""
        try:
            lock = self._open_lock()
        except OSError as error:
            if require_write:
                raise
            print("marshmallow-session: cannot record start result: %s" % error, file=sys.stderr)
            record = self.load()
            change(record)
            return record
        try:
            record = self.load()
            change(record)
            temporary = self.directory / (".session-recovery.%d.tmp" % os.getpid())
            try:
                fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
                with os.fdopen(fd, "w", encoding="utf-8") as stream:
                    json.dump(record, stream, ensure_ascii=False)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(temporary, self.path)
            except OSError as error:
                try:
                    temporary.unlink()
                except OSError:
                    pass
                if require_write:
                    raise
                print("marshmallow-session: cannot record start result: %s" % error, file=sys.stderr)
            return record
        finally:
            os.close(lock)


def keep_log(log_path, mode):
    """Copy the end of a failed start's log aside; return the copy's path or None."""
    if log_path is None:
        return None
    source = Path(log_path)
    target = source.with_name(source.stem + ".failed-" + mode + source.suffix)
    temporary = target.with_name("." + target.name + ".tmp")
    try:
        with open(source, "rb") as stream:
            stream.seek(0, os.SEEK_END)
            size = stream.tell()
            stream.seek(max(0, size - KEEP_LOG_BYTES))
            data = stream.read(KEEP_LOG_BYTES)
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
        os.replace(temporary, target)
    except OSError:
        try:
            temporary.unlink()
        except OSError:
            pass
        return None
    return str(target)


def open_log(log_path):
    """Rotate ``PATH`` to ``PATH.prev`` like the session launcher did, then append."""
    if log_path is None:
        return None
    path = Path(log_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() or path.is_symlink():
        os.replace(path, str(path) + ".prev")
    return os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_CLOEXEC, 0o600)


def run_child(command, env, log_fd):
    """Run the compositor; forward a session stop to it. Returns ``(code, interrupted)``."""
    child = None
    stopping = False

    def stop(_sig, _frame):
        nonlocal stopping
        stopping = True
        if child is not None and child.poll() is None:
            child.terminate()

    previous = {sig: signal.signal(sig, stop) for sig in STOP_SIGNALS}
    try:
        output = log_fd if log_fd is not None else None
        child = subprocess.Popen(command, env=env, stdin=subprocess.DEVNULL,
                                 stdout=output, stderr=output)
        if stopping and child.poll() is None:
            child.terminate()
        return child.wait(), stopping
    finally:
        if child is not None and child.poll() is None:
            child.terminate()
            child.wait()
        for sig, handler in previous.items():
            signal.signal(sig, handler)


def run_managed_child(command, env, log_fd):
    # Own one control socket per attempt, never reusing a failed login's
    # endpoint or leases when restarting with the safe configuration.
    from session_supervisor import run_session
    code, stopped = run_session(command, env["XDG_RUNTIME_DIR"], env, log_fd=log_fd)
    return (0 if stopped else code), stopped


def _clock_text(stamp):
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(stamp))


def laptop_rollback_hint(module=__file__):
    """A rollback line for a laptop install that kept an update checkpoint, else None."""
    root = Path(module).resolve().parents[2]
    if (root.parent.name != "marshmallow-standalone" or root.parent.parent.name != "marshmallow-laptop"
            or not (root / "laptop.py").is_file()
            or not root.with_name("." + root.name + ".rollback-checkpoint").is_dir()):
        return None
    return ("업데이트한 뒤부터 이렇다면 그래픽 세션을 열지 않고 TTY에서 %s로 "
            "업데이트 전 설치본을 미리 보고 되돌릴 수 있어요."
            % shlex.join(["python3", "-B", str(root / "laptop.py"), "rollback"]))


def notice(pending, reason, failure_now, rollback=None):
    """``(summary, body)`` of the desktop notification for this start, or None."""
    parts = []
    summary = None
    if failure_now is not None:
        summary = "안전 모드로 시작했어요"
        parts.append("Marshmallow가 시작하자마자 멈춰서(%s) 사용자 설정, X11 앱 지원, "
                     "하드웨어 커서를 끄고 다시 시작했어요." % failure_now["status"])
        if failure_now.get("log"):
            parts.append("실패 기록: " + failure_now["log"])
    elif reason == "repeated":
        summary = "이번에도 안전 모드로 시작했어요"
        parts.append("평소 설정으로 시작하지 못한 일이 연달아 있어서 사용자 설정, X11 앱 지원, "
                     "하드웨어 커서를 끄고 시작했어요. 하루가 지나면 평소 설정으로 다시 시도해요.")
    elif reason == "requested":
        summary = "안전 모드로 시작했어요"
        parts.append("요청대로 사용자 설정, X11 앱 지원, 하드웨어 커서를 끄고 시작했어요.")
    if pending is not None:
        when = _clock_text(pending["at"])
        if pending["kind"] == "both":
            line = "%s 로그인에서 Marshmallow가 안전 모드로도 시작하지 못했어요(%s)." % (when, pending["status"])
        elif pending["kind"] == "crash":
            line = "%s 세션이 갑자기 끝났어요(%s)." % (when, pending["status"])
        else:
            line = "%s 로그인에서 Marshmallow가 시작하자마자 멈췄어요(%s)." % (when, pending["status"])
        parts.append(line)
        if pending.get("log"):
            parts.append("그때 기록: " + pending["log"])
        summary = summary or "지난번 Marshmallow 세션에 문제가 있었어요"
    if summary is None:
        return None
    if reason == "repeated" or failure_now is not None:
        parts.append("원인을 고친 뒤 터미널에서 marshmallow-session --reset-recovery를 실행하고 "
                     "다시 로그인하면 평소 설정으로 시작해요.")
    if rollback and (reason == "repeated" or failure_now is not None
                     or (pending is not None and pending["kind"] != "crash")):
        parts.append(rollback)
    return summary, "\n".join(parts)


def notify_argv(summary, body):
    # Notify(app_name s, replaces_id u, app_icon s, summary s, body s,
    #        actions as, hints a{sv}, expire_timeout i); urgency 1 = normal.
    return ["busctl", "--user", "--timeout=%d" % BUSCTL_TIMEOUT, "call", NOTIFICATIONS,
            NOTIFICATIONS_PATH, NOTIFICATIONS, "Notify", "susssasa{sv}i",
            "Marshmallow", "0", "dialog-warning", summary, body, "0", "1", "urgency", "y", "1", "0"]


def owner_argv():
    return ["busctl", "--user", "--timeout=%d" % BUSCTL_TIMEOUT, "call", BUS, BUS_PATH, BUS,
            "NameHasOwner", "s", NOTIFICATIONS]


def post_notice(message, run=subprocess.run, sleep=time.sleep, clock=time.monotonic, wait=NOTICE_WAIT):
    """Wait for the shell's notification service (never activating one) and post once."""
    summary, body = message
    deadline = clock() + wait
    while True:
        try:
            result = run(owner_argv(), stdin=subprocess.DEVNULL, capture_output=True,
                         text=True, timeout=BUSCTL_TIMEOUT + 5)
        except FileNotFoundError:
            return False
        except (OSError, subprocess.SubprocessError):
            result = None
        if result is not None and result.returncode == 0 and result.stdout.strip() == "b true":
            break
        if clock() >= deadline:
            return False
        sleep(POLL_INTERVAL)
    try:
        result = run(notify_argv(summary, body), stdin=subprocess.DEVNULL, capture_output=True,
                     text=True, timeout=BUSCTL_TIMEOUT + 5)
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0


def log_line(log_fd, text):
    """Write one launcher message at the top of a session log (stderr without one)."""
    line = (text + "\n").encode("utf-8", "replace")
    if log_fd is None:
        sys.stderr.buffer.write(line)
        sys.stderr.flush()
        return
    try:
        os.write(log_fd, line)
    except OSError:
        pass


class Launcher:
    """One login: the normal start, an immediate safe retry, and the record updates."""

    def __init__(self, store, log_path, environ, *, run_child=run_child, wall=time.time,
                 monotonic=time.monotonic, notifier=None, single_output=offers_single_output,
                 note=None, rollback=None):
        self.store = store
        self.log_path = log_path
        self.environ = dict(environ)
        self.run_child = run_child
        self.wall = wall
        self.monotonic = monotonic
        self.notifier = notifier
        self.single_output = single_output
        self.note = note
        self.rollback = rollback

    def _start(self, command, env):
        log_fd = open_log(self.log_path)
        if self.note:
            log_line(log_fd, self.note)
        started = self.monotonic()
        try:
            code, interrupted = self.run_child(command, env, log_fd)
        finally:
            if log_fd is not None:
                os.close(log_fd)
        return code, self.monotonic() - started, interrupted

    def _announce(self, message):
        if message is None or self.notifier is None:
            return
        self.notifier(message)

    def safe_config(self):
        path = self.store.directory / "safe-mode.toml"
        self.store.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        temporary = path.with_name(".safe-mode.toml.tmp")
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(SAFE_CONFIG_TEXT)
        os.replace(temporary, path)
        return path

    def run(self, command, force_safe=False):
        pending_holder = {}

        def take_pending(record):
            pending_holder["pending"] = record["pending"]
            record["pending"] = None

        record = self.store.update(take_pending)
        pending = pending_holder.get("pending")
        mode, reason = plan(record, self.wall(), force_safe)
        failure_now = None
        if mode == "normal":
            if pending is not None:
                self._announce(notice(pending, None, None, self.rollback))
                pending = None
            code, seconds, interrupted = self._start(command, self.environ)
            outcome = classify(code, seconds, interrupted)
            failure = self._failure("normal", code, seconds, outcome)
            if outcome != "early":
                def finish_normal(record):
                    record["normal_failures"] = []
                    if failure is not None:
                        record["pending"] = failure
                self.store.update(finish_normal)
                return code
            print("marshmallow-session: the compositor stopped after %.1f s (%s); retrying in safe mode."
                  % (seconds, failure["status"]), file=sys.stderr)

            def add_failure(record):
                now = self.wall()
                record["normal_failures"] = (recent_failures(record, now) + [now])[-MAX_FAILURES:]
            self.store.update(add_failure)
            failure_now = failure
        try:
            safe = safe_command(command, self.safe_config(), self.single_output(command[0]))
        except OSError as error:
            print("marshmallow-session: cannot prepare safe mode: %s" % error, file=sys.stderr)
            if failure_now is not None:
                self.store.update(lambda record: record.update(pending=dict(failure_now, kind="both")))
            return 1
        env = dict(self.environ, **SAFE_ENV)
        message = notice(pending, reason, failure_now, self.rollback)
        self._announce(message)
        code, seconds, interrupted = self._start(safe, env)
        outcome = classify(code, seconds, interrupted)
        failure = self._failure("safe", code, seconds, outcome)
        if outcome == "early":
            failure["kind"] = "both"
            print("marshmallow-session: safe mode also stopped after %.1f s (%s). Returning to the "
                  "login screen; choose another session there or run marshmallow-session --check from a TTY."
                  % (seconds, failure["status"]), file=sys.stderr)
        if failure is not None:
            self.store.update(lambda record: record.update(pending=failure))
        return code

    def _failure(self, mode, code, seconds, outcome):
        if outcome not in ("early", "crash"):
            return None
        log = keep_log(self.log_path, mode)
        return {"mode": mode, "kind": outcome, "status": describe_status(code),
                "seconds": round(seconds, 1), "at": self.wall(), "log": log}


def background_notifier(message):
    thread = threading.Thread(target=post_notice, args=(message,), daemon=True)
    thread.start()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="action", required=True)
    start = sub.add_parser("run", help="start the compositor command after --")
    start.add_argument("--log", help="session log path (rotated to PATH.prev)")
    start.add_argument("--note", help="launcher message to write at the top of the session log")
    start.add_argument("--safe-mode", action="store_true", help="start in safe mode now")
    start.add_argument("--managed", action="store_true", help="own the control socket for this native login")
    start.add_argument("command", nargs=argparse.REMAINDER)
    sub.add_parser("status", help="print the recovery record as JSON")
    sub.add_parser("reset", help="forget recorded failures so the next login starts normally")
    args = parser.parse_args(argv)
    if args.action == "run":
        command = args.command[1:] if args.command[:1] == ["--"] else args.command
        if not command:
            parser.error("run needs a compositor command after --")
        if args.log is not None and not os.path.isabs(args.log):
            parser.error("--log needs an absolute path")
    if args.action != "run":
        try:
            store = Store(state_dir())
            if args.action == "status":
                record = store.load()
                now = time.time()
                mode, reason = plan(record, now)
                print(json.dumps({"next": mode, "reason": reason,
                                  "recentFailures": len(recent_failures(record, now)),
                                  "safeAfter": SAFE_AFTER, "pending": record["pending"]}, ensure_ascii=False))
                return 0
            store.update(lambda record: record.update(empty_record()), require_write=True)
            print("Recorded start failures cleared; the next login starts with your settings.")
            return 0
        except (OSError, ValueError) as error:
            print("marshmallow-session: start recovery unavailable: %s" % error, file=sys.stderr)
            return 1
    runner = run_child
    if args.managed:
        from session_supervisor import runtime_directory
        if os.getuid() == 0 or os.getuid() != os.geteuid() or any(os.environ.get(name) for name in
                ("WAYLAND_DISPLAY", "WAYLAND_SOCKET", "DISPLAY")):
            parser.error("start the native session as an ordinary user outside a graphical session")
        try:
            runtime_directory(os.environ.get("XDG_RUNTIME_DIR", ""))
        except (ValueError, OSError) as error:
            parser.error(str(error))
        runner = run_managed_child
    try:
        store = Store(state_dir())
        store.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    except (OSError, ValueError) as error:
        # Without a usable state directory, start exactly as the launcher did
        # before this helper existed rather than refusing the login.
        print("marshmallow-session: start recovery unavailable: %s" % error, file=sys.stderr)
        if args.safe_mode:
            print("marshmallow-session: cannot prepare the requested safe configuration", file=sys.stderr)
            return 1
        try:
            log_fd = open_log(args.log)
        except OSError:
            log_fd = None
        if log_fd is not None:
            os.dup2(log_fd, 1)
            os.dup2(log_fd, 2)
        if args.note:
            log_line(log_fd, args.note)
        if args.managed:
            return exit_status(runner(command, os.environ, log_fd)[0])
        os.execvp(command[0], command)
    try:
        rollback = laptop_rollback_hint()
    except OSError:
        rollback = None
    launcher = Launcher(store, args.log, os.environ, run_child=runner, notifier=background_notifier, note=args.note,
                        rollback=rollback)
    try:
        return exit_status(launcher.run(command, force_safe=args.safe_mode))
    except OSError as error:
        print("marshmallow-session: cannot start the compositor: %s" % error, file=sys.stderr)
        return 1


def exit_status(code):
    return 128 - code if code < 0 else code


if __name__ == "__main__":
    raise SystemExit(main())
