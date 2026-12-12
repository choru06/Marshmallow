import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "ThemeCatalog.js" as Catalog

// A named amount inside a Group, set with a thin slider instead of plus and minus buttons.
Item {
    id: row
    required property var theme
    required property string title
    required property string keyName
    required property real value
    required property real minimum
    required property real maximum
    required property real increment
    property string unit: ""
    // Optional: shows the value another way (a time of day); the slider stays numeric.
    property var formatValue: null
    function valueLabel(amount) {
        return typeof formatValue === "function" ? String(formatValue(amount)) : Number(amount.toFixed(2)) + unit;
    }
    property bool divider: true
    signal settled(real amount)
    // Shift+arrow and Page Up/Down move about a tenth of the range, never less
    // than two increments, so long ranges are not walked one step at a time.
    readonly property real largeStep: increment * Math.max(2, Math.round((maximum - minimum) / increment / 10))
    // Where a key moves the slider, or NaN for keys the slider handles itself.
    function keyTarget(key, modifiers, current) {
        const shift = (modifiers & Qt.ShiftModifier) !== 0;
        const others = modifiers & ~(Qt.ShiftModifier | Qt.KeypadModifier);
        if (others !== Qt.NoModifier || !validRange) return NaN;
        const forward = slider.mirrored ? Qt.Key_Left : Qt.Key_Right;
        const back = slider.mirrored ? Qt.Key_Right : Qt.Key_Left;
        let target = NaN;
        if (key === Qt.Key_Home && !shift) return minimum;
        else if (key === Qt.Key_End && !shift) return maximum;
        else if (key === Qt.Key_PageUp) target = current + largeStep;
        else if (key === Qt.Key_PageDown) target = current - largeStep;
        else if (shift && (key === forward || key === Qt.Key_Up)) target = current + largeStep;
        else if (shift && (key === back || key === Qt.Key_Down)) target = current - largeStep;
        else if (!shift && key === forward) target = current + increment;
        else if (!shift && key === back) target = current - increment;
        if (!Number.isFinite(target)) return NaN;
        target = minimum + Math.round((target - minimum) / increment) * increment;
        return Math.max(minimum, Math.min(maximum, target));
    }

    Layout.fillWidth: true
    readonly property bool stacked: width < 360 || titleText.implicitWidth > 78 || valueText.implicitWidth > 46
    // Stacked, the title sits above the slider with room from the card edge
    // or the hairline of the row above.
    readonly property int stackedTopPadding: 12
    implicitHeight: stacked ? Math.max(82, stackedTopPadding + Math.ceil(titleText.implicitHeight) + 48 + 4) : 60
    opacity: enabled ? 1 : 0.48
    // Disabling eases the dim instead of snapping; an effect, so no overshoot.
    Behavior on opacity {
        enabled: dimMotion.enabled
        NumberAnimation { duration: dimMotion.duration("fade"); easing.type: Easing.OutCubic }
    }
    MotionStyle {
        id: dimMotion
        theme: row.theme
        channel: "controls"
        onSignatureChanged: if (slider && slider.handle && typeof slider.handle.snapFeedback === "function") slider.handle.snapFeedback()
    }
    property bool syncingValue: false
    onValueChanged: reconcile()
    Component.onCompleted: reconcile()
    readonly property bool validRange: Number.isFinite(minimum) && Number.isFinite(maximum)
        && Number.isFinite(increment) && maximum >= minimum && increment > 0
    readonly property bool presentationActive: visible && enabled && validRange
        && Window.visibility !== Window.Hidden && Window.visibility !== Window.Minimized
    readonly property string editContract: slider ? JSON.stringify([keyName, minimum, maximum, increment,
        slider.mirrored, slider.availableWidth, slider.handle ? slider.handle.width : 0]) : ""
    onEditContractChanged: if (slider) slider.cancelPointer()
    onPresentationActiveChanged: {
        if (!slider) return;
        if (!presentationActive) slider.cancelPointer();
        else if (reconcileTimer) reconcileTimer.restart();
    }
    Timer {
        id: reconcileTimer
        interval: 0
        onTriggered: row.reconcile()
    }
    Connections {
        target: row.Window.window
        function onActiveChanged() {
            if ((!row.Window.window || !row.Window.window.active) && slider) slider.cancelPointer();
        }
    }
    function reconcile() {
        if (!slider || slider.pressed || slider.releasePending || !validRange || !Number.isFinite(value)) return;
        syncingValue = true;
        slider.value = value;
        syncingValue = false;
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
    GridLayout {
        columns: row.stacked ? 2 : 3
        rowSpacing: 0
        anchors.fill: parent
        anchors.leftMargin: 16
        anchors.rightMargin: 16
        anchors.topMargin: row.stacked ? row.stackedTopPadding : 0
        anchors.bottomMargin: row.stacked ? 4 : 0
        columnSpacing: 14
        Text {
            id: titleText
            objectName: row.keyName + "Title"
            Layout.row: 0
            Layout.column: 0
            Layout.fillWidth: row.stacked
            Layout.preferredWidth: row.stacked ? -1 : 78
            text: row.title
            textFormat: Text.PlainText
            // Stacked rows have the full width; a long Korean title wraps there
            // instead of losing its end.
            wrapMode: Text.Wrap
            maximumLineCount: 2
            elide: Text.ElideRight
            font.family: row.theme.fontFamily
            font.variableAxes: row.theme.fontAxes(Font.Normal)
            font.pixelSize: row.theme.typeScale.body
            color: row.theme.ink
        }
        Slider {
            id: slider
            objectName: row.keyName + "Slider"
            Layout.row: row.stacked ? 1 : 0
            Layout.column: row.stacked ? 0 : 1
            Layout.columnSpan: row.stacked ? 2 : 1
            Layout.fillWidth: true
            Layout.minimumHeight: 48
            implicitHeight: 48
            enabled: row.validRange
            from: row.validRange ? row.minimum : 0
            to: row.validRange ? row.maximum : 0
            stepSize: row.validRange ? row.increment : 1
            snapMode: Slider.SnapAlways
            padding: 0 // One coordinate space for the input, rail and thumb.
            leftInset: 0; rightInset: 0; topInset: 0; bottomInset: 0
            focusPolicy: Qt.StrongFocus
            Accessible.name: row.title
            Accessible.description: row.valueLabel(value) + ", " + row.valueLabel(row.minimum)
                + "부터 " + row.valueLabel(row.maximum) + "까지"
            function ownsPointer() {
                return pressed || pointerArmed || releasePending || pointerInvalidated;
            }
            function nativeHorizontalKey(key) {
                return key === Qt.Key_Left || key === Qt.Key_Right;
            }
            function handleKeyPress(event) {
                const target = row.keyTarget(event.key, event.modifiers, value);
                if (!Number.isFinite(target)) {
                    // The native Slider changes Left/Right even with modifiers.
                    // Registered Qt shortcuts have already had their chance.
                    event.accepted = nativeHorizontalKey(event.key);
                    return;
                }
                event.accepted = true;
                if (ownsPointer() || keyWriting || terminalWriting || Math.abs(target-value)<=0.0001) return;
                const epoch = editEpoch;
                keyWriting = true;
                try {
                    if (epoch !== editEpoch || ownsPointer()) return;
                    value=target;
                    if (epoch === editEpoch && !ownsPointer()) commit(epoch);
                    else row.reconcile();
                } finally {
                    keyWriting = false;
                }
            }
            function handleKeyRelease(event) {
                // QQuickSlider::keyReleaseEvent unconditionally clears
                // pressed, even for unrelated keys. Never let it end a
                // pointer transaction or prematurely arm a write.
                event.accepted = ownsPointer() || nativeHorizontalKey(event.key)
                    || Number.isFinite(row.keyTarget(event.key,event.modifiers,value));
            }
            Keys.onPressed: event => slider.handleKeyPress(event)
            Keys.onReleased: event => slider.handleKeyRelease(event)
            // A visibility or enabled change can cancel the press while its
            // binding is still evaluating. Defer pointer release processing;
            // keyboard moves remain synchronous.
            // Invalidate writes even when no pointer is currently armed:
            // an idle keyboard adjustment still publishes valueChanged.
            property var editEpoch: ({})
            property bool keyWriting: false
            property bool terminalWriting: false
            property bool pointerArmed: false
            property bool releasePending: false
            // Cancelled contacts remain invalid until release. A queued
            // reconciliation while Qt still reports pressed cannot restore
            // the preview; the actual release must schedule another one.
            property bool pointerInvalidated: false
            property string pointerContract: ""
            property double contactEpoch: 0
            property double releaseEpoch: -1
            Timer {
                id: terminalTimer
                interval: 0
                onTriggered: {
                    if (slider.pointerInvalidated) slider.finishCancelled();
                    else slider.finishRelease();
                }
            }
            function cancelPointer() {
                editEpoch = {};
                if (!pointerArmed && !releasePending && !pressed && !pointerInvalidated) return;
                pointerInvalidated = true;
                pointerArmed = false;
                releasePending = false;
                releaseEpoch = -1;
                terminalTimer.stop();
                if (!pressed) terminalTimer.restart();
            }
            function finishCancelled() {
                if (pressed || !pointerInvalidated) return;
                // Keep the latch through synchronously published changes.
                row.reconcile();
                pointerInvalidated = false;
                pointerContract = "";
            }
            function finishRelease() {
                if (!releasePending || releaseEpoch !== contactEpoch || terminalWriting) return;
                const epoch = editEpoch;
                const valid = pointerContract === row.editContract;
                terminalWriting = true;
                try {
                    releasePending = false;
                    releaseEpoch = -1;
                    pointerContract = "";
                    if (!pressed && !pointerArmed && !pointerInvalidated) {
                        if (valid && epoch === editEpoch) commit(epoch);
                        else row.reconcile();
                    }
                } finally {
                    terminalWriting = false;
                }
            }
            function commit(expectedEpoch) {
                if (expectedEpoch !== undefined && expectedEpoch !== editEpoch) return;
                if (row.syncingValue || pointerInvalidated || !Number.isFinite(row.value)) return;
                if (!row.presentationActive || !Number.isFinite(value)) {
                    reconcileTimer.restart();
                    return;
                }
                if (Math.abs(value - row.value) <= 0.0001) return;
                row.settled(value);
                // An accepted change has already moved row.value (the pending
                // value). A refused one has not: put the thumb back on what is in effect.
                reconcileTimer.restart();
            }
            onPressedChanged: {
                if (pressed) {
                    editEpoch = {};
                    terminalTimer.stop();
                    reconcileTimer.stop();
                    contactEpoch += 1;
                    pointerContract = row.editContract;
                    pointerInvalidated = !row.presentationActive;
                    pointerArmed = !pointerInvalidated;
                    releasePending = false;
                    releaseEpoch = -1;
                } else if (pointerInvalidated) {
                    terminalTimer.restart();
                } else if (pointerArmed) {
                    pointerArmed = false;
                    releasePending = true;
                    releaseEpoch = contactEpoch;
                    terminalTimer.restart();
                }
            }
            onActiveFocusChanged: if (!activeFocus) cancelPointer()
            onMoved: if (!keyWriting && !terminalWriting && !pressed && !pointerArmed
                    && !releasePending && !pointerInvalidated) commit(editEpoch)
            // Passive observation distinguishes a canceled Qt grab from a
            // normal release. It cannot steal the slider's own grab.
            PointHandler {
                target: null
                acceptedButtons: Qt.LeftButton
                onGrabChanged: (transition, point) => {
                    if (transition === PointerDevice.CancelGrabPassive) slider.cancelPointer();
                }
                onCanceled: slider.cancelPointer()
            }
            PointerPull { control: slider; theme: row.theme; pressed: slider.pressed; follows: false }
            background: Item {
                Rectangle {
                    objectName: row.keyName + "FocusRing"
                    anchors.fill: parent
                    radius: Math.max(0, Math.min(Catalog.controlRadius(row.theme), width / 2, height / 2))
                    color: "transparent"
                    border.width: slider.visualFocus ? 2 : 0
                    border.color: row.theme.berry
                }
                Rectangle {
                    objectName: row.keyName + "Rail"
                    anchors.verticalCenter: parent.verticalCenter
                    x: slider.handle ? slider.handle.width / 2 : 0
                    width: Math.max(0, slider.width - 2 * x)
                    // A soft rail swells under the same contact clock as
                    // the area-preserving thumb. Its center and endpoints
                    // remain the exact native slider coordinates.
                    height: slider.handle ? slider.handle.railHeight : 6
                    radius: Math.min(height / 2, width / 2)
                    color: row.theme.tint
                    Rectangle {
                        objectName: row.keyName + "Fill"
                        x: slider.mirrored ? parent.width - width : 0
                        width: slider.position * parent.width
                        height: parent.height
                        radius: Math.min(height / 2, width / 2)
                        color: row.theme.berry
                    }
                }
            }
            // The native Slider computes pointer position using handle.width.
            // Keep that geometry independent of focus, pressure and the recipe.
            handle: Item {
                id: handlePlane
                objectName: row.keyName + "Handle"
                x: slider.visualPosition * Math.max(0, slider.availableWidth - width)
                y: (slider.height - height) / 2
                width: Math.max(0, Math.min(28, slider.availableWidth))
                height: 28
                Accessible.ignored: true
                readonly property bool contacted: slider.pressed && slider.pointerArmed && row.presentationActive
                readonly property bool animateFeedback: dimMotion.spatial && row.presentationActive
                    && row.theme.highContrast !== true
                function foamRailHeight(pressure, stretch) {
                    const p = Number.isFinite(pressure) ? Math.max(0, Math.min(1, pressure)) : 0;
                    const s = Number.isFinite(stretch) ? Math.max(0, Math.min(1, stretch / 0.035)) : 0;
                    return 6 + 2 * p * s;
                }
                readonly property real railHeight: animateFeedback ? foamRailHeight(pressure, dimMotion.stretch) : 6
                readonly property real targetPressure: animateFeedback && contacted ? 1 : 0
                property real pressure: targetPressure
                property bool snapping: false
                function snapFeedback() {
                    snapping = true;
                    pressure = Qt.binding(() => handlePlane.targetPressure);
                    snapping = false;
                }
                onAnimateFeedbackChanged: snapFeedback()
                // An aerated, resilient silhouette: flatten under contact,
                // recover on release, preserve projected area as an artistic
                // approximation (not a measured material simulation).
                function foamScale(pressure, stretch) {
                    const p = Number.isFinite(pressure) ? Math.max(-0.25, Math.min(1, pressure)) : 0;
                    const s = Number.isFinite(stretch) ? Math.max(0, Math.min(0.20, stretch * 5)) : 0;
                    return 1 + p * s;
                }
                readonly property real scaleX: animateFeedback ? foamScale(pressure, dimMotion.stretch) : 1
                readonly property real scaleY: 1 / scaleX
                Behavior on pressure {
                    id: pressureBehavior
                    enabled: handlePlane.animateFeedback && !handlePlane.snapping
                    NumberAnimation {
                        duration: dimMotion.duration(pressureBehavior.targetValue > 0 ? "press" : "release")
                        easing.type: dimMotion.easing(pressureBehavior.targetValue > 0 ? "press" : "release")
                        easing.bezierCurve: dimMotion.bezierCurve(pressureBehavior.targetValue > 0 ? "press" : "release")
                    }
                }
                Rectangle {
                    id: foamFace
                    Accessible.ignored: true
                    objectName: row.keyName + "FoamFace"
                    anchors.centerIn: parent
                    width: Math.min(22, parent.width / 1.2)
                    height: width
                    radius: width / 2
                    color: handlePlane.contacted ? row.theme.pressedStrong || row.theme.berry : row.theme.berry
                    border.width: Math.min(4, width / 3)
                    border.color: row.theme.card
                    antialiasing: true
                    transform: Scale {
                        origin.x: foamFace.width / 2
                        origin.y: foamFace.height / 2
                        xScale: handlePlane.scaleX
                        yScale: handlePlane.scaleY
                    }
                    // The outer rim catches soft light; the semantic accent
                    // at its centre remains unchanged by decorative lighting.
                    Rectangle {
                        id: foamRim
                        Accessible.ignored: true
                        objectName: row.keyName + "FoamRim"
                        anchors.fill: parent
                        radius: parent.radius
                        visible: row.presentationActive && !slider.visualFocus
                            && row.theme.highContrast !== true && row.theme.reduceTransparency !== true
                            && (row.theme.effectiveGraphicsQuality || row.theme.graphicsQuality) !== "simple"
                            && (gloss > 0 || grain > 0) && width >= 12
                        readonly property real gloss: typeof row.theme.glossStrength === "number"
                            ? Math.max(0, Math.min(1, row.theme.glossStrength / 100)) : 0.6
                        readonly property real grain: typeof row.theme.textureStrength === "number"
                            ? Math.max(0, Math.min(1, row.theme.textureStrength / 100)) : 0.45
                        gradient: Gradient {
                            GradientStop { position: 0; color: Qt.rgba(1, 1, 1, 0.48 * foamRim.gloss) }
                            GradientStop { position: 0.5; color: "transparent" }
                            GradientStop { position: 1; color: Qt.rgba(0, 0, 0, 0.20 * foamRim.grain) }
                        }
                        Rectangle {
                            anchors.fill: parent
                            anchors.margins: foamFace.border.width
                            radius: width / 2
                            color: foamFace.color
                            antialiasing: true
                        }
                    }
                }
            }
        }
        Text {
            id: valueText
            Layout.row: 0
            Layout.column: row.stacked ? 1 : 2
            Layout.preferredWidth: row.stacked ? implicitWidth : 46
            horizontalAlignment: Text.AlignRight
            text: row.valueLabel(slider.value)
            textFormat: Text.PlainText
            font.family: row.theme.fontFamily
            font.variableAxes: row.theme.fontAxes(Font.Normal)
            font.pixelSize: row.theme.typeScale.caption + 1
            color: row.theme.secondary
        }
    }
}
