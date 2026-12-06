// SPDX-License-Identifier: MIT
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "design.js" as Design

TextField {
    id: field
    required property var theme
    property string label: ""
    Layout.fillWidth: true
    implicitHeight: Design.touchTarget + Design.spacing[0]
    implicitWidth: 140
    padding: Design.spacing[2]
    maximumLength: 64
    selectByMouse: true
    color: theme.ink
    placeholderTextColor: theme.secondary
    selectionColor: theme.berry
    selectedTextColor: theme.paper
    font.family: theme.fontFamily
    font.variableAxes: theme.fontAxes(Font.Normal)
    font.pixelSize: theme.typeScale.body
    Accessible.name: label
    background: Rectangle {
        radius: Math.max(0, Math.min(field.theme.radius ?? Design.radius, width / 2, height / 2))
        color: field.theme.card
        border.color: field.activeFocus ? field.theme.berry : field.theme.stroke
        border.width: field.activeFocus ? 2 : 1
        MotionStyle { id: motion; theme: field.theme; channel: "controls" }
        // Focus arrives as a colour ease, not a snap; an effect, so no overshoot.
        Behavior on border.color {
            enabled: motion.enabled
            ColorAnimation { duration: motion.duration("fade") }
        }
    }
}
