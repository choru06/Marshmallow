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
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("session_diagnostics", ROOT / "companion-shell/standalone/session_diagnostics.py")
diagnostics = importlib.util.module_from_spec(spec)
spec.loader.exec_module(diagnostics)


class SessionDiagnosticsTests(unittest.TestCase):
    def test_native_compositor_profile_backend_is_not_unknown(self):
        # The generated native login exports this backend, not ext-toplevel
        # (which is a window-list adapter, not the compositor identity).
        for backend, expected in (("marshmallow", "marshmallow"),
                                  ("ext-toplevel", "ext-toplevel"),
                                  ("/private/path", "unknown"), ("", "unknown")):
            with self.subTest(backend=backend), \
                    patch.dict(os.environ, {"MARSHMALLOW_COMPOSITOR": backend}, clear=True), \
                    patch.object(diagnostics, "get_owner", return_value=False), \
                    patch.object(diagnostics, "managed_state", return_value="unmanaged"):
                self.assertEqual(diagnostics.collect()["backend"], expected)


    def test_diagnostic_budget_caps_later_bus_calls(self):
        token=diagnostics.QUERY_DEADLINE.set(100)
        try:
            with patch.object(diagnostics,"_clock",return_value=99.5),patch.object(diagnostics,"_capture_busctl",return_value='{"type":"b","data":true}') as run:
                self.assertEqual(diagnostics.query(["test"])["data"],True)
                self.assertEqual(run.call_args.kwargs["timeout"],.5)
            with patch.object(diagnostics,"_clock",return_value=100),patch.object(diagnostics,"_capture_busctl") as run:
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
        response = '{"type":"b","data":false}'
        with patch.object(diagnostics, "get_owner", side_effect=lambda name: diagnostics.query(["test"])["data"]), \
             patch.object(diagnostics, "_capture_busctl", return_value=response) as run, \
             patch.object(diagnostics, "managed_state", return_value="unmanaged"):
            token = diagnostics.QUERY_DEADLINE.set(diagnostics._clock() + 1)
            try:
                diagnostics.collect()
            finally:
                diagnostics.QUERY_DEADLINE.reset(token)
        self.assertEqual(run.call_count, len(diagnostics.NAMES))
        self.assertTrue(all(0 < call.kwargs["timeout"] <= 1 for call in run.call_args_list))
        self.assertTrue(all("--auto-start=no" in call.args[0] for call in run.call_args_list))

    def test_portal_interfaces_overlap_and_inherit_diagnostic_deadline(self):
        barrier = threading.Barrier(len(diagnostics.INTERFACES))
        deadlines = []
        owner = ':1.9'
        values = {'ScreenCast': 5, 'Screenshot': 2, 'FileChooser': 3,
                  'GlobalShortcuts': None}

        def run(args, **kwargs):
            deadlines.append(diagnostics.QUERY_DEADLINE.get())
            self.assertEqual(args[:4], ['busctl', '--user', '--auto-start=no', '--json=short'])
            self.assertEqual(args[4:7], ['get-property', owner, diagnostics.PORTAL_PATH])
            self.assertEqual(args[-1], 'version')
            try:
                barrier.wait(timeout=1)
            except threading.BrokenBarrierError as error:
                raise subprocess.TimeoutExpired(args, 1) from error
            name = args[-2].rsplit('.', 1)[-1]
            if values[name] is None:
                raise subprocess.TimeoutExpired(args, 1)
            return json.dumps({'type': 'u', 'data': values[name]})

        deadline = diagnostics._clock() + 2
        token = diagnostics.QUERY_DEADLINE.set(deadline)
        try:
            with patch.object(diagnostics, 'get_owner', side_effect=lambda name: owner if name == diagnostics.PORTAL else False), \
                    patch.object(diagnostics, '_capture_busctl', side_effect=run) as process, \
                    patch.object(diagnostics, 'managed_state', return_value='unmanaged'):
                report = diagnostics.collect()
            self.assertEqual(report['portalVersions'], values)
            self.assertEqual(list(report['portalVersions']), list(diagnostics.INTERFACES))
            self.assertEqual(deadlines, [deadline] * 4)
            self.assertEqual(process.call_count, 4)
            self.assertTrue(all(0 < call.kwargs['timeout'] <= 2 for call in process.call_args_list))
            self.assertNotIn(owner, str(report))
            self.assertEqual(diagnostics.QUERY_DEADLINE.get(), deadline)
        finally:
            diagnostics.QUERY_DEADLINE.reset(token)

    def test_portal_versions_reject_invalid_values_and_expired_budget(self):
        responses = {'ScreenCast': {'type': 'u', 'data': True},
                     'Screenshot': {'type': 'u', 'data': 2**32},
                     'FileChooser': {'type': 's', 'data': '1'},
                     'GlobalShortcuts': {'type': 'u', 'data': [1]}}
        with patch.object(diagnostics, 'query', side_effect=lambda args: responses[args[-2].rsplit('.', 1)[-1]]):
            self.assertEqual(diagnostics.portal_versions(':1.9'), {
                'ScreenCast': None, 'Screenshot': None, 'FileChooser': None, 'GlobalShortcuts': 1})
        token = diagnostics.QUERY_DEADLINE.set(diagnostics._clock() - 1)
        try:
            with patch.object(diagnostics, '_capture_busctl') as run:
                self.assertEqual(diagnostics.portal_versions(':1.9'), dict.fromkeys(diagnostics.INTERFACES))
                run.assert_not_called()
        finally:
            diagnostics.QUERY_DEADLINE.reset(token)

    def test_reads_unique_owner_without_activating_any_service(self):
        def response(args):
            if args[0] == "call" and args[4] == "NameHasOwner":
                return {"type": "b", "data": [True]}
            if args[0] == "call" and args[4] == "GetNameOwner":
                return {"type": "s", "data": [":1.9"]}
            values = {"ScreenCast": 5, "Screenshot": [2], "FileChooser": [3]}
            name = args[3].rsplit(".", 1)[-1]
            if name not in values:
                raise subprocess.CalledProcessError(1, "busctl")
            return {"type": "u", "data": values[name]}

        with patch.object(diagnostics, "query", side_effect=response) as query:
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

    def test_the_native_input_panel_is_our_own(self):
        daemon = Path("/opt/marshmallow-daemon")
        for panel, configured, expected in ((b"--kimpanel", str(daemon), "ready"), (b"--helper", str(daemon), "external-owner"),
                                            (b"--kimpanel", "", "external-owner")):
            with patch.object(diagnostics, "query", return_value={"type":"u","data":[os.getpid()]}), \
                 patch.object(Path, "resolve", return_value=daemon), \
                 patch.object(Path, "read_bytes", return_value=b"daemon\0" + panel + b"\0"), \
                 patch.dict(os.environ, {"MARSHMALLOW_DAEMON": configured}):
                self.assertEqual(diagnostics.ownership("impanel", ":1.9"), expected)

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
                self.assertEqual(value["privacyIndicators"]["microphone"], "pipewire")
                self.assertEqual(value["privacyIndicators"]["camera"],
                                 "pipewire" if value["tools"]["pw-dump"] else "unavailable")
                self.assertEqual(value["privacyIndicators"]["undetected"], ["direct-camera", "screencopy"])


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
            report = diagnostics.diagnose()
        self.assertEqual(report['managedSession'], 'unavailable')
        self.assertEqual(set(report['services'].values()), {'not-running'})
        self.assertCountEqual(completed, diagnostics.NAMES.values())
        self.assertIsNone(diagnostics.QUERY_DEADLINE.get())


