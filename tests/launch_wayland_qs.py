#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Exercise an installed AppLauncher on a private Marshmallow Wayland socket."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time

from folder_nested import ROOT, prepare, running

SOCKET = "mm-launch"
SHELL = r'''
import QtQuick
import QtCore
import Quickshell
import Quickshell.Io
import "." as Shell
import "app-launch" as Launch

ShellRoot {
    id: root
    readonly property var entry: DesktopEntries.applications.values.find(e => e.id === "org.test.Repair")
    readonly property var helper: DesktopEntries.applications.values.find(e => e.id === "org.test.NoWindow")
    property bool started: false
    property bool finished: false
    property int accepted: 0
    property int failures: 0
    property var retry: null
    Shell.Config { id: config }
    Shell.DockState {
        id: scene
        host: scene
        targetScreen: Quickshell.screens[0]
        theme: config
        dockPanel: null
        legacyWindowState: null
        startHintTimer: Timer {}
        sheetVisible: page !== ""
        sheetItem: drawer.item
        actionRunning: false
        sharedAppLauncher: Launch.AppLauncher {}
        function showNotice(message, action) {
            if (action && action.kind === "launch") root.retry = action
        }
    }
    Loader {
        id: drawer
        active: false
        width: 800; height: 800
        sourceComponent: Shell.Launcher { stateModel: scene }
    }
    function choose(app) {
        scene.page = "apps"
        drawer.active = true
        drawer.item.launch(app)
        drawer.active = false
        if (scene.page !== "" || drawer.item) fail("drawer did not close")
    }
    function fail(reason) {
        console.error("MM_LAUNCH_FAIL", reason)
        Qt.quit()
    }
    function begin() {
        if (started || !entry || !helper) return
        started = true
        if (!config.settingsLoaded || !config.settingsWritable || config.editingOptions.recentApps.length)
            return fail("not a fresh isolated config")
        if (Qt.platform.pluginName !== "wayland" || Quickshell.env("DISPLAY")
                || entry.command[0] !== "mm-repaired" || StandardPaths.findExecutable("mm-repaired").toString())
            return fail("unexpected platform or initial executable")
        choose(entry)
        if (failures !== 1 || !retry) return fail("missing refusal or retry")
        if (config.editingOptions.recentApps.length)
            return fail("refusal entered Recents: " + JSON.stringify(config.editingOptions.recentApps))
        repair.running = true
    }
    Connections {
        target: scene.appLauncher
        function onLaunchFailed(appId, name, message) {
            if (appId !== "org.test.Repair" || name !== "복구 확인" || !message || ++root.failures !== 1)
                root.fail("incorrect failure")
        }
        function onProfileLaunchAccepted(appId) {
            if (appId !== root.helper.id || drawer.item || ++root.accepted !== 1)
                return root.fail("wrong helper acceptance")
            Qt.callLater(root.finish)
        }
    }
    function finish() {
        if (finished || config.optionsSaving || !accepted) return
        const ids = config.editingOptions.recentApps
        if (failures !== 1 || ids.length !== 2 || ids[0] !== helper.id || ids[1] !== entry.id)
            return fail("wrong accepted history: " + JSON.stringify(ids))
        finished = true
        console.log("MM_LAUNCH_RETRIED")
        Qt.quit()
    }
    Connections {
        target: config
        function onOptionsSavingChanged() {
            if (!config.optionsSaving && root.accepted) Qt.callLater(root.finish)
        }
    }
    Process {
        id: repair
        command: ["/bin/ln", "-s", Quickshell.env("MM_RECORDER"), Quickshell.env("MM_PROGRAM")]
        onExited: (code, status) => {
            if (code || status || !StandardPaths.findExecutable("mm-repaired").toString())
                return root.fail("repair failed")
            // Use the surviving retry, not a fresh catalog or reopened drawer.
            root.retry.run()
            if (root.failures !== 1 || scene.appLauncher.hasPendingProfile(root.entry.id)
                    || config.editingOptions.recentApps.join() !== root.entry.id)
                return root.fail("retry rejected, queued or not recorded")
            root.choose(root.helper)
            if (config.editingOptions.recentApps.join() !== root.entry.id)
                return root.fail("queued helper entered Recents before acceptance")
        }
    }
    onEntryChanged: Qt.callLater(begin)
    onHelperChanged: Qt.callLater(begin)
    Component.onCompleted: Qt.callLater(begin)
}
'''


