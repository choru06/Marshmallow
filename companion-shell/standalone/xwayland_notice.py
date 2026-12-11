#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Tell the user that X11-only apps cannot open because xwayland-satellite is missing.

The Marshmallow session launchers export ``MARSHMALLOW_XWAYLAND_MISSING=1``
when XWayland support was requested but ``xwayland-satellite`` is not on
PATH. ``standalone/start.sh --run`` then starts this helper in the
background. It writes one warning line to the session log, waits until the
shell's notification service owns ``org.freedesktop.Notifications`` and posts
a single desktop notification with an install command for this distribution.

It only asks the bus whether the name has an owner (``NameHasOwner`` never
activates a service), never installs anything and never blocks the shell.
"""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import time

NOTIFICATIONS = "org.freedesktop.Notifications"
NOTIFICATIONS_PATH = "/org/freedesktop/Notifications"
BUS = "org.freedesktop.DBus"
BUS_PATH = "/org/freedesktop/DBus"
APP_NAME = "Marshmallow"
ICON = "dialog-warning"
DEFAULT_WAIT = 90.0
MAX_WAIT = 600.0
POLL_INTERVAL = 1.0
BUSCTL_TIMEOUT = 5
PACKAGE = "xwayland-satellite"
INSTALL_COMMANDS = {
    "arch": "sudo pacman -S --needed " + PACKAGE,
    "fedora": "sudo dnf install " + PACKAGE,
    "debian": "sudo apt install " + PACKAGE,
    "suse": "sudo zypper install " + PACKAGE,
}
# ID / ID_LIKE tokens from os-release(5) mapped to the command family above.
FAMILIES = (
    ("arch", ("arch", "archlinux", "manjaro", "endeavouros", "cachyos", "garuda")),
    ("fedora", ("fedora", "rhel", "centos", "nobara", "ultramarine")),
    ("debian", ("debian", "ubuntu", "linuxmint", "pop", "elementary", "zorin")),
    ("suse", ("opensuse", "suse", "opensuse-tumbleweed", "opensuse-leap", "sles")),
)
SUMMARY = "X11 앱을 열 수 없어요"
LOG_LINE = ("marshmallow: xwayland-satellite not found; X11-only apps will not open. "
            "Install the xwayland-satellite package and log in again. "
            "(xwayland-satellite가 없어 X11 전용 앱이 열리지 않습니다.)")


def parse_os_release(text):
    """Key/value pairs of an os-release file; quotes removed, unknown lines ignored."""
    values = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[key.strip()] = value
    return values


def distro_family(os_release_text):
    """``arch``/``fedora``/``debian``/``suse`` for a known distribution, else ``None``.

    ``ID`` wins over ``ID_LIKE`` so a derivative that names its own family
    first (for example Ubuntu, ``ID_LIKE=debian``) maps by its own ID.
    """
    values = parse_os_release(os_release_text)
    candidates = [values.get("ID", "").lower()]
    candidates.extend(values.get("ID_LIKE", "").lower().split())
    for token in candidates:
        if not token:
            continue
        for family, names in FAMILIES:
            if token in names:
                return family
    return None


def read_os_release(paths=(Path("/etc/os-release"), Path("/usr/lib/os-release"))):
    for path in paths:
        try:
            return path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
    return ""


def notice_body(family):
    lines = ["xwayland-satellite가 설치되어 있지 않아서 X11 전용 앱이 열리지 않아요.",
             "설치한 뒤 세션에 다시 로그인하면 X11 앱을 쓸 수 있어요."]
    command = INSTALL_COMMANDS.get(family)
    if command:
        lines.append("설치 명령: " + command)
    else:
        lines.append("배포판의 패키지 관리자에서 xwayland-satellite를 설치하세요.")
    return "\n".join(lines)


def owner_argv():
    return ["busctl", "--user", "--timeout=%d" % BUSCTL_TIMEOUT, "call", BUS, BUS_PATH, BUS,
            "NameHasOwner", "s", NOTIFICATIONS]


def notify_argv(summary, body):
    # Notify(app_name s, replaces_id u, app_icon s, summary s, body s,
    #        actions as, hints a{sv}, expire_timeout i); urgency 1 = normal.
    return ["busctl", "--user", "--timeout=%d" % BUSCTL_TIMEOUT, "call", NOTIFICATIONS,
            NOTIFICATIONS_PATH, NOTIFICATIONS, "Notify", "susssasa{sv}i",
            APP_NAME, "0", ICON, summary, body, "0", "1", "urgency", "y", "1", "-1"]


def run_busctl(argv, run):
    try:
        result = run(argv, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                     timeout=BUSCTL_TIMEOUT + 5)
    except FileNotFoundError:
        return None
    except (OSError, subprocess.SubprocessError):
        return ""
    if result.returncode != 0:
        return ""
    return result.stdout.strip()


def wait_for_notifications(run, sleep, clock, wait):
    """True once the notification service has an owner; False on timeout or without busctl."""
    deadline = clock() + wait
    while True:
        reply = run_busctl(owner_argv(), run)
        if reply is None:
            return False
        if reply == "b true":
            return True
        if clock() >= deadline:
            return False
        sleep(POLL_INTERVAL)


def clamp_wait(value):
    if value != value:  # NaN
        return DEFAULT_WAIT
    return max(0.0, min(MAX_WAIT, value))


def main(argv=None, run=subprocess.run, sleep=time.sleep, clock=time.monotonic,
         os_release=None, stderr=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--wait", type=float, default=DEFAULT_WAIT,
                        help="seconds to wait for the notification service (0-600)")
    parser.add_argument("--dry-run", action="store_true",
                        help="print the notification as JSON without using the bus")
    args = parser.parse_args(argv)
    stderr = stderr or sys.stderr
    text = read_os_release() if os_release is None else os_release
    family = distro_family(text)
    body = notice_body(family)
    if args.dry_run:
        print(json.dumps({"family": family, "summary": SUMMARY, "body": body,
                          "argv": notify_argv(SUMMARY, body)}, ensure_ascii=False))
        return 0
    print(LOG_LINE, file=stderr, flush=True)
    if not wait_for_notifications(run, sleep, clock, clamp_wait(args.wait)):
        print("marshmallow: notification service unavailable; X11 notice only logged.",
              file=stderr, flush=True)
        return 1
    if run_busctl(notify_argv(SUMMARY, body), run) in (None, ""):
        print("marshmallow: could not post the X11 notice.", file=stderr, flush=True)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
