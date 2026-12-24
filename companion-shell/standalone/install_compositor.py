#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""marshmallow-compositor, marshmallow-daemon, marshmallow-session 설치 도우미.

하위 명령:
  check      빌드·실행 사전 조건 점검 (--json 지원)
  install    빌드(선택) 후 <prefix>/bin 에 설치. sudo 는 절대 자동 실행하지 않습니다.
  uninstall  매니페스트와 일치하는 파일만 제거. 설치 후 변경된 파일과 사용자 설정은 보존합니다.

경로만 기록한 구버전 제거 시에는 로컬 빌드 산출물·생성 템플릿으로 확인한 파일만 제거합니다.
별도 위치에 보관한 원본은 uninstall --build-dir 또는 --compositor-bin/--daemon-bin 으로 지정합니다.
"""

import argparse
from contextlib import ExitStack, contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import stat
import subprocess
import sys
import time

sys.dont_write_bytecode = True

REPO = Path(__file__).resolve().parents[2]
VERSION = "0.1.0"
MIN_RUSTC = (1, 80, 1)  # compositor/Cargo.toml 의 rust-version
SHARE_NAME = "marshmallow-compositor"
MANIFEST_NAME = "install-manifest.json"
DESKTOP_NAME = "marshmallow.desktop"
SAFE_DESKTOP_NAME = "marshmallow-safe-mode.desktop"
PORTALS_NAME = "marshmallow-portals.conf"
WAYLAND_SESSION_DESKTOP = "/usr/share/wayland-sessions/marshmallow.desktop"
WAYLAND_SESSION_SAFE_DESKTOP = "/usr/share/wayland-sessions/marshmallow-safe-mode.desktop"

# (표시 이름, pkg-config 모듈)
PKG_CONFIG_LIBS = (
    ("wayland", "wayland-server"),
    ("pixman", "pixman-1"),
    ("libseat", "libseat"),
    ("libdrm", "libdrm"),
    ("gbm", "gbm"),
    ("libinput", "libinput"),
    ("xkbcommon", "xkbcommon"),
    ("egl", "egl"),
    ("libudev", "libudev"),
)
REQUIRED_COMMANDS = ("qs", "python3", "busctl")
# (표시 이름, 후보 명령들 중 하나면 충족)
RECOMMENDED_COMMANDS = (
    ("xwayland-satellite", ("xwayland-satellite",)),
    ("wlr-randr", ("wlr-randr",)),
    ("grim", ("grim",)),
    ("slurp", ("slurp",)),
    ("gammastep/wlsunset", ("gammastep", "wlsunset")),
    ("fcitx5", ("fcitx5",)),
    ("dbus-update-activation-environment", ("dbus-update-activation-environment",)),
    ("xdg-desktop-portal-wlr", ("xdg-desktop-portal-wlr",)),
    ("wpctl", ("wpctl",)),
    ("brightnessctl", ("brightnessctl",)),
    ("playerctl", ("playerctl",)),
)

# 항목 → 배포판별 패키지 이름 (arch, fedora, debian)
PACKAGES = {
    "cargo": ("rust", "cargo rust", "cargo rustc"),
    "rustc": ("rust", "cargo rust", "cargo rustc"),
    "pkg-config": ("pkgconf", "pkgconf-pkg-config", "pkg-config"),
    "wayland": ("wayland", "wayland-devel", "libwayland-dev"),
    "pixman": ("pixman", "pixman-devel", "libpixman-1-dev"),
    "libseat": ("seatd", "libseat-devel", "libseat-dev"),
    "libdrm": ("libdrm", "libdrm-devel", "libdrm-dev"),
    "gbm": ("mesa", "mesa-libgbm-devel", "libgbm-dev"),
    "libinput": ("libinput", "libinput-devel", "libinput-dev"),
    "xkbcommon": ("libxkbcommon", "libxkbcommon-devel", "libxkbcommon-dev"),
    "egl": ("mesa", "mesa-libEGL-devel", "libegl-dev"),
    "libudev": ("systemd-libs", "systemd-devel", "libudev-dev"),
    "qs": ("quickshell", "quickshell", "quickshell"),
    "python3": ("python", "python3", "python3"),
    "busctl": ("systemd", "systemd", "systemd"),
    "xwayland-satellite": ("xwayland-satellite", "xwayland-satellite", "xwayland-satellite"),
    "wlr-randr": ("wlr-randr", "wlr-randr", "wlr-randr"),
    "grim": ("grim", "grim", "grim"),
    "slurp": ("slurp", "slurp", "slurp"),
    "gammastep/wlsunset": ("gammastep", "gammastep", "gammastep"),
    "fcitx5": ("fcitx5", "fcitx5", "fcitx5"),
    "dbus-update-activation-environment": ("dbus", "dbus-tools", "dbus-bin"),
    "xdg-desktop-portal-wlr": ("xdg-desktop-portal-wlr", "xdg-desktop-portal-wlr", "xdg-desktop-portal-wlr"),
    "wpctl": ("wireplumber", "wireplumber", "wireplumber"),
    "brightnessctl": ("brightnessctl", "brightnessctl", "brightnessctl"),
    "playerctl": ("playerctl", "playerctl", "playerctl"),
    "seatd/logind": ("seatd", "seatd", "seatd"),
    "drm": ("mesa", "mesa-dri-drivers", "libgl1-mesa-dri"),
}


class InstallError(Exception):
    pass


# --------------------------------------------------------------------------
# 점검(probe). 테스트에서 이 함수들을 대체할 수 있습니다.
# --------------------------------------------------------------------------

def probe_command(name):
    return shutil.which(name) is not None


def parse_rustc_version(text):
    """`rustc 1.82.0-nightly (abc 2024-08-01)` 같은 문자열에서 (major, minor, patch) 추출."""
    match = re.search(r"\brustc\s+(\d+)\.(\d+)\.(\d+)", text or "")
    if not match:
        match = re.search(r"\b(\d+)\.(\d+)\.(\d+)", text or "")
    if not match:
        return None
    return tuple(int(part) for part in match.groups())


def rustc_ok(version):
    return version is not None and tuple(version) >= MIN_RUSTC


def probe_rustc():
    """(설치 여부, 버전 튜플|None, 원문)"""
    exe = shutil.which("rustc")
    if not exe:
        return False, None, ""
    try:
        out = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=20).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return True, None, ""
    return True, parse_rustc_version(out), out


def probe_pkg_config(module):
    exe = shutil.which("pkg-config")
    if not exe:
        return False
    try:
        return subprocess.run([exe, "--exists", module], capture_output=True, timeout=20).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def probe_drm():
    dri = Path("/dev/dri")
    try:
        names = sorted(p.name for p in dri.iterdir())
    except OSError:
        names = []
    return {
        "card": [n for n in names if re.fullmatch(r"card[0-9]+", n)],
        "render": [n for n in names if re.fullmatch(r"renderD[0-9]+", n)],
    }


def probe_seat():
    """seatd 또는 systemd-logind 가 살아 있는지 (소켓/디렉터리 존재로 판단)."""
    found = []
    if os.path.exists("/run/seatd.sock"):
        found.append("seatd")
    if os.path.isdir("/run/systemd/seats") or os.path.exists("/run/systemd/users"):
        found.append("systemd-logind")
    return found


def item(name, ok, required, detail=""):
    return {"name": name, "ok": bool(ok), "required": required, "detail": detail}


def build_requirements():
    build = [item("cargo", probe_command("cargo"), True)]
    present, version, raw = probe_rustc()
    detail = raw or ""
    ok = present and rustc_ok(version)
    if present and version is not None and not ok:
        detail = "%s (최소 %s 필요)" % (raw, ".".join(map(str, MIN_RUSTC)))
    build.append(item("rustc", ok, True, detail))
    build.append(item("pkg-config", probe_command("pkg-config"), True))
    for label, module in PKG_CONFIG_LIBS:
        # The native GBM backend does not require libdrm.pc. The runtime
        # library is pulled in by the graphics stack on its own.
        build.append(item(label, probe_pkg_config(module), module != "libdrm", "pkg-config " + module))
    return build


def collect_report(*, native=False, runtime_only=False):
    build = [] if runtime_only else build_requirements()
    runtime = []
    for name in REQUIRED_COMMANDS:
        runtime.append(item(name, probe_command(name), True))
    for label, candidates in RECOMMENDED_COMMANDS:
        runtime.append(item(label, any(probe_command(c) for c in candidates), False))
    drm = probe_drm()
    runtime.append(item("/dev/dri/card*", bool(drm["card"]), native, ", ".join(drm["card"])))
    runtime.append(item("/dev/dri/renderD*", bool(drm["render"]), native, ", ".join(drm["render"])))
    seat = probe_seat()
    runtime.append(item("seatd/logind", bool(seat), native, ", ".join(seat)))
    return build, runtime


def install_hints(items):
    """누락 항목 → 배포판별 설치 명령."""
    missing = [i["name"] for i in items if not i["ok"]]
    pick = {0: [], 1: [], 2: []}
    for name in missing:
        names = PACKAGES.get(name)
        if not names:
            continue
        for index, pkgs in enumerate(names):
            for pkg in pkgs.split():
                if pkg not in pick[index]:
                    pick[index].append(pkg)
    hints = {}
    if pick[0]:
        hints["arch"] = "sudo pacman -S --needed " + " ".join(pick[0])
    if pick[1]:
        hints["fedora"] = "sudo dnf install " + " ".join(pick[1])
    if pick[2]:
        hints["debian"] = "sudo apt install " + " ".join(pick[2])
    return hints


XWAYLAND_NOTE = ("xwayland-satellite가 없으면 X11 전용 앱이 열리지 않습니다. "
                 "세션은 시작되지만, 시작할 때마다 로그와 알림으로 안내합니다.")


def xwayland_install_lines():
    """xwayland-satellite가 없을 때 보여 줄 설명과 배포판별 설치 명령. 있으면 빈 목록."""
    if probe_command("xwayland-satellite"):
        return []
    hints = install_hints([{"name": "xwayland-satellite", "ok": False}])
    lines = [XWAYLAND_NOTE]
    for distro, label in (("arch", "Arch"), ("fedora", "Fedora"), ("debian", "Ubuntu/Debian")):
        if distro in hints:
            lines.append("  %-14s %s" % (label + ":", hints[distro]))
    return lines


def report_dict(*, native=False, runtime_only=False):
    build, runtime = collect_report(native=native, runtime_only=runtime_only)
    required_ok = all(i["ok"] for i in build + runtime if i["required"])
    allitems = build + runtime
    return {
        "version": VERSION,
        "min_rustc": ".".join(map(str, MIN_RUSTC)),
        "ok": required_ok,
        "build": build,
        "runtime": runtime,
        "install_hints": install_hints(allitems),
    }


def cmd_check(args):
    report = report_dict(native=args.native, runtime_only=args.runtime_only)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
        return 0 if report["ok"] else 1

    def show(title, items):
        print("\n[%s]" % title)
        for entry in items:
            mark = "OK  " if entry["ok"] else ("없음" if entry["required"] else "권장")
            tier = "필수" if entry["required"] else "권장"
            extra = "  - " + entry["detail"] if entry["detail"] else ""
            print("  [%s] (%s) %s%s" % (mark, tier, entry["name"], extra))

    print("마시멜로 컴포지터 사전 점검" + (" (네이티브)" if args.native else ""))
    if report["build"]:
        show("빌드 (rustc >= %s)" % report["min_rustc"], report["build"])
    show("실행", report["runtime"])
    missing_required = [i["name"] for i in report["build"] + report["runtime"] if i["required"] and not i["ok"]]
    missing_rec = [i["name"] for i in report["runtime"] if not i["required"] and not i["ok"]]
    print()
    if missing_required:
        print("필수 항목 부족: " + ", ".join(missing_required))
    else:
        print("필수 항목은 모두 충족했습니다.")
    if missing_rec:
        print("권장 항목 부족(없어도 시작은 가능): " + ", ".join(missing_rec))
    if "xwayland-satellite" in missing_rec:
        print("  " + XWAYLAND_NOTE)
    if report["install_hints"]:
        print("\n설치 힌트 (직접 복사해서 실행하세요):")
        for distro, label in (("arch", "Arch"), ("fedora", "Fedora"), ("debian", "Ubuntu/Debian")):
            if distro in report["install_hints"]:
                print("  %-14s %s" % (label + ":", report["install_hints"][distro]))
    return 0 if report["ok"] else 1


# --------------------------------------------------------------------------
# 설치
# --------------------------------------------------------------------------

def portal_config_dir():
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return Path(base) / "xdg-desktop-portal"


def config_dir():
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return Path(base) / "marshmallow"


def publish_new_config(path, data):
    """Publish a verified starter file without replacing an existing name."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    # Keep the directory and staging inode open through publication. Existing
    # user-selected configuration-directory symlinks remain supported.
    tmp = "." + path.name + "." + secrets.token_hex(12)
    directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    fd = None
    identity = None

    def check_directory():
        if not os.path.samestat(os.fstat(directory), os.stat(path.parent)):
            raise OSError("configuration directory changed")

    def stamp(info):
        return (info.st_dev, info.st_ino, info.st_mode, info.st_uid, info.st_gid,
                info.st_size, info.st_mtime_ns, info.st_ctime_ns, info.st_nlink)

    def named_stamp(name):
        return stamp(os.stat(name, dir_fd=directory, follow_symlinks=False))

    try:
        check_directory()
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                     0o600, dir_fd=directory)
        identity = os.fstat(fd)
        with os.fdopen(fd, "wb", closefd=False) as handle:
            handle.write(data)
            handle.flush()
            os.fchmod(fd, 0o644)
            written = stamp(os.fstat(fd))
            os.fsync(fd)
        check_directory()
        if (written[-1] != 1 or stat.S_IMODE(written[2]) != 0o644
                or written[3] != os.geteuid() or written[5] != len(data)
                or written != stamp(os.fstat(fd)) or written != named_stamp(tmp)):
            raise OSError("staged configuration changed")
        try:
            # Publish the pinned inode, not a potentially replaced name.
            os.link(f"/proc/self/fd/{fd}", path.name, dst_dir_fd=directory, follow_symlinks=True)
        except FileExistsError:
            check_directory()
            return False
        linked = stamp(os.fstat(fd))
        if linked[:-2] != written[:-2] or linked[-1] != 2 or named_stamp(tmp) != linked:
            raise OSError("published configuration changed")
        os.unlink(tmp, dir_fd=directory)
        identity = None  # Never retire this staging name a second time.
        receipt = stamp(os.fstat(fd))
        if receipt[:-2] != written[:-2] or receipt[-1] != 1:
            raise OSError("published configuration changed")
        os.fsync(directory)
        check_directory()
        if stamp(os.fstat(fd)) != receipt or named_stamp(path.name) != receipt:
            raise OSError("published configuration changed")
        return True
    finally:
        try:
            if identity is not None:
                try:
                    current = os.stat(tmp, dir_fd=directory, follow_symlinks=False)
                    if os.path.samestat(identity, current):
                        os.unlink(tmp, dir_fd=directory)
                except FileNotFoundError:
                    pass
        finally:
            if fd is not None:
                os.close(fd)
            os.close(directory)


