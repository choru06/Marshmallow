// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Clipboard history, the input candidate window and live window previews.
// Power mode and "화면 켜 두기" live once, in the control center's 지금 tier.
Group {
    id: card
    required property var extras
    property string artwork: ""
    property var stateModel: null
    function togglePin(value, keyboardFocus) {
        extras.togglePin(value);
        if (keyboardFocus) Qt.callLater(() => {
            const row = records.itemAt(records.model.indexOf(value));
            if (row) row.pinButton.forceActiveFocus(Qt.TabFocusReason);
        });
    }
    ColumnLayout {
        Layout.fillWidth: true
        Layout.margins: 12
        spacing: 8
        ToolLabel { theme: card.theme; heading: true; text: "클립보드 기록"; Layout.fillWidth: true }
        ToolLabel {
            theme: card.theme
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            text: "켜 둔 동안 최근 텍스트 " + card.extras.historyLimit + "개까지 메모리에만 보관하고, "
                + card.extras.pinLimit + "개까지 고정할 수 있습니다. 비밀번호를 복사하기 전에는 기록을 끄세요."
        }
        RowLayout {
            Layout.fillWidth: true
            visible: !card.extras.recording
            spacing: 4
            Repeater {
                model: [[15, "15분"], [30, "30분"], [60, "1시간"], [0, "계속"]]
                TouchButton {
                    required property var modelData
                    theme: card.theme
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    curve: 24
                    plain: card.extras.recordingMinutes !== modelData[0]
                    text: modelData[1]
                    label: "클립보드 기록 " + (modelData[0] ? text : "직접 끌 때까지")
                    accent: card.extras.recordingMinutes === modelData[0]
                    Accessible.role: Accessible.RadioButton
                    Accessible.checkable: true
                    Accessible.checked: accent
                    onClicked: card.extras.recordingMinutes = modelData[0]
                }
            }
        }
        ToolLabel {
            theme: card.theme
            visible: card.extras.recording && card.extras.recordingDeadline > 0
            text: "약 " + card.extras.recordingRemaining + "분 뒤 기록을 멈추고 지웁니다."
        }
        TouchButton {
            objectName: "clipboardRecordingToggle"
            theme: card.theme
            Layout.fillWidth: true
            text: card.extras.recording ? "기록 멈추고 지우기" : "기록 시작"
            // Paper on the card, so the action reads as a button and not as a label.
            filled: false
            accent: card.extras.recordingReady
            onClicked: card.extras.setRecording(!card.extras.recording)
        }
        RowLayout {
            Layout.fillWidth: true
            visible: card.extras.recording
            TextField {
                id: filter
                objectName: "clipboardHistorySearch"
                Layout.fillWidth: true
                Layout.minimumWidth: 48
                Layout.minimumHeight: 48
                placeholderText: "기록 검색"
                font.family: card.theme.fontFamily
                maximumLength: 128
                Accessible.name: "클립보드 기록 검색"
                onVisibleChanged: if (!visible) text = ""
            }
            TouchButton {
                objectName: "clipboardClearHistory"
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
            objectName: "automaticPasteToggle"
            theme: card.theme
            Layout.fillWidth: true
            visible: card.extras.recording && !!card.stateModel
            text: card.extras.automaticPaste ? "자동 붙여넣기 끄기" : "자동 붙여넣기 켜기"
            accent: card.extras.automaticPaste
            onClicked: card.extras.automaticPaste = !card.extras.automaticPaste
        }
        ToolLabel {
            theme: card.theme
            visible: card.extras.automaticPaste
            text: "이전 창으로 돌아간 것이 확인될 때만 붙여넣습니다."
        }
        ToolLabel {
            objectName: "clipboardEmptyState"
            theme: card.theme
            Layout.fillWidth: true
            visible: card.extras.recordingReady && records.count === 0
            text: filter.text !== "" ? "일치하는 기록이 없습니다." : "복사한 텍스트가 여기에 표시됩니다."
            wrapMode: Text.Wrap
        }
        Repeater {
            id: records
            model: card.extras.recording ? card.extras.history.filter(value =>
                value.toLowerCase().includes(filter.text.toLowerCase())) : []
            RowLayout {
                id: record
                required property string modelData
                readonly property string preview: modelData.replace(/\s+/g, " ").slice(0, 100)
                readonly property bool pinned: card.extras.pinnedHistory.includes(modelData)
                property alias pinButton: pin
                Layout.fillWidth: true
                spacing: 4
                TouchButton {
                    objectName: "clipboardCopyEntry"
                    theme: card.theme
                    Layout.fillWidth: true
                    text: record.preview
                    label: "클립보드 항목 복사: " + text
                    onClicked: card.extras.copy(record.modelData)
                }
                TouchButton {
                    id: pin
                    objectName: "clipboardPinEntry"
                    theme: card.theme
                    text: record.pinned ? "고정 해제" : "고정"
                    label: text + ": " + record.preview
                    accent: record.pinned
                    enabled: record.pinned || card.extras.pinnedHistory.length < card.extras.pinLimit
                    Accessible.role: Accessible.CheckBox
                    Accessible.checkable: true
                    Accessible.checked: record.pinned
                    onClicked: card.togglePin(record.modelData, visualFocus)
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

        ToolLabel { theme: card.theme; heading: true; text: "입력과 창 미리보기"; Layout.fillWidth: true; Layout.topMargin: 6 }
        // On/off settings are switches, so their state shows even when off.
        ListRow {
            objectName: "imeCandidateToggle"
            theme: card.theme
            leftPadding: 0
            rightPadding: 0
            divider: false
            toggle: true
            text: "입력 후보창"
            note: card.extras.ime.requested && !card.extras.ime.ready ? "연결하는 중 · 다시 누르면 취소" : ""
            current: card.extras.ime.requested
            enabled: !card.extras.ime.stopping
            onClicked: card.extras.ime.setEnabled(!card.extras.ime.requested)
        }
        ToolLabel {
            theme: card.theme
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            text: card.extras.ime.message || "Fcitx5의 한글 후보와 입력 언어를 셸 모양으로 보여 줍니다."
        }
        ListRow {
            objectName: "liveThumbnailsToggle"
            theme: card.theme
            leftPadding: 0
            rightPadding: 0
            divider: false
            toggle: true
            text: "창 미리보기"
            current: card.extras.liveThumbnails
            onClicked: card.extras.liveThumbnails = !card.extras.liveThumbnails
        }
        ToolLabel {
            theme: card.theme
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            text: "앱 바에서 열린 창을 작게 보여 줍니다. 보호된 창은 보이지 않습니다."
        }
        PalettePicker {
            theme: card.theme
            artwork: card.artwork
            Layout.fillWidth: true
            visible: artwork !== ""
        }
    }
}
