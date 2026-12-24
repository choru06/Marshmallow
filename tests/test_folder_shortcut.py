#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Exercise the packaged Super+E IPC method and BridgeProcess offscreen.

Qt runs the actual shell blocks. Only Quickshell's IPC/Process transport and
the final Python executable are stand-ins; the folder planner is the daemon.
"""
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
import unittest
from unittest.mock import patch

from PySide6.QtCore import QEvent, QObject, QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine

from dock_fixture import qml_block

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import laptop
import touch_session as session


def shortcut_fixture(shell):
    standalone = shell / "standalone"
    configs = runpy.run_path(str(standalone / "session_profile.py"))["configs"]
    files = configs("marshmallow", "/tmp/profile", "/tmp/shell.sh", str(standalone / "gesture.sh"), "lua")
    with patch.object(laptop, "INSTALLED", shell.parent), patch("shutil.which", return_value=None):
        starter = laptop.starter().decode()
    profile = files["config/marshmallow/compositor.toml"]
    bindings = [[item for item in tomllib.loads(text)["binding"] if item["keys"] == "Super+E"]
                for text in (profile, starter)]
    if bindings[0] != bindings[1]:
        raise AssertionError(bindings)
    binding, = bindings[0]
    command = binding["command"]
    path = shell / "shell.qml"
    if binding["action"] != "spawn" or command[:-1] != ["qs", "ipc", "--path", str(path), "call", "marshmallow"]:
        raise AssertionError(binding)
    source = path.read_text()
    ipc, _ = qml_block(source, source.index('IpcHandler {\n        target: "marshmallow"'))
    method, _ = qml_block(ipc, ipc.index(f"function {command[-1]}("))
    request, _ = qml_block(source, source.index("BridgeProcess {\n        id: homeFolder"))
    return command[-1], """pragma ComponentBehavior: Bound
