// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts

Rectangle {
    id: result
    required property var theme
    property bool valid: false
    property string value: ""
    property string detail: ""
    property string error: ""
    property string copyValue: value
    signal copyRequested(string text)
    Layout.fillWidth: true
    implicitHeight: content.implicitHeight + 32
    color: theme.card
    radius: 20
    ColumnLayout {
        id: content
        anchors.fill: parent
        anchors.margins: 16
        spacing: 10
        Text {
            objectName: "toolResultText"
            Layout.fillWidth: true
            text: result.valid ? result.value : result.error
            textFormat: Text.PlainText
            wrapMode: Text.WrapAnywhere
            // An input problem reads and is announced as one, like other pages' errors.
            color: result.valid ? result.theme.ink : result.theme.berry
            Accessible.role: result.valid ? Accessible.StaticText : Accessible.AlertMessage
            font.family: result.theme.fontFamily
            font.variableAxes: result.theme.fontAxes(result.valid ? Font.Bold : Font.Normal)
            font.weight: result.valid ? Font.Bold : Font.Normal
            font.pixelSize: result.valid ? 28 : result.theme.typeScale.control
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
            label: "계산 결과 복사"
            onClicked: result.copyRequested(result.copyValue)
        }
    }
}
