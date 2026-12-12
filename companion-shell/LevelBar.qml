import QtQuick
import QtQuick.Controls
import "icons/Fluent.js" as Fluent
import "gesture.js" as Gesture
import "LevelGeometry.js" as Geometry
import "ThemeCatalog.js" as Catalog

// A wide draggable level, used for volume and brightness.
Slider {
    id: bar
    required property var theme
    property bool snappingMotion: false
    property bool paintReady: false
    property real paintFraction: 0
    readonly property bool paintActive: canInteractNow()
    function canInteractNow() {
        return Geometry.canInteract(visible, enabled, !Window.window
            || (Window.visibility !== Window.Hidden && Window.visibility !== Window.Minimized));
    }
    readonly property bool contactActive: held || (grab && grab.pressed)
    // Only the logical fraction animates. Resizing and mirroring are exact
    // geometry operations; a direct drag cancels the old writer immediately.
    function syncFill(immediate) {
        if (!paintReady) return;
        const target = position;
        if (immediate || contactActive || !paintActive || !motion.spatial || !fillSizeMotion.duration) {
            fillSizeMotion.stop();
            paintFraction = target;
        } else if (!fillSizeMotion.running || fillSizeMotion.to !== target) {
            fillSizeMotion.stop();
            if (Math.abs(paintFraction - target) < 0.000001) paintFraction = target;
            else { fillSizeMotion.to = target; fillSizeMotion.start(); }
        }
    }
    onPositionChanged: syncFill(false)
    onContactActiveChanged: if (contactActive) { resetWheel(); syncFill(true); }
    onPaintActiveChanged: {
        if (!paintActive) { cancelGesture(); syncFill(true); }
        syncGrip(true);
    }
    onMirroredChanged: { cancelGesture(); syncFill(true); }
    // A contact belongs to the geometry in which it began. An output
    // resize or readout reflow must not reinterpret the old drag distance.
    function retireGeometry() {
        if (grab && (held || grab.pressed)) cancelGesture();
        syncFill(true);
        syncGrip(true);
    }
    onWidthChanged: retireGeometry()
    onHeaderHeightChanged: retireGeometry()
    NumberAnimation {
        id: fillSizeMotion
        target: bar; property: "paintFraction"
        duration: motion.duration("settle")
        easing.bezierCurve: motion.bezierCurve("fade")
    }
    // A single explicit writer makes hidden/replaced surfaces settle even
    // when their target height was already the release destination.
    function syncGrip(immediate) {
        if (!gripBar || !gripSizeMotion) return;
        const target = gripBar.targetHeight;
        if (immediate || !paintActive || !motion.spatial || !gripSizeMotion.duration) {
            gripSizeMotion.stop();
            gripBar.paintedHeight = target;
            return;
        }
        if (gripSizeMotion.running && gripSizeMotion.to === target) return;
        gripSizeMotion.stop();
        if (gripBar.paintedHeight !== target) {
            gripSizeMotion.to = target;
            gripSizeMotion.start();
        }
    }
    NumberAnimation {
        id: gripSizeMotion
        target: gripBar; property: "paintedHeight"
        duration: motion.duration(bar.held ? "press" : "release")
        easing.bezierCurve: motion.bezierCurve(bar.held ? "press" : "release")
    }
    MotionStyle {
        id: motion
        theme: bar.theme
        channel: "controls"
        onSignatureChanged: {
            if (!gripBar) return;
            bar.snappingMotion = true;
            bar.syncFill(true);
            fill.color = Qt.binding(() => fill.targetColor);
            bar.syncGrip(true);
            bar.snappingMotion = false;
        }
    }
    property string label: ""
    property string symbol: ""
    // Opt-in for callers that need the HIG's two-row layout on compact widths.
    property bool adaptiveLabel: false
    // Stream metadata stays a single elided line, including above a compact track.
    property bool elideLabel: false
    readonly property var readout: Geometry.readout(background ? background.width : width,
        elideLabel ? 0 : caption.implicitWidth, Math.max(valueMeasure.implicitWidth, endValueMeasure.implicitWidth,
            currentValueMeasure.implicitWidth), adaptiveLabel)
    readonly property bool stackedLabel: readout.stacked
    readonly property bool separateReadout: readout.separate
    readonly property real titleHeight: Math.max(22, caption.implicitHeight)
    readonly property real headerHeight: !stackedLabel ? 0 : separateReadout
        ? Math.ceil(titleHeight + valueLabel.implicitHeight + 18)
        : Math.max(32, caption.implicitHeight + 12, valueLabel.implicitHeight + 12)
    onStackedLabelChanged: cancelGesture()
    onSeparateReadoutChanged: cancelGesture()
    // The reported level. The handle follows it except while a finger holds it.
    property real level: 0
    // Optional identity of the device whose level this control edits.
    property var targetKey: null
    // Retire authorization before publishing any reset. An away-and-back
    // target change is not permission to resume an older command.
    property var inputEpoch: ({})
    property bool publishingWrite: false
    property bool resettingInput: false
    function canWrite(epoch) {
        return epoch === inputEpoch && !resettingInput && canInteractNow();
    }
    function canStartInput(epoch) {
        return !publishingWrite && canWrite(epoch);
    }
    onTargetKeyChanged: resetTarget()
    onFromChanged: resetTarget()
    onToChanged: resetTarget()
    onStepSizeChanged: resetTarget()
    onEnabledChanged: if (!enabled) cancelGesture()
    onVisibleChanged: if (!visible) cancelGesture()
    // An interrupted contact is not a release. Keep writes already sent,
    // but discard the unsent preview and never commit on cancellation.
    function cancelGesture() {
        if (!grab || !whileDragging || !echoWait) return;
        if (held || publishingWrite) resetTarget();
        else {
            inputEpoch = {};
            grab.dragging = false;
            grab.jumped = false;
            grab.scrolling = true;
            whileDragging.stop();
            resetWheel();
        }
        syncGrip(true);
    }
    function resetTarget() {
        if (!grab || !whileDragging || !echoWait) return;
        if (resettingInput) return;
        resettingInput = true;
        try {
            // A contact that started on another device must never resume on this one.
            inputEpoch = {};
            grab.dragging = false;
            grab.jumped = false;
            grab.scrolling = true;
            whileDragging.stop();
            echoWait.stop();
            unconfirmed = [];
            resetWheel();
            held = false;
            showReported();
            syncGrip(true);
        } finally {
            resettingInput = false;
        }
    }
    // A missing or malformed reading (NaN) would be clamped to the far end;
    // keep showing the last known level instead.
    function showReported() {
        if (!isFinite(level)) return;
        value = level;
        sent = Math.round(level);
    }
    signal settled(int amount)
    // True while a finger or the pointer is dragging the bar.
    property bool held: false
    // Levels sent while dragging are answered after the finger has lifted.
    // Those late readings of earlier writes must not pull the bar back; any
    // other reading (hardware keys, another app) shows at once. If the last
    // write is never confirmed, the bar returns to the device's actual level.
    property var unconfirmed: []
    readonly property bool awaitingEcho: unconfirmed.length > 0
    onLevelChanged: {
        const kind = Geometry.observationKind(level, sent, unconfirmed);
        if (kind === "invalid" || kind === "stale") return;
        if (kind === "observed") resetWheel();
        unconfirmed = [];
        echoWait.stop();
        // Keep the finger's preview, not its obsolete write baseline. This
        // also accepts a synchronous final acknowledgement during commit().
        if (held) sent = Math.round(level);
        else showReported();
    }
    Timer {
        id: echoWait
        interval: 2500
        onTriggered: {
            bar.unconfirmed = [];
            if (!bar.held) bar.showReported();
        }
    }
    Component.onCompleted: { showReported(); paintReady = true; syncFill(true); syncGrip(true); }

    implicitHeight: 48 + headerHeight
    from: 0
    to: 100
    stepSize: 5
    snapMode: Slider.SnapOnRelease
    focusPolicy: Qt.StrongFocus
    Accessible.role: Accessible.Slider
    Accessible.name: label
    readonly property string levelText: Math.round(!held && !awaitingEcho && level > to ? level : value) + "%"
    Accessible.description: levelText
    // A screen reader's adjust gesture moves one step and applies it, like an arrow key.
    function stepBy(steps) {
        const epoch = inputEpoch;
        if (contactActive || !canStartInput(epoch)) return;
        resetWheel();
        if (!canStartInput(epoch)) return;
        const next = Geometry.steppedValue(value, steps, from, to, stepSize);
        if (next === value) return;
        value = next;
        commit(epoch);
    }
    Accessible.onIncreaseAction: stepBy(1)
    Accessible.onDecreaseAction: stepBy(-1)
    property int sent: -1
    function commit(expectedEpoch) {
        const epoch = expectedEpoch === undefined ? inputEpoch : expectedEpoch;
        if (!canStartInput(epoch) || !Number.isFinite(value)) return;
        const amount = Math.round(value);
        if (amount === sent) return;
        // Reserve the echo before dispatch (a device can acknowledge
        // synchronously), but a publication can itself revoke this write.
        publishingWrite = true;
        try {
            if (!canWrite(epoch)) return;
            sent = amount;
            if (!canWrite(epoch)) return;
            unconfirmed = Geometry.rememberWrite(unconfirmed, amount);
            if (!canWrite(epoch)) return;
            echoWait.restart();
            if (canWrite(epoch)) settled(amount);
        } finally {
            publishingWrite = false;
        }
    }
    // Keyboard steps apply at once.
    onMoved: if (!contactActive) {
        const epoch = inputEpoch;
        resetWheel();
        commit(epoch);
    }
    function clamped(amount) { return Math.max(from, Math.min(to, amount)); }
    // Home and End reach the ends and Page Up/Down take a tenth of the range,
    // like other sliders on the desktop.
    function adjustmentKey(key) {
        return [Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down,
                Qt.Key_Home, Qt.Key_End, Qt.Key_PageUp, Qt.Key_PageDown].includes(key);
    }
    function handleKeyPress(event) {
        if (!adjustmentKey(event.key)) return;
        // Native QQuickSlider fallback can write after valueChanged and
        // can act on modified arrows. Own these keys before native handling.
        event.accepted = true;
        const epoch = inputEpoch;
        if (contactActive || !canStartInput(epoch)
                || (event.modifiers & ~Qt.KeypadModifier) !== Qt.NoModifier) return;
        if (event.key === Qt.Key_Left || event.key === Qt.Key_Right) {
            const direction = event.key === Qt.Key_Right ? 1 : -1;
            stepBy(mirrored ? -direction : direction);
            return;
        }
        if (event.key === Qt.Key_Up || event.key === Qt.Key_Down) {
            stepBy(event.key === Qt.Key_Up ? 1 : -1);
            return;
        }
        if (event.key === Qt.Key_PageUp || event.key === Qt.Key_PageDown) {
            stepBy((event.key === Qt.Key_PageUp ? 1 : -1) * Math.max(1, Math.round((to - from) / 10 / stepSize)));
            return;
        }
        resetWheel();
        if (!canStartInput(epoch)) return;
        value = event.key === Qt.Key_Home ? from : to;
        commit(epoch);
    }
    function handleKeyRelease(event) {
        // QQuickSlider clears pressed on any key release. A held physical
        // pointer owns its termination, even for an unrelated key.
        if (contactActive || adjustmentKey(event.key)) event.accepted = true;
    }
    Keys.onPressed: event => bar.handleKeyPress(event)
    Keys.onReleased: event => bar.handleKeyRelease(event)
    // Precision wheel input is scoped to the current device, axis and
    // WheelHandler session. An angle notch and pixel motion are not additive.
    property int wheelRemainder: 0
    property string wheelChannel: ""
    property var wheelDevice: null
    function resetWheel() {
        wheelRemainder = 0;
        wheelChannel = "";
        wheelDevice = null;
    }
    function handleWheel(event, device) {
        event.accepted = false;
        const epoch = inputEpoch;
        if (!canStartInput(epoch) || (event.modifiers & ~Qt.KeypadModifier) !== Qt.NoModifier || event.buttons !== Qt.NoButton) {
            resetWheel();
            return;
        }
        event.accepted = true;
        if (wheelDevice !== device) resetWheel();
        if (!canStartInput(epoch)) return;
        wheelDevice = device;
        if (!canStartInput(epoch)) return;
        const plan = Geometry.wheelStream(wheelRemainder, wheelChannel,
            event.angleDelta.x, event.angleDelta.y, event.pixelDelta.x, event.pixelDelta.y,
            event.inverted, contactActive, value<=from, value>=to);
        wheelChannel = plan.channel;
        if (!canStartInput(epoch)) return;
        wheelRemainder = plan.remainder;
        if (!canStartInput(epoch) || !plan.steps) return;
        const next = Geometry.steppedValue(value, plan.steps, from, to, stepSize);
        if (next === value) { resetWheel(); return; }
        value = next;
        if (!canStartInput(epoch)) return;
        if ((value<=from && wheelRemainder<0) || (value>=to && wheelRemainder>0))
            resetWheel();
        commit(epoch);
    }
    WheelHandler {
        id: wheel
        objectName: "levelWheel"
        target: null
        acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
        activeTimeout: 0.25
        onActiveChanged: if (!active) bar.resetWheel()
        onWheel: event => bar.handleWheel(event, wheel.point.device)
    }
    Connections {
        target: bar.Window.window
        function onActiveChanged() {
            if (!bar.Window.window || !bar.Window.window.active) bar.cancelGesture();
        }
    }
    // Holding the bar keeps the sheet around it still.
    PointerPull { control: bar; theme: bar.theme; pressed: bar.pressed || grab.pressed; follows: false }

    // Apply the level while the finger is still down, a few times a second.
    Timer { id: whileDragging; interval: 140; onTriggered: bar.commit(grab.contactEpoch) }

    // Under a finger the bar moves by how far it is dragged, not to where it is
    // touched: a tap on the label must never send the volume or the backlight to
    // the far end. A mouse click on the track is precise, so it sets the level
    // it points at; the icon and name stay a label (the grip hides there too),
    // and a drag that starts on them moves by distance as with a finger.
    MouseArea {
        id: grab
        anchors.fill: parent
        z: 1
        property var contactEpoch: null
        property real startX: 0
        property real startY: 0
        property real startValue: 0
        property bool dragging: false
        // A real mouse (or trackpad click) pressed the track and set the level there.
        property bool jumped: false
        // A mostly vertical movement never changes the level.
        property bool scrolling: false
        preventStealing: pressed
        readonly property real labelEnd: bar.stackedLabel ? 0 : bar.readout.leading + caption.width + 22
        function levelAt(x) {
            return bar.clamped(bar.from + Geometry.fraction(x, width, bar.mirrored) * (bar.to - bar.from));
        }
        onPressed: mouse => {
            const epoch = bar.inputEpoch;
            if (!bar.canStartInput(epoch)) { mouse.accepted = false; return; }
            contactEpoch = epoch;
            startX = mouse.x;
            startY = mouse.y;
            dragging = false;
            scrolling = bar.stackedLabel && mouse.y < bar.headerHeight;
            jumped = !scrolling && mouse.source === Qt.MouseEventNotSynthesized && Geometry.logicalX(mouse.x, width, bar.mirrored) >= labelEnd;
            if (!bar.canStartInput(epoch)) return;
            if (jumped) {
                bar.held = true;
                if (!bar.canStartInput(epoch)) return;
                bar.value = levelAt(mouse.x);
            }
            if (!bar.canStartInput(epoch)) return;
            startValue = bar.value;
            bar.forceActiveFocus(Qt.MouseFocusReason);
        }
        onPositionChanged: mouse => {
            const epoch = contactEpoch;
            if (!pressed || !bar.canStartInput(epoch)) return;
            const moved = mouse.x - startX;
            if (!dragging) {
                if (scrolling) return;
                const intent = Gesture.intent(moved, mouse.y - startY, 0, 8);
                if (intent < 0) scrolling = true;
                if (intent <= 0) return;
            }
            dragging = true;
            if (!bar.canStartInput(epoch)) return;
            bar.held = true;
            if (!bar.canStartInput(epoch)) return;
            bar.value = Math.max(bar.from, Math.min(bar.to, startValue + Geometry.deltaFraction(moved, width, bar.mirrored) * (bar.to - bar.from)));
            if (bar.canStartInput(epoch)) whileDragging.start();
        }
        function finish() {
            const epoch = contactEpoch;
            if (!dragging && !jumped) return;
            if (!bar.canStartInput(epoch)) { bar.cancelGesture(); return; }
            dragging = false;
            jumped = false;
            whileDragging.stop();
            if (!bar.canStartInput(epoch)) return;
            if (bar.stepSize > 0)
                bar.value = bar.clamped(bar.from + Math.round((bar.value - bar.from) / bar.stepSize) * bar.stepSize);
            bar.commit(epoch);
            if (!bar.canWrite(epoch)) return;
            bar.held = false;
            if (!bar.awaitingEcho) bar.showReported();
        }
        onReleased: finish()
        onCanceled: bar.cancelGesture()
    }

    background: Rectangle {
        // A separate header belongs inside the focus outline, outside the capsule.
        radius: bar.stackedLabel
            ? Math.max(0, Math.min(Catalog.controlRadius(bar.theme), width / 2, height / 2))
            : Math.max(0, Math.min(width, height) / 2)
        color: bar.stackedLabel ? "transparent" : bar.theme.card
        Rectangle {
            visible: bar.stackedLabel
            anchors.bottom: parent.bottom
            width: parent.width
            height: parent.height - bar.headerHeight
            radius: Math.max(0, Math.min(width, height) / 2)
            color: bar.theme.card
        }
        Rectangle {
            id: fill
            objectName: "levelFill"
            anchors.bottom: parent.bottom
            height: parent.height - bar.headerHeight
            // The whole track still has a 48px touch target. Its painted fill
            // must represent the exact level, including a truly empty zero.
            readonly property real targetWidth: Math.max(0, Math.min(parent.width, bar.position * parent.width))
            width: Math.max(0, Math.min(parent.width, bar.paintFraction * parent.width))
            x: Geometry.fillStart(parent.width, width, bar.mirrored)
            visible: width > 0 && height > 0
            radius: Math.max(0, Math.min(width, height) / 2)
            readonly property color targetColor: bar.visualFocus || bar.held ? bar.theme.pressed : bar.theme.tint
            color: targetColor

            // A thin syrup-like lip follows the fill, not the label or input
            // plane. All pixels between the two edge stops use the exact
            // existing semantic fill color; no animated texture or Canvas.
            function finishAmount(value, fallback) {
                return typeof value === "number" && Number.isFinite(value)
                    ? Math.max(0, Math.min(100, value)) / 100 : fallback;
            }
            readonly property real syrupGloss: finishAmount(bar.theme.glossStrength, 0.6)
            readonly property real syrupTexture: finishAmount(bar.theme.textureStrength, 0.45)
            readonly property real syrupEdgeFraction: Math.min(0.16, 5 / Math.max(1, height))
            readonly property bool syrupFinish: visible && width >= 12 && color.a === 1 && bar.enabled
                && bar.theme.highContrast !== true && bar.theme.reduceTransparency !== true && !bar.visualFocus
                && (bar.theme.effectiveGraphicsQuality || bar.theme.graphicsQuality) !== "simple"
                && (syrupGloss > 0 || syrupTexture > 0)
            readonly property color syrupLight: bar.theme.isDark ? bar.theme.ink : bar.theme.paper
            readonly property color syrupShade: bar.theme.isDark ? bar.theme.paper : bar.theme.ink
            gradient: syrupFinish ? syrupGradient : null
            Gradient {
                id: syrupGradient
                GradientStop { position: 0; color: Qt.tint(fill.color, Qt.rgba(fill.syrupLight.r, fill.syrupLight.g, fill.syrupLight.b, 0.30 * fill.syrupGloss)) }
                GradientStop { position: fill.syrupEdgeFraction; color: fill.color }
                GradientStop { position: 1 - fill.syrupEdgeFraction; color: fill.color }
                GradientStop { position: 1; color: Qt.tint(fill.color, Qt.rgba(fill.syrupShade.r, fill.syrupShade.g, fill.syrupShade.b, 0.20 * fill.syrupTexture)) }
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
            // On the inline layout the grip must not cross the percentage
            // label either. The actual fill remains visible at every level.
            visible: bar.stackedLabel ? fill.width >= 48
                : fill.width >= grab.labelEnd
                  && (x + width + 6 <= valueLabel.x || x >= valueLabel.x + valueLabel.width + 6)
            x: Geometry.gripStart(parent.width, fill.width, width, 9, bar.mirrored)
            anchors.verticalCenter: fill.verticalCenter
            width: Geometry.gripWidth(height, motion.spatial)
            // Reduced motion preserves the immediate held-state marker
            // required by the accessibility test, without animated stretch.
            readonly property real targetHeight: !bar.held || !bar.paintActive ? 20
                : !motion.spatial ? 26 : 20 + 6 * Math.min(1, motion.stretch / 0.035)
            property real paintedHeight: 20
            onTargetHeightChanged: bar.syncGrip(false)
            height: Math.max(20, Math.min(26, paintedHeight))
            radius: width / 2
            color: bar.theme.berry
            antialiasing: true
            readonly property bool settling: gripSizeMotion.running
        }
        ShellGlyph {
            id: glyph
            theme: bar.theme
            tone: bar.theme.berry
            x: bar.mirrored ? parent.width - width - bar.readout.margin : bar.readout.margin
            y: bar.separateReadout ? 6 + (bar.titleHeight - height) / 2
                : ((bar.stackedLabel ? bar.headerHeight : parent.height) - height) / 2
            width: bar.readout.icon
            height: 22
            source: Fluent.urlFor(bar.symbol)
        }
        Text {
            id: caption
            objectName: "levelCaption"
            x: bar.mirrored ? parent.width - bar.readout.leading - width : bar.readout.leading
            width: Math.min(implicitWidth, bar.readout.captionWidth)
            wrapMode: bar.stackedLabel && !bar.elideLabel ? Text.Wrap : Text.NoWrap
            elide: bar.stackedLabel && !bar.elideLabel ? Text.ElideNone : Text.ElideRight
            y: bar.separateReadout ? 6 + (bar.titleHeight - height) / 2
                : ((bar.stackedLabel ? bar.headerHeight : parent.height) - height) / 2
            text: bar.label
            textFormat: Text.PlainText
            font.family: bar.theme.fontFamily
            font.variableAxes: bar.theme.fontAxes(Font.Bold)
            font.weight: Font.Bold
            font.pixelSize: bar.theme.typeScale.control
            color: bar.theme.berry
        }
        Text {
            id: valueMeasure
            visible: false
            text: Math.round(bar.from) + "%"
            font: valueLabel.font
        }
        Text {
            id: endValueMeasure
            visible: false
            text: Math.round(bar.to) + "%"
            font: valueLabel.font
        }
        Text {
            id: currentValueMeasure
            visible: false
            text: bar.levelText
            font: valueLabel.font
        }
        Text {
            id: valueLabel
            objectName: "levelValueLabel"
            width: bar.readout.valueWidth
            horizontalAlignment: bar.mirrored ? Text.AlignLeft : Text.AlignRight
            wrapMode: Text.WrapAnywhere
            x: bar.mirrored ? bar.readout.trailing : parent.width - width - bar.readout.trailing
            y: bar.separateReadout ? 12 + bar.titleHeight
                : ((bar.stackedLabel ? bar.headerHeight : parent.height) - height) / 2
            text: bar.levelText
            textFormat: Text.PlainText
            font.family: bar.theme.fontFamily
            font.variableAxes: bar.theme.fontAxes(Font.Normal)
            font.pixelSize: bar.theme.typeScale.caption + 1
            color: bar.theme.secondary
        }
        Rectangle {
            anchors.fill: parent
            anchors.margins: 2
            radius: Math.max(0, parent.radius - 2)
            color: "transparent"
            border.width: bar.visualFocus ? 2 : 0
            border.color: bar.theme.berry
        }
    }
    handle: Item {}
}
