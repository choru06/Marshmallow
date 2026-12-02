#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Exercise the production popup stack in a real Qt Quick Window.

Only the Quickshell window/layer declarations are adapted. Card layout, pointer
handlers, reading timers and scrolling come from ToastStack.qml on every run.
The input-region coordinates are retained, but compositor hit testing still
requires a native Wayland smoke test.
"""
from pathlib import Path
import re


def prepare_toast_stack_fixture(source_path: Path, destination: Path) -> None:
    source = source_path.read_text(encoding="utf-8")
    source = re.sub(r"(?m)^import Quickshell(?:\.Wayland)?\n", "", source)
    source = source.replace("PanelWindow {", "Window {", 1)
    source = re.sub(r"(?m)^    (?:screen|anchors\.(?:top|right)|exclusionMode|WlrLayershell\.(?:namespace|keyboardFocus|layer)):[^\n]*\n", "", source)
    source = source.replace("    implicitWidth:", "    property real implicitWidth:", 1)
    source = source.replace("    implicitHeight:", "    property real implicitHeight:", 1)
    source = source.replace("    margins.top:", "    property real testTopMargin:", 1)
    source = source.replace("    margins.right:", "    property real testRightMargin:", 1)
    source = source.replace("margins.top", "testTopMargin").replace("margins.right", "testRightMargin")
    source = source.replace("    mask: Region {", "    readonly property QtObject inputRegion: MaskRegion {", 1)
    source = source.replace("    id: toasts\n", """    id: toasts
    width: implicitWidth
    height: implicitHeight
    x: shell.targetScreen.width - width - testRightMargin
    y: testTopMargin
    component MaskRegion: QtObject {
        property Item item: null
        property int x: item ? item.x : 0
        property int y: item ? item.y : 0
        property int width: item ? item.width : 0
        property int height: item ? item.height : 0
    }
""", 1)
    if 'objectName: "notificationPopupColumn"' not in source:
        source = source.replace("id: toastColumn\n", 'id: toastColumn\n        objectName: "notificationPopupColumn"\n', 1)
    if 'objectName: "notificationPopupCards"' not in source:
        source = source.replace("        Repeater {\n", '        Repeater {\n            objectName: "notificationPopupCards"\n', 1)
    destination.write_text(source, encoding="utf-8")
