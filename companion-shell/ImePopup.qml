// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import Quickshell
import Quickshell.Wayland

// Never request keyboard focus. Candidates are sent to Fcitx, which owns
// the actual text input context. Placement is clamped to a single output.
PanelWindow {
    id: popup
    required property var theme
    required property var targetScreen
    required property var ime
    property string ownerOutput: ""
    readonly property var rect: ime && ime.state ? ime.state.rect : [0, 0, 0, 0]
    readonly property bool hasSpot: rect[2] > 0 || rect[3] > 0 || rect[0] !== 0 || rect[1] !== 0
    readonly property real localX: rect[0] - targetScreen.x
    readonly property real localY: rect[1] - targetScreen.y
    readonly property real edge: 8
    screen: targetScreen
    visible: !!ime && ime.showPanel && ownerOutput === String(targetScreen.name)
    anchors.top: true
    anchors.left: true
    implicitWidth: Math.max(1, Math.min(360, targetScreen.width - 2 * edge))
    implicitHeight: Math.max(1, Math.min(targetScreen.height - 2 * edge, content.implicitHeight + 20))
    margins.left: Math.max(edge, Math.min(targetScreen.width - implicitWidth - edge, hasSpot ? localX : 12))
    margins.top: {
        const below = hasSpot ? localY + Math.max(16, rect[3]) + 6 : 48;
        const above = localY - implicitHeight - 6;
        return Math.max(edge, Math.min(targetScreen.height - implicitHeight - edge,
            below + implicitHeight <= targetScreen.height - edge ? below : above));
    }
    color: "transparent"
    exclusionMode: ExclusionMode.Ignore
    mask: Region { item: face; radius: face.radius }
    WlrLayershell.namespace: "dock"
    WlrLayershell.layer: WlrLayer.Overlay
    WlrLayershell.keyboardFocus: WlrKeyboardFocus.None
    // A touch/mouse gesture belongs to the lookup revision visible when it
    // starts, not whatever table Fcitx has published by the time it ends.
    component LookupButton: TouchButton {
        property string lookupAction: ""
        property int candidateIndex: -1
        property var pressedRevision: null
        focusPolicy: Qt.NoFocus
        onPressed: pressedRevision = popup.ime && popup.ime.state ? popup.ime.state.revision : null
        onCanceled: pressedRevision = null
        onClicked: {
            // An accessibility activation may arrive without a pointer press.
            const revision = pressedRevision !== null ? pressedRevision
                : popup.ime && popup.ime.state ? popup.ime.state.revision : null;
            pressedRevision = null;
            if (popup.ime) popup.ime.send(lookupAction, candidateIndex, revision);
        }
    }
    MaterialSurface {
        id: face
        anchors.fill: parent
        theme: popup.theme
        radius: 18
        decorative: false
        color: popup.theme.paper
        border.color: popup.theme.stroke
        border.width: 1
        Flickable {
            anchors.fill: parent
            anchors.margins: 10
            contentHeight: content.implicitHeight
            contentWidth: width
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            ColumnLayout {
                id: content
                width: parent.width
                spacing: 6
                ToolLabel {
                    theme: popup.theme
                    heading: true
                    visible: !!popup.ime && popup.ime.showStatus
                    text: popup.ime && popup.ime.state ? popup.ime.state.label : ""
                }
                ToolLabel {
                    theme: popup.theme
                    visible: !!popup.ime && !!popup.ime.state && popup.ime.state.preeditVisible
                    text: popup.ime && popup.ime.state ? popup.ime.state.preedit : ""
                }
                ToolLabel {
                    theme: popup.theme
                    visible: !!popup.ime && !!popup.ime.state && popup.ime.state.auxVisible
                    text: popup.ime && popup.ime.state ? popup.ime.state.aux : ""
                }
                Repeater {
                    model: popup.ime && popup.ime.hasLookup ? popup.ime.state.rows : []
                    LookupButton {
                        required property var modelData
                        theme: popup.theme
                        Layout.fillWidth: true
                        text: (modelData.label ? modelData.label + "  " : "") + modelData.text
                        enabled: !!modelData.label
                        accent: popup.ime.state.cursor === modelData.index
                        lookupAction: "select"
                        candidateIndex: modelData.index
                    }
                }
                RowLayout {
                    Layout.fillWidth: true
                    visible: !!popup.ime && popup.ime.hasLookup && (popup.ime.state.previous || popup.ime.state.following)
                    LookupButton {
                        theme: popup.theme
                        text: "이전"
                        Layout.fillWidth: true
                        enabled: !!popup.ime && popup.ime.hasLookup && popup.ime.state.previous
                        lookupAction: "prev"
                    }
                    LookupButton {
                        theme: popup.theme
                        text: "다음"
                        Layout.fillWidth: true
                        enabled: !!popup.ime && popup.ime.hasLookup && popup.ime.state.following
                        lookupAction: "next"
                    }
                }
            }
        }
    }
}