def session_header(prefix):
    shell_dir = REPO / "companion-shell"
    return (
        "# --- install_compositor.py 가 추가한 설정 (이미 지정한 값은 유지) ---\n"
        '[ -n "${MARSHMALLOW_SHELL_DIR:-}" ] || MARSHMALLOW_SHELL_DIR=%s\n'
        '[ -n "${MARSHMALLOW_COMPOSITOR_BIN:-}" ] || MARSHMALLOW_COMPOSITOR_BIN=%s\n'
        '[ -n "${MARSHMALLOW_DAEMON:-}" ] || MARSHMALLOW_DAEMON=%s\n'
        "export MARSHMALLOW_SHELL_DIR MARSHMALLOW_COMPOSITOR_BIN MARSHMALLOW_DAEMON\n"
        "# ---------------------------------------------------------------\n"
    ) % (sh_quote(shell_dir.as_posix()),
         sh_quote((Path(prefix) / "bin" / "marshmallow-compositor").as_posix()),
         sh_quote((Path(prefix) / "bin" / "marshmallow-daemon").as_posix()))


def session_script_text(prefix):
    """설치용 세션의 셸·compositor·daemon 경로를 고정하고 사용자 override는 유지."""
    source = REPO / "companion-shell" / "standalone" / "marshmallow-session.sh"
    text = source.read_text(encoding="utf-8")
    header = session_header(prefix)
    base_pattern = re.compile(r"^base=\$\(CDPATH=.*\)$", re.MULTILINE)
    new_base = 'base="$MARSHMALLOW_SHELL_DIR/standalone"'
    if "set -eu" in text and base_pattern.search(text):
        text = base_pattern.sub(lambda _m: new_base, text, count=1)
        text = text.replace("set -eu\n", "set -eu\n" + header, 1)
    else:
        # 알 수 없는 형태: 환경 변수만 앞에 주입하고 원본은 그대로 둔다.
        lines = text.split("\n", 1)
        text = lines[0] + "\n" + header + (lines[1] if len(lines) > 1 else "")
    return text.replace("\r\n", "\n")


