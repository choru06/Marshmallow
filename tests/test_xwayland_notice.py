#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Missing xwayland-satellite notice: distro hints, bus handling and the start.sh hook."""
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
STANDALONE = ROOT / "companion-shell/standalone"
spec = importlib.util.spec_from_file_location("xwayland_notice", STANDALONE / "xwayland_notice.py")
notice = importlib.util.module_from_spec(spec)
spec.loader.exec_module(notice)
POSIX = os.name == "posix" and shutil.which("sh") is not None

ARCH = 'NAME="Arch Linux"\nID=arch\n'
UBUNTU = 'NAME="Ubuntu"\nID=ubuntu\nID_LIKE=debian\n'
MINT = 'ID=linuxmint\nID_LIKE="ubuntu debian"\n'
FEDORA = 'ID=fedora\nVERSION_ID=43\n'
TUMBLEWEED = 'ID="opensuse-tumbleweed"\nID_LIKE="opensuse suse"\n'
ENDEAVOUR = "# comment\nID=endeavouros\nID_LIKE=arch\n"
UNKNOWN = "ID=nixos\n"


class Result:
    def __init__(self, returncode=0, stdout=""):
        self.returncode = returncode
        self.stdout = stdout


class FakeBus:
    """Records busctl calls; the notification service appears after ``owner_after`` checks."""

    def __init__(self, owner_after=0, missing=False, notify_code=0):
        self.calls = []
        self.owner_after = owner_after
        self.missing = missing
        self.notify_code = notify_code
        self.now = 0.0
        self.sleeps = 0

    def run(self, argv, **kwargs):
        self.calls.append(list(argv))
        assert kwargs.get("stdin") == subprocess.DEVNULL
        assert kwargs.get("timeout")
        if self.missing:
            raise FileNotFoundError("busctl")
        if "NameHasOwner" in argv:
            checks = sum(1 for call in self.calls if "NameHasOwner" in call)
            return Result(0, "b true\n" if checks > self.owner_after else "b false\n")
        if "Notify" in argv:
            return Result(self.notify_code, "u 7\n" if self.notify_code == 0 else "")
        raise AssertionError(argv)

    def sleep(self, seconds):
        self.sleeps += 1
        self.now += seconds

    def clock(self):
        return self.now

    def notifies(self):
        return [call for call in self.calls if "Notify" in call]


def run_main(bus, *args, os_release=ARCH):
    err = io.StringIO()
    code = notice.main(list(args), run=bus.run, sleep=bus.sleep, clock=bus.clock,
                       os_release=os_release, stderr=err)
    return code, err.getvalue()


class DistroTests(unittest.TestCase):
    def test_families_from_id_and_id_like(self):
        for text, family in ((ARCH, "arch"), (UBUNTU, "debian"), (MINT, "debian"), (FEDORA, "fedora"),
                             (TUMBLEWEED, "suse"), (ENDEAVOUR, "arch"), (UNKNOWN, None), ("", None),
                             ("garbage without equals\n", None)):
            with self.subTest(text=text):
                self.assertEqual(notice.distro_family(text), family)

    def test_body_names_one_install_command_or_a_generic_hint(self):
        for family, command in (("arch", "sudo pacman -S --needed xwayland-satellite"),
                                ("fedora", "sudo dnf install xwayland-satellite"),
                                ("debian", "sudo apt install xwayland-satellite"),
                                ("suse", "sudo zypper install xwayland-satellite")):
            body = notice.notice_body(family)
            self.assertIn("X11 전용 앱이 열리지 않아요", body)
            self.assertIn("다시 로그인", body)
            self.assertIn("설치 명령: " + command, body)
            for other in notice.INSTALL_COMMANDS.values():
                if other != command:
                    self.assertNotIn(other, body)
        generic = notice.notice_body(None)
        self.assertIn("패키지 관리자에서 xwayland-satellite를 설치", generic)
        self.assertNotIn("sudo", generic)
        # Notification servers may parse simple markup; keep the text plain.
        for family in (None, *notice.INSTALL_COMMANDS):
            self.assertFalse(set("<>&") & set(notice.notice_body(family)))

    def test_notify_argv_matches_the_freedesktop_signature(self):
        argv = notice.notify_argv("요약", "본문")
        signature = argv.index("susssasa{sv}i")
        self.assertEqual(argv[:signature], ["busctl", "--user", "--timeout=5", "call", notice.NOTIFICATIONS,
                                            notice.NOTIFICATIONS_PATH, notice.NOTIFICATIONS, "Notify"])
        # app, replaces_id, icon, summary, body, 0 actions, 1 hint (urgency byte), timeout.
        self.assertEqual(argv[signature + 1:], ["Marshmallow", "0", "dialog-warning", "요약", "본문",
                                                "0", "1", "urgency", "y", "1", "-1"])
        owner = notice.owner_argv()
        self.assertEqual(owner[-3:], ["NameHasOwner", "s", "org.freedesktop.Notifications"])
        self.assertNotIn("StartServiceByName", owner)

    def test_wait_is_clamped(self):
        self.assertEqual(notice.clamp_wait(-5), 0.0)
        self.assertEqual(notice.clamp_wait(10_000), notice.MAX_WAIT)
        self.assertEqual(notice.clamp_wait(float("nan")), notice.DEFAULT_WAIT)


