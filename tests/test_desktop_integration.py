#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Check desktop integration failures without contacting the user's session bus."""
import contextlib
import importlib.util
import io
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from unittest.mock import Mock, patch


ROOT = Path(__file__).resolve().parents[1]
SHELL = ROOT / "companion-shell"


class BusError(Exception):
    def get_dbus_name(self):
        return "org.freedesktop.DBus.Error.NoReply"


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class NotificationIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.dbus = types.SimpleNamespace(DBusException=BusError, SessionBus=Mock())
        self.modules = patch.dict(sys.modules, {"dbus": self.dbus})
        self.modules.start()
        self.addCleanup(self.modules.stop)
        self.history = load_module("open_history_test", SHELL / "notification-center/open_history.py")
        self.desktop = load_module("desktop_history_test", ROOT / "native-notifications/desktop_history.py")

    def native_bus(self, result):
        bus = Mock()
        bus.get_name_owner.side_effect = lambda name: ":1.20" if name == self.desktop.ACCEL else ":1.10"
        evaluate = Mock(return_value=result)
        invoke = Mock()
        methods = {"evaluateScript": evaluate,
                   "shortcutNames": Mock(return_value=["activate widget 7"]),
                   "invokeShortcut": invoke}
        proxy = Mock()
        proxy.get_dbus_method.side_effect = lambda name, interface: methods[name]
        bus.get_object.return_value = proxy
        return bus, evaluate, invoke

    def test_valid_widget_preparation_does_not_toggle(self):
        bus, _, invoke = self.native_bus('{"status":"ready","id":7}')
        self.assertEqual(self.desktop.prepare_or_open(bus, prepare_only=True), 7)
        invoke.assert_not_called()
        self.assertEqual(self.desktop.prepare_or_open(bus), 7)
        invoke.assert_called_once_with("activate widget 7", signature="s", timeout=2)

    def test_malformed_widget_response_is_a_controlled_failure(self):
        responses = ["{", "null", "[]", "true", "7", '{"status":"ready"}',
                     *[json.dumps({"status": "ready", "id": value}) for value in (False, 0, -1, "7", [])]]
        for response in responses:
            with self.subTest(response=response):
                bus, _, invoke = self.native_bus(response)
                with self.assertRaises(self.desktop.Unavailable):
                    self.desktop.prepare_or_open(bus)
                invoke.assert_not_called()

    def test_foreign_notification_service_is_not_used(self):
        bus, evaluate, invoke = self.native_bus('{"status":"ready","id":7}')
        bus.get_name_owner.side_effect = lambda name: ":1.99" if name == self.desktop.NOTIFICATIONS else ":1.10"
        with self.assertRaises(self.desktop.ServiceUnavailable):
            self.desktop.prepare_or_open(bus)
        evaluate.assert_not_called()
        invoke.assert_not_called()

    def test_service_replacement_during_preparation_is_detected(self):
        bus, _, invoke = self.native_bus('{"status":"ready","id":7}')
        bus.get_name_owner.side_effect = [":1.10", ":1.10", ":1.99", ":1.10"]
        with self.assertRaises(self.desktop.ServiceUnavailable):
            self.desktop.prepare_or_open(bus)
        invoke.assert_not_called()

    def test_invalid_shortcut_list_never_invokes_an_action(self):
        bus, _, invoke = self.native_bus('{"status":"ready","id":7}')
        proxy = bus.get_object.return_value
        evaluate = Mock(return_value='{"status":"ready","id":7}')
        proxy.get_dbus_method.side_effect = lambda name, interface: {
            "evaluateScript": evaluate, "shortcutNames": Mock(return_value="activate widget 7"),
            "invokeShortcut": invoke}[name]
        with patch.object(self.desktop.time, "monotonic", side_effect=[0, 0, 4]), \
                patch.object(self.desktop.time, "sleep"), self.assertRaises(self.desktop.Unavailable):
            self.desktop.prepare_or_open(bus)
        invoke.assert_not_called()

    def test_cli_distinguishes_service_widget_and_communication_errors(self):
        for error, expected in [(self.desktop.ServiceUnavailable("service"), 2),
                                (self.desktop.Unavailable("widget"), 3), (BusError(), 1)]:
            with self.subTest(code=expected), patch.object(sys, "argv", ["desktop_history.py"]), \
                    patch.object(self.desktop, "prepare_or_open", side_effect=error), \
                    contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(self.desktop.main(), expected)

    def test_panel_free_helper_exit_codes_reach_the_ui(self):
        bus = Mock()
        bus.get_name_owner.return_value = ":1.10"
        bus.get_object.return_value.get_dbus_method.return_value.return_value = "0"
        self.dbus.SessionBus.return_value = bus
        for code, expected in [(0, 0), (1, 1), (2, 2), (3, 3), (-9, 1)]:
            with self.subTest(code=code), patch.object(self.history.subprocess, "run",
                    return_value=types.SimpleNamespace(returncode=code)):
                self.assertEqual(self.history.open_existing(), expected)

    def test_invalid_metadata_keeps_fallback_available(self):
        for source in ("{", "null", "[]", '{"MetaData":[]}', '{"KPlugin":null}',
                       '{"KPlugin":{"Name":false,"Name[ko]":""}}'):
            with self.subTest(source=source):
                self.assertEqual(self.history.names_from_metadata(source), set())
        self.assertEqual(self.history.names_from_metadata(
            '{"MetaData":{"KPlugin":{"Name":"Notifications","Name[ko]":"알림"}}}'),
            {"Notifications", "알림"})

    def test_corrupt_metadata_falls_back_to_next_data_directory(self):
        with tempfile.TemporaryDirectory() as folder:
            roots = [Path(folder) / "user", Path(folder) / "system"]
            for root, content in zip(roots, ["{", '{"KPlugin":{"Name[ko]":"알림"}}']):
                metadata = root / "plasma/plasmoids" / self.history.APPLET / "metadata.json"
                metadata.parent.mkdir(parents=True)
                metadata.write_text(content, encoding="utf-8")
            with patch.dict(os.environ, {"XDG_DATA_HOME": str(roots[0]), "XDG_DATA_DIRS": str(roots[1])}):
                self.assertEqual(self.history.applet_labels(), {"Notifications", "알림"})

    def test_plugin_probe_timeout_tries_another_available_module(self):
        with patch.object(Path, "read_text", side_effect=OSError()), \
                patch.object(Path, "is_file", return_value=True), patch.object(Path, "glob", return_value=[]), \
                patch.object(self.history.shutil, "which", return_value="/probe"), \
                patch.object(self.history.os, "access", return_value=True), \
                patch.object(self.history.subprocess, "run", side_effect=[
                    subprocess.TimeoutExpired("probe", 1.5),
                    types.SimpleNamespace(returncode=0, stdout='{"KPlugin":{"Name[ko]":"알림"}}')]) as probe:
            self.assertEqual(self.history.applet_labels(), {"Notifications", "알림"})
            self.assertEqual(probe.call_count, 2)

    def test_accelerator_failure_allows_accessibility_fallback(self):
        bus = Mock()
        bus.get_name_owner.side_effect = BusError()
        self.assertFalse(self.history.shortcut(bus))

    def test_ambiguous_shortcut_is_not_replayed(self):
        bus = Mock()
        invoke = Mock(side_effect=[BusError(), None])
        names = Mock(return_value=["show notification history", "activate widget 7"])
        bus.get_object.return_value.get_dbus_method.side_effect = lambda name, interface: \
            names if name == "shortcutNames" else invoke
        with patch.object(self.history, "notification_widget_ids", return_value=["7"]):
            with self.assertRaises(self.history.ActivationUncertain):
                self.history.shortcut(bus)
        invoke.assert_called_once_with("show notification history", signature="s", timeout=1.5)


