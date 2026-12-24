#!/usr/bin/python3 -B
# SPDX-License-Identifier: MIT
"""Inspect, install, update, remove or recover the optional Marshmallow touch session."""

import argparse
import errno
from contextlib import ExitStack, contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import select
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import uuid

sys.dont_write_bytecode = True
from manage import (boot_id, exchange, fingerprint, flush_to_disk, identity, move_new, same_boot, same_identity,
                    sync_directory, valid_fingerprint, valid_identity, write_synced, xdg_home)

SOURCE = Path(__file__).resolve().parent
VERSION = "0.1.0"
PRODUCT = "marshmallow-touch"
STANDALONE_PRODUCT = "marshmallow-standalone"
FLAVOURS = ("Strawberry", "Cream", "Lavender", "Mint")
FONT_FILES = ("NanumSquareRoundR.ttf", "NanumSquareRoundB.ttf", "LICENSE-NanumSquareRound.txt")
PLASMA_WEATHER = "data/plasma/wallpapers/org.marshmallow.lockscreen/contents/ui/weather"
BUNDLE_FILES = (
    "companion-shell", "native-notifications", "source/dark-palettes.json", "source/palettes.json",
    "apps/__init__.py", "apps/run_app.py", "apps/styles", "apps/lab", "apps/gtk3/gtk.css.in",
    PLASMA_WEATHER, "typography/SUIT-Variable.ttf",
    "typography/OFL-SUIT.txt", *("typography/rounded/" + name for name in FONT_FILES),
    # Lock screen artwork (companion-shell/standalone/LockSurface.qml).
    *("art/%s-%s.svg" % (flavour, shape) for flavour in FLAVOURS for shape in ("Portrait", "Landscape")),
    "LICENSE", "THIRD_PARTY.md", "touch_session.py", "manage.py", "docs/TOUCH-SESSION.ko.md", "docs/UPDATES.ko.md", "docs/SESSION-COMFORT.ko.md",
)
STANDALONE_DOCS = ("docs/STANDALONE.ko.md", "docs/SESSION-PROFILES.ko.md", "docs/UPDATE-RECOVERY.ko.md")
RECEIPT = f".{VERSION}.touch-receipt.json"
JOURNAL = f".{VERSION}.touch-transaction.json"
# Written before the first staging folder exists and removed after the
# transaction ends. One left behind names staging folders from a run that was
# killed before its journal was published: they hold copies only.
INTENT = f".{VERSION}.touch-intent-"
KEPT_INTENT = f".{VERSION}.touch-kept-"
OPTIONS = {"autostart", "desktop-font", "gtk3", "task-manager"}
UNIT_LABELS = {"task-manager": "작업 관리자 런처", "bundle": "터치 셸", "autostart": "자동 시작", "desktop-font": "사용자 글꼴",
               **{"gtk3-" + flavour: "GTK 3 · " + flavour for flavour in FLAVOURS}}
UNIT_OPTIONS = {"task-manager": "--standalone --task-manager", "autostart": "--autostart", "desktop-font": "--desktop-font",
                **{"gtk3-" + flavour: "--gtk3" for flavour in FLAVOURS}}


def json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf-8")


def present(path):
    return os.path.lexists(path)


def desktop_entry(start):
    # Exec has two escaping layers, desktop-string unescaping and quoted argv parsing.
    value = str(start)
    if any(c in value for c in "\r\n\t"):
        raise ValueError("자동 시작 파일 경로에 탭이나 줄바꿈을 사용할 수 없습니다.")
    value = "".join("\\" + c if c in '\\"$`' else c for c in value).replace("%", "%%")
    quoted = '"' + value.replace("\\", "\\\\") + '"'
    return ("[Desktop Entry]\nType=Application\nName=Marshmallow Touch\nName[ko]=마시멜로 터치\n"
            f"Exec=/bin/sh {quoted} --run\nOnlyShowIn=KDE;\nTerminal=false\n"
            "Icon=org.marshmallow.launcher\n").encode("utf-8")


def build_artifact(path):
    """Caches and Cargo output (target/ beside Cargo.toml) never ship in the bundle.

    The standalone daemon is built to build/standalone-rust, so a local
    `cargo build` in companion-shell/standalone/rust only leaves gigabytes of
    intermediates that would slow every update down."""
    if path.name == "__pycache__" or path.suffix in {".pyc", ".pyo"}:
        return True
    return (path.name == "target" and not path.is_symlink() and path.is_dir()
            and (path.parent / "Cargo.toml").is_file())


def ignore_artifacts(directory, names):
    return {name for name in names if build_artifact(Path(directory) / name)}


def source_contents(path):
    if path.is_symlink() or not path.is_dir():
        return fingerprint(path)
    return {p.name: source_contents(p) for p in sorted(path.iterdir()) if not build_artifact(p)}


class Layout:
    def __init__(self, data, config, *, standalone=False):
        self.data, self.config = data, config
        self.standalone = standalone
        self.session_bin_dir = None
        self.applications = None
        self.menu_labels = {}
        # None follows the receipt. True/False come from --menu/--no-menu.
        self.menu_choice = None
        self.menu_recorded_off = False
        self.base = data / (STANDALONE_PRODUCT if standalone else PRODUCT)
        self.bundle = self.base / VERSION
        self.autostart = config / "autostart/org.marshmallow.touch.desktop"
        self.fonts = data / "fonts/MarshmallowRounded"
        self.receipt = self.base / RECEIPT
        self.journal = self.base / JOURNAL
        self.start = self.bundle / "companion-shell/start.sh"
        self.task_manager = data / "applications/org.marshmallow.processes.desktop"
        self.targets = {"bundle": self.bundle, "task-manager": self.task_manager, "receipt": self.receipt}
        if not standalone:
            # Preserve the legacy target order for existing receipts and removal.
            self.targets = {"bundle": self.bundle, "desktop-font": self.fonts,
                            "autostart": self.autostart, "receipt": self.receipt}
            for flavour in FLAVOURS:
                self.targets["gtk3-" + flavour] = data / f"themes/Marshmallow-{flavour}"

    def enable_menu(self):
        # laptop.py isolates the bundle and receipt with --data-home. The
        # drawer, however, reads the desktop user's XDG applications folder.
        from apps.native.app_catalog import APPS, ARTWORK_IDS, ARTWORK_SIZE

        self.applications = xdg_home("XDG_DATA_HOME", ".local/share").resolve() / "applications"
        self.menu_labels = {app.desktop_id: "마시멜로 " + app.ko for app in APPS}
        self.targets.update({key: self.applications / key for key in self.menu_labels})
        icons = self.applications.parent / "icons/hicolor" / f"{ARTWORK_SIZE}x{ARTWORK_SIZE}" / "apps"
        for app in APPS:
            if app.id in ARTWORK_IDS:
                name = app.icon_id + ".png"
                self.menu_labels[name] = "마시멜로 " + app.ko + " 아이콘"
                self.targets[name] = icons / name

    @property
    def menu_off(self):
        return self.menu_choice is False or (self.menu_choice is None and self.menu_recorded_off)

    def label(self, key):
        return self.menu_labels[key] if key in self.menu_labels else UNIT_LABELS[key]

    def mode_args(self):
        return ["--standalone"] if self.standalone else []

    def launch_args(self):
        if self.standalone:
            if self.session_bin_dir is not None or (self.bundle / "laptop.py").is_file():
                return ["python3", str(self.bundle / "laptop.py"), "nested"]
            # Works even with older standalone/start.sh that does not yet
            # discover the installed daemon by itself.
            return ["env", "MARSHMALLOW_DAEMON=" + str(self.start.parent / "bin/marshmallow-daemon"),
                    "/bin/sh", str(self.start.parent / "standalone/start.sh"), "--run"]
        return [str(self.start), "--run"]


def content_item(payload):
    if isinstance(payload, bytes):
        return hashlib.sha256(payload).hexdigest()
    if isinstance(payload, Path):
        return source_contents(payload)
    result = {}
    for relative, path in payload.items():
        dst = result
        pieces = Path(relative).parts
        for part in pieces[:-1]:
            dst = dst.setdefault(part, {})
        dst[pieces[-1]] = source_contents(path)
    return result


