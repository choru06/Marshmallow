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

    readonly property int chosenIndex: {
        for (let i = 0; i < options.length; ++i) if (options[i][0] === current) return i;
        return -1;
    }
    readonly property real slot: width / Math.max(1, options.length)
    Rectangle {
        visible: track.chosenIndex >= 0
        x: Math.max(0, track.chosenIndex) * track.slot + 4
        y: 4
        width: track.slot - 8
        height: track.height - 8
        radius: height / 2
        color: track.theme.tint
        Behavior on x {
            enabled: track.theme.motionEnabled && track.theme.travel > 0
            NumberAnimation { duration: track.theme.duration(220); easing.type: Easing.OutCubic }
        }
    }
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
                             : option.hovered && !option.on ? track.theme.hover : "transparent"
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
