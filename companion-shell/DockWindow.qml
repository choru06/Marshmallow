// SPDX-License-Identifier: MIT
import QtQuick
import Quickshell
import Quickshell.Wayland

PanelWindow {
    required property var output
    required property Item bodyItem
    required property Item bubbleItemForMask
    required property Item edgeItem
    required property bool menuVisible
    required property bool shown
    required property bool blurEnabled
    required property bool keyboardGranted
    required property bool keyboardRequested

    screen: output
    anchors.bottom: true
    color: "transparent"
    mask: Region {
        Region {
            // The bubble scales around its lower centre. The native
            // input region follows the same bounded paint pose.
            x: Math.round(bubbleItemForMask.x + bubbleItemForMask.width * (1 - bubbleItemForMask.scale) / 2)
            y: Math.round(bubbleItemForMask.y + bubbleItemForMask.height * (1 - bubbleItemForMask.scale) + bubbleItemForMask.paintLift)
            width: menuVisible ? Math.round(bubbleItemForMask.width * bubbleItemForMask.scale) : 0
            height: menuVisible ? Math.round(bubbleItemForMask.height * bubbleItemForMask.scale) : 0
            radius: Math.round(bubbleItemForMask.radius * bubbleItemForMask.scale)
        }
        Region {
            id: dockHit
            // Bottom-centred visual transform; keep the native hit and
            // blur region aligned with the scaled surface.
            x: Math.round(bodyItem.x + bodyItem.width * (1 - bodyItem.scale) / 2)
            y: Math.round(bodyItem.y + bodyItem.height * (1 - bodyItem.scale))
            width: shown ? Math.round(bodyItem.width * bodyItem.scale) : 0
            height: shown ? Math.round(bodyItem.height * bodyItem.scale) : 0
            radius: Math.round(bodyItem.radius * bodyItem.scale)
        }
        Region { item: edgeItem }
    }
    BackgroundEffect.blurRegion: blurEnabled && shown ? dockHit : null
    exclusionMode: ExclusionMode.Ignore
    WlrLayershell.namespace: "dock"
    WlrLayershell.keyboardFocus: keyboardGranted ? WlrKeyboardFocus.Exclusive
                                 : keyboardRequested && shown ? WlrKeyboardFocus.OnDemand : WlrKeyboardFocus.None
    WlrLayershell.layer: WlrLayer.Overlay
}
