# SPDX-License-Identifier: MIT
import contextlib
from dataclasses import replace
import io
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from apps.compat import scopes
from apps.compat.core import CompatError, guarded_plan


UNIT = "mallow-compat-" + "a" * 32 + ".scope"
MEMBERSHIP = "/user.slice/user-1000.slice/user@1000.service/app.slice/" + UNIT
GEN = "b" * 32
APP = "c" * 32


def output(**changes):
    fields = {"Id": UNIT, "LoadState": "loaded", "ActiveState": "active",
              "SubState": "running", "Transient": "yes", "ControlGroup": MEMBERSHIP,
              "InvocationID": GEN, "MemoryCurrent": "1024", "MemoryPeak": "2048",
              "CPUUsageNSec": "100", "TasksCurrent": "2"}
    fields.update(changes)
    return "\n".join(k + "=" + v for k, v in fields.items()) + "\n"


class ScopeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.binary = self.base / "App.AppImage"
        self.binary.write_bytes(b"mock")
        self.binary.chmod(0o700)
        self.plan = guarded_plan("appimage", "launch", (str(self.binary),))
        self.store = Mock()
        self.store.plan.return_value = self.plan
        self.addCleanup(patch.stopall)
        patch("apps.compat.scopes.require_user").start()

    def sample(self, **kw):
        return scopes.parse_scope(output(**kw), UNIT, MEMBERSHIP)

    def test_scope_properties_and_unavailable(self):
        result = self.sample(MemoryPeak="[not set]", TasksCurrent=str(2**64 - 1))
        self.assertEqual(result["generation"], GEN)
        self.assertEqual(result["counters"]["memory_current_bytes"], 1024)
        self.assertIsNone(result["counters"]["memory_peak_bytes"])
        self.assertIsNone(result["counters"]["tasks_current"])
        self.assertIsNone(scopes.counter("-1"))
        self.assertIsNone(scopes.counter(str(2**64)))

    def test_scope_refuses_mismatches_and_duplicates(self):
        for fields in ({"Id": "other.scope"}, {"Transient": "no"}, {"ActiveState": "inactive"},
                       {"SubState": "dead"}, {"ControlGroup": "/other/" + UNIT},
                       {"InvocationID": "0" * 32}, {"InvocationID": ""}):
            self.assertIsNone(self.sample(**fields))
        self.assertIsNone(scopes.parse_scope(output() + "Id=" + UNIT + "\n", UNIT, MEMBERSHIP))
        self.assertIsNone(scopes.parse_scope(output(), UNIT, "/different/" + UNIT))
        self.assertIsNone(scopes.parse_scope(output(), UNIT, MEMBERSHIP + "/subgroup"))

    def test_membership_bounded_and_safe(self):
        path = self.base / "cgroup"
        for raw in ("0::/a/../b\n", "0::/a\n0::/b\n", "1:cpu:/a\n", "0::/a//b\n",
                    "0::/a\\b\n", "0::/" + "a" * 4097):
            path.write_text(raw)
            self.assertIsNone(scopes.read_membership(path))
        path.write_text("0::" + MEMBERSHIP + "\n")
        self.assertEqual(scopes.read_membership(path), MEMBERSHIP)
        path.unlink()
        os.mkfifo(path)
        self.assertIsNone(scopes.read_membership(path))

    def test_observation_checks_membership_before_and_after(self):
        runner = Mock(return_value=("ok", output()))
        lookup = lambda _: "/usr/bin/systemctl"
        self.assertIsNone(scopes.observe_scope(UNIT, lookup=lookup, runner=runner, membership=lambda: "/other"))
        runner.assert_not_called()
        member = Mock(side_effect=[MEMBERSHIP, "/other/" + UNIT])
        self.assertIsNone(scopes.observe_scope(UNIT, lookup=lookup, runner=runner, membership=member))
        result = scopes.observe_scope(UNIT, lookup=lookup, runner=runner, membership=lambda: MEMBERSHIP)
        self.assertEqual(result["generation"], GEN)
        argv = runner.call_args.args[0]
        self.assertEqual(argv[-2:], ("--", UNIT))
        self.assertIn("--user", argv)
        self.assertEqual(runner.call_args.kwargs, {"timeout": 4, "limit": scopes.MAX_OUTPUT})

    def test_query_failure(self):
        self.assertIsNone(scopes.observe_scope(UNIT, lookup=lambda _: "/usr/bin/systemctl",
                                             runner=lambda *a, **k: ("timeout", ""),
                                             membership=lambda: MEMBERSHIP))

    def test_preview_and_disallowed_engines(self):
        self.assertFalse(scopes.preview(APP, store=self.store)["app_scope_verified"])
        for engine in ("android", "apk", "steam", "flatpak", "snap"):
            self.store.plan.return_value = replace(self.plan, engine=engine)
            with self.assertRaises(CompatError):
                scopes.preview(APP, store=self.store)

    def test_external_or_incomplete_wine_rejected(self):
        manager = Mock()
        manager.root = self.base / "prefixes"
        manager.root.mkdir()
        external = self.base / "external"
        external.mkdir()
        self.store.plan.return_value = guarded_plan("wine", "launch", (str(self.binary),),
                                                   (("WINEPREFIX", str(external)),), prefix=external)
        with self.assertRaises(CompatError):
            scopes.preview(APP, self.store, manager)
        path = manager.root / "work"
        path.mkdir(mode=0o700)
        self.store.plan.return_value = guarded_plan("wine", "launch", (str(self.binary),),
                                                   (("WINEPREFIX", str(path)),), prefix=path)
        manager.detail.return_value = {"path": str(path), "state": "empty"}
        with self.assertRaises(CompatError):
            scopes.preview(APP, self.store, manager)
        manager.detail.return_value["state"] = "layout-present"
        self.assertEqual(scopes.preview(APP, self.store, manager)["plan"]["engine"], "wine")

    def test_in_scope_different_plan_refused_before_execution(self):
        executor, observer = Mock(), Mock()
        with self.assertRaises(CompatError):
            scopes.in_scope(APP, UNIT, "0" * 64, store=self.store, executor=executor, observer=observer)
        executor.assert_not_called()
        observer.assert_not_called()

    def test_in_scope_without_evidence_refused(self):
        executor = Mock()
        with self.assertRaises(CompatError):
            scopes.in_scope(APP, UNIT, scopes.plan_digest(self.plan), store=self.store,
                            executor=executor, observer=lambda _: None)
        executor.assert_not_called()

    def test_in_scope_calls_core_once_and_reports_cpu_delta(self):
        observer = Mock(side_effect=[self.sample(), self.sample(CPUUsageNSec="350", MemoryPeak="4096")])
        executor = Mock(return_value=7)
        result = scopes.in_scope(APP, UNIT, scopes.plan_digest(self.plan), store=self.store,
                                 observer=observer, executor=executor)
        executor.assert_called_once_with(self.plan)
        self.assertEqual(result["returncode"], 7)
        self.assertEqual(result["cpu_delta_nsec"], 250)
        self.assertEqual(result["after"]["memory_peak_bytes"], 4096)
        self.assertIsNone(result["all_processes_exited"])
        self.assertFalse(result["safe_to_stop"])
        self.assertFalse(result["safe_to_backup"])

    def test_generation_change_discards_and_regression(self):
        before = self.sample()
        for after in (None, self.sample(InvocationID="d" * 32)):
            result = scopes.scope_result(before, after, 0)
            self.assertIsNone(result["before"])
            self.assertIsNone(result["after"])
            self.assertIsNone(result["cpu_delta_nsec"])
        self.assertIsNone(scopes.scope_result(before, self.sample(CPUUsageNSec="1"), 0)["cpu_delta_nsec"])

    def test_post_query_failure_preserves_app_return(self):
        observer = Mock(side_effect=[self.sample(), CompatError("unavailable")])
        result = scopes.in_scope(APP, UNIT, scopes.plan_digest(self.plan), store=self.store,
                                 observer=observer, executor=lambda _: 9)
        self.assertEqual(result["returncode"], 9)
        self.assertIsNone(result["after"])

    def test_argv_fixed_and_no_unapproved_options(self):
        argv = scopes.invocation_argv(APP, self.plan, UNIT, lookup=lambda _: str(self.binary), python=str(self.binary))
        self.assertIn("--expand-environment=no", argv)
        self.assertIn("--scope", argv)
        self.assertIn("--property=MemoryAccounting=yes", argv)
        self.assertEqual(argv[-4:], ("_child", APP, UNIT, scopes.plan_digest(self.plan)))
        self.assertNotIn("--wait", argv)
        self.assertFalse(any("MemoryMax" in item or "CPUQuota" in item for item in argv))
        with self.assertRaises(CompatError):
            scopes.invocation_argv("../bad", self.plan, UNIT, lookup=lambda _: str(self.binary))
        with self.assertRaises(CompatError):
            scopes.invocation_argv(APP, self.plan, "other.scope", lookup=lambda _: str(self.binary))

    def test_launch_failure_no_retry(self):
        run = Mock(side_effect=OSError("no manager"))
        with self.assertRaises(CompatError):
            scopes.launch(APP, store=self.store, lookup=lambda _: str(self.binary), run=run)
        run.assert_called_once()
        self.assertFalse(run.call_args.kwargs["shell"])
        self.assertNotIn("timeout", run.call_args.kwargs)
        run = Mock()
        run.return_value.returncode = 1
        self.assertEqual(scopes.launch(APP, store=self.store, lookup=lambda _: str(self.binary), run=run), 1)
        run.assert_called_once()

    def test_cli_preview_and_child_result_stderr(self):
        with patch("apps.compat.scopes.preview", return_value={"verification": "not-started"}), \
                patch("apps.compat.scopes.launch") as launch, contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(scopes.main(["plan", APP]), 0)
            self.assertIn("not-started", out.getvalue())
            launch.assert_not_called()
        with patch("apps.compat.scopes.in_scope", return_value={"returncode": 5}), \
                contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(scopes.main(["_child", APP, UNIT, "0" * 64]), 5)
            self.assertIn("returncode", err.getvalue())


if __name__ == "__main__":
    unittest.main()
