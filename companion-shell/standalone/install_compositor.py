#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""marshmallow-compositor, marshmallow-daemon, marshmallow-session 설치 도우미.

하위 명령:
  check      빌드·실행 사전 조건 점검 (--json 지원)
  install    빌드(선택) 후 <prefix>/bin 에 설치. sudo 는 절대 자동 실행하지 않습니다.
  uninstall  설치 매니페스트에 적힌 파일만 제거. 사용자 compositor.toml 은 보존합니다.
"""

import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time

sys.dont_write_bytecode = True

REPO = Path(__file__).resolve().parents[2]
VERSION = "0.1.0"
MIN_RUSTC = (1, 80, 1)  # compositor/Cargo.toml 의 rust-version
SHARE_NAME = "marshmallow-compositor"
MANIFEST_NAME = "install-manifest.json"
DESKTOP_NAME = "marshmallow.desktop"
PORTALS_NAME = "marshmallow-portals.conf"
WAYLAND_SESSION_DESKTOP = "/usr/share/wayland-sessions/marshmallow.desktop"

# (표시 이름, pkg-config 모듈)
PKG_CONFIG_LIBS = (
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
        "card": [n for n in names if n.startswith("card")],
        "render": [n for n in names if n.startswith("renderD")],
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


def collect_report():
    build, runtime = [], []
    for name in ("cargo",):
        build.append(item(name, probe_command(name), True))
    present, version, raw = probe_rustc()
    detail = raw or ""
    ok = present and rustc_ok(version)
    if present and version is not None and not ok:
        detail = "%s (최소 %s 필요)" % (raw, ".".join(map(str, MIN_RUSTC)))
    build.append(item("rustc", ok, True, detail))
    build.append(item("pkg-config", probe_command("pkg-config"), True))
    for label, module in PKG_CONFIG_LIBS:
        build.append(item(label, probe_pkg_config(module), True, "pkg-config " + module))

    for name in REQUIRED_COMMANDS:
        runtime.append(item(name, probe_command(name), True))
    for label, candidates in RECOMMENDED_COMMANDS:
        runtime.append(item(label, any(probe_command(c) for c in candidates), False))
    drm = probe_drm()
    runtime.append(item("/dev/dri/card*", bool(drm["card"]), False, ", ".join(drm["card"])))
    runtime.append(item("/dev/dri/renderD*", bool(drm["render"]), False, ", ".join(drm["render"])))
    seat = probe_seat()
    runtime.append(item("seatd/logind", bool(seat), False, ", ".join(seat)))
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


def report_dict():
    build, runtime = collect_report()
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
    report = report_dict()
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

    print("마시멜로 컴포지터 사전 점검 (rustc >= %s)" % report["min_rustc"])
    show("빌드", report["build"])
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


def atomic_write(path, data, mode=None):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix="." + path.name + ".", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        if mode is not None:
            os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def publish_new_config(path, data):
    """Publish a complete starter file only if the name is still absent."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix="." + path.name + ".", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            fd = None  # handle owns it, including exceptional exit
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp, 0o644)
        try:
            # An atomic no-replace publication on the same filesystem.
            # A concurrent creator or even a dangling symlink wins.
            os.link(tmp, path)
        except FileExistsError:
            return False
        return True
    finally:
        if fd is not None:
            os.close(fd)
        os.unlink(tmp)


def copy_executable(src, dst):
    atomic_write(dst, Path(src).read_bytes(), 0o755)


