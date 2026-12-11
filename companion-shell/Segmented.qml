import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "design.js" as Design
import "SegmentGeometry.js" as Geometry
import "SemanticKeys.js" as SemanticKeys

// One choice out of a few, drawn as a single track instead of separate buttons.
Rectangle {
    id: track
    required property var theme
    property var options: []
    property var current
    property string label: ""
    signal chosen(var value)
    property bool snappingMotion: false
    property bool paintReady: false
    property real paintedIndex: 0
    property double choiceRevision: 0
    // An admission can be canceled synchronously while publishing delegate state.
    property var choiceAdmitting: null
    property bool choiceDispatching: false
    onPaintActiveChanged: if (!paintActive) choiceRevision += 1
    readonly property bool paintActive: enabled && visible
        && Window.visibility !== Window.Hidden && Window.visibility !== Window.Minimized
    readonly property bool mirrored: optionsRow.effectiveLayoutDirection === Qt.RightToLeft
    readonly property bool indicatorSpatial: paintActive && motion.spatial && theme.highContrast !== true
    function syncIndicator(immediate) {
        if (!paintReady) return;
        const target = Math.max(0, chosenIndex);
        indicatorMotion.stop();
        if (immediate || !indicatorSpatial || chosenIndex < 0 || !motion.duration("settle"))
            paintedIndex = target;
        else if (Math.abs(paintedIndex - target) > 0.000001) {
            indicatorMotion.to = target;
            indicatorMotion.start();
        } else paintedIndex = target;
    }
    onIndicatorSpatialChanged: {
        syncIndicator(true);
        if (paintReady && !indicatorSpatial) {
            snappingMotion = true;
            for (let i=0; i<choices.count; ++i) choices.itemAt(i)?.snapColor();
            snappingMotion = false;
        }
    }
    onOptionsChanged: {
        choiceRevision += 1;
        if (paintReady) { syncIndicator(true); focusUpdate.restart(); }
    }
    Component.onCompleted: { paintReady = true; syncIndicator(true); }
    NumberAnimation {
        id: indicatorMotion
        target: track; property: "paintedIndex"
        duration: motion.duration("settle")
        easing.bezierCurve: motion.bezierCurve("settle")
    }
    MotionStyle {
        id: motion
        theme: track.theme
        channel: "controls"
        onSignatureChanged: {
            if (!indicator || !choices) return;
            track.snappingMotion = true;
            track.syncIndicator(true);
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
    // Concentric: 12px track, 9px thumb (3px visual gap), never a sausage pill.
    radius: Math.min(12, height / 2)
    color: theme.card
    border.width: 1
    border.color: Qt.rgba(theme.ink.r, theme.ink.g, theme.ink.b, theme.isDark ? 0.14 : 0.08)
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
    onChosenIndexChanged: if (paintReady) { syncIndicator(false); focusUpdate.restart(); }
    Timer { id: focusUpdate; interval: 0; onTriggered: track.syncChoiceFocus() }
    function syncChoiceFocus() {
        // A queued selection update must not cancel a held pointer by
        // moving focus back to the previously selected option.
        if (!choices || !visible || !enabled || choiceAdmitting || choiceDispatching || anyChoiceArmed()) return;
        const selected = choices.itemAt(Math.max(0, chosenIndex));
        if (!selected) return;
        for (let index = 0; index < choices.count; ++index) {
            const previous = choices.itemAt(index);
            if (previous && previous !== selected && previous.activeFocus) {
                selected.forceActiveFocus(Qt.OtherFocusReason);
                return;
            }
        }
    }
    function choicePresented() {
        return enabled && visible && Window.visibility !== Window.Hidden
            && Window.visibility !== Window.Minimized;
    }
    function captureChoice(button) {
        if (!choicePresented() || !button || !button.enabled || !button.visible
                || choices.itemAt(button.index) !== button) return null;
        const intent = Geometry.choiceIntent(choiceRevision, button.index, button.modelData);
        return Geometry.matchesChoice(intent, choiceRevision, button.index,
            options[button.index], true) ? intent : null;
    }
    function anyChoiceArmed() {
        for (let index = 0; index < choices.count; ++index) {
            const button = choices.itemAt(index);
            if (button && button.choiceArmed) return true;
        }
        return false;
    }
    function beginChoice(button) {
        const contested = choiceAdmitting || choiceDispatching || anyChoiceArmed();
        const intent = contested ? null : captureChoice(button);
        const previous = choiceAdmitting;
        const admission = {button, canceled: false, previous};
        choiceAdmitting = admission;
        try {
            if (contested) {
                // Retire all existing intents, but keep their release latches.
                choiceRevision += 1;
            }
            if (admission.canceled) return;
            button.choiceArmed = true;
            if (admission.canceled) return;
            button.heldChoice = intent;
        } finally {
            choiceAdmitting = previous;
        }
    }
    function acceptChoice(button, intent) {
        if (choiceAdmitting || choiceDispatching || anyChoiceArmed()) return false;
        choiceDispatching = true;
        try { return applyChoice(button, intent); }
        finally { choiceDispatching = false; }
    }
    function finishChoice(button) {
        if (choiceAdmitting || choiceDispatching) return false;
        const intent = button.choiceArmed ? button.heldChoice : captureChoice(button);
        choiceDispatching = true;
        try {
            button.clearChoice();
            if (anyChoiceArmed()) return false;
            return applyChoice(button, intent);
        } finally {
            choiceDispatching = false;
        }
    }
    function cancelChoice(button) {
        // Do not let a synchronous observer treat cancellation as a click.
        if (choiceAdmitting || choiceDispatching) {
            for (let admission = choiceAdmitting; admission; admission = admission.previous) {
                if (admission.button === button) admission.canceled = true;
            }
            choiceRevision += 1;
            button.clearChoice();
            return;
        }
        choiceDispatching = true;
        try { choiceRevision += 1; button.clearChoice(); }
        finally { choiceDispatching = false; }
    }
    function applyChoice(button, intent) {
        if (!intent || !choicePresented() || choices.itemAt(intent.index) !== button
                || !button || !button.enabled || !button.visible
                || !Geometry.matchesChoice(intent, choiceRevision, button.index, button.modelData, true)
                || !Geometry.matchesChoice(intent, choiceRevision, button.index, options[button.index], true))
            return false;
        if (current !== intent.value) chosen(intent.value);
        return true;
    }
    function chooseIndex(index) {
        if (choiceAdmitting || choiceDispatching || anyChoiceArmed()
                || !choicePresented() || options.length === 0) return;
        const next = Geometry.wrap(index, options.length);
        if (next < 0) return;
        const button = choices.itemAt(next);
        const intent = captureChoice(button);
        if (!intent) return;
        button.forceActiveFocus(Qt.TabFocusReason);
        // Focus publication can synchronously replace the options or hide
        // the page. Never index the new model with the old keyboard intent.
        acceptChoice(button, intent);
    }
    Rectangle {
        id: indicator
        objectName: "segmentedIndicator"
        visible: track.chosenIndex >= 0 && width > 0 && height > 0
        readonly property bool mirrored: track.mirrored
        readonly property real targetX: Geometry.pose(track.chosenIndex, track.options.length, track.width, 0, mirrored).x
        readonly property var pose: Geometry.pose(track.paintedIndex, track.options.length, track.width,
            track.indicatorSpatial ? motion.stretch : 0, mirrored)
        readonly property var contactPose: Geometry.pullPose(pose, track.width, track.height,
            width, height, track.paintedIndex - track.chosenIndex,
            track.indicatorSpatial && track.chosenItem ? track.chosenItem.pullOffset.x : 0,
            track.indicatorSpatial && track.chosenItem ? track.chosenItem.pullOffset.y : 0)
        x: pose.x
        y: 4
        width: Math.max(0, track.slot - 8)
        height: Math.max(0, track.height - 8)
        radius: Math.min(9, height / 2)
        // Raised frosted-glass thumb: a lighter pastel in light themes.
        color: track.theme.isDark ? track.theme.tint
            : Qt.rgba(track.theme.tint.r + (1 - track.theme.tint.r) * 0.35,
                      track.theme.tint.g + (1 - track.theme.tint.g) * 0.35,
                      track.theme.tint.b + (1 - track.theme.tint.b) * 0.35, 1)
        Rectangle {
            objectName: "segmentedIndicatorHairline"
            anchors.fill: parent
            radius: parent.radius
            color: "transparent"
            enabled: false
            Accessible.ignored: true
            visible: track.theme.highContrast !== true && track.theme.reduceTransparency !== true
            border.width: 1
            border.color: Qt.rgba(track.theme.ink.r, track.theme.ink.g, track.theme.ink.b, 0.09)
        }
        Rectangle {
            objectName: "segmentedIndicatorSpecular"
            anchors.top: parent.top
            anchors.topMargin: 1
            anchors.horizontalCenter: parent.horizontalCenter
            width: Math.max(0, parent.width - 2 * parent.radius * 0.7)
            height: 1
            enabled: false
            Accessible.ignored: true
            visible: track.theme.highContrast !== true && track.theme.reduceTransparency !== true
            color: track.theme.isDark ? Qt.rgba(1, 1, 1, 0.14) : Qt.rgba(1, 1, 1, 0.68)
        }
        transform: [
            // Area-preserving affine deformation; no independent scale clock.
            Scale {
                origin.x: indicator.width / 2
                origin.y: indicator.height / 2
                xScale: indicator.contactPose.scaleX
                yScale: indicator.contactPose.scaleY
            },
            Translate {
                x: indicator.contactPose.x
                y: indicator.contactPose.y
            }
        ]
        Accessible.ignored: true
        border.width: track.theme.highContrast === true ? 2 : track.theme.reduceTransparency === true ? 1 : 0
        border.color: track.theme.berry
    }
    Row {
        id: optionsRow
        anchors.fill: parent
        Repeater {
            id: choices
            model: track.options
            Button {
                id: option
                objectName: "segmentOption_" + index
                required property int index
                required property var modelData
                readonly property bool on: track.current === modelData[0]
                property bool choiceArmed: false
                property var heldChoice: null
                function clearChoice() {
                    choiceArmed = false;
                    heldChoice = null;
                }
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
                Accessible.onToggleAction: if (!choiceArmed)
                    track.acceptChoice(option, track.captureChoice(option))
                onPressed: track.beginChoice(option)
                onCanceled: track.cancelChoice(option)
                onClicked: track.finishChoice(option)
                Keys.onRightPressed: event => {
                    if ((event.modifiers & ~Qt.KeypadModifier) !== Qt.NoModifier) { event.accepted = false; return; }
                    track.chooseIndex(index + (track.mirrored ? -1 : 1));
                }
                Keys.onLeftPressed: event => {
                    if ((event.modifiers & ~Qt.KeypadModifier) !== Qt.NoModifier) { event.accepted = false; return; }
                    track.chooseIndex(index + (track.mirrored ? 1 : -1));
                }
                Keys.onDownPressed: event => {
                    if ((event.modifiers & ~Qt.KeypadModifier) !== Qt.NoModifier) { event.accepted = false; return; }
                    track.chooseIndex(index + 1);
                }
                Keys.onUpPressed: event => {
                    if ((event.modifiers & ~Qt.KeypadModifier) !== Qt.NoModifier) { event.accepted = false; return; }
                    track.chooseIndex(index + -1);
                }
                Keys.onPressed: event => {
                    if ((event.modifiers & ~Qt.KeypadModifier) !== Qt.NoModifier) {
                        event.accepted = SemanticKeys.buttonGuard(event); return;
                    }
                    if (event.key === Qt.Key_Home || event.key === Qt.Key_End) {
                        track.chooseIndex(event.key === Qt.Key_Home ? 0 : track.options.length - 1);
                        event.accepted = true;
                    } else if (!SemanticKeys.buttonPress(event, option.enabled, () => {
                        if (!choiceArmed) track.acceptChoice(option, track.captureChoice(option));
                    })) event.accepted = false;
                }
                Keys.onReleased: event => SemanticKeys.buttonRelease(event)
                background: Item {
                    Rectangle {
                        id: face
                        objectName: "segmentFace"
                        anchors.fill: parent
                        anchors.margins: 4
                        transform: Translate { x: pull.offset.x; y: pull.offset.y }
                        radius: Math.min(9, height / 2)
                        border.width: track.theme.highContrast ? 2 : 0
                        border.color: track.theme.stroke || track.theme.berry
                        // Idle faces are a clear hover tone, so fades never pass through black.
                        readonly property color targetColor: option.strongPress ? track.theme.pressedStrong
                            : option.visualFocus || option.pressed || option.down || pull.tracking ? track.theme.pressed
                            : option.hovered && !option.on ? track.theme.hover
                            : Qt.rgba(track.theme.hover.r, track.theme.hover.g, track.theme.hover.b, 0)
                        color: targetColor
                        Behavior on color {
                            enabled: motion.enabled && !track.snappingMotion && track.theme.highContrast !== true && track.paintActive
                            ColorAnimation { duration: motion.duration((option.pressed || option.down || pull.tracking) ? "press" : "fade") }
                        }
                    }
                    // Contract-only marker: the filled thumb already shows the
                    // selection, so the old underscore bar is never painted. The
                    // item keeps its name and visibility for accessibility tests.
                    Rectangle {
                        objectName: "segmentSelectionMark_" + option.index
                        visible: option.on && option.width >= 32
                            && !!option.contentItem && option.height - option.contentItem.implicitHeight >= 16
                        anchors.horizontalCenter: parent.horizontalCenter
                        anchors.bottom: parent.bottom
                        anchors.bottomMargin: 7
                        width: 12
                        height: 3
                        radius: 1.5
                        opacity: 0
                        transform: Translate { x: pull.offset.x; y: pull.offset.y }
                        color: option.strongPress ? track.theme.paper : track.theme.berry
                        Accessible.ignored: true
                    }
                    Rectangle {
                        objectName: "segmentFocusRing"
                        visible: option.visualFocus
                        anchors.fill: parent
                        anchors.margins: 1
                        transform: Translate { x: pull.offset.x; y: pull.offset.y }
                        radius: Math.min(10, height / 2)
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
