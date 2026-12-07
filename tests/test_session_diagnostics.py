#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
import importlib.util
import contextlib
import io
import json
import os
from pathlib import Path
import stat
import subprocess
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("session_diagnostics", ROOT / "companion-shell/standalone/session_diagnostics.py")
diagnostics = importlib.util.module_from_spec(spec)
spec.loader.exec_module(diagnostics)


class SessionDiagnosticsTests(unittest.TestCase):
    def test_diagnostic_budget_caps_later_bus_calls(self):
        token=diagnostics.QUERY_DEADLINE.set(100)
        try:
            with patch.object(diagnostics.time,"monotonic",return_value=99.5),patch.object(diagnostics.subprocess,"run",return_value=subprocess.CompletedProcess([],0,'{"type":"b","data":true}',"")) as run:
                self.assertEqual(diagnostics.query(["test"])["data"],True)
                self.assertEqual(run.call_args.kwargs["timeout"],.5)
            with patch.object(diagnostics.time,"monotonic",return_value=100),patch.object(diagnostics.subprocess,"run") as run:
                with self.assertRaises(subprocess.TimeoutExpired):
                    diagnostics.query(["test"])
                run.assert_not_called()
        finally:
            diagnostics.QUERY_DEADLINE.reset(token)
        self.assertIsNone(diagnostics.QUERY_DEADLINE.get())

    def test_service_reads_overlap_and_share_deadline(self):
        barrier = threading.Barrier(len(diagnostics.NAMES))
        deadlines = []

        def owner(name):
            deadlines.append(diagnostics.QUERY_DEADLINE.get())
            try:
                barrier.wait(timeout=2)
            except threading.BrokenBarrierError:
                return None
            return False

        with patch.object(diagnostics, "get_owner", side_effect=owner), \
             patch.object(diagnostics, "managed_state", return_value="unmanaged"):
            report = diagnostics.diagnose()
        self.assertEqual(set(report["services"].values()), {"not-running"})
        self.assertEqual(len(deadlines), len(diagnostics.NAMES))
        self.assertIsNotNone(deadlines[0])
        self.assertTrue(all(deadline == deadlines[0] for deadline in deadlines))
        self.assertIsNone(diagnostics.QUERY_DEADLINE.get())

    def test_portal_details_do_not_block_input_method_details(self):
        completed = threading.Event()

        def owner(name):
            return ":1.7" if name == diagnostics.PORTAL else ":1.8" if name == diagnostics.FCITX else False

        def portal(owner):
            versions = dict.fromkeys(diagnostics.INTERFACES)
            if completed.wait(timeout=2):
                versions["Screenshot"] = 2
            return versions

        def ime(owner):
            completed.set()
            return {"current": "hangul", "configured": ["hangul"]}

        with patch.object(diagnostics, "get_owner", side_effect=owner), \
             patch.object(diagnostics, "ownership", return_value="ready"), \
             patch.object(diagnostics, "portal_versions", side_effect=portal), \
             patch.object(diagnostics, "input_method_details", side_effect=ime), \
             patch.object(diagnostics, "managed_state", return_value="unmanaged"):
            report = diagnostics.diagnose()
        self.assertEqual(report["portalVersions"]["Screenshot"], 2)
        self.assertEqual(report["inputMethods"]["current"], "hangul")

    def test_service_dependencies_and_public_report_are_preserved(self):
        def owner(name):
            return ":1.7" if name == diagnostics.PORTAL else ":1.8" if name == diagnostics.FCITX else False

        with patch.object(diagnostics, "get_owner", side_effect=owner), \
             patch.object(diagnostics, "ownership", return_value="ready") as own, \
             patch.object(diagnostics, "portal_versions", return_value={"Screenshot": 2}) as portal, \
             patch.object(diagnostics, "input_method_details", return_value={"current": "hangul", "configured": ["hangul"]}) as ime, \
             patch.object(diagnostics, "managed_state", return_value="unmanaged"):
            report = diagnostics.diagnose()
        portal.assert_called_once_with(":1.7")
        ime.assert_called_once_with(":1.8")
        own.assert_any_call("fcitx5", ":1.8")
        self.assertEqual(report["portalVersions"], {"Screenshot": 2})
        self.assertEqual(report["inputMethods"]["current"], "hangul")
        self.assertNotIn(":1.", str(report))

    def test_worker_queries_respect_inherited_deadline(self):
        response = subprocess.CompletedProcess([], 0, '{"type":"b","data":false}', "")
        with patch.object(diagnostics, "get_owner", side_effect=lambda name: diagnostics.query(["test"])["data"]), \
             patch.object(diagnostics.subprocess, "run", return_value=response) as run, \
             patch.object(diagnostics, "managed_state", return_value="unmanaged"):
            token = diagnostics.QUERY_DEADLINE.set(time.monotonic() + 1)
            try:
                diagnostics.collect()
            finally:
                diagnostics.QUERY_DEADLINE.reset(token)
        self.assertEqual(run.call_count, len(diagnostics.NAMES))
        self.assertTrue(all(0 < call.kwargs["timeout"] <= 1 for call in run.call_args_list))
        self.assertTrue(all("--auto-start=no" in call.args[0] for call in run.call_args_list))

    def test_reads_unique_owner_without_activating_any_service(self):
        with patch.object(diagnostics, "query", side_effect=[
            {"type":"b","data":[True]}, {"type":"s","data":[":1.9"]},
            {"type":"u","data":5}, {"type":"u","data":[2]},
            {"type":"u","data":[3]}, subprocess.CalledProcessError(1, "busctl")
        ]) as query:
            owner = diagnostics.get_owner(diagnostics.PORTAL)
            self.assertEqual(owner, ":1.9")
            versions = diagnostics.portal_versions(owner)
            self.assertEqual(versions, {"ScreenCast":5, "Screenshot":2, "FileChooser":3, "GlobalShortcuts":None})
            for call in query.call_args_list[2:]:
                self.assertEqual(call.args[0][1], ":1.9")
        with patch.object(diagnostics, "query", return_value={"type":"b","data":[False]}) as query:
            self.assertIs(diagnostics.get_owner(diagnostics.PORTAL), False)
            self.assertTrue(all(value is None for value in diagnostics.portal_versions(False).values()))
            self.assertEqual(query.call_count, 1)

    def test_input_method_details_uses_current_group_and_unique_owner_only(self):
        replies=[{"type":"s","data":["hangul"]},{"type":"s","data":["private group"]},
                 {"type":"sa(ss)","data":["us",[["keyboard-us",""],["hangul","private override"]]]},
                 {"type":"s","data":["private group"]},{"type":"s","data":["hangul"]}]
        with patch.object(diagnostics,"query",side_effect=replies) as query,patch.object(diagnostics,"get_owner",return_value=":1.9"):
            value=diagnostics.input_method_details(":1.9")
            self.assertEqual(value,{"current":"hangul","configured":["keyboard-us","hangul"]})
            self.assertNotIn("private",str(value))
            self.assertTrue(all(call.args[0][1]==":1.9" for call in query.call_args_list))
        with patch.object(diagnostics,"query",side_effect=replies),patch.object(diagnostics,"get_owner",return_value=":1.10"):
            self.assertIsNone(diagnostics.input_method_details(":1.9"))
        for bad in ([["hangul",""],["hangul",""]],[["<b>hangul</b>",""]],[["hangul",1]]):
            with patch.object(diagnostics,"query",side_effect=[*replies[:2],{"type":"sa(ss)","data":["us",bad]}]):
                self.assertIsNone(diagnostics.input_method_details(":1.9"))
        with patch.object(diagnostics,"query") as query:
            self.assertIsNone(diagnostics.input_method_details(False))
            query.assert_not_called()

    def test_bridge_envelope_requires_standalone_and_does_not_activate_services(self):
        with patch.dict(os.environ,{},clear=True),patch.object(diagnostics,"diagnose") as read,contextlib.redirect_stdout(io.StringIO()) as stream:
            self.assertEqual(diagnostics.main(["--bridge"]),1)
            self.assertFalse(json.loads(stream.getvalue())["ok"])
            read.assert_not_called()
        with patch.dict(os.environ,{"MARSHMALLOW_STANDALONE":"1"},clear=True),patch.object(diagnostics,"diagnose",return_value={"schema":1}),contextlib.redirect_stdout(io.StringIO()) as stream:
            self.assertEqual(diagnostics.main(["--bridge"]),0)
            self.assertEqual(json.loads(stream.getvalue()),{"ok":True,"value":{"schema":1}})

    def test_ownership_distinguishes_external_missing_and_failed_inspection(self):
        self.assertEqual(diagnostics.ownership("tray", False), "unavailable")
        self.assertEqual(diagnostics.ownership("impanel", None), "unknown")
        with patch.object(diagnostics, "query", return_value={"type":"u","data":[os.getpid()]}) as query:
            self.assertEqual(diagnostics.ownership("notifications", ":1.9"), "external-owner")
            self.assertEqual(query.call_args.args[0][-3:], ["GetConnectionUnixProcessID", "s", ":1.9"])
        with patch.object(diagnostics, "query", return_value={"type":"u","data":True}):
            self.assertEqual(diagnostics.ownership("tray", ":1.9"), "unknown")
        with patch.object(diagnostics, "query", return_value={"type":"u","data":os.getppid()}), \
             patch.object(Path, "resolve", return_value=Path("/usr/bin/qs")):
            self.assertEqual(diagnostics.ownership("tray", ":1.9"), "ready")

    def test_reports_only_socket_and_environment_status(self):
        with tempfile.TemporaryDirectory() as folder:
            # Diagnostics only needs the file type, even on a host without Wayland.
            for name in ("wayland-0", "pipewire-0"):
                os.mknod(Path(folder) / name, stat.S_IFSOCK | 0o600)
            env = {"XDG_RUNTIME_DIR":folder, "WAYLAND_DISPLAY":"wayland-0",
                   "MARSHMALLOW_COMPOSITOR":"niri", "QT_IM_MODULE":"fcitx",
                   "XMODIFIERS":"@im=fcitx", "GTK_IM_MODULE":"private-setting"}
            with patch.dict(os.environ, env, clear=True), patch.object(diagnostics, "get_owner", return_value=False):
                value = diagnostics.diagnose()
                self.assertEqual(value["backend"], "niri")
                self.assertTrue(value["waylandSocket"])
                self.assertTrue(value["pipewireSocket"])
                self.assertEqual(value["managedSession"],"unmanaged")
                self.assertEqual(value["imeEnvironment"], {"GTK_IM_MODULE":"other", "QT_IM_MODULE":"fcitx", "XMODIFIERS":"fcitx"})
                self.assertNotIn(folder, str(value))
                self.assertNotIn("private-setting", str(value))


