#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Read-only session prerequisites; never start the shell or activate a service."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys

sys.dont_write_bytecode = True
SHELL_DIR = Path(__file__).resolve().parent

# These are bundled prerequisites, not proof that a Qt plugin or a device works.
# The file list is read from start.sh, so --doctor and --check always require
# exactly the same files. Groups only label the report.
TOOL_FILES = frozenset("""
    ToolsPanel.qml ToolPage.qml ToolLabel.qml ToolField.qml ToolChoice.qml ToolResult.qml
    ToolMath.js UnitTool.qml RatioTool.qml ColorTool.qml CivilDate.js DateCalculator.qml TextTools.js TextCountTool.qml WorldClock.js WorldClockTool.qml
    SplitMath.js SplitTool.qml
    RandomPick.js RandomTool.qml
    DesktopNavigatorLogic.js DesktopNavigatorTool.qml DesktopPaletteLogic.js DesktopPaletteTool.qml GroupProfileLogic.js GroupProfileTool.qml
    WindowSearchLogic.js WindowSearchTool.qml WorkspaceOverviewLogic.js WorkspaceOverviewTool.qml
""".split())
CAPTURE_FILES = frozenset("CaptureState.qml CaptureSurface.qml CapturePanel.qml capture.py portal_capture.py".split())
REMOTE_FILES = frozenset("RemoteState.qml RemotePanel.qml remote.py".split())
INTEGRATION_FILES = frozenset("""
    NotificationAction.qml notification-center/NotificationCenter.qml
    notification-center/qmldir notification-center/open_history.py
    ClockWindowState.qml window-state/ActiveWindowState.qml
    window-state/ActiveWindowMonitor.qml window-state/qmldir
    window-state/KWinWindowFeed.qml window-state/WindowStateLogic.js
    window-state/windowstate.py window-state/windowstate.js
    PairingPanel.qml pairing/backend/pairctl.py pairing/backend/windowpair.js
    ../native-notifications/desktop_history.py
""".split())
FILE_GROUPS = (
    ("shell", "셸 핵심 파일", None),
    ("motion", "모션 파일", lambda name: name.startswith("Motion") or name in ("motion.js", "KineticDriver.qml")),
    ("tools", "빠른 도구 파일", lambda name: name in TOOL_FILES),
    ("capture", "화면 캡처 파일", lambda name: name in CAPTURE_FILES),
    ("remote", "원격 데스크톱 파일", lambda name: name in REMOTE_FILES),
    ("app-styles", "앱 테마 파일", lambda name: name.startswith(("../apps/styles/", "../apps/gtk3/", "../source/"))
     or name == "../apps/run_app.py"),
    ("app-lab", "앱 꾸미기 실험실 파일", lambda name: name.startswith(("AppLab", "../apps/"))),
    ("weather", "날씨 파일", lambda name: name.startswith(("weather/", "Weather"))),
    ("integration", "세션 연결 파일", lambda name: name in INTEGRATION_FILES),
    ("icons", "아이콘 파일", lambda name: name.startswith("icons/") and name.endswith(".svg")),
)
START_FILE_LIST = re.compile(r"^for file in (.+?); do$", re.MULTILINE | re.DOTALL)
PLASMA_FILE_LIST = re.compile(r"^for plasma_file in (.+?); do$", re.MULTILINE | re.DOTALL)


def required_files(shell_dir=SHELL_DIR, *, standalone=False):
    """Return start.sh's required bundle files, or None when it cannot be read."""
    try:
        text = (Path(shell_dir) / "start.sh").read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    match = START_FILE_LIST.search(text)
    plasma = PLASMA_FILE_LIST.search(text)
    if not match or not plasma:
        return None
    names = (match.group(1) + ("" if standalone else " " + plasma.group(1))).replace("\\\n", " ").split()
    if not names or any(name.startswith("/") or "\0" in name or "$" in name for name in names):
        return None
    return list(dict.fromkeys(names))


def grouped_files(names):
    groups = {key: [] for key, _, _ in FILE_GROUPS}
    for name in names:
        key = next((key for key, _, match in FILE_GROUPS[1:] if match(name)), "shell")
        groups[key].append(name)
    return groups


