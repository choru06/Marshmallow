import QtQuick
import QtQuick.Controls

// One choice out of a few, drawn as a single track instead of separate buttons.
Rectangle {
    id: track
    required property var theme
    property var options: []
    property var current
    property string label: ""
    signal chosen(var value)

    implicitHeight: 48
    radius: height / 2
    color: theme.card
    Accessible.role: Accessible.Grouping
    Accessible.name: label

    Row {
        anchors.fill: parent
        Repeater {
            model: track.options
            Button {
                id: option
                required property var modelData
                readonly property bool on: track.current === modelData[0]
                width: track.width / Math.max(1, track.options.length)
                height: track.height
                focusPolicy: Qt.StrongFocus
                Accessible.role: Accessible.RadioButton
                Accessible.name: modelData[1]
                Accessible.checkable: true
                Accessible.checked: on
                onClicked: if (!on) track.chosen(modelData[0])
                background: Item {
                    Rectangle {
                        anchors.fill: parent
                        anchors.margins: 4
                        radius: height / 2
                        color: option.visualFocus || option.down ? track.theme.pressed
                             : option.on ? track.theme.tint : option.hovered ? track.theme.hover : "transparent"
                    }
                }
                contentItem: Text {
                    text: option.modelData[1]
                    textFormat: Text.PlainText
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                    elide: Text.ElideRight
                    font.family: track.theme.fontFamily
                    font.variableAxes: track.theme.fontAxes(option.on ? Font.Bold : Font.Normal)
                    font.weight: option.on ? Font.Bold : Font.Normal
                    font.pixelSize: track.theme.typeScale.control
                    color: option.on && !option.down && !option.visualFocus ? track.theme.berry : track.theme.ink
                }
            }
        }
    }
}
