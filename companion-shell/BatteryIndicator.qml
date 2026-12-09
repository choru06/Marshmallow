// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import "BatteryLogic.js" as Logic

// A fixed footprint and semantic colors: the fill is proportional to the
// validated percentage; the separate plug means external power, not charging.
// The parent status button already provides the accessible name and hit target.
Item {
    id: glyph
    required property var theme
    property var reading: null
    readonly property var indicatorState: Logic.indicator(reading)
    readonly property bool warning: indicatorState !== null && indicatorState.warningLevel > 0
    readonly property color tone: warning ? theme.berry : theme.ink
    implicitWidth: 26
    implicitHeight: 18
    visible: indicatorState !== null
    Accessible.ignored: true

    Item {
        anchors.centerIn: parent
        width: 26
        height: 18
        scale: Math.min(glyph.width / width, glyph.height / height)
        Rectangle {
            objectName: "batteryOutline"
            x: 0; y: 3; width: 18; height: 12
            radius: 2
            color: "transparent"
            border.color: glyph.tone
            border.width: glyph.theme.highContrast === true ? 2 : 1
        }
        Rectangle {
            x: 18; y: 7; width: 2; height: 4
            radius: 1
            color: glyph.tone
        }
        Item {
            x: 3; y: 6; width: 12; height: 6
            Rectangle {
                objectName: "batteryLevelFill"
                width: glyph.indicatorState ? parent.width * glyph.indicatorState.fraction : 0
                height: parent.height
                radius: Math.min(1, width / 2)
                color: glyph.tone
            }
        }
        // The unused plug slot distinguishes a low reading from a critical
        // one by shape as well as the palette, without changing fill or width.
        Item {
            objectName: "batteryWarningMark"
            x: 21; y: 3; width: 5; height: 12
            readonly property bool critical: glyph.indicatorState !== null
                && glyph.indicatorState.warningLevel === 2
            visible: glyph.warning && !glyph.indicatorState.plugged
            Accessible.ignored: true
            Rectangle {
                objectName: "batteryCriticalStroke"
                visible: parent.critical
                anchors.horizontalCenter: parent.horizontalCenter
                y: 1; width: 2; height: 6; radius: 1
                color: glyph.tone
            }
            Rectangle {
                anchors.horizontalCenter: parent.horizontalCenter
                y: parent.critical ? 8 : 4.5
                width: 2.5; height: 2.5; radius: 1.25
                color: glyph.tone
            }
        }
        Item {
            objectName: "batteryPowerPlug"
            x: 21; y: 3; width: 5; height: 12
            visible: glyph.indicatorState !== null && glyph.indicatorState.plugged
            // A plug rather than a lightning bolt: full or waiting-to-charge
            // batteries may also be connected to external power.
            Rectangle { x: 0; y: 0; width: 1.5; height: 4; radius: 0.5; color: glyph.theme.ink }
            Rectangle { x: 3.5; y: 0; width: 1.5; height: 4; radius: 0.5; color: glyph.theme.ink }
            Rectangle { x: 0; y: 3; width: 5; height: 4.5; radius: 1; color: glyph.theme.ink }
            Rectangle { x: 2; y: 7; width: 1; height: 5; radius: 0.5; color: glyph.theme.ink }
        }
    }
}
