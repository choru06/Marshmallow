// SPDX-License-Identifier: MIT
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "Format.js" as Format
import "MediaTimeline.js" as Timeline

ColumnLayout {
    id: progress
    required property var theme
    property var media: null
    property color foreground: theme.ink
    property color secondary: Qt.rgba(foreground.r, foreground.g, foreground.b, 0.72)
    readonly property bool seekable: !!media && media.canSetPosition === true
    readonly property real duration: media && Number.isFinite(media.duration) ? Math.max(0, media.duration) : 0
    // A live stream has no length; its position still counts up.
    readonly property bool durationKnown: duration > 0
    readonly property bool inputActive: canInteractNow()
    readonly property real playhead: media && Number.isFinite(media.position)
        ? Math.max(0, durationKnown ? Math.min(duration, media.position) : media.position) : 0
    readonly property int seekStep: Format.seekStep(theme)
    readonly property string currentTrackKey: media && media.trackKey ? media.trackKey : ""
    readonly property real previewPosition: editing && !invalidated ? draftPosition : playhead
    readonly property alias slider: seek
    readonly property string spokenValue: Format.spokenPosition(previewPosition, duration)
    readonly property bool previewActive: editing && !invalidated && movedDuringEdit && inputActive
    readonly property var railPose: Timeline.geometry(seek.availableWidth, 20, paintedPosition, seek.mirrored)
    readonly property var observedPose: Timeline.geometry(seek.availableWidth, 20,
        durationKnown ? playhead / duration : 0, seek.mirrored)
    readonly property bool originVisible: Timeline.showOrigin(previewActive, observedPose, railPose)
    readonly property bool richFinish: theme.highContrast !== true && theme.reduceTransparency !== true
        && (theme.effectiveGraphicsQuality || theme.graphicsQuality) !== "simple"
    readonly property real gloss: Number.isFinite(theme.glossStrength)
        ? Math.max(0, Math.min(100, theme.glossStrength)) / 100 : 0.6
    readonly property var ribbonPose: Timeline.previewRibbon(previewActive,
        observedPose, railPose, richFinish && seekMotion.spatial)
    readonly property string remainingTime: Format.mediaRemaining(previewPosition, duration)
    readonly property string spokenRemaining: Format.spokenRemaining(previewPosition, duration)
    property bool editing: false
    // The terminal authorization survives editing=false publication, but
    // any synchronous presentation/plane change can revoke it.
    property var terminalEdit: null
    property bool invalidated: false
    property bool movedDuringEdit: false
    property real draftPosition: 0
    property string gestureTrack: ""
    property real gestureDuration: 0
    property var gestureMedia: null
    property real paintedPosition: 0
    property bool paintReady: false
    // Different tracks and revised durations are different coordinate planes.
    // Keep the observed value authoritative until same-turn bindings settle.
    property bool coordinatePending: false
    property real foamPressure: 0
    readonly property var foamPose: Timeline.foamPose(railPose.handleSize, foamPressure, seekMotion.stretch)
    signal interacted()
    signal controlFocused(var control)
    spacing: 0

    function clock(seconds) { return Format.elapsed(seconds, duration); }
    // Native cancellation can release the Slider before inputActive's binding
    // has reevaluated. Read the presentation at the action boundary as well.
    function canInteractNow() {
        const windowPresented = !Window.window
            || (Window.visibility !== Window.Hidden && Window.visibility !== Window.Minimized);
        return Timeline.canInteract(visible, enabled, windowPresented, seekable, durationKnown);
    }
    // Home and End jump to the start and the end of the track, like the arrows
    // move by the seek step: one edit that commits on release of the key.
    function jumpTo(seconds) {
        // A keyboard jump is a new gesture, not permission to commit a
        // pointer (or another key) edit that has not been released yet.
        if (!canInteractNow() || editing
                || seek.pressed || seek.ownsPointer() || !Number.isFinite(seconds)) return false;
        if (!beginEdit()) return false;
        draftPosition = Math.max(0, Math.min(duration, seconds));
        movedDuringEdit = true;
        finishEdit();
        return true;
    }
    function beginEdit() {
        if (terminalEdit !== null) return false;
        if (editing) return !invalidated && canInteractNow();
        if (!canInteractNow()) return false;
        // A fresh input session immediately takes ownership of the new plane.
        coordinateSettle.stop();
        coordinatePending = false;
        gestureMedia = media;
        gestureTrack = currentTrackKey;
        gestureDuration = duration;
        draftPosition = seek.value;
        movedDuringEdit = false;
        invalidated = false;
        editing = true;
        interacted();
        return true;
    }
    function cancelEdit() {
        if (terminalEdit !== null) terminalEdit.revoked = true;
        if (!editing) return terminalEdit !== null;
        // Keep the edit invalid until release so subsequent pointer moves
        // cannot start a new gesture with the same still-held press.
        invalidated = true;
        return true;
    }
    function finishEdit() {
        if (!editing || terminalEdit !== null) return;
        const target = gestureMedia;
        const key = gestureTrack;
        const length = gestureDuration;
        const destination = draftPosition;
        const commit = Timeline.canCommit(canInteractNow(), invalidated, movedDuringEdit,
            target === media, key === currentTrackKey, length, duration, destination);
        const terminal = {revoked:false};
        terminalEdit = terminal;
        try {
            editing = false;
            movedDuringEdit = false;
            // These changes can synchronously hide/reopen or replace the
            // media plane. Never send a seek to a different media object,
            // including an away-and-back replacement with the same key.
            if (commit && !terminal.revoked && canInteractNow()
                    && target === media && key === currentTrackKey
                    && Timeline.validDestination(length, duration, destination)
                    && target && typeof target.seekTo === "function")
                target.seekTo(destination, key);
        } finally {
            terminalEdit = null;
        }
        interacted();
    }
    function resetCoordinatePlane() {
        cancelEdit();
        if (!paintReady) return;
        coordinatePending = true;
        syncPaintedPosition(true);
        syncKnob(true);
        coordinateSettle.restart();
    }
    onCurrentTrackKeyChanged: resetCoordinatePlane()
    onMediaChanged: resetCoordinatePlane()
    onInputActiveChanged: {
        if (!inputActive) cancelEdit();
        syncPaintedPosition(true);
        syncKnob(true);
    }
    onInvalidatedChanged: if (editing && invalidated) {
        syncPaintedPosition(true);
        syncKnob(true);
    }
    onPlayheadChanged: if (coordinatePending || (editing && invalidated)) syncPaintedPosition(true)
    onDurationChanged: resetCoordinatePlane()
    function settleCoordinatePlane() {
        if (!coordinatePending) return;
        syncPaintedPosition(true);
        coordinatePending = false;
    }
    Timer {
        id: coordinateSettle
        interval: 0
        onTriggered: progress.settleCoordinatePlane()
    }

    // The fill and knob share one painted position. Actual input and spoken
    // values continue to use the slider and follow a drag without interpolation.
    function syncPaintedPosition(immediate) {
        if (!paintReady) return;
        const target = coordinatePending || !inputActive || (editing && invalidated)
            ? (durationKnown ? Math.max(0, Math.min(1, playhead / duration)) : 0)
            : seek.position;
        if (immediate || coordinatePending || seek.pressed || !inputActive || !seekMotion.spatial || !positionMotion.duration) {
            positionMotion.stop();
            paintedPosition = target;
        } else if (!positionMotion.running || positionMotion.to !== target) {
            positionMotion.stop();
            if (paintedPosition === target) return;
            positionMotion.to = target;
            positionMotion.start();
        }
    }
    function syncKnob(immediate) {
        if (!paintReady) return;
        knobMotion.stop();
        const target = inputActive && editing && !invalidated && seekMotion.spatial && seek.pressed ? 1 : 0;
        if (immediate || !inputActive || invalidated || !seekMotion.spatial || !knobMotion.duration) {
            foamPressure = target;
        } else if (foamPressure !== target) {
            // Retarget from the live pressure, including during a rebound.
            knobMotion.to = target;
            knobMotion.start();
        }
    }
    Component.onCompleted: {
        paintReady = true;
        syncPaintedPosition(true);
    }
    MotionStyle {
        id: seekMotion
        theme: progress.theme
        channel: "controls"
        onSignatureChanged: {
            progress.syncPaintedPosition(true);
            progress.syncKnob(true);
        }
    }
    NumberAnimation {
        id: positionMotion
        target: progress; property: "paintedPosition"
        duration: seekMotion.duration("press")
        easing.type: Easing.OutCubic
    }
    NumberAnimation {
        id: knobMotion
        target: progress; property: "foamPressure"
        duration: seekMotion.duration(seek.pressed ? "press" : "release")
        easing.bezierCurve: seekMotion.bezierCurve(seek.pressed ? "press" : "release")
    }
    Slider {
        id: seek
        objectName: "mediaSeekSlider"
        Layout.fillWidth: true
        implicitHeight: 48
        // Without a length there is nothing to scrub; the times below remain.
        visible: progress.durationKnown
        leftPadding: 10
        rightPadding: 10
        topPadding: 0
        bottomPadding: 0
        from: 0
        to: Timeline.sliderEnd(progress.duration)
        stepSize: progress.seekStep
        snapMode: Slider.NoSnap
        live: true
        enabled: progress.inputActive
        focusPolicy: Qt.StrongFocus
        Accessible.name: "재생 위치"
        Accessible.description: progress.spokenValue + (progress.spokenRemaining ? ", " + progress.spokenRemaining : "") + ", "
            + (enabled ? "왼쪽과 오른쪽 화살표로 " + progress.seekStep + "초, Home과 End로 처음과 끝으로 이동, Escape로 이동 취소"
                       : "이 플레이어는 재생 위치 이동을 지원하지 않습니다")
            + (progress.previewActive ? ", 이동 미리보기. 현재 재생 위치 " + progress.clock(progress.playhead) : "")
        // QQuickSlider::keyReleaseEvent clears pressed even for unrelated
        // keys. Keep the native horizontal/RTL stepping, but only the key
        // that started a keyboard transaction may terminate it.
        property int keyOwner: 0
        function ownsPointer() {
            return (!!physicalContact && physicalContact.active) || (pressed && keyOwner === 0);
        }
        function horizontalKey(key) {
            return key === Qt.Key_Left || key === Qt.Key_Right;
        }
        function retireKeyboardForPointer() {
            if (!keyOwner) return;
            // Two physical input sources cannot share one pending seek.
            // Quarantine the mixed contact until its actual release.
            progress.cancelEdit();
            keyOwner = 0;
        }
        function handleKeyPress(event) {
            if (event.key === Qt.Key_Escape && progress.editing && !event.modifiers) {
                event.accepted = progress.cancelEdit();
                return;
            }
            if (horizontalKey(event.key)) {
                const plain = (event.modifiers & ~Qt.KeypadModifier) === Qt.NoModifier;
                if (ownsPointer() || !plain || !progress.canInteractNow()
                        || (keyOwner && keyOwner !== event.key)
                        || (event.isAutoRepeat && keyOwner !== event.key)) {
                    event.accepted = true;
                    return;
                }
                keyOwner = event.key;
                // Qt owns the value step and mirroring, not the release.
                event.accepted = false;
                return;
            }
            if (event.key !== Qt.Key_Home && event.key !== Qt.Key_End) {
                event.accepted = false;
                return;
            }
            if ((event.modifiers & ~Qt.KeypadModifier) !== Qt.NoModifier) {
                event.accepted = false;
                return;
            }
            event.accepted = true;
            if (!ownsPointer() && !keyOwner && !event.isAutoRepeat)
                progress.jumpTo(event.key === Qt.Key_Home ? 0 : progress.duration);
        }
        function handleKeyRelease(event) {
            if (ownsPointer()) {
                event.accepted = true;
                return;
            }
            if (keyOwner) {
                // Repeated key presses preview more steps but do not issue
                // a series of seeks on synthetic auto-repeat releases.
                event.accepted = event.key !== keyOwner || event.isAutoRepeat;
                if (!event.accepted) keyOwner = 0;
                return;
            }
            event.accepted = horizontalKey(event.key)
                || ((event.key === Qt.Key_Home || event.key === Qt.Key_End)
                    && (event.modifiers & ~Qt.KeypadModifier) === Qt.NoModifier)
                || (event.key === Qt.Key_Escape && progress.editing && progress.invalidated && !event.modifiers);
        }
        Keys.onPressed: event => seek.handleKeyPress(event)
        Keys.onReleased: event => seek.handleKeyRelease(event)
        // Passive contact observation never takes the Slider's native grab.
        PointHandler {
            id: physicalContact
            target: null
            acceptedButtons: Qt.LeftButton
            onActiveChanged: if (active) seek.retireKeyboardForPointer()
        }
        Binding {
            target: seek
            property: "value"
            value: progress.playhead
            when: !seek.pressed
            restoreMode: Binding.RestoreNone
        }
        PointerPull { control: seek; theme: progress.theme; pressed: seek.pressed; follows: false }
        onPressedChanged: {
            if (pressed) progress.beginEdit();
            else { keyOwner = 0; progress.finishEdit(); }
            progress.syncPaintedPosition(pressed);
            progress.syncKnob(false);
        }
        onPositionChanged: progress.syncPaintedPosition(false)
        onMoved: {
            if (!progress.beginEdit() || progress.invalidated) return;
            progress.draftPosition = value;
            progress.movedDuringEdit = true;
            if (!pressed) progress.finishEdit();
        }
        onActiveFocusChanged: {
            if (activeFocus) {
                progress.interacted();
                progress.controlFocused(seek);
            } else {
                progress.cancelEdit();
                if (keyOwner && !ownsPointer()) {
                    keyOwner = 0;
                    if (pressed) pressed = false;
                    else progress.finishEdit();
                }
            }
        }
        background: Item {
            Rectangle {
                objectName: "mediaSeekFocusRing"
                anchors.fill: parent
                anchors.topMargin: 4
                anchors.bottomMargin: 4
                radius: height / 2
                color: "transparent"
                visible: seek.visualFocus
                border.width: progress.theme.highContrast ? 3 : 2
                border.color: progress.foreground
            }
            // The uncommitted interval is a stretched sugar ribbon behind
            // the ordinary fill, including when scrubbing backwards.
            Rectangle {
                objectName: "mediaSeekPreviewRibbon"
                visible: progress.ribbonPose.visible
                x: seek.leftPadding + progress.ribbonPose.x
                y: (parent.height - height) / 2
                width: progress.ribbonPose.width
                height: progress.ribbonPose.height
                radius: Math.min(height, width) / 2
                color: progress.richFinish
                    ? Qt.rgba(progress.foreground.r, progress.foreground.g, progress.foreground.b, 0.12)
                    : "transparent"
                border.color: progress.richFinish
                    ? Qt.rgba(progress.foreground.r, progress.foreground.g, progress.foreground.b, 0.65)
                    : progress.foreground
                border.width: progress.theme.highContrast === true ? 2 : 1
                antialiasing: true
                Accessible.ignored: true
            }
            Rectangle {
                id: rail
                objectName: "mediaSeekRail"
                x: seek.leftPadding + progress.railPose.railX
                y: (parent.height - height) / 2
                width: progress.railPose.railWidth
                height: 4
                radius: 2
                color: Qt.rgba(progress.foreground.r, progress.foreground.g, progress.foreground.b, 0.20)
                Accessible.ignored: true
                Rectangle {
                    objectName: "mediaSeekFill"
                    x: progress.railPose.fillX - progress.railPose.railX
                    width: progress.railPose.fillWidth
                    height: parent.height
                    radius: Math.min(parent.radius, width / 2)
                    color: progress.foreground
                    opacity: seek.enabled ? 1 : 0.6
                }
                // A thin mark shows the player's latest observed position,
                // separately from the uncommitted preview under the pointer.
                Rectangle {
                    objectName: "mediaSeekObservedMark"
                    visible: progress.originVisible
                    x: progress.observedPose.center - progress.railPose.railX - width / 2
                    anchors.verticalCenter: parent.verticalCenter
                    width: 2
                    height: 12
                    radius: 1
                    color: progress.foreground
                    Accessible.ignored: true
                }
            }
        }
        handle: Item {
            // Keep Qt's legal handle centers, hit testing and focus geometry
            // unchanged. Only the inner foam body changes its silhouette.
            x: seek.leftPadding + progress.railPose.handleX
            y: (seek.height - height) / 2
            width: progress.railPose.handleSize
            height: width
            visible: seek.enabled
            Rectangle {
                objectName: "mediaSeekContactBed"
                visible: progress.richFinish && progress.gloss > 0
                    && progress.foamPose.contact > 0 && parent.width >= 14 && !seek.visualFocus
                anchors.horizontalCenter: parent.horizontalCenter
                width: foamBody.width + 4 * progress.foamPose.contact
                height: 3 + 2 * progress.foamPose.contact
                y: parent.height / 2 + foamBody.height * 0.36
                radius: height / 2
                color: progress.foreground
                opacity: 0.22 * progress.gloss * progress.foamPose.contact
                antialiasing: true
                Accessible.ignored: true
            }
            Rectangle {
                id: foamBody
                objectName: "mediaSeekFoamBody"
                anchors.centerIn: parent
                width: progress.foamPose.width
                height: progress.foamPose.height
                radius: progress.foamPose.radius
                color: progress.foreground
                border.width: seek.visualFocus ? Math.min(3, Math.min(width, height) / 2) : 0
                border.color: progress.theme.card
                antialiasing: true
                // Diffuse light spreads as the foam compresses. No glass
                // reflection or change to the semantic foreground color.
                Rectangle {
                    objectName: "mediaSeekSugarHighlight"
                    visible: progress.richFinish && progress.gloss > 0 && parent.width >= 14
                        && !seek.visualFocus
                    width: parent.width * (0.44 + 0.16 * progress.foamPose.contact)
                    height: parent.height * 0.16
                    radius: height / 2
                    anchors.horizontalCenter: parent.horizontalCenter
                    y: parent.height * (0.18 + 0.04 * progress.foamPose.contact)
                    color: progress.theme.card
                    opacity: progress.gloss * 0.72
                    antialiasing: true
                    Accessible.ignored: true
                }
            }
        }
    }
    RowLayout {
        id: timeLabels
        Layout.fillWidth: true
        spacing: 8
        // Measure the actual text widths, including long hour fields.
        // The compact row remains structurally stable as the panel resizes.
        readonly property bool inlineRemaining: progress.remainingTime !== ""
            && width >= positionLabel.implicitWidth + durationLabel.implicitWidth + remainingLabel.implicitWidth + 2 * spacing
        // The slider carries the spoken value; without it the times speak for themselves.
        Accessible.role: Accessible.StaticText
        Accessible.name: progress.durationKnown ? "" : "재생 위치 " + progress.spokenValue
        Accessible.ignored: progress.durationKnown
        Text {
            id: positionLabel
            objectName: "mediaPositionLabel"
            Layout.minimumWidth: 0
            elide: Text.ElideRight
            Accessible.ignored: true
            text: progress.clock(progress.previewPosition)
            textFormat: Text.PlainText
            color: progress.previewActive ? progress.foreground : progress.secondary
            font.features: ({"tnum": 1})
            font.family: progress.theme.fontFamily
            font.variableAxes: progress.theme.fontAxes(Font.Normal)
            font.pixelSize: 12
        }
        Text {
            id: remainingLabel
            objectName: "mediaRemainingLabel"
            visible: timeLabels.inlineRemaining
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            horizontalAlignment: Text.AlignHCenter
            elide: Text.ElideRight
            Accessible.ignored: true
            text: progress.remainingTime ? qsTr("남은 %1").arg(progress.remainingTime) : ""
            textFormat: Text.PlainText
            color: progress.secondary
            font.family: progress.theme.fontFamily
            font.variableAxes: progress.theme.fontAxes(Font.Normal)
            font.pixelSize: 12
        }
        Item { Layout.fillWidth: true; visible: !timeLabels.inlineRemaining }
        Text {
            id: durationLabel
            objectName: "mediaDurationLabel"
            Layout.minimumWidth: 0
            horizontalAlignment: Text.AlignRight
            elide: Text.ElideRight
            Accessible.ignored: true
            text: Format.mediaLength(progress.duration)
            textFormat: Text.PlainText
            color: progress.secondary
            font.features: ({"tnum": 1})
            font.family: progress.theme.fontFamily
            font.variableAxes: progress.theme.fontAxes(Font.Normal)
            font.pixelSize: 12
        }
    }
    Text {
        objectName: "mediaRemainingNarrowLabel"
        visible: progress.remainingTime !== "" && !timeLabels.inlineRemaining
        Layout.fillWidth: true
        Layout.minimumWidth: 0
        horizontalAlignment: Text.AlignRight
        elide: Text.ElideRight
        Accessible.ignored: true
        text: remainingLabel.text
        textFormat: Text.PlainText
        color: progress.secondary
        font.family: progress.theme.fontFamily
        font.variableAxes: progress.theme.fontAxes(Font.Normal)
        font.pixelSize: 12
    }
}