def sh_quote(value):
    return "'" + str(value).replace("'", "'\\''") + "'"


def msg_script_text(prefix):
    """`marshmallow-msg` 래퍼: 설치된 컴포지터의 `msg` 하위 명령으로 위임."""
    comp = (Path(prefix) / "bin" / "marshmallow-compositor").as_posix()
    return (
        "#!/bin/sh\n"
        "# Installed by Marshmallow compositor installer (MIT).\n"
        "exec %s msg \"$@\"\n"
    ) % sh_quote(comp)


# fcitx5 입력기 환경. marshmallow-session.sh 가 fcitx5 가 있을 때만, 사용자가 이미
# 지정한 값은 그대로 두고 설정하며 --native 에서는 D-Bus/systemd 활성화 환경으로도 내보낸다.
IME_ENV = (
    ("GTK_IM_MODULE", "fcitx"),
    ("QT_IM_MODULE", "fcitx"),
    ("XMODIFIERS", "@im=fcitx"),
)


def session_entry_problems(text, prefix=None, safe_mode=False):
    """Wayland 세션 desktop 항목의 필수 키를 검사하고 문제 목록을 돌려준다(빈 목록이면 유효).

    safe_mode=True 이면 로그인 화면의 안전 모드 항목으로 보고 Exec 에 --safe-mode 도 요구한다.
    """
    problems = []
    lines = [line.strip() for line in text.splitlines()]
    if "[Desktop Entry]" not in lines:
        problems.append("missing [Desktop Entry] header")
    keys = {}
    for line in lines:
        if "=" in line and not line.startswith("#"):
            key, value = line.split("=", 1)
            keys.setdefault(key, value)
    for key in ("Name", "Exec", "TryExec", "Type", "DesktopNames"):
        if not keys.get(key):
            problems.append("missing %s" % key)
    if keys.get("Type") not in (None, "Application"):
        problems.append("Type must be Application")
    exec_line = keys.get("Exec", "")
    if exec_line and "marshmallow-session" not in exec_line:
        problems.append("Exec must launch marshmallow-session")
    if exec_line and "--native" not in exec_line.split():
        problems.append("Exec must pass --native for a login session")
    if safe_mode and exec_line and "--safe-mode" not in exec_line.split():
        problems.append("Exec must pass --safe-mode for the safe mode entry")
    if keys.get("DesktopNames") not in (None, "marshmallow"):
        problems.append("DesktopNames must be marshmallow")
    if prefix is not None and exec_line and not exec_line.strip('"').startswith(
            (Path(prefix) / "bin").as_posix()):
        problems.append("Exec must live under the install prefix")
    return problems


