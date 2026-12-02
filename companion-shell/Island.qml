pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "icons/Fluent.js" as Fluent

// One compact glance, with all ongoing activities available together when opened.
// Transient feedback never destroys the expanded controls or the selected player.
FocusScope {
    id: island
    required property var theme
    required property var timer
    property var media: null
    property string notice: ""
    property string lastNotice: ""
    property int level: -1
    property bool levelMuted: false
    property real availableWidth: 480
    property real availableHeight: 640
    // A maximized window reserves only a 32px status bar; floating islands use 48px.
    property int compactHeight: 48
    property bool expanded: false
    property bool pinned: false

    readonly property bool hasTimer: theme.islandShowTimer !== false && !!timer
        && (timer.running || timer.paused === true || timer.finished)
    readonly property bool hasMedia: theme.islandShowMedia !== false && !!media
        && (media.present === true || media.playing === true || media.paused === true)
    readonly property bool hasLevel: theme.islandShowVolume !== false && level >= 0
    readonly property bool hasNotice: theme.islandShowNotices !== false && notice !== ""
    readonly property bool active: theme.islandEnabled !== false && (hasTimer || hasMedia || hasLevel || hasNotice)
    readonly property bool canExpand: active
    readonly property int activityCount: (hasTimer ? 1 : 0) + (hasMedia ? 1 : 0)
    // Completion must stay visible even when the volume keys are pressed. Other
    // feedback gets a brief turn ahead of the ongoing timer and music.
    readonly property string primaryKind: hasTimer && timer.finished ? "finished"
        : hasLevel ? "volume" : hasNotice ? "notice" : hasTimer ? "timer" : hasMedia ? "media" : ""
    readonly property int otherActivities: Math.max(0, activityCount
        - (["timer", "finished", "media"].includes(primaryKind) ? 1 : 0))
    readonly property string compactLabel: primaryKind === "finished" ? (timer.lastWasFocus ? "집중 끝" : "타이머 끝")
        : primaryKind === "volume" ? (levelMuted ? "음소거" : Math.max(0, Math.min(100, level)) + "%")
        : primaryKind === "notice" ? notice
        : primaryKind === "timer" ? (timer.paused === true ? "일시 정지 · " : "") + clock(timer.remaining)
        : primaryKind === "media" ? (media.playing ? "" : "일시 정지 · ") + media.title : lastNotice
    readonly property string compactSymbol: primaryKind === "volume" ? "speaker"
        : primaryKind === "notice" ? "bell" : primaryKind === "media" ? (media.playing ? "play" : "pause") : "timer"
    readonly property real widthLimit: Math.max(0, Math.min(availableWidth,
        Number.isFinite(theme.islandWidth) ? Math.max(280, Math.min(480, theme.islandWidth)) : 360))
    readonly property int autoCollapseMs: (Number.isFinite(theme.islandAutoCollapseSeconds)
        ? Math.max(0, Math.min(30, theme.islandAutoCollapseSeconds)) : 6) * 1000
    readonly property int seekStep: Number.isFinite(theme.mediaSeekStep)
        ? Math.max(5, Math.min(60, theme.mediaSeekStep)) : 10
    readonly property bool moving: theme.motionEnabled && theme.travel > 0
    readonly property color ground: theme.isDark ? theme.card : theme.ink
    readonly property color text: theme.isDark ? theme.ink : theme.paper
    readonly property color faint: Qt.rgba(text.r, text.g, text.b, 0.74)
    readonly property real targetWidth: expanded ? widthLimit : Math.min(widthLimit,
        primaryKind === "volume" ? 240 : Math.max(104, compactMetrics.width + 68 + (otherActivities > 0 ? 32 : 0)))
    readonly property real expandedHeight: openHeader.implicitHeight + 14 + activities.implicitHeight + 28
    readonly property real targetHeight: Math.min(Math.max(0, availableHeight),
        expanded ? expandedHeight : Math.max(32, compactHeight))
    readonly property alias body: pill

    width: Math.max(pill.width, targetWidth)
    height: Math.max(pill.height, targetHeight)
    Accessible.role: Accessible.Pane
    Accessible.name: "다이나믹 아일랜드"
    Accessible.description: "Space: 재생 또는 일시 정지. 좌우 화살표: " + seekStep
        + "초 이동. Ctrl과 좌우 화살표: 이전 또는 다음 곡. Esc: 접기."
    Keys.onEscapePressed: event => { collapse(); event.accepted = true; }
    Keys.onPressed: event => {
        restartRest();
        if (!expanded && (event.key === Qt.Key_Return || event.key === Qt.Key_Enter || event.key === Qt.Key_Space)) {
            expand();
            event.accepted = true;
            return;
        }
        // Focused buttons and the seek slider keep their own key behavior.
        // Shortcuts apply only to the island itself, never another window.
        if (!expanded || !hasMedia || island.Window.activeFocusItem !== island) return;
        if (event.key === Qt.Key_Space && event.modifiers === Qt.NoModifier) {
            if (!event.isAutoRepeat && media.canToggle === true) media.toggle();
            event.accepted = true;
        } else if (event.key === Qt.Key_Left || event.key === Qt.Key_Right) {
            const forward = event.key === Qt.Key_Right;
            if (event.modifiers === Qt.ControlModifier) {
                if (forward && media.canNext === true) media.next();
                else if (!forward && media.canPrevious === true) media.previous();
                event.accepted = true;
            } else if (event.modifiers === Qt.NoModifier && media.canSeek === true) {
                media.seekBy(forward ? seekStep : -seekStep, media.trackKey);
                event.accepted = true;
            }
        }
    }

    function clock(seconds) {
        const total = Number.isFinite(seconds) ? Math.max(0, Math.ceil(seconds)) : 0;
        const h = Math.floor(total / 3600), m = Math.floor(total % 3600 / 60), s = total % 60;
        return (h > 0 ? h + ":" : "") + (m < 10 ? "0" : "") + m + ":" + (s < 10 ? "0" : "") + s;
    }
    function expand() { if (canExpand) expanded = true; }
    function collapse() { expanded = false; pinned = false; }
    function toggleExpanded() { if (expanded) collapse(); else expand(); }
    function restartRest() {
        if (expanded && !pinned && autoCollapseMs > 0 && !pointer.hovered
            && !mediaSeek.editing && !activityScroll.moving) rest.restart();
        else rest.stop();
    }
    function revealControl(control) {
        if (!expanded || !control) return;
        let ancestor = control.parent;
        while (ancestor && ancestor !== activities) ancestor = ancestor.parent;
        if (ancestor !== activities) return;
        const top = control.mapToItem(activities, 0, 0).y;
        if (top < activityScroll.contentY) activityScroll.contentY = top;
        else if (top + control.height > activityScroll.contentY + activityScroll.height)
            activityScroll.contentY = top + control.height - activityScroll.height;
    }
    onNoticeChanged: if (notice !== "") lastNotice = notice
    onActiveChanged: if (!active) collapse()
    onExpandedChanged: {
        if (!expanded) pinned = false;
        else {
            activityScroll.contentY = 0;
            // ScrollView is a focus scope. Clear the old child focus before
            // focusing the pane so opening it actually enables its shortcuts.
            compactButton.focus = false;
            activityView.focus = false;
            forceActiveFocus(Qt.PopupFocusReason);
        }
        restartRest();
    }
    onPinnedChanged: restartRest()
    onAutoCollapseMsChanged: restartRest()
    Timer { id: rest; interval: island.autoCollapseMs; onTriggered: island.collapse() }
    HoverHandler { id: pointer; onHoveredChanged: island.restartRest() }
    TextMetrics {
        id: compactMetrics
        text: island.compactLabel
        font.family: island.theme.fontFamily
        font.pixelSize: 14
        font.weight: Font.DemiBold
    }

    component Label: Text {
        property int textWeight: Font.Normal
        color: island.text
        textFormat: Text.PlainText
        font.family: island.theme.fontFamily
        font.weight: textWeight
        font.variableAxes: island.theme.fontAxes(textWeight)
        font.pixelSize: 14
        elide: Text.ElideRight
    }
    component RoundButton: Button {
        id: round
        property string symbol: ""
        property bool solid: false
        implicitWidth: 48
        implicitHeight: 48
        padding: 0
        focusPolicy: Qt.StrongFocus
        opacity: enabled ? 1 : 0.4
        onPressed: island.restartRest()
        onActiveFocusChanged: if (activeFocus) { island.restartRest(); island.revealControl(round); }
        background: Rectangle {
            radius: height / 2
            color: round.solid ? island.text : Qt.rgba(island.text.r, island.text.g, island.text.b,
                round.down || round.checked ? 0.28 : 0.12)
            border.width: round.visualFocus ? 2 : 0
            border.color: island.text
            scale: round.down && island.moving ? 0.94 : 1
            Behavior on scale {
                enabled: island.moving
                NumberAnimation { duration: island.theme.duration(round.down ? 90 : 200); easing.type: Easing.OutCubic }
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
                visible: round.symbol !== ""
            }
            Label {
                anchors.fill: parent
                visible: round.symbol === ""
                text: round.text
                textWeight: Font.DemiBold
                font.pixelSize: 12
                horizontalAlignment: Text.AlignHCenter
                verticalAlignment: Text.AlignVCenter
                color: round.solid ? island.ground : island.text
            }
        }
    }
    component ProgressTrack: Rectangle {
        id: track
        property real progress: 0
        implicitHeight: 4
        radius: 2
        color: Qt.rgba(island.text.r, island.text.g, island.text.b, 0.18)
        Rectangle {
            width: parent.width * Math.max(0, Math.min(1, track.progress))
            height: parent.height
            radius: 2
            color: island.text
        }
    }
    component Bars: Row {
        spacing: 3
        height: 16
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
                    running: island.hasMedia && island.media.playing && island.moving
                        && island.visible && !island.expanded && island.primaryKind === "media"
                    loops: Animation.Infinite
                    NumberAnimation { to: 4; duration: 260 + bar.index * 90; easing.type: Easing.InOutSine }
                    NumberAnimation { to: 14; duration: 300 + bar.index * 70; easing.type: Easing.InOutSine }
                }
            }
        }
    }

    MaterialSurface {
        id: pill
        theme: island.theme
        surfaceRole: "panel"
        decorative: island.expanded
        anchors.horizontalCenter: parent.horizontalCenter
        width: island.targetWidth
        height: island.targetHeight
        radius: Math.min(typeof island.theme.surfaceRoundness === "number" ? island.theme.surfaceRoundness : 24, height / 2)
        color: island.ground
        clip: true
        // Reduced motion retains a fade but does not animate size or position.
        Behavior on width {
            enabled: island.moving
            NumberAnimation { duration: island.theme.duration(320); easing.type: Easing.OutCubic }
        }
        Behavior on height {
            enabled: island.moving
            NumberAnimation { duration: island.theme.duration(320); easing.type: Easing.OutCubic }
        }
        scale: island.active ? 1 : (island.moving ? 0.9 : 1)
        opacity: island.active ? 1 : 0
        Behavior on scale {
            enabled: island.moving
            NumberAnimation { duration: island.theme.duration(220); easing.type: Easing.OutCubic }
        }
        Behavior on opacity {
            enabled: island.theme.motionEnabled && island.theme.fades
            NumberAnimation { duration: island.theme.duration(180) }
        }

        Button {
            id: compactButton
            objectName: "islandExpand"
            anchors.fill: parent
            visible: !island.expanded
            enabled: island.canExpand
            focusPolicy: Qt.StrongFocus
            Accessible.name: island.compactLabel + " · 자세히 보기"
            onClicked: island.expand()
            background: Rectangle {
                color: compactButton.down ? Qt.rgba(island.text.r, island.text.g, island.text.b, 0.10) : "transparent"
                radius: pill.radius
                border.width: compactButton.visualFocus ? 2 : 0
                border.color: island.text
            }
            contentItem: Item { }
        }
        RowLayout {
            id: closed
            anchors.centerIn: parent
            width: Math.max(0, parent.width - 28)
            spacing: 8
            opacity: island.expanded ? 0 : 1
            visible: opacity > 0
            enabled: false
            Behavior on opacity {
                enabled: island.theme.motionEnabled && island.theme.fades
                NumberAnimation { duration: island.theme.duration(120) }
            }
            ShellGlyph {
                visible: !(island.primaryKind === "media" && island.media.playing)
                theme: island.theme
                tone: island.text
                source: Fluent.urlFor(island.compactSymbol)
                Layout.preferredWidth: 18
                Layout.preferredHeight: 18
            }
            Bars { visible: island.primaryKind === "media" && island.media.playing }
            ProgressTrack {
                visible: island.primaryKind === "volume"
                Layout.fillWidth: true
                Layout.preferredHeight: 5
                progress: island.levelMuted ? 0 : island.level / 100
            }
            Label {
                Layout.fillWidth: island.primaryKind !== "volume"
                text: island.compactLabel
                textWeight: Font.DemiBold
            }
            Label {
                visible: island.otherActivities > 0
                text: "+" + island.otherActivities
                font.pixelSize: 12
                color: island.faint
            }
        }

        Item {
            id: open
            anchors.top: parent.top
            anchors.topMargin: 14
            anchors.horizontalCenter: parent.horizontalCenter
            width: Math.max(0, island.targetWidth - 28)
            height: Math.max(0, pill.height - 28)
            // Keep its layout while folded so the target height is known before opening.
            opacity: island.expanded ? 1 : 0
            enabled: island.expanded
            Accessible.ignored: !island.expanded
            Behavior on opacity {
                enabled: island.theme.motionEnabled && island.theme.fades
                NumberAnimation { duration: island.theme.duration(160) }
            }
            RowLayout {
                id: openHeader
                width: parent.width
                spacing: 6
                Label {
                    Layout.fillWidth: true
                    text: island.pinned ? "펼친 상태로 유지" : "지금 하는 일"
                    color: island.faint
                    font.pixelSize: 13
                }
                RoundButton {
                    objectName: "islandPin"
                    symbol: "pin"
                    checkable: true
                    checked: island.pinned
                    Accessible.name: island.pinned ? "펼침 고정 해제" : "펼친 상태로 고정"
                    onClicked: island.pinned = !island.pinned
                }
                RoundButton {
                    objectName: "islandCollapse"
                    symbol: "dismiss"
                    Accessible.name: "아일랜드 접기"
                    onClicked: island.collapse()
                }
            }
            ScrollView {
                id: activityView
                y: openHeader.height + 14
                width: parent.width
                height: Math.max(0, parent.height - y)
                padding: 0
                clip: true
                ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
                ScrollBar.vertical.policy: ScrollBar.AsNeeded
                Flickable {
                    id: activityScroll
                    objectName: "islandScroll"
                    contentWidth: width
                    contentHeight: activities.implicitHeight
                    flickableDirection: Flickable.VerticalFlick
                    boundsBehavior: Flickable.StopAtBounds
                    interactive: island.expanded && contentHeight > height
                    clip: true
                    onMovementStarted: island.restartRest()
                    onMovementEnded: island.restartRest()
                    function clampPosition() {
                        contentY = Math.max(0, Math.min(contentY, Math.max(0, contentHeight - height)));
                    }
                    onContentHeightChanged: clampPosition()
                    onHeightChanged: clampPosition()
                    ColumnLayout {
                        id: activities
                        // Reserve a little space for the scroll indicator.
                        width: Math.max(0, activityScroll.width - 8)
                        spacing: 14
                        ColumnLayout {
                            visible: island.hasNotice
                            Layout.fillWidth: true
                            spacing: 8
                            Label {
                                Layout.fillWidth: true
                                text: island.notice
                                wrapMode: Text.Wrap
                                maximumLineCount: 4
                                Accessible.role: Accessible.StaticText
                            }
                        }
                        RowLayout {
                            visible: island.hasLevel
                            Layout.fillWidth: true
                            spacing: 10
                            ShellGlyph {
                                theme: island.theme
                                tone: island.text
                                source: Fluent.urlFor("speaker")
                                Layout.preferredWidth: 20
                                Layout.preferredHeight: 20
                            }
                            ProgressTrack {
                                Layout.fillWidth: true
                                progress: island.levelMuted ? 0 : island.level / 100
                            }
                            Label { text: island.levelMuted ? "음소거" : Math.max(0, Math.min(100, island.level)) + "%" }
                        }
                        ColumnLayout {
                            visible: island.hasTimer
                            Layout.fillWidth: true
                            spacing: 10
                            RowLayout {
                                Layout.fillWidth: true
                                Label {
                                    Layout.fillWidth: true
                                    text: island.timer && (island.timer.focus || (island.timer.finished && island.timer.lastWasFocus)) ? "집중" : "타이머"
                                    color: island.faint
                                    font.pixelSize: 13
                                }
                                Label {
                                    text: island.timer && island.timer.paused ? "일시 정지" : island.timer && island.timer.finished ? "완료" : "진행 중"
                                    color: island.faint
                                    font.pixelSize: 13
                                }
                            }
                            Label {
                                Layout.fillWidth: true
                                text: island.timer && island.timer.finished ? "시간이 다 됐습니다" : island.clock(island.timer ? island.timer.remaining : 0)
                                textWeight: Font.Bold
                                font.pixelSize: island.timer && island.timer.finished ? 23 : 32
                            }
                            ProgressTrack {
                                Layout.fillWidth: true
                                visible: !!island.timer && Number.isFinite(island.timer.progress)
                                progress: island.timer && Number.isFinite(island.timer.progress) ? island.timer.progress : 0
                            }
                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 8
                                Button {
                                    id: more
                                    objectName: "islandAddMinute"
                                    visible: !!island.timer && !island.timer.finished
                                    implicitHeight: 48
                                    implicitWidth: 76
                                    focusPolicy: Qt.StrongFocus
                                    Accessible.name: "타이머 1분 더하기"
                                    onPressed: island.restartRest()
                                    onActiveFocusChanged: if (activeFocus) { island.restartRest(); island.revealControl(more); }
                                    onClicked: island.timer.add(1)
                                    background: Rectangle {
                                        radius: height / 2
                                        color: Qt.rgba(island.text.r, island.text.g, island.text.b, more.down ? 0.28 : 0.12)
                                        border.width: more.visualFocus ? 2 : 0
                                        border.color: island.text
                                    }
                                    contentItem: Label {
                                        text: "+1분"
                                        horizontalAlignment: Text.AlignHCenter
                                        verticalAlignment: Text.AlignVCenter
                                        textWeight: Font.DemiBold
                                    }
                                }
                                Item { Layout.fillWidth: true }
                                RoundButton {
                                    objectName: "islandTimerPause"
                                    visible: !!island.timer && !island.timer.finished && typeof island.timer.togglePause === "function"
                                    symbol: island.timer && island.timer.paused ? "play" : "pause"
                                    Accessible.name: island.timer && island.timer.paused ? "타이머 계속" : "타이머 일시 정지"
                                    onClicked: island.timer.togglePause()
                                }
                                RoundButton {
                                    objectName: "islandTimerCancel"
                                    symbol: "dismiss"
                                    solid: true
                                    Accessible.name: island.timer && island.timer.finished ? "타이머 완료 지우기" : "타이머 취소"
                                    onClicked: island.timer.cancel()
                                }
                            }
                        }
                        Rectangle {
                            visible: island.hasTimer && island.hasMedia
                            Layout.fillWidth: true
                            implicitHeight: 1
                            color: Qt.rgba(island.text.r, island.text.g, island.text.b, 0.16)
                        }
                        ColumnLayout {
                            visible: island.hasMedia
                            Layout.fillWidth: true
                            spacing: 10
                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 12
                                MediaArtwork {
                                    objectName: "islandArtwork"
                                    theme: island.theme
                                    artworkUrl: island.media ? (island.media.artworkUrl || "") : ""
                                    title: island.media ? island.media.title : ""
                                    active: island.expanded && island.hasMedia && island.visible
                                    foreground: island.text
                                    visible: mode !== "off"
                                    Layout.preferredWidth: activities.width < 280 ? 56 : 64
                                    Layout.preferredHeight: Layout.preferredWidth
                                    Layout.alignment: Qt.AlignTop
                                }
                                ColumnLayout {
                                    Layout.fillWidth: true
                                    Layout.minimumWidth: 0
                                    spacing: 4
                                    Label {
                                        id: trackTitle
                                        objectName: "islandMediaTitle"
                                        Layout.fillWidth: true
                                        text: island.media ? island.media.title : ""
                                        textWeight: Font.Bold
                                        font.pixelSize: 15
                                        wrapMode: Text.Wrap
                                        maximumLineCount: 2
                                        Accessible.role: Accessible.StaticText
                                        ToolTip.visible: titlePointer.hovered && truncated
                                        ToolTip.text: text
                                        ToolTip.delay: 600
                                        HoverHandler { id: titlePointer }
                                    }
                                    Label {
                                        Layout.fillWidth: true
                                        text: island.media ? (island.media.artist || "아티스트 정보 없음") : ""
                                        color: island.faint
                                        font.pixelSize: 13
                                    }
                                    Label {
                                        objectName: "islandMediaAlbum"
                                        Layout.fillWidth: true
                                        visible: text !== ""
                                        text: island.media ? (island.media.album || "") : ""
                                        color: island.faint
                                        font.pixelSize: 13
                                    }
                                }
                            }
                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 8
                                Label {
                                    Layout.fillWidth: true
                                    text: island.media ? (island.media.playing ? "재생 중 · " : "일시 정지 · ")
                                        + (island.media.identity || "미디어") : ""
                                    color: island.faint
                                    font.pixelSize: 12
                                }
                                RoundButton {
                                    objectName: "islandPlayerNext"
                                    visible: !!island.media && island.media.playerCount > 1
                                    symbol: "swap"
                                    Accessible.name: "다른 플레이어 선택"
                                    onClicked: island.media.cyclePlayer()
                                }
                                RoundButton {
                                    objectName: "islandPlayerOpen"
                                    visible: !!island.media && island.media.canRaise === true
                                    symbol: "apps"
                                    Accessible.name: (island.media ? island.media.identity : "재생기") + " 열기"
                                    onClicked: island.media.raisePlayer()
                                }
                            }
                            MediaSeekBar {
                                id: mediaSeek
                                objectName: "islandMediaSeek"
                                visible: !!island.media && island.media.duration > 0 && island.media.positionSupported === true
                                Layout.fillWidth: true
                                theme: island.theme
                                media: island.media
                                foreground: island.text
                                secondary: island.faint
                                onInteracted: island.restartRest()
                                onControlFocused: control => island.revealControl(control)
                            }
                            GridLayout {
                                readonly property bool narrow: activities.width < 272
                                Layout.alignment: Qt.AlignHCenter
                                columns: narrow ? 3 : 5
                                columnSpacing: 8
                                rowSpacing: 8
                                RoundButton {
                                    objectName: "islandMediaPrevious"
                                    Layout.row: 0
                                    Layout.column: parent.narrow ? 0 : 1
                                    symbol: "skip-back"
                                    enabled: !!island.media && island.media.canPrevious === true
                                    Accessible.name: "이전 곡"
                                    onClicked: island.media.previous()
                                }
                                RoundButton {
                                    objectName: "islandMediaToggle"
                                    Layout.row: 0
                                    Layout.column: parent.narrow ? 1 : 2
                                    symbol: island.media && island.media.playing ? "pause" : "play"
                                    solid: true
                                    enabled: !!island.media && island.media.canToggle === true
                                    Accessible.name: island.media && island.media.playing ? "미디어 일시 정지" : "미디어 재생"
                                    onClicked: island.media.toggle()
                                }
                                RoundButton {
                                    objectName: "islandMediaNext"
                                    Layout.row: 0
                                    Layout.column: parent.narrow ? 2 : 3
                                    symbol: "skip-next"
                                    enabled: !!island.media && island.media.canNext === true
                                    Accessible.name: "다음 곡"
                                    onClicked: island.media.next()
                                }
                                RoundButton {
                                    objectName: "islandMediaSeekBack"
                                    Layout.row: parent.narrow ? 1 : 0
                                    Layout.column: 0
                                    text: "−" + island.seekStep + "초"
                                    enabled: !!island.media && island.media.canSeek === true
                                    Accessible.name: island.seekStep + "초 뒤로 이동"
                                    onClicked: island.media.seekBy(-island.seekStep, island.media.trackKey)
                                }
                                RoundButton {
                                    objectName: "islandMediaSeekForward"
                                    Layout.row: parent.narrow ? 1 : 0
                                    Layout.column: parent.narrow ? 2 : 4
                                    text: "+" + island.seekStep + "초"
                                    enabled: !!island.media && island.media.canSeek === true
                                    Accessible.name: island.seekStep + "초 앞으로 이동"
                                    onClicked: island.media.seekBy(island.seekStep, island.media.trackKey)
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}
