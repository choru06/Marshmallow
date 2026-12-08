import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "MallowKeys.js" as Activation
import "../../../../../companion-shell" as Shell

Switch {
    id: control
    required property var theme
    // The track must fit even without a label. Reserve a readable column
    // for wrapped text rather than letting it collapse under the indicator.
    readonly property real minimumControlWidth: Math.max(theme.target,
        indicator.width + leftPadding + rightPadding + (text.length ? spacing + theme.target : 0))
    implicitHeight: Math.max(theme.target, indicator.height + topPadding + bottomPadding,
                             contentItem.implicitHeight + topPadding + bottomPadding)
    implicitWidth: Math.max(minimumControlWidth, contentItem.implicitWidth + leftPadding + rightPadding)
    padding: 8
    spacing: 8
    Layout.minimumWidth: minimumControlWidth
    Layout.minimumHeight: implicitHeight
    focusPolicy: Qt.StrongFocus
    Keys.onPressed: event => Activation.activate(control, event)
    Keys.onReleased: event => Activation.release(event)
    font.pixelSize: theme.body
    readonly property real paintedPosition: Math.max(0, Math.min(1, thumbPosition))
    property real thumbPosition: 0
    property bool initialized: false
    Shell.MotionStyle {
        id: switchMotion
        theme: control.theme.pageMotionSettings || {animationsEnabled: false}
        channel: "controls"
        onSignatureChanged: if (control.initialized) {
            control.syncThumb(true);
            control.syncThumbWidth(true);
        }
    }
    function syncThumb(immediate) {
        if (!initialized) return;
        const target = visualPosition;
        // A drag follows the actual Qt switch directly. A committed click,
        // keyboard action or programmatic change uses the shared settle curve.
        const dragging = pressed && Math.abs(position - (checked ? 1 : 0)) > 0.001;
        if (immediate || dragging || !switchMotion.spatial || switchMotion.duration("settle") === 0) {
            thumbClock.stop();
            thumbPosition = target;
        } else if (!thumbClock.running || thumbClock.to !== target) {
            thumbClock.stop();
            if (Math.abs(thumbPosition - target) > 0.0001) {
                thumbClock.to = target;
                thumbClock.start();
            } else thumbPosition = target;
        }
    }
    Component.onCompleted: { initialized = true; syncThumb(true); }
    onVisualPositionChanged: syncThumb(false)
    onPressedChanged: {
        syncThumb(false);
        syncThumbWidth(false);
    }
    onMirroredChanged: syncThumb(true)
    function syncThumbWidth(immediate) {
        if (!initialized) return;
        stretchClock.stop();
        const target = pressed && switchMotion.spatial ? 26 : 20;
        if (immediate || !stretchClock.duration) thumb.width = target;
        else if (thumb.width !== target) {
            stretchClock.to = target;
            stretchClock.start();
        }
    }
    NumberAnimation {
        id: thumbClock
        target: control; property: "thumbPosition"
        duration: switchMotion.duration("settle")
        easing.bezierCurve: switchMotion.bezierCurve("settle")
    }
    NumberAnimation {
        id: stretchClock
        target: thumb; property: "width"
        duration: switchMotion.duration(control.pressed ? "press" : "release")
        easing.bezierCurve: switchMotion.bezierCurve(control.pressed ? "press" : "release")
    }

    indicator: Rectangle {
        width: 48
        height: 28
        x: control.mirrored ? control.leftPadding : control.width - control.rightPadding - width
        y: (control.height - height) / 2
        radius: height / 2
        color: control.checked ? control.theme.accent : control.theme.tint
        border.width: 1
        border.color: control.enabled ? control.theme.accent : control.theme.muted
        Rectangle {
            id: thumb
            width: 20
            height: 20
            radius: 10
            y: 4
            objectName: "switchThumb"
            x: 4 + (parent.width - width - 8) * control.paintedPosition
            color: control.checked ? control.theme.onAccent : control.enabled ? control.theme.ink : control.theme.muted
        }
    }
    contentItem: Text {
        textFormat: Text.PlainText
        text: control.text
        font: control.font
        color: control.enabled ? control.theme.ink : control.theme.muted
        verticalAlignment: Text.AlignVCenter
        leftPadding: control.mirrored ? control.indicator.width + (control.text.length ? control.spacing : 0) : 0
        rightPadding: control.mirrored ? 0 : control.indicator.width + (control.text.length ? control.spacing : 0)
        wrapMode: Text.Wrap
    }
    background: Rectangle {
        color: control.theme.card
        radius: Math.min(control.theme.radius, width / 2, height / 2)
        border.width: control.visualFocus ? 2 : 0
        border.color: control.theme.accent
    }
}
