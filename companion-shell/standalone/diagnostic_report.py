#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Shareable Marshmallow diagnostic report: read-only, time-bounded, never uploaded.

Collects versions, the OS and GPU drivers, the session type, the native start
requirements, the start-recovery record, the session diagnostic, the
installation recovery status and the end of the compositor logs. Every line
passes through ``report_redaction`` before it is printed or saved.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import platform
import pwd
import re
import shutil
import signal
import socket
import stat
import subprocess
import sys
import time

sys.dont_write_bytecode = True
STANDALONE = Path(__file__).resolve().parent
ROOT = STANDALONE.parents[1]
if str(STANDALONE) not in sys.path:
    sys.path.insert(0, str(STANDALONE))

from report_redaction import Redactor  # noqa: E402

COMMAND_TIMEOUT = 20
VERSION_TIMEOUT = 5
OUTPUT_LIMIT = 256 * 1024
LOG_BYTES = 64 * 1024
LOG_LINES = 60
LINE_LIMIT = 400
LOG_NAMES = ("compositor.log", "compositor.log.prev", "compositor.failed-normal.log", "compositor.failed-safe.log")
TOKEN = re.compile(r"[A-Za-z0-9._+-]{1,64}")
BACKENDS = ("kwin", "wayfire", "labwc", "hyprland", "niri", "ext-toplevel", "marshmallow")
SESSION_TYPES = ("wayland", "x11", "tty", "mir", "unspecified")
SEAT_BACKENDS = ("seatd", "logind", "builtin", "noop")
OS_KEYS = ("ID", "ID_LIKE", "VERSION_ID", "VARIANT_ID", "BUILD_ID")
NOT_COLLECTED = "메모·파일 내용, 창 목록, 클립보드, 알림 내용, 환경 변수 값, 주변 네트워크 목록"


def _token(value, allowed=None):
    """A short identifier from a known set or of safe characters, else None."""
    if not isinstance(value, str) or not value:
        return None
    if allowed is not None:
        return value if value in allowed else "other"
    return value if TOKEN.fullmatch(value) else "other"


def bundle_version(root=ROOT):
    try:
        text = (root / "touch_session.py").read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    match = re.search(r'^VERSION = "([0-9A-Za-z.+-]{1,32})"$', text, re.MULTILINE)
    return match.group(1) if match else None


def product(root=ROOT):
    installed = root.parent.name == "marshmallow-standalone"
    return {"bundleVersion": bundle_version(root), "layout": "installed-bundle" if installed else "source-tree",
            "laptopInstall": installed and root.parent.parent.name == "marshmallow-laptop",
            "python": platform.python_version()}


def os_release(paths=(Path("/etc/os-release"), Path("/usr/lib/os-release"))):
    for path in paths:
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()[:200]
        except OSError:
            continue
        values = {}
        for line in lines:
            key, sep, value = line.partition("=")
            if sep and key in OS_KEYS:
                value = value.strip().strip("\"'")
                tokens = [_token(item) for item in value.split()][:4]
                values[key] = " ".join(item for item in tokens if item) or None
        return values
    return {}


def system():
    uname = os.uname()
    return {"os": os_release(), "kernel": _token(uname.release), "architecture": _token(uname.machine)}


def gpu_devices(drm=Path("/sys/class/drm")):
    """Driver, PCI vendor and connected connector names of each DRM card."""
    devices = []
    try:
        entries = sorted(drm.iterdir())
    except OSError:
        return devices
    for card in entries:
        if not re.fullmatch(r"card[0-9]+", card.name):
            continue
        row = {"card": card.name, "driver": None, "vendor": None, "connected": []}
        try:
            row["driver"] = _token((card / "device/driver").resolve(strict=True).name)
        except OSError:
            pass
        try:
            vendor = (card / "device/vendor").read_text(encoding="ascii").strip()
            row["vendor"] = vendor if re.fullmatch(r"0x[0-9a-fA-F]{4}", vendor) else None
        except (OSError, UnicodeDecodeError):
            pass
        for connector in entries:
            name = connector.name
            if not name.startswith(card.name + "-"):
                continue
            try:
                if (connector / "status").read_text(encoding="ascii").strip() == "connected":
                    port = _token(name[len(card.name) + 1:])
                    if port:
                        row["connected"].append(port)
            except (OSError, UnicodeDecodeError):
                continue
        devices.append(row)
    return devices


