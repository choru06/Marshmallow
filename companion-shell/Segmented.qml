import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "design.js" as Design

// One choice out of a few, drawn as a single track instead of separate buttons.
Rectangle {
    id: track
    required property var theme
    property var options: []
    property var current
    property string label: ""
    signal chosen(var value)
    property bool snappingMotion: false
    MotionStyle {
        id: motion
        theme: track.theme
        channel: "controls"
        onSignatureChanged: {
            if (!indicator || !choices) return;
            track.snappingMotion = true;
            indicator.x = Qt.binding(() => indicator.targetX);
            stretchPaint.xScale = Qt.binding(() => stretchPaint.targetXScale);
            stretchPaint.yScale = Qt.binding(() => stretchPaint.targetYScale);
            for (let index = 0; index < choices.count; ++index) choices.itemAt(index)?.snapColor();
            track.snappingMotion = false;
        }
    }

    z: {
        for (let i = 0; i < choices.count; ++i) {
            const item = choices.itemAt(i);
            if (item && item.pullRaised) return 20;
        }
        return 0;
    }
    implicitHeight: Design.touchTarget
    implicitWidth: Math.max(1, options.length) * Design.touchTarget
    Layout.minimumHeight: Design.touchTarget
    Layout.minimumWidth: implicitWidth
    radius: height / 2
    color: theme.card
    Accessible.role: Accessible.Grouping
    Accessible.name: label

    readonly property int chosenIndex: {
        for (let i = 0; i < options.length; ++i) if (options[i][0] === current) return i;
        return -1;
    }
    readonly property real slot: width / Math.max(1, options.length)
    // The selection pill travels with its own option while that one is held.
    readonly property var chosenItem: choices.count > 0 && chosenIndex >= 0 ? choices.itemAt(chosenIndex) : null
    // A setting can change while its binding is still evaluating. Focus
    // changes read current through the delegates' focusPolicy and must not
    // run inside that binding. Direct user navigation already focuses the
    // destination in chooseIndex().
    onChosenIndexChanged: Qt.callLater(syncChoiceFocus)
    function syncChoiceFocus() {
        if (!choices || !visible || !enabled) return;
        const selected = choices.itemAt(chosenIndex);
        if (!selected) return;
        for (let index = 0; index < choices.count; ++index) {
            const previous = choices.itemAt(index);
            if (previous && previous !== selected && previous.activeFocus) {
                selected.forceActiveFocus(Qt.OtherFocusReason);
                return;
            }
        }
    }
    function chooseIndex(index) {
        if (!enabled || options.length === 0) return;
        const next = (index + options.length) % options.length;
        const button = choices.itemAt(next);
        if (!button) return;
        button.forceActiveFocus(Qt.TabFocusReason);
        if (current !== options[next][0]) chosen(options[next][0]);
    }
    Rectangle {
        id: indicator
        objectName: "segmentedIndicator"
        visible: track.chosenIndex >= 0
        readonly property real targetX: (optionsRow.effectiveLayoutDirection === Qt.RightToLeft
            ? track.options.length - 1 - Math.max(0, track.chosenIndex)
            : Math.max(0, track.chosenIndex)) * track.slot + 4
        x: targetX
        y: 4
        width: Math.max(0, track.slot - 8)
        height: Math.max(0, track.height - 8)
        radius: height / 2
        color: track.theme.tint
        transform: [
            // The pill stretches a touch while it travels and settles back on
            // arrival. Only the painted surface deforms; the options keep
            // their input area.
            Scale {
                id: stretchPaint
                origin.x: indicator.width / 2
                origin.y: indicator.height / 2
                readonly property real targetXScale: motion.spatial && indicatorMotion.running ? 1.06 : 1
                readonly property real targetYScale: motion.spatial && indicatorMotion.running ? 0.95 : 1
                xScale: targetXScale
                yScale: targetYScale
                Behavior on xScale {
                    enabled: motion.spatial && !track.snappingMotion
                    NumberAnimation { duration: motion.duration("press"); easing.type: Easing.OutCubic }
                }
                Behavior on yScale {
                    enabled: motion.spatial && !track.snappingMotion
                    NumberAnimation { duration: motion.duration("press"); easing.type: Easing.OutCubic }
                }
            },
            Translate {
                x: track.chosenItem ? track.chosenItem.pullOffset.x : 0
                y: track.chosenItem ? track.chosenItem.pullOffset.y : 0
            }
        ]
        Behavior on x {
            enabled: motion.spatial && !track.snappingMotion
            NumberAnimation {
                id: indicatorMotion
                duration: motion.duration("settle")
                easing.type: motion.easing("settle")
                easing.bezierCurve: motion.bezierCurve("settle")
                easing.overshoot: motion.overshoot
            }
        }
    }
    Row {
        id: optionsRow
        anchors.fill: parent
        Repeater {
            id: choices
            model: track.options
            Button {
                id: option
                required property int index
                required property var modelData
                readonly property bool on: track.current === modelData[0]
                readonly property point pullOffset: pull.offset
                // The chosen segment is an emphasized surface: holding it deepens the fill.
                readonly property bool pullRaised: pressed || down || pull.activeMotion
                z: pullRaised ? 20 : 0
                readonly property bool strongPress: on && (pressed || down || pull.tracking) && !!track.theme.pressedStrong
                function snapColor() { face.color = Qt.binding(() => face.targetColor); }
                PointerPull { id: pull; objectName: "segmentPointerPull"; control: option; theme: track.theme; pressed: option.pressed || option.down }
                width: track.width / Math.max(1, track.options.length)
                height: track.height
                // The group is one tab stop. Arrow keys move both focus and choice.
                focusPolicy: on || activeFocus || (track.chosenIndex < 0 && index === 0) ? Qt.StrongFocus : Qt.ClickFocus
                Accessible.role: Accessible.RadioButton
                Accessible.name: modelData[1]
                Accessible.checkable: true
                Accessible.checked: on
                Accessible.onToggleAction: if (option.enabled && !option.on) track.chosen(option.modelData[0])
                onClicked: if (!on) track.chosen(modelData[0])
                Keys.onRightPressed: track.chooseIndex(index + (mirrored ? -1 : 1))
                Keys.onLeftPressed: track.chooseIndex(index + (mirrored ? 1 : -1))
                Keys.onDownPressed: track.chooseIndex(index + 1)
                Keys.onUpPressed: track.chooseIndex(index - 1)
                Keys.onPressed: event => {
                    if (event.key === Qt.Key_Home || event.key === Qt.Key_End) {
                        track.chooseIndex(event.key === Qt.Key_Home ? 0 : track.options.length - 1);
                        event.accepted = true;
                    }
                }
                background: Item {
                    Rectangle {
                        id: face
                        objectName: "segmentFace"
                        anchors.fill: parent
                        anchors.margins: 4
                        transform: Translate { x: pull.offset.x; y: pull.offset.y }
                        radius: height / 2
                        border.width: track.theme.highContrast ? 2 : 0
                        border.color: track.theme.stroke || track.theme.berry
                        // Idle faces are a clear hover tone, so fades never pass through black.
                        readonly property color targetColor: option.strongPress ? track.theme.pressedStrong
                            : option.visualFocus || option.pressed || option.down || pull.tracking ? track.theme.pressed
                            : option.hovered && !option.on ? track.theme.hover
                            : Qt.rgba(track.theme.hover.r, track.theme.hover.g, track.theme.hover.b, 0)
                        color: targetColor
                        Behavior on color {
                            enabled: motion.enabled && !track.snappingMotion
                            ColorAnimation { duration: motion.duration((option.pressed || option.down || pull.tracking) ? "press" : "fade") }
                        }
                    }
                    Rectangle {
                        objectName: "segmentFocusRing"
                        visible: option.visualFocus
                        anchors.fill: parent
                        anchors.margins: 1
                        transform: Translate { x: pull.offset.x; y: pull.offset.y }
                        radius: height / 2
                        color: "transparent"
                        border.width: track.theme.highContrast ? 3 : 2
                        border.color: track.theme.berry
                    }
                }
                contentItem: Text {
                    transform: Translate { x: pull.offset.x; y: pull.offset.y }
                    text: option.modelData[1]
                    textFormat: Text.PlainText
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                    elide: Text.ElideRight
                    font.family: track.theme.fontFamily
                    font.variableAxes: track.theme.fontAxes(option.on ? Font.Bold : Font.Normal)
                    font.weight: option.on ? Font.Bold : Font.Normal
                    font.pixelSize: track.theme.typeScale.control
                    color: option.strongPress ? track.theme.paper
                         : option.on && !option.pressed && !option.down && !pull.tracking && !option.visualFocus ? track.theme.berry : track.theme.ink
                }
            }
        }
    }
}