def content_paths(contents, prefix="."):
    """Flatten an inventory without treating every changed parent as a change."""
    yield prefix, None if isinstance(contents, dict) else contents
    if isinstance(contents, dict):
        for name, child in contents.items():
            yield from content_paths(child, name if prefix == "." else prefix + "/" + name)


def source_item(payload):
    """Only source-backed paths own modes; generated parents retain umask semantics."""
    contents = content_item(payload)
    modes = {}
    paths = {".": payload} if isinstance(payload, Path) else payload if isinstance(payload, dict) else {}
    for relative, source in paths.items():
        tree = source_contents(source)
        for child, _ in content_paths(tree):
            name = relative if child == "." else child if relative == "." else relative + "/" + child
            path = source if child == "." else source / child
            modes[name] = path.lstat().st_mode & 0o7777
    return {"contents": contents, "modes": modes}


def matches_source(item, source):
    return (item["contents"] == source["contents"]
            and all(item["modes"].get(path) == mode for path, mode in source["modes"].items()))


def changes_between(before, after):
    old, new = dict(content_paths(before["contents"])), dict(content_paths(after["contents"]))
    common = old.keys() & new.keys()
    return {
        "add": sorted(new.keys() - old.keys()),
        "modify": sorted(path for path in common if old[path] != new[path]),
        "remove": sorted(old.keys() - new.keys()),
        "permission": sorted(path for path in common if path in after["modes"]
                             and before["modes"].get(path) != after["modes"][path]),
    }


def format_changes(before, after, details, *, limit=None):
    labels = {"add": "추가", "modify": "수정", "remove": "제거", "permission": "권한"}
    changes = changes_between(before, after)
    lines = ["  변경 내역: " + " · ".join(f"{labels[kind]} {len(paths)}" for kind, paths in changes.items())]
    if details:
        entries = []
        for kind, paths in changes.items():
            for path in paths:
                suffix = (f" ({before['modes'][path]:04o} → {after['modes'][path]:04o})"
                          if kind == "permission" else "")
                entries.append(f"    {labels[kind]} {json.dumps(path, ensure_ascii=False)}{suffix}")
        lines.extend(entries if limit is None else entries[:limit])
        if limit is not None and len(entries) > limit:
            lines.append(f"    그 밖의 변경 {len(entries) - limit}개")
    return "\n".join(lines)


def print_changes(before, after, details):
    print(format_changes(before, after, details))


def signature(path):
    """Track the permission bits as well as file names and contents."""
    modes = {".": path.lstat().st_mode & 0o7777}
    contents = fingerprint(path)
    if isinstance(contents, dict):
        for child in path.rglob("*"):
            modes[child.relative_to(path).as_posix()] = child.lstat().st_mode & 0o7777
    return {"identity": identity(path), "contents": contents, "modes": modes}


def recorded(item):
    """The receipt outlives a restored or migrated home, where device and inode numbers change."""
    return {"contents": item["contents"], "modes": item["modes"]}


def valid_item(item, *, transaction=False):
    """Validate every recorded file and mode before recovery changes the disk."""
    if (not isinstance(item, dict) or set(item) - {"identity"} != {"contents", "modes"}
            or not valid_fingerprint(item["contents"]) or not isinstance(item["modes"], dict)
            or ((transaction or "identity" in item) and not valid_identity(item.get("identity")))):
        return False

    def paths(contents, prefix="."):
        yield prefix
        if isinstance(contents, dict):
            for name, child in contents.items():
                yield from paths(child, name if prefix == "." else prefix + "/" + name)

    return (set(item["modes"]) == set(paths(item["contents"]))
            and all(type(mode) is int and 0 <= mode <= 0o7777 for mode in item["modes"].values()))


def unit_drift(key, path, item):
    """None while an installed unit matches its receipt, else ("missing"|"modified", signature).

    System Settings rewrites or deletes the autostart entry, and its font and
    style pages delete user fonts and themes. Those optional units are reported
    and left to the user. The shell bundle is the installer's own: a change in
    it still stops every command, but a bundle that is gone can be reinstalled."""
    if not present(path):
        return "missing", None
    if key == "bundle":
        verify_installed(path, item)
        return None
    try:
        actual = recorded(signature(path))
    except (OSError, ValueError):  # A symlink or special file took its place.
        return "modified", None
    return None if actual == recorded(item) else ("modified", actual)


def receipt_drift(layout, units):
    result = {}
    for key, item in units.items():
        state = unit_drift(key, layout.targets[key], item)
        if state:
            result[key] = state
    return result


def format_drift(layout, units, drift, details):
    lines = []
    for key in layout.targets:
        if key not in drift:
            continue
        state, actual = drift[key]
        label, path = layout.label(key), layout.targets[key]
        if state == "missing":
            lines.append(f"설치 이후 지워진 항목: {label} {path}")
            if key == "bundle":
                lines.append("  install --apply 또는 update --apply로 다시 설치하거나 remove --apply로 남은 항목을 제거하세요.")
            elif key in layout.menu_labels:
                lines.append("  자동으로 복원하지 않습니다. 다시 등록하려면 배포 폴더에서 python3 laptop.py install을 실행하세요.")
            else:
                lines.append(f"  다시 설치하려면 install {UNIT_OPTIONS[key]} --apply를 실행하세요. "
                             "update --apply와 remove --apply는 이 항목을 설치 기록에서 뺍니다.")
            continue
        lines.append(f"설치 이후 바뀐 항목: {label} {path}")
        if actual is not None:
            try:
                lines.append(format_changes(units[key], actual, details, limit=8))
            except (AttributeError, KeyError, TypeError, ValueError):
                pass
        lines.append("  사용자 파일로 보고 덮어쓰거나 지우지 않습니다. "
                     "update --apply와 remove --apply는 이 항목을 남긴 채 설치 기록에서 뺍니다.")
    return "\n".join(lines)


def verify_installed(path, item):
    actual = recorded(signature(path))
    if actual != recorded(item):
        message = f"설치 이후 내용이나 권한이 변경됐습니다. {path}"
        try:
            message += "\n" + format_changes(item, actual, True, limit=8)
        except (AttributeError, KeyError, TypeError, ValueError):
            # A damaged receipt must still fail closed when its optional
            # diagnostic details cannot be formatted.
            message += "\n설치 기록의 파일 목록이나 권한 정보를 표시할 수 없습니다."
        raise ValueError(message + "\n개인 수정본과 설치 기록을 별도 보관한 뒤 원래 상태로 복원하고 다시 실행하세요.")


class ConfigurationMismatch(ValueError):
    pass


class DamagedJournal(ValueError):
    pass


def check_configuration(layout, record, path):
    config = record.get("config")
    if isinstance(config, str) and Path(config).is_absolute() and config != str(layout.config):
        raise ConfigurationMismatch(f"설치 당시 설정 경로와 다릅니다. {path}\n"
                                    "기존 --data-home을 유지하고 다음 설정 경로로 다시 실행하세요: "
                                    + shlex.join(["--config-home", config]))
    if "applications" in record:
        if not layout.standalone:
            raise ValueError(f"잘못된 앱 메뉴 설치 기록입니다. {path}")
        layout.enable_menu()
        if record["applications"] != str(layout.applications):
            raise ConfigurationMismatch(f"설치 당시 앱 메뉴 경로와 다릅니다. {path}\n"
                                        "설치할 때 사용한 XDG_DATA_HOME으로 다시 실행하세요.")


def require_distribution(layout):
    if any(SOURCE == layout.data / product / VERSION for product in (PRODUCT, STANDALONE_PRODUCT)):
        raise ValueError("설치된 번들을 업데이트 원본으로 사용할 수 없습니다. "
                         "새로 받은 배포 폴더에서 python3 touch_session.py update를 실행하세요.")


def built_daemon():
    """The locally built daemon, which also serves org.marshmallow.Shell, or None."""
    daemon = SOURCE / "build/standalone-rust/release/marshmallow-daemon"
    return daemon if daemon.is_file() and os.access(daemon, os.X_OK) else None


