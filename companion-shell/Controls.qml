pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Quickshell
import "icons/Fluent.js" as Fluent
import "Format.js" as Format

Item {
    id: controls
    required property var stateModel
    readonly property var theme: stateModel.theme
    MotionStyle { id: motion; theme: controls.theme; channel: "controls" }
    readonly property var device: stateModel.device
    // PipeWire's default output, read live so hardware keys and a new output show
    // at once. The polled snapshot is the fallback where PipeWire is unavailable.
    readonly property var liveVolume: stateModel.liveVolume || null
    readonly property var sound: liveVolume ? {value: liveVolume.percent, muted: liveVolume.muted === true}
                                            : device ? device.sound : null
    readonly property var wifi: device ? device.wifi : null
    readonly property var bluetooth: device ? device.bluetooth : null
    readonly property var dnd: device ? device.dnd : null
    readonly property bool hasBrightness: !!device && typeof device.brightness === "number" && Number.isFinite(device.brightness)
    readonly property var modules: stateModel.modules || []
    readonly property var sessionActions: stateModel.sessionActions || []
    // System Settings modules offered by name, when installed.
    readonly property var systemPages: [["kcm_kscreen", "화면", "display"], ["kcm_networkmanagement", "인터넷", "wifi"],
                                        ["kcm_pulseaudio", "소리", "audio-volume-high"], ["kcm_bluetooth", "블루투스", "bluetooth"]]
    implicitHeight: contents.implicitHeight
    // Cards follow the roundness setting like every Group on this sheet.
    readonly property real cardRadius: typeof theme.surfaceRoundness === "number" ? theme.surfaceRoundness : theme.radius

    // The same "04:57" / "1:02:03" the island and the desktop timer show.
    function clock(seconds) { return Format.countdown(seconds); }
    // A radio that is on carries the accent colour. One that is off stays quiet.
    component ToggleTile: Button {
        id: tile
        property bool on: false
        property string symbol: ""
        property string status: ""
        Layout.fillWidth: true
        Layout.preferredWidth: 1
        implicitHeight: 72
        leftPadding: 14
        rightPadding: 14
        focusPolicy: Qt.StrongFocus
        Accessible.name: text
        Accessible.description: status
        Accessible.role: Accessible.CheckBox
        Accessible.checkable: true
        Accessible.checked: on
        Accessible.onToggleAction: if (tile.enabled) tile.click()
        readonly property bool lit: on && !down && !visualFocus
        background: Rectangle {
            id: tileFace
            property bool snappingMotion: false
            radius: Math.min(controls.cardRadius, height / 2)
            border.width: tile.visualFocus ? 2 : 0
            border.color: controls.theme.berry
            readonly property color targetColor: tile.down || tile.visualFocus ? controls.theme.pressed : tile.on ? controls.theme.berry
                 : tile.hovered ? controls.theme.hover : controls.theme.card
            color: targetColor
            Behavior on color {
                id: tileColorBehavior
                enabled: motion.enabled && !tileFace.snappingMotion
                ColorAnimation { id: tileColorMotion; duration: motion.duration(Qt.colorEqual(tileColorBehavior.targetValue, controls.theme.pressed) ? "press" : "fade") }
            }
            // A tile dips a little under the finger.
            readonly property real targetScale: tile.down ? motion.pressedScale : 1
            scale: targetScale
            Behavior on scale {
                id: tileScaleBehavior
                enabled: motion.spatial && !tileFace.snappingMotion
                NumberAnimation {
                    id: tileScaleMotion
                    duration: motion.duration(tileScaleBehavior.targetValue < 1 ? "press" : "release")
                    easing.type: motion.easing(tileScaleBehavior.targetValue < 1 ? "press" : "release")
                    easing.bezierCurve: motion.bezierCurve(tileScaleBehavior.targetValue < 1 ? "press" : "release")
                    easing.overshoot: motion.overshoot
                }
            }
            Connections {
                target: motion
                function onSignatureChanged() {
                    tileFace.snappingMotion = true;
                    tileFace.scale = Qt.binding(() => tileFace.targetScale);
                    tileFace.color = Qt.binding(() => tileFace.targetColor);
                    tileFace.snappingMotion = false;
                }
            }
        }
        contentItem: RowLayout {
            spacing: 12
            Rectangle {
                Layout.preferredWidth: 40
                Layout.preferredHeight: 40
                radius: 20
                color: tile.lit ? Qt.rgba(controls.theme.paper.r, controls.theme.paper.g, controls.theme.paper.b, 0.18)
                                : controls.theme.tint
                ShellGlyph {
                    anchors.centerIn: parent
                    width: 22
                    height: 22
                    theme: controls.theme
                    tone: tile.lit ? controls.theme.paper : controls.theme.berry
                    source: Fluent.urlFor(tile.symbol)
                }
            }
            ColumnLayout {
                Layout.fillWidth: true
                spacing: 3
                Text {
                    Layout.fillWidth: true
                    text: tile.text
                    textFormat: Text.PlainText
                    elide: Text.ElideRight
                    font.family: controls.theme.fontFamily
                    font.variableAxes: controls.theme.fontAxes(Font.Bold)
                    font.weight: Font.Bold
                    font.pixelSize: controls.theme.typeScale.control
                    color: tile.lit ? controls.theme.paper : controls.theme.ink
                }
                Text {
                    Layout.fillWidth: true
                    text: tile.status
                    textFormat: Text.PlainText
                    elide: Text.ElideRight
                    font.family: controls.theme.fontFamily
                    font.variableAxes: controls.theme.fontAxes(Font.Normal)
                    font.pixelSize: controls.theme.typeScale.caption
                    color: tile.lit ? controls.theme.paper : controls.theme.secondary
                }
            }
        }
    }

    Flickable {
        id: scroller
        anchors.fill: parent
        contentWidth: width
        contentHeight: contents.implicitHeight
        flickableDirection: Flickable.VerticalFlick
        boundsBehavior: Flickable.StopAtBounds
        clip: contentHeight > height
        ScrollIndicator.vertical: ScrollIndicator {}
        Connections {
            target: controls.Window.window
            function onActiveFocusItemChanged() {
                const focused = controls.Window.window.activeFocusItem;
                if (!focused) return;
                let ancestor = focused.parent;
                while (ancestor && ancestor !== contents) ancestor = ancestor.parent;
                if (!ancestor) return;
                const pos = focused.mapToItem(contents, 0, 0);
                if (pos.y < scroller.contentY) scroller.contentY = Math.max(0, pos.y - 4);
                else if (pos.y + focused.height > scroller.contentY + scroller.height)
                    scroller.contentY = Math.min(Math.max(0, scroller.contentHeight - scroller.height), pos.y + focused.height - scroller.height + 4);
            }
        }
        ColumnLayout {
            id: contents
            width: scroller.width
            spacing: 16

            Group {
                objectName: "beginnerWelcome"
                visible: controls.theme.tipsSeen !== true
                theme: controls.theme
                ListRow {
                    objectName: "beginnerOpenTips"
                    theme: controls.theme
                    text: "처음 사용하시나요?"
                    note: "쓰는 법"
                    symbol: "help"
                    divider: false
                    function activateFromKey(event) {
                        event.accepted = true;
                        if (!event.isAutoRepeat && enabled) click();
                    }
                    Keys.onReturnPressed: event => activateFromKey(event)
                    Keys.onEnterPressed: event => activateFromKey(event)
                    onClicked: controls.stateModel.openPage("tips")
                }
            }

            // Month view, opened from the date under the clock. It is only built while open.
            Loader {
                Layout.fillWidth: true
                active: controls.stateModel.calendarOpen === true
                visible: active
                sourceComponent: Rectangle {
                    implicitHeight: calendar.implicitHeight + 28
                    radius: Math.min(controls.cardRadius, height / 2)
                    color: controls.theme.card
                    CalendarWidget {
                        id: calendar
                        objectName: "controlCalendar"
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.top: parent.top
                        anchors.margins: 14
                        theme: controls.theme
                        today: controls.stateModel.clock.date
                    }
                }
            }

            GridLayout {
                Layout.fillWidth: true
                visible: controls.wifi !== null || controls.bluetooth !== null || controls.dnd !== null || controls.sound !== null || !!controls.stateModel.notify
                columns: width >= 300 ? 2 : 1
                columnSpacing: 8
                rowSpacing: 8
                ToggleTile {
                    objectName: "wifiToggle"
                    visible: controls.wifi !== null
                    text: "Wi-Fi"
                    symbol: "wifi"
                    on: !!controls.wifi && controls.wifi.enabled === true
                    status: !on ? "꺼짐" : controls.wifi.name ? controls.wifi.name : "연결 안 됨"
                    onClicked: controls.stateModel.runAction("wifi", on ? "off" : "on")
                }
                ToggleTile {
                    objectName: "bluetoothToggle"
                    visible: controls.bluetooth !== null
                    text: "블루투스"
                    symbol: "bluetooth"
                    on: !!controls.bluetooth && controls.bluetooth.enabled === true
                    status: on ? "켜짐" : "꺼짐"
                    onClicked: controls.stateModel.runAction("bluetooth", on ? "off" : "on")
                }
                ToggleTile {
                    objectName: "dndToggle"
                    // With the shell's own notifications this is a shell setting. Otherwise it is Plasma's.
                    visible: !!controls.stateModel.notify || controls.dnd !== null
                    text: "방해 금지"
                    symbol: "moon"
                    on: controls.stateModel.quiet === true
                    status: on ? "알림 숨김" : "꺼짐"
                    onClicked: controls.stateModel.notify ? controls.theme.setOption("doNotDisturb", !on)
                                                          : controls.stateModel.runAction("dnd", on ? "off" : "on")
                }
                ToggleTile {
                    objectName: "muteToggle"
                    visible: controls.sound !== null
                    text: "음소거"
                    symbol: "audio-volume-high"
                    on: !!controls.sound && controls.sound.muted === true
                    status: on ? "소리 꺼짐" : "꺼짐"
                    onClicked: controls.stateModel.runAction("sound", "mute")
                }
            }

            ColumnLayout {
                Layout.fillWidth: true
                visible: controls.sound !== null || controls.hasBrightness
                spacing: 10
                RowLayout {
                    Layout.fillWidth: true
                    visible: controls.sound !== null
                    spacing: 8
                    LevelBar {
                        objectName: "volumeBar"
                        theme: controls.theme
                        Layout.fillWidth: true
                        label: controls.sound && controls.sound.muted ? "음량 · 음소거" : "음량"
                        symbol: "audio-volume-high"
                        level: controls.sound ? Math.min(100, controls.sound.value) : 0
                        onSettled: level => controls.stateModel.runAction("volume", String(level))
                    }
                }
                LevelBar {
                    objectName: "brightnessBar"
                    theme: controls.theme
                    Layout.fillWidth: true
                    visible: controls.hasBrightness
                    label: "밝기"
                    symbol: "video-display-brightness"
                    level: controls.hasBrightness ? controls.device.brightness : 0
                    onSettled: level => controls.stateModel.runAction("brightness", String(level))
                }
            }

            Loader {
                id: media
                objectName: "controlMediaLoader"
                Layout.fillWidth: true
                visible: status === Loader.Ready && item.present === true
                Component.onCompleted: setSource(Qt.resolvedUrl("MediaCard.qml"), {theme: controls.theme})
                Binding {
                    target: media.item
                    property: "media"
                    value: controls.stateModel.shellMedia || null
                    when: media.item !== null
                }
            }

            // The same timer is available in the widget board and the island.
            // Actions wrap on narrow sheets instead of squeezing the time label.
            Rectangle {
                id: timerCard
                readonly property var timer: controls.stateModel.shellTimer
                readonly property bool counting: !!timer && (timer.running || timer.paused)
                readonly property bool finished: !!timer && timer.finished
                Layout.fillWidth: true
                implicitHeight: timerLayout.implicitHeight + 24
                radius: Math.min(controls.cardRadius, height / 2)
                color: controls.theme.card
                ColumnLayout {
                    id: timerLayout
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.top: parent.top
                    anchors.margins: 12
                    spacing: 10
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 10
                        ShellGlyph {
                            theme: controls.theme
                            tone: controls.theme.berry
                            source: Fluent.urlFor("timer")
                            Layout.preferredWidth: 22
                            Layout.preferredHeight: 22
                        }
                        Text {
                            Layout.fillWidth: true
                            objectName: "timerHeading"
                            text: timerCard.finished ? "타이머가 끝났습니다" : timerCard.counting
                                ? (timerCard.timer.focus ? "집중 · " : "") + controls.clock(timerCard.timer.remaining)
                                : "타이머와 집중"
                            textFormat: Text.PlainText
                            elide: Text.ElideRight
                            font.family: controls.theme.fontFamily
                            font.variableAxes: controls.theme.fontAxes(Font.Bold)
                            font.weight: Font.Bold
                            font.pixelSize: timerCard.counting ? 22 : controls.theme.typeScale.body
                            color: controls.theme.ink
                            Accessible.role: Accessible.Heading
                        }
                        Text {
                            visible: timerCard.counting && timerCard.timer.paused
                            text: "일시 정지"
                            font.family: controls.theme.fontFamily
                            font.pixelSize: controls.theme.typeScale.caption
                            color: controls.theme.secondary
                        }
                    }
                    Rectangle {
                        visible: timerCard.counting || timerCard.finished
                        Layout.fillWidth: true
                        Layout.preferredHeight: 5
                        radius: 2.5
                        color: controls.theme.tint
                        Rectangle {
                            width: parent.width * (timerCard.timer ? timerCard.timer.progress : 0)
                            height: parent.height
                            radius: parent.radius
                            color: controls.theme.berry
                        }
                    }
                    Flow {
                        Layout.fillWidth: true
                        spacing: 6
                        enabled: !!timerCard.timer
                        Repeater {
                            model: [5, 10]
                            TouchButton {
                                required property int modelData
                                visible: !timerCard.counting && !timerCard.finished
                                theme: controls.theme
                                baseHeight: 48
                                curve: 24
                                plain: true
                                accent: true
                                text: modelData + "분"
                                label: modelData + "분 타이머 시작"
                                onClicked: timerCard.timer.start(modelData)
                            }
                        }
                        TouchButton {
                            objectName: "focusStart"
                            visible: !timerCard.counting && !timerCard.finished
                            theme: controls.theme
                            baseHeight: 48
                            curve: 24
                            strong: true
                            text: "집중 " + controls.theme.focusMinutes + "분"
                            label: text + (controls.theme.shellNotifications ? ", 끝날 때까지 알림 팝업을 숨깁니다" : " 시작")
                            onClicked: timerCard.timer.startFocus()
                        }
                        TouchButton {
                            objectName: "breakStart"
                            visible: !timerCard.counting
                            theme: controls.theme
                            baseHeight: 48
                            curve: 24
                            plain: true
                            text: "휴식 " + controls.theme.breakMinutes + "분"
                            label: text + " 시작"
                            onClicked: timerCard.timer.startBreak()
                        }
                        TouchButton {
                            objectName: "timerPause"
                            visible: timerCard.counting
                            theme: controls.theme
                            baseHeight: 48
                            curve: 24
                            strong: true
                            symbol: timerCard.timer && timerCard.timer.paused ? "play" : "pause"
                            text: timerCard.timer && timerCard.timer.paused ? "재개" : "일시 정지"
                            label: "타이머 " + text
                            onClicked: timerCard.timer.togglePause()
                        }
                        TouchButton {
                            visible: timerCard.counting
                            theme: controls.theme
                            baseHeight: 48
                            curve: 24
                            plain: true
                            accent: true
                            text: "+1분"
                            label: "타이머 1분 더하기"
                            onClicked: timerCard.timer.add(1)
                        }
                        TouchButton {
                            objectName: "timerCancel"
                            visible: timerCard.counting || timerCard.finished
                            theme: controls.theme
                            baseHeight: 48
                            curve: 24
                            symbol: "window-close"
                            text: timerCard.finished ? "확인" : "취소"
                            label: timerCard.finished ? "타이머 완료 확인" : "타이머 취소"
                            onClicked: timerCard.timer.cancel()
                        }
                    }
                }
            }

            Group {
                theme: controls.theme
                ListRow {
                    objectName: "notificationCenter"
                    theme: controls.theme
                    text: "알림"
                    symbol: "notifications"
                    note: controls.stateModel.notify ? (controls.stateModel.notify.count > 0 ? controls.stateModel.notify.count + "개" : "없음") : ""
                    enabled: !!controls.stateModel.notify
                             || (typeof controls.stateModel.openNotifications === "function" && !controls.stateModel.notificationBusy)
                    onClicked: controls.stateModel.notify ? controls.stateModel.openPage("notifications")
                                                          : controls.stateModel.openNotifications()
                }
                ListRow {
                    objectName: "openMemo"
                    theme: controls.theme
                    text: "메모"
                    note: controls.theme.memo.trim().split("\n")[0].slice(0, 18)
                    symbol: "edit"
                    onClicked: controls.stateModel.openPage("memo")
                }
                ListRow {
                    objectName: "openTasks"
                    theme: controls.theme
                    text: "할 일"
                    readonly property int open: (controls.theme.tasks || []).filter(task => !task.done).length
                    note: open > 0 ? open + "개 남음" : ""
                    symbol: "list"
                    onClicked: controls.stateModel.openPage("tasks")
                }
                ListRow {
                    objectName: "captureScreen"
                    theme: controls.theme
                    visible: controls.stateModel.captureReady === true
                    text: "화면 캡처"
                    symbol: "camera"
                    onClicked: controls.stateModel.openPage("capture")
                }
                ListRow {
                    objectName: "openTools"
                    theme: controls.theme
                    text: "빠른 도구"
                    symbol: "grid"
                    onClicked: controls.stateModel.openPage("tools")
                }
                ListRow {
                    objectName: "openRemote"
                    theme: controls.theme
                    text: "원격 데스크톱"
                    note: controls.stateModel.remoteTool && controls.stateModel.remoteTool.connected ? "연결 중"
                        : controls.stateModel.remoteTool && controls.stateModel.remoteTool.active ? "연결 중…" : "Windows RDP"
                    symbol: "display"
                    onClicked: controls.stateModel.openPage("remote")
                }
                ListRow {
                    objectName: "appearanceTab"
                    theme: controls.theme
                    text: "모양과 움직임"
                    note: controls.theme.palette.name
                    symbol: "preferences-desktop-color"
                    onClicked: controls.stateModel.openPage("appearance")
                }
                ListRow {
                    objectName: "openAppLab"
                    theme: controls.theme
                    text: "앱 꾸미기 실험실"
                    symbol: "preferences-desktop-color"
                    onClicked: controls.stateModel.openPage("app-lab")
                }
                ListRow {
                    objectName: "openWeather"
                    theme: controls.theme
                    text: "날씨와 배경"
                    note: controls.theme.weatherLocationName || ""
                    symbol: "video-display-brightness"
                    onClicked: controls.stateModel.openPage("weather")
                }
                ListRow {
                    objectName: "openTips"
                    theme: controls.theme
                    text: "쓰는 법"
                    symbol: "help"
                    onClicked: controls.stateModel.openPage("tips")
                }
                ListRow {
                    objectName: "openDock"
                    theme: controls.theme
                    text: "앱 바 열기"
                    symbol: "view-grid"
                    divider: false
                    enabled: typeof controls.stateModel.showDockFromControls === "function" && !controls.stateModel.notificationBusy
                    function activateFromKey(event) {
                        event.accepted = true;
                        if (!event.isAutoRepeat) controls.stateModel.showDockFromControls(true);
                    }
                    Keys.onSpacePressed: event => activateFromKey(event)
                    Keys.onReturnPressed: event => activateFromKey(event)
                    Keys.onEnterPressed: event => activateFromKey(event)
                    Accessible.onPressAction: controls.stateModel.showDockFromControls(true)
                    onClicked: controls.stateModel.showDockFromControls(false)
                }
            }

            Group {
                theme: controls.theme
                visible: controls.systemPages.some(page => controls.modules.includes(page[0]))
                // Keep the actual system settings route, with names people can read.
                Item {
                    id: shortcuts
                    Layout.fillWidth: true
                    implicitHeight: shortcutColumn.implicitHeight + 28
                    ColumnLayout {
                        id: shortcutColumn
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.top: parent.top
                        anchors.margins: 14
                        spacing: 8
                        Text {
                            Layout.fillWidth: true
                            text: "기기 설정"
                            color: controls.theme.ink
                            font.family: controls.theme.fontFamily
                            font.variableAxes: controls.theme.fontAxes(Font.Bold)
                            font.weight: Font.Bold
                            font.pixelSize: controls.theme.typeScale.control
                            Accessible.role: Accessible.Heading
                        }
                        GridLayout {
                            objectName: "systemSettingsShortcuts"
                            Layout.fillWidth: true
                            columns: width >= 260 ? 2 : 1
                            columnSpacing: 8
                            rowSpacing: 8
                            Repeater {
                                model: controls.systemPages
                                TouchButton {
                                    required property var modelData
                                    objectName: modelData[0]
                                    visible: controls.modules.includes(modelData[0])
                                    theme: controls.theme
                                    Layout.fillWidth: true
                                    Layout.preferredWidth: 1
                                    filled: false
                                    text: modelData[1]
                                    symbol: modelData[2]
                                    label: modelData[1] + " 설정 열기"
                                    Accessible.description: "시스템 설정에서 자세한 내용을 조절합니다."
                                    function activateFromKey(event) {
                                        event.accepted = true;
                                        if (!event.isAutoRepeat && enabled) click();
                                    }
                                    Keys.onReturnPressed: event => activateFromKey(event)
                                    Keys.onEnterPressed: event => activateFromKey(event)
                                    onClicked: {
                                        Quickshell.execDetached(["systemsettings", modelData[0]]);
                                        controls.stateModel.page = "";
                                    }
                                }
                            }
                        }
                    }
                }
            }

            // Leaving the session. Log out, restart and shut down open KDE's own confirmation.
            RowLayout {
                Layout.fillWidth: true
                Layout.topMargin: 4
                visible: controls.sessionActions.length > 0
                spacing: 0
                Repeater {
                    model: [["lock", "잠금", "lock"], ["logout", "로그아웃", "logout"],
                            ["reboot", "다시 시작", "restart"], ["shutdown", "종료", "power"]]
                    Item {
                        id: leave
                        required property var modelData
                        visible: controls.sessionActions.includes(modelData[0])
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        implicitHeight: leaveColumn.implicitHeight
                        ColumnLayout {
                        id: leaveColumn
                        anchors.horizontalCenter: parent.horizontalCenter
                        spacing: 6
                        TouchButton {
                            objectName: "session_" + leave.modelData[0]
                            theme: controls.theme
                            Layout.alignment: Qt.AlignHCenter
                            Layout.preferredWidth: 52
                            Layout.preferredHeight: 52
                            curve: 26
                            symbol: leave.modelData[2]
                            label: leave.modelData[1]
                            onClicked: controls.stateModel.runAction("session", leave.modelData[0])
                        }
                        Text {
                            Layout.alignment: Qt.AlignHCenter
                            text: leave.modelData[1]
                            font.family: controls.theme.fontFamily
                            font.variableAxes: controls.theme.fontAxes(Font.Normal)
                            font.pixelSize: controls.theme.typeScale.caption
                            color: controls.theme.secondary
                            Accessible.ignored: true
                        }
                        }
                    }
                }
            }
        }
    }
}
