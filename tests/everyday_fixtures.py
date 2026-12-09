#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Isolated imports for the production everyday tools; never opens real services."""
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parents[1]


def prepare(work: Path):
    shutil.copytree(ROOT / "companion-shell", work / "shell")
    imports = work / "imports"
    shutil.copytree(ROOT / "tests/qml/stubs", imports)
    singleton = imports / "Quickshell/Quickshell.qml"
    text = singleton.read_text()
    if "clipboardText" not in text:
        singleton.write_text(text.replace("QtObject {", 'QtObject {\n    property string clipboardText: ""'))
    # Surface.qml compiles each page's component. These existing pages and external
    # services are outside this suite; the Surface, Controls and all new UI are real.
    for name in ("Launcher", "Windows", "Notifications", "Memo", "Tips"):
        (work / "shell" / f"{name}.qml").write_text(
            "import QtQuick\nItem { required property var stateModel; property bool operationBusy: false; implicitHeight: 200 }\n")
    (work / "shell/AppearanceSettings.qml").write_text(
        "import QtQuick\nItem { required property var theme; property bool blurAvailable: false; signal switchNotifier(bool toShell) }\n")
    (work / "shell/MediaCard.qml").write_text(
        "import QtQuick\nItem { required property var theme; property bool present: false }\n")
    for name in ("EverydayTheme.qml", "EverydayState.qml", "EverydayShowcase.qml", "tst_everyday_tools.qml"):
        shutil.copy2(ROOT / "tests/qml" / name, work / name)
    return imports
