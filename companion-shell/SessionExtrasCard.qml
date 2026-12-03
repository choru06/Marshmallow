// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Group {
    id: card
    required property var extras
    property string artwork: ""
    property var stateModel: null
    function profileLabel(name) {
        return name === "power-saver" ? "절전" : name === "performance" ? "성능" : "균형";
    }
    Component.onCompleted: extras.watchPower(card, visible)
    Component.onDestruction: if (extras) extras.watchPower(card, false)
    onVisibleChanged: if (extras) extras.watchPower(card, visible)
    ColumnLayout {
        Layout.fillWidth: true
        Layout.margins: 12
        spacing: 8
        ToolLabel { theme: card.theme; heading: true; text: "전원과 화면"; Layout.fillWidth: true }
        RowLayout {
            Layout.fillWidth: true
            visible: !!card.extras.power && card.extras.power.profiles.length > 0
            Repeater {
                model: card.extras.power ? card.extras.power.profiles : []
                TouchButton {
                    required property string modelData
                    theme: card.theme
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    text: card.profileLabel(modelData)
                    accent: card.extras.power && card.extras.power.active === modelData
                    enabled: !card.extras.powerBusy
                    Accessible.checkable: true
                    Accessible.checked: accent
                    onClicked: card.extras.choosePower(modelData)
                }
            }
        }
        ToolLabel {
            theme: card.theme
            Layout.fillWidth: true
            text: card.extras.powerMessage || "전원 프로필은 지원하는 기기에서만 표시됩니다."
            visible: !card.extras.power || card.extras.power.profiles.length === 0
            wrapMode: Text.Wrap
        }
        Flow {
            Layout.fillWidth: true
            spacing: 4
            Repeater {
                model: [[15, "15분"], [30, "30분"], [60, "1시간"], [0, "직접 끌 때까지"]]
                TouchButton {
                    required property var modelData
                    theme: card.theme
                    text: modelData[1]
                    accent: card.extras.awakeMinutes === modelData[0]
                    enabled: !card.extras.awakeRequested
                    onClicked: card.extras.awakeMinutes = modelData[0]
                }
            }
        }
        TouchButton {
            objectName: "keepAwakeToggle"
            theme: card.theme
            Layout.fillWidth: true
            text: card.extras.awake ? "화면 꺼짐 방지 끄기" : card.extras.awakeRequested ? "요청 취소" : "화면 꺼짐 방지 켜기"
            accent: card.extras.awake
            onClicked: card.extras.setAwake(!card.extras.awakeRequested)
        }
        ToolLabel {
            theme: card.theme
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            text: card.extras.awakeMessage || (card.extras.awake && card.extras.awakeDeadline > 0
                ? "약 " + card.extras.awakeRemaining + "분 뒤 자동 해제됩니다."
                : "자동 화면 보호기/절전 요청만 막습니다. 수동 잠금과 절전은 그대로입니다.")
        }
        TouchButton {
            theme: card.theme
            Layout.fillWidth: true
            text: card.extras.liveThumbnails ? "실시간 창 미리보기 끄기" : "실시간 창 미리보기 켜기"
            accent: card.extras.liveThumbnails
            onClicked: card.extras.liveThumbnails = !card.extras.liveThumbnails
        }
        ToolLabel { theme: card.theme; text: "지원되는 Plasma/PipeWire에서 독에 열린 창을 표시합니다. 보호된 창은 제외합니다." }
        TouchButton {
            theme: card.theme
            Layout.fillWidth: true
            text: card.extras.ime.ready ? "셸 입력 후보창 끄기" : card.extras.ime.requested ? "연결 취소" : "Fcitx5 후보창 켜기"
            accent: card.extras.ime.ready
            enabled: !card.extras.ime.stopping
            onClicked: card.extras.ime.setEnabled(!card.extras.ime.requested)
        }
        ToolLabel {
            theme: card.theme
            text: card.extras.ime.message || "기존 입력 패널을 대체하지 않습니다. Fcitx5가 제공하는 후보와 입력 언어 상태만 표시합니다."
        }
        ToolLabel { theme: card.theme; heading: true; text: "클립보드 기록"; Layout.fillWidth: true }
        ToolLabel {
            theme: card.theme
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            text: "선택한 동안 최대 40개 텍스트를 메모리에만 보관합니다. 비밀번호를 복사하기 전에는 기록을 끄세요. 앱이 민감한 내용을 표시하지 않을 수 있습니다."
        }
        Flow {
            Layout.fillWidth: true
            visible: !card.extras.recording
            spacing: 4
            Repeater {
                model: [[15, "15분"], [30, "30분"], [60, "1시간"], [0, "직접 끌 때까지"]]
                TouchButton {
                    required property var modelData
                    theme: card.theme
                    text: modelData[1]
                    label: "클립보드 기록 " + text
                    accent: card.extras.recordingMinutes === modelData[0]
                    Accessible.checkable: true
                    Accessible.checked: accent
                    onClicked: card.extras.recordingMinutes = modelData[0]
                }
            }
        }
        ToolLabel {
            theme: card.theme
            visible: card.extras.recording && card.extras.recordingDeadline > 0
            text: "약 " + card.extras.recordingRemaining + "분 뒤 기록을 중지하고 지웁니다."
        }
        TouchButton {
            objectName: "clipboardRecordingToggle"
            theme: card.theme
            Layout.fillWidth: true
            text: card.extras.recording ? "기록 중지 및 지우기" : "이번 세션에서 기록 시작"
            accent: card.extras.recordingReady
            onClicked: card.extras.setRecording(!card.extras.recording)
        }
        RowLayout {
            Layout.fillWidth: true
            visible: card.extras.recording
            TextField {
                id: filter
                Layout.fillWidth: true
                placeholderText: "기록 검색"
                maximumLength: 128
                Accessible.name: "클립보드 기록 검색"
                onVisibleChanged: if (!visible) text = ""
            }
            TouchButton {
                theme: card.theme
                text: "지우기"
                enabled: card.extras.history.length > 0
                onClicked: card.extras.clearHistory()
            }
        }
        ToolLabel {
            theme: card.theme
            Layout.fillWidth: true
            text: card.extras.clipboardMessage
            visible: text !== ""
            wrapMode: Text.Wrap
            Accessible.role: Accessible.AlertMessage
        }
        TouchButton {
            theme: card.theme
            Layout.fillWidth: true
            visible: card.extras.recording && !!card.stateModel
            text: card.extras.automaticPaste ? "자동 붙여넣기 끄기" : "자동 붙여넣기 켜기"
            accent: card.extras.automaticPaste
            onClicked: card.extras.automaticPaste = !card.extras.automaticPaste
        }
        ToolLabel { theme: card.theme; visible: card.extras.automaticPaste; text: "이전 창이 실제로 포커스를 되찾은 경우만 Ctrl+V를 요청합니다. 별도 입력 도구가 필요합니다." }
        Repeater {
            model: card.extras.recording ? card.extras.history.filter(value =>
                value.toLowerCase().includes(filter.text.toLowerCase())).slice(0, 40) : []
            RowLayout {
                id: record
                required property string modelData
                Layout.fillWidth: true
                spacing: 4
                TouchButton {
                    theme: card.theme
                    Layout.fillWidth: true
                    text: record.modelData.replace(/\s+/g, " ").slice(0, 100)
                    label: "클립보드 항목 복사: " + text
                    onClicked: card.extras.copy(record.modelData)
                }
                TouchButton {
                    theme: card.theme
                    visible: card.extras.automaticPaste && !!card.stateModel && typeof card.stateModel.pastePrevious === "function"
                    text: "붙여넣기"
                    label: "이전 창에 붙여넣기"
                    onClicked: card.stateModel.pastePrevious(record.modelData)
                }
                TouchButton {
                    theme: card.theme
                    Layout.preferredWidth: 48
                    symbol: "window-close"
                    label: "이 기록만 지우기"
                    onClicked: card.extras.forgetText(record.modelData)
                }
            }
        }
        PalettePicker {
            theme: card.theme
            artwork: card.artwork
            Layout.fillWidth: true
            visible: artwork !== ""
        }
    }
}
