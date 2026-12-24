// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import "StickyKeysLogic.js" as Logic

// The pill that says which modifiers sticky keys is holding: "Shift" for one
// that lasts until the next key, "Ctrl 고정" for one that stays until it is
// pressed again. It is up only while sticky keys is on and holds something,
// or while mouse keys keep a button down ("왼쪽 버튼 고정") or click a button
// other than the left one ("오른쪽 버튼").
//
// It only tells. There is nothing to press here and it never has focus;
// StickyKeysHost.qml puts it in a window that passes every click through.
Item {
    id: indicator
    required property var theme
    // CompositorInputState.sticky: {enabled, latched, locked}. Anything else is "off".
    property var sticky: null
    // CompositorInputState.mouse: {enabled, button, held}. Anything else is "off".
    property var mouse: null
    readonly property var entries: Logic.entries(sticky, mouse)
    readonly property bool shown: entries.length > 0
    readonly property string summary: Logic.summary(sticky, mouse)
    readonly property string signature: Logic.signature(sticky, mouse)
    readonly property bool motionAllowed: theme.motionEnabled === true && theme.reducedMotion !== true
    readonly property bool strong: theme.highContrast === true
    // True only during the short arrival pulse.
    readonly property bool pulsing: arrival.running
    implicitWidth: pill.width
    implicitHeight: pill.height
    visible: shown
    activeFocusOnTab: false
    Accessible.role: Accessible.StaticText
    Accessible.name: summary

    // A newly held or newly locked modifier or button draws the eye once.
    // Reduced motion keeps the pill still.
    onSignatureChanged: {
        // `signature` is the value that just changed; `shown` may not have followed yet.
        if (signature !== "" && motionAllowed) arrival.restart();
        else settle();
    }
    onMotionAllowedChanged: if (!motionAllowed) settle()
    function settle() {
        arrival.stop();
        pill.scale = 1;
    }

    Rectangle {
        id: pill
        objectName: "stickyKeysPill"
        width: caps.implicitWidth + 20
        height: 40
        radius: height / 2
        antialiasing: true
        color: indicator.theme.card
        border.width: indicator.strong ? 2 : 1
        border.color: indicator.strong ? indicator.theme.ink : indicator.theme.stroke

        Row {
            id: caps
            anchors.centerIn: parent
            spacing: 6
            Repeater {
                model: indicator.entries
                delegate: Rectangle {
                    id: cap
                    required property var modelData
                    objectName: "stickyKey-" + modelData.name
                    readonly property bool locked: modelData.locked === true
                    width: label.implicitWidth + 16
                    height: 28
                    radius: 8
                    antialiasing: true
                    // Locked is told by its word and its weight, not by colour alone.
                    color: cap.locked ? indicator.theme.tint : "transparent"
                    border.width: cap.locked ? 2 : 1
                    border.color: cap.locked || indicator.strong ? indicator.theme.ink : indicator.theme.stroke
                    Text {
                        id: label
                        anchors.centerIn: parent
                        text: cap.modelData.text
                        textFormat: Text.PlainText
                        color: indicator.theme.ink
                        font.family: indicator.theme.fontFamily
                        font.variableAxes: indicator.theme.fontAxes(cap.locked ? Font.Bold : Font.Normal)
                        font.weight: cap.locked ? Font.Bold : Font.Normal
                        font.pixelSize: indicator.theme.typeScale.control
                        Accessible.ignored: true
                    }
                }
            }
        }
        SequentialAnimation {
            id: arrival
            NumberAnimation { target: pill; property: "scale"; to: 1.06; duration: indicator.theme.duration(120); easing.type: Easing.OutCubic }
            NumberAnimation { target: pill; property: "scale"; to: 1; duration: indicator.theme.duration(220); easing.type: Easing.OutCubic }
        }
    }
}
