// SPDX-License-Identifier: MIT
import QtQuick
import Quickshell
import Quickshell.Wayland

// One full-screen overlay per output while the shared IdleScreenState is
// veiled. An empty input region and no keyboard focus: pointer, touch and
// keys reach the windows below, and that input itself ends the idle period.
PanelWindow {
    id: window
    property var targetScreen: null
    property var theme: null
    property var idleScreen: null
    readonly property bool wanted: !!targetScreen && !!idleScreen && idleScreen.veiled === true
    screen: targetScreen
    // Mapped only while veiled (and while the veil eases out, which is instant).
    visible: wanted || veil.visible
    anchors.top: true
    anchors.bottom: true
    anchors.left: true
    anchors.right: true
    color: "transparent"
    exclusionMode: ExclusionMode.Ignore
    mask: Region {}
    WlrLayershell.layer: WlrLayer.Overlay
    WlrLayershell.namespace: "marshmallow-idle-dim"
    WlrLayershell.keyboardFocus: WlrKeyboardFocus.None
    IdleDimVeil {
        id: veil
        anchors.fill: parent
        theme: window.theme
        shown: window.wanted
    }
}