def session_script_text(prefix):
    """설치용 세션의 셸·compositor·daemon 경로를 고정하고 사용자 override는 유지."""
    source = REPO / "companion-shell" / "standalone" / "marshmallow-session.sh"
    text = source.read_text(encoding="utf-8")
    shell_dir = REPO / "companion-shell"
    header = (
        "# --- install_compositor.py 가 추가한 설정 (이미 지정한 값은 유지) ---\n"
        '[ -n "${MARSHMALLOW_SHELL_DIR:-}" ] || MARSHMALLOW_SHELL_DIR=%s\n'
        '[ -n "${MARSHMALLOW_COMPOSITOR_BIN:-}" ] || MARSHMALLOW_COMPOSITOR_BIN=%s\n'
        '[ -n "${MARSHMALLOW_DAEMON:-}" ] || MARSHMALLOW_DAEMON=%s\n'
        "export MARSHMALLOW_SHELL_DIR MARSHMALLOW_COMPOSITOR_BIN MARSHMALLOW_DAEMON\n"
        "# ---------------------------------------------------------------\n"
    ) % (sh_quote(shell_dir.as_posix()),
         sh_quote((Path(prefix) / "bin" / "marshmallow-compositor").as_posix()),
         sh_quote((Path(prefix) / "bin" / "marshmallow-daemon").as_posix()))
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