def session_environment(environ):
    desktop = [_token(item) for item in environ.get("XDG_CURRENT_DESKTOP", "").split(":") if item][:4]
    return {
        "sessionType": _token(environ.get("XDG_SESSION_TYPE"), SESSION_TYPES),
        "currentDesktop": desktop,
        "marshmallowStandalone": environ.get("MARSHMALLOW_STANDALONE") == "1",
        "marshmallowCompositor": _token(environ.get("MARSHMALLOW_COMPOSITOR"), BACKENDS),
        "seatBackend": _token(environ.get("LIBSEAT_BACKEND"), SEAT_BACKENDS),
        # Presence only: their values name sockets, hosts or private channels.
        "present": {name: bool(environ.get(name)) for name in (
            "WAYLAND_DISPLAY", "DISPLAY", "SSH_CONNECTION", "MARSHMALLOW_SESSION_CONTROL",
            "MARSHMALLOW_SESSION_SAFE_MODE", "MARSHMALLOW_XWAYLAND_MISSING", "XDG_RUNTIME_DIR")},
    }


def run(command, timeout=COMMAND_TIMEOUT, environ=None):
    """``(returncode, stdout, stderr)``; a missing program or timeout gives returncode None.

    The command runs in its own process group so that a helper it started
    cannot keep the pipes open past the deadline."""
    env = dict(os.environ if environ is None else environ, PYTHONDONTWRITEBYTECODE="1")
    try:
        child = subprocess.Popen([str(part) for part in command], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, env=env, start_new_session=True)
    except OSError as error:
        return None, "", error.strerror or "실행할 수 없음"
    try:
        out, err = child.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(child.pid, signal.SIGKILL)
        except OSError:
            pass
        try:
            child.communicate(timeout=1)
        except subprocess.TimeoutExpired:
            pass
        return None, "", "시간 초과(%g초)" % timeout
    finally:
        if child.poll() is None:
            child.kill()
    return (child.returncode, out[:OUTPUT_LIMIT].decode("utf-8", "replace"),
            err[:OUTPUT_LIMIT].decode("utf-8", "replace"))


def program(name, environ, root=ROOT):
    """``(path, source)`` the session launcher would use, or ``(None, None)``."""
    variable = {"marshmallow-compositor": "MARSHMALLOW_COMPOSITOR_BIN", "marshmallow-daemon": "MARSHMALLOW_DAEMON"}[name]
    value = environ.get(variable, "")
    if os.path.isabs(value) and os.path.isfile(value) and os.access(value, os.X_OK):
        return value, "environment"
    bundled = root / "companion-shell/bin" / name
    if bundled.is_file() and os.access(bundled, os.X_OK):
        return str(bundled), "bundle"
    found = shutil.which(name, path=environ.get("PATH"))
    return (found, "PATH") if found else (None, None)


def binaries(environ, root=ROOT):
    compositor, source = program("marshmallow-compositor", environ, root)
    daemon, daemon_source = program("marshmallow-daemon", environ, root)
    # The daemon has no --version; its presence and origin are reported instead.
    result = {"compositor": {"found": compositor is not None, "source": source, "version": None},
              "daemon": {"found": daemon is not None, "source": daemon_source}}
    if compositor:
        code, out, _ = run([compositor, "--version"], VERSION_TIMEOUT, environ)
        if code == 0:
            result["compositor"]["version"] = out.strip().splitlines()[0][:120] if out.strip() else None
    return result


