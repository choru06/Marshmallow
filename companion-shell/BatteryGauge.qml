// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import "BatteryLogic.js" as Logic

// A continuous gauge, not a decorative fixed-level icon. A plug silhouette
// means external power (which is not necessarily charging).
Item {
    id: gauge
    required property var theme
    property var reading: null
    readonly property var appearance: Logic.gauge(reading)
    readonly property real fraction: appearance ? appearance.fraction : 0
    readonly property bool externalPower: !!appearance && appearance.externalPower
    readonly property color tone: appearance && appearance.low ? theme.berry : theme.ink
    implicitWidth: 26
    implicitHeight: 18
    Accessible.ignored: true
    visible: appearance !== null

    Item {
        width: 17
        height: 12
        anchors.left: parent.left
        anchors.verticalCenter: parent.verticalCenter
        Rectangle {
            width: 15
            height: 11
            anchors.verticalCenter: parent.verticalCenter
            radius: 2.5
            color: "transparent"
            border.color: gauge.tone
            border.width: 1.4
            Rectangle {
                objectName: "batteryGaugeFill"
                x: 2.5
                y: 2.5
                width: Math.max(0, (parent.width - 5) * gauge.fraction)
                height: parent.height - 5
                radius: Math.min(1, width / 2)
                color: gauge.tone
            }
        }
        Rectangle {
            x: 15
            width: 2
            height: 4
            radius: 1
            anchors.verticalCenter: parent.verticalCenter
            color: gauge.tone
        }
    }
    // Keep the same outer width while plugging/unplugging. The silhouette
    // is independent of accent colour, including in high-contrast themes.
    Item {
        objectName: "batteryGaugePlug"
        visible: gauge.externalPower
        anchors.right: parent.right
        anchors.verticalCenter: parent.verticalCenter
        width: 7
        height: 12
        Rectangle { x: 1; y: 0; width: 1.5; height: 4; color: gauge.theme.ink; radius: 0.5 }
        Rectangle { x: 4.5; y: 0; width: 1.5; height: 4; color: gauge.theme.ink; radius: 0.5 }
        Rectangle { x: 0; y: 3.5; width: 7; height: 5; color: gauge.theme.ink; radius: 1.5 }
        Rectangle { x: 2.75; y: 8; width: 1.5; height: 4; color: gauge.theme.ink; radius: 0.5 }
    }
}
