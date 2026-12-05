import QtQuick
import QtQuick.Controls

Label {
    required property var theme
    property bool heading: false
    textFormat: Text.PlainText
    color: theme.ink
    font.pixelSize: heading ? theme.section : theme.body
    font.bold: heading
    Accessible.role: heading ? Accessible.Heading : Accessible.StaticText
    wrapMode: Text.Wrap
}
