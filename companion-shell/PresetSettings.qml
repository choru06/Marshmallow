pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "SettingsSchema.js" as SettingsSchema

ColumnLayout {
    id: settings
    objectName: "presetSettings"
    required property var theme
    property string previousSettings: ""
    property var appliedSettings: ({})
    property var priorHistory: null
    property var undoRequested: null
    property string profileScope: "all"
    property string transferScope: "all"
    property bool previousLookOnly: false
    // The name of what was applied last, shown next to its undo.
    property string lastApplied: ""
    // A saved preset is deleted only on a second tap within a few seconds.
    property string pendingDelete: ""
    property bool scopeOpen: false
    property bool backupOpen: false
    property bool confirmReset: false
    onBackupOpenChanged: if (!backupOpen) confirmReset = false
    onVisibleChanged: if (!visible) confirmReset = false
    Timer { id: resetTimeout; interval: 5000; onTriggered: settings.confirmReset = false }
    // The newest requested list, so a just-saved preset counts at once.
    readonly property var profiles: theme.editingOptions ? theme.editingOptions.customProfiles : theme.customProfiles
    readonly property var undoValues: previousSettings === "" ? ({})
        : SettingsSchema.profileUndoPatch(JSON.parse(previousSettings).settings, appliedSettings, theme.editingOptions)
    // Wait for a pending replacement to settle; a failed write's reload does not block retry.
    readonly property bool canUndo: undoRequested === null && !theme.optionsSaving
        && theme.settingsWritable !== false && Object.keys(undoValues).length > 0
    spacing: 14

    function scopeName(id) {
        const item = SettingsSchema.profileScopes.find(scope => scope.id === id);
        return item ? item.name : "";
    }
    function applyWithUndo(action, name, everything) {
        // Serialize replacement actions so a pending write cannot replace an
        // earlier successful undo target. Other ordinary editing is unaffected.
        if (theme.savingSettings || undoRequested !== null) return false;
        const look = everything !== true;
        const before = JSON.parse(theme.exportCustomization(look)).settings;
        priorHistory = {previous: previousSettings, applied: appliedSettings, label: lastApplied, look: previousLookOnly};
        if (!action()) { priorHistory = null; return false; }
        const after = JSON.parse(theme.exportCustomization(look)).settings;
        const delta = SettingsSchema.profileDelta(before, after);
        if (!Object.keys(delta.before).length) { priorHistory = null; return true; }
        previousSettings = SettingsSchema.exportProfile(delta.before, false);
        appliedSettings = delta.after;
        previousLookOnly = look;
        lastApplied = name || "";
        if (!theme.savingSettings) priorHistory = null;
        return true;
    }
    function undoCustomization() {
        if (!canUndo) return false;
        const values = undoValues;
        undoRequested = values;
        if (!theme.restoreCustomization(SettingsSchema.exportProfile(values, false))) {
            undoRequested = null;
            return false;
        }
        if (!theme.savingSettings && undoRequested !== null) clearUndo();
        return true;
    }
    function clearUndo() {
        previousSettings = "";
        appliedSettings = ({});
        lastApplied = "";
        undoRequested = null;
        priorHistory = null;
    }
    Connections {
        target: settings.theme
        ignoreUnknownSignals: true
        function onOptionsSaved(snapshot) {
            const requested = settings.undoRequested;
            if (requested && Object.keys(requested).every(key => SettingsSchema.sameValue(requested[key], snapshot[key])))
                settings.clearUndo();
            else if (!requested) settings.priorHistory = null;
        }
        function onOptionsSaveFailed() {
            settings.undoRequested = null;
            const prior = settings.priorHistory;
            if (prior) {
                settings.previousSettings = prior.previous;
                settings.appliedSettings = prior.applied;
                settings.lastApplied = prior.label;
                settings.previousLookOnly = prior.look;
            }
            settings.priorHistory = null;
        }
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
    // A preset is in effect while every value it sets is still the saved one.
    function presetInEffect(key) {
        const values = SettingsSchema.preset(key);
        const options = theme.editingOptions;
        if (!values || !options) return false;
        return Object.keys(values).every(name => SettingsSchema.sameValue(options[name], values[name]));
    }

    // Keep the content mounted while its visible height and pose settle.
    component RevealPanel: Item {
        id: panel
        required property var theme
        required property bool expanded
        default property alias content: body.data
        property alias spacing: body.spacing
        Layout.fillWidth: true
        implicitHeight: body.implicitHeight * progress
        readonly property real progress: panelMotion.spatial
            ? Math.max(0, Math.min(1, pose.reveal)) : (expanded ? 1 : 0)
        visible: expanded || progress > 0
        enabled: expanded
        clip: true

        MotionStyle { id: panelMotion; theme: panel.theme; channel: "controls" }
        MotionTransition {
            id: pose
            style: panelMotion
            shown: panel.expanded
            animateOnCompleted: false
            entryScale: 0.96
            exitScale: entryScale
            entryX: 0
            exitX: 0
            entryY: Math.min(8, panelMotion.travel)
            exitY: entryY
        }
        ColumnLayout {
            id: body
            width: panel.width
            height: implicitHeight
            transformOrigin: Item.Top
            scale: panelMotion.spatial ? pose.poseScale : 1
            transform: Translate { y: panelMotion.spatial ? pose.poseY : 0 }
        }
    }
    component Caption: Text {
        Layout.fillWidth: true
        textFormat: Text.PlainText
        wrapMode: Text.Wrap
        font.family: settings.theme.fontFamily
        font.pixelSize: settings.theme.typeScale.caption + 1
        color: settings.theme.secondary
    }
    component ScopePicker: GridLayout {
        id: picker
        required property string selectedScope
        required property string objectPrefix
        signal selected(string scope)
        Layout.fillWidth: true
        columns: width >= 770 ? 7 : width >= 440 ? 4 : width >= 330 ? 3 : 2
        columnSpacing: 6
        rowSpacing: 6
        Repeater {
            model: SettingsSchema.profileScopes
            TouchButton {
                required property var modelData
                readonly property bool chosen: picker.selectedScope === modelData.id
                objectName: picker.objectPrefix + modelData.id
                theme: settings.theme
                Layout.fillWidth: true
                Layout.preferredWidth: 1
                baseHeight: 48
                curve: Math.max(4, Math.min(settings.theme.radius, 14))
                text: (chosen ? "✓ " : "") + modelData.name
                accent: chosen
                label: modelData.name + " 범위"
                Accessible.role: Accessible.RadioButton
                Accessible.checkable: true
                Accessible.checked: chosen
                Accessible.description: modelData.note
                onClicked: picker.selected(modelData.id)
            }
        }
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
                onClicked: settings.undoCustomization()
            }
        }
    }

    Caption { text: "추천"; Accessible.role: Accessible.Heading }
    Caption {
        objectName: "presetScope"
        text: "모양과 카드만 바꿉니다"
    }
    TouchButton {
        objectName: "presetScopeToggle"
        theme: settings.theme
        text: settings.scopeOpen ? "자세히 닫기" : "자세히"
        plain: true
        Accessible.checkable: true
        Accessible.checked: settings.scopeOpen
        onClicked: settings.scopeOpen = !settings.scopeOpen
    }
    RevealPanel {
        theme: settings.theme
        expanded: settings.scopeOpen
        Caption {
            objectName: "presetScopeDetails"
            text: "메모·할 일과 사용 설정은 그대로입니다. 테마, 글꼴, 카드 배치, 진행 중인 일과 움직임 스타일도 함께 적용됩니다. 애니메이션 켜기·끄기, 움직임 줄이기, 스와이프 제스처, 앱 바 자동 숨기기와 날씨 단위는 그대로입니다."
        }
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
                readonly property bool current: settings.presetInEffect(modelData.key)
                objectName: "preset_" + modelData.key
                Layout.fillWidth: true
                Layout.preferredWidth: 1
                implicitHeight: Math.max(64, presetText.implicitHeight + 20)
                leftPadding: 14
                rightPadding: 12
                focusPolicy: Qt.StrongFocus
                Accessible.name: modelData.name
                Accessible.description: (current ? "지금 적용됨. " : "") + modelData.note + ". 모양과 바탕 화면 카드를 함께 바꿉니다."
                enabled: !settings.theme.savingSettings
                onClicked: settings.applyWithUndo(() => settings.theme.applyPreset(modelData.key), modelData.name)
                background: Rectangle {
                    radius: Math.max(4, Math.min(settings.theme.radius, 18))
                    color: presetButton.down || presetButton.visualFocus ? settings.theme.pressed : settings.theme.card
                    border.width: presetButton.visualFocus || presetButton.current ? 2 : 0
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
                    // The applied preset shows a check, not only a border colour.
                    Text {
                        objectName: "presetCurrent_" + presetButton.modelData.key
                        visible: presetButton.current
                        Layout.alignment: Qt.AlignTop
                        text: "✓"
                        color: settings.theme.berry
                        font.family: settings.theme.fontFamily
                        font.pixelSize: 16
                        Accessible.ignored: true
                    }
                }
            }
        }
    }

    Caption { text: "저장한 꾸밈"; Accessible.role: Accessible.Heading; Layout.topMargin: 6 }
    Caption {
        visible: settings.profiles && settings.profiles.length > 0
        text: "가져올 요소를 고르세요. 나머지 설정은 유지됩니다."
    }
    ScopePicker {
        visible: settings.profiles && settings.profiles.length > 0
        enabled: visible
        selectedScope: settings.profileScope
        objectPrefix: "savedProfileScope_"
        onSelected: scope => settings.profileScope = scope
    }
    Repeater {
        model: settings.profiles
        GridLayout {
            id: savedRow
            required property var modelData
            readonly property bool confirming: settings.pendingDelete === modelData.name
            Layout.fillWidth: true
            columns: width >= 440 ? 3 : 2
            columnSpacing: 8
            rowSpacing: 6
            TouchButton {
                objectName: "applySavedProfile_" + savedRow.modelData.name
                theme: settings.theme
                Layout.fillWidth: true
                Layout.columnSpan: savedRow.columns === 2 ? 2 : 1
                text: savedRow.modelData.name
                label: savedRow.modelData.name + " · " + settings.scopeName(settings.profileScope) + " 적용"
                enabled: !settings.theme.savingSettings
                onClicked: settings.applyWithUndo(
                    () => settings.theme.applyProfile(savedRow.modelData.name, settings.profileScope),
                    savedRow.modelData.name + (settings.profileScope === "all" ? "" : " · " + settings.scopeName(settings.profileScope)))
            }
            TouchButton {
                objectName: "shareProfile_" + savedRow.modelData.name
                theme: settings.theme
                Layout.fillWidth: savedRow.columns === 2
                text: "내보내기"
                label: savedRow.modelData.name + " · " + settings.scopeName(settings.profileScope) + " 내보내기"
                plain: true
                onClicked: {
                    const value = settings.theme.exportNamedProfile(savedRow.modelData.name, settings.profileScope);
                    if (!value) return;
                    settings.transferScope = settings.profileScope;
                    settings.backupOpen = true;
                    transfer.text = value;
                    transfer.forceActiveFocus(Qt.OtherFocusReason);
                    transfer.selectAll();
                }
            }
            TouchButton {
                objectName: "deleteProfile_" + savedRow.modelData.name
                theme: settings.theme
                text: savedRow.confirming ? "삭제 확인" : "삭제"
                label: savedRow.confirming ? savedRow.modelData.name + " 정말 삭제" : savedRow.modelData.name + " 삭제"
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
            placeholderText: settings.profiles.length >= 8 ? "저장 8개 가득 참" : "저장할 이름"
            enabled: settings.profiles.length < 8
            maximumLength: 32
            Accessible.name: "저장할 꾸밈 이름"
            onAccepted: if (settings.theme.saveProfile(text)) clear()
        }
        TouchButton {
            objectName: "saveProfile"
            theme: settings.theme
            text: "저장"
            label: "현재 꾸밈 저장"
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
    RevealPanel {
        objectName: "backupSection"
        theme: settings.theme
        expanded: settings.backupOpen
        spacing: 10
        Caption { text: "개인화 설정 내보내기 · 메모·사용 기록 제외" }
        ScopePicker {
            selectedScope: settings.transferScope
            objectPrefix: "transferScope_"
            onSelected: scope => settings.transferScope = scope
        }
        Caption {
            objectName: "transferScopeDescription"
            text: settings.transferScope === "all"
                ? "전체 백업은 접근성·사용 환경 설정도 포함합니다."
                : settings.scopeName(settings.transferScope) + "만 가져오거나 공유합니다. 접근성·사용 환경 설정은 유지합니다."
        }
        TouchButton {
            id: backupMore
            property bool open: false
            objectName: "backupDetailsToggle"
            theme: settings.theme
            plain: true
            text: open ? "자세히 닫기" : "자세히"
            label: "백업과 초기화 " + text
            Accessible.description: backupDetails.text
            Accessible.checkable: true
            Accessible.checked: open
            onClicked: open = !open
        }
        Caption {
            id: backupDetails
            objectName: "backupDetails"
            visible: backupMore.open
            text: "백업에는 메모·할 일 내용과 앱 사용 기록이 포함되지 않습니다. ‘기본값으로’는 테마, 글꼴, 움직임 스타일, 바탕 화면 카드와 진행 중인 일을 되돌립니다."
        }
        Flow {
            Layout.fillWidth: true
            spacing: 8
            TouchButton {
                theme: settings.theme
                objectName: "exportCustomization"
                text: "내보내기"
                label: "현재 설정을 아래 칸에 내보내기"
                onClicked: { transfer.text = settings.theme.exportCustomization(false, settings.transferScope); transfer.forceActiveFocus(); transfer.selectAll(); }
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
                placeholderText: "백업 코드"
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
        TouchButton {
            objectName: "importCustomization"
            theme: settings.theme
            text: "가져와 적용"
            label: "붙여 넣은 설정 적용"
            enabled: transfer.text.trim() !== "" && !settings.theme.savingSettings
            accent: true
            onClicked: settings.applyWithUndo(
                () => settings.theme.importCustomization(transfer.text, "", settings.transferScope),
                "가져온 설정" + (settings.transferScope === "all" ? "" : " · " + settings.scopeName(settings.transferScope)),
                settings.transferScope === "all")
        }
        Rectangle {
            Layout.fillWidth: true
            Layout.topMargin: 8
            implicitHeight: 1
            color: settings.theme.stroke
        }
        ColumnLayout {
            objectName: "localRecoveryBackup"
            Layout.fillWidth: true
            spacing: 8
            visible: typeof settings.theme.createRecoveryBackup === "function"
            Caption {
                text: "로컬 복구 백업"
                Accessible.role: Accessible.Heading
            }
            Caption {
                text: "저장된 메모·할 일·타이머·설정과 앱 사용 기록이 포함될 수 있습니다. 로컬 설정 폴더에 보관하며 개인화 내보내기와 다릅니다. 작성 중인 초안은 먼저 저장하세요."
            }
            TouchButton {
                objectName: "createRecoveryBackup"
                theme: settings.theme
                Layout.fillWidth: true
                text: settings.theme.manualBackupState === "running" ? "백업 중…" : "저장된 작업 지금 백업"
                enabled: settings.theme.canCreateRecoveryBackup === true
                label: "저장된 작업의 로컬 복구 백업 만들기"
                onClicked: settings.theme.createRecoveryBackup()
            }
            Caption {
                objectName: "manualBackupStatus"
                visible: parent.visible && text !== ""
                text: {
                    const state = settings.theme.manualBackupState;
                    if (state === "running") return "저장된 설정 파일을 확인하고 복구 백업을 만드는 중입니다.";
                    if (settings.theme.settingsQuarantined === true) return "설정 파일 복구를 먼저 진행하세요.";
                    if (settings.theme.saveStatus === "failed" || typeof settings.theme.memoDraft === "string")
                        return "저장하지 못한 내용을 먼저 저장하세요.";
                    if (settings.theme.savingSettings === true || settings.theme.rescueBusy === true) return "저장 또는 복구 작업이 끝난 뒤 다시 시도하세요.";
                    if (state === "saved") return "복구 백업을 만들었습니다. 이후 변경 내용은 포함되지 않을 수 있습니다.";
                    if (state === "kept") return "기존 정상 백업을 보존했습니다. 현재 파일로 교체하지 않았습니다.";
                    if (state === "failed") return "복구 백업을 확인하지 못했습니다. 저장 공간과 설정 폴더를 확인하고 다시 시도하세요.";
                    return "";
                }
                Accessible.role: settings.theme.manualBackupState === "failed" ? Accessible.AlertMessage : Accessible.StaticText
            }
        }
        Rectangle {
            Layout.fillWidth: true
            Layout.topMargin: 8
            implicitHeight: 1
            color: settings.theme.stroke
            visible: typeof settings.theme.createRecoveryBackup === "function"
        }
        Caption { text: "꾸밈만 초기화" }
        TouchButton {
            objectName: "resetCustomization"
            theme: settings.theme
            text: settings.confirmReset ? "기본값으로 되돌리기 확인" : "기본값으로"
            label: text
            Accessible.description: "테마, 글꼴, 움직임 스타일, 바탕 화면 카드와 진행 중인 일을 기본값으로 되돌립니다."
            strong: true
            enabled: !settings.theme.savingSettings
            onClicked: {
                if (!settings.confirmReset) {
                    settings.confirmReset = true;
                    resetTimeout.restart();
                    return;
                }
                settings.confirmReset = false;
                resetTimeout.stop();
                settings.applyWithUndo(() => settings.theme.resetCustomization(), "기본값");
            }
        }
    }
}
