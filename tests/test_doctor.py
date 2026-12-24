#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Session diagnostics, tested without a personal session or live devices."""

import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("doctor", ROOT / "companion-shell/doctor.py")
doctor = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(doctor)


class DoctorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="mm-doctor-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.shell = self.root / "bundle/companion-shell"
        self.shell.mkdir(parents=True)
        # The doctor reads the real start.sh list; every listed file is a fixture.
        shutil.copyfile(ROOT / "companion-shell/start.sh", self.shell / "start.sh")
        self.required = doctor.required_files(self.shell)
        for name in self.required:
            path = self.shell / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("fixture\n", encoding="utf-8")
        for name in ("rounded/NanumSquareRoundR.ttf", "rounded/NanumSquareRoundB.ttf", "SUIT-Variable.ttf"):
            path = self.shell.parent / "typography" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"font fixture")
        # No socket connection/creation: this suite also runs in restricted CI.
        socket_path = self.root / "wayland-test"
        socket_path.touch()
        real_stat = Path.stat

        def stat_fixture(path, *args, **kwargs):
            result = real_stat(path, *args, **kwargs)
            if path == socket_path:
                return os.stat_result((stat.S_IFSOCK | 0o600, *result[1:]))
            return result

        self.patched(Path, "stat", autospec=True, side_effect=stat_fixture)
        self.env = {"WAYLAND_DISPLAY": "wayland-test", "XDG_RUNTIME_DIR": str(self.root)}
        self.which = self.patched(doctor.shutil, "which", side_effect=lambda name, **_: "/usr/bin/" + name)
        self.owner = self.patched(doctor, "service_owner", return_value=True)
        self.modules = self.patched(doctor, "module_available", return_value=True)

    def patched(self, target, name, **kwargs):
        patcher = patch.object(target, name, **kwargs)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def report(self):
        return doctor.collect(self.shell, self.env)

    def item(self, report, key):
        return next(item for item in report["checks"] if item["id"] == key)

    def test_complete_prerequisites_and_stable_json_schema(self):
        report = self.report()
        self.assertTrue(report["ok"])
        self.assertEqual(report["schema_version"], 1)
        self.assertEqual(report["counts"]["warn"], 0)
        self.assertEqual(report["counts"]["fail"], 0)
        self.assertEqual(len({item["id"] for item in report["checks"]}), len(report["checks"]))
        self.assertEqual(json.loads(json.dumps(report)), report)

    def test_collects_all_missing_prerequisites_without_early_exit(self):
        self.which.side_effect = lambda *_, **__: None
        self.env = {}
        (self.shell / "Surface.qml").unlink()
        (self.shell / "ColorTool.qml").unlink()
        (self.shell / "CaptureSurface.qml").unlink()
        report = self.report()
        for key in ("command-qs", "command-busctl", "wayland", "files-shell", "files-tools", "files-capture"):
            self.assertEqual(self.item(report, key)["status"], "fail", key)
        self.assertEqual(self.item(report, "service-kwin")["status"], "skip")
        # Copying uses Quickshell's clipboard; wl-copy is never required.
        self.assertNotIn("feature-search-copy", [item["id"] for item in report["checks"]])
        self.owner.assert_not_called()
        self.assertFalse(report["ok"])

    def test_optional_tools_fonts_modules_do_not_block_startup_prerequisites(self):
        self.which.side_effect = lambda name, **_: "/usr/bin/" + name if name in ("qs", "busctl") else None
        self.modules.return_value = False
        (self.shell.parent / "typography/SUIT-Variable.ttf").unlink()
        report = self.report()
        self.assertTrue(report["ok"])
        self.assertEqual(report["counts"]["warn"], len(doctor.OPTIONAL_TOOLS) + 2)

    def test_kwin_and_optional_services_have_different_effects(self):
        self.owner.side_effect = lambda _, service: service == "org.kde.KWin"
        report = self.report()
        self.assertTrue(report["ok"])
        self.assertEqual(self.item(report, "service-plasma")["status"], "warn")
        self.owner.return_value = False
        self.owner.side_effect = None
        self.assertFalse(self.report()["ok"])

    def test_capture_tools_follow_the_session(self):
        present = {"qs", "busctl", "spectacle"}
        self.which.side_effect = lambda name, **_: "/usr/bin/" + name if name in present else None
        self.assertEqual(self.item(self.report(), "feature-capture")["status"], "pass")
        # A standalone session captures with grim and slurp, as bridge.py reports it.
        self.env.update(MARSHMALLOW_STANDALONE="1", MARSHMALLOW_COMPOSITOR="niri")
        check = self.item(self.report(), "feature-capture")
        self.assertEqual((check["status"], check["message"]), ("warn", "필요한 명령: grim, slurp"))
        self.assertIn("grim과 slurp", check["hint"])
        present.update(("grim", "slurp"))
        present.discard("spectacle")
        self.assertEqual(self.item(self.report(), "feature-capture")["status"], "pass")
        present.discard("slurp")
        self.assertEqual(self.item(self.report(), "feature-capture")["message"], "필요한 명령: slurp")
        # Its KWin variant keeps Spectacle.
        self.env["MARSHMALLOW_COMPOSITOR"] = "kwin"
        self.assertEqual(self.item(self.report(), "feature-capture")["message"], "필요한 명령: spectacle")
        self.assertEqual(len(doctor.session_tools("wayland")), len(doctor.OPTIONAL_TOOLS) - 2)

    def test_standalone_session_does_not_require_plasma_services(self):
        self.owner.return_value = False
        self.assertFalse(self.report()["ok"])
        self.env.update(MARSHMALLOW_STANDALONE="1", MARSHMALLOW_COMPOSITOR="hyprland")
        report = self.report()
        self.assertTrue(report["ok"])
        self.assertFalse([item["id"] for item in report["checks"] if item["id"].startswith("service-")])
        outside = doctor.collect(self.shell, dict(self.env, WAYLAND_DISPLAY=""))
        self.assertIn("독립 세션", self.item(outside, "wayland")["hint"])
        self.assertNotIn("Plasma", self.item(outside, "wayland")["hint"])
        self.env["MARSHMALLOW_COMPOSITOR"] = "kwin"
        report = self.report()
        self.assertTrue(report["ok"])
        self.assertEqual(self.item(report, "service-kwin")["status"], "warn")

    def test_standalone_diagnostics_never_probe_plasma_only_services_or_tools(self):
        for backend in ("niri", "kwin"):
            self.owner.reset_mock()
            self.which.reset_mock()
            self.modules.reset_mock()
            self.env.update(MARSHMALLOW_STANDALONE="1", MARSHMALLOW_COMPOSITOR=backend)
            report = self.report()
            self.assertTrue(report["ok"])
            ids = {item["id"] for item in report["checks"]}
            self.assertTrue({"feature-dnd", "feature-settings", "service-plasma", "service-shortcuts"}.isdisjoint(ids))
            checked = {call.args[0] for call in self.which.call_args_list}
            self.assertTrue({"kreadconfig6", "kwriteconfig6", "systemsettings", "kdialog"}.isdisjoint(checked))
            self.assertIn("zenity", checked)
            owners = {call.args[1] for call in self.owner.call_args_list}
            if backend == "niri":
                self.assertEqual(owners, set())
                self.assertIn("swaylock", checked)
                self.assertNotIn("pairing-python", ids)
                self.modules.assert_not_called()
            else:
                self.assertEqual(owners, {"org.kde.KWin", "org.freedesktop.ScreenSaver"})
                self.assertNotIn("loginctl", checked)
                self.assertIn("pairing-python", ids)
        self.env["MARSHMALLOW_LOCKER"] = "swaylock"
        self.owner.reset_mock()
        self.which.reset_mock()
        self.assertEqual(self.item(self.report(), "feature-lock")["status"], "pass")
        self.assertIn("swaylock", {call.args[0] for call in self.which.call_args_list})
        self.assertNotIn("org.freedesktop.ScreenSaver", {call.args[1] for call in self.owner.call_args_list})

    def test_python_version_must_support_shell_helpers(self):
        for version, expected in (((3, 8, 20), "fail"), ((3, 9, 0), "pass"), ((3, 12, 1), "pass")):
            with patch.object(doctor.sys, "version_info", version):
                self.assertEqual(self.item(self.report(), "python")["status"], expected)

    def test_no_raw_environment_paths_or_exception_text_in_shared_report(self):
        secret = "private-account-and-network"
        self.env.update(HOME="/home/" + secret, DBUS_SESSION_BUS_ADDRESS=secret,
                        XDG_CURRENT_DESKTOP=secret, USER=secret)
        self.which.side_effect = lambda name, **_: "/home/" + secret + "/bin/" + name
        self.owner.return_value = None
        report = self.report()
        for output in (json.dumps(report), doctor.render(report)):
            self.assertNotIn(secret, output)
            self.assertNotIn(str(self.root), output)

    def test_absolute_and_relative_wayland_socket_and_invalid_files(self):
        self.assertTrue(doctor.wayland_socket(self.env))
        self.assertTrue(doctor.wayland_socket({"WAYLAND_DISPLAY": str(self.root / "wayland-test")}))
        regular = self.root / "regular"
        regular.write_text("not a socket", encoding="utf-8")
        for env in ({}, {"WAYLAND_DISPLAY": "wayland-test"},
                    {"WAYLAND_DISPLAY": str(regular)}, {"WAYLAND_DISPLAY": "/missing/socket"},
                    {"WAYLAND_DISPLAY": "\0", "XDG_RUNTIME_DIR": str(self.root)}):
            self.assertFalse(doctor.wayland_socket(env), env)

    def test_explicit_environment_path_and_optional_image_copy(self):
        self.env["PATH"] = "/fixture/bin"
        self.which.side_effect = lambda name, **kw: None if name == "wl-copy" else "/fixture/bin/" + name
        report = self.report()
        self.assertTrue(report["ok"])
        self.assertEqual(self.item(report, "feature-copy-image")["status"], "warn")
        self.assertTrue(all(call.kwargs.get("path") == self.env["PATH"] for call in self.which.call_args_list))

    def test_readability_error_is_reported_without_throwing(self):
        self.patched(doctor.os, "access", return_value=False)
        report = self.report()
        self.assertEqual(self.item(report, "files-capture")["status"], "fail")
        self.assertIn("CaptureState.qml", self.item(report, "files-capture")["message"])

    def test_report_does_not_create_or_modify_bundle_or_profile(self):
        def inventory():
            return {path.relative_to(self.root).as_posix(): (path.read_bytes(), path.stat().st_mtime_ns)
                    for path in self.root.rglob("*") if path.is_file()}
        before = inventory()
        self.env["XDG_CONFIG_HOME"] = str(self.root / "not-created")
        self.report()
        self.assertEqual(inventory(), before)
        self.assertFalse((self.root / "not-created").exists())

    def test_json_exit_status_and_invalid_options(self):
        self.patched(doctor, "collect", return_value=self.report())
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(doctor.main(["--json"]), 0)
        self.assertTrue(json.loads(output.getvalue())["ok"])
        doctor.collect.return_value = {"ok": False}
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(doctor.main(["--json"]), 1)
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as caught:
            doctor.main(["--repair"])
        self.assertEqual(caught.exception.code, 2)

    def test_doctor_requires_exactly_the_start_check_list(self):
        self.assertEqual(doctor.required_files(ROOT / "companion-shell"), self.required)
        for name in ("MotionTransition.qml", "motion.js", "AppLab.qml", "AppLabTransport.qml",
                     "../apps/lab/cli.py", "weather/WeatherScene.qml", "weather/WallpaperMedia.js",
                     "WeatherWidget.qml", "CaptureState.qml", "ToolsPanel.qml", "doctor.py", "capture.py"):
            self.assertIn(name, self.required)
        report = self.report()
        self.assertTrue(report["ok"])
        groups = doctor.grouped_files(self.required)
        for key in ("files-motion", "files-app-lab", "files-weather", "files-tools", "files-capture"):
            self.assertEqual(self.item(report, key)["status"], "pass", key)
        for key, names in groups.items():
            self.assertTrue(names or key == "shell", key)

    def test_standalone_file_manifest_excludes_only_plasma_adapters(self):
        shared = set(doctor.required_files(self.shell, standalone=True))
        plasma = set(self.required) - shared
        self.assertIn("ClockWindowState.qml", plasma)
        self.assertIn("../native-notifications/desktop_history.py", plasma)
        for name in ("window-state/WindowStateLogic.js", "PairingPanel.qml",
                     "pairing/backend/pairctl.py", "NotifyCenter.qml"):
            self.assertIn(name, shared)
        for name in plasma:
            (self.shell / name).unlink()
        for backend in ("kwin", "niri"):
            self.env.update(MARSHMALLOW_STANDALONE="1", MARSHMALLOW_COMPOSITOR=backend)
            self.assertTrue(self.report()["ok"])
        self.env.pop("MARSHMALLOW_STANDALONE")
        self.assertFalse(self.report()["ok"])
        self.env["MARSHMALLOW_STANDALONE"] = "1"
        (self.shell / "window-state/WindowStateLogic.js").unlink()
        self.assertFalse(self.report()["ok"])

    def test_every_listed_file_fails_the_report_when_missing(self):
        groups = doctor.grouped_files(self.required)
        group_of = {name: key for key, names in groups.items() for name in names}
        for name in self.required:
            path = self.shell / name
            contents = path.read_bytes()
            path.unlink()
            try:
                report = self.report()
                self.assertFalse(report["ok"], name)
                check = self.item(report, "files-" + group_of[name])
                self.assertEqual(check["status"], "fail", name)
                self.assertIn(name, check["message"])
            finally:
                path.write_bytes(contents)

    def test_unreadable_start_list_is_a_required_failure(self):
        (self.shell / "start.sh").unlink()
        report = self.report()
        self.assertFalse(report["ok"])
        self.assertEqual(self.item(report, "files-shell")["status"], "fail")

    def test_new_tool_files_are_required_in_both_sessions_and_grouped(self):
        names = ["DesktopNavigatorLogic.js","DesktopNavigatorTool.qml","DesktopPaletteLogic.js","DesktopPaletteTool.qml","GroupProfileLogic.js","GroupProfileTool.qml","WindowSearchLogic.js","WindowSearchTool.qml","WorkspaceOverviewLogic.js","WorkspaceOverviewTool.qml"]
        for standalone in (False, True):
            listed = doctor.required_files(self.shell, standalone=standalone)
            groups = doctor.grouped_files(listed)
            with self.subTest(standalone=standalone):
                self.assertTrue(set(names) <= set(groups["tools"]))
                self.assertIn("HabitProgress.js", groups["shell"])
        # A broken installation cannot silently offer a partially loaded page.
        (self.shell / "WorkspaceOverviewTool.qml").unlink()
        (self.shell / "HabitProgress.js").unlink()
        report = self.report()
        self.assertEqual(self.item(report, "files-tools")["status"], "fail")
        self.assertIn("WorkspaceOverviewTool.qml", self.item(report, "files-tools")["message"])
        self.assertEqual(self.item(report, "files-shell")["status"], "fail")
        self.assertIn("HabitProgress.js", self.item(report, "files-shell")["message"])

    def test_start_check_lists_every_runtime_file_in_the_shell(self):
        listed = set(doctor.required_files(ROOT / "companion-shell"))
        shell = ROOT / "companion-shell"
        # The update panel is optional. The installer and backup CLI are
        # not needed at login: the Settings card uses the native daemon,
        # which can report an unavailable backup command separately.
        # Neither category may silently grow when new runtime files arrive.
        optional = {"standalone/RecoveryUpdateStatus.qml", "standalone/update_recovery_model.py",
                    "standalone/update_recovery_ui.py", "standalone/install_compositor.py",
                    "standalone/file_backup.py"}
        runtime = {path.relative_to(shell).as_posix() for path in shell.rglob("*")
                   if path.is_file() and "__pycache__" not in path.parts and "tests" not in path.parts
                   and (path.suffix in (".qml", ".js", ".py", ".svg") or path.name == "qmldir")}
        self.assertEqual(sorted(runtime - listed), sorted(optional))
        self.assertFalse(listed & optional)
        missing = [name for name in listed if not (shell / name).is_file()]
        self.assertEqual(missing, [])

    def test_start_doctor_works_before_qs_and_busctl_are_installed(self):
        for name in ("start.sh", "doctor.py"):
            shutil.copyfile(ROOT / "companion-shell" / name, self.shell / name)
        bindir = self.root / "bin"
        bindir.mkdir()
        (bindir / "python3").symlink_to(sys.executable)
        # start.sh uses dirname before it dispatches the diagnostic command.
        (bindir / "dirname").symlink_to("/usr/bin/dirname")
        env = dict(os.environ, PATH=str(bindir), WAYLAND_DISPLAY="", XDG_CONFIG_HOME=str(self.root / "not-created"))
        result = subprocess.run(["/bin/sh", str(self.shell / "start.sh"), "--doctor"],
                                env=env, capture_output=True, text=True, timeout=8)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("[필수] qs", result.stdout)
        self.assertIn("[필수] busctl", result.stdout)
        self.assertIn("선택 기능", result.stdout)
        self.assertFalse((self.root / "not-created").exists())
        self.assertFalse(list(self.shell.rglob("__pycache__")))

    def start(self, mode, *, tools, stderr=subprocess.PIPE, **env):
        """Run the fixture's start.sh with only the listed fake tools on PATH."""
        bindir = Path(tempfile.mkdtemp(prefix="bin-", dir=self.root))
        log = bindir / "notified"
        (bindir / "python3").symlink_to(sys.executable)
        (bindir / "dirname").symlink_to("/usr/bin/dirname")
        for name, code in tools.items():
            tool = bindir / name
            tool.write_text("#!/bin/sh\nprintf '%s\\n' \"${0##*/}\" \"$@\" >> '" + str(log) + "'\nexit " + str(code) + "\n",
                            encoding="utf-8")
            tool.chmod(0o755)
        result = subprocess.run(["/bin/sh", str(self.shell / "start.sh"), mode], stdout=subprocess.PIPE,
                                stderr=stderr, text=True, timeout=8,
                                env=dict(PATH=str(bindir), WAYLAND_DISPLAY="", **env))
        return result, log.read_text(encoding="utf-8") if log.exists() else ""

    def test_missing_battery_and_microphone_assets_stop_start_before_qs(self):
        tools = {"qs": 0, "busctl": 0, "notify-send": 0}
        for name in ("BatteryLogic.js", "BatteryStatus.qml", "icons/microphone.svg"):
            with self.subTest(file=name):
                self.assertIn(name, self.required)
                path = self.shell / name
                contents = path.read_bytes()
                path.unlink()
                try:
                    result, calls = self.start("--check", tools=tools)
                    self.assertEqual(result.returncode, 1)
                    self.assertIn("배포 파일을 읽을 수 없습니다: " + name, result.stderr)
                    self.assertEqual(calls, "", "check must stop before invoking qs")
                    result, calls = self.start("--run", tools=tools)
                    self.assertEqual(result.returncode, 1)
                    self.assertIn("배포 파일을 읽을 수 없습니다: " + name, result.stderr)
                    self.assertIn("notify-send", calls.splitlines())
                    self.assertNotIn("qs", calls.splitlines())
                    self.assertIn(name, calls)
                finally:
                    path.write_bytes(contents)

    def test_standalone_requires_disk_components_before_starting_shell(self):
        for name in ("DiskSpaceCard.qml", "StorageMeter.qml", "DiskHealthCard.qml", "DiskHealthLogic.js"):
            with self.subTest(file=name):
                self.assertIn(name, self.required)
                path = self.shell / name
                path.unlink()
                try:
                    result, calls = self.start("--check", tools={"qs": 0, "busctl": 0}, MARSHMALLOW_STANDALONE="1")
                    self.assertEqual(result.returncode, 1)
                    self.assertIn("배포 파일을 읽을 수 없습니다: " + name, result.stderr)
                    self.assertEqual(calls, "")
                finally:
                    path.write_text("fixture\n", encoding="utf-8")

    def test_failed_background_start_notifies_and_names_the_doctor(self):
        tools = {"qs": 0, "busctl": 0, "notify-send": 0, "kdialog": 0}
        result, notified = self.start("--run", tools=tools)
        self.assertEqual(result.returncode, 1)
        # True in a standalone session as well: the old text named only Plasma.
        self.assertIn("Wayland 세션 안에서 실행하세요.", result.stderr)
        self.assertNotIn("KDE Plasma Wayland 세션에서", result.stderr)
        lines = notified.splitlines()
        self.assertEqual(lines[0], "notify-send")
        self.assertNotIn("kdialog", lines)
        self.assertIn("Wayland 세션 안에서 실행하세요. Plasma Wayland 또는 마시멜로 독립 세션이 필요합니다.", lines)
        self.assertIn('원인 확인: 터미널에서 sh "' + str(self.shell.resolve()) + '/start.sh" --doctor', lines)
        # Every failure on the way to the shell is reported the same way.
        for mode in ("--run", "--restart"):
            result, notified = self.start(mode, tools={"busctl": 0, "notify-send": 0})
            self.assertEqual(result.returncode, 1)
            self.assertIn("필수 명령을 찾을 수 없습니다: qs", notified.splitlines(), mode)
        result, notified = self.start("--run", tools=dict(tools, kdialog=0), MARSHMALLOW_STANDALONE="1",
                                      MARSHMALLOW_DAEMON="marshmallow-daemon-missing")
        self.assertIn("Rust 데몬", notified)

    def test_standalone_start_failure_does_not_launch_kdialog(self):
        result, notified = self.start("--run", tools={"notify-send": 1, "kdialog": 0},
                                      MARSHMALLOW_STANDALONE="1")
        self.assertEqual(result.returncode, 1)
        self.assertIn("notify-send", notified.splitlines())
        self.assertNotIn("kdialog", notified.splitlines())

    def test_start_notification_falls_back_and_stays_out_of_terminals_and_checks(self):
        for tools in ({"kdialog": 0}, {"notify-send": 1, "kdialog": 0}):
            result, notified = self.start("--run", tools=tools)
            self.assertEqual(result.returncode, 1)
            lines = notified.splitlines()
            self.assertIn("kdialog", lines)
            self.assertIn("--passivepopup", lines)
            self.assertIn("start.sh\" --doctor", notified)
        # Neither tool, or both failing: the message on stderr is still the outcome.
        for tools in ({}, {"notify-send": 1, "kdialog": 1}):
            result, _ = self.start("--run", tools=tools)
            self.assertEqual(result.returncode, 1)
            self.assertIn("필수 명령을 찾을 수 없습니다: qs", result.stderr)
        # A check or a doctor run is read where it was started.
        for mode in ("--check", "--doctor"):
            result, notified = self.start(mode, tools={"notify-send": 0, "kdialog": 0})
            self.assertEqual((result.returncode, notified), (1, ""), mode)
        # A terminal already shows the reason.
        controller, terminal = os.openpty()
        self.addCleanup(os.close, controller)
        try:
            result, notified = self.start("--run", tools={"notify-send": 0, "kdialog": 0}, stderr=terminal)
        finally:
            os.close(terminal)
        self.assertEqual((result.returncode, notified), (1, ""))
        self.assertIn("qs", os.read(controller, 4096).decode("utf-8", "replace"))


