import QtQuick

// The marshmallow from the wallpaper, small, with a face that follows what the shell is doing.
Item {
    id: mascot
    required property var theme
    // "calm", "sleep" or "happy"
    property string mood: "calm"
    property bool lively: theme.motionEnabled && theme.travel > 0
    readonly property color ink: "#493239"
    readonly property bool asleep: mood === "sleep"
    property bool blinking: false
    implicitWidth: 76
    implicitHeight: 60

    function cheer() { if (lively) hop.restart(); }
    onMoodChanged: if (mood === "happy") cheer()

    // Blinks now and then while awake.
    Timer {
        interval: 2600 + Math.random() * 2600
        running: !mascot.asleep && mascot.visible && mascot.theme.motionEnabled
        repeat: true
        onTriggered: { mascot.blinking = true; reopen.restart(); interval = 2600 + Math.random() * 2600; }
    }
    Timer { id: reopen; interval: 130; onTriggered: mascot.blinking = false }

    Item {
        id: figure
        anchors.fill: parent
        transformOrigin: Item.Bottom
        SequentialAnimation {
            id: hop
            NumberAnimation { target: figure; property: "scale"; to: 1.12; duration: mascot.theme.duration(140); easing.type: Easing.OutCubic }
            NumberAnimation { target: figure; property: "scale"; to: 1; duration: mascot.theme.duration(360); easing.type: Easing.OutBack; easing.overshoot: 2.4 }
        }
        // Breathes slowly while asleep.
        SequentialAnimation on scale {
            running: mascot.asleep && mascot.lively && mascot.visible && !hop.running
            loops: Animation.Infinite
            NumberAnimation { to: 1.03; duration: 1900; easing.type: Easing.InOutSine }
            NumberAnimation { to: 1; duration: 1900; easing.type: Easing.InOutSine }
        }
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
        y: -2
        text: "z"
        color: mascot.theme.secondary
        font.family: mascot.theme.fontFamily
        font.pixelSize: 14
        font.weight: Font.Bold
        SequentialAnimation on opacity {
            running: mascot.asleep && mascot.theme.motionEnabled && mascot.visible
            loops: Animation.Infinite
            NumberAnimation { to: 0.25; duration: 1900 }
            NumberAnimation { to: 1; duration: 1900 }
        }
    }
}
