pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "icons/Fluent.js" as Fluent

// A small dark pill at the top centre for things that are happening right now:
// a running timer, music, a short notice. A tap opens it into controls.
Item {
    id: island
    required property var theme
    required property var timer
    property var media: null
    property string notice: ""
    // The last notice stays readable while the pill fades out.
    property string lastNotice: ""
    onNoticeChanged: if (notice !== "") lastNotice = notice
    // A level between 0 and 100 to show briefly, or -1.
    property int level: -1
    property bool levelMuted: false
    readonly property bool hasLevel: level >= 0
    property bool expanded: false

    readonly property bool hasTimer: !!timer && (timer.running || timer.finished)
    readonly property bool hasMedia: !!media && media.playing === true
    readonly property bool active: hasTimer || hasMedia || hasLevel || notice !== ""
    readonly property bool moving: theme.motionEnabled && theme.travel > 0
    readonly property color ground: theme.isDark ? theme.card : theme.ink
    readonly property color text: theme.isDark ? theme.ink : theme.paper
    readonly property color faint: Qt.rgba(text.r, text.g, text.b, 0.72)
    onHasLevelChanged: if (hasLevel) expanded = false
    readonly property real targetWidth: expanded ? Math.min(340, Math.max(280, open.implicitWidth + 32))
                                                 : Math.max(88, closed.implicitWidth + 28)
    readonly property real targetHeight: expanded ? open.implicitHeight + 28 : 32
    readonly property alias body: pill

    function clock(seconds) {
        const total = Math.max(0, Math.round(seconds));
        const m = Math.floor(total / 60), s = total % 60;
        return (m < 10 ? "0" : "") + m + ":" + (s < 10 ? "0" : "") + s;
    }
    onActiveChanged: if (!active) expanded = false
    onHasTimerChanged: if (!hasTimer && !hasMedia) expanded = false
    onExpandedChanged: if (expanded) rest.restart(); else rest.stop()
    // An open island closes again when it is left alone.
    Timer { id: rest; interval: 6000; onTriggered: island.expanded = false }

    width: Math.max(pill.width, targetWidth)
    height: Math.max(pill.height, targetHeight)

    component RoundButton: Button {
        id: round
        property string symbol: ""
        property bool solid: false
        implicitWidth: 44
        implicitHeight: 44
        padding: 0
        focusPolicy: Qt.NoFocus
        onPressed: rest.restart()
        background: Rectangle {
            radius: height / 2
            color: round.solid ? island.text : Qt.rgba(island.text.r, island.text.g, island.text.b, round.down ? 0.28 : 0.14)
            scale: round.down && island.moving ? 0.92 : 1
            Behavior on scale {
                enabled: island.theme.motionEnabled
                NumberAnimation { duration: island.theme.duration(round.down ? 90 : 240); easing.type: round.down ? Easing.OutCubic : Easing.OutBack }
            }
        }
        contentItem: Item {
            ShellGlyph {
                anchors.centerIn: parent
                width: 20
                height: 20
                theme: island.theme
                tone: round.solid ? island.ground : island.text
                source: Fluent.urlFor(round.symbol)
            }
        }
    }
    component Bars: Row {
        id: bars
        spacing: 3
        height: 14
        Repeater {
            model: [0.55, 1, 0.7]
            Rectangle {
                id: bar
                required property real modelData
                required property int index
                width: 3
                radius: 1.5
                color: island.text
                anchors.bottom: parent.bottom
                height: 14 * modelData
                SequentialAnimation on height {
                    running: island.hasMedia && island.moving && island.visible
                    loops: Animation.Infinite
                    NumberAnimation { to: 4; duration: 260 + bar.index * 90; easing.type: Easing.InOutSine }
                    NumberAnimation { to: 14; duration: 300 + bar.index * 70; easing.type: Easing.InOutSine }
                }
            }
        }
    }

    Rectangle {
        id: pill
        anchors.horizontalCenter: parent.horizontalCenter
        width: island.targetWidth
        height: island.targetHeight
        radius: Math.min(24, height / 2)
        color: island.ground
        clip: true
        // The pill stretches and settles with a little spring, the way the dock and buttons do.
        Behavior on width {
            enabled: island.theme.motionEnabled
            NumberAnimation { duration: island.theme.duration(340); easing.type: island.moving ? Easing.OutBack : Easing.OutCubic; easing.overshoot: 1.1 }
        }
        Behavior on height {
            enabled: island.theme.motionEnabled
            NumberAnimation { duration: island.theme.duration(340); easing.type: island.moving ? Easing.OutBack : Easing.OutCubic; easing.overshoot: 1.1 }
        }
        scale: island.active ? 1 : (island.moving ? 0.6 : 1)
        opacity: island.active ? 1 : 0
        Behavior on scale {
            enabled: island.theme.motionEnabled
            NumberAnimation { duration: island.theme.duration(300); easing.type: Easing.OutBack }
        }
        Behavior on opacity {
            enabled: island.theme.motionEnabled && island.theme.fades
            NumberAnimation { duration: island.theme.duration(180) }
        }

        MouseArea {
            anchors.fill: parent
            onClicked: {
                if (island.hasTimer || island.hasMedia) island.expanded = !island.expanded;
            }
        }

        RowLayout {
            id: closed
            anchors.centerIn: parent
            spacing: 8
            opacity: island.expanded ? 0 : 1
            visible: opacity > 0
            Behavior on opacity {
                enabled: island.theme.motionEnabled && island.theme.fades
                NumberAnimation { duration: island.theme.duration(140) }
            }
            ShellGlyph {
                visible: island.hasLevel
                theme: island.theme
                tone: island.text
                source: Fluent.urlFor("audio-volume-high")
                Layout.preferredWidth: 16
                Layout.preferredHeight: 16
            }
            Rectangle {
                visible: island.hasLevel
                Layout.preferredWidth: 120
                Layout.preferredHeight: 6
                radius: 3
                color: Qt.rgba(island.text.r, island.text.g, island.text.b, 0.24)
                Rectangle {
                    width: parent.width * Math.max(0, Math.min(100, island.levelMuted ? 0 : island.level)) / 100
                    height: parent.height
                    radius: 3
                    color: island.text
                    Behavior on width {
                        enabled: island.theme.motionEnabled
                        NumberAnimation { duration: island.theme.duration(140); easing.type: Easing.OutCubic }
                    }
                }
            }
            Text {
                visible: island.hasLevel
                Layout.preferredWidth: 44
                horizontalAlignment: Text.AlignRight
                text: island.levelMuted ? "음소거" : island.level + "%"
                color: island.text
                font.family: island.theme.fontFamily
                font.variableAxes: island.theme.fontAxes(Font.Bold)
                font.weight: Font.Bold
                font.pixelSize: 13
            }
            ShellGlyph {
                visible: island.hasTimer && !island.hasLevel
                theme: island.theme
                tone: island.text
                source: Fluent.urlFor("timer")
                Layout.preferredWidth: 16
                Layout.preferredHeight: 16
            }
            Text {
                visible: island.hasTimer && !island.hasLevel
                text: island.timer && island.timer.finished ? "타이머 끝" : island.clock(island.timer ? island.timer.remaining : 0)
                color: island.text
                font.family: island.theme.fontFamily
                font.variableAxes: island.theme.fontAxes(Font.Bold)
                font.weight: Font.Bold
                font.pixelSize: 14
            }
            Bars { visible: island.hasMedia && !island.hasLevel }
            Text {
                visible: island.hasMedia && !island.hasTimer && !island.hasLevel
                Layout.maximumWidth: 200
                text: island.media ? island.media.title : ""
                textFormat: Text.PlainText
                elide: Text.ElideRight
                color: island.text
                font.family: island.theme.fontFamily
                font.variableAxes: island.theme.fontAxes(Font.Normal)
                font.pixelSize: 14
            }
            Text {
                visible: !island.hasTimer && !island.hasMedia && !island.hasLevel
                text: island.notice !== "" ? island.notice : island.lastNotice
                textFormat: Text.PlainText
                color: island.text
                font.family: island.theme.fontFamily
                font.variableAxes: island.theme.fontAxes(Font.Normal)
                font.pixelSize: 14
            }
        }

        ColumnLayout {
            id: open
            anchors.top: parent.top
            anchors.topMargin: 14
            anchors.horizontalCenter: parent.horizontalCenter
            width: Math.max(248, island.targetWidth - 32)
            spacing: 14
            // Kept laid out while hidden, so the pill knows its open size before it starts to grow.
            opacity: island.expanded ? 1 : 0
            enabled: island.expanded
            Behavior on opacity {
                enabled: island.theme.motionEnabled && island.theme.fades
                NumberAnimation { duration: island.theme.duration(200) }
            }
            RowLayout {
                visible: island.hasTimer
                Layout.fillWidth: true
                spacing: 8
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 2
                    Text {
                        text: island.timer && island.timer.focus ? "집중" : "타이머"
                        color: island.faint
                        font.family: island.theme.fontFamily
                        font.variableAxes: island.theme.fontAxes(Font.Normal)
                        font.pixelSize: 13
                    }
                    Text {
                        text: island.timer && island.timer.finished ? "끝났습니다" : island.clock(island.timer ? island.timer.remaining : 0)
                        color: island.text
                        font.family: island.theme.fontFamily
                        font.variableAxes: island.theme.fontAxes(Font.Bold)
                        font.weight: Font.Bold
                        font.pixelSize: 28
                    }
                }
                Button {
                    id: more
                    visible: !!island.timer && island.timer.running
                    implicitHeight: 44
                    leftPadding: 14
                    rightPadding: 14
                    focusPolicy: Qt.NoFocus
                    Accessible.name: "타이머 1분 더하기"
                    onPressed: rest.restart()
                    onClicked: island.timer.add(1)
                    background: Rectangle {
                        radius: height / 2
                        color: Qt.rgba(island.text.r, island.text.g, island.text.b, more.down ? 0.28 : 0.14)
                    }
                    contentItem: Text {
                        text: "+1분"
                        color: island.text
                        verticalAlignment: Text.AlignVCenter
                        font.family: island.theme.fontFamily
                        font.variableAxes: island.theme.fontAxes(Font.Bold)
                        font.weight: Font.Bold
                        font.pixelSize: 14
                    }
                }
                RoundButton {
                    symbol: "window-close"
                    solid: true
                    Accessible.name: "타이머 끄기"
                    onClicked: island.timer.cancel()
                }
            }
            RowLayout {
                visible: island.hasMedia
                Layout.fillWidth: true
                spacing: 6
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 2
                    Text {
                        Layout.fillWidth: true
                        text: island.media ? island.media.title : ""
                        textFormat: Text.PlainText
                        elide: Text.ElideRight
                        color: island.text
                        font.family: island.theme.fontFamily
                        font.variableAxes: island.theme.fontAxes(Font.Bold)
                        font.weight: Font.Bold
                        font.pixelSize: 15
                    }
                    Text {
                        Layout.fillWidth: true
                        visible: text !== ""
                        text: island.media ? island.media.artist : ""
                        textFormat: Text.PlainText
                        elide: Text.ElideRight
                        color: island.faint
                        font.family: island.theme.fontFamily
                        font.variableAxes: island.theme.fontAxes(Font.Normal)
                        font.pixelSize: 13
                    }
                }
                RoundButton { symbol: "skip-back"; Accessible.name: "이전 곡"; onClicked: island.media.previous() }
                RoundButton { symbol: "pause"; solid: true; Accessible.name: "일시 정지"; onClicked: island.media.toggle() }
                RoundButton { symbol: "skip-next"; Accessible.name: "다음 곡"; onClicked: island.media.next() }
            }
        }
    }
}
