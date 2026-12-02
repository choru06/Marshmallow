pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ColumnLayout {
    id: settings
    objectName: "presetSettings"
    required property var theme
    property string previousSettings: ""
    spacing: 18

    function applyWithUndo(action) {
        const before = theme.exportCustomization();
        if (!action()) return false;
        previousSettings = before;
        return true;
    }
    component Caption: Text {
        Layout.fillWidth: true
        textFormat: Text.PlainText
        wrapMode: Text.Wrap
        font.family: settings.theme.fontFamily
        font.pixelSize: settings.theme.typeScale.caption + 1
        color: settings.theme.secondary
    }
    component Field: TextField {
        Layout.fillWidth: true
        implicitHeight: 52
        leftPadding: 14
        rightPadding: 14
        selectByMouse: true
        color: settings.theme.ink
        placeholderTextColor: settings.theme.secondary
        selectionColor: settings.theme.berry
        selectedTextColor: settings.theme.paper
        font.family: settings.theme.fontFamily
        font.pixelSize: settings.theme.typeScale.body
        background: Rectangle {
            radius: 14
            color: settings.theme.card
            border.width: parent.activeFocus ? 2 : 0
            border.color: parent.activeFocus ? settings.theme.berry : settings.theme.stroke
        }
    }

    Caption { text: "빠르게 시작하기"; Accessible.role: Accessible.Heading }
    GridLayout {
        Layout.fillWidth: true
        columns: width >= 560 ? 3 : 2
        columnSpacing: 8
        rowSpacing: 8
        Repeater {
            model: [
                {key: "soft", name: "포근하게", note: "딸기우유 · 부드러운 움직임", colour: "Strawberry"},
                {key: "focus", name: "집중하기", note: "민트 · 타이머와 메모", colour: "Mint"},
                {key: "evening", name: "편안한 저녁", note: "라벤더 · 자동 밤 모드", colour: "Lavender"},
                {key: "minimal", name: "간결하게", note: "크림 · 작은 시계", colour: "Cream"},
                {key: "planner", name: "하루 계획", note: "민트 · 달력과 할 일", colour: "Mint"},
                {key: "listening", name: "음악 감상", note: "라벤더 · 넓은 미디어 조작", colour: "Lavender"}
            ]
            Button {
                id: presetButton
                required property var modelData
                objectName: "preset_" + modelData.key
                Layout.fillWidth: true
                Layout.preferredWidth: 1
                implicitHeight: 116
                leftPadding: 12
                rightPadding: 12
                focusPolicy: Qt.StrongFocus
                Accessible.name: modelData.name
                Accessible.description: modelData.note
                onClicked: settings.applyWithUndo(() => settings.theme.applyPreset(modelData.key))
                background: Rectangle {
                    radius: 18
                    color: presetButton.down || presetButton.visualFocus ? settings.theme.pressed : settings.theme.card
                    border.width: presetButton.visualFocus ? 2 : 0
                    border.color: presetButton.visualFocus ? settings.theme.berry : settings.theme.stroke
                }
                contentItem: ColumnLayout {
                    spacing: 5
                    Rectangle {
                        Layout.alignment: Qt.AlignHCenter
                        width: 28
                        height: 12
                        radius: 6
                        color: settings.theme.palettes[presetButton.modelData.colour].berry
                    }
                    Text {
                        Layout.fillWidth: true
                        horizontalAlignment: Text.AlignHCenter
                        text: presetButton.modelData.name
                        color: settings.theme.ink
                        font.family: settings.theme.fontFamily
                        font.pixelSize: 16
                        font.bold: true
                        elide: Text.ElideRight
                    }
                    Text {
                        Layout.fillWidth: true
                        horizontalAlignment: Text.AlignHCenter
                        text: presetButton.modelData.note
                        color: settings.theme.secondary
                        font.family: settings.theme.fontFamily
                        font.pixelSize: 12
                        wrapMode: Text.Wrap
                    }
                }
            }
        }
    }
    Caption { text: "내 프리셋"; Accessible.role: Accessible.Heading }
    RowLayout {
        Layout.fillWidth: true
        spacing: 8
        Field {
            id: profileName
            objectName: "profileName"
            placeholderText: "이름 (최대 32자)"
            maximumLength: 32
            Accessible.name: "새 프리셋 이름"
            onAccepted: if (settings.theme.saveProfile(text)) clear()
        }
        TouchButton {
            objectName: "saveProfile"
            theme: settings.theme
            text: "저장"
            label: "현재 설정을 새 프리셋으로 저장"
            enabled: profileName.text.trim() !== "" && settings.theme.customProfiles.length < 8
            onClicked: if (settings.theme.saveProfile(profileName.text)) profileName.clear()
        }
    }
    Caption {
        visible: settings.theme.customProfiles.length === 0
        text: "지금의 모양·위젯·아일랜드를 이름으로 보관하고 다시 꺼내 쓸 수 있습니다."
    }
    Repeater {
        model: settings.theme.customProfiles
        RowLayout {
            id: savedRow
            required property var modelData
            Layout.fillWidth: true
            spacing: 8
            TouchButton {
                theme: settings.theme
                Layout.fillWidth: true
                text: savedRow.modelData.name
                label: savedRow.modelData.name + " 프리셋 적용"
                onClicked: settings.applyWithUndo(() => settings.theme.applyProfile(savedRow.modelData.name))
            }
            TouchButton {
                theme: settings.theme
                text: "삭제"
                label: savedRow.modelData.name + " 프리셋 삭제"
                plain: true
                onClicked: settings.theme.removeProfile(savedRow.modelData.name)
            }
        }
    }
    Caption { text: "설정 옮기기"; Accessible.role: Accessible.Heading }
    Caption { text: "내보낸 JSON을 복사해 보관하거나 다른 기기에 붙여 넣으세요. 메모·할 일 내용과 앱 사용 이력은 포함하지 않습니다." }
    Flow {
        Layout.fillWidth: true
        spacing: 8
        TouchButton {
            theme: settings.theme
            objectName: "exportCustomization"
            text: "현재 설정 내보내기"
            onClicked: { transfer.text = settings.theme.exportCustomization(); transfer.forceActiveFocus(); transfer.selectAll(); }
        }
        TouchButton {
            theme: settings.theme
            text: "전체 복사"
            enabled: transfer.text.length > 0
            onClicked: { transfer.selectAll(); transfer.copy(); }
        }
        TouchButton {
            theme: settings.theme
            text: "붙여 넣기"
            onClicked: { transfer.forceActiveFocus(); transfer.selectAll(); transfer.paste(); }
        }
    }
    ScrollView {
        Layout.fillWidth: true
        Layout.preferredHeight: 220
        clip: true
        ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
        TextArea {
            id: transfer
            objectName: "customizationJson"
            placeholderText: "내보낸 설정 JSON을 여기에 붙여 넣으세요."
            Accessible.name: "설정 JSON"
            textFormat: TextEdit.PlainText
            wrapMode: TextEdit.WrapAnywhere
            selectByMouse: true
            color: settings.theme.ink
            placeholderTextColor: settings.theme.secondary
            selectionColor: settings.theme.berry
            selectedTextColor: settings.theme.paper
            font.family: settings.theme.fontFamily
            font.pixelSize: 13
            padding: 14
            background: Rectangle {
                radius: 14
                color: settings.theme.card
                border.width: transfer.activeFocus ? 2 : 0
                border.color: transfer.activeFocus ? settings.theme.berry : settings.theme.stroke
            }
        }
    }
    Flow {
        Layout.fillWidth: true
        spacing: 8
        TouchButton {
            objectName: "importCustomization"
            theme: settings.theme
            text: "붙여 넣은 설정 적용"
            enabled: transfer.text.trim() !== ""
            accent: true
            onClicked: settings.applyWithUndo(() => settings.theme.importCustomization(transfer.text))
        }
        TouchButton {
            theme: settings.theme
            text: "기본값 복원"
            onClicked: settings.applyWithUndo(() => settings.theme.resetCustomization())
        }
        TouchButton {
            objectName: "undoCustomization"
            theme: settings.theme
            text: "이전 설정으로"
            // Keep the snapshot until another successful change replaces it.
            // A failed write makes undo available again without losing its target.
            enabled: settings.previousSettings !== "" && settings.theme.exportCustomization() !== settings.previousSettings
            onClicked: settings.theme.importCustomization(settings.previousSettings)
        }
    }
    Caption {
        visible: settings.theme.settingsMessage !== ""
        text: settings.theme.settingsMessage
        Accessible.role: Accessible.AlertMessage
    }
}