def start_requirements(environ, root=ROOT):
    """The native launcher's own ``--check``: which required items are missing."""
    launcher = root / "companion-shell/standalone/marshmallow-session.sh"
    if not launcher.is_file():
        return {"available": False, "ready": None, "missing": [], "optionalMissing": [], "lines": []}
    code, out, err = run(["sh", launcher, "--native", "--check"], COMMAND_TIMEOUT, environ)
    lines = [line for line in out.splitlines() if line.strip()][:80]
    missing = []
    optional = []
    for line in lines:
        kind, _, rest = line.partition(": ")
        name, _, detail = rest.partition(": ")
        if "missing" in detail or "inaccessible" in detail or "unavailable" in detail:
            (missing if kind == "required" else optional).append({"name": name, "detail": detail})
    return {"available": code is not None, "ready": code == 0 if code is not None else None,
            "missing": missing, "optionalMissing": optional, "lines": lines,
            "error": err.strip().splitlines()[-1][:200] if code is None and err.strip() else None}


def _when(stamp):
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(stamp))


def start_recovery(environ, now=None):
    """The compositor start guard's record, read without its lock or any write."""
    import compositor_start_guard as guard
    now = time.time() if now is None else now
    try:
        directory = guard.state_dir(environ)
    except ValueError:
        return {"available": False}, ["시작 복구 기록 위치를 알 수 없습니다(HOME 확인 필요)."]
    record = guard.Store(directory).load()
    mode, reason = guard.plan(record, now)
    recent = len(guard.recent_failures(record, now))
    pending = record["pending"]
    data = {"available": True, "next": mode, "reason": reason, "recentFailures": recent,
            "safeAfter": guard.SAFE_AFTER, "pending": None}
    advice = []
    if pending is not None:
        data["pending"] = {"mode": pending["mode"], "kind": pending["kind"], "status": pending["status"],
                           "seconds": pending["seconds"], "at": _when(pending["at"]),
                           "logKept": pending.get("log") is not None}
        when = _when(pending["at"])
        if pending["kind"] == "both":
            advice.append("%s 로그인에서 안전 모드로도 시작하지 못했습니다(%s). GPU 드라이버나 좌석(seatd·logind) "
                          "문제일 수 있습니다. TTY에서 marshmallow-session --native --check로 필수 항목을 확인하세요."
                          % (when, pending["status"]))
        elif pending["kind"] == "crash":
            advice.append("%s 세션이 갑자기 끝났습니다(%s). 아래 로그 끝부분에서 마지막 오류를 확인하세요."
                          % (when, pending["status"]))
        else:
            advice.append("%s 로그인에서 시작하자마자 멈춰(%s) 안전 모드로 다시 시작했습니다." % (when, pending["status"]))
    if mode == "safe":
        advice.append("평소 설정으로 연속 %d번 시작하지 못해 다음 로그인도 안전 모드로 시작합니다(최대 24시간). "
                      "원인을 고친 뒤 marshmallow-session --reset-recovery를 실행하고 다시 로그인하세요." % recent)
    return data, advice


def installation_recovery(environ, data_home=None, root=ROOT):
    """``touch_session.py recovery-status`` (read-only) and its recovery-center wording."""
    tool = root / "touch_session.py"
    if not tool.is_file():
        return {"available": False}, []
    command = [sys.executable, "-B", tool, "recovery-status", "--standalone"]
    if data_home is not None:
        command += ["--data-home", data_home]
    code, out, err = run(command, COMMAND_TIMEOUT, environ)
    if code != 0:
        reason = (err.strip().splitlines() or ["확인할 수 없음"])[-1][:200]
        return {"available": False, "error": reason}, []
    try:
        status = json.loads(out)
    except ValueError:
        return {"available": False, "error": "응답 형식 오류"}, []
    import update_recovery_model as model
    advice = []
    try:
        guidance = model.decode_status(out.strip().encode("utf-8"))
    except ValueError:
        guidance = None
    else:
        if status.get("next") != "none":
            advice.append("설치 복구: " + guidance["advice"]
                          + (" (" + guidance["command"] + ")" if guidance["command"] else ""))
    return {"available": True, "status": status, "summary": guidance}, advice


def session_diagnostic(environ):
    code, out, err = run([sys.executable, "-B", STANDALONE / "session_diagnostics.py"], COMMAND_TIMEOUT, environ)
    if code != 0:
        return {"available": False, "error": (err.strip().splitlines() or ["확인할 수 없음"])[-1][:200]}
    try:
        value = json.loads(out)
    except ValueError:
        return {"available": False, "error": "응답 형식 오류"}
    return {"available": True, "value": value}