class ProbeTests(unittest.TestCase):
    def test_bus_probe_has_only_nonactivating_bounded_read(self):
        with patch.object(doctor.subprocess, "run", return_value=Mock(returncode=0, stdout='{"type":"b","data":[true]}')) as run:
            self.assertIs(doctor.service_owner("/usr/bin/busctl", "org.kde.KWin"), True)
        args, options = run.call_args
        self.assertEqual(args[0][-3:], ["NameHasOwner", "s", "org.kde.KWin"])
        self.assertIn("--auto-start=no", args[0])
        self.assertIn("--allow-interactive-authorization=no", args[0])
        self.assertEqual(options["timeout"], 3)
        self.assertEqual(options["stderr"], subprocess.DEVNULL)
        self.assertNotIn("shell", options)

    def test_service_boolean_false_is_distinct_from_bad_or_timed_out_probe(self):
        with patch.object(doctor.subprocess, "run") as run:
            run.return_value = Mock(returncode=0, stdout='{"type":"b","data":[false]}')
            self.assertIs(doctor.service_owner("busctl", "org.kde.KWin"), False)
            for output in ('{"type":"b","data":[1]}', '{"type":"b","data":["false"]}',
                           '{"type":"b","data":[]}', '{"type":"s","data":[true]}', '[]', 'private error'):
                run.return_value = Mock(returncode=0, stdout=output)
                self.assertIsNone(doctor.service_owner("busctl", "org.kde.KWin"))
            run.return_value = Mock(returncode=1, stdout='{"type":"b","data":[true]}')
            self.assertIsNone(doctor.service_owner("busctl", "org.kde.KWin"))
            run.side_effect = subprocess.TimeoutExpired("busctl", 3, output="private session path")
            self.assertIsNone(doctor.service_owner("busctl", "org.kde.KWin"))

    def test_missing_or_broken_python_module_is_not_imported(self):
        with patch.object(doctor.importlib.util, "find_spec") as find:
            for value in (None, ValueError("broken module"), ImportError("private path")):
                find.side_effect = value if isinstance(value, Exception) else None
                find.return_value = value
                self.assertFalse(doctor.module_available("gi"))
            find.side_effect = None
            find.return_value = object()
            self.assertTrue(doctor.module_available("dbus"))