class ManagedOverlapTests(unittest.TestCase):
    def test_managed_probe_overlaps_service_reads_on_caller_thread(self):
        started = threading.Event()
        supervisor_started = threading.Event()
        caller = threading.get_ident()
        deadlines = []

        def owner(name):
            deadlines.append(diagnostics.QUERY_DEADLINE.get())
            started.set()
            return False if supervisor_started.wait(timeout=1) else None

        def managed():
            self.assertEqual(threading.get_ident(), caller)
            self.assertTrue(started.wait(timeout=1))
            self.assertIsNotNone(diagnostics.QUERY_DEADLINE.get())
            supervisor_started.set()
            return 'stalled'

        with patch.object(diagnostics, 'get_owner', side_effect=owner), \
             patch.object(diagnostics, 'managed_state', side_effect=managed) as probe:
            report = diagnostics.diagnose()
        probe.assert_called_once_with()
        self.assertEqual(set(report['services'].values()), {'not-running'})
        self.assertEqual(report['managedSession'], 'stalled')
        self.assertEqual(len(deadlines), len(diagnostics.NAMES))
        self.assertTrue(all(deadline is not None and deadline == deadlines[0] for deadline in deadlines))
        self.assertIsNone(diagnostics.QUERY_DEADLINE.get())

    def test_managed_failure_joins_workers_and_resets_deadline(self):
        completed = []
        release = threading.Event()

        def owner(name):
            if release.wait(timeout=1):
                completed.append(name)
            return False

        def managed():
            release.set()
            raise OSError('supervisor unavailable')

        with patch.object(diagnostics, 'get_owner', side_effect=owner), \
             patch.object(diagnostics, 'managed_state', side_effect=managed):
            with self.assertRaisesRegex(OSError, 'supervisor unavailable'):
                diagnostics.diagnose()
        self.assertCountEqual(completed, diagnostics.NAMES.values())
        self.assertIsNone(diagnostics.QUERY_DEADLINE.get())


if __name__ == "__main__":
    unittest.main()
