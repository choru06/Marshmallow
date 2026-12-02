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
    // True while a finger or the pointer is dragging the bar.
    property bool held: false
    onLevelChanged: if (!held) { value = level; sent = Math.round(level); }
    Component.onCompleted: { value = level; sent = Math.round(level); }

    implicitHeight: 48
    from: 0
    to: 100
    stepSize: 5
    snapMode: Slider.SnapOnRelease
    focusPolicy: Qt.StrongFocus
    Accessible.name: label
    Accessible.description: Math.round(value) + "%"
    property int sent: -1
    function commit() {
        const amount = Math.round(value);
        if (amount !== sent) {
            sent = amount;
            settled(amount);
        }
    }
    // Keyboard steps apply at once.
    onMoved: if (!held) commit()
    // Apply the level while the finger is still down, a few times a second.
    Timer { id: whileDragging; interval: 140; onTriggered: bar.commit() }

    // The bar moves by how far it is dragged, not to where it is touched. A tap on the
    // label must never send the volume or the backlight to the far end.
    MouseArea {
        id: grab
        anchors.fill: parent
        z: 1
        property real startX: 0
        property real startValue: 0
        property bool dragging: false
        preventStealing: dragging
        onPressed: mouse => {
            startX = mouse.x;
            startValue = bar.value;
            dragging = false;
            bar.forceActiveFocus(Qt.MouseFocusReason);
        }
        onPositionChanged: mouse => {
            const moved = mouse.x - startX;
            if (!dragging && Math.abs(moved) < 8) return;
            dragging = true;
            bar.held = true;
            bar.value = Math.max(bar.from, Math.min(bar.to, startValue + moved / Math.max(1, width) * (bar.to - bar.from)));
            whileDragging.start();
        }
        function finish() {
            if (!dragging) return;
            dragging = false;
            whileDragging.stop();
            bar.value = Math.round(bar.value / bar.stepSize) * bar.stepSize;
            bar.commit();
            bar.held = false;
        }
        onReleased: finish()
        onCanceled: finish()
    }

    background: Rectangle {
        radius: height / 2
        color: bar.theme.card
        Rectangle {
            id: fill
            height: parent.height
            width: Math.max(parent.height, bar.visualPosition * parent.width)
            radius: height / 2
            color: bar.visualFocus || bar.held ? bar.theme.pressed : bar.theme.tint
            Behavior on width {
                enabled: bar.theme.motionEnabled && bar.theme.travel > 0 && !bar.held
                NumberAnimation { duration: bar.theme.duration(160); easing.type: Easing.OutCubic }
            }
            Behavior on color {
                enabled: bar.theme.motionEnabled
                ColorAnimation { duration: bar.theme.duration(120) }
            }
        }
        // The grip marks the end of the fill, so the bar reads as something to drag.
        // At a very low level it would sit on the label, so it waits until the fill has passed it.
        Rectangle {
            objectName: "grip"
            visible: fill.width >= caption.x + caption.width + 22
            x: fill.width - width - 9
            anchors.verticalCenter: parent.verticalCenter
            width: 4
            height: bar.held ? 26 : 20
            radius: 2
            color: bar.theme.berry
            Behavior on height {
                enabled: bar.theme.motionEnabled && bar.theme.travel > 0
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
            id: caption
            x: glyph.x + glyph.width + 10
            anchors.verticalCenter: parent.verticalCenter
            text: bar.label
            textFormat: Text.PlainText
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
            textFormat: Text.PlainText
            font.family: bar.theme.fontFamily
            font.variableAxes: bar.theme.fontAxes(Font.Normal)
            font.pixelSize: bar.theme.typeScale.caption + 1
            color: bar.theme.secondary
        }
        Rectangle {
            anchors.fill: parent
            anchors.margins: 2
            radius: height / 2
            color: "transparent"
            border.width: bar.visualFocus ? 2 : 0
            border.color: bar.theme.berry
        }
    }
    handle: Item {}
}
