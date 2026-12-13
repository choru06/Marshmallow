// SPDX-License-Identifier: MIT
import QtQuick
import Quickshell
import Quickshell.Wayland

// The privacy chip's own top-bar surface, just left of the status chip, so the
// status chip and its window stay as they are. Up only while something is in use;
// it takes keys only while its list is open.
PanelWindow {
    id: window
    required property var targetScreen
    required property var theme
    // MediaPrivacyState, or null.
    property var privacy: null
    // From the screen's right edge to the status chip's left edge, gap included.
    property real rightInset: 0
    property real pillY: 8
    screen: targetScreen
    visible: !!privacy && privacy.active === true
    anchors.top: true
    anchors.right: true
    margins.top: 0
    margins.right: Math.max(0, Math.round(rightInset))
    implicitWidth: Math.max(1, indicator.implicitWidth)
    implicitHeight: Math.max(1, indicator.implicitHeight)
    color: "transparent"
    mask: Region { item: indicator }
    exclusionMode: ExclusionMode.Ignore
    WlrLayershell.namespace: "dock"
    WlrLayershell.layer: WlrLayer.Overlay
    WlrLayershell.keyboardFocus: indicator.expanded ? WlrKeyboardFocus.OnDemand : WlrKeyboardFocus.None
    PrivacyIndicator {
        id: indicator
        width: implicitWidth
        height: implicitHeight
        theme: window.theme
        entries: window.privacy ? window.privacy.entries : []
        unknownNote: window.privacy ? window.privacy.unknownNote : ""
        pillY: window.pillY
    }
}