def desktop_text(prefix):
    exe = (Path(prefix) / "bin" / "marshmallow-session").as_posix()
    comp = (Path(prefix) / "bin" / "marshmallow-compositor").as_posix()
    if any(c in exe for c in " \t"):
        exe = '"%s"' % exe
    return (
        "[Desktop Entry]\n"
        "Name=Marshmallow (Wayland)\n"
        "Comment=Marshmallow standalone Wayland session powered by marshmallow-compositor\n"
        "Exec=%s --native\n"
        "TryExec=%s\n"
        "Type=Application\n"
        "DesktopNames=marshmallow\n"
    ) % (exe, comp)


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
# 비상 키:
#   Super+Shift+E  비상 종료 (세션 즉시 종료)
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
    except (InstallError, OSError) as error:
        print("오류: %s" % error, file=sys.stderr)
        return 1

    bindir = prefix / "bin"
    sharedir = prefix / "share" / SHARE_NAME
    installed = []
    try:
        copy_executable(compositor, bindir / "marshmallow-compositor")
        installed.append(bindir / "marshmallow-compositor")
        copy_executable(daemon, bindir / "marshmallow-daemon")
        installed.append(bindir / "marshmallow-daemon")
        atomic_write(bindir / "marshmallow-session", session_text.encode("utf-8"), 0o755)
        installed.append(bindir / "marshmallow-session")
        atomic_write(bindir / "marshmallow-msg", msg_script_text(prefix).encode("utf-8"), 0o755)
        installed.append(bindir / "marshmallow-msg")
        atomic_write(sharedir / DESKTOP_NAME, desktop_text(prefix).encode("utf-8"), 0o644)
        installed.append(sharedir / DESKTOP_NAME)
        atomic_write(sharedir / PORTALS_NAME, PORTALS_CONFIG.encode("utf-8"), 0o644)
        installed.append(sharedir / PORTALS_NAME)
        manifest = {
            "version": VERSION,
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "prefix": str(prefix),
            "files": [str(p) for p in installed],
        }
        atomic_write(sharedir / MANIFEST_NAME,
                     (json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8"), 0o644)
    except OSError as error:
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
    if portal_user.exists():
        portal_note = "기존 포털 설정 유지: %s" % portal_user
    else:
        try:
            atomic_write(portal_user, PORTALS_CONFIG.encode("utf-8"), 0o644)
            portal_note = "포털 설정 생성: %s" % portal_user
        except OSError as error:
            portal_note = "포털 설정을 만들지 못했습니다 (%s): %s" % (portal_user, error)

    session = (prefix / "bin" / "marshmallow-session").as_posix()
    desktop = (sharedir / DESKTOP_NAME).as_posix()
    print("\n설치 완료: %s" % prefix)
    for path in installed:
        print("  " + str(path))
    print("  " + str(sharedir / MANIFEST_NAME))
    print(config_note)
    print(portal_note)
    if str(bindir) not in os.environ.get("PATH", "").split(os.pathsep):
        print("\n참고: %s 가 PATH 에 없습니다. 전체 경로로 실행하거나 PATH 에 추가하세요." % bindir)
    print("\n다음 단계:")
    print("  1. 안전한 중첩 창 테스트:")
    print("       %s --nested" % session)
    print("  2. 실기기 TTY 테스트: Ctrl+Alt+F3 로그인 후")
    print("       %s --native --allow-active-takeover" % session)
    print("     (비상 종료: Super+Shift+E)")
    print("  3. 로그인 매니저(SDDM/GDM/greetd) 등록 - 자동 실행하지 않습니다. 직접 실행하세요:")
    print("       sudo install -Dm644 %s %s" % (desktop, WAYLAND_SESSION_DESKTOP))
    return 0


# --------------------------------------------------------------------------
# 제거
# --------------------------------------------------------------------------

def inside(path, root):
    try:
        Path(path).relative_to(root)
        return True
    except ValueError:
        return False


def open_install_dir(stack, name, parent=None, optional=False):
    try:
        fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC,
                     dir_fd=parent)
    except FileNotFoundError:
        if optional:
            return None
        raise
    stack.callback(os.close, fd)
    return fd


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


def uninstall_targets(prefix, manifest):
    allowed = {Path("bin") / name for name in
               ("marshmallow-compositor", "marshmallow-daemon", "marshmallow-session", "marshmallow-msg")}
    allowed.add(Path("share") / SHARE_NAME / DESKTOP_NAME)
    allowed.add(Path("share") / SHARE_NAME / PORTALS_NAME)
    if not isinstance(manifest, dict) or manifest.get("prefix") != str(prefix):
        raise ValueError("설치 prefix 불일치")
    entries = manifest.get("files")
    if not isinstance(entries, list) or len(entries) != len(allowed) or not all(isinstance(e, str) for e in entries):
        # Also reject paths outside prefix before reporting count mismatch.
        if isinstance(entries, list):
            for entry in entries:
                if isinstance(entry, str):
                    raw = Path(entry)
                    candidate = raw if raw.is_absolute() else prefix / raw
                    if ".." in raw.parts or not inside(candidate, prefix):
                        raise ValueError("prefix 밖의 경로: " + entry)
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
    return targets


def target_identity(directory, name):
    if directory is None:
        return None
    try:
        metadata = os.stat(name, dir_fd=directory, follow_symlinks=False)
    except FileNotFoundError:
        return None
    if not (stat.S_ISREG(metadata.st_mode) or stat.S_ISLNK(metadata.st_mode)):
        raise ValueError("일반 파일 또는 링크가 아닌 설치 대상: " + name)
    return (metadata.st_dev, metadata.st_ino, stat.S_IFMT(metadata.st_mode))


def cmd_uninstall(args):
    prefix = Path(args.prefix).expanduser().resolve()
    manifest_path = prefix / "share" / SHARE_NAME / MANIFEST_NAME
    removed = 0
    try:
        with ExitStack() as stack:
            root = open_install_dir(stack, prefix)
            share = open_install_dir(stack, "share", root)
            manifest_dir = open_install_dir(stack, SHARE_NAME, share)
            manifest = read_install_manifest(manifest_dir)
            targets = uninstall_targets(prefix, manifest)
            bin_dir = open_install_dir(stack, "bin", root, optional=True)
            # Validate every name and inode type before deleting anything.
            approved = []
            for target in targets:
                directory = bin_dir if target.parts[0] == "bin" else manifest_dir
                approved.append((target, directory, target_identity(directory, target.name)))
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
    if os.path.exists(WAYLAND_SESSION_DESKTOP):
        print("참고: %s 는 직접 설치한 파일이라 남아 있습니다. 필요하면 직접 삭제하세요:" % WAYLAND_SESSION_DESKTOP)
        print("       sudo rm %s" % WAYLAND_SESSION_DESKTOP)
    else:
        print("로그인 매니저에 %s 를 직접 등록했다면 그 파일은 별도로 삭제해야 합니다." % WAYLAND_SESSION_DESKTOP)
    return 0



def build_parser():
    parser = argparse.ArgumentParser(prog="install_compositor.py",
                                     description="marshmallow-compositor 빌드/설치/제거 도우미")
    sub = parser.add_subparsers(dest="command", required=True)

    check = sub.add_parser("check", help="사전 조건 점검")
    check.add_argument("--json", action="store_true", help="JSON 으로 출력")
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
    uninstall.set_defaults(func=cmd_uninstall)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
