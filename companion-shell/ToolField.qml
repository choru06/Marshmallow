// SPDX-License-Identifier: MIT
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

TextField {
    id: field
    required property var theme
    property string label: ""
    Layout.fillWidth: true
    implicitHeight: 52
    implicitWidth: 140
    padding: 14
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
        radius: 14
        color: field.theme.card
        border.color: field.activeFocus ? field.theme.berry : field.theme.stroke
        border.width: field.activeFocus ? 2 : 1
    }
}
