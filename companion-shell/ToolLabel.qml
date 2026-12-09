// SPDX-License-Identifier: MIT
import QtQuick
import QtQuick.Layouts

Text {
    required property var theme
    property bool heading: false
    Layout.fillWidth: true
    color: heading ? theme.ink : theme.secondary
    font.family: theme.fontFamily
    font.variableAxes: theme.fontAxes(heading ? Font.Bold : Font.Normal)
    font.weight: heading ? Font.Bold : Font.Normal
    font.pixelSize: heading ? theme.typeScale.body : theme.typeScale.control
    textFormat: Text.PlainText
    wrapMode: Text.WrapAtWordBoundaryOrAnywhere
    // A heading names the group below it, so screen readers can jump between sections.
    Accessible.role: heading ? Accessible.Heading : Accessible.StaticText
    Accessible.name: text
}