def standalone_daemon(session_bin_dir=None):
    shell = SOURCE / "companion-shell"
    # The installer copies symlinks as symlinks. Do not install a daemon
    # through a symlinked source directory or overlay into a symlinked bin.
    for directory in (shell, shell / "bin", shell / "standalone"):
        if present(directory) and (directory.is_symlink() or not directory.is_dir()):
            raise ValueError("독립 셸 배포 디렉터리를 확인하세요: " + str(directory))
    launcher = shell / "standalone/start.sh"
    if not launcher.is_file() or launcher.is_symlink():
        raise ValueError("독립 셸 실행기가 없습니다: " + str(launcher))
    if session_bin_dir is not None:
        # Install the two executables in the same transaction as their QML.
        # Reject collisions even if the bundled program is a dangling link.
        if session_bin_dir.is_symlink() or not session_bin_dir.is_dir():
            raise ValueError("세션 실행 파일 디렉터리를 확인하세요: " + str(session_bin_dir))
        for name in ("marshmallow-compositor", "marshmallow-daemon"):
            path = session_bin_dir / name
            if path.is_symlink() or not path.is_file() or not os.access(path, os.X_OK):
                raise ValueError("실행 가능한 일반 파일이 필요합니다: " + str(path))
            if present(shell / "bin" / name):
                raise ValueError("배포 원본의 실행 파일과 충돌합니다: " + name)
        return session_bin_dir / "marshmallow-daemon"
    bundled = shell / "bin/marshmallow-daemon"
    if present(bundled):
        # A shipped binary belongs to the copied companion-shell tree. Never
        # overlay another source onto it (especially an unexpected symlink).
        if bundled.is_symlink() or not bundled.is_file() or not os.access(bundled, os.X_OK):
            raise ValueError("독립 셸 번들의 Rust 데몬이 실행 가능한 일반 파일이 아닙니다: " + str(bundled))
        return bundled
    daemon = built_daemon()
    if daemon is None or daemon.is_symlink():
        raise ValueError("독립 셸에는 실행 가능한 Rust 데몬이 필요합니다. 먼저 빌드하세요.")
    return daemon


# Only modules reached exclusively through the Plasma branch. Preserve
# KWin pairing, shared WindowStateLogic.js and its license, native
# notifications (NotifyCenter.qml), and shared weather assets.
PLASMA_SHELL_ENTRIES = frozenset({"NotificationAction.qml", "ClockWindowState.qml", "notification-center"})
PLASMA_WINDOW_ENTRIES = frozenset({
    "ActiveWindowState.qml", "ActiveWindowMonitor.qml", "KWinWindowFeed.qml",
    "qmldir", "windowstate.py", "windowstate.js",
})


def standalone_shell_sources(shell):
    """Select sources before fingerprinting and staging, not after install."""
    result = {}
    for child in sorted(shell.iterdir()):
        if child.name in PLASMA_SHELL_ENTRIES or build_artifact(child):
            continue
        if child.name == "window-state":
            if child.is_symlink() or not child.is_dir():
                raise ValueError("독립 셸 window-state 경로는 일반 디렉터리여야 합니다.")
            for entry in sorted(child.iterdir()):
                if entry.name not in PLASMA_WINDOW_ENTRIES and not build_artifact(entry):
                    result["companion-shell/window-state/" + entry.name] = entry
        elif child.name == "bin":
            # Avoid overlapping source payloads when the build supplies
            # marshmallow-daemon separately. Preserve other bin entries.
            for entry in sorted(child.iterdir()):
                if not build_artifact(entry):
                    result["companion-shell/bin/" + entry.name] = entry
        else:
            result["companion-shell/" + child.name] = child
    return result


def sources(layout, requested):
    if layout.standalone and requested - {"task-manager"}:
        raise ValueError("독립 셸 설치는 공유 데스크톱 옵션을 지원하지 않습니다.")
    if not layout.standalone and "task-manager" in requested:
        raise ValueError("작업 관리자 런처는 독립 셸 설치 옵션입니다.")
    names = BUNDLE_FILES
    if layout.standalone:
        # The companion weather sources are already in companion-shell.
        # A standalone distribution need not contain the Plasma mirror at all.
        names = tuple(name for name in names if name != PLASMA_WEATHER) + STANDALONE_DOCS + ("touch_rollback.py",)
    result = {"bundle": {name: SOURCE / name for name in names}}
    daemon = standalone_daemon(layout.session_bin_dir) if layout.standalone else built_daemon()
    if layout.standalone:
        del result["bundle"]["companion-shell"]
        del result["bundle"]["native-notifications"]
        result["bundle"].update(standalone_shell_sources(SOURCE / "companion-shell"))
        if layout.session_bin_dir is not None:
            result["bundle"]["companion-shell/bin/marshmallow-compositor"] = layout.session_bin_dir / "marshmallow-compositor"
            for name in ("laptop.py", "source/benchmark_compositors.py", "tests/shell_smoke.py", "tests/motion_report.py"):
                result["bundle"][name] = SOURCE / name
        from apps.native.native_package import native_sources, managed_entry
        result["bundle"].update(native_sources(SOURCE))
        if "task-manager" in requested:
            result["task-manager"] = managed_entry(layout.bundle)
        if layout.session_bin_dir is not None:
            from apps.native.native_package import menu_entries, menu_icons
            layout.enable_menu()
            # With the menu turned off the receipt still pins the XDG root,
            # and an update retires only the entries this tool still owns.
            if not layout.menu_off:
                result.update(menu_icons(SOURCE))
                entries = menu_entries(SOURCE, layout.bundle, Path(sys.executable))
                if "task-manager" in requested and layout.task_manager.parent == layout.applications:
                    entries.pop(layout.task_manager.name, None)
                result.update(entries)
    if daemon and daemon != SOURCE / "companion-shell/bin/marshmallow-daemon":
        result["bundle"]["companion-shell/bin/marshmallow-daemon"] = daemon
    if "desktop-font" in requested:
        result["desktop-font"] = {name: SOURCE / "typography/rounded" / name for name in FONT_FILES}
    if "gtk3" in requested:
        for flavour in FLAVOURS:
            result["gtk3-" + flavour] = SOURCE / "apps/gtk3/themes" / ("Marshmallow-" + flavour)
    if "autostart" in requested:
        result["autostart"] = desktop_entry(layout.start)
    return result


def copy_payload(payload, dest):
    if isinstance(payload, bytes):
        write_synced(dest, payload)
    elif isinstance(payload, dict):
        dest.mkdir()
        for relative, source in payload.items():
            child = dest / relative
            child.parent.mkdir(parents=True, exist_ok=True)
            copy_payload(source, child)
    elif payload.is_dir():
        shutil.copytree(payload, dest, symlinks=True, ignore=ignore_artifacts)
    else:
        shutil.copy2(payload, dest, follow_symlinks=False)


def check_parent(path):
    for directory in reversed(path.parents):
        if present(directory) and (directory.is_symlink() or not directory.is_dir()):
            raise ValueError(f"대상 경로의 디렉터리를 확인하세요. {directory}")


def load_receipt(layout):
    if not present(layout.receipt):
        return {}, None
    if layout.receipt.is_symlink() or not layout.receipt.is_file():
        raise ValueError(f"설치 기록이 일반 파일이 아닙니다. {layout.receipt}")
    raw = layout.receipt.read_bytes()
    record = json.loads(raw)
    if isinstance(record, dict) and record.get("format") == "marshmallow-touch-1":
        check_configuration(layout, record, layout.receipt)
    if (not isinstance(record, dict) or record.get("format") != "marshmallow-touch-1"
            or record.get("version") != VERSION or record.get("config") != str(layout.config)
            or not isinstance(record.get("units"), dict)):
        raise ValueError(f"설치 기록이 이 경로와 일치하지 않습니다. {layout.receipt}")
    units = record["units"]
    if ("bundle" not in units or set(units) - (layout.targets.keys() - {"receipt"})
            or not isinstance(record.get("menu", []), list)
            or any(not isinstance(key, str) for key in record.get("menu", []))
            or (units.keys() & layout.menu_labels.keys() and "applications" not in record)
            or type(record.get("menu_off", False)) is not bool
            or (record.get("menu_off") and "applications" not in record)
            # Receipts written before this change also carry an "identity" entry, which is ignored.
            or any(not valid_item(item) for item in units.values())):
        raise ValueError(f"예상하지 않은 설치 기록입니다. {layout.receipt}")
    layout.menu_recorded_off = record.get("menu_off", False)
    for key, item in units.items():
        check_parent(layout.targets[key])
    # Only the bundle must be intact; receipt_drift() verifies it.
    receipt_drift(layout, {"bundle": units["bundle"]})
    return units, raw


