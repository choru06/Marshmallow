// SPDX-License-Identifier: MIT
import QtQuick
import QtQuick.Layouts
import "design.js" as Design

// The fill includes reserved space: it is unavailable, not necessarily used.
// The adjacent text is authoritative and supplies the accessible readout.
Rectangle {
    id: meter
    required property var theme
    required property real availableFraction
    required property string fillName
    Layout.fillWidth: true
    Layout.preferredHeight: Design.spacing[2]
    radius: Math.min(width, height) / 2
    color: theme.tint
    border.color: theme.secondary
    border.width: Math.max(1, Math.round(Design.spacing[0] / 4))
    Accessible.ignored: true
    Rectangle {
        objectName: meter.fillName
        anchors.left: parent.left
        anchors.verticalCenter: parent.verticalCenter
        anchors.leftMargin: meter.border.width
        height: Math.max(0, meter.height - 2 * meter.border.width)
        width: Math.max(0, meter.width - 2 * meter.border.width) * (1 - meter.availableFraction)
        radius: Math.min(width, height) / 2
        color: meter.theme.berry
        Accessible.ignored: true
    }
}
