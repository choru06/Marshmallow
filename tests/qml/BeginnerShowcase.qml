pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import "../../companion-shell" as Shell

// Actual UI components with sample state. No compositor or physical device.
Rectangle {
    id: showcase
    property string mode: "guide"
    width: 440
    height: 900
    color: config.paper

    Shell.Config {
        id: config
        Component.onCompleted: applyOptions(normalized({
            flavour: "Strawberry", appearanceMode: "light", fontChoice: "rounded",
            animationsEnabled: false, reducedMotion: true, tipsSeen: false
        }))
    }
    Shell.TimerState { id: countdown; theme: config }
    Shell.MediaState { id: sampleMedia }
    QtObject { id: sampleClock; property date date: new Date(2026, 11, 2, 9, 30) }
    QtObject {
        id: sample
        property var theme: config
        property var shellTimer: countdown
        property var shellMedia: sampleMedia
        property var clock: sampleClock
        property var device: ({wifi: {enabled: true, name: "우리 집 Wi-Fi"},
            bluetooth: {enabled: true}, sound: {muted: false, value: 48},
            brightness: 65, dnd: {enabled: false}})
        property var modules: ["kcm_kscreen", "kcm_networkmanagement", "kcm_pulseaudio", "kcm_bluetooth"]
        property var sessionActions: ["lock", "logout", "reboot", "shutdown"]
        property var notify: null
        property bool quiet: false
        property bool calendarOpen: false
        property bool captureReady: false
        property bool notificationBusy: false
        property string page: "controls"
        function openPage(name) { page = name; }
        function openNotifications() {}
        function showDockFromControls(keyboard) {}
        function captureScreen() {}
        function runAction(action, value) {}
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 24
        spacing: 18
        Text {
            Layout.fillWidth: true
            text: showcase.mode === "guide" ? "쓰는 법" : "09:30"
            color: config.ink
            font.family: config.fontFamily
            font.variableAxes: config.fontAxes(Font.Bold)
            font.weight: Font.Bold
            font.pixelSize: showcase.mode === "guide" ? 28 : 40
        }
        Shell.Tips {
            visible: showcase.mode === "guide"
            Layout.fillWidth: true
            Layout.fillHeight: true
            stateModel: sample
        }
        Shell.Controls {
            visible: showcase.mode === "controls"
            Layout.fillWidth: true
            Layout.fillHeight: true
            stateModel: sample
        }
        Text {
            Layout.fillWidth: true
            text: "Qt Quick 실제 부품 · 예시 기기 상태\nPlasma 실기기 캡처가 아닙니다."
            color: config.secondary
            font.family: config.fontFamily
            font.pixelSize: 11
            wrapMode: Text.Wrap
        }
    }
}