def desktop_text(prefix):
    exe, comp = desktop_paths(prefix)
    return (
        "[Desktop Entry]\n"
        "Name=Marshmallow (Wayland)\n"
        "Comment=Marshmallow standalone Wayland session powered by marshmallow-compositor\n"
        "Exec=%s --native\n"
        "TryExec=%s\n"
        "Type=Application\n"
        "DesktopNames=marshmallow\n"
    ) % (exe, comp)


def safe_desktop_text(prefix):
    """로그인 화면의 "Marshmallow (안전 모드)" 항목. 내장 기본 설정으로 시작한다."""
    exe, comp = desktop_paths(prefix)
    return (
        "[Desktop Entry]\n"
        "Name=Marshmallow (Safe Mode)\n"
        "Name[ko]=Marshmallow (안전 모드)\n"
        "Comment=Start the Marshmallow Wayland session with built-in default settings, "
        "no XWayland and a software cursor\n"
        "Comment[ko]=내장 기본 설정으로 Marshmallow Wayland 세션을 시작합니다. "
        "XWayland를 끄고 소프트웨어 커서를 씁니다.\n"
        "Exec=%s --native --safe-mode\n"
        "TryExec=%s\n"
        "Type=Application\n"
        "DesktopNames=marshmallow\n"
    ) % (exe, comp)


def desktop_paths(prefix):
    exe = (Path(prefix) / "bin" / "marshmallow-session").as_posix()
    comp = (Path(prefix) / "bin" / "marshmallow-compositor").as_posix()
    if any(c in exe for c in " \t"):
        exe = '"%s"' % exe
    return exe, comp


PORTALS_CONFIG = """\
# marshmallow 세션용 xdg-desktop-portal 설정 (화면 공유/스크린샷은 wlr 포털 사용)
[preferred]
default=gtk
org.freedesktop.impl.portal.ScreenCast=wlr
org.freedesktop.impl.portal.Screenshot=wlr
"""

STARTER_CONFIG = """\
# marshmallow-compositor 설정 (install_compositor.py 가 처음 한 번만 만든 시작 파일)
# 이 파일은 설치/삭제 때 절대 덮어쓰거나 지우지 않습니다.
#
# 기본 키:
#   Super+Shift+E  관리 세션 로그아웃 확인 (Esc로 취소)
#   Super+Ctrl+Alt+Escape  비상 종료 (저장하지 않은 작업을 잃을 수 있음)
#   Super+Shift+R  설정 다시 읽기

default_bindings = true

# 마우스를 올린 창으로 포커스 이동 (기본: 끔)
focus_follows_mouse = false

# 창 전환: 기본 160 ms, 0..500. 작업 공간 전환: 기본 220 ms, 0..600.
# 최상위 설정이며 0으로 설정하면 해당 움직임을 끕니다.
window_animation_ms = 160
workspace_animation_ms = 220

# 참고: Super+V 는 떠 있는 창 전환(toggle-floating)입니다.
# 실행 중인 컴포지터는 marshmallow-msg status|outputs|windows|workspaces|action|reload 로 제어합니다.

# 터치패드 제스처(세 손가락 작업 공간 전환 등). 끄려면 false.
touchpad_gestures = true

[appearance]
focus_ring_width = 2
focus_ring_color = "#F4B6C2"
inactive_border_color = "#4A3B52A6"
background_color = "#1F1A24"
# 비활성 창 투명도. 1.0 은 그대로, 0.94 처럼 낮추면 살짝 어두워집니다.
inactive_opacity = 1.0
# 반투명 창·셸 배경 흐림. 숫자는 범위 안으로 제한하며 실수는 유한해야 합니다.
blur_enabled = true
blur_radius = 12 # 0..32
blur_passes = 3 # 1..6
blur_noise = 0.02 # 0.0..0.10
blur_saturation = 1.12 # 0.5..1.6
blur_brightness = 1.04 # 0.7..1.3
blur_layer_surfaces = true
# 타일 간격. 0이면 밀착 타일이며 밀착 타일에는 그림자를 그리지 않습니다.
inner_gap = 0 # 0..32 논리 px
outer_gap = 0 # 0..64 논리 px
# 둥근 모서리와 그림자. 범위를 벗어난 숫자는 설정 오류입니다.
corner_radius = 12 # 0..32 논리 px; 0은 사각형
shadow_enabled = true
shadow_radius = 24 # 0..64
shadow_offset_y = 8 # -32..32
shadow_opacity = 0.24 # 0.0..0.8; 유한한 값
shadow_color = "#231820" # #RRGGBB 또는 #RRGGBBAA
# 포커스를 가진 모달 창의 부모 창에만 적용하는 어둡기
dim_behind_modal = true
modal_dim_strength = 0.28 # 유한한 값; 0.0..0.7로 제한

[cursor]
size = 24
# theme = "Adwaita"

[input]
tap_to_click = true   # 터치패드 탭으로 클릭
natural_scroll = true # 자연스러운 스크롤 방향

# --- 일상용 예시 (필요한 것만 주석을 풀어 쓰세요) ---

# Super 키를 단독으로 한 번 누르면 앱 런처 열기
# super_tap_command = ["qs", "ipc", "call", "marshmallow", "toggleApps"]

# 출력(모니터)별 설정: HiDPI 배율/회전
# [[output]]
# name = "eDP-1"
# scale = 1.5
# transform = "normal"
# 가변 주사율(VRR): "off"(기본) | "on" | "fullscreen"(전체화면 창이 맨 위일 때만).
# VRR 을 지원하는 실제 KMS 출력에서만 효과가 있고 다른 출력에서는 무시됩니다.
# adaptive_sync = "fullscreen"

# 창 규칙: 계산기·볼륨 조절은 떠 있는 창으로, 특정 앱은 작업 공간에 배치
# [[window_rule]]
# app_id = "org.gnome.Calculator"
# floating = true
#
# [[window_rule]]
# app_id = "pavucontrol"
# floating = true
#
# [[window_rule]]
# app_id = "firefox"
# workspace = 2

# 미디어/밝기 키
# [[binding]]
# keys = "XF86AudioRaiseVolume"
# action = "spawn"
# command = ["wpctl", "set-volume", "-l", "1.0", "@DEFAULT_AUDIO_SINK@", "5%+"]
#
# [[binding]]
# keys = "XF86AudioLowerVolume"
# action = "spawn"
# command = ["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", "5%-"]
#
# [[binding]]
# keys = "XF86AudioMute"
# action = "spawn"
# command = ["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "toggle"]
#
# [[binding]]
# keys = "XF86AudioPlay"
# action = "spawn"
# command = ["playerctl", "play-pause"]
#
# [[binding]]
# keys = "XF86MonBrightnessUp"
# action = "spawn"
# command = ["brightnessctl", "set", "5%+"]
#
# [[binding]]
# keys = "XF86MonBrightnessDown"
# action = "spawn"
# command = ["brightnessctl", "set", "5%-"]
"""