OPTIONAL_TOOLS = (
    ("audio", "음량", ("wpctl",), "WirePlumber와 기본 오디오 출력을 확인하세요."),
    ("brightness", "밝기", ("brightnessctl",), "brightnessctl과 조절 가능한 밝기 장치를 확인하세요."),
    ("wifi", "Wi-Fi", ("nmcli",), "NetworkManager의 nmcli가 필요합니다."),
    ("bluetooth", "블루투스", ("bluetoothctl",), "BlueZ의 bluetoothctl이 필요합니다."),
    ("dnd", "Plasma 방해 금지", ("kreadconfig6", "kwriteconfig6"), "KDE Frameworks 6 설정 도구가 필요합니다."),
    ("settings", "KDE 설정 열기", ("systemsettings",), "Plasma 시스템 설정과 해당 설정 모듈을 확인하세요."),
    # Replaced by session_tools() in a standalone session without KWin.
    ("capture", "화면 캡처", ("spectacle",), "KDE Spectacle을 설치한 뒤 셸을 다시 여세요."),
    ("remote", "원격 데스크톱", ("sdl-freerdp3",), "FreeRDP 3(sdl-freerdp3)을 설치한 뒤 셸을 다시 여세요."),
    ("open", "캡처 결과 열기", ("xdg-open",), "xdg-utils를 확인하세요. 파일 경로 복사는 계속 사용할 수 있습니다."),
    ("copy-image", "캡처 이미지 복사", ("wl-copy",), "wl-clipboard를 설치하세요. 파일 경로 복사는 계속 사용할 수 있습니다."),
    ("lock", "화면 잠금", ("loginctl",), "systemd의 loginctl이 필요합니다."),
    ("timer", "타이머 시스템 알림", ("notify-send",), "libnotify의 notify-send가 필요합니다."),
    ("clipboard", "클립보드 기록", ("wl-paste",), "Wayland의 wl-clipboard가 필요합니다."),
    ("power-profiles", "전원 프로필", ("powerprofilesctl",), "전원 프로필 서비스 및 CLI를 확인하세요."),
    ("image-palette", "사진 색 추천", ("kdialog",), "KDialog와 Python Pillow가 필요합니다."),
    ("desktop-shortcut", "바탕 화면 바로가기", ("xdg-user-dir",), "xdg-user-dirs와 바탕 화면 폴더를 확인하세요."),
    ("auto-paste", "Wayland 자동 붙여넣기", ("ydotool",), "이미 설정된 사용자 입력 서비스를 사용합니다. 기본은 복사만 합니다."),
    ("ime-panel", "Fcitx5 후보창", ("fcitx5",), "Fcitx5, Kimpanel, python3-dbus와 GLib이 필요합니다."),
)
SERVICES = (
    ("kwin", "KWin 세션", "org.kde.KWin", True),
    ("plasma", "Plasma 알림 연결", "org.kde.plasmashell", False),
    ("shortcuts", "KWin 단축 동작", "org.kde.kglobalaccel", False),
)
STANDALONE_CAPTURE = ("capture", "화면 캡처", ("grim", "slurp"), "grim과 slurp를 설치한 뒤 셸을 다시 여세요.")
LABELS = {"pass": "확인", "warn": "선택", "fail": "필수", "skip": "미확인"}


def session_kind(environ):
    """Return "plasma", or "kwin" or "wayland" for the two standalone sessions start.sh distinguishes."""
    if environ.get("MARSHMALLOW_STANDALONE") != "1":
        return "plasma"
    return "kwin" if environ.get("MARSHMALLOW_COMPOSITOR") == "kwin" else "wayland"


def session_tools(kind, locker="", capture_backend=""):
    """Report tools for the selected session, not unrelated installed desktops."""
    if kind == "plasma":
        return OPTIONAL_TOOLS
    replacements = {
        "image-palette": ("image-palette", "사진 선택 대체 도구", ("zenity",), "실행 중인 XDG FileChooser portal과 PyGObject를 먼저 사용합니다. Zenity는 대체 도구이며 색 추출에는 Python Pillow가 필요합니다."),
        "lock": ("lock", "화면 잠금", ("swaylock",), "swaylock과 compositor의 session-lock 지원을 확인하세요."),
    }
    if kind == "wayland":
        replacements["capture"] = STANDALONE_CAPTURE
    if capture_backend == "portal":
        # Portal support is an interface capability, not a CLI executable.
        replacements["capture"] = ("capture", "Screenshot Portal", (), "실행 중인 Screenshot Portal version 2 이상과 PyGObject가 필요합니다.")
    excluded = {"dnd", "settings"}
    if kind == "kwin" and locker != "swaylock":
        # Default KWin locking uses the existing ScreenSaver D-Bus service.
        excluded.add("lock")
    return tuple(replacements.get(tool[0], tool) for tool in OPTIONAL_TOOLS if tool[0] not in excluded)


def readable_file(path):
    try:
        return path.is_file() and os.access(path, os.R_OK)
    except OSError:
        return False


def wayland_socket(environ):
    display = environ.get("WAYLAND_DISPLAY", "")
    if not display:
        return False
    path = Path(display)
    if not path.is_absolute():
        runtime = environ.get("XDG_RUNTIME_DIR", "")
        if not runtime or not Path(runtime).is_absolute():
            return False
        path = Path(runtime) / path
    try:
        return stat.S_ISSOCK(path.stat().st_mode)
    except (OSError, ValueError):
        return False