def tail(path, max_bytes=LOG_BYTES, max_lines=LOG_LINES):
    """The last lines of a regular file, never following a link or blocking on a FIFO."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except OSError:
        return None
    try:
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode):
                return None
            stream.seek(max(0, info.st_size - max_bytes))
            data = stream.read(max_bytes)
    except OSError:
        return None
    lines = data.decode("utf-8", "replace").splitlines()
    if info.st_size > max_bytes and lines:
        lines = lines[1:]  # The first line was cut mid-way.
    return {"modified": _when(info.st_mtime), "bytes": info.st_size,
            "lines": [line[:LINE_LIMIT] for line in lines[-max_lines:]]}


def logs(environ):
    import compositor_start_guard as guard
    try:
        directory = guard.state_dir(environ)
    except ValueError:
        return {}
    return {name: tail(directory / name) for name in LOG_NAMES}


def collect(environ=None, data_home=None, now=None, root=ROOT):
    """Raw (unredacted) observations and the Korean next-step lines."""
    environ = os.environ if environ is None else environ
    with ThreadPoolExecutor(max_workers=4) as pool:
        jobs = {"binaries": pool.submit(binaries, environ, root),
                "requirements": pool.submit(start_requirements, environ, root),
                "installation": pool.submit(installation_recovery, environ, data_home, root),
                "diagnostics": pool.submit(session_diagnostic, environ)}
        recovery, recovery_advice = start_recovery(environ, now)
        observed = {name: job.result() for name, job in jobs.items()}
    installation, installation_advice = observed["installation"]
    requirements = observed["requirements"]
    advice = []
    for item in requirements["missing"]:
        advice.append("필수 항목 없음: %s — %s" % (item["name"], item["detail"]))
    if requirements["missing"]:
        advice.append("배포 폴더에서 python3 -B laptop.py check로 설치 안내를 확인하세요.")
    advice += recovery_advice + installation_advice
    diagnostics = observed["diagnostics"]
    if diagnostics.get("available") and diagnostics["value"].get("waylandSocket"):
        stopped = sorted(name for name, state in diagnostics["value"].get("services", {}).items()
                         if state == "not-running")
        if stopped:
            advice.append("실행 중이 아닌 세션 서비스: %s. 해당 기능(알림·화면 공유·입력기 등)을 쓸 수 없을 수 있습니다."
                          % ", ".join(stopped))
    return {
        "product": dict(product(root), binaries=observed["binaries"]),
        "system": system(), "graphics": gpu_devices(), "session": session_environment(environ),
        "requirements": requirements, "startRecovery": recovery,
        "diagnostics": diagnostics, "installation": installation, "logs": logs(environ),
    }, advice


def _fence(text):
    return text.replace("```", "` ` `")


def _json(value):
    return "```json\n" + _fence(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True)) + "\n```"


SECTIONS = (
    ("product", "1. 제품·버전"), ("system", "2. 운영체제·커널"), ("graphics", "3. 그래픽 장치(드라이버)"),
    ("session", "4. 세션 환경(값 대신 설정 여부)"), ("requirements", "5. 시작 요구 사항(--native --check)"),
    ("startRecovery", "6. 시작 복구 기록"), ("diagnostics", "7. 세션 진단"), ("installation", "8. 설치 복구 상태"),
)


def render(observed, advice, redactor, generated=None):
    """Markdown text with Korean headings and machine-readable JSON blocks, fully redacted."""
    generated = time.strftime("%Y-%m-%d %H:%M") if generated is None else generated
    body = ["## 요약: 사용 불가 이유와 복구 방법", ""]
    body += ["- " + redactor.text(line) for line in advice] or ["- 발견된 문제가 없습니다."]
    for key, title in SECTIONS:
        body += ["", "## " + title, "", _json(redactor.value(observed[key]))]
    body += ["", "## 9. 로그 끝부분(마지막 %d줄까지)" % LOG_LINES]
    for name, content in observed["logs"].items():
        body += ["", "### " + name, ""]
        if content is None:
            body.append("(없음)")
            continue
        body.append("수정: %s · 크기: %d바이트" % (content["modified"], content["bytes"]))
        body += ["```text"] + [_fence(redactor.text(line)) for line in content["lines"]] + ["```"]
    removed = redactor.summary()
    header = [
        "# Marshmallow 문제 보고서",
        "",
        "생성: %s · 이 보고서는 어디에도 업로드되지 않았습니다." % generated,
        "",
        "> 공유하기 전에 직접 끝까지 읽어 보세요.",
        "> 자동으로 가린 항목: " + (", ".join("%s %d건" % row for row in removed) if removed else "없음"),
        "> 가리는 대상: 홈 폴더·다른 사용자 경로, 사용자·호스트 이름, 창·앱 제목, Wi-Fi·네트워크 이름, "
        "MAC·IP 주소, 이메일, 토큰·비밀번호·쿠키 같은 비밀값",
        "> 수집하지 않은 항목: " + NOT_COLLECTED,
        "> 로그 문장 속에 그대로 섞인 이름은 놓칠 수 있습니다. 보이면 지운 뒤 공유하세요.",
        "",
    ]
    return "\n".join(header + body) + "\n"


def default_redactor(environ, observed):
    try:
        user = pwd.getpwuid(os.getuid()).pw_name
    except KeyError:
        user = ""
    # The OS ID ("fedora") is often also the default host name; keep it readable.
    keep = [word for value in observed["system"]["os"].values() if value for word in value.split()]
    return Redactor.from_environment(environ, user=user, hostname=socket.gethostname(), keep=keep)


def default_data_home(environ, root=ROOT):
    """The laptop installer's data root when it exists; otherwise touch_session's own default."""
    if root.parent.name == "marshmallow-standalone":
        return None
    home = environ.get("HOME", "")
    if os.path.isabs(home):
        laptop = Path(home) / ".local/share/marshmallow-laptop"
        if (laptop / "marshmallow-standalone").is_dir():
            return laptop
    return None


def write_new(path, text):
    """Create ``path`` with mode 0600; never replace or follow an existing entry."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            fd = None
            stream.write(text)
    finally:
        if fd is not None:
            os.close(fd)


