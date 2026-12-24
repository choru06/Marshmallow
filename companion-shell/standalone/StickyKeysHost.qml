// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import Quickshell.Wayland
import "PolkitLogic.js" as Placement

// The window of the sticky keys indicator (StickyKeysIndicator.qml).
// shell.qml loads this only in the native session of the Marshmallow
// compositor, the one that reports what sticky keys is holding.
//
// One small layer surface on the output in use, and only while a modifier is
// held or mouse keys have something to tell. Its input region is empty and it never takes keyboard focus, so every
// click, tap and key goes to whatever is under it. It sits under the top row
// of chips, in the upper part of the screen: 화면 자판 along the bottom edge
// and the compositor's own display above it stay uncovered.
Scope {
    id: host
    // Bound by shell.qml after loading; nothing is drawn before it arrives.
    property var theme: null
    // The output in use.
    property string outputName: ""
    // CompositorInputState.sticky of the reader that is running.
    property var sticky: null
    // CompositorInputState.mouse of the same reader.
    property var mouse: null
    property var targetScreen: null

    function place() {
        const next = Placement.screenFor(Quickshell.screens, host.outputName, null);
        if (next !== host.targetScreen) host.targetScreen = next;
    }
    onOutputNameChanged: place()
    Component.onCompleted: place()
    Connections {
        target: Quickshell
        function onScreensChanged() { host.place(); }
    }

    Loader {
        active: host.theme !== null
        sourceComponent: PanelWindow {
            id: window
            screen: host.targetScreen
            visible: pill.shown && host.targetScreen !== null
            anchors.top: true
            // Below the chips' 48px touch row. The surface is a little larger
            // than the pill so its arrival pulse is not cut off.
            margins.top: 52
            implicitWidth: Math.max(1, pill.implicitWidth + 16)
            implicitHeight: Math.max(1, pill.implicitHeight + 8)
            color: "transparent"
            exclusionMode: ExclusionMode.Ignore
            mask: Region {}
            WlrLayershell.namespace: "dock"
            WlrLayershell.layer: WlrLayer.Overlay
            WlrLayershell.keyboardFocus: WlrKeyboardFocus.None

            StickyKeysIndicator {
                id: pill
                anchors.centerIn: parent
                theme: host.theme
                sticky: host.sticky
                mouse: host.mouse
            }
        }
    }
}