def required_files():
    import importlib.util
    spec = importlib.util.spec_from_file_location("doctor_manifest", SHELL / "doctor.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    names = module.required_files(SHELL)
    assert names, "start.sh file list is unreadable"
    return names


def bundled(relative):
    """Whether touch_session.BUNDLE_FILES installs this repository path."""
    import sys
    sys.path.insert(0, str(ROOT))
    import touch_session
    return any(relative == entry or relative.startswith(entry + "/") for entry in touch_session.BUNDLE_FILES)


class BundleManifestTests(unittest.TestCase):
    """start.sh's list is the runtime manifest; the installer must ship all of it."""

    def repository_path(self, name):
        return (SHELL / name).resolve().relative_to(ROOT.resolve()).as_posix()

    def test_every_required_file_exists_and_is_installed(self):
        for name in required_files():
            with self.subTest(name=name):
                self.assertTrue((SHELL / name).is_file())
                self.assertTrue(bundled(self.repository_path(name)), "missing from touch_session.BUNDLE_FILES")

    def test_files_the_runtime_opens_are_required_and_installed(self):
        names = set(required_files())
        referenced = set()
        for qml in SHELL.rglob("*.qml"):
            text = qml.read_text(encoding="utf-8")
            if qml == SHELL / "shell.qml":
                # The file manager runs a Python module from the bundle root.
                # Validate that directory and its module separately, keeping
                # every other shellPath reference subject to the file check.
                cwd = 'workingDirectory: Quickshell.shellPath("..")'
                self.assertEqual(text.count(cwd), 1)
                self.assertEqual((SHELL / "..").resolve(), ROOT.resolve())
                self.assertIn('"-m", "apps.native.files_launch"', text)
                with patch.object(sys, "path", [str(ROOT), *sys.path]):
                    from apps.native.native_package import native_sources
                    self.assertIn("apps/native/files_launch.py", native_sources(ROOT))
                text = text.replace(cwd, "")
            referenced.update(re.findall(r'shellPath\("([^"]+)"\)', text))
        # The Rust daemon is a build product: callers probe it with [ -x ] and fall
        # back to PATH, and touch_session ships it apart from this source manifest.
        referenced = {name for name in referenced if not name.endswith("/marshmallow-daemon")}
        # Python helpers that reach outside companion-shell.
        referenced.update({"../native-notifications/desktop_history.py", "../source/palettes.json",
                           "../source/dark-palettes.json", "../apps/gtk3/gtk.css.in",
                           *(f"../apps/styles/{flavour}{dark}.qss" for flavour in
                             ("Strawberry", "Cream", "Lavender", "Mint") for dark in ("", "Dark"))})
        self.assertIn("../apps/lab/cli.py", referenced)
        for name in sorted(referenced):
            with self.subTest(name=name):
                self.assertIn(name, names, "add it to start.sh's file list")
                self.assertTrue(bundled(self.repository_path(name)))


class StartupPreflightTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        work = Path(self.temp.name)
        self.shell = work / "companion-shell"
        shutil.copytree(SHELL, self.shell)
        # The installed bundle also carries files next to companion-shell; copy
        # exactly the ones start.sh requires. Fonts stay absent on purpose.
        for name in required_files():
            if name.startswith("../"):
                source, target = SHELL / name, self.shell / name
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, target)
        binaries = work / "bin"
        binaries.mkdir()
        for name, content in {
            "qs": "#!/bin/sh\n[ \"$1\" = --version ]\n",
            "busctl": "#!/bin/sh\nexit 0\n",
            "python3": "#!" + sys.executable + "\nimport json\nprint(json.dumps({\"ok\":True,\"value\":{\"shortcuts\":[],\"modules\":[],\"notifications\":False,\"pairing\":False}}))\n",
        }.items():
            tool = binaries / name
            tool.write_text(content, encoding="utf-8")
            tool.chmod(0o755)
        self.env = dict(os.environ, PATH=str(binaries) + os.pathsep + os.defpath)

    def check(self):
        return subprocess.run(["/bin/sh", str(self.shell / "start.sh"), "--check"],
                              env=self.env, text=True, capture_output=True, timeout=10)

    def test_optional_fonts_and_unavailable_device_features_do_not_block_start(self):
        result = self.check()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("대체 글꼴", result.stderr)
        self.assertIn("점검 완료", result.stdout)

    def test_missing_runtime_modules_are_reported_before_launch(self):
        for relative in ("BridgeProcess.qml", "DeviceState.qml", "PairingPanel.qml", "ClockWindowState.qml", "NotificationAction.qml",
                         "window-state/ActiveWindowMonitor.qml", "window-state/qmldir",
                         "notification-center/NotificationCenter.qml", "notification-center/qmldir",
                         "pairing/backend/windowpair.js", "AppLabTransport.qml", "WeatherWidget.qml",
                         "../apps/lab/cli.py", "weather/WeatherScene.qml"):
            with self.subTest(path=relative):
                target = self.shell / relative
                original = target.read_bytes()
                target.unlink()
                try:
                    result = self.check()
                    self.assertEqual(result.returncode, 1)
                    self.assertIn(relative, result.stderr)
                    self.assertNotIn("점검 완료", result.stdout)
                finally:
                    target.write_bytes(original)

    def test_directory_cannot_stand_in_for_runtime_file(self):
        target = self.shell / "ScreenShell.qml"
        target.unlink()
        target.mkdir()
        result = self.check()
        self.assertEqual(result.returncode, 1)
        self.assertIn("ScreenShell.qml", result.stderr)

    def test_launched_apps_do_not_inherit_a_wayland_only_platform(self):
        import socket
        runtime = Path(self.temp.name) / "runtime"
        runtime.mkdir(mode=0o700)
        listener = socket.socket(socket.AF_UNIX)
        self.addCleanup(listener.close)
        # Bind relative to the folder: a long TMPDIR exceeds the 108-byte socket path limit.
        previous = os.getcwd()
        os.chdir(runtime)
        try:
            listener.bind("wayland-0")
        finally:
            os.chdir(previous)
        dump = Path(self.temp.name) / "qs-environment"
        qs = Path(self.env["PATH"].split(os.pathsep)[0]) / "qs"
        qs.write_text(f"#!/bin/sh\nprintf '%s' \"${{QT_QPA_PLATFORM-unset}}\" > '{dump}'\n", encoding="utf-8")
        cases = {
            # Qt 6 already prefers Wayland in a Wayland session; children keep their own choice.
            ("", "wayland"): "unset",
            ("", ""): "wayland;xcb",
            ("xcb", "wayland"): "wayland;xcb",
            ("wayland;xcb", "wayland"): "wayland;xcb",
            ("wayland", "wayland"): "wayland",
        }
        for (platform, session), expected in cases.items():
            with self.subTest(platform=platform, session=session):
                env = dict(self.env, WAYLAND_DISPLAY="wayland-0", XDG_RUNTIME_DIR=str(runtime))
                env.pop("QT_QPA_PLATFORM", None)
                env.pop("XDG_SESSION_TYPE", None)
                if platform:
                    env["QT_QPA_PLATFORM"] = platform
                if session:
                    env["XDG_SESSION_TYPE"] = session
                result = subprocess.run(["/bin/sh", str(self.shell / "start.sh"), "--run"],
                                        env=env, text=True, capture_output=True, timeout=10)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(dump.read_text(), expected)


if __name__ == "__main__":
    unittest.main()
