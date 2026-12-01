import QtQuick
import QtQuick.Controls
import "icons/Fluent.js" as Fluent

// A wide draggable level, used for volume and brightness.
Slider {
    id: bar
    required property var theme
    property string label: ""
    property string symbol: ""
    // The reported level. The handle follows it except while a finger holds it.
    property real level: 0
    signal settled(int amount)
    onLevelChanged: if (!pressed) { value = level; sent = Math.round(level); }
    Component.onCompleted: { value = level; sent = Math.round(level); }

    implicitHeight: 48
    from: 0
    to: 100
    stepSize: 5
    snapMode: Slider.SnapOnRelease
    focusPolicy: Qt.StrongFocus
    Accessible.name: label
    property int sent: -1
    function commit() {
        const amount = Math.round(value);
        if (amount !== sent) {
            sent = amount;
            settled(amount);
        }
    }
    onPressedChanged: if (!pressed) { whileDragging.stop(); commit(); }
    // Apply the level while the finger is still down, a few times a second.
    onMoved: pressed ? whileDragging.start() : commit()
    Timer { id: whileDragging; interval: 140; onTriggered: bar.commit() }

    background: Rectangle {
        radius: height / 2
        color: bar.theme.card
        Rectangle {
            id: fill
            height: parent.height
            width: Math.max(parent.height, bar.visualPosition * parent.width)
            radius: height / 2
            color: bar.visualFocus || bar.pressed ? bar.theme.pressed : bar.theme.tint
            Behavior on width {
                enabled: bar.theme.motionEnabled && !bar.pressed
                NumberAnimation { duration: bar.theme.duration(160); easing.type: Easing.OutCubic }
            }
            Behavior on color {
                enabled: bar.theme.motionEnabled
                ColorAnimation { duration: bar.theme.duration(120) }
            }
        }
        // The grip marks the end of the fill, so the bar reads as something to drag.
        Rectangle {
            x: fill.width - width - 9
            anchors.verticalCenter: parent.verticalCenter
            width: 4
            height: bar.pressed ? 26 : 20
            radius: 2
            color: bar.theme.berry
            Behavior on height {
                enabled: bar.theme.motionEnabled
                NumberAnimation { duration: bar.theme.duration(120); easing.type: Easing.OutCubic }
            }
        }
        ShellGlyph {
            id: glyph
            theme: bar.theme
            tone: bar.theme.berry
            x: 14
            anchors.verticalCenter: parent.verticalCenter
            width: 22
            height: 22
            source: Fluent.urlFor(bar.symbol)
        }
        Text {
            x: glyph.x + glyph.width + 10
            anchors.verticalCenter: parent.verticalCenter
            text: bar.label
            font.family: bar.theme.fontFamily
            font.variableAxes: bar.theme.fontAxes(Font.Bold)
            font.weight: Font.Bold
            font.pixelSize: bar.theme.typeScale.control
            color: bar.theme.berry
        }
        Text {
            anchors.right: parent.right
            anchors.rightMargin: 18
            anchors.verticalCenter: parent.verticalCenter
            text: Math.round(bar.value) + "%"
            font.family: bar.theme.fontFamily
            font.variableAxes: bar.theme.fontAxes(Font.Normal)
            font.pixelSize: bar.theme.typeScale.caption + 1
            color: bar.theme.secondary
        }
    }
    handle: Item {}
}
