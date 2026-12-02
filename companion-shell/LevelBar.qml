import QtQuick
import QtQuick.Controls
import "icons/Fluent.js" as Fluent

// A wide draggable level, used for volume and brightness.
Slider {
    id: bar
    required property var theme
    property bool snappingMotion: false
    MotionStyle {
        id: motion
        theme: bar.theme
        channel: "controls"
        onSignatureChanged: {
            if (!gripBar) return;
            bar.snappingMotion = true;
            fill.width = Qt.binding(() => fill.targetWidth);
            fill.color = Qt.binding(() => fill.targetColor);
            gripBar.height = Qt.binding(() => gripBar.targetHeight);
            bar.snappingMotion = false;
        }
    }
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
            objectName: "levelFill"
            height: parent.height
            readonly property real targetWidth: Math.max(parent.height, bar.visualPosition * parent.width)
            width: targetWidth
            radius: height / 2
            readonly property color targetColor: bar.visualFocus || bar.held ? bar.theme.pressed : bar.theme.tint
            color: targetColor
            Behavior on width {
                enabled: motion.spatial && !bar.held && !bar.snappingMotion
                NumberAnimation {
                    id: fillSizeMotion
                    duration: motion.duration("settle")
                    easing.type: motion.easing("fade")
                    easing.bezierCurve: motion.bezierCurve("fade")
                }
            }
            Behavior on color {
                enabled: motion.enabled && !bar.snappingMotion
                ColorAnimation { id: fillColorMotion; duration: motion.duration("fade") }
            }
        }
        // The grip marks the end of the fill, so the bar reads as something to drag.
        // At a very low level it would sit on the label, so it waits until the fill has passed it.
        Rectangle {
            id: gripBar
            objectName: "grip"
            visible: fill.width >= caption.x + caption.width + 22
            x: fill.width - width - 9
            anchors.verticalCenter: parent.verticalCenter
            width: 4
            readonly property real targetHeight: bar.held ? 26 : 20
            height: targetHeight
            radius: 2
            color: bar.theme.berry
            Behavior on height {
                enabled: motion.spatial && !bar.snappingMotion
                NumberAnimation { id: gripSizeMotion; duration: motion.duration("press"); easing.type: motion.easing("press"); easing.bezierCurve: motion.bezierCurve("press") }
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