class ServiceReplacementTests(unittest.TestCase):
    def test_portal_replacement_discards_stale_versions(self):
        versions = dict.fromkeys(diagnostics.INTERFACES, 2)
        for current in (':1.10', False, None):
            with self.subTest(current=current), \
                 patch.object(diagnostics, 'get_owner', side_effect=[':1.9', current]) as owner, \
                 patch.object(diagnostics, 'portal_versions', return_value=versions) as read:
                observed = diagnostics.observe_service('portal', diagnostics.PORTAL)
                self.assertEqual(observed, (current, None, dict.fromkeys(diagnostics.INTERFACES)))
                self.assertEqual(owner.call_count, 2)
                read.assert_called_once_with(':1.9')

    def test_ime_and_identity_details_are_discarded_when_service_changes(self):
        for name in diagnostics.OWNERSHIP_NAMES:
            for current in (':1.10', False, None):
                with self.subTest(name=name, current=current), \
                     patch.object(diagnostics, 'get_owner', side_effect=[':1.9', current]), \
                     patch.object(diagnostics, 'ownership', return_value='ready') as read, \
                     patch.object(diagnostics, 'input_method_details', return_value={'current': 'hangul'}) as ime:
                    expected = 'unavailable' if current is False else 'unknown'
                    self.assertEqual(diagnostics.observe_service(name, diagnostics.NAMES[name]), (current, expected, None))
                    read.assert_called_once_with(name, ':1.9')
                    if name == 'fcitx5':
                        ime.assert_called_once_with(':1.9')
                    else:
                        ime.assert_not_called()

    def test_absent_or_simple_services_do_not_require_extra_owner_reads(self):
        for name, value in [('portal', False), ('tray', None), ('screensaver', ':1.9')]:
            with self.subTest(name=name, value=value), patch.object(diagnostics, 'get_owner', return_value=value) as owner:
                self.assertEqual(diagnostics.observe_service(name, diagnostics.NAMES[name])[0], value)
                owner.assert_called_once_with(diagnostics.NAMES[name])

    def test_expired_revalidation_budget_does_not_publish_stale_detail(self):
        token = diagnostics.QUERY_DEADLINE.set(diagnostics._clock() - 1)
        try:
            get_owner = diagnostics.get_owner
            calls = []
            def owner(name):
                calls.append(name)
                return ':1.9' if len(calls) == 1 else get_owner(name)
            with patch.object(diagnostics, 'get_owner', side_effect=owner), \
                 patch.object(diagnostics, '_capture_busctl') as run, \
                 patch.object(diagnostics, 'portal_versions', return_value=dict.fromkeys(diagnostics.INTERFACES, 2)):
                # Only initial discovery is simulated; revalidation sees the expired budget.
                self.assertEqual(diagnostics.observe_service('portal', diagnostics.PORTAL),
                                 (None, None, dict.fromkeys(diagnostics.INTERFACES)))
                run.assert_not_called()
                self.assertEqual(calls, [diagnostics.PORTAL, diagnostics.PORTAL])
        finally:
            diagnostics.QUERY_DEADLINE.reset(token)

    def test_partial_diagnostic_envelope_still_succeeds_on_optional_probe_failure(self):
        for failure in (OSError('private path'), ValueError('private payload'), ImportError('private module'),
                        subprocess.TimeoutExpired('private command', 1)):
            with self.subTest(failure=type(failure).__name__), \
                 patch.dict(os.environ, {'MARSHMALLOW_STANDALONE': '1'}, clear=True), \
                 patch.object(diagnostics, 'get_owner', return_value=False), \
                 patch.object(diagnostics, 'managed_state', side_effect=failure), \
                 contextlib.redirect_stdout(io.StringIO()) as stream:
                self.assertEqual(diagnostics.main(['--bridge']), 0)
                result = json.loads(stream.getvalue())
                self.assertTrue(result['ok'])
                self.assertEqual(result['value']['managedSession'], 'unavailable')
                self.assertEqual(set(result['value']['services'].values()), {'not-running'})
                self.assertNotIn('private', stream.getvalue())