def resolve_binary(explicit, build_dir, sub, name, skip_build):
    if explicit:
        path = Path(explicit).expanduser()
    else:
        path = Path(build_dir) / sub / "release" / name
    if not path.is_file():
        hint = "" if explicit or not skip_build else " (--compositor-bin/--daemon-bin 으로 지정할 수 있습니다)"
        raise InstallError("%s 실행 파일을 찾을 수 없습니다: %s%s" % (name, path, hint))
    return path


def run_build(cmd):
    print("$ " + " ".join(str(c) for c in cmd))
    result = subprocess.run([str(c) for c in cmd])
    if result.returncode != 0:
        raise InstallError("빌드 실패 (종료 코드 %d): %s" % (result.returncode, " ".join(str(c) for c in cmd[:3])))


def cmd_install(args):
    prefix = Path(args.prefix).expanduser().resolve()
    build_dir = Path(args.build_dir).expanduser().resolve()
    try:
        if not args.skip_build:
            build = ["cargo", "build", "--locked", "--release"]
            if not args.no_native_session:
                build += ["--features", "native-session"]
            build += ["--manifest-path", REPO / "compositor" / "Cargo.toml",
                      "--target-dir", build_dir / "compositor"]
            run_build(build)
            run_build(["cargo", "build", "--locked", "--release",
                       "--manifest-path", REPO / "companion-shell" / "standalone" / "rust" / "Cargo.toml",
                       "--target-dir", build_dir / "daemon"])
        compositor = resolve_binary(args.compositor_bin, build_dir, "compositor", "marshmallow-compositor", args.skip_build)
        daemon = resolve_binary(args.daemon_bin, build_dir, "daemon", "marshmallow-daemon", args.skip_build)
        session_text = session_script_text(prefix)
        problems = (session_entry_problems(desktop_text(prefix), prefix)
                    + session_entry_problems(safe_desktop_text(prefix), prefix, safe_mode=True))
        if problems:
            raise InstallError("세션 desktop 항목이 올바르지 않습니다: " + ", ".join(problems))
    except (InstallError, OSError) as error:
        print("오류: %s" % error, file=sys.stderr)
        return 1

    bindir = prefix / "bin"
    sharedir = prefix / "share" / SHARE_NAME
    installed = {
        bindir / "marshmallow-compositor": (compositor, 0o755),
        bindir / "marshmallow-daemon": (daemon, 0o755),
        bindir / "marshmallow-session": (session_text.encode(), 0o755),
        bindir / "marshmallow-msg": (msg_script_text(prefix).encode(), 0o755),
        sharedir / DESKTOP_NAME: (desktop_text(prefix).encode(), 0o644),
        sharedir / SAFE_DESKTOP_NAME: (safe_desktop_text(prefix).encode(), 0o644),
        sharedir / PORTALS_NAME: (PORTALS_CONFIG.encode(), 0o644),
    }
    try:
        install_files(prefix, installed)
    except (OSError, ValueError, RecursionError) as error:
        print("오류: 설치 중 실패: %s" % error, file=sys.stderr)
        return 1

    # 사용자 설정: 절대 덮어쓰지 않음. 없을 때만 시작 파일 작성.
    config = config_dir() / "compositor.toml"
    try:
        if publish_new_config(config, STARTER_CONFIG.encode("utf-8")):
            config_note = "시작 설정 생성: %s" % config
        else:
            config_note = "기존 설정 유지: %s" % config
    except OSError as error:
        config_note = "시작 설정을 만들지 못했습니다 (%s): %s" % (config, error)

    # 포털 설정: 사용자 파일이 없을 때만 복사. 제거 때도 건드리지 않음.
    portal_user = portal_config_dir() / PORTALS_NAME
    try:
        if publish_new_config(portal_user, PORTALS_CONFIG.encode("utf-8")):
            portal_note = "포털 설정 생성: %s" % portal_user
        else:
            portal_note = "기존 포털 설정 유지: %s" % portal_user
    except OSError as error:
        portal_note = "포털 설정을 만들지 못했습니다 (%s): %s" % (portal_user, error)

    session = (prefix / "bin" / "marshmallow-session").as_posix()
    desktop = (sharedir / DESKTOP_NAME).as_posix()
    safe_desktop = (sharedir / SAFE_DESKTOP_NAME).as_posix()
    print("\n설치 완료: %s" % prefix)
    for path in installed:
        print("  " + str(path))
    print("  " + str(sharedir / MANIFEST_NAME))
    print(config_note)
    print(portal_note)
    if str(bindir) not in os.environ.get("PATH", "").split(os.pathsep):
        print("\n참고: %s 가 PATH 에 없습니다. 전체 경로로 실행하거나 PATH 에 추가하세요." % bindir)
    xwayland_lines = xwayland_install_lines()
    if xwayland_lines:
        print("\n참고: " + "\n".join(xwayland_lines))
    print("\n다음 단계:")
    print("  1. 안전한 중첩 창 테스트:")
    print("       %s --nested" % session)
    print("  2. 실기기 TTY 테스트: Ctrl+Alt+F3 로그인 후")
    print("       %s --native" % session)
    print("     기본 키: Super+Shift+E 로그아웃 확인 (관리 세션), Esc 취소")
    print("     Super+Ctrl+Alt+Escape 비상 종료는 확인 없이 세션을 끝냅니다.")
    print("  3. 로그인 매니저(SDDM/GDM/greetd) 등록 - 자동 실행하지 않습니다. 직접 실행하세요:")
    print("       sudo install -Dm644 %s %s" % (desktop, WAYLAND_SESSION_DESKTOP))
    print("     안전 모드 항목(내장 기본 설정으로 시작)도 함께 등록하세요:")
    print("       sudo install -Dm644 %s %s" % (safe_desktop, WAYLAND_SESSION_SAFE_DESKTOP))
    return 0


# --------------------------------------------------------------------------
# 설치 및 제거의 파일 소유권
# --------------------------------------------------------------------------

def inside(path, root):
    try:
        Path(path).relative_to(root)
        return True
    except ValueError:
        return False


