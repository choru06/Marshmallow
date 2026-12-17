#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Real Settings helper and systemctl; only the D-Bus unit properties are synthetic.

No user manager, timer installation or personal data. Writer tests use only
generated files. The throwaway bus has no service activation directories and
exposes only the read method used by systemctl show.
"""
from datetime import datetime, timezone
import errno
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from gi.repository import Gio, GLib
from qml_fixtures import prepare_imports
from qml_test_result import inspect_result

TESTS = Path(__file__).resolve().parent
SHELL = TESTS.parent / "companion-shell"
sys.path.insert(0, str(SHELL / "standalone"))
import file_backup as backup

DAEMON = Path(os.environ.get("MARSHMALLOW_DAEMON", SHELL / "standalone/rust/target/debug/marshmallow-daemon")).resolve()
BUS = "org.freedesktop.DBus"
SYSTEMD = "org.freedesktop.systemd1"
UNIT_PATH = "/org/freedesktop/systemd1/unit/marshmallow_2dfile_2dbackup_2e"
PROPERTIES = """<node><interface name="org.freedesktop.DBus.Properties">
    <method name="GetAll"><arg type="s" direction="in"/><arg type="a{sv}" direction="out"/></method>
</interface></node>"""
LAST = "2025-12-05T16:10:30Z"
FUTURE = datetime(2099, 3, 2, 1, 2, 3, tzinfo=timezone.utc)


class BackupScheduleTests(unittest.TestCase):
    def setUp(self):
        self.assertTrue(DAEMON.is_file(), "Build marshmallow-daemon first")
        self.assertTrue(Path("/usr/bin/systemctl").is_file(), "systemctl required")
        temp = tempfile.TemporaryDirectory(prefix="mm-schedule-", dir="/tmp")
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.socket = self.home / "fixture-bus"
        self.address = "unix:path=" + str(self.socket)
        # systemctl --user also probes $XDG_RUNTIME_DIR/systemd/private.
        # Never inherit that directory, either bus, or the caller's XDG data.
        self.env = {"HOME": temp.name, "PATH": "/usr/bin:/bin", "TZ": "Asia/Seoul",
                    "MARSHMALLOW_SHELL_DIR": str(SHELL), "XDG_RUNTIME_DIR": temp.name,
                    "DBUS_SYSTEM_BUS_ADDRESS": self.address, "DBUS_SESSION_BUS_ADDRESS": self.address}
        paths = backup.Paths.from_environ(self.env)
        config = {"version": 1, "sources": [str(self.home / "private-source")],
                  "target": str(self.home / "private-target"), "schedule": "weekly",
                  "targetId": "a" * 32, "keep": 7, "requireMount": True}
        history = {"version": 1, "scope": backup._scope(config), "lastResult": "failure",
                   "lastSuccess": LAST, "lastReason": "private"}
        # Call the writer's pure formatter, not its installer. Nothing runs ExecStart.
        texts = backup.unit_texts(paths, config, Path(backup.__file__).resolve(), "/usr/bin/python3", self.env)
        self.files = {paths.config: json.dumps(config), paths.state: json.dumps(history)}
        self.units = {}
        for kind, text in zip(("service", "timer"), texts):
            unit = paths.units / (backup.UNIT + "." + kind)
            self.files[unit] = text
            self.units[kind] = {
                "Id": GLib.Variant("s", unit.name), "LoadState": GLib.Variant("s", "loaded"),
                "FragmentPath": GLib.Variant("s", str(unit)), "DropInPaths": GLib.Variant("as", []),
                "NeedDaemonReload": GLib.Variant("b", False),
            }
        self.units["timer"].update(UnitFileState=GLib.Variant("s", "enabled"),
                                   ActiveState=GLib.Variant("s", "active"), SubState=GLib.Variant("s", "waiting"),
                                   NextElapseUSecRealtime=GLib.Variant("t", int(FUTURE.timestamp()) * 1_000_000))
        for path, text in self.files.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        self.reads = []
        self.retarget_during_probe = False

    def start_fixture(self):
        config = self.home / "bus.conf"
        config.write_text(f"""<busconfig>
          <type>session</type><listen>{self.address}</listen><auth>EXTERNAL</auth>
          <policy context="default"><allow user="*"/><allow own="{SYSTEMD}"/>
            <allow send_destination="*"/><allow receive_sender="*"/>
            <deny send_destination="{SYSTEMD}" send_type="method_call"/>
            <allow send_destination="{SYSTEMD}" send_interface="org.freedesktop.DBus.Properties"
                   send_member="GetAll" send_type="method_call"/>
          </policy></busconfig>""")
        bus = subprocess.Popen(["/usr/bin/dbus-daemon", "--nofork", "--nopidfile",
                                "--config-file=" + str(config)], env=self.env)
        self.addCleanup(bus.wait, timeout=5)
        self.addCleanup(bus.terminate)
        deadline = time.monotonic() + 3
        while not self.socket.is_socket():
            if bus.poll() is not None or time.monotonic() >= deadline:
                self.fail("Private test bus did not start")
            time.sleep(0.01)
        flags = Gio.DBusConnectionFlags
        conn = Gio.DBusConnection.new_for_address_sync(
            self.address, flags.AUTHENTICATION_CLIENT | flags.MESSAGE_BUS_CONNECTION, None, None)
        conn.set_exit_on_close(False)
        self.addCleanup(conn.close_sync, None)
        info = Gio.DBusNodeInfo.new_for_xml(PROPERTIES)
        for kind in self.units:
            registration = conn.register_object(UNIT_PATH + kind, info.interfaces[0], self.get_all, None, None)
            self.addCleanup(conn.unregister_object, registration)
        owner = conn.call_sync(BUS, "/org/freedesktop/DBus", BUS, "RequestName",
                               GLib.Variant("(su)", (SYSTEMD, 4)), None,
                               Gio.DBusCallFlags.NO_AUTO_START, 2000, None)
        self.assertEqual(owner.unpack(), (1,))

    def get_all(self, conn, sender, path, interface, method, args, call):
        kind = path[len(UNIT_PATH):]
        self.reads.append((kind, method, args.unpack()))
        if kind == "service" and self.retarget_during_probe:
            self.retarget_during_probe = False
            path = backup.Paths.from_environ(self.env).config
            changed = dict(json.loads(self.files[path]), target=str(self.home / "private-other"), targetId=None)
            self.files[path] = json.dumps(changed)
            path.write_text(self.files[path])
        call.return_value(GLib.Variant("(a{sv})", (self.units[kind],)))

    def invoke_status(self, reads, *, exit_code=0):
        self.reads.clear()
        with subprocess.Popen([DAEMON, "--helper", "file-backup-status"], cwd=self.home, env=self.env,
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
            deadline = time.monotonic() + 10
            while proc.poll() is None:
                if time.monotonic() >= deadline:
                    proc.kill()
                    self.fail("Backup status did not respond")
                if not GLib.MainContext.default().iteration(False):
                    time.sleep(0.002)
            raw, err = proc.communicate()
        self.assertEqual((proc.returncode, err), (exit_code, b""))
        self.assertEqual(self.reads, [(kind, "GetAll", ("",)) for kind in reads])
        self.assertNotIn(b"private", raw)
        self.assertNotIn(bytes(self.home), raw)
        for path, text in self.files.items():
            self.assertEqual(path.read_bytes(), text.encode())
        self.assertFalse((self.home / "private-source").exists())
        self.assertFalse((self.home / "private-target").exists())
        return raw

    def check_status(self, expected, reads, next_time=None, *, scope="current", result="failure", success=LAST):
        raw = self.invoke_status(reads)
        reply = json.loads(raw)
        self.assertIs(reply["ok"], True)
        self.assertEqual(reply["value"], {"configured": True, "schedule": "weekly",
                                         "timer": {"state": expected, "nextTrigger": next_time},
                                         "historyScope": scope, "lastSuccess": success, "lastResult": result})
        self.check_card(raw, expected, scope, result, success)

    def check_card(self, raw, expected, scope, result, success):
        # Qt lives in the CI venv; GI lives in the system Python. Keep the
        # process double at the transport boundary; don't re-encode the reply.
        with tempfile.TemporaryDirectory(dir=self.home) as directory:
            work = Path(directory)
            imports = prepare_imports(work / "imports")
            (work / "shell").symlink_to(SHELL, target_is_directory=True)
            suite = shutil.copyfile(TESTS / "qml/backup-schedule/Receipt.qml", work / "tst_receipt.qml")
            (work / "Receipt.js").write_text(
                f"var raw = {json.dumps(raw.decode())};\nvar expected = {json.dumps(expected)};\n"
                f"var scope = {json.dumps(scope)};\nvar result = {json.dumps(result)};\n"
                f"var hasSuccess = {json.dumps(success is not None)};\n")
            case = "BackupSchedule::test_receipt"
            check = subprocess.run(
                [os.environ.get("MARSHMALLOW_QT_PYTHON", "python3"), "-B", TESTS / "qml_runner.py",
                 "-input", suite, "-import", imports, case], cwd=work, timeout=20,
                env=dict(self.env, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software"),
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            failures = inspect_result(check.returncode, check.stdout, [case])
            self.assertFalse(failures, check.stdout + str(failures))

    def test_units_alone_do_not_prove_a_schedule(self):
        self.check_status("unknown", [])

    def test_changed_roots_do_not_inherit_success_without_manager(self):
        paths = backup.Paths.from_environ(self.env)
        first, second, extra, disk, empty = (self.home / name for name in
                                             ("private-사진 모음", "private-notes", "private-docs", "disk-a", "disk-b"))
        for directory in (first, second, extra, disk, empty):
            directory.mkdir()
        (first / "private-photo").write_bytes(b"generated")
        roots = [str(first), str(second)]
        backup.configure(paths, sources=roots, target=str(disk), require_mount=False)
        prior = datetime.strptime(LAST, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        code, complete = backup.run_backup(paths, now=prior)
        self.assertEqual((code, complete["result"]), (0, "success"))
        self.files[paths.state] = paths.state.read_text()
        for change, current in (({"sources": roots[::-1], "keep": 3}, True),
                                ({"add": [str(extra)]}, False),
                                ({"sources": [str(extra)]}, False),
                                ({"sources": roots}, True),
                                ({"target": str(empty)}, False)):
            with self.subTest(change=change):
                backup.configure(paths, **change)
                self.files[paths.config] = paths.config.read_text()
                self.check_status("unknown", [], scope="current" if current else "prior",
                                  result="success" if current else None, success=LAST if current else None)
                self.assertFalse(any(empty.iterdir()))
                saved = disk / backup.REPO / backup.SNAPSHOTS / complete["snapshot"]
                self.assertEqual((saved / backup.source_key(str(first)) / "private-photo").read_bytes(), b"generated")

    def test_retarget_during_timer_probe_discards_obsolete_reply(self):
        self.retarget_during_probe = True
        self.start_fixture()
        raw = self.invoke_status(["service", "timer"], exit_code=1)
        self.assertEqual(json.loads(raw)["error"], "backup-status-unavailable")
        self.assertNotIn(LAST.encode(), raw)
        self.check_status("scheduled", ["service", "timer"], FUTURE.strftime("%Y-%m-%dT%H:%M:%SZ"),
                          scope="prior", result=None, success=None)

    def test_legacy_history_is_not_proof_even_when_scheduled(self):
        paths = backup.Paths.from_environ(self.env)
        legacy = json.loads(self.files[paths.state])
        del legacy["scope"]
        self.files[paths.state] = json.dumps(legacy)
        paths.state.write_text(self.files[paths.state])
        self.start_fixture()
        self.check_status("scheduled", ["service", "timer"], FUTURE.strftime("%Y-%m-%dT%H:%M:%SZ"),
                          scope="prior", result=None, success=None)

    def write_partial_history(self, *, prior_success):
        paths = backup.Paths.from_environ(self.env)
        paths.state.unlink()  # Remove only setUp's synthetic failure history.
        with tempfile.TemporaryDirectory(dir=self.home) as media:
            source, target = Path(media) / "private-notes", Path(media) / "private-disk"
            source.mkdir()
            target.mkdir()
            backup.configure(paths, sources=[str(source)], target=str(target), require_mount=False)
            (source / "readable").write_text("generated")
            if prior_success:
                prior = datetime.strptime(LAST, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
                code, complete = backup.run_backup(paths, now=prior)
                self.assertEqual((code, complete["result"]), (0, "success"))
            locked = source / "private-document"
            locked.write_text("synthetic")
            real_open = os.open

            def deny_one_file(name, *args, **kwargs):
                if name == locked.name:
                    raise PermissionError(errno.EACCES, "synthetic read failure")
                return real_open(name, *args, **kwargs)

            with patch.object(os, "open", deny_one_file):
                code, attempt = backup.run_backup(paths, scheduled=True,
                                                  now=datetime(2025, 12, 7, tzinfo=timezone.utc))
            self.assertNotEqual(code, 0)
            self.assertEqual((attempt["result"], attempt["files"], attempt["errors"]), ("partial", 1, 1))
        # Media is now absent. Pass the writer's unmodified metadata to Rust.
        for path in (paths.config, paths.state):
            self.files[path] = path.read_text()

    def test_partial_without_manager_reports_only_a_prior_success(self):
        for prior in (False, True):
            with self.subTest(prior=prior):
                self.write_partial_history(prior_success=prior)
                self.check_status("unknown", [], result="partial", success=LAST if prior else None)

    def test_partial_is_not_masked_by_a_working_schedule(self):
        self.write_partial_history(prior_success=True)
        self.start_fixture()
        self.check_status("scheduled", ["service", "timer"], FUTURE.strftime("%Y-%m-%dT%H:%M:%SZ"),
                          result="partial")

    def test_real_systemctl_formats_a_typed_utc_trigger_then_reports_disabled(self):
        self.start_fixture()
        self.check_status("scheduled", ["service", "timer"], FUTURE.strftime("%Y-%m-%dT%H:%M:%SZ"))
        self.units["timer"]["UnitFileState"] = GLib.Variant("s", "disabled")
        self.check_status("disabled", ["service", "timer"])

    def test_expired_and_missing_dates_do_not_mask_the_previous_success(self):
        self.start_fixture()
        self.units["timer"]["NextElapseUSecRealtime"] = GLib.Variant("t", 946684800000000)
        self.check_status("unknown", ["service", "timer"])
        del self.units["timer"]["NextElapseUSecRealtime"]
        self.check_status("unknown", ["service", "timer"])

    def test_stale_or_overridden_service_blocks_the_timer_claim(self):
        self.start_fixture()
        service = self.units["service"]
        service["NeedDaemonReload"] = GLib.Variant("b", True)
        self.check_status("reload-needed", ["service"])
        service["NeedDaemonReload"] = GLib.Variant("b", False)
        service["DropInPaths"] = GLib.Variant("as", [str(self.home / "private-override.conf")])
        self.check_status("unit-override", ["service"])


if __name__ == "__main__":
    unittest.main()
