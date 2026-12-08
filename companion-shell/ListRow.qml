import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "icons/Fluent.js" as Fluent
import "RowCapsule.js" as Capsule

// A row inside a Group: an action with a chevron, or a switch when `toggle` is set.
Button {
    id: row
    required property var theme
    property string symbol: ""
    property string note: ""
    property bool toggle: false
    property bool current: false
    property bool divider: true
    property bool snappingMotion: false
    readonly property bool paintActive: visible && enabled && Window.visibility !== Window.Hidden && Window.visibility !== Window.Minimized
    onPaintActiveChanged: if (!paintActive) settlePaint()
    onMirroredChanged: settlePaint()
    function settlePaint() {
        if (!switchKnob || !knobMotion) return;
        knobMotion.stop();
        snappingMotion = true;
        switchKnob.x = Qt.binding(() => switchKnob.targetX);
        snappingMotion = false;
    }
    MotionStyle {
        id: motion
        theme: row.theme
        channel: "controls"
        onSignatureChanged: {
            if (!switchKnob) return;
            row.snappingMotion = true;
            switchKnob.x = Qt.binding(() => switchKnob.targetX);
            rowBackground.color = Qt.binding(() => rowBackground.targetColor);
            switchTrack.color = Qt.binding(() => switchTrack.targetColor);
            row.snappingMotion = false;
        }
    }

    Layout.fillWidth: true
    implicitHeight: Math.max(56, labels.implicitHeight + 20)
    leftPadding: 16
    rightPadding: 14
    topPadding: 0
    bottomPadding: 0
    focusPolicy: Qt.StrongFocus
    opacity: enabled || theme.highContrast === true ? 1 : 0.48
    // Disabling eases the dim instead of snapping; an effect, so no overshoot.
    Behavior on opacity {
        enabled: motion.enabled && row.theme.highContrast !== true
        NumberAnimation { duration: motion.duration("fade"); easing.type: Easing.OutCubic }
    }
    z: (pressed || down || pull.activeMotion) ? 20 : 0
    Accessible.name: text
    Accessible.description: note
    Accessible.role: toggle ? Accessible.CheckBox : Accessible.Button
    Accessible.checkable: toggle
    Accessible.checked: toggle && current
    Accessible.onToggleAction: if (row.toggle && row.enabled) row.click()
    // Return and keypad Enter activate the row (or flip its switch) like Space.
    // A held key repeats nothing; a page's own Keys.onReturnPressed still wins.
    function handleActivationKey(event) {
        if (event.key !== Qt.Key_Return && event.key !== Qt.Key_Enter) return false;
        if ((event.modifiers & ~Qt.KeypadModifier) !== Qt.NoModifier) return false;
        event.accepted = true;
        if (!event.isAutoRepeat && row.enabled) row.click();
        return true;
    }
    Keys.onPressed: event => row.handleActivationKey(event)
    PointerPull { id: pull; objectName: "listRowPointerPull"; control: row; theme: row.theme; pressed: row.pressed || row.down }

    background: Item {
        Rectangle {
            id: rowBackground
            objectName: "listRowFace"
            anchors.fill: parent
            anchors.margins: 4
            transform: Translate { x: pull.offset.x; y: pull.offset.y }
            radius: 12
            border.width: row.theme.highContrast ? 2 : 0
            border.color: row.theme.stroke || row.theme.berry
            readonly property color targetColor: row.visualFocus || row.pressed || row.down || pull.tracking ? row.theme.pressed : row.hovered ? row.theme.hover
                 : Qt.rgba(row.theme.hover.r, row.theme.hover.g, row.theme.hover.b, 0)
            color: targetColor
            Behavior on color {
                id: rowColorBehavior
                enabled: motion.enabled && !row.snappingMotion
                ColorAnimation { id: rowColorMotion; duration: motion.duration((row.pressed || row.down || pull.tracking) ? "press" : "fade") }
            }
        }
        Rectangle {
            objectName: "listRowFocusRing"
            visible: row.visualFocus
            anchors.fill: parent
            anchors.margins: 1
            transform: Translate { x: pull.offset.x; y: pull.offset.y }
            radius: rowBackground.radius + 3
            color: "transparent"
            border.width: row.theme.highContrast ? 3 : 2
            border.color: row.theme.berry
        }
        Rectangle {
            visible: row.divider
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.bottom: parent.bottom
            anchors.leftMargin: 16
            anchors.rightMargin: 16
            height: 1
            color: row.theme.tint
        }
    }
    contentItem: RowLayout {
        spacing: 14
        transform: Translate { x: pull.offset.x; y: pull.offset.y }
        ShellGlyph {
            visible: row.symbol !== ""
            theme: row.theme
            tone: row.theme.berry
            source: row.symbol !== "" ? Fluent.urlFor(row.symbol) : ""
            Layout.preferredWidth: 22
            Layout.preferredHeight: 22
        }
        ColumnLayout {
            id: labels
            Layout.fillWidth: true
            spacing: 3
            Text {
                Layout.fillWidth: true
                text: row.text
                textFormat: Text.PlainText
                wrapMode: Text.Wrap
                font.family: row.theme.fontFamily
                font.variableAxes: row.theme.fontAxes(Font.Normal)
                font.pixelSize: row.theme.typeScale.body
                color: row.theme.ink
            }
            Text {
                Layout.fillWidth: true
                visible: row.toggle && row.note !== ""
                text: row.note
                textFormat: Text.PlainText
                wrapMode: Text.Wrap
                font.family: row.theme.fontFamily
                font.variableAxes: row.theme.fontAxes(Font.Normal)
                font.pixelSize: row.theme.typeScale.caption
                color: row.theme.secondary
            }
        }
        Text {
            visible: !row.toggle && row.note !== ""
            text: row.note
            textFormat: Text.PlainText
            elide: Text.ElideRight
            Layout.maximumWidth: row.width * 0.45
            font.family: row.theme.fontFamily
            font.variableAxes: row.theme.fontAxes(Font.Normal)
            font.pixelSize: row.theme.typeScale.caption + 1
            color: row.theme.secondary
        }
        ShellGlyph {
            visible: !row.toggle
            theme: row.theme
            tone: row.theme.secondary
            source: Fluent.urlFor(row.mirrored ? "go-previous" : "next")
            Layout.preferredWidth: 18
            Layout.preferredHeight: 18
        }
        Rectangle {
            id: switchTrack
            visible: row.toggle
            objectName: row.objectName + "Track"
            Layout.preferredWidth: 52
            Layout.preferredHeight: 32
            radius: height / 2
            border.width: row.theme.highContrast === true ? 2 : 0
            border.color: row.current ? row.theme.paper : row.theme.berry
            readonly property color targetColor: row.current ? row.theme.berry : row.theme.secondary
            color: targetColor
            Behavior on color {
                enabled: motion.enabled && row.paintActive && row.theme.highContrast !== true && !row.snappingMotion
                ColorAnimation { id: switchColorMotion; duration: motion.duration("fade") }
            }
            Item {
                id: switchKnob
                objectName: row.objectName + "Knob"
                y: 4
                readonly property real targetX: Capsule.target(parent.width, width, row.current, row.mirrored)
                x: targetX
                width: 24
                height: 24

                // Use the actual position of the existing spring as the
                // deformation clock. Reversing a choice reverses the same
                // continuous pose; there is no delayed second animation.
                // Keep the logical knob, row layout and input plane unchanged.
                readonly property bool elastic: motion.spatial && row.paintActive
                readonly property var pose: Capsule.pose(elastic ? x : targetX,
                    switchTrack.width, width, elastic ? motion.stretch : 0)
                Rectangle {
                    objectName: row.objectName + "KnobFace"
                    width: switchKnob.pose.width
                    height: switchKnob.pose.height
                    x: switchKnob.pose.x - switchKnob.x
                    anchors.verticalCenter: parent.verticalCenter
                    radius: Math.min(width, height) / 2
                    color: row.theme.paper
                    antialiasing: true
                    Accessible.ignored: true
                    // A static sugar lip stays clear of the semantic edge.
                    Rectangle {
                        id: glint
                        anchors.horizontalCenter: parent.horizontalCenter
                        y: 3
                        width: parent.width * 0.45
                        height: 2
                        radius: 1
                        color: Qt.rgba(1, 1, 1, 0.25 * Math.max(0, Math.min(100, row.theme.glossStrength ?? 60)) / 100)
                        visible: row.enabled && row.theme.highContrast !== true && row.theme.reduceTransparency !== true
                            && (row.theme.effectiveGraphicsQuality || row.theme.graphicsQuality) !== "simple"
                            && color.a > 0
                        Accessible.ignored: true
                    }
                }
                Behavior on x {
                    enabled: motion.spatial && row.paintActive && !row.snappingMotion
                    NumberAnimation {
                        id: knobMotion
                        duration: motion.duration("settle")
                        easing.type: motion.easing("settle")
                        easing.bezierCurve: motion.bezierCurve("settle")
                        easing.overshoot: motion.overshoot
                    }
                }
            }
        }
    }
}