def plan(layout, action, flags):
    if action == "update":
        require_distribution(layout)
    units, old_receipt = load_receipt(layout)
    drift = receipt_drift(layout, units)
    if action == "remove":
        # Units that are gone or now belong to the user stay as they are.
        return {}, [key for key in reversed(layout.targets) if key in units and key not in drift], units, old_receipt
    if action in ("update", "status"):
        if not units:
            if action == "update":
                raise ValueError("이 버전의 설치 기록이 없습니다. 먼저 install로 설치하세요.")
            return {}, [], units, old_receipt
        if action == "status" and SOURCE == layout.bundle:
            # The installed bundle intentionally omits optional GTK source trees.
            # Its receipt can still validate every installed unit on its own.
            return {}, [], units, old_receipt
        # The receipt is authoritative: update exactly the installed units, even
        # when an older receipt has only part of the optional GTK theme set.
        installed_options = {key for key in ("autostart", "desktop-font", "task-manager") if key in units}
        if any(key.startswith("gtk3-") for key in units):
            installed_options.add("gtk3")
        changed = {}
        previous_menu = set(json.loads(old_receipt).get("menu", []))
        payloads = sources(layout, installed_options)
        refresh_menu = None
        for key, payload in payloads.items():
            if key not in units:
                # Upgrade pre-menu installations and add newly shipped apps.
                # A previous conflict or deletion is a user choice, even after
                # an update has dropped that entry from the owned units.
                if key in layout.menu_labels and key not in previous_menu:
                    path = layout.targets[key]
                    check_parent(path)
                    if present(path):
                        print("기존 앱 등록 유지", path)
                    else:
                        changed[key] = (payload, source_item(payload))
                continue
            if key in drift and key != "bundle":
                continue
            item = source_item(payload)
            if key in drift or not matches_source(units[key], item):
                if action == "update" and key in layout.menu_labels and key.endswith(".desktop"):
                    # Keep receipt-owned launchers if this update would switch
                    # them all to a Python that cannot start even the basic apps.
                    if refresh_menu is None:
                        from apps.native.menu_report import has_menu_runtime
                        refresh_menu = has_menu_runtime(SOURCE)
                        if not refresh_menu:
                            print("현재 Python에서 PySide6를 확인하지 못해 기존 앱 메뉴 항목을 유지합니다.")
                    if not refresh_menu:
                        continue
                changed[key] = (payload, item)
        # A deleted bundle is reinstalled; there is nothing to move aside.
        removed = [key for key in changed if key in units and key not in drift]
        if layout.session_bin_dir is not None:
            removed.extend(key for key in units if key in layout.menu_labels and key not in payloads and key not in drift)
        return changed, removed, units, old_receipt
    if units and layout.menu_off != layout.menu_recorded_off:
        raise ValueError("이미 설치되어 있습니다. 앱 메뉴 등록 설정은 update에서 바꾸세요.")
    added = {}
    for key, payload in sources(layout, flags).items():
        path = layout.targets[key]
        check_parent(path)
        item = source_item(payload)
        if key in units and key not in drift:
            if not matches_source(units[key], item):
                raise ValueError(f"배포 원본이 설치된 베타와 다릅니다. 새 배포 폴더에서 update로 갱신하세요. {path}")
            continue
        if present(path):
            if key in layout.menu_labels:
                print("기존 앱 등록 유지", path)
                continue
            if key in drift:
                raise ValueError(f"설치 이후 바뀐 파일을 보존합니다. {path}\n"
                                 "다시 설치하려면 이 파일을 다른 곳에 보관한 뒤 실행하세요.")
            raise ValueError(f"같은 이름의 사용자 파일을 보존합니다. {path}")
        # Not installed, or installed and then deleted by the user: (re)install it.
        added[key] = (payload, item)
    return added, [], units, old_receipt


def forgotten(action, units, drift):
    """Units an update or install drops from the receipt: gone or taken over by the user."""
    if action != "update":
        return set()
    return {key for key in drift if key in units and key != "bundle"}


def store_for(layout, target, token):
    # Stage each unit beside its destination, including on separately mounted XDG trees.
    return layout.targets[target].parent / (".marshmallow-touch-" + token)


def flush_stores(layout, stores):
    """Make staged copies and renames durable before advancing the journal.

    A global sync can stall behind unrelated removable or network mounts.
    Each store is a sibling of its destination, so sync their filesystems
    once each. A failed write must leave the journal recoverable.
    """
    import ctypes
    syncfs = getattr(ctypes.CDLL(None, use_errno=True), "syncfs", None)
    if syncfs is None:
        return flush_to_disk()
    syncfs.argtypes = (ctypes.c_int,)
    syncfs.restype = ctypes.c_int
    devices = set()
    for path in sorted({store.parent for store in stores} | {layout.base}):
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            device = os.fstat(fd).st_dev
            if device in devices:
                continue
            if syncfs(fd) != 0:
                code = ctypes.get_errno()
                if code == errno.ENOSYS:
                    return flush_to_disk()
                raise OSError(code, os.strerror(code), str(path))
            devices.add(device)
        finally:
            os.close(fd)


def verify_item(path, item, strict=True):
    actual = signature(path)
    if recorded(actual) != recorded(item) or not same_identity(actual["identity"], item["identity"], strict):
        raise ValueError(f"내용, 권한 또는 파일 식별 정보가 변경됐습니다. {path}")


def stage_item(source, dest, item, strict=True):
    verify_item(source, item, strict)
    move_new(source, dest)
    try:
        verify_item(dest, item, strict)
    except BaseException:
        move_new(dest, source)
        raise


def remaining(path, item, subpath="."):
    """A committed cleanup can resume after some children have already been removed."""
    info = path.lstat()
    if info.st_mode & 0o7777 != item["modes"].get(subpath):
        raise ValueError(f"임시 파일의 권한이 변경됐습니다. {path}")
    expected = item["contents"]
    if isinstance(expected, dict):
        if path.is_symlink() or not path.is_dir():
            raise ValueError(f"복구 디렉터리 종류가 변경됐습니다. {path}")
        for child in path.iterdir():
            if child.name not in expected:
                raise ValueError(f"추가된 사용자 파일을 보존합니다. {child}")
            child_rel = child.name if subpath == "." else subpath + "/" + child.name
            yield from remaining(child, {"contents": expected[child.name], "modes": item["modes"]}, child_rel)
    elif fingerprint(path) != expected:
        raise ValueError(f"변경된 임시 파일을 보존합니다. {path}")
    yield path, identity(path)


def leftover_stores(layout):
    parents = {path.parent for path in layout.targets.values()}
    return sorted(store for parent in parents if parent.is_dir() and not parent.is_symlink()
                  for store in parent.glob(".marshmallow-touch-*"))


def damaged_journal(layout):
    mark = layout.journal
    lines = [f"복구 기록이 비어 있거나 손상됐습니다. 기록을 쓰는 도중 전원이 꺼졌을 수 있습니다. {mark}",
             "어느 단계에서 멈췄는지 알 수 없어 파일을 옮기지 않았습니다."]
    stores = leftover_stores(layout)
    if stores:
        lines.append("임시 폴더(이전 설치본이나 새 파일이 들어 있을 수 있습니다):")
        lines.extend("  " + str(store) for store in stores)
    lines.append("손상된 기록을 옆에 보관하고 현재 설치 상태를 다시 점검하려면 새로 받은 배포 폴더에서 실행하세요:")
    lines.append("  " + shlex.join(["python3", "touch_session.py", "recover", "--apply", "--discard-damaged-journal",
                                    *layout.mode_args(), "--data-home", str(layout.data), "--config-home", str(layout.config)]))
    return DamagedJournal("\n".join(lines))