def service_owner(busctl, service):
    """Ask only the bus daemon, with a bounded wait and activation disabled."""
    try:
        result = subprocess.run(
            [busctl, "--user", "--auto-start=no", "--allow-interactive-authorization=no",
             "--timeout=2", "--json=short", "call", "org.freedesktop.DBus",
             "/org/freedesktop/DBus", "org.freedesktop.DBus", "NameHasOwner", "s", service],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
            encoding="utf-8", errors="replace", timeout=3, check=False,
        )
        if result.returncode:
            return None
        reply = json.loads(result.stdout)
        if (isinstance(reply, dict) and reply.get("type") == "b"
                and isinstance(reply.get("data"), list) and len(reply["data"]) == 1
                and type(reply["data"][0]) is bool):
            return reply["data"][0]
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return None


def module_available(name):
    # Do not import pairing helpers or connect to KWin while probing Python.
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, OSError, ValueError):
        return False


def collect(shell_dir=SHELL_DIR, environ=None):
    environ = os.environ if environ is None else environ
    shell_dir = Path(shell_dir)
    checks = []

    def add(key, group, title, status, message, hint=""):
        checks.append(dict(id=key, group=group, title=title, status=status,
                           message=message, hint=hint if status != "pass" else ""))

    python_ready = sys.version_info >= (3, 9)
    add("python", "필수 실행 환경", "Python 3.9 이상", "pass" if python_ready else "fail",
        "필요한 Python 버전을 사용합니다." if python_ready else "현재 Python은 셸 helper에 필요한 버전보다 오래됐습니다.",
        "python3 명령이 Python 3.9 이상을 실행하는지 확인하세요.")
    kind = session_kind(environ)
    portal_capture = kind != "plasma" and environ.get("MARSHMALLOW_CAPTURE_BACKEND") == "portal"
    tools = session_tools(kind, environ.get("MARSHMALLOW_LOCKER", ""), environ.get("MARSHMALLOW_CAPTURE_BACKEND", ""))
    commands = {name: shutil.which(name, path=environ.get("PATH", os.environ.get("PATH", os.defpath))) for name in
                {"qs", "busctl", *(tool for _, _, names, _ in tools for tool in names)}}
    for name, hint in (("qs", "Quickshell을 설치하고 qs 명령이 PATH에 있는지 확인하세요."),
                       ("busctl", "systemd의 busctl 명령을 확인하세요.")):
        add("command-" + name, "필수 실행 환경", name,
            "pass" if commands[name] else "fail", "명령을 찾았습니다." if commands[name] else "명령을 찾지 못했습니다.", hint)

    has_wayland = wayland_socket(environ)
    add("wayland", "현재 세션", "Wayland 소켓", "pass" if has_wayland else "fail",
        "현재 세션의 Wayland 소켓이 있습니다." if has_wayland else "현재 세션의 Wayland 소켓을 확인하지 못했습니다.",
        ("Plasma Wayland에 로그인한 사용자의 터미널에서 실행하세요." if kind == "plasma"
         else "마시멜로 독립 세션 안의 터미널에서 실행하세요.") + " sudo로 실행하지 마세요.")
    # A standalone session does not run plasmashell, and only its KWin variant has
    # KWin on the bus. There the shell works without these, so none is required.
    services = SERVICES if kind == "plasma" else ()
    if kind == "kwin":
        services = (SERVICES[0],)
        if environ.get("MARSHMALLOW_LOCKER", "") in ("", "kwin"):
            services += (("screensaver", "화면 잠금 서비스", "org.freedesktop.ScreenSaver", False),)
    # These checks only observe service ownership and do not depend on each
    # other. Keep their existing timeouts, but avoid adding the waits together.
    service_names = [service for _, _, service, _ in services]
    if portal_capture and module_available("gi"):
        service_names.append("org.freedesktop.portal.Desktop")
    owners = {}
    if commands["busctl"] and service_names:
        if len(service_names) == 1:
            service = service_names[0]
            owners[service] = service_owner(commands["busctl"], service)
        else:
            with ThreadPoolExecutor(max_workers=3) as pool:
                pending = {service: pool.submit(service_owner, commands["busctl"], service)
                           for service in service_names}
                owners = {service: future.result() for service, future in pending.items()}
    for key, label, service, required in services:
        required = required and kind == "plasma"
        if not commands["busctl"]:
            add("service-" + key, "현재 세션", label, "skip", "busctl이 없어 확인하지 못했습니다.",
                "busctl을 준비한 뒤 다시 점검하세요.")
            continue
        owner = owners[service]
        add("service-" + key, "현재 세션", label,
            "pass" if owner is True else "fail" if required else "warn",
            "현재 사용자 버스에 연결돼 있습니다." if owner is True else
            "현재 사용자 버스에 연결돼 있지 않습니다." if owner is False else "현재 사용자 버스에서 확인하지 못했습니다.",
            ("Plasma Wayland 세션" if kind == "plasma" else "KWin 독립 세션")
            + "의 터미널에서 다시 확인하세요. 점검 도구는 서비스를 시작하지 않습니다.")

    names = required_files(shell_dir, standalone=kind != "plasma")
    if names is None:
        add("files-shell", "배포 파일", "셸 핵심 파일", "fail", "start.sh에서 필수 파일 목록을 읽지 못했습니다.",
            "새 배포본을 다시 받거나 설치 업데이트를 확인하세요. 개인 설정 파일은 별도입니다.")
    else:
        groups = grouped_files(names)
        for key, title, _ in FILE_GROUPS:
            paths = groups[key]
            if not paths:
                continue
            missing = [name for name in paths if not readable_file(shell_dir / name)]
            add("files-" + key, "배포 파일", title, "fail" if missing else "pass",
                "읽을 수 없음: " + ", ".join(missing) if missing else f"{len(paths)}개 파일을 읽을 수 있습니다.",
                "새 배포본을 다시 받거나 설치 업데이트를 확인하세요. 개인 설정 파일은 별도입니다.")
    fonts = ("rounded/NanumSquareRoundR.ttf", "rounded/NanumSquareRoundB.ttf", "SUIT-Variable.ttf")
    missing_fonts = [name for name in fonts if not readable_file(shell_dir.parent / "typography" / name)]
    add("fonts", "배포 파일", "번들 글꼴", "warn" if missing_fonts else "pass",
        "읽을 수 없는 번들 글꼴: " + ", ".join(missing_fonts) if missing_fonts else "번들 글꼴 3개를 읽을 수 있습니다.",
        "배포본의 typography 폴더를 확인하세요.")

    for key, title, names, hint in tools:
        if key == "capture" and portal_capture:
            available = owners.get("org.freedesktop.portal.Desktop") is True
            add("feature-capture", "선택 기능", title, "skip" if available else "warn",
                "Portal 소유자와 PyGObject 확인 · 인터페이스 버전은 capture-check로 확인하세요." if available
                else "Portal 소유자 또는 PyGObject를 확인하지 못했습니다.", hint)
            continue
        missing = [name for name in names if not commands[name]]
        add("feature-" + key, "선택 기능", title, "warn" if missing else "pass",
            "필요한 명령: " + ", ".join(missing) if missing else "명령 있음 · " + ", ".join(names), hint)
    if kind != "wayland":
        missing_modules = [name for name in ("dbus", "gi") if not module_available(name)]
        add("pairing-python", "선택 기능", "창 배치·알림 연결 Python 모듈" if kind == "plasma" else "KWin 창 배치 Python 모듈",
            "warn" if missing_modules else "pass",
            "필요한 모듈: " + ", ".join(missing_modules) if missing_modules else "dbus·gi 모듈을 찾았습니다.",
            "현재 python3에서 dbus-python과 PyGObject를 사용할 수 있어야 합니다.")
    counts = {status: sum(item["status"] == status for item in checks) for status in LABELS}
    return {"schema_version": 1, "ok": counts["fail"] == 0, "counts": counts, "checks": checks}


