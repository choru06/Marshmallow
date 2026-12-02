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
    // A native shell window can be hidden while all of its Items stay visible.
    // The owner also supplies its requested visibility, before a backing window exists.
    property bool presentationActive: true
    readonly property bool presentationVisible: visible && presentationActive
        && Window.visibility !== Window.Hidden && Window.visibility !== Window.Minimized
    readonly property bool keyboardFocused: expanded && presentationVisible && Window.active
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
    readonly property bool moving: islandMotion.spatial
    property bool motionReady: false
    property bool morphPending: false
    property real displayWidth: targetWidth
    property real displayHeight: targetHeight
    property real morphStartWidth: targetWidth
    property real morphStartHeight: targetHeight
    property real displayX: 0
    property real displayY: 0
    property real displayScale: 1
    property real displayOpacity: active ? 1 : 0
    property real contentMix: expanded ? 1 : 0
    property real displayLevel: Math.max(0, Math.min(100, levelMuted ? 0 : level))
    readonly property bool morphing: morph.running
    MotionStyle {
        id: islandMotion
        theme: island.theme
        channel: "ambient"
        onSignatureChanged: if (island.motionReady) island.finishMotion()
    }
    MotionStyle { id: controlMotion; theme: island.theme; channel: "controls" }
    readonly property color ground: theme.isDark ? theme.card : theme.ink
    readonly property color text: theme.isDark ? theme.ink : theme.paper
    readonly property color faint: Qt.rgba(text.r, text.g, text.b, 0.72)
    onHasLevelChanged: if (hasLevel) expanded = false
    readonly property real targetWidth: expanded ? Math.min(340, Math.max(280, open.implicitWidth + 32))
                                                 : Math.max(88, closed.implicitWidth + 28)
    readonly property real targetHeight: expanded ? open.implicitHeight + 28 : 48
    readonly property alias body: pill

    function clock(seconds) {
        const total = Math.max(0, Math.round(seconds));
        const m = Math.floor(total / 60), s = total % 60;
        return (m < 10 ? "0" : "") + m + ":" + (s < 10 ? "0" : "") + s;
    }
    function finishMotion() {
        morph.stop();
        presentationMove.stop();
        presentationFade.stop();
        contentsFade.stop();
        levelChange.stop();
        displayWidth = targetWidth;
        displayHeight = targetHeight;
        morphStartWidth = targetWidth;
        morphStartHeight = targetHeight;
        displayX = 0;
        displayY = 0;
        displayScale = 1;
        displayOpacity = active ? 1 : 0;
        contentMix = expanded ? 1 : 0;
        displayLevel = Math.max(0, Math.min(100, levelMuted ? 0 : level));
    }
    function scheduleMorph() {
        if (!motionReady || morphPending) return;
        morphPending = true;
        Qt.callLater(() => {
            morphPending = false;
            morph.stop();
            if (displayWidth === targetWidth && displayHeight === targetHeight) return;
            morphStartWidth = displayWidth;
            morphStartHeight = displayHeight;
            if (moving && active && presentationVisible) morph.restart();
            else { displayWidth = targetWidth; displayHeight = targetHeight; }
        });
    }
    function present() {
        if (!motionReady) return;
        if (!presentationVisible) { finishMotion(); return; }
        presentationMove.stop();
        presentationFade.stop();
        if (active && displayOpacity === 0) {
            displayX = islandMotion.entryX;
            displayY = islandMotion.entryY;
            displayScale = islandMotion.entryScale;
            displayOpacity = islandMotion.entryOpacity;
        }
        if (moving) presentationMove.restart();
        else { displayX = 0; displayY = 0; displayScale = 1; }
        if (islandMotion.fade) presentationFade.restart();
        else displayOpacity = active ? 1 : 0;
    }
    function updateLevel() {
        if (!motionReady) return;
        levelChange.stop();
        if (moving && presentationVisible) levelChange.restart();
        else displayLevel = Math.max(0, Math.min(100, levelMuted ? 0 : level));
    }
    function toggleExpanded() {
        if (presentationVisible && (hasTimer || hasMedia)) expanded = !expanded;
    }
    function requestControlsFocus() {
        // Only an explicit expansion can request focus. A queued request must
        // not reactivate the window after a close, fullscreen change or hide.
        Qt.callLater(() => {
            if (!expanded || !presentationVisible) return;
            pill.forceActiveFocus(Qt.OtherFocusReason);
            if (Window.window) Window.window.requestActivate();
        });
    }
    function syncPresentation() {
        if (!motionReady) return;
        if (!presentationVisible) {
            expanded = false;
            pill.focus = false;
            finishMotion();
        } else if (active) {
            finishMotion();
            displayOpacity = 0;
            present();
        } else finishMotion();
    }
    Component.onCompleted: { motionReady = true; syncPresentation(); }
    onPresentationVisibleChanged: syncPresentation()
    Connections {
        target: island.Window.window
        function onActiveChanged() {
            if (island.motionReady && island.expanded && !island.Window.active)
                island.expanded = false;
        }
    }
    onTargetWidthChanged: scheduleMorph()
    onTargetHeightChanged: scheduleMorph()
    onLevelChanged: updateLevel()
    onLevelMutedChanged: updateLevel()
    onActiveChanged: { if (!active) expanded = false; present(); }
    onHasTimerChanged: if (!hasTimer && !hasMedia) expanded = false
    onExpandedChanged: {
        if (motionReady && expanded && !presentationVisible) { expanded = false; return; }
        if (expanded) rest.restart(); else rest.stop();
        if (!motionReady) return;
        contentsFade.stop();
        if (islandMotion.fade && presentationVisible) contentsFade.restart();
        else contentMix = expanded ? 1 : 0;
        if (expanded) requestControlsFocus();
        else pill.focus = false;
    }
    // An open island closes again when it is left alone.
    Timer { id: rest; interval: 6000; onTriggered: island.expanded = false }

    width: Math.max(pill.width, targetWidth)
    height: Math.max(pill.height, targetHeight)

    ParallelAnimation {
        id: morph
        NumberAnimation {
            target: island; property: "displayWidth"; to: island.targetWidth
            duration: islandMotion.duration("settle")
            easing.type: islandMotion.easing("settle")
            easing.bezierCurve: islandMotion.bezierCurve("settle")
        }
        NumberAnimation {
            target: island; property: "displayHeight"; to: island.targetHeight
            duration: islandMotion.duration("settle")
            easing.type: islandMotion.easing("settle")
            easing.bezierCurve: islandMotion.bezierCurve("settle")
        }
    }
    ParallelAnimation {
        id: presentationMove
        NumberAnimation {
            target: island; property: "displayX"; to: island.active ? 0 : islandMotion.exitX
            duration: islandMotion.duration(island.active ? "enter" : "exit")
            easing.type: islandMotion.easing(island.active ? "enter" : "exit")
            easing.bezierCurve: islandMotion.bezierCurve(island.active ? "enter" : "exit")
            easing.overshoot: islandMotion.overshoot
        }
        NumberAnimation {
            target: island; property: "displayY"; to: island.active ? 0 : islandMotion.exitY
            duration: islandMotion.duration(island.active ? "enter" : "exit")
            easing.type: islandMotion.easing(island.active ? "enter" : "exit")
            easing.bezierCurve: islandMotion.bezierCurve(island.active ? "enter" : "exit")
            easing.overshoot: islandMotion.overshoot
        }
        NumberAnimation {
            target: island; property: "displayScale"; to: island.active ? 1 : islandMotion.exitScale
            duration: islandMotion.duration(island.active ? "enter" : "exit")
            easing.type: islandMotion.easing(island.active ? "enter" : "exit")
            easing.bezierCurve: islandMotion.bezierCurve(island.active ? "enter" : "exit")
            easing.overshoot: islandMotion.overshoot
        }
    }
    SequentialAnimation {
        id: presentationFade
        NumberAnimation {
            target: island; property: "displayOpacity"; to: island.active ? 1 : islandMotion.exitOpacity
            duration: islandMotion.duration("fade")
        }
        ScriptAction { script: { if (!island.active) island.displayOpacity = 0; } }
    }
    NumberAnimation {
        id: contentsFade
        target: island; property: "contentMix"; to: island.expanded ? 1 : 0
        duration: islandMotion.duration("fade")
    }
    NumberAnimation {
        id: levelChange
        target: island; property: "displayLevel"; to: Math.max(0, Math.min(100, island.levelMuted ? 0 : island.level))
        duration: islandMotion.duration("press")
        easing.type: islandMotion.easing("press")
        easing.bezierCurve: islandMotion.bezierCurve("press")
    }

    // The island uses its own dark surfaces while sharing the control motion recipe.
    component ActionSurface: Rectangle {
        id: actionSurface
        required property var control
        property bool solid: false
        property real pressure: 0
        readonly property real contentOffsetX: 0
        readonly property real contentOffset: controlMotion.spatial ? pressure * controlMotion.pressDepth : 0
        function settlePressure() {
            pressureChange.stop();
            pressure = island.presentationVisible && controlMotion.spatial && control.down ? 1 : 0;
        }
        function updatePressure() {
            pressureChange.stop();
            if (island.presentationVisible && controlMotion.spatial) pressureChange.restart();
            else pressure = 0;
        }
        Component.onCompleted: settlePressure()
        Connections { target: actionSurface.control; function onDownChanged() { actionSurface.updatePressure(); } }
        Connections {
            target: controlMotion
            function onSignatureChanged() { actionSurface.settlePressure(); }
            function onSpatialChanged() { actionSurface.settlePressure(); }
        }
        Connections { target: island; function onPresentationVisibleChanged() { actionSurface.settlePressure(); } }
        radius: height / 2
        color: solid ? island.text : Qt.rgba(island.text.r, island.text.g, island.text.b, control.down ? 0.28 : control.hovered ? 0.20 : 0.14)
        border.width: control.visualFocus ? 2 : 0
        border.color: solid ? island.ground : island.text
        transform: [
            Translate { y: actionSurface.contentOffset },
            Scale {
                origin.x: actionSurface.width / 2
                origin.y: actionSurface.height / 2
                xScale: controlMotion.spatial ? 1 + actionSurface.pressure * controlMotion.stretch * 0.3 : 1
                yScale: controlMotion.spatial ? 1 - actionSurface.pressure * controlMotion.stretch : 1
            }
        ]
        NumberAnimation {
            id: pressureChange
            target: actionSurface; property: "pressure"; to: actionSurface.control.down ? 1 : 0
            duration: controlMotion.duration(actionSurface.control.down ? "press" : "release")
            easing.type: controlMotion.easing(actionSurface.control.down ? "press" : "release")
            easing.bezierCurve: controlMotion.bezierCurve(actionSurface.control.down ? "press" : "release")
        }
    }

    component RoundButton: Button {
        id: round
        property string symbol: ""
        property bool solid: false
        implicitWidth: 48
        implicitHeight: 48
        padding: 0
        focusPolicy: Qt.StrongFocus
        onPressed: rest.restart()
        background: ActionSurface {
            id: roundSurface
            control: round
            solid: round.solid
        }
        contentItem: Item {
            transform: Translate { x: roundSurface.contentOffsetX; y: roundSurface.contentOffset }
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
                objectName: "islandMediaBar-" + index
                property real pulse: 0
                readonly property bool animate: island.hasMedia && islandMotion.ambient && bars.visible && island.presentationVisible
                function refresh() {
                    equalizer.stop();
                    pulse = 0;
                    if (animate) equalizer.restart();
                }
                onAnimateChanged: refresh()
                Component.onCompleted: refresh()
                Connections { target: islandMotion; function onSignatureChanged() { bar.refresh(); } }
                height: Math.max(3, 14 * modelData - pulse * Math.min(10, islandMotion.ambientAmplitude * 150))
                SequentialAnimation {
                    id: equalizer
                    loops: Animation.Infinite
                    NumberAnimation { target: bar; property: "pulse"; to: 1; duration: Math.round(islandMotion.duration("ambient") * (0.14 + bar.index * 0.045)); easing.type: Easing.InOutSine }
                    NumberAnimation { target: bar; property: "pulse"; to: 0; duration: Math.round(islandMotion.duration("ambient") * (0.16 + bar.index * 0.035)); easing.type: Easing.InOutSine }
                }
            }
        }
    }

    Rectangle {
        id: pill
        anchors.horizontalCenter: parent.horizontalCenter
        // Large surfaces keep a small overshoot even with the springiest recipe.
        width: Math.max(Math.min(island.morphStartWidth, island.targetWidth) * 0.975,
                        Math.min(Math.max(island.morphStartWidth, island.targetWidth) * 1.025, island.displayWidth))
        height: Math.max(Math.min(island.morphStartHeight, island.targetHeight) * 0.975,
                         Math.min(Math.max(island.morphStartHeight, island.targetHeight) * 1.025, island.displayHeight))
        radius: Math.min(24, height / 2)
        color: island.ground
        clip: true
        scale: Math.min(1.035, island.displayScale)
        opacity: island.displayOpacity
        transform: Translate { x: island.displayX; y: island.displayY }
        enabled: island.active && island.presentationVisible
        activeFocusOnTab: island.expanded && island.presentationVisible
        Accessible.role: Accessible.Button
        Accessible.name: island.hasTimer ? "타이머 " + island.clock(island.timer.remaining) : island.hasMedia ? "재생 중인 음악" : island.notice
        Accessible.description: "누르면 진행 중인 작업의 제어 버튼을 엽니다."
        Accessible.onPressAction: island.toggleExpanded()
        Keys.onReturnPressed: island.toggleExpanded()
        Keys.onEnterPressed: island.toggleExpanded()
        Keys.onSpacePressed: island.toggleExpanded()
        Keys.onEscapePressed: island.expanded = false
        PointHandler {
            target: null
            acceptedButtons: Qt.LeftButton
            onActiveChanged: if (active) island.finishMotion()
        }
        Rectangle {
            anchors.fill: parent
            anchors.margins: 2
            radius: parent.radius - 2
            color: "transparent"
            border.width: 2
            border.color: island.text
            visible: pill.activeFocus
        }
        MouseArea {
            anchors.fill: parent
            onClicked: island.toggleExpanded()
        }

        RowLayout {
            id: closed
            anchors.centerIn: parent
            spacing: 8
            opacity: island.expanded ? 0 : 1 - island.contentMix
            visible: opacity > 0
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
                    width: parent.width * island.displayLevel / 100
                    height: parent.height
                    radius: 3
                    color: island.text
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
            opacity: island.expanded ? island.contentMix : 0
            enabled: island.expanded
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
                    objectName: "islandAddMinute"
                    implicitHeight: 48
                    implicitWidth: 64
                    leftPadding: 14
                    rightPadding: 14
                    focusPolicy: Qt.StrongFocus
                    Accessible.name: "타이머 1분 더하기"
                    onPressed: rest.restart()
                    onClicked: island.timer.add(1)
                    background: ActionSurface { id: moreSurface; control: more }
                    contentItem: Text {
                        transform: Translate { y: moreSurface.contentOffset }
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
                    objectName: "islandCancelTimer"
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