def recover(layout, *, apply=True):
    mark = layout.journal
    if not present(mark):
        return
    if mark.is_symlink() or not mark.is_file():
        raise ValueError(f"확인할 수 없는 복구 기록입니다. {mark}")
    try:
        record = json.loads(mark.read_bytes())
    except ValueError:  # Includes an empty file and undecodable bytes.
        raise damaged_journal(layout) from None
    if isinstance(record, dict) and record.get("format") == "marshmallow-touch-transaction-1":
        check_configuration(layout, record, mark)
    strict = isinstance(record, dict) and same_boot(record)
    if (not isinstance(record, dict) or record.get("format") != "marshmallow-touch-transaction-1"
            or record.get("config") != str(layout.config) or not valid_identity(record.get("base"))
            or not same_identity(identity(layout.base), record["base"], strict)
            or not isinstance(record.get("boot", ""), str)
            or not isinstance(record.get("token"), str)
            or not re.fullmatch(r"[0-9a-f]{32}", record["token"])
            or not isinstance(record.get("steps"), list) or not isinstance(record.get("stores"), dict)
            or not isinstance(record.get("committed"), bool)):
        raise ValueError(f"복구 기록이 이 설치와 일치하지 않습니다. {mark}")
    token, steps = record["token"], record["steps"]
    operations = set()
    for step in steps:
        if (not isinstance(step, dict) or not isinstance(step.get("key"), str)
                or step["key"] not in layout.targets
                or step.get("direction") not in ("add", "remove")
                or not valid_item(step.get("item"), transaction=True)):
            raise ValueError(f"알 수 없는 변경이 기록되어 있습니다. {mark}")
        operation = (step["key"], step["direction"])
        if operation in operations:
            raise ValueError(f"중복된 변경이 기록되어 있습니다. {mark}")
        operations.add(operation)
    stores = {store_for(layout, s["key"], token) for s in steps}
    if (set(record["stores"]) != {str(p) for p in stores}
            or not all(valid_identity(value) for value in record["stores"].values())):
        raise ValueError(f"임시 경로를 검증할 수 없습니다. {mark}")
    for store in stores:
        check_parent(store)
        if present(store) and (store.is_symlink() or not store.is_dir()
                               or not same_identity(identity(store), record["stores"][str(store)], strict)):
            raise ValueError(f"다른 임시 디렉터리가 생겼습니다. 보존합니다. {store}")
    for store in stores:
        allowed = {str(i) for i, s in enumerate(steps) if store_for(layout, s["key"], token) == store}
        if present(store) and any(p.name not in allowed for p in store.iterdir()):
            raise ValueError(f"임시 디렉터리 안에 별도 파일이 있습니다. {store}")
    if not apply:
        return record
    for i in reversed(range(len(steps))):
        step = steps[i]
        key, item = step["key"], step["item"]
        target = layout.targets[key]
        saved = store_for(layout, key, token) / str(i)
        check_parent(target)
        if not record["committed"]:
            if step["direction"] == "add" and not present(saved):
                stage_item(target, saved, item, strict)
            elif step["direction"] == "remove" and present(saved):
                stage_item(saved, target, item, strict)
    if not record["committed"]:
        # Recovery has finished; cleanup below is independently retryable.
        flush_stores(layout, stores)
        record["committed"] = True
        publish_update(mark, record)
    for i, step in enumerate(steps):
        saved = store_for(layout, step["key"], token) / str(i)
        if not present(saved):
            continue
        item = step["item"]
        if not same_identity(identity(saved), item["identity"], strict):
            raise ValueError(f"다른 파일이 임시 경로에 있습니다. 보존합니다. {saved}")
        for entry, original in list(remaining(saved, item)):
            if identity(entry) != original:
                raise ValueError(f"삭제 전에 파일이 바뀌었습니다. {entry}")
            if entry.is_dir():
                entry.rmdir()
            else:
                entry.unlink()
    for store in stores:
        if present(store):
            store.rmdir()
    mark.unlink()
    (layout.base / (INTENT + token)).unlink(missing_ok=True)


def publish_update(path, record):
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".touch-marker-", delete=False) as handle:
        new = Path(handle.name)
        handle.write(json_bytes(record))
        handle.flush()
        os.fsync(handle.fileno())
    try:
        os.replace(new, path)
        sync_directory(path.parent)
    finally:
        new.unlink(missing_ok=True)


def unpublished_store(store):
    if store.is_symlink() or not store.is_dir():
        return False
    info = store.lstat()
    return (info.st_uid == os.getuid() and info.st_mode & 0o7777 == 0o700
            and all(re.fullmatch(r"\d+|new-journal", entry.name) for entry in store.iterdir()))


def clean_orphans(layout):
    """Remove staging folders of a run killed before its journal was published.

    Returns the paths kept because they no longer look like this tool's copies."""
    if present(layout.journal) or not layout.base.is_dir() or layout.base.is_symlink():
        return []
    kept = []
    for intent in sorted(layout.base.iterdir()):
        if not re.fullmatch(re.escape(INTENT) + r"[0-9a-f]{32}", intent.name):
            continue
        if intent.is_symlink() or not intent.is_file():
            kept.append(intent)
            continue
        token = intent.name[len(INTENT):]
        clean = True
        for store in sorted({store_for(layout, key, token) for key in layout.targets}):
            check_parent(store)
            if not present(store):
                continue
            if unpublished_store(store):
                shutil.rmtree(store)
            else:
                clean = False
                kept.append(store)
        if clean:
            intent.unlink()
    return kept


def discard_damaged_journal(layout):
    """Set an unreadable journal aside. Staging folders are kept for the user to inspect."""
    aside = layout.journal.with_name(layout.journal.name + time.strftime(".damaged-%Y%m%d-%H%M%S"))
    move_new(layout.journal, aside)
    # Staging folders of that run may hold the previous installation: never clean them automatically.
    for intent in sorted(layout.base.glob(INTENT + "*")):
        move_new(intent, intent.with_name(KEPT_INTENT + intent.name[len(INTENT):]))
    sync_directory(layout.base)
    return aside, leftover_stores(layout)


def transact(layout, added, removed, current, old_receipt, forget=(), meta=None, refresh_receipt=False):
    token = uuid.uuid4().hex
    stores, steps = {}, []
    units = {key: item for key, item in current.items() if key not in forget}
    if old_receipt is not None:
        previous = signature(layout.receipt)
        if previous["contents"] != content_item(old_receipt):
            raise ValueError(f"실행 중 설치 기록이 변경됐습니다. {layout.receipt}")
    specs = [(k, "remove") for k in removed] + [(k, "add") for k in added]
    if old_receipt is not None:
        specs.append(("receipt", "remove"))
    if added or forget or refresh_receipt:
        specs.append(("receipt", "add"))
    published = False
    layout.base.mkdir(parents=True, exist_ok=True)
    intent = layout.base / (INTENT + token)
    write_synced(intent, b"")
    sync_directory(layout.base)
    try:
        for i, (key, direction) in enumerate(specs):
            destination = layout.targets[key]
            check_parent(destination)
            destination.parent.mkdir(parents=True, exist_ok=True)
            store = store_for(layout, key, token)
            if store not in stores:
                store.mkdir(mode=0o700)
                stores[store] = identity(store)
            saved = store / str(i)
            if direction == "remove":
                if key == "receipt":
                    item = previous
                    verify_item(destination, item)
                else:
                    # The journal pins this run's inode. The receipt only vouches for contents.
                    verify_installed(destination, units.pop(key))
                    item = signature(destination)
            else:
                if key == "receipt":
                    record = {"format": "marshmallow-touch-1", "version": VERSION,
                              "config": str(layout.config), "units": units}
                    if layout.applications is not None:
                        record["applications"] = str(layout.applications)
                        # Entries offered to the user. A later update keeps an
                        # offered entry absent once the user has removed it.
                        record["menu"] = [] if layout.menu_off else sorted(layout.menu_labels)
                        if layout.menu_off:
                            record["menu_off"] = True
                    if meta is not None:
                        record["kwin_meta"] = meta
                    payload = json_bytes(record)
                    expected = source_item(payload)
                else:
                    payload, expected = added[key]
                copy_payload(payload, saved)
                item = signature(saved)
                if not matches_source(item, expected):
                    raise ValueError(f"복사 중 원본이 바뀌었습니다. {destination}")
                if key != "receipt":
                    units[key] = recorded(item)
            steps.append({"key": key, "direction": direction, "item": item})
        record = {"format": "marshmallow-touch-transaction-1", "token": token,
                  "base": identity(layout.base), "config": str(layout.config), "steps": steps,
                  "stores": {str(p): original for p, original in stores.items()}, "committed": False}
        if layout.applications is not None:
            record["applications"] = str(layout.applications)
        boot = boot_id()
        if boot:
            record["boot"] = boot
        draft = store_for(layout, "receipt", token) / "new-journal"
        write_synced(draft, json_bytes(record))
        # Every staged copy must be on disk before the journal can point at it.
        flush_stores(layout, stores)
        move_new(draft, layout.journal)
        sync_directory(layout.journal.parent)
        published = True
        for i, step in enumerate(steps):
            key = step["key"]
            target, saved = layout.targets[key], store_for(layout, key, token) / str(i)
            check_parent(target)
            source, dest = (saved, target) if step["direction"] == "add" else (target, saved)
            stage_item(source, dest, step["item"])
        flush_stores(layout, stores)
        record["committed"] = True
        publish_update(layout.journal, record)
    finally:
        if published:
            recover(layout)
        else:
            for store, original in stores.items():
                if identity(store) == original:
                    shutil.rmtree(store)
            intent.unlink(missing_ok=True)