class MainTests(unittest.TestCase):
    def test_posts_once_after_the_service_appears(self):
        bus = FakeBus(owner_after=3)
        code, err = run_main(bus, "--wait", "30", os_release=FEDORA)
        self.assertEqual(code, 0, err)
        self.assertIn("xwayland-satellite not found", err)
        self.assertEqual(bus.sleeps, 3)
        notifies = bus.notifies()
        self.assertEqual(len(notifies), 1)
        self.assertIn(notice.SUMMARY, notifies[0])
        self.assertIn("설치 명령: sudo dnf install xwayland-satellite", notifies[0][-7])

    def test_gives_up_at_the_deadline_without_posting(self):
        bus = FakeBus(owner_after=10_000)
        code, err = run_main(bus, "--wait", "5")
        self.assertEqual(code, 1)
        self.assertEqual(bus.notifies(), [])
        self.assertLessEqual(bus.now, 5 + notice.POLL_INTERVAL)
        self.assertIn("notification service unavailable", err)

    def test_missing_busctl_only_logs(self):
        bus = FakeBus(missing=True)
        code, err = run_main(bus)
        self.assertEqual(code, 1)
        self.assertEqual(bus.sleeps, 0)
        self.assertIn("xwayland-satellite not found", err)

    def test_failed_notify_is_reported(self):
        bus = FakeBus(notify_code=1)
        code, err = run_main(bus, "--wait", "0")
        self.assertEqual(code, 1)
        self.assertEqual(len(bus.notifies()), 1)
        self.assertIn("could not post", err)

    def test_dry_run_never_touches_the_bus(self):
        bus = FakeBus()
        out = io.StringIO()
        sys_stdout = sys.stdout
        sys.stdout = out
        try:
            code, err = run_main(bus, "--dry-run", os_release=UBUNTU)
        finally:
            sys.stdout = sys_stdout
        self.assertEqual(code, 0)
        self.assertEqual(bus.calls, [])
        self.assertEqual(err, "")
        data = json.loads(out.getvalue())
        self.assertEqual(data["family"], "debian")
        self.assertEqual(data["argv"], notice.notify_argv(data["summary"], data["body"]))


@unittest.skipUnless(POSIX, "start.sh is POSIX sh")
class StartHookTests(unittest.TestCase):
    """standalone/start.sh --run starts the notice in the background only when asked."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.shell = self.root / "companion-shell"
        standalone = self.shell / "standalone"
        standalone.mkdir(parents=True)
        for name in ("start.sh", "session_start_guard.py", "xwayland_notice.py"):
            shutil.copy2(STANDALONE / name, standalone / name)
        self.runtime = self.root / "runtime"
        self.runtime.mkdir(mode=0o700)
        sock = socket.socket(socket.AF_UNIX)
        self.addCleanup(sock.close)
        sock.bind(str(self.runtime / "wayland-0"))
        self.bin = self.root / "bin"
        self.bin.mkdir()
        for name in ("sh", "dirname", "tr", "cat"):
            (self.bin / name).symlink_to(shutil.which(name))
        (self.bin / "python3").symlink_to(sys.executable)
        for name in ("qs", "marshmallow-daemon"):
            self.executable(self.bin / name, "exit 0\n")
        self.calls = self.root / "busctl-calls"
        # NameHasOwner answers true; Notify records its argv, one per line.
        self.executable(self.bin / "busctl", 'case " $* " in\n'
                        '  *" NameHasOwner "*) echo "b true" ;;\n'
                        '  *" Notify "*) printf "%s\\n" "$@" > ' + str(self.calls) + '.tmp; '
                        'mv ' + str(self.calls) + '.tmp ' + str(self.calls) + '; echo "u 1" ;;\n'
                        '  *) exit 1 ;;\nesac\n')
        (self.bin / "mv").symlink_to(shutil.which("mv"))
        self.child = self.root / "child-env"
        self.executable(self.shell / "start.sh",
                        'printf "%s\\n" "${MARSHMALLOW_XWAYLAND_MISSING-unset}" > ' + str(self.child) + "\nexit 0\n")
        self.env = {"PATH": str(self.bin), "XDG_RUNTIME_DIR": str(self.runtime), "WAYLAND_DISPLAY": "wayland-0",
                    "MARSHMALLOW_COMPOSITOR": "marshmallow", "HOME": str(self.root),
                    "XDG_STATE_HOME": str(self.root / "state")}

    def executable(self, path, text):
        path.write_text("#!/bin/sh\n" + text)
        path.chmod(0o755)

    def launch(self, mode, **env):
        return subprocess.run(["/bin/sh", str(self.shell / "standalone/start.sh"), mode],
                              env={**self.env, **env}, capture_output=True, text=True, timeout=10)

    def wait_for_calls(self, seconds=10):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if self.calls.exists():
                return self.calls.read_text().splitlines()
            time.sleep(0.05)
        return None

    def test_missing_satellite_posts_notice_and_hides_the_flag_from_the_shell(self):
        result = self.launch("--run", MARSHMALLOW_XWAYLAND_MISSING="1")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.child.read_text().strip(), "unset")
        calls = self.wait_for_calls()
        self.assertIsNotNone(calls, "the background notice never called Notify")
        self.assertIn("Notify", calls)
        self.assertIn(notice.SUMMARY, calls)

    def test_no_notice_without_the_flag_or_on_retry(self):
        for mode, env in (("--run", {}), ("--run", {"MARSHMALLOW_XWAYLAND_MISSING": "0"}),
                          ("--retry", {"MARSHMALLOW_XWAYLAND_MISSING": "1"})):
            with self.subTest(mode=mode, env=env):
                result = self.launch(mode, **env)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(self.child.read_text().strip(), "unset")
        time.sleep(0.5)
        self.assertFalse(self.calls.exists())

    def test_missing_helper_file_does_not_block_the_shell(self):
        (self.shell / "standalone/xwayland_notice.py").unlink()
        result = self.launch("--run", MARSHMALLOW_XWAYLAND_MISSING="1")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.child.read_text().strip(), "unset")


if __name__ == "__main__":
    unittest.main()
