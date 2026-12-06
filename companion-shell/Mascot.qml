import QtQuick

// The marshmallow from the wallpaper, small, with a face that follows what the shell is doing.
Item {
    id: mascot
    required property var theme
    property bool presentationActive: true
    readonly property bool presentationVisible: visible && presentationActive
        && Window.visibility !== Window.Hidden && Window.visibility !== Window.Minimized
    // "calm", "sleep" or "happy"
    property string mood: "calm"
    readonly property bool lively: mascotMotion.spatial
    readonly property bool decorative: mascotMotion.ambient && presentationVisible
    readonly property bool celebrating: hop.running
    property bool motionReady: false
    property real cheerPhase: 0
    property real breathPhase: 0
    readonly property real bodyScaleX: lively ? (1 - cheerPhase * mascotMotion.stretch * 0.6) / (1 + breathPhase * mascotMotion.ambientAmplitude) : 1
    readonly property real bodyScaleY: lively ? 1 + cheerPhase * mascotMotion.stretch + breathPhase * mascotMotion.ambientAmplitude : 1
    MotionStyle {
        id: mascotMotion
        theme: mascot.theme
        channel: "ambient"
        onSignatureChanged: if (mascot.motionReady) mascot.refreshMotion()
    }
    readonly property color ink: "#493239"
    readonly property bool asleep: mood === "sleep"
    property bool blinking: false
    implicitWidth: 76
    implicitHeight: 60

    function cheer() {
        if (!motionReady || !lively || !presentationVisible) return;
        breathe.stop();
        breathPhase = 0;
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
        refreshMotion();
        if (mood === "happy") cheer();
    }
    onPresentationVisibleChanged: if (motionReady) refreshMotion()
    onDecorativeChanged: if (motionReady) refreshMotion()

    // No decorative timers or repeating motion remain active when ambient motion is off.
    Timer {
        objectName: "mascotBlink"
        interval: 2600 + Math.random() * 2600
        running: !mascot.asleep && mascot.decorative
        repeat: true
        onTriggered: { mascot.blinking = true; reopen.restart(); interval = 2600 + Math.random() * 2600; }
    }
    Timer { id: reopen; interval: 130; onTriggered: mascot.blinking = false }
    SequentialAnimation {
        id: hop
        NumberAnimation {
            target: mascot; property: "cheerPhase"; to: -1
            duration: mascotMotion.duration("press")
            easing.type: mascotMotion.easing("press")
            easing.bezierCurve: mascotMotion.bezierCurve("press")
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

    Item {
        id: figure
        anchors.fill: parent
        transform: [
            Translate { y: mascot.lively ? -Math.max(0, mascot.cheerPhase) * Math.min(10, mascotMotion.travel * 0.6) : 0 },
            Scale {
                origin.x: figure.width / 2
                origin.y: figure.height
                xScale: mascot.bodyScaleX
                yScale: mascot.bodyScaleY
            }
        ]
        Rectangle {
            anchors.horizontalCenter: parent.horizontalCenter
            anchors.bottom: parent.bottom
            width: parent.width - 8
            height: 5
            radius: 2.5
            color: "#E7A0AD"
            opacity: 0.55
        }
        Rectangle {
            id: bodyShape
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
            border.width: 1.5
            border.color: "#EFC3CB"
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
                    width: mascot.asleep || mascot.blinking ? 9 : 6
                    height: mascot.asleep || mascot.blinking ? 2 : (mascot.mood === "happy" ? 8 : 7)
                    x: (8 - width) / 2
                    y: (8 - height) / 2
                    radius: Math.min(width, height) / 2
                    color: mascot.ink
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
                    x: side.modelData * 8 - 2
                    y: 9
                    width: 11
                    height: 6
                    radius: 3
                    color: "#F5B8C4"
                    opacity: 0.8
                }
            }
        }
        Rectangle {
            anchors.horizontalCenter: bodyShape.horizontalCenter
            y: bodyShape.y + bodyShape.height * 0.52 + 9
            width: mascot.mood === "happy" ? 11 : 7
            height: mascot.mood === "happy" ? 6 : 3
            topLeftRadius: 1.5
            topRightRadius: 1.5
            bottomLeftRadius: height
            bottomRightRadius: height
            color: mascot.ink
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
        opacity: mascot.decorative && mascotMotion.fade ? 1 - mascot.breathPhase * 0.65 : 1
    }
}