class ProbeConcurrencyTests(unittest.TestCase):
    def report(self, owner, *, backend="kwin", portal=True, gi=True, busctl=True):
        # gi is irrelevant to capture: the daemon owns the portal probe.
        env = {"MARSHMALLOW_STANDALONE": "1", "MARSHMALLOW_COMPOSITOR": backend,
               "MARSHMALLOW_CAPTURE_BACKEND": "portal" if portal else ""}
        with patch.object(doctor, "required_files", return_value=[]), \
                patch.object(doctor, "readable_file", return_value=True), \
                patch.object(doctor, "wayland_socket", return_value=True), \
                patch.object(doctor.shutil, "which", side_effect=lambda name, **_: None if name == "busctl" and not busctl else name), \
                patch.object(doctor, "module_available", side_effect=lambda name: name != "gi" or gi), \
                patch.object(doctor, "service_owner", side_effect=owner) as probe:
            report = doctor.collect(environ=env)
        return report, [call.args[1] for call in probe.call_args_list]

    def test_independent_session_and_portal_probes_overlap(self):
        import threading
        barrier = threading.Barrier(3)
        results = {"org.kde.KWin": True, "org.freedesktop.ScreenSaver": False,
                   "org.freedesktop.portal.Desktop": None}

        def observe(_, service):
            try:
                barrier.wait(timeout=2)
            except threading.BrokenBarrierError:
                return None
            return results[service]

        report, calls = self.report(observe)
        self.assertCountEqual(calls, results.keys())
        rows = {row["id"]: row for row in report["checks"]}
        self.assertEqual(rows["service-kwin"]["status"], "pass")
        self.assertEqual(rows["service-screensaver"]["status"], "warn")
        self.assertIn("연결돼 있지", rows["service-screensaver"]["message"])
        self.assertEqual(rows["feature-capture"]["status"], "warn")
        self.assertLess(list(rows).index("service-kwin"), list(rows).index("service-screensaver"))
        self.assertLess(list(rows).index("service-screensaver"), list(rows).index("feature-capture"))
        self.assertEqual(report, self.report(lambda _, service: results[service])[0])

    def test_no_unneeded_bus_probes(self):
        owner = lambda *_: True
        _, calls = self.report(owner, gi=False)
        self.assertCountEqual(calls, ["org.kde.KWin", "org.freedesktop.ScreenSaver", "org.freedesktop.portal.Desktop"])
        _, calls = self.report(owner, portal=False)
        self.assertCountEqual(calls, ["org.kde.KWin", "org.freedesktop.ScreenSaver"])
        report, calls = self.report(owner, busctl=False)
        self.assertEqual(calls, [])
        rows = {row["id"]: row for row in report["checks"]}
        self.assertEqual(rows["service-kwin"]["status"], "skip")
        self.assertEqual(rows["feature-capture"]["status"], "warn")
        _, calls = self.report(owner, backend="niri", portal=False)
        self.assertEqual(calls, [])
        report, calls = self.report(owner, backend="niri")
        self.assertEqual(calls, ["org.freedesktop.portal.Desktop"])
        self.assertEqual(next(row["status"] for row in report["checks"] if row["id"] == "feature-capture"), "skip")


if __name__ == "__main__":
    unittest.main()
