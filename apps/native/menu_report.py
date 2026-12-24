"""Read-only summary of built-in app menu entries and missing app dependencies.

laptop.py prints this after an install or update. It never installs packages
and never writes to the applications folder: touch_session.py owns those
entries through its receipt.
"""
import json
import os
from pathlib import Path
import stat
import subprocess
import sys

from .app_catalog import available_apps

COMMON = ("PySide6.QtQuick", "PySide6")


# Desktop launchers deliberately ignore PYTHONPATH and the user's site.
# Check the installer's own interpreter in that environment, never an Exec
# line from the applications directory. Import Qt to catch missing libraries.
_PROBE = """
from importlib.util import find_spec
import sys
for module in sys.argv[1:]:
    try:
        if module == 'PySide6.QtQuick':
            from PySide6 import QtCore, QtGui, QtQml, QtQuick, QtQuickControls2
        elif find_spec(module) is None:
            continue
    except (ImportError, OSError, ValueError):
        continue
    print(module)
"""


def _runtime_modules(root, modules):
    try:
        result = subprocess.run([sys.executable, "-E", "-s", "-B", "-c", _PROBE, *modules],
                                cwd=root, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, text=True, errors="replace",
                                check=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return set()
    return set(result.stdout.splitlines())


def has_menu_runtime(root):
    """Only common Qt is required to refresh existing menu entries."""
    return COMMON[0] in _runtime_modules(root, [COMMON[0]])


def missing_dependencies(root, find=None):
    """Map each missing (module, package) to the Korean names of the apps that need it."""
    packages = {COMMON: ["내장 앱 공통"]}
    for app in available_apps(root, menu=True):
        for dependency in app.optional:
            packages.setdefault(dependency, []).append(app.ko)
    if find is None:
        present = _runtime_modules(root, [module for module, _ in packages])
        return {key: names for key, names in packages.items() if key[0] not in present}
    missing = {}
    for (module, package), names in packages.items():
        try:
            if find(module) is not None:
                continue
        except (ImportError, OSError, ValueError):
            pass
        missing[(module, package)] = names
    return missing


def menu_disabled(receipt):
    """Whether the install receipt records that the app menu was turned off."""
    try:
        record = json.loads(Path(receipt).read_bytes())
    except (OSError, ValueError):
        return False
    return isinstance(record, dict) and record.get("menu_off") is True


def entry_state(path, expected):
    """registered: our exact bytes; kept: a user or other entry; absent: nothing there."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except FileNotFoundError:
        return "absent"
    except OSError:
        # A symlink (ELOOP) or an unreadable entry is never ours.
        return "kept" if os.path.lexists(path) else "absent"
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return "kept"
        with os.fdopen(fd, "rb", closefd=False) as stream:
            return "registered" if stream.read(len(expected) + 1) == expected else "kept"
    finally:
        os.close(fd)


def report(root, bundle, python, applications, *, menu_off, find=None):
    """Lines describing the menu result and the dependencies apps still lack."""
    from .native_package import menu_entries

    apps = {app.desktop_id: app for app in available_apps(root, menu=True)}
    lines = []
    if menu_off:
        lines.append("앱 메뉴 등록을 껐습니다. 다시 켜려면 새 배포 폴더에서 "
                     "python3 -B laptop.py update --apps를 실행하세요.")
    else:
        try:
            entries = menu_entries(root, Path(bundle), Path(python))
        except ValueError as error:
            entries = {}
            lines.append("[확인 필요] 앱 메뉴 항목을 확인할 수 없습니다. " + str(error))
        folder = Path(applications)
        registered, kept, absent = [], [], []
        for desktop_id, expected in entries.items():
            state = entry_state(folder / desktop_id, expected)
            {"registered": registered, "kept": kept, "absent": absent}[state].append(desktop_id)
        if registered:
            names = ", ".join(apps[key].ko for key in registered)
            lines.append(f"[앱 메뉴] {len(registered)}개 등록: {names}")
        for key in kept:
            lines.append(f"[앱 메뉴 보존] 마시멜로 {apps[key].ko}: 같은 이름의 기존 항목을 바꾸지 않았습니다. "
                         f"{folder / key}")
        for key in absent:
            lines.append(f"[앱 메뉴 없음] 마시멜로 {apps[key].ko}: 지운 항목은 다시 만들지 않습니다. "
                         f"{folder / key}")
    missing = missing_dependencies(root, find)
    if COMMON in missing:
        lines.append(f"[앱 실행 환경] {python} -E -s에서 PySide6를 불러올 수 없습니다. "
                     "PySide6를 사용할 수 있는 Python으로 새 배포 폴더에서 laptop.py update를 실행하세요.")
    for (_, package), names in missing.items():
        lines.append(f"[앱 의존성 누락] {package} · {', '.join(names)} 실행에 필요합니다. "
                     "패키지는 설치하지 않았습니다.")
    return lines
