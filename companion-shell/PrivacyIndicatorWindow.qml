// SPDX-License-Identifier: MIT
import QtQuick
import Quickshell
import Quickshell.Wayland

// The privacy chip's own top-bar surface, just left of the status chip, so the
// status chip and its window stay as they are. Up only while something is in use
// or the shell's own recording chip (RecordingChip.qml, to its left) is up; it
// takes keys only while the list is open or that chip is up (on demand).
PanelWindow {
    id: window
    required property var targetScreen
    required property var theme
    // MediaPrivacyState, or null.
    property var privacy: null
    // RecordingState, or null.
    property var recording: null
    // From the screen's right edge to the status chip's left edge, gap included.
    property real rightInset: 0
    property real pillY: 8
    screen: targetScreen
    readonly property bool privacyShown: !!privacy && privacy.active === true
    visible: privacyShown || recordingChip.shown
    anchors.top: true
    anchors.right: true
    margins.top: 0
    margins.right: Math.max(0, Math.round(rightInset))
    implicitWidth: Math.max(1, chips.implicitWidth)
    implicitHeight: Math.max(1, chips.implicitHeight)
    color: "transparent"
    mask: Region {
        Region { item: indicator }
        Region { item: recordingChip }
    }
    exclusionMode: ExclusionMode.Ignore
    WlrLayershell.namespace: "dock"
    WlrLayershell.layer: WlrLayer.Overlay
    WlrLayershell.keyboardFocus: indicator.expanded || recordingChip.shown ? WlrKeyboardFocus.OnDemand : WlrKeyboardFocus.None
    Row {
        id: chips
        spacing: recordingChip.shown && indicator.shown ? 8 : 0
        RecordingChip {
            id: recordingChip
            width: implicitWidth
            height: implicitHeight
            theme: window.theme
            recording: window.recording
            pillY: window.pillY
        }
        PrivacyIndicator {
            id: indicator
            width: implicitWidth
            height: implicitHeight
            theme: window.theme
            entries: window.privacyShown ? window.privacy.entries : []
            unknownNote: window.privacy ? window.privacy.unknownNote : ""
            pillY: window.pillY
        }
    }
}
