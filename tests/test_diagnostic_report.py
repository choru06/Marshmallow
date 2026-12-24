#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Shareable diagnostic report: redaction rules, read-only collection and safe output."""
import importlib.util
import json
import os
from pathlib import Path
import pwd
import re
import socket
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
STANDALONE = ROOT / "companion-shell/standalone"
sys.dont_write_bytecode = True
sys.path.insert(0, str(STANDALONE))


def load(name):
    spec = importlib.util.spec_from_file_location(name, STANDALONE / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


redaction = load("report_redaction")
report = load("diagnostic_report")


class RedactionTests(unittest.TestCase):
    def redactor(self, **options):
        values = dict(home="/home/alice", user="alice", hostname="alice-laptop.lan")
        values.update(options)
        return redaction.Redactor(**values)

    def test_home_paths_keep_only_marshmallow_locations(self):
        r = self.redactor()
        self.assertEqual(r.text("/home/alice/.local/state/marshmallow/compositor.log"),
                         "~/.local/state/marshmallow/compositor.log")
        self.assertEqual(r.text("open /home/alice/Documents/diary.txt failed"),
                         "open ~/<사용자 경로> failed")
        self.assertEqual(r.text("cwd=/home/alice"), "cwd=~")
        # A longer name sharing the prefix is another user's folder.
        self.assertEqual(r.text("/home/alicebob/x"), "/home/<사용자 경로>")
        self.assertEqual(r.text("/run/media/alice/Passport/a"), "/run/media/<사용자 경로>")
        self.assertEqual(r.counts["home"], 3)

    def test_unsafe_home_values_never_match_every_path(self):
        for home in ("", "/", "relative/home", "/home/"):
            with self.subTest(home=home):
                r = redaction.Redactor(home=home)
                self.assertEqual(r.text("/usr/bin/python3"), "/usr/bin/python3")

    def test_user_and_host_names(self):
        r = self.redactor()
        self.assertEqual(r.text("Alice logged in on alice-laptop and ALICE-LAPTOP.lan"),
                         "<사용자> logged in on <호스트> and <호스트>")
        self.assertEqual(r.text("malice and aliceX stay"), "malice and aliceX stay")
        # Very short or generic names would mangle ordinary words.
        self.assertEqual(redaction.Redactor(user="a", hostname="localhost").text("a localhost"), "a localhost")
        self.assertEqual(redaction.Redactor(user="marshmallow").text("marshmallow-session"), "marshmallow-session")
        kept = redaction.Redactor(hostname="fedora", keep=("fedora",))
        self.assertEqual(kept.text("ID fedora"), "ID fedora")

    def test_window_titles_and_app_ids(self):
        r = self.redactor()
        line = ('\x1b[2m2026-12-12T10:11:12Z\x1b[0m \x1b[34mDEBUG\x1b[0m window mapped '
                'title="Bank - Firefox" app_id="org.mozilla.firefox" x=3')
        self.assertEqual(r.text(line), '2026-12-12T10:11:12Z DEBUG window mapped title="<가림>" app_id="<가림>" x=3')
        self.assertEqual(r.text('title=Some("Diary")'), 'title="<가림>"')
        self.assertEqual(r.text('{"appId": "chat", "title":"x"}'), '{"appId": "<가림>", "title":"<가림>"}')
        self.assertEqual(r.text("wm_class=Steam,"), 'wm_class="<가림>",')

    def test_network_names_and_addresses(self):
        r = self.redactor()
        self.assertEqual(r.text('ssid="Kim Family 5G" bssid=12:34:56:78:9A:bc'),
                         'ssid="<네트워크>" bssid="<네트워크>"')
        self.assertEqual(r.text("con-name: Office"), 'con-name: "<네트워크>"')
        self.assertEqual(r.text("lease 192.168.1.23/24 gw 10.0.0.1 dev aa-bb-cc-dd-ee-ff"),
                         "lease <IP> gw <IP> dev <MAC>")
        self.assertEqual(r.text("addr fe80::1c2:3%wlan0 and 2001:db8:0:0:0:0:0:1 and ::1"),
                         "addr <IP> and <IP> and <IP>")
        # Clock times, Rust paths and kernel versions are not addresses.
        for text in ("10:11:12.345", "smithay::backend::drm::fd::OwnedFd", "6.8.0-45-generic",
                     "999.1.1.1", "Ok(fd::new)"):
            with self.subTest(text=text):
                self.assertEqual(r.text(text), text)

    def test_secrets_and_emails(self):
        r = self.redactor()
        cases = {
            "password=hunter2 next": "password=<비밀값> next",
            "API_KEY: sk-123 x": "API_KEY: <비밀값> x",
            '{"refresh_token": "abc", "Cookie": "a=b"}': '{"refresh_token": <비밀값>, "Cookie": <비밀값>}',
            "Authorization: Bearer abc.def-123": "Authorization: <비밀값>",
            "curl -H bearer abcdefgh12345": "curl -H bearer <비밀값>",
            "https://user:pa55@example.com/x": "https://<비밀값>@example.com/x",
            "jwt eyJhbGciOiJIUzI1.eyJzdWIiOiIxMjM0.SflKxwRJSMeKKF2QT4": "jwt <비밀값>",
            "psk: 12345678": "psk: <비밀값>",
            "mail kim.lee+mm@example.co.kr now": "mail <이메일> now",
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(r.text(text), expected)
        for text in ("keyboard=us", "tokens=3", "monkeys are fine"):
            with self.subTest(text=text):
                self.assertEqual(r.text(text), text)

    def test_secret_options_followed_by_their_value(self):
        r = self.redactor()
        cases = {
            "cmd --password hunter2 --confirm": "cmd --password <비밀값> --confirm",
            "nmcli --token abc.def-123": "nmcli --token <비밀값>",
            "tool --secret 'two words' next": "tool --secret <비밀값> next",
            'tool --client-secret "x y" -v': "tool --client-secret <비밀값> -v",
            "app -password hunter2": "app -password <비밀값>",
            "curl --auth Bearer abcdefgh12345 x": "curl --auth <비밀값> x",
            "--PASSPHRASE\tqwerty": "--PASSPHRASE\t<비밀값>",
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(r.text(text), expected)
        self.assertEqual(r.counts["secret"], len(cases))
        # Options that only name a secret, or are followed by another option, stay.
        for text in ("--password --confirm", "--password-file /tmp/pw", "--keyboard us", "--helper keyring-store rdp",
                     "--confirm yes", "x--token y", "--password=", "pass --token"):
            with self.subTest(text=text):
                self.assertEqual(r.text(text), text)

    def test_value_redacts_nested_keys_and_strings(self):
        r = self.redactor()
        data = {"/home/alice/a": ["alice@example.com", 3, None, {"ssid": "Cafe"}], "ok": True}
        self.assertEqual(r.value(data), {"~/<사용자 경로>": ["<이메일>", 3, None, {"ssid": "Cafe"}], "ok": True})
        self.assertEqual(r.value({"line": 'ssid="Cafe"'}), {"line": 'ssid="<네트워크>"'})
        self.assertEqual([label for label, _ in r.summary()],
                         ["이메일 주소", "Wi-Fi·네트워크 이름", "홈 폴더 경로"])

    def test_control_characters_are_removed(self):
        self.assertEqual(redaction.Redactor().text("a\x00b\x07c\td"), "abc\td")


class CollectionTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="mm-report-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.home = self.root / "home/tester"
        self.state = self.home / ".local/state/marshmallow"
        self.state.mkdir(parents=True)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        compositor = self.bin / "marshmallow-compositor"
        compositor.write_text('#!/bin/sh\n[ "$1" = --version ] && echo "marshmallow-compositor 0.9.1"\n')
        compositor.chmod(0o755)
        now = time.time()
        self.now = now
        failed = str(self.state / "compositor.failed-safe.log")
        (self.state / "session-recovery.json").write_text(json.dumps({
            "version": 1, "normal_failures": [now - 20, now - 10],
            "pending": {"mode": "safe", "kind": "both", "status": "exit 1", "seconds": 2.0,
                        "at": now - 10, "log": failed}}))
        lines = ["filler %d" % index for index in range(5000)] + [
            '\x1b[31mERROR\x1b[0m window mapped title="Bank statement" app_id="org.example.Bank"',
            'wifi ssid="Kim Family 5G" bssid=12:34:56:78:9a:bc ip 192.168.1.23',
            "loading %s/Documents/diary.txt" % self.home,
            "token=abcd1234secret from kim@example.com",
            "``` fence",
        ]
        (self.state / "compositor.log").write_text("\n".join(lines) + "\n")
        (self.state / "compositor.failed-safe.log").write_text("drm: no usable output\n")
        os.mkfifo(self.state / "compositor.log.prev")
        self.environ = {"HOME": str(self.home), "PATH": "%s:%s" % (self.bin, os.environ.get("PATH", "/usr/bin:/bin")),
                        "WAYLAND_DISPLAY": "wayland-secret-name", "XDG_SESSION_TYPE": "wayland",
                        "XDG_CURRENT_DESKTOP": "marshmallow", "SSH_CONNECTION": "10.1.2.3 22 10.1.2.4 22",
                        "LANG": "C.UTF-8"}

    def snapshot(self):
        result = {}
        for path in sorted(self.root.rglob("*")):
            info = path.lstat()
            result[str(path)] = (info.st_mode, info.st_size, info.st_mtime_ns)
        return result

    def test_report_is_redacted_read_only_and_explains_recovery(self):
        before = self.snapshot()
        observed, advice = report.collect(self.environ, data_home=self.root / "data", now=self.now)
        self.assertEqual(self.snapshot(), before, "collecting must not change any file")
        self.assertEqual(observed["product"]["binaries"]["compositor"],
                         {"found": True, "source": "PATH", "version": "marshmallow-compositor 0.9.1"})
        self.assertEqual(observed["startRecovery"]["next"], "safe")
        self.assertEqual(observed["startRecovery"]["pending"]["kind"], "both")
        self.assertTrue(observed["installation"]["available"], observed["installation"])
        self.assertEqual(observed["installation"]["status"]["installation"], "absent")
        self.assertIsNone(observed["logs"]["compositor.log.prev"], "a FIFO is never read")
        self.assertEqual(len(observed["logs"]["compositor.log"]["lines"]), report.LOG_LINES)
        self.assertTrue(any("안전 모드로도 시작하지 못했습니다" in line for line in advice))
        self.assertTrue(any("--reset-recovery" in line for line in advice))
        session = observed["session"]
        self.assertTrue(session["present"]["WAYLAND_DISPLAY"])
        self.assertNotIn("wayland-secret-name", json.dumps(session))
        self.assertEqual(session["sessionType"], "wayland")

        redactor = report.Redactor(home=str(self.home), user="tester", hostname="tester-box")
        text = report.render(observed, advice, redactor, generated="2026-12-12 10:00")
        for secret in ("Bank statement", "org.example.Bank", "Kim Family 5G", "12:34:56:78:9a:bc", "192.168.1.23",
                       "abcd1234secret", "kim@example.com", "diary.txt", str(self.home), "10.1.2.3"):
            with self.subTest(secret=secret):
                self.assertNotIn(secret, text)
        for heading in ("# Marshmallow 문제 보고서", "## 요약: 사용 불가 이유와 복구 방법", "## 1. 제품·버전",
                        "## 6. 시작 복구 기록", "## 9. 로그 끝부분", "### compositor.log"):
            self.assertIn(heading, text)
        self.assertRegex(text, r"자동으로 가린 항목: .*창·앱 제목과 앱 식별자 2건")
        self.assertIn("업로드되지 않았습니다", text)
        self.assertNotIn("\x1b", text)
        # Every machine-readable block parses, and log text cannot close a fence early.
        blocks = re.findall(r"```json\n(.*?)\n```", text, re.DOTALL)
        self.assertEqual(len(blocks), len(report.SECTIONS))
        for block in blocks:
            json.loads(block)
        self.assertEqual(text.count("```text"), 2)

    def test_output_is_private_and_never_overwrites(self):
        target = self.root / "report.md"
        with patch.object(report, "collect", return_value=report.collect(self.environ, self.root / "data", self.now)):
            with patch("sys.stderr"):
                self.assertEqual(report.main(["--output", str(target)], environ=self.environ), 0)
        self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o600)
        content = target.read_text(encoding="utf-8")
        self.assertIn("Marshmallow 문제 보고서", content)
        self.assertNotIn(str(self.home), content)
        target.write_text("keep")
        with patch("sys.stderr"), self.assertRaises(SystemExit) as raised:
            report.main(["--output", str(target)], environ=self.environ)
        self.assertEqual(raised.exception.code, 2)
        self.assertEqual(target.read_text(), "keep")
        link = self.root / "link.md"
        link.symlink_to(self.root / "elsewhere.md")
        with patch("sys.stderr"), self.assertRaises(SystemExit):
            report.main(["--output", str(link)], environ=self.environ)
        self.assertFalse((self.root / "elsewhere.md").exists())
        with self.assertRaises(FileExistsError):
            report.write_new(target, "x")

    def test_commands_are_time_bounded(self):
        started = time.monotonic()
        # A helper left running in the background must not hold the pipes open.
        code, _, error = report.run(["sh", "-c", "sleep 30 & sleep 30"], timeout=0.3)
        self.assertIsNone(code)
        self.assertIn("시간 초과", error)
        self.assertLess(time.monotonic() - started, 3)
        self.assertEqual(report.run([str(self.root / "missing")])[0], None)

    def test_hardware_and_os_facts_are_identifiers_only(self):
        drm = self.root / "drm"
        device = self.root / "devices/pci0000/0000:00:02.0"
        (device / "driver").parent.mkdir(parents=True)
        (self.root / "drivers/i915").mkdir(parents=True)
        (device / "driver").symlink_to(self.root / "drivers/i915")
        (device / "vendor").write_text("0x8086\n")
        (drm / "card1").mkdir(parents=True)
        (drm / "card1/device").symlink_to(device)
        for port, state in (("eDP-1", "connected"), ("HDMI-A-1", "disconnected")):
            (drm / ("card1-" + port)).mkdir()
            (drm / ("card1-" + port) / "status").write_text(state + "\n")
        (drm / "renderD128").mkdir()
        self.assertEqual(report.gpu_devices(drm),
                         [{"card": "card1", "driver": "i915", "vendor": "0x8086", "connected": ["eDP-1"]}])
        release = self.root / "os-release"
        release.write_text('ID=fedora\nVERSION_ID="41"\nPRETTY_NAME="Fedora on Kim\'s laptop"\nVARIANT_ID=$(evil)\n')
        self.assertEqual(report.os_release((release,)), {"ID": "fedora", "VERSION_ID": "41", "VARIANT_ID": "other"})

    def test_laptop_data_home_is_used_when_installed(self):
        self.assertIsNone(report.default_data_home(self.environ))
        laptop = self.home / ".local/share/marshmallow-laptop"
        (laptop / "marshmallow-standalone").mkdir(parents=True)
        self.assertEqual(report.default_data_home(self.environ), laptop)
        installed = self.root / "x/marshmallow-standalone/0.1.0"
        self.assertIsNone(report.default_data_home(self.environ, installed))


@unittest.skipIf(os.geteuid() == 0, "the launchers refuse to report as root")
class EntryPointTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="mm-report-cli-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.home = self.root / "home"
        self.home.mkdir()
        self.env = {key: value for key, value in os.environ.items()
                    if not key.startswith(("XDG_", "MARSHMALLOW_", "WAYLAND", "DBUS"))}
        self.env.update(HOME=str(self.home), PYTHONDONTWRITEBYTECODE="1")

    def check_private_report(self, path):
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        text = path.read_text(encoding="utf-8")
        self.assertIn("## 요약: 사용 불가 이유와 복구 방법", text)
        user = pwd.getpwuid(os.getuid()).pw_name
        if len(user) >= 3 and user not in redaction.GENERIC_USERS:
            self.assertNotIn(user, text.lower().replace("<사용자>", ""))
        self.assertNotIn(str(self.home), text)
        host = socket.gethostname().lower().split(".")[0]
        kept = " ".join(value or "" for value in report.os_release().values()).lower().split()
        if host not in redaction.GENERIC_HOSTS and len(host) >= 3 and host not in kept:
            self.assertNotIn(host, text.lower())
        self.assertEqual(sorted(p.name for p in self.home.iterdir()), [], "nothing is written under HOME")
        return text

    def test_session_launcher_report(self):
        launcher = STANDALONE / "marshmallow-session.sh"
        refused = subprocess.run(["sh", launcher, "--output", self.root / "x.md"], env=self.env,
                                 capture_output=True, text=True, timeout=30)
        self.assertEqual(refused.returncode, 2)
        self.assertIn("--output requires --report", refused.stderr)
        target = self.root / "session report.md"
        result = subprocess.run(["sh", launcher, "--report", "--output", target], env=self.env,
                                capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.check_private_report(target)
        again = subprocess.run(["sh", launcher, "--report", "--output", target], env=self.env,
                               capture_output=True, text=True, timeout=60)
        self.assertEqual(again.returncode, 2)
        self.assertIn("덮어쓰지 않습니다", again.stderr)
        printed = subprocess.run(["sh", launcher, "--report"], env=self.env, capture_output=True, text=True, timeout=60)
        self.assertEqual(printed.returncode, 0, printed.stderr)
        self.assertTrue(printed.stdout.startswith("# Marshmallow 문제 보고서"))

    def test_laptop_report(self):
        target = self.root / "laptop-report.md"
        result = subprocess.run([sys.executable, "-B", ROOT / "laptop.py", "report", "--output", target],
                                env=self.env, capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("업로드하지 않았습니다", result.stderr)
        text = self.check_private_report(target)
        self.assertIn("## 8. 설치 복구 상태", text)
        self.assertFalse(list(ROOT.rglob("companion-shell/standalone/__pycache__")))


if __name__ == "__main__":
    unittest.main()
