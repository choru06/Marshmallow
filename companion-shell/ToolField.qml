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
    FontMetrics { id: textMetrics; font: field.font }
    implicitHeight: Math.max(Design.touchTarget + Design.spacing[0],
        Math.ceil(Math.max(textMetrics.height, typeof contentHeight === "number" ? contentHeight : 0)) + topPadding + bottomPadding)
    Layout.minimumHeight: implicitHeight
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
    background: ToolWell {
        theme: field.theme
        focused: field.activeFocus
        available: field.enabled && !field.readOnly
        recessed: true
    }
}