def wait_for(label, compositor, ready):
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if compositor.poll() is not None:
            raise RuntimeError("compositor exited before " + label)
        if ready():
            return
        time.sleep(.05)
    raise RuntimeError("timeout: " + label)


def scenario(work):
    paths = {tool: shutil.which(tool) for tool in ("qs", "sh", "gio", "busctl")}
    paths["marshmallow-compositor"] = ROOT / "compositor/target/debug/marshmallow-compositor"
    paths["marshmallow-daemon"] = ROOT / "companion-shell/standalone/rust/target/debug/marshmallow-daemon"
    env, config, shell = prepare(work, paths, configured=False)
    fixture = shell.with_name("launch-check.qml")
    fixture.write_text(SHELL)
    directory = work / "실행 경로"
    directory.mkdir()
    receipt = directory / "receipt"
    recorder = work / "recorder"
    recorder.write_text(
        '#!/bin/sh\nset -eu\n'
        'printf "%s\\n" "$#" "$1" "$PWD" "$XDG_SESSION_TYPE" "$QT_QPA_PLATFORM" '
        '"$WAYLAND_DISPLAY" "${DISPLAY-unset}" >> receipt\n')
    recorder.chmod(0o700)
    env.update(DBUS_SESSION_BUS_ADDRESS="disabled:", MM_RECORDER=str(recorder),
               MM_PROGRAM=str(work / "bin/mm-repaired"))
    apps = Path(env["XDG_DATA_HOME"]) / "applications"
    apps.mkdir(exist_ok=True)
    (apps / "org.test.Repair.desktop").write_text(
        "[Desktop Entry]\nType=Application\nName=복구 확인\nExec=mm-repaired once %U\n"
        f"Path={directory}\n")
    background = work / "bin/mm-background"
    background.write_text('#!/bin/sh\nset -eu\nprintf "%s\\n" "$#" "$1" >> background.receipt\n')
    background.chmod(0o700)
    helper = apps / "org.test.NoWindow.desktop"
    helper.write_text("[Desktop Entry]\nType=Application\nName=백그라운드\nExec=mm-background %k\n"
                      f"Path={directory}\n")
    with running(work, env, env["MARSHMALLOW_COMPOSITOR_BIN"], "--backend", "headless", "--no-autostart",
                 "--config", config, "--socket", SOCKET) as compositor:
        wait_for("Wayland socket", compositor, (Path(env["XDG_RUNTIME_DIR"]) / SOCKET).is_socket)
        env["WAYLAND_DISPLAY"] = SOCKET
        result = subprocess.run(["qs", "--no-color", "--path", fixture], cwd=work, env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=20)
        if (result.returncode or result.stdout.count("qml: MM_LAUNCH_RETRIED") != 1
                or "MM_LAUNCH_FAIL" in result.stdout or "ERROR qml:" in result.stdout
                or "WARN qml:" in result.stdout or "TypeError:" in result.stdout or "ReferenceError:" in result.stdout):
            raise RuntimeError(result.stdout)
        expected = ["1", "once", str(directory), "wayland", "wayland", SOCKET, "unset"]
        wait_for("retry receipt", compositor,
                 lambda: receipt.exists() and receipt.read_bytes().count(b"\n") >= len(expected))
        if receipt.read_text().splitlines() != expected:
            raise ValueError("expected one direct launch preserving arguments, working directory and Wayland")
        background_receipt = directory / "background.receipt"
        wait_for("helper receipt", compositor,
                 lambda: background_receipt.exists() and background_receipt.read_bytes().count(b"\n") >= 2)
        if background_receipt.read_text().splitlines() != ["1", str(helper)]:
            raise ValueError("expected one helper launch with the exact desktop path")
        saved = json.loads((Path(env["XDG_CONFIG_HOME"]) / "marshmallow-touch.json").read_text())
        if saved["recentApps"] != ["org.test.NoWindow", "org.test.Repair"]:
            raise ValueError("unexpected persisted menu history")
        print("PASS: Wayland menu refused, then recorded retry and accepted background helper after close")
        print("PASS: Wayland Quickshell reported missing command once; one direct retry receipt")


if __name__ == "__main__":
    if os.geteuid() == 0:
        raise ValueError("run as an unprivileged user")
    with tempfile.TemporaryDirectory(prefix="mm-launch-", dir="/tmp") as tmp:
        scenario(Path(tmp))
