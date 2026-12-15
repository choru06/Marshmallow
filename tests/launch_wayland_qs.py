#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Exercise an installed AppLauncher on a private Marshmallow Wayland socket."""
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
import "app-launch" as Launch

ShellRoot {
    id: root
    readonly property var entry: DesktopEntries.applications.values.find(e => e.id === "org.test.Repair")
    property int failures: 0
    property bool started: false

    function fail(reason) {
        console.error("MM_LAUNCH_FAIL", reason)
        Qt.quit()
    }
    function begin() {
        if (started || !entry) return
        started = true
        if (Qt.platform.pluginName !== "wayland" || Quickshell.env("DISPLAY")
                || entry.command[0] !== "mm-repaired" || StandardPaths.findExecutable("mm-repaired").toString())
            return fail("unexpected platform or initial executable")
        launcher.launch(entry, false, "")
        if (failures !== 1) return fail("expected one immediate failure")
        repair.running = true
    }
    Launch.AppLauncher {
        id: launcher
        onLaunchFailed: (appId, name, message) => {
            if (appId !== "org.test.Repair" || name !== "복구 확인" || !message || ++root.failures !== 1)
                root.fail("incorrect failure")
        }
    }
    Process {
        id: repair
        command: ["/bin/ln", "-s", Quickshell.env("MM_RECORDER"), Quickshell.env("MM_PROGRAM")]
        onExited: (code, status) => {
            if (code || status || !StandardPaths.findExecutable("mm-repaired").toString())
                return root.fail("repair failed")
            // Exercise a deliberate second click, without a fresh catalog or shell.
            launcher.launch(root.entry, false, "")
            if (root.failures !== 1 || launcher.hasPendingProfile(root.entry.id))
                return root.fail("retry rejected or queued")
            console.log("MM_LAUNCH_RETRIED")
            Qt.quit()
        }
    }
    onEntryChanged: Qt.callLater(begin)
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
    with running(work, env, env["MARSHMALLOW_COMPOSITOR_BIN"], "--backend", "headless", "--no-autostart",
                 "--config", config, "--socket", SOCKET) as compositor:
        wait_for("Wayland socket", compositor, (Path(env["XDG_RUNTIME_DIR"]) / SOCKET).is_socket)
        env["WAYLAND_DISPLAY"] = SOCKET
        result = subprocess.run(["qs", "--no-color", "--path", fixture], cwd=work, env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=20)
        if (result.returncode or result.stdout.count("qml: MM_LAUNCH_RETRIED") != 1
                or "MM_LAUNCH_FAIL" in result.stdout or "ERROR qml:" in result.stdout):
            raise RuntimeError(result.stdout)
        expected = ["1", "once", str(directory), "wayland", "wayland", SOCKET, "unset"]
        wait_for("retry receipt", compositor,
                 lambda: receipt.exists() and receipt.read_bytes().count(b"\n") >= len(expected))
        if receipt.read_text().splitlines() != expected:
            raise ValueError("expected one direct launch preserving arguments, working directory and Wayland")
        print("PASS: Wayland Quickshell reported missing command once; one direct retry receipt")


if __name__ == "__main__":
    if os.geteuid() == 0:
        raise ValueError("run as an unprivileged user")
    with tempfile.TemporaryDirectory(prefix="mm-launch-", dir="/tmp") as tmp:
        scenario(Path(tmp))