def open_install_dir(stack, name, parent=None, optional=False, create=False):
    if create:
        try:
            os.mkdir(name, dir_fd=parent)
        except FileExistsError:
            pass
    try:
        fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC,
                     dir_fd=parent)
    except FileNotFoundError:
        if optional:
            return None
        raise
    stack.callback(os.close, fd)
    return fd


def install_dirs(stack, prefix, create=False):
    import fcntl  # Only install/uninstall need a POSIX directory lock.

    if create:
        prefix.mkdir(parents=True, exist_ok=True)
    root = open_install_dir(stack, prefix)
    fcntl.flock(root, fcntl.LOCK_EX)
    share = open_install_dir(stack, "share", root, create=create)
    directory = open_install_dir(stack, SHARE_NAME, share, create=create)
    binaries = open_install_dir(stack, "bin", root, create=create, optional=not create)
    return share, directory, binaries


def read_install_manifest(directory):
    # No symlink, FIFO/stream wait, or unbounded allocation. Only the
    # installer-generated small regular manifest is accepted.
    fd = os.open(MANIFEST_NAME, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW | os.O_CLOEXEC,
                 dir_fd=directory)
    with os.fdopen(fd, "rb") as handle:
        metadata = os.fstat(handle.fileno())
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_size > 65536:
            raise ValueError("매니페스트가 작은 일반 파일이 아닙니다.")
        data = handle.read(65537)
        if len(data) > 65536:
            raise ValueError("매니페스트 크기 초과")
    return json.loads(data)


def manifest_ownership(prefix, manifest):
    allowed = {Path("bin") / name for name in
               ("marshmallow-compositor", "marshmallow-daemon", "marshmallow-session", "marshmallow-msg")}
    allowed.add(Path("share") / SHARE_NAME / DESKTOP_NAME)
    allowed.add(Path("share") / SHARE_NAME / PORTALS_NAME)
    safe_entry = Path("share") / SHARE_NAME / SAFE_DESKTOP_NAME
    allowed.add(safe_entry)
    # Installs made before the safe mode login entry existed own every other path.
    earlier = allowed - {safe_entry}
    if not isinstance(manifest, dict) or manifest.get("prefix") != str(prefix):
        raise ValueError("설치 prefix 불일치")
    entries = manifest.get("files")
    if not isinstance(entries, list) or not all(isinstance(e, str) for e in entries):
        raise ValueError("매니페스트 파일 목록 형식 오류")
    targets = []
    for entry in entries:
        raw = Path(entry)
        candidate = raw if raw.is_absolute() else prefix / raw
        if ".." in raw.parts or not inside(candidate, prefix):
            raise ValueError("prefix 밖의 경로: " + entry)
        target = candidate.relative_to(prefix)
        if target not in allowed or target in targets:
            raise ValueError("설치 대상이 아닌 경로 또는 중복: " + entry)
        targets.append(target)
    if "format" not in manifest:
        if (set(manifest) == {"files", "prefix", "timestamp", "version"}
                and set(targets) in (earlier, earlier - {Path("bin/marshmallow-msg")})):
            return dict.fromkeys(targets)  # legacy: paths only, no file identities
        raise ValueError("지원하지 않는 구버전 매니페스트")
    records = manifest.get("ownership")
    if (manifest["format"] != 2 or set(targets) not in (allowed, earlier) or not isinstance(records, dict)
            or set(records) != {str(t) for t in targets}):
        raise ValueError("매니페스트 소유권 목록 오류")
    for identities in records.values():
        if (not isinstance(identities, list) or len(identities) not in (1, 2)
                or not all(isinstance(i, str) and re.fullmatch("[0-9a-f]{64}", i) for i in identities)):
            raise ValueError("매니페스트 파일 식별 정보 오류")
    return {t: records[str(t)] for t in targets}


def stat_identity(metadata):
    return (metadata.st_dev, metadata.st_ino, metadata.st_mode, metadata.st_size, metadata.st_mtime_ns)


def target_identity(directory, name):
    if directory is None:
        return None
    try:
        metadata = os.stat(name, dir_fd=directory, follow_symlinks=False)
    except FileNotFoundError:
        return None
    if not (stat.S_ISREG(metadata.st_mode) or stat.S_ISLNK(metadata.st_mode)):
        raise ValueError("일반 파일 또는 링크가 아닌 설치 대상: " + name)
    return stat_identity(metadata)


@contextmanager
def verified_file(directory, name, identity):
    fd = os.open(name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=directory)
    with os.fdopen(fd, "rb") as handle:
        if identity != stat_identity(os.fstat(fd)):
            raise ValueError("읽기 대상이 바뀌었습니다: " + str(name))
        yield handle
        if identity != stat_identity(os.fstat(fd)):
            raise ValueError("읽는 동안 파일이 바뀌었습니다: " + str(name))


def content_digest(directory, name, identity):
    digest = hashlib.sha256()
    with verified_file(directory, name, identity) as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def ownership_id(identity, digest):
    # A separate file with identical bytes is still somebody else's file.
    return hashlib.sha256(json.dumps([identity, digest]).encode()).hexdigest()


def publication_stamp(info):
    # Keep the format-2 ownership hash unchanged. The extra fields are a
    # transient receipt, not a new on-disk manifest format.
    return (*stat_identity(info), info.st_uid, info.st_gid, info.st_ctime_ns, info.st_nlink)


def published_stamp(directory, name):
    return publication_stamp(os.stat(name, dir_fd=directory, follow_symlinks=False))


class StagedInstallFile:
    def __init__(self, directory, name, fd):
        self.directory, self.name, self.fd = directory, name, fd
        self.initial = os.fstat(fd)
        self.receipt = None
        self.retired = False

    def cleanup(self):
        if self.retired:
            return
        try:
            current = os.stat(self.name, dir_fd=self.directory, follow_symlinks=False)
            if os.path.samestat(self.initial, current):
                os.unlink(self.name, dir_fd=self.directory)
        except FileNotFoundError:
            pass

    def verify(self):
        if (publication_stamp(os.fstat(self.fd)) != self.receipt
                or published_stamp(self.directory, self.name) != self.receipt):
            raise ValueError("설치 임시 파일이 변경되었습니다: " + self.name)


