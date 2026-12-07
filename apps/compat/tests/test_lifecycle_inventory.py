# SPDX-License-Identifier: MIT
import contextlib
import fcntl
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from apps.compat.__main__ import main
from apps.compat.core import CompatError
from apps.compat.inventory import android_inventory, bounded_query, parse_android_apps
from apps.compat.prefixes import PrefixManager

RUNNING = "Session: RUNNING\nContainer: RUNNING\n"
FROZEN = "Session: RUNNING\nContainer: FROZEN\n"
RECORD = "Name: 한글 앱\npackageName: com.example.app\ncategories:\n\tandroid.intent.category.LAUNCHER\n"


class AndroidInventoryTests(unittest.TestCase):
    def test_valid_records_and_id_not_name(self):
        apps, invalid = parse_android_apps(RECORD + RECORD + "Name: Other\npackageName: com.other.app\ncategories:\n")
        self.assertEqual(invalid, 0)
        self.assertEqual(len(apps), 2)
        self.assertIn({"name": "한글 앱", "engine": "android", "app_id": "com.example.app", "target": "com.example.app"}, apps)

    def test_conflicts_and_malformed(self):
        for raw in ("Name: App\npackageName: --help\ncategories:\n",
                    "Name: App\npackageName: com.example.app\npackageName: com.bad.app\ncategories:\n",
                    "Name: A\u202epp\npackageName: com.example.app\ncategories:\n",
                    "Name: App\npackageName: com.example.app\n",
                    RECORD + RECORD.replace("한글 앱", "conflict")):
            with self.subTest(raw=raw):
                apps, invalid = parse_android_apps(raw)
                self.assertEqual(apps, [])
                self.assertGreater(invalid, 0)

    def test_stopped_or_frozen_never_lists(self):
        for raw in (FROZEN, "Session: STOPPED", "Session: RUNNING"):
            calls = []
            def runner(argv):
                calls.append(argv)
                return "ok", raw
            result = android_inventory(lambda _: "/usr/bin/waydroid", runner)
            self.assertEqual(result["status"], "session-not-confirmed-running")
            self.assertEqual(calls, [("/usr/bin/waydroid", "status")])

    def test_running_snapshot(self):
        calls = []
        def runner(argv):
            calls.append(argv)
            return "ok", RECORD if argv[-1] == "list" else RUNNING
        result = android_inventory(lambda _: "/usr/bin/waydroid", runner)
        self.assertEqual(result["status"], "reported-apps")
        self.assertEqual(result["apps"][0]["target"], "com.example.app")
        self.assertEqual(calls, [("/usr/bin/waydroid", "status"), ("/usr/bin/waydroid", "app", "list"),
                                 ("/usr/bin/waydroid", "status")])

    def test_state_change_discards_and_empty_is_unknown(self):
        outputs = iter([("ok", RUNNING), ("ok", RECORD), ("ok", FROZEN)])
        result = android_inventory(lambda _: "/usr/bin/waydroid", lambda _: next(outputs))
        self.assertEqual(result["status"], "session-changed-or-unknown")
        self.assertEqual(result["apps"], [])
        outputs = iter([("ok", RUNNING), ("ok", ""), ("ok", RUNNING)])
        self.assertEqual(android_inventory(lambda _: "/usr/bin/waydroid", lambda _: next(outputs))["status"],
                         "empty-or-unavailable")

    def test_failure_and_missing_engine(self):
        outputs = iter([("ok", RUNNING), ("timeout", "")])
        self.assertEqual(android_inventory(lambda _: "/usr/bin/waydroid", lambda _: next(outputs))["status"], "timeout")
        self.assertEqual(android_inventory(lambda _: None)["status"], "command-missing")

    def test_cli_no_execute(self):
        with patch("apps.compat.__main__.android_inventory", return_value={"status": "empty-or-unavailable", "apps": []}), \
                patch("apps.compat.__main__.execute") as execute, contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main(["inventory", "android-apps"]), 0)
            execute.assert_not_called()


class WineWaitTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        self.root = self.base / "prefixes"
        self.binary = self.base / "wineserver"
        self.binary.write_bytes(b"mock")
        self.binary.chmod(0o700)
        self.manager = PrefixManager(self.root, lookup=lambda _: str(self.binary))
        with patch("apps.compat.prefixes.os.geteuid", return_value=1000):
            self.manager.create("work")
        self.path = self.root / "work"

    def layout(self):
        (self.path / "drive_c").mkdir()
        (self.path / "system.reg").write_text("test")
        (self.path / "user.reg").write_text("test")

    def wait(self, seconds=4, runner=None):
        with patch("apps.compat.prefixes.os.geteuid", return_value=1000):
            return self.manager.wait("work", seconds, runner or (lambda *a, **k: ("ok", "")))

    def test_no_layout_no_query(self):
        result = self.wait(runner=lambda *a, **k: self.fail("must not spawn"))
        self.assertEqual(result["status"], "layout-not-confirmed")

    def test_wait_scoped_env_and_not_backup_proof(self):
        self.layout()
        calls = []
        def runner(argv, **kwargs):
            calls.append((argv, kwargs))
            return "ok", ""
        with patch.dict(os.environ, {"WINEPREFIX": "/wrong", "WINESERVER": "/wrong", "WINEARCH": "win32"}):
            result = self.wait(3, runner)
        self.assertEqual(result["status"], "wait-returned")
        self.assertFalse(result["safe_to_backup"])
        argv, kw = calls[0]
        self.assertEqual(argv, (str(self.binary), "--wait"))
        self.assertEqual(kw["timeout"], 3)
        self.assertEqual(kw["env"]["WINEPREFIX"], str(self.path))
        self.assertNotIn("WINESERVER", kw["env"])
        self.assertNotIn("WINEARCH", kw["env"])

    def test_lock_busy_no_query(self):
        self.layout()
        with self.manager.open_root() as root_fd, self.manager.open_prefix(root_fd, "work") as fd:
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
            result = self.wait(runner=lambda *a, **k: self.fail("must not spawn"))
            self.assertEqual(result["status"], "managed-invocation-active")

    def test_timeout_and_invalid_input(self):
        self.layout()
        self.assertEqual(self.wait(runner=lambda *a, **k: ("timeout", ""))["status"], "timeout")
        for seconds in (0, 31, True, 1.5):
            with self.assertRaises(CompatError):
                self.wait(seconds)

    def test_replacement_during_wait_rejected(self):
        self.layout()
        def runner(*a, **kw):
            self.binary.write_bytes(b"changed")
            return "ok", ""
        with self.assertRaises(CompatError):
            self.wait(runner=runner)

    def test_root_refused(self):
        with patch("apps.compat.prefixes.os.geteuid", return_value=0):
            with self.assertRaises(CompatError):
                self.manager.wait("work")

    def test_bounded_query_custom_environment(self):
        with patch("apps.compat.inventory.os.geteuid", return_value=1000):
            result = bounded_query((sys.executable, "-c", "import os; print(os.environ['WINEPREFIX'])"),
                                   env={"WINEPREFIX": "/chosen"})
        self.assertEqual(result, ("ok", "/chosen\n"))

    def test_cli_wait(self):
        with patch("apps.compat.__main__.PrefixManager") as manager, contextlib.redirect_stdout(io.StringIO()) as out:
            manager.return_value.wait.return_value = {"status": "timeout"}
            self.assertEqual(main(["prefix", "wait", "work", "--seconds", "3"]), 0)
            manager.return_value.wait.assert_called_once_with("work", 3)
            self.assertEqual(json.loads(out.getvalue()), {"status": "timeout"})


if __name__ == "__main__":
    unittest.main()
