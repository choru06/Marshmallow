// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import Quickshell
import Quickshell.Wayland
import "ImeLookupLogic.js" as Lookup

// Never request keyboard focus. Candidates are sent to Fcitx, which owns
// the actual text input context. Placement is clamped to a single output.
PanelWindow {
    id: popup
    required property var theme
    required property var targetScreen
    required property var ime
    property string ownerOutput: ""
    readonly property var rect: ime && ime.state ? ime.state.rect : [0, 0, 0, 0]
    readonly property var pose: Lookup.popupGeometry(targetScreen ? targetScreen.width : 0,
        targetScreen ? targetScreen.height : 0, targetScreen ? targetScreen.x : 0,
        targetScreen ? targetScreen.y : 0, rect, content.implicitHeight + 20)
    screen: targetScreen
    visible: !!ime && ime.showPanel && !!targetScreen && pose.width > 0 && pose.height > 0
        && ownerOutput === String(targetScreen.name)
    anchors.top: true
    anchors.left: true
    implicitWidth: Math.max(1, pose.width)
    implicitHeight: Math.max(1, pose.height)
    margins.left: pose.x
    margins.top: pose.y
    color: "transparent"
    exclusionMode: ExclusionMode.Ignore
    mask: Region { item: face; radius: face.radius }
    WlrLayershell.namespace: "dock"
    WlrLayershell.layer: WlrLayer.Overlay
    WlrLayershell.keyboardFocus: WlrKeyboardFocus.None
    MaterialSurface {
        id: face
        anchors.fill: parent
        theme: popup.theme
        radius: 18
        decorative: false
        color: popup.theme.paper
        border.color: popup.theme.stroke
        border.width: 1
        ImeCandidateList {
            id: content
            anchors.fill: parent
            anchors.margins: Math.min(10, Math.max(0, (Math.min(face.width,face.height)-1)/2))
            theme: popup.theme
            ime: popup.ime
            ownerOutput: popup.ownerOutput
            presentationActive: popup.visible
        }
    }
}