@contextmanager
def locks(layout, apply, *, create_native_base=False):
    with ExitStack() as stack:
        # These existing XDG roots coordinate separate invocations, even when data/config coincide.
        roots = {layout.data, layout.config}
        for root in sorted(roots):
            if root.is_dir():
                fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
                stack.callback(os.close, fd)
                fcntl.flock(fd, fcntl.LOCK_EX if apply else fcntl.LOCK_SH)
        if layout.standalone and apply:
            from apps.native.native_package import bundle_lock
            check_parent(layout.receipt)
            if create_native_base:
                layout.base.mkdir(parents=True, exist_ok=True)
            if present(layout.base):
                try:
                    stack.enter_context(bundle_lock(layout.base, exclusive=True))
                except BlockingIOError:
                    raise ValueError("설치된 네이티브 앱이 실행 중입니다. 앱을 닫은 뒤 다시 실행하세요.") from None
        yield


def recovery_hint(layout):
    command = shlex.join(["python3", "touch_session.py", "recover", "--apply",
                          *layout.mode_args(), "--data-home", str(layout.data), "--config-home", str(layout.config)])
    return ("설치된 도구가 이동됐을 수 있습니다. 새로 받은 배포 폴더에서 중단 작업만 복구하세요:\n  "
            + command)


@contextmanager
def recovery_guidance(layout):
    try:
        yield
    except (ConfigurationMismatch, DamagedJournal):
        # These errors already name their own next step. Do not append a retry
        # command containing the caller's mismatched config root, or a plain
        # recover command that would stop on the same damaged journal.
        raise
    except (OSError, ValueError) as error:
        if present(layout.journal):
            raise ValueError(str(error) + "\n" + recovery_hint(layout)) from None
        raise


PROC = Path("/proc")


def is_shell_process(entry, shell, *, include_directory=False):
    try:
        if entry.stat().st_uid != os.getuid():
            return False
        executable = Path(os.readlink(entry / "exe").removesuffix(" (deleted)")).name
        words = [os.fsdecode(word) for word in (entry / "cmdline").read_bytes().split(b"\0") if word]
    except OSError:
        return False
    if executable not in ("qs", "quickshell", ".quickshell-wrapped") or not words:
        return False
    # Recognize launch arguments only. The list, log, kill and IPC commands
    # can name a configuration without running its shell.
    config = None
    arguments = iter(words[1:])
    for word in arguments:
        if word in ("--path", "-p"):
            config = next(arguments, None)
        elif word.startswith("--path="):
            config = word.partition("=")[2]
        elif word in ("list", "log", "kill", "ipc", "msg", "--", "--help", "-h", "--version", "-V"):
            return False
    return config == str(shell) or (include_directory and config == str(shell.parent))


def shell_pids(shell, *, include_directory=False):
    found = []
    try:
        entries = list(PROC.iterdir())
    except OSError:
        return found
    for entry in entries:
        if entry.name.isdigit() and is_shell_process(entry, shell, include_directory=include_directory):
            found.append(int(entry.name))
    return sorted(found)


def running_shells(layout):
    return shell_pids(layout.start.with_name("shell.qml"), include_directory=True)


def stop_shells(shell, *, include_directory=False):
    pids = shell_pids(shell, include_directory=include_directory)
    unsupported = "이 환경에서는 안전한 셸 자동 종료를 지원하지 않습니다. 셸을 직접 종료한 뒤 다시 실행하세요."
    if pids and not (callable(getattr(os, "pidfd_open", None)) and
                     callable(getattr(signal, "pidfd_send_signal", None))):
        raise ValueError(unsupported)
    poll = select.poll()
    waiting = set()
    with ExitStack() as handles:
        for pid in pids:
            try:
                # A pidfd pins the process identity across the argv recheck,
                # the signal, and the wait, even if Linux reuses its PID.
                fd = os.pidfd_open(pid)
                handles.callback(os.close, fd)
                if not is_shell_process(PROC / str(pid), shell, include_directory=include_directory):
                    continue
                signal.pidfd_send_signal(fd, signal.SIGTERM)
            except ProcessLookupError:
                continue
            except OSError as error:
                if error.errno in (errno.ENOSYS, errno.EOPNOTSUPP):
                    raise ValueError(unsupported) from error
                raise
            poll.register(fd, select.POLLIN)
            waiting.add(fd)
        deadline = time.monotonic() + 5
        while waiting:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ValueError("실행 중인 터치 셸이 종료되지 않았습니다. 셸을 종료한 뒤 다시 실행하세요.")
            for fd, _ in poll.poll(max(1, int(remaining * 1000))):
                poll.unregister(fd)
                waiting.remove(fd)
    if shell_pids(shell, include_directory=include_directory):
        raise ValueError("터치 셸이 다시 시작되었습니다. 셸을 종료한 뒤 다시 실행하세요.")
    return bool(pids)