import QtQuick
import QtCore
import Quickshell
Scope {
    id: root
    readonly property bool standaloneMode: true
    property string notice: ""
    function sceneFor(page) { return root; }
    function showNotice(message) { notice = message; }
""" + request + "\n    QtObject { objectName: \"ipc\";\n" + method + "\n    }\n}\n"


class FolderShortcutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QGuiApplication.instance() or QGuiApplication(["test", "-platform", "offscreen"])
        temp = tempfile.TemporaryDirectory(prefix="mm-folder-")
        cls.addClassCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        daemon = Path(os.environ.get("MARSHMALLOW_DAEMON") or
                      ROOT / "companion-shell/standalone/rust/target/debug/marshmallow-daemon").resolve()
        if not daemon.is_file():
            raise FileNotFoundError(f"Build marshmallow-daemon or set MARSHMALLOW_DAEMON: {daemon}")
        layout = session.Layout(root / "data", root / "config", standalone=True)
        with patch.object(session, "built_daemon", return_value=daemon):
            layout.bundle.parent.mkdir(parents=True)
            session.copy_payload(session.sources(layout, set())["bundle"], layout.bundle)
        cls.shell = layout.bundle / "companion-shell"
        cls.daemon = cls.shell / "bin/marshmallow-daemon"
        cls.method, cls.qml = shortcut_fixture(cls.shell)
        cls.home = root / "홈 폴더 #100%"
        cls.home.mkdir()
        cls.tools = root / "bin"
        cls.tools.mkdir()
        (cls.tools / "sh").symlink_to("/bin/sh")
        recorder = cls.tools / "python3"
        recorder.write_text('#!/bin/sh\nprintf "%s\\n" "$PWD" "$@" >> "$HOME/argv"\n')
        recorder.chmod(0o700)

    def setUp(self):
        self.engine = QQmlEngine()
        self.warnings = []
        self.engine.warnings.connect(self.warnings.extend)
        self.engine.addImportPath(str(ROOT / "tests/qml/stubs"))
        self.component = QQmlComponent(self.engine)
        self.component.setData(self.qml.encode(), QUrl.fromLocalFile(str(self.shell / "ShortcutFixture.qml")))
        self.assertTrue(self.component.isReady(), self.component.errorString())
        self.root = self.component.create()
        self.assertIsNotNone(self.root)
        self.invoke = getattr(self.root.findChild(QObject, "ipc"), self.method)
        self.bridge = self.root.findChild(QObject, "homeFolderRequest")
        self.worker = self.bridge.findChild(QObject, "bridgeWorker")

    def tearDown(self):
        self.root.deleteLater()
        self.component.deleteLater()
        self.engine.deleteLater()
        self.app.sendPostedEvents(None, QEvent.DeferredDelete)
        self.assertEqual([e.toString() for e in self.warnings], [])

    def finish(self, code, output):
        stream = self.worker.property("stdout")
        stream.setProperty("text", output)
        stream.streamFinished.emit()
        self.worker.setProperty("running", False)
        self.worker.exited.emit(code, 0)
        self.app.processEvents()
        self.assertFalse(self.bridge.property("running"))

    def test_super_e_opens_home_once_with_packaged_or_separate_daemon(self):
        # A separate prefix/bin has no adjacent app. The installed shell
        # directory must still lead to Files if the default needs an absent tool.
        external = self.tools / "marshmallow-daemon"
        shutil.copy2(self.daemon, external)
        log = self.home / "argv"
        for serial, daemon in enumerate((self.daemon, external), 1):
            with self.subTest(daemon=daemon):
                self.bridge.setProperty("daemon", str(daemon))
                self.assertTrue(self.invoke())
                self.assertFalse(self.invoke(), "duplicate while pending")
                self.assertTrue(self.root.property("notice"))
                self.root.setProperty("notice", "")
                command = self.worker.property("command").toVariant()
                self.assertEqual(command, [str(daemon), "--helper", "open-folder", "~"])
                env = {"HOME": str(self.home), "PATH": str(self.tools), "LANG": "C.UTF-8",
                       "XDG_CONFIG_DIRS": str(self.home), "XDG_DATA_DIRS": str(self.home),
                       "DBUS_SESSION_BUS_ADDRESS": "disabled:"}
                if daemon == external:
                    env["MARSHMALLOW_SHELL_DIR"] = str(self.shell)
                    apps = self.home / "applications"
                    apps.mkdir()
                    (apps / "org.example.Folders.desktop").write_text(
                        "[Desktop Entry]\nName=Folders\nType=Application\nDBusActivatable=true\nMimeType=inode/directory;\n")
                    (self.home / "mimeapps.list").write_text(
                        "[Default Applications]\ninode/directory=org.example.Folders.desktop;\n")
                result = subprocess.run(command, env=env, capture_output=True, text=True, timeout=10)
                self.finish(result.returncode, result.stdout)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                value = json.loads(result.stdout)["value"]
                self.assertEqual(value["route"], "marshmallow")
                self.assertEqual(value["default"]["skipped"], "launcher-unavailable" if daemon == external else "no-default")
                self.assertEqual(self.root.property("notice"), "")
                self.assertEqual(self.bridge.property("serial"), serial)
                # The helper can return before a detached child has written its last argument.
                deadline = time.monotonic() + 3
                while time.monotonic() < deadline:
                    if log.exists() and log.read_bytes().endswith(os.fsencode(self.home) + b"\n"):
                        break
                    time.sleep(0.02)
                self.assertEqual(log.read_text().splitlines(), [
                    str(self.shell.parent), "-E", "-s", "-B", "-m", "apps.native", "files", "--", str(self.home)])
                log.unlink()

    def test_unconfirmed_handoff_is_not_a_success_or_a_second_launch(self):
        for serial, reply in enumerate(({"ok": False, "error": "file-manager-open-unknown"},
                                        {"ok": True, "value": {}}, None), 1):
            with self.subTest(reply=reply):
                self.root.setProperty("notice", "")
                self.assertTrue(self.invoke())
                self.finish(1 if reply and not reply["ok"] else 0, json.dumps(reply))
                self.assertIn("열린 창", self.root.property("notice"))
                self.assertEqual(self.bridge.property("serial"), serial)


if __name__ == "__main__":
    unittest.main()
