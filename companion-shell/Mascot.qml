import QtQuick
import "MascotExpression.js" as Expression

// The marshmallow from the wallpaper, small, with a face that follows what the shell is doing.
Item {
    id: mascot
    required property var theme
    property bool presentationActive: true
    readonly property bool presentationVisible: visible && presentationActive
        && Window.visibility !== Window.Hidden && Window.visibility !== Window.Minimized
    // "calm", "sleep", "happy", "curious" or "relieved"
    property string mood: "calm"
    readonly property bool lively: mascotMotion.spatial
    readonly property bool decorative: mascotMotion.ambient && presentationVisible
    readonly property bool celebrating: hop.running
    property bool motionReady: false
    property real cheerPhase: 0
    property real breathPhase: 0
    readonly property var bodyPose: Expression.bodyPose(cheerPhase, breathPhase,
        mascotMotion.stretch, mascotMotion.ambientAmplitude, mascotMotion.travel, lively && presentationVisible)
    readonly property real bodyScaleX: bodyPose.x
    readonly property real bodyScaleY: bodyPose.y
    MotionStyle {
        id: mascotMotion
        theme: mascot.theme
        channel: "ambient"
        onSignatureChanged: if (mascot.motionReady) mascot.refreshMotion()
    }
    readonly property color ink: "#493239"
    readonly property bool asleep: mood === "sleep"
    readonly property bool happy: mood === "happy"
    readonly property bool curious: mood === "curious"
    readonly property bool relieved: mood === "relieved"
    readonly property var expression: Expression.expression(mood, blinking)
    // Keep the character's own recognizable toasted-milk palette in every
    // theme; the surrounding shell still uses the user's semantic colors.
    readonly property bool highContrast: theme.highContrast === true
    readonly property bool opaqueFinish: theme.reduceTransparency === true
    readonly property bool richFinish: !highContrast && !opaqueFinish
        && (theme.effectiveGraphicsQuality || theme.graphicsQuality) !== "simple"
    readonly property real gloss: finishStrength(theme.glossStrength, 0.6)
    readonly property real texture: finishStrength(theme.textureStrength, 0.45)
    function finishStrength(value, fallback) {
        return typeof value === "number" && Number.isFinite(value)
            ? Math.max(0, Math.min(100, value)) / 100 : fallback;
    }
    readonly property real lift: bodyPose.lift
    // The body can lift, but both optical shadow layers remain on the ground.
    readonly property var contactPose: Expression.foamOptics(lift, bodyScaleX, bodyScaleY)
    property bool blinking: false
    implicitWidth: 76
    implicitHeight: 60

    function cheer() {
        if (!motionReady || !lively || !presentationVisible) return;
        breathe.stop();
        // Keep the painted breath until the compression group takes over.
        hop.restart();
    }
    function refreshMotion() {
        hop.stop();
        breathe.stop();
        reopen.stop();
        cheerPhase = 0;
        breathPhase = 0;
        blinking = false;
        if (presentationVisible && mascotMotion.ambient && mood === "sleep") breathe.restart();
    }
    Component.onCompleted: {
        motionReady = true;
        refreshMotion();
        if (mood === "happy") cheer();
    }
    onMoodChanged: if (motionReady) {
        if (mood === "happy" && lively && presentationVisible) {
            reopen.stop();
            blinking = false;
            cheer();
        } else refreshMotion();
    }
    onPresentationVisibleChanged: if (motionReady) refreshMotion()
    onDecorativeChanged: if (motionReady) refreshMotion()

    // No decorative timers or repeating motion remain active when ambient motion is off.
    Timer {
        objectName: "mascotBlink"
        interval: 2600 + Math.random() * 2600
        running: !mascot.asleep && !mascot.relieved && mascot.decorative
        repeat: true
        onTriggered: { mascot.blinking = true; reopen.restart(); interval = 2600 + Math.random() * 2600; }
    }
    Timer { id: reopen; interval: 130; onTriggered: mascot.blinking = false }
    SequentialAnimation {
        id: hop
        ParallelAnimation {
            NumberAnimation {
                target: mascot; property: "cheerPhase"; to: -1
                duration: mascotMotion.duration("press")
                easing.type: mascotMotion.easing("press")
                easing.bezierCurve: mascotMotion.bezierCurve("press")
            }
            NumberAnimation {
                target: mascot; property: "breathPhase"; to: 0
                duration: mascotMotion.duration("press")
                easing.type: Easing.OutCubic
            }
        }
        NumberAnimation {
            target: mascot; property: "cheerPhase"; to: 1
            duration: Math.round(mascotMotion.duration("enter") * 0.45)
            easing.type: mascotMotion.easing("enter")
            easing.bezierCurve: mascotMotion.bezierCurve("enter")
            easing.overshoot: mascotMotion.overshoot
        }
        NumberAnimation {
            target: mascot; property: "cheerPhase"; to: 0
            duration: mascotMotion.duration("release")
            easing.type: mascotMotion.easing("release")
            easing.bezierCurve: mascotMotion.bezierCurve("release")
            easing.overshoot: mascotMotion.overshoot
        }
        onFinished: if (mascot.decorative && mascot.asleep) breathe.restart()
    }
    SequentialAnimation {
        id: breathe
        objectName: "mascotBreathing"
        loops: Animation.Infinite
        NumberAnimation {
            target: mascot; property: "breathPhase"; to: 1
            duration: mascotMotion.duration("ambient")
            easing.type: Easing.InOutSine
        }
        NumberAnimation {
            target: mascot; property: "breathPhase"; to: 0
            duration: mascotMotion.duration("ambient")
            easing.type: Easing.InOutSine
        }
    }

    // The original 76×60 artwork remains proportionate in compact empty
    // states and larger previews. Scale the entire drawing, not individual
    // facial coordinates, and keep the bottom contact point anchored.
    Item {
        id: artwork
        objectName: "mascotArtwork"
        width: 76
        height: 60
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: parent.bottom
        transformOrigin: Item.Bottom
        scale: Math.max(0, Math.min(mascot.width / width, mascot.height / height))
        Accessible.ignored: true

        // Broad, low-density scattered light beneath the contact core. A
        // single rounded primitive, no blur pass, texture or animation owner.
        Rectangle {
            objectName: "mascotPenumbra"
            anchors.horizontalCenter: parent.horizontalCenter
            anchors.bottom: parent.bottom
            width: mascot.contactPose.penumbraWidth
            height: mascot.contactPose.penumbraHeight
            radius: height / 2
            color: "#E7A0AD"
            opacity: mascot.contactPose.penumbraOpacity * mascot.texture
            visible: mascot.richFinish && mascot.texture > 0
            antialiasing: true
        }
        Rectangle {
            objectName: "mascotContactShadow"
            anchors.horizontalCenter: parent.horizontalCenter
            anchors.bottom: parent.bottom
            width: mascot.contactPose.width
            height: 5
            radius: 2.5
            color: "#E7A0AD"
            opacity: mascot.contactPose.opacity
            visible: !mascot.highContrast && !mascot.opaqueFinish
        }
        Item {
            id: figure
            objectName: "mascotFigure"
            anchors.fill: parent
            transform: [
                Translate { y: -mascot.lift },
                Scale {
                    origin.x: figure.width / 2
                    origin.y: figure.height
                    xScale: mascot.bodyScaleX
                    yScale: mascot.bodyScaleY
                }
            ]
            Rectangle {
                id: bodyShape
                objectName: "mascotBody"
                anchors.horizontalCenter: parent.horizontalCenter
                anchors.bottom: parent.bottom
                anchors.bottomMargin: 2
                width: parent.width - 4
                height: parent.height - 6
                topLeftRadius: height * 0.62
                topRightRadius: height * 0.62
                bottomLeftRadius: 14
                bottomRightRadius: 14
                color: "#FFF6EE"
                border.width: mascot.highContrast ? 2 : 1.5
                border.color: mascot.highContrast ? mascot.ink : "#EFC3CB"
                gradient: mascot.richFinish && (mascot.gloss > 0 || mascot.texture > 0) ? toastedMilk : null
                Gradient {
                    id: toastedMilk
                    GradientStop { position: 0; color: Qt.tint(bodyShape.color, Qt.rgba(1, 1, 1, 0.8 * mascot.gloss)) }
                    GradientStop { position: 0.48; color: bodyShape.color }
                    // As foam compresses, the toasted lower band grows into
                    // the body. Extension and rest keep the original palette.
                    GradientStop {
                        position: 0.76 - 0.10 * mascot.contactPose.density
                        color: Qt.tint(bodyShape.color, Qt.rgba(0.99, 0.84, 0.80, 0.4 * mascot.texture))
                    }
                    GradientStop {
                        position: 1
                        color: Qt.tint(bodyShape.color, Qt.rgba(0.87, 0.59, 0.60,
                            (0.50 + 0.10 * mascot.contactPose.density) * mascot.texture))
                    }
                }
                antialiasing: true
            }
            Repeater {
                model: [-1, 1]
                Item {
                    id: side
                    required property int modelData
                    x: bodyShape.x + bodyShape.width / 2 + modelData * 13 - 4
                    y: bodyShape.y + bodyShape.height * 0.52
                    // Eye: a dot when open, a short line when closed.
                    Rectangle {
                        id: eye
                        objectName: side.modelData < 0 ? "mascotLeftEye" : "mascotRightEye"
                        readonly property real targetWidth: side.modelData < 0 ? mascot.expression.leftWidth : mascot.expression.rightWidth
                        readonly property real targetHeight: side.modelData < 0 ? mascot.expression.leftHeight : mascot.expression.rightHeight
                        width: targetWidth
                        height: targetHeight
                        x: (8 - width) / 2
                        y: (8 - height) / 2
                        radius: Math.min(width, height) / 2
                        color: mascot.ink
                        // A small catchlight is visible only in a genuinely open
                        // eye, never as a white flash across a closed eyelid.
                        Rectangle {
                            objectName: side.modelData < 0 ? "mascotLeftCatchlight" : "mascotRightCatchlight"
                            x: 1
                            y: 1
                            width: 2
                            height: 2
                            radius: 1
                            color: "#FFF6EE"
                            opacity: 0.9 * mascot.gloss
                            visible: mascot.richFinish && !mascot.asleep && !mascot.relieved && !mascot.blinking
                                && eye.height >= 5 && opacity > 0
                        }
                        // Stop any in-flight blink dimensions when ambient motion
                        // is disabled, not merely future Behavior animations.
                        Connections {
                            target: mascot
                            function onDecorativeChanged() {
                                if (!mascot.decorative) {
                                    eye.width = Qt.binding(() => eye.targetWidth);
                                    eye.height = Qt.binding(() => eye.targetHeight);
                                }
                            }
                        }
                        // The lid closes and opens instead of swapping shapes; off with ambient motion.
                        Behavior on width {
                            enabled: mascot.decorative
                            NumberAnimation { duration: Math.round(mascotMotion.duration("press") * 0.5); easing.type: Easing.OutCubic }
                        }
                        Behavior on height {
                            enabled: mascot.decorative
                            NumberAnimation { duration: Math.round(mascotMotion.duration("press") * 0.5); easing.type: Easing.OutCubic }
                        }
                    }
                    Rectangle {
                        objectName: side.modelData < 0 ? "mascotLeftBrow" : "mascotRightBrow"
                        visible: mascot.curious
                        x: 1
                        y: side.modelData < 0 ? -3 : -5
                        width: 7
                        height: 2
                        radius: 1
                        rotation: side.modelData < 0 ? -12 : 12
                        color: mascot.ink
                        antialiasing: true
                    }
                    Rectangle {
                        x: side.modelData * 8 - 2
                        y: 9
                        width: 11
                        height: 6
                        radius: 3
                        color: mascot.happy || mascot.relieved ? "#F19BAF" : "#F5B8C4"
                        opacity: mascot.highContrast || mascot.opaqueFinish ? 1 : mascot.happy ? 0.95 : mascot.asleep ? 0.55 : 0.8
                    }
                }
            }
            Rectangle {
                id: mouth
                objectName: "mascotMouth"
                anchors.horizontalCenter: bodyShape.horizontalCenter
                y: bodyShape.y + bodyShape.height * 0.52 + 9
                width: mascot.expression.mouthWidth
                height: mascot.expression.mouthHeight
                topLeftRadius: mascot.asleep ? 2 : 1.5
                topRightRadius: topLeftRadius
                bottomLeftRadius: height
                bottomRightRadius: height
                color: mascot.ink
                antialiasing: true
                Rectangle {
                    objectName: "mascotSmileHighlight"
                    visible: mascot.happy && mascot.richFinish
                    width: 5
                    height: 2
                    anchors.horizontalCenter: parent.horizontalCenter
                    anchors.bottom: parent.bottom
                    anchors.bottomMargin: 1
                    radius: 1
                    color: "#F5B8C4"
                }
            }
        }
        Text {
            visible: mascot.asleep
            x: parent.width - 12
            // Drifts up with each breath; breathPhase rests at 0 whenever ambient motion is off.
            y: -2 - (mascot.lively ? mascot.breathPhase * Math.min(3, mascotMotion.travel * 0.2) : 0)
            text: "z"
            color: mascot.theme.secondary
            font.family: mascot.theme.fontFamily
            font.pixelSize: 14
            font.weight: Font.Bold
            opacity: mascot.decorative && mascotMotion.fade && !mascot.opaqueFinish ? 1 - mascot.breathPhase * 0.65 : 1
            Accessible.ignored: true
        }
    }
}
