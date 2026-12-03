pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ColumnLayout {
    id: settings
    objectName: "presetSettings"
    required property var theme
    property string previousSettings: ""
    // A preset or reset is undone without its behaviour keys (see
    // SettingsSchema.behaviourKeys); an import is undone completely.
    property bool previousLookOnly: false
    // The name of what was applied last, shown next to its undo.
    property string lastApplied: ""
    // A saved preset is deleted only on a second tap within a few seconds.
    property string pendingDelete: ""
    property bool backupOpen: false
    // The newest requested list, so a just-saved preset counts at once.
    readonly property var profiles: theme.editingOptions ? theme.editingOptions.customProfiles : theme.customProfiles
    readonly property bool canUndo: previousSettings !== "" && theme.exportCustomization(previousLookOnly) !== previousSettings
    spacing: 14

    function applyWithUndo(action, name, everything) {
        const look = everything !== true;
        const before = theme.exportCustomization(look);
        if (!action()) return false;
        previousSettings = before;
        previousLookOnly = look;
        lastApplied = name || "";
        return true;
    }
    // "프리셋으로 저장" on the theme card lands here, ready to type a name.
    function focusName() {
        if (profileName.enabled) profileName.forceActiveFocus(Qt.OtherFocusReason);
    }
    function requestDelete(name) {
        if (pendingDelete === name) {
            pendingDelete = "";
            deleteTimeout.stop();
            return theme.removeProfile(name);
        }
        pendingDelete = name;
        deleteTimeout.restart();
        return false;
    }
    Timer { id: deleteTimeout; interval: 4000; onTriggered: settings.pendingDelete = "" }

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
            radius: Math.max(4, Math.min(settings.theme.radius, 14))
            color: settings.theme.card
            border.width: parent.activeFocus ? 2 : 0
            border.color: parent.activeFocus ? settings.theme.berry : settings.theme.stroke
        }
    }

    // After any whole-look replacement the way back sits at the top, next to what changed.
    Rectangle {
        objectName: "presetUndoBar"
        Layout.fillWidth: true
        visible: settings.canUndo || settings.previousSettings !== "" && settings.theme.savingSettings
        implicitHeight: undoRow.implicitHeight + 16
        radius: Math.max(4, Math.min(settings.theme.radius, 18))
        color: settings.theme.tint
        RowLayout {
            id: undoRow
            anchors.fill: parent
            anchors.margins: 8
            anchors.leftMargin: 16
            spacing: 8
            Text {
                Layout.fillWidth: true
                text: settings.lastApplied ? "‘" + settings.lastApplied + "’ 적용됨" : "설정을 바꿨습니다"
                textFormat: Text.PlainText
                elide: Text.ElideRight
                color: settings.theme.ink
                font.family: settings.theme.fontFamily
                font.pixelSize: settings.theme.typeScale.control
            }
            TouchButton {
                objectName: "undoCustomization"
                theme: settings.theme
                text: "되돌리기"
                label: "이전 설정으로 되돌리기"
                // Keep the snapshot until another successful change replaces it.
                // A failed write makes undo available again without losing its target.
                enabled: settings.canUndo
                onClicked: settings.theme.restoreCustomization(settings.previousSettings)
            }
        }
    }

    Caption { text: "추천"; Accessible.role: Accessible.Heading }
    Caption {
        objectName: "presetScope"
        text: "프리셋은 모양·위젯·아일랜드(일부는 움직임 빠르기)를 바꿉니다. 움직임 줄이기, 애니메이션, 터치 제스처, 독 자동 숨기기, 날씨 단위는 그대로 둡니다."
    }
    GridLayout {
        Layout.fillWidth: true
        columns: width >= 560 ? 3 : 2
        columnSpacing: 8
        rowSpacing: 8
        Repeater {
            model: [
                {key: "soft", name: "포근하게", note: "딸기우유 · 부드러운 움직임", colour: "Strawberry"},
                {key: "focus", name: "집중하기", note: "민트 · 타이머와 메모", colour: "Mint"},
                {key: "evening", name: "편안한 저녁", note: "라벤더 · 저녁에 어둡게", colour: "Lavender"},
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
                implicitHeight: Math.max(64, presetText.implicitHeight + 20)
                leftPadding: 14
                rightPadding: 12
                focusPolicy: Qt.StrongFocus
                Accessible.name: modelData.name
                Accessible.description: modelData.note + ". 모양·위젯·아일랜드를 함께 바꿉니다. 움직임 줄이기와 제스처 같은 사용 설정은 그대로입니다."
                onClicked: settings.applyWithUndo(() => settings.theme.applyPreset(modelData.key), modelData.name)
                background: Rectangle {
                    radius: Math.max(4, Math.min(settings.theme.radius, 18))
                    color: presetButton.down || presetButton.visualFocus ? settings.theme.pressed : settings.theme.card
                    border.width: presetButton.visualFocus ? 2 : 0
                    border.color: settings.theme.berry
                }
                contentItem: RowLayout {
                    spacing: 12
                    Rectangle {
                        Layout.preferredWidth: 14
                        Layout.preferredHeight: 14
                        radius: 7
                        color: settings.theme.palettes[presetButton.modelData.colour].berry
                    }
                    ColumnLayout {
                        id: presetText
                        Layout.fillWidth: true
                        spacing: 2
                        Text {
                            Layout.fillWidth: true
                            text: presetButton.modelData.name
                            color: settings.theme.ink
                            font.family: settings.theme.fontFamily
                            font.variableAxes: settings.theme.fontAxes(Font.Bold)
                            font.pixelSize: settings.theme.typeScale.control
                            font.bold: true
                            elide: Text.ElideRight
                        }
                        Text {
                            Layout.fillWidth: true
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
    }

    Caption { text: "내 프리셋"; Accessible.role: Accessible.Heading; Layout.topMargin: 6 }
    Repeater {
        model: settings.profiles
        RowLayout {
            id: savedRow
            required property var modelData
            readonly property bool confirming: settings.pendingDelete === modelData.name
            Layout.fillWidth: true
            spacing: 8
            TouchButton {
                theme: settings.theme
                Layout.fillWidth: true
                text: savedRow.modelData.name
                label: savedRow.modelData.name + " 프리셋 적용"
                onClicked: settings.applyWithUndo(() => settings.theme.applyProfile(savedRow.modelData.name), savedRow.modelData.name)
            }
            TouchButton {
                objectName: "deleteProfile_" + savedRow.modelData.name
                theme: settings.theme
                text: savedRow.confirming ? "삭제 확인" : "삭제"
                label: savedRow.confirming ? savedRow.modelData.name + " 프리셋을 정말 삭제" : savedRow.modelData.name + " 프리셋 삭제"
                plain: !savedRow.confirming
                strong: savedRow.confirming
                onClicked: settings.requestDelete(savedRow.modelData.name)
            }
        }
    }
    RowLayout {
        Layout.fillWidth: true
        spacing: 8
        Field {
            id: profileName
            objectName: "profileName"
            placeholderText: settings.profiles.length >= 8 ? "8개까지 저장할 수 있습니다" : "지금 설정을 저장할 이름"
            enabled: settings.profiles.length < 8
            maximumLength: 32
            Accessible.name: "새 프리셋 이름"
            onAccepted: if (settings.theme.saveProfile(text)) clear()
        }
        TouchButton {
            objectName: "saveProfile"
            theme: settings.theme
            text: "저장"
            label: "현재 설정을 새 프리셋으로 저장"
            baseHeight: 52
            accent: enabled
            enabled: profileName.text.trim() !== "" && settings.profiles.length < 8
            onClicked: if (settings.theme.saveProfile(profileName.text)) profileName.clear()
        }
    }

    TouchButton {
        objectName: "backupToggle"
        theme: settings.theme
        Layout.fillWidth: true
        Layout.topMargin: 6
        text: settings.backupOpen ? "백업과 초기화 닫기" : "백업과 초기화"
        Accessible.checkable: true
        Accessible.checked: settings.backupOpen
        onClicked: settings.backupOpen = !settings.backupOpen
    }
    ColumnLayout {
        objectName: "backupSection"
        visible: settings.backupOpen
        Layout.fillWidth: true
        spacing: 10
        Caption { text: "메모·할 일 내용과 앱 사용 기록은 포함되지 않습니다." }
        Caption { text: "‘기본값으로’는 모양·글꼴·움직임 스타일·위젯(타이머 시간 포함)·아일랜드를 되돌립니다. 움직임 줄이기, 애니메이션, 터치 제스처, 독 자동 숨기기, 날씨 단위와 메모·할 일·고정한 앱·저장한 프리셋은 그대로입니다." }
        Flow {
            Layout.fillWidth: true
            spacing: 8
            TouchButton {
                theme: settings.theme
                objectName: "exportCustomization"
                text: "내보내기"
                label: "현재 설정을 아래 칸에 내보내기"
                onClicked: { transfer.text = settings.theme.exportCustomization(); transfer.forceActiveFocus(); transfer.selectAll(); }
            }
            TouchButton {
                theme: settings.theme
                text: "복사"
                label: "설정 JSON 전체 복사"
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
            Layout.preferredHeight: 180
            clip: true
            ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
            TextArea {
                id: transfer
                objectName: "customizationJson"
                placeholderText: "설정 JSON"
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
                    radius: Math.max(4, Math.min(settings.theme.radius, 14))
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
                text: "가져와 적용"
                label: "붙여 넣은 설정 적용"
                enabled: transfer.text.trim() !== ""
                accent: true
                onClicked: settings.applyWithUndo(() => settings.theme.importCustomization(transfer.text), "가져온 설정", true)
            }
            TouchButton {
                objectName: "resetCustomization"
                theme: settings.theme
                text: "기본값으로"
                label: "모양·글꼴·움직임 스타일·위젯·아일랜드를 기본값으로 되돌리기. 움직임 줄이기·애니메이션·제스처·독 자동 숨기기·날씨 단위는 그대로 둡니다."
                onClicked: settings.applyWithUndo(() => settings.theme.resetCustomization(), "기본값")
            }
        }
    }
}