class QueryBoundaryTests(unittest.TestCase):
    def capture(self, code, timeout=2):
        return diagnostics._capture_busctl([sys.executable, '-c', code],
            deadline=diagnostics._clock()+timeout, timeout=timeout)

    def test_actual_output_and_stderr_discard(self):
        self.assertEqual(self.capture('import os; os.write(2,b"x"*1048576); os.write(1,b"y"*262144)'), 'y'*262144)
        with self.assertRaisesRegex(ValueError, 'response limit'):
            self.capture('import os; os.write(1,b"x"*262145)')
        with self.assertRaises(subprocess.CalledProcessError) as exc:
            self.capture('raise SystemExit(7)')
        self.assertEqual(exc.exception.returncode, 7)

    def test_expiry_during_capture_and_parse(self):
        now = [10.]
        def capture(*args, **kwargs):
            now[0] = 20.
            return '{"type":"b","data":true}'
        with patch.object(diagnostics, '_clock', side_effect=lambda: now[0]), \
             patch.object(diagnostics, '_capture_busctl', side_effect=capture), \
             patch.object(diagnostics.json, 'loads') as parse:
            with self.assertRaises(subprocess.TimeoutExpired):
                diagnostics.query(['test'])
            parse.assert_not_called()
        now[0] = 10.
        original = json.loads
        def parse(*args, **kwargs):
            result = original(*args, **kwargs)
            now[0] = 20.
            return result
        with patch.object(diagnostics, '_clock', side_effect=lambda: now[0]), \
             patch.object(diagnostics, '_capture_busctl', return_value='{"type":"b","data":true}'), \
             patch.object(diagnostics.json, 'loads', side_effect=parse):
            with self.assertRaises(subprocess.TimeoutExpired):
                diagnostics.query(['test'])

    def test_bad_json(self):
        for raw in ('{"type":"b","data":true,"data":false}',
                    '{"data":'+'['*3000+'0'+']'*3000+'}'):
            with self.subTest(length=len(raw)), \
                 patch.object(diagnostics, '_capture_busctl', return_value=raw), self.assertRaises(ValueError):
                diagnostics.query(['test'])

    def test_valid_escaped_braces_and_quotes(self):
        value = {'type':'s', 'data':['"'+'{'*100+'\\'+']'*100]}
        with patch.object(diagnostics, '_capture_busctl', return_value=json.dumps(value)):
            self.assertEqual(diagnostics.query(['test']), value)

    def test_actual_timeout_fd_cleanup(self):
        before = set(os.listdir('/proc/self/fd'))
        for source in ('import time; time.sleep(3)', 'import os,time; os.close(1); time.sleep(3)'):
            start = time.monotonic()
            with self.assertRaises(subprocess.TimeoutExpired):
                self.capture(source, .05)
            self.assertLess(time.monotonic()-start, 1.)
        self.assertEqual(set(os.listdir('/proc/self/fd')), before)

    def test_bounded_reap(self):
        child = Mock()
        child.poll.return_value = None
        child.wait.side_effect = subprocess.TimeoutExpired('child', .2)
        with patch.object(diagnostics.subprocess, 'Popen', return_value=child), \
             patch.object(diagnostics.selectors.PollSelector, 'register', side_effect=OSError('fixture')):
            with self.assertRaisesRegex(OSError, 'fixture'):
                self.capture('pass')
        child.stdout.close.assert_called_once_with()
        child.kill.assert_called_once_with()
        child.wait.assert_called_once_with(timeout=.2)


if __name__ == "__main__":
    unittest.main()
