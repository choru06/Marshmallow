# SPDX-License-Identifier: MIT
import contextlib
import io
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

from apps.compat import core
from apps.compat.__main__ import main
from apps.compat.catalog import Catalog
from apps.compat.inventory import bounded_query, flatpak_inventory, parse_flatpak_refs, parse_waydroid_status, waydroid_status


class InventoryTests(unittest.TestCase):
    def test_exact_ref(self):
        for scope in ("user", "system"):
            plan = core.make_plan("flatpak-" + scope, "app/org.kde.krita/x86_64/stable",
                                  lookup=lambda _: "/usr/bin/flatpak")
            self.assertEqual(plan.argv, ("/usr/bin/flatpak", "run", "--" + scope,
                                         "app/org.kde.krita/x86_64/stable"))
        for target in ("runtime/org.kde.Platform/x86_64/stable", "org.kde.krita",
                       "app/org.kde.krita/--help/stable", "app/org.kde.krita/x86_64/../other",
                       "app/org.kde.krita/x86_64/stable --command=sh"):
            with self.subTest(target=target), self.assertRaises(core.CompatError):
                core.make_plan("flatpak-user", target, lookup=lambda _: "/usr/bin/flatpak")

    def test_refs_and_source_dedup(self):
        text = "Ref\norg.kde.krita/x86_64/stable\napp/org.kde.krita/x86_64/stable\napp/org.kde.krita/aarch64/beta\nbad\n"
        refs, invalid = parse_flatpak_refs(text)
        self.assertEqual(refs, ["app/org.kde.krita/aarch64/beta", "app/org.kde.krita/x86_64/stable"])
        self.assertEqual(invalid, 1)
        calls = []
        def runner(argv):
            calls.append(argv)
            return "ok", "app/org.kde.krita/x86_64/stable\n"
        result = flatpak_inventory(lambda _: "/usr/bin/flatpak", runner)
        self.assertEqual(result["status"], "snapshot")
        self.assertEqual([a["engine"] for a in result["apps"]], ["flatpak-user", "flatpak-system"])
        self.assertCountEqual(calls, [
            ("/usr/bin/flatpak", "list", "--app", "--user", "--columns=ref:full"),
            ("/usr/bin/flatpak", "list", "--app", "--system", "--columns=ref:full")])

    def test_scope_reads_overlap_and_keep_order(self):
        barrier = threading.Barrier(2)
        system_finished = threading.Event()
        calls = []
        def runner(argv):
            calls.append(argv)
            try:
                barrier.wait(timeout=2)
            except threading.BrokenBarrierError:
                return "timeout", ""
            if "--system" in argv:
                system_finished.set()
                return "ok", "app/org.example.System/x86_64/stable\n"
            if not system_finished.wait(timeout=2):
                return "timeout", ""
            return "ok", "app/org.example.User/x86_64/stable\n"
        result = flatpak_inventory(lambda _: "/usr/bin/flatpak", runner)
        self.assertEqual(result["status"], "snapshot")
        self.assertEqual(list(result["sources"]), ["user", "system"])
        self.assertEqual([app["engine"] for app in result["apps"]], ["flatpak-user", "flatpak-system"])
        self.assertCountEqual(calls, [("/usr/bin/flatpak", "list", "--app", "--" + scope, "--columns=ref:full")
                                      for scope in ("user", "system")])

    def test_failed_scope_keeps_other_scope_results(self):
        for failed in ("user", "system"):
            with self.subTest(failed=failed):
                def runner(argv):
                    if "--" + failed in argv:
                        return "timeout", ""
                    return "ok", "app/org.example.App/x86_64/stable\nbad\n"
                result = flatpak_inventory(lambda _: "/usr/bin/flatpak", runner)
                other = "system" if failed == "user" else "user"
                self.assertEqual(result["status"], "partial-or-unavailable")
                self.assertEqual(result["sources"][failed], {"status": "timeout"})
                self.assertEqual(result["sources"][other], {"status": "partial", "invalid_count": 1})
                self.assertEqual([app["engine"] for app in result["apps"]], ["flatpak-" + other])

    def test_no_spawn_as_root_or_missing_command(self):
        with patch("apps.compat.inventory.os.geteuid", return_value=0), patch("apps.compat.inventory.subprocess.Popen") as spawn:
            result = flatpak_inventory(lambda _: "/usr/bin/flatpak")
            self.assertEqual(result["sources"], {"user": {"status": "root-refused"}, "system": {"status": "root-refused"}})
            self.assertEqual(result["apps"], [])
            spawn.assert_not_called()
        self.assertEqual(flatpak_inventory(lambda _: None)["status"], "command-missing")

    def test_partial_not_empty_success(self):
        result = flatpak_inventory(lambda _: "/usr/bin/flatpak",
                                   lambda argv: ("timeout", "") if "--system" in argv else ("ok", ""))
        self.assertEqual(result["status"], "partial-or-unavailable")
        self.assertEqual(result["sources"]["system"]["status"], "timeout")
        self.assertEqual(flatpak_inventory(lambda _: None)["status"], "command-missing")

    def test_waydroid_state_privacy_and_uncertainty(self):
        result = parse_waydroid_status("Session:\tRUNNING\nContainer: RUNNING\nIP address: private\nSession user: name")
        self.assertEqual(result, {"status": "reported-running", "session": "RUNNING", "container": "RUNNING"})
        for text in ("Session: RUNNING\nContainer: FROZEN", "Session: RUNNING\nContainer: STOPPED", "Session: STOPPED"):
            self.assertEqual(parse_waydroid_status(text)["status"], "not-running-or-frozen")
        for text in ("Session: RUNNING", "Session: RUNNING\nSession: STOPPED", "garbled"):
            self.assertEqual(parse_waydroid_status(text)["status"], "unknown")
        calls = []
        def runner(argv):
            calls.append(argv)
            return "ok", "Session: RUNNING\nContainer: STOPPED"
        self.assertEqual(waydroid_status(lambda _: "/usr/bin/waydroid", runner)["status"], "not-running-or-frozen")
        self.assertEqual(calls, [("/usr/bin/waydroid", "status")])

    def test_catalog_exact_scope_survives_roundtrip(self):
        with tempfile.TemporaryDirectory() as root:
            store = Catalog(Path(root) / "catalog",
                            planner=lambda engine, target, prefix: core.make_plan(engine, target, prefix, lookup=lambda _: sys.executable))
            for engine in ("flatpak-user", "flatpak-system"):
                app = store.add("Krita", engine, "app/org.kde.krita/x86_64/stable")
                self.assertEqual(store.plan(app["id"]).argv[-2:], ("--" + engine.split("-")[1], "app/org.kde.krita/x86_64/stable"))

    def test_bounded_real_query_child(self):
        with patch("apps.compat.inventory.os.geteuid", return_value=1000):
            self.assertEqual(bounded_query((sys.executable, "-c", "print('ok')")), ("ok", "ok\n"))
            self.assertEqual(bounded_query((sys.executable, "-c", "import sys; sys.exit(2)"))[0], "query-failed")
            self.assertEqual(bounded_query((sys.executable, "-c", "print('a'*10000)"), limit=64)[0], "output-limit")
            self.assertEqual(bounded_query((sys.executable, "-c", "import time; time.sleep(4)"), timeout=0.1)[0], "timeout")
            self.assertEqual(bounded_query((sys.executable, "-c", "import os; os.write(1,b'\\xff')"))[0], "invalid-output")

    def test_root_and_cli_do_not_start_apps(self):
        with patch("apps.compat.inventory.os.geteuid", return_value=0), patch("apps.compat.inventory.subprocess.Popen") as spawn:
            self.assertEqual(bounded_query(("/usr/bin/flatpak", "list"))[0], "root-refused")
            spawn.assert_not_called()
        with patch("apps.compat.__main__.flatpak_inventory", return_value={"status": "snapshot", "apps": []}), \
                patch("apps.compat.__main__.execute") as run, contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main(["inventory", "flatpak"]), 0)
            run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
