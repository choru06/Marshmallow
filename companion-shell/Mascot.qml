import QtQuick
import QtQuick.Controls as Controls
import "MascotExpression.js" as Expression

// The marshmallow from the wallpaper, small, with a face that follows what the shell is doing.
Item {
    id: mascot
    required property var theme
    property bool presentationActive: true
    // Only explicit, full-size owner surfaces may turn the character into a
    // control. Empty-state and status-only mascots remain passive artwork.
    property bool interactive: false
    readonly property bool touchAvailable: interactive && presentationVisible && enabled && width >= 48 && height >= 48
    readonly property bool touchDown: touchAvailable && touchOwned && !!touchTarget.item && touchTarget.item.down
    property bool touchOwned: false
    property bool tapEligible: false
    property bool autoReturn: false
    property real contactPhase: 0
    readonly property bool touching: touchOwned || contactIn.running || contactOut.running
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
        mascotMotion.stretch, mascotMotion.ambientAmplitude, mascotMotion.travel, lively && presentationVisible, contactPhase)
    readonly property real bodyScaleX: bodyPose.x
    readonly property real bodyScaleY: bodyPose.y
    readonly property var contour: Expression.foamContour(bodyScaleY)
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
    readonly property var expression: Expression.expression(mood, blinking || touchDown)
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
    // The contact core and soft penumbra never follow the airborne figure.
    readonly property var contactPose: Expression.contactLight(lift, bodyScaleX, gloss, texture)
    readonly property real landingPhase: Expression.landingPhase(mascotMotion.overshoot)
    readonly property int fallTime: Math.max(0, landingPhase < 0 ? Math.round(mascotMotion.duration("release") * 0.58)
        : mascotMotion.duration("release"))
    readonly property int landingTime: Math.max(0, mascotMotion.duration("release") - fallTime)
    property bool blinking: false
    implicitWidth: 76
    implicitHeight: 60

    function cheer() {
        if (!motionReady || !lively || !presentationVisible || touching) return;
        breathe.stop();
        // Keep the painted breath until the compression group takes over.
        hop.restart();
    }
    function stopContact() {
        contactIn.stop();
        contactOut.stop();
        touchOwned = false;
        tapEligible = false;
        autoReturn = false;
        contactPhase = 0;
    }
    function beginContact() {
        tapEligible = false;
        if (!motionReady || !touchAvailable) return;
        touchOwned = true;
        reopen.stop();
        blinking = false;
        if (!lively) return;
        hop.stop();
        breathe.stop();
        contactOut.stop();
        contactIn.stop();
        autoReturn = false;
        // No explicit from: retarget the currently painted foam, including a
        // partially completed hop, breath, or earlier contact release.
        contactIn.start();
    }
    function settleContact() {
        contactIn.stop();
        autoReturn = false;
        contactOut.restart();
    }
    function finishContact(cancelled) {
        if (!touchOwned) return;
        touchOwned = false;
        tapEligible = !cancelled && touchAvailable && lively;
        if (touchAvailable && lively) settleContact();
        else refreshMotion();
    }
    function activateContact() {
        // Keyboard/accessibility click() and very quick taps may release
        // before the first animation frame. Give those activations the same
        // finite squeeze, without synthesizing a semantic mood or OS action.
        const eligible = tapEligible;
        tapEligible = false;
        if (!eligible || !touchAvailable || !lively || contactPhase >= 0.3) return;
        contactOut.stop();
        contactIn.stop();
        autoReturn = true;
        contactIn.start();
    }
    function refreshMotion() {
        stopContact();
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
    onMoodChanged: if (motionReady && !touching) {
        if (mood === "happy" && lively && presentationVisible) {
            reopen.stop();
            blinking = false;
            cheer();
        } else refreshMotion();
    }
    onPresentationVisibleChanged: if (motionReady) refreshMotion()
    onDecorativeChanged: if (motionReady) refreshMotion()
    onTouchAvailableChanged: if (motionReady && !touchAvailable && touching) refreshMotion()

    // No decorative timers or repeating motion remain active when ambient motion is off.
    Timer {
        objectName: "mascotBlink"
        interval: 2600 + Math.random() * 2600
        running: !mascot.asleep && !mascot.relieved && mascot.decorative && !mascot.touching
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
        // Descent transfers energy into a brief grounded compression.
        // Split the original release budget rather than prolonging feedback.
        NumberAnimation {
            target: mascot; property: "cheerPhase"; to: mascot.landingPhase
            duration: mascot.fallTime
            easing.type: Easing.InQuad
        }
        NumberAnimation {
            target: mascot; property: "cheerPhase"; to: 0
            duration: mascot.landingTime
            easing.type: mascotMotion.easing("release")
            easing.bezierCurve: mascotMotion.bezierCurve("release")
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

    ParallelAnimation {
        id: contactIn
        objectName: "mascotContactIn"
        NumberAnimation {
            target: mascot; property: "contactPhase"; to: 1
            duration: mascotMotion.duration("press")
            easing.type: mascotMotion.easing("press")
            easing.bezierCurve: mascotMotion.bezierCurve("press")
        }
        NumberAnimation {
            target: mascot; property: "cheerPhase"; to: 0
            duration: mascotMotion.duration("press")
            easing.type: Easing.OutCubic
        }
        NumberAnimation {
            target: mascot; property: "breathPhase"; to: 0
            duration: mascotMotion.duration("press")
            easing.type: Easing.OutCubic
        }
        onFinished: if (mascot.autoReturn && !mascot.touchOwned) mascot.settleContact()
    }
    ParallelAnimation {
        id: contactOut
        objectName: "mascotContactOut"
        NumberAnimation {
            target: mascot; property: "contactPhase"; to: 0
            duration: mascotMotion.duration("release")
            easing.type: mascotMotion.easing("release")
            easing.bezierCurve: mascotMotion.bezierCurve("release")
        }
        NumberAnimation {
            target: mascot; property: "cheerPhase"; to: 0
            duration: mascotMotion.duration("release")
            easing.type: Easing.OutCubic
        }
        NumberAnimation {
            target: mascot; property: "breathPhase"; to: 0
            duration: mascotMotion.duration("release")
            easing.type: Easing.OutCubic
        }
        onFinished: if (mascot.decorative && mascot.asleep && !mascot.touchOwned) breathe.restart()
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

        Rectangle {
            objectName: "mascotContactPenumbra"
            anchors.horizontalCenter: parent.horizontalCenter
            anchors.bottom: parent.bottom
            width: mascot.contactPose.haloWidth
            height: mascot.contactPose.haloHeight
            radius: height / 2
            color: "#E7A0AD"
            opacity: mascot.contactPose.haloOpacity
            visible: mascot.richFinish && opacity > 0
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
                // A flattened crown and wider grounded footprint supplement
                // the global, area-preserving body transform.
                topLeftRadius: height * mascot.contour.topRadiusFactor
                topRightRadius: topLeftRadius
                bottomLeftRadius: mascot.contour.baseRadius
                bottomRightRadius: bottomLeftRadius
                color: "#FFF6EE"
                border.width: mascot.highContrast ? 2 : 1.5
                border.color: mascot.highContrast ? mascot.ink : "#EFC3CB"
                gradient: mascot.richFinish && (mascot.gloss > 0 || mascot.texture > 0) ? toastedMilk : null
                Gradient {
                    id: toastedMilk
                    GradientStop { position: 0; color: Qt.tint(bodyShape.color, Qt.rgba(1, 1, 1, 0.8 * mascot.gloss)) }
                    GradientStop { position: 0.48; color: bodyShape.color }
                    // Increase the painted lower-band density only while
                    // the actual foam is compressed, not during extension.
                    GradientStop {
                        objectName: "mascotDensityStop"
                        position: 0.76 - 0.10 * Expression.compressionDensity(mascot.bodyScaleY) * (mascot.texture > 0 ? 1 : 0)
                        color: Qt.tint(bodyShape.color, Qt.rgba(0.99, 0.84, 0.80, 0.4 * mascot.texture))
                    }
                    GradientStop {
                        objectName: "mascotDensityBase"
                        position: 1
                        color: Qt.tint(bodyShape.color, Qt.rgba(0.87, 0.59, 0.60,
                            (0.50 + 0.10 * Expression.compressionDensity(mascot.bodyScaleY)) * mascot.texture))
                    }
                }
                antialiasing: true
                // Broad, low-contrast sheen rather than a glass-like point
                // reflection. It flattens under a load with the foam surface.
                Rectangle {
                    objectName: "mascotCrownSheen"
                    x: 17 - (width - 27) / 2; y: 11 + mascot.contour.faceDrop
                    width: mascot.contour.sheenWidth; height: mascot.contour.sheenHeight
                    radius: height / 2
                    rotation: mascot.contour.sheenRotation
                    color: "#FFFFFF"
                    opacity: mascot.contactPose.crownOpacity
                    visible: mascot.richFinish && opacity > 0
                    antialiasing: true
                }
            }
            Repeater {
                model: [-1, 1]
                Item {
                    id: side
                    required property int modelData
                    x: bodyShape.x + bodyShape.width / 2 + modelData * (13 + mascot.contour.faceSpread) - 4
                    y: bodyShape.y + bodyShape.height * 0.52 + mascot.contour.faceDrop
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
                            visible: mascot.richFinish && !mascot.asleep && !mascot.relieved && !mascot.blinking && !mascot.touchDown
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
                        objectName: side.modelData < 0 ? "mascotLeftCheek" : "mascotRightCheek"
                        x: side.modelData * (8 + mascot.contour.cheekSpread) - 2 - (width - 11) / 2
                        y: 9
                        width: mascot.contour.cheekWidth
                        height: mascot.contour.cheekHeight
                        radius: height / 2
                        color: mascot.happy || mascot.relieved ? "#F19BAF" : "#F5B8C4"
                        opacity: mascot.highContrast || mascot.opaqueFinish ? 1 : mascot.happy ? 0.95 : mascot.asleep ? 0.55 : 0.8
                    }
                }
            }
            Rectangle {
                id: mouth
                objectName: "mascotMouth"
                anchors.horizontalCenter: bodyShape.horizontalCenter
                y: bodyShape.y + bodyShape.height * 0.52 + 9 + mascot.contour.faceDrop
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

    // Keep the actual hit plane stable while the artwork deforms. Allocate
    // no input handler, focus target or accessibility button for passive art.
    Loader {
        id: touchTarget
        anchors.fill: parent
        active: mascot.interactive
        visible: mascot.touchAvailable
        enabled: mascot.touchAvailable
        sourceComponent: Controls.AbstractButton {
            id: target
            objectName: "mascotTouchTarget"
            focusPolicy: Qt.StrongFocus
            hoverEnabled: true
            Accessible.role: Accessible.Button
            Accessible.ignored: !mascot.touchAvailable
            Accessible.name: "마시멜로 눌러보기"
            Accessible.description: "누르면 말랑하게 반응합니다. 시스템 상태는 바뀌지 않습니다."
            contentItem: Item {}
            background: Rectangle {
                color: "transparent"
                radius: Math.min(mascot.theme.radius, 16)
                border.width: target.visualFocus || (mascot.touchDown && !mascot.lively) ? 2 : 0
                border.color: mascot.highContrast ? mascot.theme.ink : mascot.theme.berry
            }
            HoverHandler {
                enabled: target.enabled
                cursorShape: Qt.PointingHandCursor
            }
            onPressed: mascot.beginContact()
            onReleased: mascot.finishContact(false)
            onCanceled: mascot.finishContact(true)
            onClicked: mascot.activateContact()
            Keys.onPressed: event => {
                if ((event.key === Qt.Key_Return || event.key === Qt.Key_Enter)
                        && (event.modifiers & ~Qt.KeypadModifier) === Qt.NoModifier) {
                    event.accepted = true;
                    if (!event.isAutoRepeat && target.enabled) target.click();
                }
            }
            Keys.onReleased: event => {
                if ((event.key === Qt.Key_Return || event.key === Qt.Key_Enter)
                        && (event.modifiers & ~Qt.KeypadModifier) === Qt.NoModifier)
                    event.accepted = true;
            }
        }
    }
}