def stage_file(stack, directory, name, data, mode, digest):
    tmp = "." + name + "." + secrets.token_hex(12)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                 0o600, dir_fd=directory)
    stack.callback(os.close, fd)
    stage = StagedInstallFile(directory, tmp, fd)
    stack.callback(stage.cleanup)
    with os.fdopen(fd, "wb", closefd=False) as handle:
        handle.write(data)
        handle.flush()
        os.fchmod(fd, mode)
        stage.receipt = publication_stamp(os.fstat(fd))
        if (stage.receipt[-1] != 1 or stage.receipt[5] != os.geteuid()
                or stat.S_IMODE(stage.receipt[2]) != mode or stage.receipt[3] != len(data)):
            raise ValueError("설치 임시 파일 권한 또는 크기가 변경되었습니다: " + name)
        os.fsync(fd)
    stage.verify()
    # A same-size write can fall in the same filesystem timestamp tick.
    # Check the bytes before recording ownership in the recovery journal.
    if content_digest(directory, tmp, stage.receipt[:5]) != digest:
        raise ValueError("설치 임시 파일의 내용이 변경되었습니다: " + name)
    stage.verify()
    return stage


def publish_file(directory, name, stage, previous):
    if stage.directory != directory:
        raise ValueError("설치 임시 파일의 디렉터리가 다릅니다: " + name)
    stage.verify()
    written = stage.receipt
    if previous is None:
        os.link(f"/proc/self/fd/{stage.fd}", name, dst_dir_fd=directory, follow_symlinks=True)
        linked = publication_stamp(os.fstat(stage.fd))
        if (linked[:-2] != written[:-2] or linked[-1] != 2
                or published_stamp(directory, stage.name) != linked):
            raise ValueError("공개 중 설치 파일이 변경되었습니다: " + name)
        os.unlink(stage.name, dir_fd=directory)
    else:
        if published_stamp(directory, name) != previous:
            raise ValueError("게시 대상이 바뀌었습니다: " + name)
        # Rename is still a name-based operation. Detect a changed source
        # receipt after it; do not delete a possibly valuable replacement.
        os.replace(stage.name, name, src_dir_fd=directory, dst_dir_fd=directory)
    stage.retired = True
    receipt = publication_stamp(os.fstat(stage.fd))
    if receipt[:-2] != written[:-2] or receipt[-1] != 1:
        raise ValueError("공개된 설치 파일이 변경되었습니다: " + name)
    os.fsync(directory)
    if (publication_stamp(os.fstat(stage.fd)) != receipt
            or published_stamp(directory, name) != receipt):
        raise ValueError("공개된 설치 파일이 변경되었습니다: " + name)
    return receipt


