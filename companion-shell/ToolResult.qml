// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import "design.js" as Design

Rectangle {
    id: result
    required property var theme
    property bool valid: false
    property string value: ""
    property string detail: ""
    property string error: ""
    property string copyValue: value
    property string copyLabel: "계산 결과 복사"
    signal copyRequested(string text)
    Layout.fillWidth: true
    implicitHeight: content.implicitHeight + 2 * Design.spacing[3]
    color: theme.card
    radius: Math.max(0, Math.min(theme.surfaceRoundness ?? theme.radius ?? Design.radius, width / 2, height / 2))
    MotionStyle { id: inkMotion; theme: result.theme; channel: "controls" }
    ColumnLayout {
        id: content
        anchors.fill: parent
        anchors.margins: Design.spacing[3]
        spacing: Design.spacing[2]
        Text {
            objectName: "toolResultText"
            Layout.fillWidth: true
            text: result.valid ? result.value : result.error
            textFormat: Text.PlainText
            wrapMode: Text.WrapAnywhere
            // An input problem reads and is announced as one, like other pages' errors.
            color: result.valid ? result.theme.ink : result.theme.berry
            Behavior on color {
                enabled: inkMotion.fade && !result.theme.highContrast
                ColorAnimation { duration: inkMotion.duration("fade") }
            }
            Accessible.role: result.valid ? Accessible.StaticText : Accessible.AlertMessage
            font.family: result.theme.fontFamily
            font.variableAxes: result.theme.fontAxes(result.valid ? Font.Bold : Font.Normal)
            font.weight: result.valid ? Font.Bold : Font.Normal
            font.pixelSize: result.valid ? Math.round((result.theme.typeScale.section ?? Design.typeScale.section) * 7 / 6) : result.theme.typeScale.control
            Accessible.name: result.valid ? "결과 " + text : text
        }
        ToolLabel { theme: result.theme; visible: result.valid && text !== ""; text: result.detail }
        TouchButton {
            objectName: "copyResult"
            theme: result.theme
            visible: result.valid
            enabled: result.valid && result.copyValue !== ""
            Layout.fillWidth: true
            text: "복사"
            label: result.copyLabel
            onClicked: result.copyRequested(result.copyValue)
        }
    }
}