def relaunch_shell(layout):
    command = ["/bin/sh", str(layout.start), "--run"]
    try:
        process = subprocess.Popen(command, start_new_session=True, stdin=subprocess.DEVNULL,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        code = process.wait(timeout=1)
    except subprocess.TimeoutExpired:
        return
    except OSError as error:
        detail = str(error)
    else:
        if code == 0 and running_shells(layout):
            return
        detail = f"종료 코드 {code}"
    raise ValueError(f"업데이트는 완료했지만 터치 셸을 다시 시작하지 못했습니다 ({detail}).\n"
                     "셸 실행 명령 " + shlex.join(command))


def check_shell_stopped(layout, keys):
    # Quickshell live-reloads its files: replacing the bundle under a running
    # shell can reload a half-moved tree or mix old QML with new helpers.
    if "bundle" not in keys:
        return
    pids = running_shells(layout)
    if pids:
        raise ValueError("설치된 터치 셸이 실행 중입니다 (PID " + ", ".join(map(str, pids)) + "). "
                         "셸을 종료한 뒤 다시 실행하세요.")


def report_kept(kept):
    for path in kept:
        print(f"이 도구가 만든 임시 파일로 확인되지 않아 보존했습니다: {path}", file=sys.stderr)



META_BINDING = "org.marshmallow.Shell,/Shell,org.marshmallow.Shell,ToggleApps"

def plasma_session():
    return any(name.lower() in {"kde", "plasma"} for name in
               os.environ.get("XDG_CURRENT_DESKTOP", "").split(":"))

def read_kwin_meta(layout):
    # Use a unique default to distinguish an absent key from an empty value.
    sentinel = "marshmallow-absent-" + uuid.uuid4().hex
    result = subprocess.run(["kreadconfig6", "--file", str(layout.config / "kwinrc"),
                             "--group", "ModifierOnlyShortcuts", "--key", "Meta",
                             "--default", sentinel], check=True, capture_output=True, text=True)
    value = result.stdout.rstrip("\n")
    return {"present": value != sentinel, "value": "" if value == sentinel else value}

def write_kwin_meta(layout, state):
    layout.config.mkdir(parents=True, exist_ok=True)
    command = ["kwriteconfig6", "--file", str(layout.config / "kwinrc"),
               "--group", "ModifierOnlyShortcuts", "--key", "Meta"]
    command += [state["value"]] if state["present"] else ["--delete"]
    subprocess.run(command, check=True)
    if shutil.which("qdbus6"):
        subprocess.run(["qdbus6", "org.kde.KWin", "/KWin", "reconfigure"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)

def run():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("action", choices=("install", "update", "status", "remove", "recover", "recovery-status", "checkpoint", "rollback"))
    parser.add_argument("--apply", action="store_true", help="실제 설치, 업데이트, 제거 또는 중단 작업 복구")
    parser.add_argument("--standalone", action="store_true", help="독립 셸 번들의 별도 설치·복구 기록 사용")
    parser.add_argument("--session-bin-dir", type=Path,
                        help="독립 셸과 함께 설치할 컴포지터·데몬 실행 파일 디렉터리")
    parser.add_argument("--restart", action="store_true", help="update --apply 중 실행 중인 터치 셸을 다시 시작")
    parser.add_argument("--stop-shell", action="store_true",
                        help="remove --apply 중 실행 중인 터치 셸을 먼저 종료")
    parser.add_argument("--details", action="store_true", help="status/update의 추가·수정·제거·권한 변경 경로 표시")
    parser.add_argument("--autostart", action="store_true", help="KDE 로그인 자동 시작 설치")
    parser.add_argument("--desktop-font", action="store_true", help="나눔스퀘어라운드 사용자 글꼴 설치")
    parser.add_argument("--gtk3", action="store_true", help="GTK 3 사용자 테마 네 가지 설치")
    parser.add_argument("--task-manager", action="store_true", help="독립 셸의 작업 관리자 앱 메뉴 등록")
    menu = parser.add_mutually_exclusive_group()
    menu.add_argument("--menu", dest="menu", action="store_const", const=True,
                      help="--session-bin-dir 설치·업데이트에서 내장 앱 메뉴 등록을 켬 (기본, 설치 기록에 저장)")
    menu.add_argument("--no-menu", dest="menu", action="store_const", const=False,
                      help="내장 앱 메뉴를 등록하지 않고, 이 도구가 등록한 수정되지 않은 항목은 update에서 제거")
    parser.add_argument("--discard-damaged-journal", action="store_true",
                        help="recover --apply 전용: 비어 있거나 손상된 복구 기록을 옆에 보관하고 임시 폴더는 남김")
    parser.add_argument("--rollback-token", help="rollback 미리보기의 검증 토큰")
    parser.add_argument("--replace-checkpoint", action="store_true",
                        help="checkpoint 전용: 검증된 기존 체크포인트를 새 체크포인트 검증 후 원자적으로 교체")
    # The installed standalone tool belongs to its bundle even if the caller
    # inherited XDG_DATA_HOME from another login. An explicit root still wins.
    installed_standalone = SOURCE.name == VERSION and SOURCE.parent.name == STANDALONE_PRODUCT
    default_data = SOURCE.parent.parent if installed_standalone else xdg_home("XDG_DATA_HOME", ".local/share")
    parser.add_argument("--data-home", type=Path, default=default_data)
    parser.add_argument("--config-home", type=Path, default=xdg_home("XDG_CONFIG_HOME", ".config"))
    args = parser.parse_args()
    if not args.data_home.is_absolute() or not args.config_home.is_absolute():
        parser.error("XDG 경로에는 절대 경로를 사용하세요.")
    flags = {f for f in OPTIONS if getattr(args, f.replace("-", "_"))}
    if args.action == "remove" and flags:
        parser.error("remove는 이 버전에서 설치한 옵션을 설치 기록에 따라 함께 제거합니다.")
    if args.action == "recover" and flags:
        parser.error("recover는 중단된 작업만 복구합니다. 설치 옵션을 받지 않습니다.")
    if args.action in ("update", "status") and flags:
        parser.error("update와 status는 설치 기록의 옵션을 그대로 사용합니다. 옵션 추가는 install을 사용하세요.")
    recovery_actions = {"recovery-status", "checkpoint", "rollback"}
    if args.action in recovery_actions and flags:
        parser.error("복구 작업은 설치 옵션을 받지 않습니다.")
    if args.action == "recovery-status" and args.apply:
        parser.error("recovery-status는 읽기 전용입니다.")
    if args.rollback_token is not None and not (args.action == "rollback" and args.apply):
        parser.error("--rollback-token은 rollback --apply 전용입니다.")
    if args.action == "rollback" and args.apply and not args.rollback_token:
        parser.error("rollback --apply에는 미리보기의 --rollback-token이 필요합니다.")
    if args.replace_checkpoint and args.action != "checkpoint":
        parser.error("--replace-checkpoint는 checkpoint 전용입니다.")
    if args.action == "status" and args.apply:
        parser.error("status는 읽기 전용입니다. --apply 없이 실행하세요.")
    if args.details and args.action not in ("status", "update"):
        parser.error("--details는 status와 update의 변경 내역을 보여줍니다.")
    if args.restart and not (args.action == "update" and args.apply):
        parser.error("--restart는 update --apply와 함께 사용합니다.")
    if args.stop_shell and not (args.action == "remove" and args.apply):
        parser.error("--stop-shell은 remove --apply와 함께 사용합니다.")
    if args.discard_damaged_journal and not (args.action == "recover" and args.apply):
        parser.error("--discard-damaged-journal은 recover --apply와 함께 사용합니다.")
    data = args.data_home.resolve()
    # Installed standalone tools must never accidentally operate on the
    # Plasma bundle when the caller omits the mode flag.
    standalone = args.standalone or installed_standalone
    layout = Layout(data, args.config_home.resolve(), standalone=standalone)
    if args.session_bin_dir is not None:
        if not standalone or args.action not in ("install", "update"):
            parser.error("--session-bin-dir는 독립 셸 install/update에서만 사용합니다.")
        layout.session_bin_dir = args.session_bin_dir.absolute()
    if args.menu is not None and layout.session_bin_dir is None:
        parser.error("--menu와 --no-menu는 --session-bin-dir를 쓰는 독립 셸 install/update에서만 사용합니다.")
    layout.menu_choice = args.menu
    if args.action in recovery_actions and not standalone:
        parser.error("복구 체크포인트는 --standalone 전용입니다.")
    if standalone and flags - {"task-manager"}:
        parser.error("--standalone은 --autostart, --desktop-font, --gtk3와 함께 사용하지 않습니다.")
    if not standalone and args.task_manager:
        parser.error("--task-manager는 --standalone 설치에서만 사용합니다.")
    if standalone and args.restart:
        parser.error("독립 셸은 기존 compositor에서 직접 종료하고 업데이트 후 다시 실행하세요.")
    if standalone and args.action in ("install", "update"):
        require_distribution(layout)
        standalone_daemon(layout.session_bin_dir)  # Preflight before XDG directories or recovery writes.
        from apps.native.native_package import native_sources, managed_entry
        native_sources(SOURCE)
        if args.task_manager:
            managed_entry(layout.bundle)
    if args.action == "update":
        # Reject a self-update before even recovering a pending transaction.
        require_distribution(layout)
    if args.apply and args.action == "install":
        layout.data.mkdir(parents=True, exist_ok=True)
        if args.autostart:
            layout.config.mkdir(parents=True, exist_ok=True)
    with recovery_guidance(layout), locks(layout, args.apply, create_native_base=args.action == "install"):
        restart_shell = False
        check_parent(layout.receipt)
        if args.action in recovery_actions:
            import touch_rollback
            api = sys.modules[__name__]
            if args.action == "recovery-status":
                result = touch_rollback.diagnose(api, layout)
            elif args.action == "checkpoint":
                result = touch_rollback.checkpoint(api, layout, apply=args.apply,
                                                   replace=args.replace_checkpoint)
            else:
                result = touch_rollback.rollback(api, layout, apply=args.apply, token=args.rollback_token)
            print(json.dumps(result, ensure_ascii=False))
            return
        if args.action == "recover":
            try:
                record = recover(layout, apply=False)
            except DamagedJournal:
                if not args.discard_damaged_journal:
                    raise
                aside, stores = discard_damaged_journal(layout)
                print("손상된 복구 기록을 보관했습니다:", aside)
                if stores:
                    print("임시 폴더는 지우지 않았습니다. 내용을 확인한 뒤 직접 정리하세요:")
                    for store in stores:
                        print(" ", store)
                print(shlex.join(["python3", "touch_session.py", "status", *layout.mode_args()]) + "로 현재 설치 상태를 확인하세요.")
                return
            if args.discard_damaged_journal:
                raise ValueError("복구 기록이 손상되지 않았습니다. --discard-damaged-journal 없이 실행하세요.")
            if record is None:
                if args.apply:
                    report_kept(clean_orphans(layout))
                print("복구할 중단 작업이 없습니다.")
                return
            print("복구 기록", layout.journal)
            print("완료된 작업의 임시 파일을 정리합니다." if record["committed"]
                  else "중단된 작업 이전의 설치 상태로 되돌립니다.")
            print("새 설치·업데이트·제거를 시작하지 않습니다.")
            if args.apply:
                if layout.standalone:
                    check_shell_stopped(layout, {step["key"] for step in record["steps"]})
                recover(layout)
                report_kept(clean_orphans(layout))
                print("중단 작업의 복구를 완료했습니다.")
            else:
                print("미리보기입니다. 복구만 적용하려면 recover --apply를 실행하세요.")
            return
        if present(layout.journal):
            record = recover(layout, apply=False)
            if not args.apply:
                raise ValueError(f"중단된 변경이 있습니다. {layout.journal}")
            keys = {step["key"] for step in record["steps"]}
            if args.restart and "bundle" in keys:
                restart_shell = stop_shells(layout.start.with_name("shell.qml"), include_directory=True)
            elif args.action == "update":
                check_shell_stopped(layout, keys)
            recover(layout)
        if args.apply:
            report_kept(clean_orphans(layout))
        added, removed, current, previous = plan(layout, args.action, flags)
        drift = receipt_drift(layout, current)
        forget = forgotten(args.action, current, drift)
        menu_changed = layout.applications is not None and layout.menu_off != layout.menu_recorded_off
        if args.action == "status":
            print("설치 상태:", "설치됨" if current else "설치되지 않음")
            print("대상 버전:", VERSION)
            if current:
                print("설치 항목:", ", ".join(layout.label(key) for key in layout.targets if key in current))
                if layout.menu_recorded_off:
                    print("앱 메뉴 등록: 꺼짐 (update --menu로 다시 켤 수 있습니다)")
                if drift:
                    print(format_drift(layout, current, drift, args.details))
                else:
                    print("설치 파일: 기록과 내용·권한이 일치합니다.")
                print("셸 실행 명령", shlex.join(layout.launch_args()))
                for key in added:
                    print("업데이트 가능", layout.targets[key])
                    if key in current and key not in drift:
                        print_changes(current[key], added[key][1], args.details)
                if SOURCE == layout.bundle:
                    print("설치된 번들의 파일만 검증했습니다. 새 배포본과 비교하지 않았습니다.")
                    if not (layout.bundle / "laptop.py").is_file():
                        print("새로 받은 배포 폴더에서 " + shlex.join(["python3", "touch_session.py", "status",
                                                                            *layout.mode_args(), "--details"]) + "로 비교하세요.")
                elif not added:
                    print("현재 배포 원본과 같습니다.")
                elif not args.details:
                    print("변경 경로는 --details로 확인할 수 있습니다.")
            return
        meta = json.loads(previous).get("kwin_meta") if previous else None
        if meta is not None and (not isinstance(meta, dict) or set(meta) != {"present", "value"}
                                 or type(meta["present"]) is not bool or not isinstance(meta["value"], str)):
            raise ValueError("잘못된 KWin Meta 키 설치 기록입니다.")
        if layout.standalone and meta is not None:
            raise ValueError("독립 셸 설치 기록에 예상하지 않은 KWin 설정이 있습니다.")
        kwin_tools = not layout.standalone and shutil.which("kwriteconfig6") and shutil.which("kreadconfig6")
        installing = args.apply and args.action in ("install", "update")
        # The Meta key calls org.marshmallow.Shell, which only the bundled daemon
        # serves. Without it the key would do nothing at all, so it is left alone.
        configure_meta = bool(installing and plasma_session() and kwin_tools and built_daemon())
        # An earlier install bound the key, and this bundle can no longer answer it.
        release_meta = bool(installing and meta is not None and kwin_tools and not built_daemon())
        new_meta = None if release_meta else meta
        if configure_meta and meta is None:
            new_meta = read_kwin_meta(layout)
        if drift:
            print(format_drift(layout, current, drift, args.details))
        print("셸 실행 명령", shlex.join(layout.launch_args()))
        for key in [*added, *(key for key in removed if key not in added)]:
            reinstall = key in drift and drift[key][0] == "missing"
            verb = ("다시 설치" if reinstall else "제거" if key not in added
                    else "갱신" if key in current else "추가")
            print(verb, layout.targets[key])
            if key in added and key in current and not reinstall:
                print_changes(current[key], added[key][1], args.details)
        for key in layout.targets:
            if key in forget or (args.action == "remove" and key in drift):
                print("설치 기록에서 뺌", layout.targets[key])
        if menu_changed:
            print("앱 메뉴 등록 끔" if layout.menu_off else "앱 메뉴 등록 켬", layout.applications)
        if args.action == "update" and added and not args.details:
            print("변경 경로는 --details로 확인할 수 있습니다.")
        # A remove always retires the receipt, even when every unit is already gone.
        if (not added and not removed and not forget and not (args.action == "remove" and current)
                and new_meta == meta and not menu_changed):
            print("변경할 설치 항목이 없습니다.")
        elif args.apply:
            if args.restart or args.stop_shell:
                stopped = stop_shells(layout.start.with_name("shell.qml"), include_directory=True)
                # A removed shell stays closed; only an update starts it again.
                restart_shell = restart_shell or (stopped and args.restart)
                if stopped and args.stop_shell:
                    print("실행 중인 터치 셸을 종료했습니다.")
            else:
                check_shell_stopped(layout, set(added) | set(removed))
            if args.action == "remove" and meta is not None:
                if not shutil.which("kwriteconfig6") or not shutil.which("kreadconfig6"):
                    raise ValueError("KWin Meta 키를 복원하려면 kwriteconfig6와 kreadconfig6가 필요합니다.")
                if read_kwin_meta(layout) == {"present": True, "value": META_BINDING}:
                    write_kwin_meta(layout, meta)
            if release_meta and read_kwin_meta(layout) == {"present": True, "value": META_BINDING}:
                write_kwin_meta(layout, meta)
            transact(layout, added, removed, current, previous, forget, new_meta,
                     refresh_receipt=(new_meta != meta or menu_changed
                                      or (args.action == "update" and bool(removed))))
            print("업데이트를 완료했습니다." if args.action == "update" else "설치를 완료했습니다." if added else "제거를 완료했습니다.")
        else:
            print("미리보기입니다. 실행하려면 --apply를 추가하세요.")
        if configure_meta:
            if read_kwin_meta(layout) != {"present": True, "value": META_BINDING}:
                write_kwin_meta(layout, {"present": True, "value": META_BINDING})
        if restart_shell:
            relaunch_shell(layout)
            print("터치 셸을 다시 시작했습니다.")


if __name__ == "__main__":
    try:
        run()
    except (OSError, ValueError) as error:
        sys.exit(f"중단했습니다. {error}")