def main(argv=None, environ=None):
    parser = argparse.ArgumentParser(description="공유용 Marshmallow 진단 보고서를 만듭니다(읽기 전용, 업로드하지 않음).",
                                     allow_abbrev=False)
    parser.add_argument("--output", type=Path, help="보고서를 새 파일(권한 0600)로 저장합니다. 기존 파일은 덮어쓰지 않습니다.")
    parser.add_argument("--data-home", type=Path, help="설치 복구 상태를 읽을 XDG 데이터 경로(기본: 자동)")
    args = parser.parse_args(argv)
    environ = os.environ if environ is None else environ
    if args.data_home is not None and not args.data_home.is_absolute():
        parser.error("--data-home에는 절대 경로를 사용하세요.")
    if args.output is not None and os.path.lexists(args.output):
        parser.error("이미 있는 파일은 덮어쓰지 않습니다. 다른 이름을 지정하세요: %s" % args.output)
    data_home = args.data_home if args.data_home is not None else default_data_home(environ)
    observed, advice = collect(environ, data_home)
    text = render(observed, advice, default_redactor(environ, observed))
    if args.output is None:
        sys.stdout.write(text)
        return 0
    try:
        write_new(args.output, text)
    except FileExistsError:
        parser.error("이미 있는 파일은 덮어쓰지 않습니다. 다른 이름을 지정하세요: %s" % args.output)
    except OSError as error:
        print("보고서를 저장하지 못했습니다: %s" % (error.strerror or error), file=sys.stderr)
        return 1
    print("보고서를 저장했습니다(권한 0600): %s" % args.output, file=sys.stderr)
    print("공유하기 전에 내용을 직접 확인하세요. 아무 곳에도 업로드하지 않았습니다.", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
