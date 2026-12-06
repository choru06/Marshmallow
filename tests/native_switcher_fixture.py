# SPDX-License-Identifier: MIT
"""Adapt only the layer-shell host for real Qt Quick input and geometry tests."""
from pathlib import Path


def prepare_native_switcher_fixture(source_path: Path, destination: Path) -> None:
    source = source_path.read_text(encoding="utf-8")

    def replace(old, new):
        nonlocal source
        if source.count(old) != 1:
            raise ValueError("NativeSwitcher host changed: " + old)
        source = source.replace(old, new, 1)

    replace("import Quickshell.Wayland\n", "")
    replace("Scope {\n    id: switcher", "Item {\n    id: switcher\n"
            "    width: targetScreen.width\n    height: targetScreen.height")
    replace("    PanelWindow {\n        id: window\n"
            "        screen: switcher.targetScreen\n"
            "        anchors { left: true; right: true; top: true; bottom: true }",
            "    Item {\n        id: window\n        anchors.fill: parent")
    replace('        color: "transparent"\n        exclusionMode: ExclusionMode.Ignore\n'
            '        // Input only while it is meant to be used; a closing strip passes taps through.\n'
            '        mask: Region {\n'
            '            width: switcher.shown ? window.width : 0\n'
            '            height: switcher.shown ? window.height : 0\n'
            '        }\n'
            '        WlrLayershell.namespace: "dock"\n'
            '        WlrLayershell.layer: WlrLayer.Overlay\n'
            '        WlrLayershell.keyboardFocus: switcher.shown ? WlrKeyboardFocus.Exclusive : WlrKeyboardFocus.None\n',
            '')
    destination.write_text(source, encoding="utf-8")