def render(report):
    lines = ["마시멜로 터치 · 환경 점검", ""]
    group = None
    for item in report["checks"]:
        if item["group"] != group:
            group = item["group"]
            lines.extend([group, ""])
        lines.append(f"[{LABELS[item['status']]}] {item['title']}: {item['message']}")
        if item["hint"]:
            lines.append("  → " + item["hint"])
    counts = report["counts"]
    lines.extend(["", f"필수 확인 {counts['fail']}개 · 선택 기능 확인 {counts['warn']}개 · 미확인 {counts['skip']}개",
                  "필수 전제 조건을 확인했습니다." if report["ok"] else "위 필수 항목을 해결한 뒤 다시 점검하세요.",
                  "명령·파일·연결 여부만 점검했습니다. 실제 QML 실행과 장치 동작은 별도 확인이 필요합니다.",
                  "개인 경로·환경변수 값·창 제목·네트워크 이름을 보고서에 담지 않습니다."])
    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description="셸을 실행하거나 설정을 바꾸지 않고 환경을 점검합니다.")
    parser.add_argument("--json", action="store_true", help="공유 가능한 점검 결과를 JSON으로 출력")
    args = parser.parse_args(argv)
    report = collect()
    print(json.dumps(report, ensure_ascii=False, indent=2) if args.json else render(report), end="\n" if args.json else "")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
