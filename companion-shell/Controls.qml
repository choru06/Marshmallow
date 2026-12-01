pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Quickshell

ColumnLayout {
    id: controls
    required property var stateModel
    readonly property var theme: stateModel.theme
    property bool appearanceOpen: false
    spacing: 8
    onAppearanceOpenChanged: scroller.contentY = 0

    RowLayout {
        Layout.fillWidth: true
        spacing: 8
        TouchButton {
            objectName: "notificationCenter"
            theme: controls.theme
            Layout.fillWidth: true
            Layout.preferredWidth: 1
            text: "알림 센터"
            label: "알림 센터 열기"
            symbol: "notifications"
            enabled: typeof controls.stateModel.openNotifications === "function" && !controls.stateModel.notificationBusy
            onClicked: controls.stateModel.openNotifications()
        }
        TouchButton {
            objectName: "openDock"
            theme: controls.theme
            Layout.fillWidth: true
            Layout.preferredWidth: 1
            text: "독 열기"
            symbol: "view-grid"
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
    RowLayout {
        Layout.fillWidth: true
        spacing: 8
        TouchButton {
            theme: controls.theme
            text: "기기 설정"
            objectName: "deviceSettingsTab"
            accent: !controls.appearanceOpen
            Layout.fillWidth: true
            Layout.preferredWidth: 1
            Layout.minimumWidth: controls.theme.touchTarget
            Accessible.role: Accessible.PageTab
            Accessible.selected: !controls.appearanceOpen
            onClicked: controls.appearanceOpen = false
        }
        TouchButton {
            theme: controls.theme
            text: "모양과 움직임"
            objectName: "appearanceTab"
            accent: controls.appearanceOpen
            Layout.fillWidth: true
            Layout.preferredWidth: 1
            Layout.minimumWidth: controls.theme.touchTarget
            Accessible.role: Accessible.PageTab
            Accessible.selected: controls.appearanceOpen
            onClicked: controls.appearanceOpen = true
        }
    }

    Flickable {
        id: scroller
        Layout.fillHeight: true
        Layout.fillWidth: true
        contentWidth: width
        contentHeight: contents.implicitHeight
        flickableDirection: Flickable.VerticalFlick
        boundsBehavior: Flickable.StopAtBounds
        clip: true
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
            spacing: 8
            ColumnLayout {
                visible: !controls.appearanceOpen
                Layout.fillWidth: true
                spacing: 8
                Text {
                    Layout.fillWidth: true
                    text: Qt.locale("ko_KR").toString(controls.stateModel.clock.date, "M월 d일 dddd")
                    font.family: controls.theme.fontFamily
                    font.variableAxes: controls.theme.fontAxes(Font.Normal)
                    font.pixelSize: 16
                    color: controls.theme.secondary
                }
                Rectangle {
                    id: soundCard
                    objectName: "soundCard"
                    readonly property int inset: 12
                    Layout.fillWidth: true
                    implicitHeight: 111
                    radius: Math.min(controls.theme.radius + inset, width / 2, height / 2)
                    color: controls.theme.tint
                    visible: controls.stateModel.sound !== null
                    SurfaceShadow { dark: controls.theme.isDark === true; cornerRadius: soundCard.radius; depth: 0.55 }
                    ColumnLayout {
                        anchors.fill: parent
                        anchors.margins: soundCard.inset
                        spacing: 4
                        Text {
                            text: controls.stateModel.sound ? "음량  " + controls.stateModel.sound.value + "%" : ""
                            font.family: controls.theme.fontFamily
                            font.variableAxes: controls.theme.fontAxes(Font.DemiBold)
                            font.pixelSize: 18
                            font.weight: Font.DemiBold
                            color: controls.theme.ink
                        }
                        RowLayout {
                            spacing: 8
                            TouchButton { objectName: "soundDown"; theme: controls.theme; text: "−"; label: "음량 5% 낮추기"; onClicked: controls.stateModel.runAction("sound", "down") }
                            TouchButton { theme: controls.theme; text: "+"; label: "음량 5% 높이기"; onClicked: controls.stateModel.runAction("sound", "up") }
                            TouchButton {
                                theme: controls.theme
                                text: controls.stateModel.sound && controls.stateModel.sound.muted ? "음소거 해제" : "음소거"
                                onClicked: controls.stateModel.runAction("sound", "mute")
                            }
                        }
                    }
                }
                GridLayout {
                    Layout.fillWidth: true
                    columns: controls.width >= 290 ? 2 : 1
                    columnSpacing: 8
                    rowSpacing: 8
                    Repeater {
                        model: [["kcm_kscreen", "디스플레이", "video-display"], ["kcm_networkmanagement", "네트워크", "network-wireless"],
                                ["kcm_pulseaudio", "오디오", "audio-volume-high"], ["kcm_bluetooth", "블루투스", "preferences-system-bluetooth"]]
                        TouchButton {
                            required property var modelData
                            theme: controls.theme
                            Layout.fillWidth: true
                            objectName: modelData[0]
                            Layout.preferredWidth: 1
                            Layout.minimumWidth: controls.theme.touchTarget
                            Layout.preferredHeight: 61
                            visible: controls.stateModel.modules.includes(modelData[0])
                            text: modelData[1]
                            symbol: modelData[2]
                            onClicked: {
                                Quickshell.execDetached(["systemsettings", modelData[0]]);
                                controls.stateModel.page = "";
                            }
                        }
                    }
                }
                Text {
                    Layout.fillWidth: true
                    visible: controls.stateModel.sound === null && controls.stateModel.modules.length === 0
                    text: "사용할 수 있는 기기 설정이 없습니다."
                    color: controls.theme.secondary
                    font.family: controls.theme.fontFamily
                    font.variableAxes: controls.theme.fontAxes(Font.Normal)
                    font.pixelSize: 15
                    wrapMode: Text.Wrap
                }
            }
            AppearanceSettings {
                theme: controls.theme
                blurAvailable: controls.stateModel.blurAvailable === true
                Layout.fillWidth: true
                visible: controls.appearanceOpen
            }
        }
    }
    Text {
        Layout.fillWidth: true
        visible: controls.theme.settingsMessage.length > 0
        text: controls.theme.settingsMessage
        font.family: controls.theme.fontFamily
        font.variableAxes: controls.theme.fontAxes(Font.Normal)
        font.pixelSize: controls.theme.typeScale.control
        color: controls.theme.berry
        wrapMode: Text.Wrap
    }
}
