#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Check BridgeProcess environment writes and completion with real Quickshell."""
import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
PASS = "MARSHMALLOW_BRIDGE_QS_PASS"
PROBE = """import json, os
keys = ("MM_BRIDGE_KEEP", "MM_BRIDGE_REMOVE", "MM_BRIDGE_EMPTY", "MM_BRIDGE_ONCE")
print(json.dumps({"ok": True, "value": [os.environ.get(key) for key in keys]}))
"""
SHELL = r'''
pragma ComponentBehavior: Bound
import QtQuick
import Quickshell

ShellRoot {
    id: root
    property int finishedCount: 0
    property bool failed: false
    readonly property string payload: "한글 \"따옴표\" $HOME\n값"
    readonly property var command: [
        Quickshell.env("MM_BRIDGE_PYTHON"), "-E", "-s", "-B", "-c",
        Quickshell.env("MM_BRIDGE_PROBE")
    ]

    function fail(reason) {
        failed = true;
        console.error("MARSHMALLOW_BRIDGE_QS_FAIL: " + reason);
        Qt.quit();
    }

    function begin() {
        try {
            if (!bridge.startWithEnvironment(command, {
                MM_BRIDGE_KEEP: "override",
                MM_BRIDGE_REMOVE: null,
                MM_BRIDGE_EMPTY: "",
                MM_BRIDGE_ONCE: payload
            })) return fail("first launch rejected");
            if (!bridge.running || bridge.start(command)) return fail("overlapping launch accepted");
        } catch (error) {
            fail("first launch: " + error);
        }
    }

    BridgeProcess {
        id: bridge
        timeoutMs: 5000
        onFinished: (result) => {
            if (root.failed) return;
            const count = ++root.finishedCount;
            if (running || serial !== count || count > 2)
                return root.fail("unexpected completion lifecycle");
            const expected = count === 1
                ? ["override", null, "", root.payload]
                : ["inherited", "present", "nonempty", null];
            if (!result || result.ok !== true || JSON.stringify(result.value) !== JSON.stringify(expected))
                return root.fail("child environment mismatch at launch " + count);
            if (count === 1) {
                try {
                    if (!start(root.command)) root.fail("restart from finished rejected");
                } catch (error) {
                    root.fail("second launch: " + error);
                }
            } else Qt.callLater(() => {
                if (!root.failed) {
                    console.log("MARSHMALLOW_BRIDGE_QS_PASS");
                    Qt.quit();
                }
            });
        }
    }

    Component.onCompleted: Qt.callLater(() => root.begin())
}
'''


def run(qs, library_path, qml_import_path):
    with tempfile.TemporaryDirectory(prefix="mm-qs-", dir="/tmp") as tmp:
        work = Path(tmp)
        env = {
            "PATH": os.defpath,
            "LANG": "C.UTF-8",
            "QT_QPA_PLATFORM": "offscreen",
            "QT_QUICK_BACKEND": "software",
            "DBUS_SESSION_BUS_ADDRESS": "disabled:",
            "DBUS_SYSTEM_BUS_ADDRESS": "disabled:",
            "MM_BRIDGE_KEEP": "inherited",
            "MM_BRIDGE_REMOVE": "present",
            "MM_BRIDGE_EMPTY": "nonempty",
            "MM_BRIDGE_PYTHON": sys.executable,
            "MM_BRIDGE_PROBE": PROBE,
        }
        for key in ("HOME", "XDG_CACHE_HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_RUNTIME_DIR",
                    "XDG_STATE_HOME", "XDG_CONFIG_DIRS", "XDG_DATA_DIRS"):
            path = work / key.lower()
            path.mkdir(mode=0o700)
            env[key] = str(path)
        # Optional, explicit runtime paths for running a verified extracted package.
        if library_path:
            env["LD_LIBRARY_PATH"] = library_path
        if qml_import_path:
            env["QML_IMPORT_PATH"] = qml_import_path
        for file in ("BridgeProcess.qml", "BridgeRequestLogic.js"):
            shutil.copyfile(ROOT / "companion-shell" / file, work / file)
        shell = work / "shell.qml"
        shell.write_text(SHELL, encoding="utf-8")
        result = subprocess.run([qs, "--no-color", "--path", str(shell)], cwd=work, env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, encoding="utf-8", timeout=20)
        output = result.stdout
        if (result.returncode or len(re.findall(r"\b" + PASS + r"\s*$", output, re.MULTILINE)) != 1
                or "MARSHMALLOW_BRIDGE_QS_FAIL" in output
                or re.search(r"(?:BridgeProcess|shell)\.qml(?:\[-?\d+:-?\d+\]:|:\d+(?::\d+)?:)", output)):
            raise RuntimeError(f"real Quickshell bridge test failed (exit {result.returncode}):\n{output}")
        print("PASS: real Quickshell inherited, overridden, unset and empty environment; clean restart")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--quickshell", default="qs")
    parser.add_argument("--library-path")
    parser.add_argument("--qml-import-path")
    args = parser.parse_args()
    qs = shutil.which(args.quickshell)
    if qs is None:
        parser.error("real Quickshell (qs) is required")
    try:
        run(str(Path(qs).absolute()), args.library_path, args.qml_import_path)
    except (OSError, subprocess.TimeoutExpired, RuntimeError) as error:
        sys.exit(str(error))


if __name__ == "__main__":
    main()
