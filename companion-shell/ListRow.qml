import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "icons/Fluent.js" as Fluent
import "RowCapsule.js" as Capsule
import "mallow-kit/SemanticKeys.js" as SemanticKeys
import "ThemeCatalog.js" as Catalog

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
    function settlePaint(resetColor = false) {
        const track = trailing?.item;
        if (track && typeof track.settle === "function") track.settle(resetColor);
    }
    MotionStyle {
        id: motion
        theme: row.theme
        channel: "controls"
        onSignatureChanged: {
            if (!rowBackground) return;
            row.snappingMotion = true;
            row.settlePaint(true);
            rowBackground.color = Qt.binding(() => rowBackground.targetColor);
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
    // Share the same keyboard/controller contract as TouchButton.
    // Space retains the native Button path; directional keys are not consumed.
    function handleActivationKey(event) {
        return SemanticKeys.buttonPress(event, row.enabled, () => row.click());
    }
    Keys.onPressed: event => row.handleActivationKey(event)
    Keys.onReleased: event => SemanticKeys.buttonRelease(event)
    PointerPull { id: pull; objectName: "listRowPointerPull"; control: row; theme: row.theme; pressed: row.pressed || row.down }

    background: Item {
        id: backdrop
        readonly property real outerRadius: row.parent?.groupRadius ?? (Catalog.controlRadius(row.theme) + 4)
        Translate { id: contactOffset; x: pull.offset.x; y: pull.offset.y }
        Rectangle {
            id: rowBackground
            objectName: "listRowFace"
            anchors.fill: parent
            anchors.margins: 4
            transform: contactOffset
            radius: Math.max(0, Math.min(backdrop.outerRadius - 4, width / 2, height / 2))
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
            transform: contactOffset
            radius: Math.max(0, Math.min(backdrop.outerRadius - 1, width / 2, height / 2))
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
        transform: contactOffset
        Loader {
            active: row.symbol !== ""
            visible: active
            Layout.preferredWidth: 22
            Layout.preferredHeight: 22
            sourceComponent: ShellGlyph {
                theme: row.theme
                tone: row.theme.berry
                source: Fluent.urlFor(row.symbol)
            }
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
        // Build the current affordance synchronously, without an unused
        // chevron in every switch or a complete animated switch in every action.
        Loader {
            id: trailing
            sourceComponent: row.toggle ? toggleComponent : chevronComponent
            Layout.preferredWidth: item ? item.Layout.preferredWidth : 0
            Layout.preferredHeight: item ? item.Layout.preferredHeight : 0
        }
    }
    Component {
        id: chevronComponent
        ShellGlyph {
            theme: row.theme
            tone: row.theme.secondary
            source: Fluent.urlFor(row.mirrored ? "go-previous" : "next")
            Layout.preferredWidth: 18
            Layout.preferredHeight: 18
        }
    }
    Component {
        id: toggleComponent
        Rectangle {
            id: switchTrack
            objectName: row.objectName + "Track"
            Layout.preferredWidth: 52
            Layout.preferredHeight: 32
            radius: Math.min(width, height) / 2
            function settle(resetColor) {
                switchKnob.syncPhase(true);
                if (resetColor) color = Qt.binding(() => switchTrack.targetColor);
            }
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
                readonly property var rest: Capsule.geometry(switchTrack.width, switchTrack.height, 24)
                y: (switchTrack.height - height) / 2
                readonly property real targetX: Capsule.target(switchTrack.width, 24, row.current, row.mirrored, switchTrack.height)
                readonly property real targetPhase: row.current ? 1 : 0
                property real paintedPhase: targetPhase
                property bool phaseReady: false
                x: Capsule.position(switchTrack.width, 24, elastic ? paintedPhase : targetPhase,
                    row.mirrored, switchTrack.height)
                width: rest.diameter
                height: rest.diameter

                // Animate a dimensionless spring, not pixel coordinates.
                // Resize changes only geometry; it neither retargets nor
                // snaps an in-flight choice. No deferred callback can outlive
                // the delegate. Reversal starts at the currently painted phase.
                readonly property bool elastic: row.toggle && motion.spatial && row.paintActive
                function syncPhase(immediate) {
                    if (!phaseReady) return;
                    phaseMotion.stop();
                    if (immediate || !elastic || !motion.duration("settle")
                            || Math.abs(paintedPhase-targetPhase)<0.000001)
                        paintedPhase=targetPhase;
                    else {
                        phaseMotion.to=targetPhase;
                        phaseMotion.start();
                    }
                }
                Component.onCompleted: { phaseReady=true; syncPhase(true); }
                onTargetPhaseChanged: syncPhase(false)
                onElasticChanged: syncPhase(true)
                readonly property var pose: Capsule.pose(elastic ? x : targetX,
                    switchTrack.width, 24, elastic ? motion.stretch : 0, switchTrack.height)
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
                        visible: parent.height >= 8 && row.paintActive && row.theme.highContrast !== true && row.theme.reduceTransparency !== true
                            && (row.theme.effectiveGraphicsQuality || row.theme.graphicsQuality) !== "simple"
                            && color.a > 0
                        Accessible.ignored: true
                    }
                }
                NumberAnimation {
                    id: phaseMotion
                    target: switchKnob; property: "paintedPhase"
                    duration: motion.duration("settle")
                    easing.type: motion.easing("settle")
                    easing.bezierCurve: motion.bezierCurve("settle")
                    easing.overshoot: motion.overshoot
                }
            }
        }
    }
}