def install_files(prefix, payloads):
    with ExitStack() as stack:
        _, sharedir, bindir = install_dirs(stack, prefix, create=True)
        previous = target_identity(sharedir, MANIFEST_NAME)
        if previous is not None:
            previous = published_stamp(sharedir, MANIFEST_NAME)
            owned = manifest_ownership(prefix, read_install_manifest(sharedir))
            if published_stamp(sharedir, MANIFEST_NAME) != previous:
                raise ValueError("매니페스트가 바뀌었습니다.")
        else:
            owned = {}
        records = {}
        staged = []
        published = []
        for path, (source, mode) in payloads.items():
            target = path.relative_to(prefix)
            directory = bindir if target.parts[0] == "bin" else sharedir
            current = target_identity(directory, target.name)
            data = source.read_bytes() if isinstance(source, Path) else source
            digest = hashlib.sha256(data).hexdigest()
            identities = []
            if current is not None:
                if target not in owned or not stat.S_ISREG(current[2]):
                    raise ValueError("소유하지 않은 설치 대상: " + str(path))
                before = published_stamp(directory, target.name)
                if before[:5] != current:
                    raise ValueError("기존 설치 파일이 변경되었습니다: " + str(path))
                existing = content_digest(directory, target.name, current)
                if published_stamp(directory, target.name) != before:
                    raise ValueError("기존 설치 파일이 변경되었습니다: " + str(path))
                old_id = ownership_id(current, existing)
                matches_payload = existing == digest and stat.S_IMODE(current[2]) == mode
                if owned[target] is None:  # compare legacy files against supplied originals
                    authorized = matches_payload
                else:
                    authorized = old_id in owned[target]
                if not authorized:
                    raise ValueError("기존 설치 파일이 변경되었습니다: " + str(path))
                identities.append(old_id)
                if matches_payload:
                    records[str(target)] = identities
                    published.append((directory, target.name, before))
                    continue
                current = before
            stage = stage_file(stack, directory, target.name, data, mode, digest)
            identities.append(ownership_id(stage.receipt[:5], digest))
            records[str(target)] = identities
            staged.append((directory, target.name, stage, current))

        def write_manifest(records, expected):
            manifest = {
                "format": 2,
                "version": VERSION,
                "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                "prefix": str(prefix),
                "files": [str(p) for p in payloads],
                "ownership": records,
            }
            data = (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode()
            stage = stage_file(stack, sharedir, MANIFEST_NAME, data, 0o644, hashlib.sha256(data).hexdigest())
            return publish_file(sharedir, MANIFEST_NAME, stage, expected)

        def verify_published():
            for directory, name, receipt in published:
                if published_stamp(directory, name) != receipt:
                    raise ValueError("설치 결과가 변경되었습니다: " + name)

        # Record the precise staged inodes before publishing anything. A retry
        # can recognize either side of an interrupted replacement.
        for _, _, stage, _ in staged:
            stage.verify()
        verify_published()
        journal = write_manifest(records, previous)
        for directory, name, stage, current in staged:
            if published_stamp(sharedir, MANIFEST_NAME) != journal:
                raise ValueError("매니페스트가 바뀌었습니다.")
            receipt = publish_file(directory, name, stage, current)
            published.append((directory, name, receipt))
        verify_published()
        if any(len(ids) == 2 for ids in records.values()):
            journal = write_manifest({key: ids[-1:] for key, ids in records.items()}, journal)
        verify_published()
        if published_stamp(sharedir, MANIFEST_NAME) != journal:
            raise ValueError("매니페스트가 바뀌었습니다.")


# SHA-256 over each released session script with the installed header and
# base assignment removed. All other bytes, including the prologue, matter.
LEGACY_SESSION_DIGESTS = {
    "b05b82e73be801e3b5e91d210196f3bdbe845ef5f1686c2e739d6734bb5d91fe",  # 89803b18
    "d8a4019e1b54cec16e613f7daf5eca34b385ee87aa2bb1e0d7c4229303367358",  # ab9d80fa
}


def matches_legacy_session(prefix, data):
    prologue, marker, body = data.partition(b"set -eu\n")
    header = (session_header(prefix) + 'base="$MARSHMALLOW_SHELL_DIR/standalone"\n').encode()
    if marker and body.startswith(header):
        original = prologue + marker + body[len(header):]
        if hashlib.sha256(original).hexdigest() in LEGACY_SESSION_DIGESTS:
            return True
    try:
        return data == session_script_text(prefix).encode()
    except (OSError, UnicodeError):
        return False


def matches_legacy_file(prefix, target, directory, identity, args):
    name = target.name
    mode = 0o755 if target.parts[0] == "bin" else 0o644
    if not stat.S_ISREG(identity[2]) or stat.S_IMODE(identity[2]) != mode:
        return False
    if name in ("marshmallow-compositor", "marshmallow-daemon"):
        kind = name.removeprefix("marshmallow-")
        explicit = args.compositor_bin if kind == "compositor" else args.daemon_bin
        reference = (Path(explicit).expanduser() if explicit else
                     Path(args.build_dir).expanduser() / kind / "release" / name)
        try:
            ref = stat_identity(reference.lstat())
            if not stat.S_ISREG(ref[2]) or ref[:2] == identity[:2] or ref[3] != identity[3]:
                return False
            expected = content_digest(None, reference, ref)
        except OSError:
            return False  # no independent, readable build artifact
        return content_digest(directory, name, identity) == expected

    # Generated text is small. Never allocate based on an unproven file's size.
    if identity[3] > 65536:
        return False
    with verified_file(directory, name, identity) as handle:
        data = handle.read(65537)
    if name == "marshmallow-session":
        return matches_legacy_session(prefix, data)
    templates = {"marshmallow-msg": msg_script_text(prefix), DESKTOP_NAME: desktop_text(prefix),
                 SAFE_DESKTOP_NAME: safe_desktop_text(prefix), PORTALS_NAME: PORTALS_CONFIG}
    return data == templates[name].encode()


def cmd_uninstall(args):
    prefix = Path(args.prefix).expanduser().resolve()
    manifest_path = prefix / "share" / SHARE_NAME / MANIFEST_NAME
    removed = 0
    try:
        with ExitStack() as stack:
            share, manifest_dir, bin_dir = install_dirs(stack, prefix)
            manifest_id = target_identity(manifest_dir, MANIFEST_NAME)
            manifest = read_install_manifest(manifest_dir)
            owned = manifest_ownership(prefix, manifest)
            # Validate every name and inode type before deleting anything.
            approved = []
            for target, records in owned.items():
                directory = bin_dir if target.parts[0] == "bin" else manifest_dir
                identity = target_identity(directory, target.name)
                if identity is None:
                    continue
                if records is None:
                    try:
                        matches = matches_legacy_file(prefix, target, directory, identity, args)
                    except PermissionError:
                        matches = False
                    preserve_note = "구버전 설치 원본을 확인할 수 없어 보존"
                else:
                    matches = (stat.S_ISREG(identity[2]) and
                               ownership_id(identity, content_digest(directory, target.name, identity)) in records)
                    preserve_note = "변경된 파일 보존"
                if matches:
                    approved.append((target, directory, identity))
                else:
                    print("%s: %s" % (preserve_note, prefix / target))
            if target_identity(manifest_dir, MANIFEST_NAME) != manifest_id:
                raise ValueError("매니페스트가 바뀌었습니다.")
            for target, directory, identity in approved:
                current = target_identity(directory, target.name)
                if current is None:
                    continue  # idempotent retry of a partially completed uninstall
                if current != identity:
                    raise ValueError("삭제 대상이 바뀌었습니다: " + str(target))
                os.unlink(target.name, dir_fd=directory)
                removed += 1
                print("삭제: %s" % (prefix / target))
            # Keep recovery evidence until every listed deletion succeeded.
            if target_identity(manifest_dir, MANIFEST_NAME) != manifest_id:
                raise ValueError("매니페스트가 바뀌었습니다.")
            os.unlink(MANIFEST_NAME, dir_fd=manifest_dir)
            print("삭제: %s" % manifest_path)
            try:
                os.rmdir(SHARE_NAME, dir_fd=share)
            except OSError:
                pass
    except (OSError, ValueError, RecursionError) as error:
        print("오류: 제거 중단 (매니페스트 보존): %s" % error, file=sys.stderr)
        return 1

    print("\n%d개 파일을 제거했습니다." % removed)
    print("사용자 설정은 그대로 둡니다: %s" % (config_dir() / "compositor.toml"))
    print("사용자 포털 설정도 그대로 둡니다: %s" % (portal_config_dir() / PORTALS_NAME))
    for session_desktop in (WAYLAND_SESSION_DESKTOP, WAYLAND_SESSION_SAFE_DESKTOP):
        if os.path.exists(session_desktop):
            print("참고: %s 는 직접 설치한 파일이라 남아 있습니다. 필요하면 직접 삭제하세요:" % session_desktop)
            print("       sudo rm %s" % session_desktop)
        else:
            print("로그인 매니저에 %s 를 직접 등록했다면 그 파일은 별도로 삭제해야 합니다." % session_desktop)
    return 0



def build_parser():
    parser = argparse.ArgumentParser(prog="install_compositor.py",
                                     description="marshmallow-compositor 빌드/설치/제거 도우미")
    sub = parser.add_subparsers(dest="command", required=True)

    check = sub.add_parser("check", help="사전 조건 점검")
    check.add_argument("--json", action="store_true", help="JSON 으로 출력")
    check.add_argument("--native", action="store_true", help="DRM 카드와 렌더 노드, seatd/logind 필수")
    check.add_argument("--runtime-only", action="store_true", help="사전 빌드용 실행 환경만 확인")
    check.set_defaults(func=cmd_check)

    install = sub.add_parser("install", help="빌드 후 설치")
    install.add_argument("--prefix", default="~/.local")
    install.add_argument("--build-dir", default=str(REPO / "build" / "compositor-install"))
    install.add_argument("--skip-build", action="store_true")
    install.add_argument("--no-native-session", action="store_true", help="native-session 기능 없이 빌드")
    install.add_argument("--compositor-bin")
    install.add_argument("--daemon-bin")
    install.add_argument("--with-default-config", action="store_true",
                         help="(기본 동작과 동일) 설정이 없으면 시작 compositor.toml 작성")
    install.set_defaults(func=cmd_install)

    uninstall = sub.add_parser("uninstall", help="매니페스트에 적힌 파일만 제거")
    uninstall.add_argument("--prefix", default="~/.local")
    uninstall.add_argument("--build-dir", default=str(REPO / "build" / "compositor-install"),
                           help="구버전 설치 파일과 비교할 기존 빌드 디렉터리")
    uninstall.add_argument("--compositor-bin", help="비교할 기존 compositor 빌드 산출물")
    uninstall.add_argument("--daemon-bin", help="비교할 기존 daemon 빌드 산출물")
    uninstall.set_defaults(func=cmd_uninstall)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
