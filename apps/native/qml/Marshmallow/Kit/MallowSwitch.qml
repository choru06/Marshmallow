import QtQuick
import "../../../../../companion-shell/ThemeCatalog.js" as Catalog
import QtQuick.Controls
import QtQuick.Layouts
import "../../../../../companion-shell/mallow-kit/SemanticKeys.js" as Activation
import "../../../../../companion-shell" as Shell

Switch {
    id: control
    readonly property real controlGloss: Catalog.opticalStrength(theme,"control","glossStrength",0)
    readonly property real controlTexture: Catalog.opticalStrength(theme,"control","textureStrength",0)
    required property var theme
    // The track must fit even without a label. Reserve a readable column
    // for wrapped text rather than letting it collapse under the indicator.
    readonly property real minimumControlWidth: Math.max(theme.target,
        48 + leftPadding + rightPadding + (text.length ? spacing + theme.target : 0))
    implicitHeight: Math.max(theme.target, 28 + topPadding + bottomPadding,
                             contentItem.implicitHeight + topPadding + bottomPadding)
    implicitWidth: Math.max(minimumControlWidth, contentItem.implicitWidth + leftPadding + rightPadding)
    padding: 8
    spacing: 8
    Layout.minimumWidth: minimumControlWidth
    Layout.minimumHeight: implicitHeight
    focusPolicy: Qt.StrongFocus
    Keys.onPressed: event => Activation.buttonPress(event, control.enabled, () => control.click())
    Keys.onReleased: event => Activation.buttonRelease(event)
    font.pixelSize: theme.body
    readonly property real paintedPosition: Math.max(0, Math.min(1, thumbPosition))
    property real thumbPosition: 0
    property bool initialized: false
    readonly property bool motionActive: enabled && visible
        && Window.visibility !== Window.Hidden && Window.visibility !== Window.Minimized
    property real thumbSpan: 20
    // One bounded silhouette combines the existing contact clock with the
    // travel phase. No new clock: external changes and rapid reversals also
    // stretch the foam, and the endpoints are round once contact settles.
    readonly property real paintedThumbWidth: motionActive && switchMotion.spatial ? foamWidth(paintedPosition, thumbSpan, switchMotion.stretch) : 20
    function foamWidth(position, span, stretch) {
        const p = Math.max(0, Math.min(1, position));
        const contact = Math.max(-1 / 3, Math.min(1, (span - 20) / 6));
        const travel = 4 * p * (1 - p) * Math.max(0, Math.min(1, stretch / 0.035));
        // Saturating blend: two simultaneous effects never inflate the foam.
        return 20 + 6 * (contact + (1 - contact) * travel);
    }
    function thumbLeft(position, width, trackWidth) {
        // Track the same nominal 20px centre until the expanding silhouette
        // reaches the 4px inset. Expansion cannot drive the input or value.
        const p = Math.max(0, Math.min(1, position));
        const center = 14 + (trackWidth - 28) * p;
        return Math.max(4, Math.min(trackWidth - width - 4, center - width / 2));
    }
    // A capsule with the area of the original 20px circle. Compression
    // redistributes the silhouette instead of inflating a pill like a balloon.
    readonly property real paintedThumbHeight: capsuleHeight(paintedThumbWidth)
    function capsuleHeight(w) {
        const area = 100 * Math.PI;
        const corner = 1 - Math.PI / 4;
        if (w < 20) return area / w + corner * w;
        return 2 * area / (w + Math.sqrt(w * w - 4 * corner * area));
    }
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
        if (immediate || dragging || !motionActive || !switchMotion.spatial || switchMotion.duration("settle") === 0) {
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
    Component.onCompleted: { initialized = true; syncThumb(true); syncThumbWidth(true); }
    onMotionActiveChanged: if (!motionActive) { syncThumb(true); syncThumbWidth(true); }
    onVisualPositionChanged: syncThumb(false)
    onPressedChanged: {
        syncThumb(false);
        syncThumbWidth(false);
    }
    onMirroredChanged: syncThumb(true)
    function syncThumbWidth(immediate) {
        if (!initialized) return;
        stretchClock.stop();
        const target = pressed && motionActive && switchMotion.spatial
            ? 20 + 6 * Math.min(1, switchMotion.stretch / 0.035) : 20;
        if (immediate || !motionActive || !switchMotion.spatial || !stretchClock.duration) thumbSpan = target;
        else if (thumbSpan !== target) {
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
        target: control; property: "thumbSpan"
        duration: switchMotion.duration(control.pressed ? "press" : "release")
        easing.bezierCurve: switchMotion.bezierCurve(control.pressed ? "press" : "release")
    }

    // Layouts request the nominal size above; explicitly constrained hosts
    // and intermediate resize states still keep all painted pixels inside.
    function trackGeometry(w,h,left,right,top,bottom,mirrored) {
        const finite=v=>Number.isFinite(v)?Math.max(0,v):0;
        w=finite(w); h=finite(h);
        left=Math.min(finite(left),w/2); right=Math.min(finite(right),w/2);
        top=Math.min(finite(top),h/2); bottom=Math.min(finite(bottom),h/2);
        const scale=Math.min(1,(w-left-right)/48,(h-top-bottom)/28);
        const width=48*scale, height=28*scale;
        return {scale:scale,width:width,height:height,x:mirrored?left:w-right-width,
            y:top+(h-top-bottom-height)/2};
    }
    readonly property var trackPose: trackGeometry(width,height,leftPadding,rightPadding,topPadding,bottomPadding,mirrored)
    indicator: Rectangle {
        id: track
        width: control.trackPose.width
        height: control.trackPose.height
        x: control.trackPose.x
        y: control.trackPose.y
        visible: width>0 && height>0
        radius: height / 2
        color: control.checked ? control.theme.accent : control.theme.tint
        border.width: 1
        border.color: control.enabled ? control.theme.accent : control.theme.muted
        // The inset has a diffuse contact lip rather than an extra floating
        // shadow. Preserve the exact semantic colour through its broad centre
        // and keep the same border. No additional item, layer or shader.
        readonly property bool richTrack: control.enabled && control.theme.materialEffectsAllowed === true
            && !control.visualFocus && (control.controlGloss > 0 || control.controlTexture > 0)
        gradient: richTrack ? foamWell : null
        Gradient {
            id: foamWell
            GradientStop { position: 0; color: Qt.tint(track.color, Qt.rgba(0, 0, 0, 0.14 * control.controlTexture / 100)) }
            GradientStop { position: 0.22; color: track.color }
            GradientStop { position: 0.78; color: track.color }
            GradientStop { position: 1; color: Qt.tint(track.color, Qt.rgba(1, 1, 1, 0.16 * control.controlGloss / 100)) }
        }
        Rectangle {
            id: thumb
            width: control.paintedThumbWidth * control.trackPose.scale
            height: control.paintedThumbHeight * control.trackPose.scale
            radius: Math.min(width, height) / 2
            y: (parent.height - height) / 2
            objectName: "switchThumb"
            x: control.thumbLeft(control.paintedPosition, control.paintedThumbWidth, 48) * control.trackPose.scale
            color: control.checked ? control.theme.onAccent : control.enabled ? control.theme.ink : control.theme.muted
            // A tiny edge reflection follows the same capsule; its solid
            // semantic fill and track boundary stay intact at all times.
            Rectangle {
                objectName: "switchSugarHighlight"
                visible: width >= 4 && height >= 4 && control.enabled && control.theme.materialEffectsAllowed === true
                    && control.controlGloss > 0 && !control.visualFocus
                enabled: false
                Accessible.ignored: true
                anchors.fill: parent
                anchors.margins: 2
                radius: Math.min(width, height) / 2
                gradient: Gradient {
                    GradientStop { position: 0; color: Qt.rgba(1, 1, 1, 0.20 * control.controlGloss / 100) }
                    GradientStop { position: 0.33 + 0.08 * Math.max(0, (control.paintedThumbWidth - 20) / 6); color: "transparent" }
                    GradientStop { position: 0.78; color: "transparent" }
                    GradientStop { position: 1; color: Qt.rgba(0, 0, 0, 0.12 * control.controlGloss / 100) }
                }
            }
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
        radius: Catalog.controlFaceRadius(control.theme, width, height)
        border.width: control.visualFocus ? Catalog.controlStroke(control.theme.spacing, true) : 0
        border.color: control.theme.accent
    }
}
