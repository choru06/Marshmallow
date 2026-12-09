pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "CivilDate.js" as CivilDate
import "ListSync.js" as ListSync
import "templates" as Templates

ColumnLayout {
    id: settings
    required property var theme
    readonly property var options: theme.editingOptions
    // Cards a screen could not fit whole (reported by the desktop board, never saved).
    readonly property var omitted: {
        const overflow = theme.widgetOverflow || {};
        const ids = [];
        for (const key of Object.keys(overflow))
            for (const id of overflow[key]) if (!ids.includes(id)) ids.push(id);
        return options.widgetOrder.filter(id => ids.includes(id));
    }
    readonly property var displayReports: theme.widgetLayouts || ({})
    readonly property var displayKeys: Object.keys(displayReports).sort()
    property string selectedDisplay: ""
    readonly property string activeDisplay: displayKeys.includes(selectedDisplay) ? selectedDisplay : displayKeys[0] || ""
    readonly property var measuredLayout: activeDisplay ? displayReports[activeDisplay] : null
    spacing: 16
    function cardName(id) {
        return id === "system" ? "기기 상태" : id === "shortcuts" ? "빠른 앱" : theme.widgetName(id);
    }
    // Preserve editors, input drafts and confirmations when the order changes.
    readonly property string orderKey: (options.widgetOrder || []).join("|")
    ListModel { id: widgetRowsModel }
    function syncRows() {
        if (!widgetRowsModel || !cardRows) return;
        ListSync.syncKeyed(widgetRowsModel, "widgetKey", options.widgetOrder || []);
        if (refocus) {
            const request = refocus;
            Qt.callLater(() => {
                if (!settings.visible || !settings.refocus || settings.refocus.id !== request.id) return;
                const item = cardRows.itemAt(settings.options.widgetOrder.indexOf(request.id));
                if (item) item.focusArrow(request);
            });
        }
    }
    onOrderKeyChanged: syncRows()
    Component.onCompleted: syncRows()
    // {id, offset} of a widget just moved from the keyboard, until its write settles.
    property var refocus: null
    function move(id, offset, fromKeyboard) {
        refocus = fromKeyboard ? {id: id, offset: offset} : null;
        theme.moveWidget(id, offset);
    }
    Connections {
        target: settings.theme
        ignoreUnknownSignals: true
        function onSettingsCommitted() { if (!settings.theme.savingSettings) Qt.callLater(() => settings.refocus = null); }
        function onOptionsSaveFailed() { Qt.callLater(() => settings.refocus = null); }
    }

    component Caption: Text {
        Layout.fillWidth: true
        textFormat: Text.PlainText
        wrapMode: Text.Wrap
        font.family: settings.theme.fontFamily
        font.pixelSize: settings.theme.typeScale.caption + 1
        color: settings.theme.secondary
    }
    component OptionField: TextField {
        id: field
        required property string optionKey
        property var normalize: value => value.trim()
        readonly property var normalizedText: normalize(text)
        property bool dirty: false
        property bool rejected: false
        property string draftBase: ""
        property var submittedValue: null
        property string saveError: ""
        readonly property bool submitting: submittedValue !== null
        readonly property var savedValue: settings.options[optionKey]
        readonly property bool conflicted: dirty && !submitting
            && String(savedValue) !== draftBase
        // A rejected, idle draft has never been submitted. A newer value
        // from undo/import/another screen should replace that stale error.
        // Do not discard a valid draft or a failed save, even out of focus.
        onSavedValueChanged: if (dirty && rejected && !activeFocus && !submitting && !saveError)
            discardDraft()
        readonly property string writeStatus: submitting ? "저장 중…"
            : conflicted ? "다른 곳에서 값이 바뀌었습니다. 현재 값을 불러온 뒤 수정하세요."
            : saveError

        Layout.fillWidth: true
        Layout.minimumHeight: 48
        implicitHeight: 48
        selectByMouse: true
        readOnly: settings.theme.settingsWritable === false || submitting
        Accessible.description: writeStatus
        color: settings.theme.ink
        placeholderTextColor: settings.theme.secondary
        selectionColor: settings.theme.berry
        selectedTextColor: settings.theme.paper
        font.family: settings.theme.fontFamily
        font.pixelSize: settings.theme.typeScale.control
        leftPadding: 12
        rightPadding: 12
        Binding on text {
            value: String(field.savedValue)
            when: !field.dirty
            restoreMode: Binding.RestoreNone
        }
        function discardDraft() {
            if (submitting) return;
            rejected = false;
            saveError = "";
            dirty = false;
        }
        function finishSubmission() {
            if (!submitting || settings.theme.optionsSaving === true) return;
            const requested = submittedValue;
            submittedValue = null;
            // An acknowledged older snapshot is not the final queued value.
            if (settings.theme[optionKey] === requested && settings.options[optionKey] === requested)
                discardDraft();
            else saveError = "저장하지 못했습니다. 입력을 확인하고 다시 시도하세요.";
        }
        function submitDraft() {
            if (!dirty || readOnly || inputMethodComposing || conflicted) return false;
            if (normalizedText === null) {
                rejected = true;
                return false;
            }
            rejected = false;
            saveError = "";
            submittedValue = normalizedText;
            if (settings.theme.setOption(optionKey, submittedValue) === false) {
                submittedValue = null;
                saveError = "저장하지 못했습니다. 입력을 확인하고 다시 시도하세요.";
                return false;
            }
            finishSubmission();
            return true;
        }
        onTextEdited: {
            if (!dirty) draftBase = String(settings.options[optionKey]);
            dirty = true;
            rejected = false;
            saveError = "";
        }
        onEditingFinished: submitDraft()
        Keys.onEscapePressed: event => {
            if (!inputMethodComposing && dirty && !submitting) {
                event.accepted = true;
                discardDraft();
            }
        }
        Connections {
            target: settings.theme
            ignoreUnknownSignals: true
            function onOptionsSaved(snapshot) {
                if (field.submitting) Qt.callLater(field.finishSubmission);
            }
            function onOptionsSaveFailed() {
                if (field.submitting) Qt.callLater(field.finishSubmission);
            }
        }
        background: Rectangle {
            radius: Math.min(14, settings.theme.radius)
            color: settings.theme.card
            border.width: field.activeFocus || field.rejected || field.conflicted || field.saveError ? 2 : 1
            border.color: field.activeFocus || field.rejected || field.conflicted || field.saveError ? settings.theme.berry : settings.theme.stroke
        }
    }

    component WriteStatus: ColumnLayout {
        id: status
        required property var field
        readonly property string text: field.writeStatus
        Layout.fillWidth: true
        visible: text !== ""
        spacing: 4
        Caption {
            text: status.text
            color: status.field.submitting ? settings.theme.secondary : settings.theme.berry
            Accessible.role: status.field.submitting ? Accessible.StaticText : Accessible.AlertMessage
        }
        TouchButton {
            objectName: status.field.objectName + "Reload"
            theme: settings.theme
            Layout.fillWidth: true
            visible: status.field.conflicted
            plain: true
            text: "현재 값 불러오기"
            label: "입력 초안을 버리고 현재 설정값 불러오기"
            onClicked: {
                const restoreFocus = activeFocus;
                status.field.discardDraft();
                if (restoreFocus) status.field.forceActiveFocus(Qt.TabFocusReason);
            }
        }
    }
    Component {
        id: ddayFields
        ColumnLayout {
            spacing: 4
            Caption { text: "디데이 이름" }
            OptionField {
                id: ddayTitleField
                objectName: "widgetDdayTitle"
                optionKey: "ddayTitle"
                Accessible.name: "디데이 이름"
                placeholderText: "목표일"
                maximumLength: 40
            }
            WriteStatus { field: ddayTitleField }
            Caption { text: "목표 날짜" }
            OptionField {
                id: dateField
                objectName: "widgetDdayDate"
                optionKey: "ddayDate"
                Accessible.name: "목표 날짜, 연도-월-일"
                placeholderText: "YYYY-MM-DD"
                maximumLength: 24
                font.features: ({"tnum": 1})
                normalize: value => {
                    if (!value.trim()) return "";
                    const date = CivilDate.parseInput(value);
                    return date ? CivilDate.formatIso(date) : null;
                }
            }
            WriteStatus { objectName: "widgetDdayDateWriteStatus"; field: dateField }
            Caption {
                visible: dateField.rejected
                text: "날짜를 연도-월-일로 입력해 주세요."
                color: settings.theme.berry
                Accessible.role: Accessible.AlertMessage
            }
        }
    }
    Component {
        id: habitFields
        ColumnLayout {
            id: habit
            spacing: 4
            readonly property int count: settings.options.habitCount
            readonly property string title: settings.options.habitTitle
            readonly property int goal: settings.options.habitGoal
            readonly property bool writable: settings.theme.settingsWritable !== false
            property var resetTarget: null
            property bool resetPending: false
            property string resetStatus: ""
            property bool resetFailed: false

            function targetMatches() {
                return !!resetTarget && writable && count > 0 && resetTarget.count === count
                    && resetTarget.title === title && resetTarget.goal === goal;
            }
            function checkConfirmation() {
                if (resetBar && resetBar.confirming && !targetMatches()) resetBar.cancelConfirmation();
            }
            onCountChanged: {
                checkConfirmation();
                if (!resetPending && !resetFailed && count > 0) resetStatus = "";
            }
            onTitleChanged: checkConfirmation()
            onGoalChanged: checkConfirmation()
            onWritableChanged: checkConfirmation()
            function askReset() {
                if (!writable || count <= 0 || resetPending) return;
                resetTarget = {count: count, title: title, goal: goal};
                resetBar.ask(resetButton);
            }
            function failReset() {
                resetPending = false;
                resetFailed = true;
                resetStatus = "횟수를 저장하지 못했습니다. 다시 시도하세요.";
                if (resetButton.enabled && (goalField.activeFocus || resetButton.activeFocus))
                    resetButton.forceActiveFocus(Qt.TabFocusReason);
            }
            function finishReset() {
                if (!resetPending || settings.theme.optionsSaving === true) return;
                resetPending = false;
                resetFailed = false;
                resetStatus = settings.theme.habitCount === 0 && count === 0
                    ? "횟수를 초기화했습니다." : "";
            }
            function resetCount() {
                if (!targetMatches()) { resetTarget = null; return; }
                resetTarget = null;
                resetPending = true;
                resetFailed = false;
                resetStatus = "저장 중…";
                if (settings.theme.setOption("habitCount", 0) === false) {
                    failReset();
                    return;
                }
                // The reset control becomes disabled at zero. Keep keyboard
                // focus in this section, not on a vanished action.
                if (count === 0 && (resetButton.activeFocus || !resetButton.enabled))
                    goalField.forceActiveFocus(Qt.TabFocusReason);
                finishReset();
            }
            Connections {
                target: settings.theme
                ignoreUnknownSignals: true
                function onOptionsSaved(snapshot) {
                    if (habit.resetPending) Qt.callLater(habit.finishReset);
                }
                function onOptionsSaveFailed() {
                    if (habit.resetPending) habit.failReset();
                }
            }
            Caption { text: "습관 이름" }
            OptionField {
                id: habitTitleField
                objectName: "widgetHabitTitle"
                optionKey: "habitTitle"
                Accessible.name: "습관 이름"
                placeholderText: "물 마시기"
                maximumLength: 40
            }
            WriteStatus { field: habitTitleField }
            Caption { text: "목표 횟수" }
            OptionField {
                id: goalField
                objectName: "widgetHabitGoal"
                optionKey: "habitGoal"
                Accessible.name: "목표 횟수, 1~99"
                inputMethodHints: Qt.ImhDigitsOnly
                maximumLength: 2
                font.features: ({"tnum": 1})
                normalize: value => {
                    const number = CivilDate.parseDays(value);
                    return number >= 1 && number <= 99 ? number : null;
                }
            }
            WriteStatus { field: goalField }
            Caption {
                visible: goalField.rejected
                text: "목표 횟수를 1~99 사이로 입력해 주세요."
                color: settings.theme.berry
                Accessible.role: Accessible.AlertMessage
            }
            Templates.InlineConfirmBar {
                id: resetBar
                objectName: "widgetHabitResetConfirmation"
                theme: settings.theme
                message: habit.resetTarget ? habit.resetTarget.count + "회를 0회로 초기화합니다. 이름과 목표는 유지합니다." : ""
                confirmText: "초기화"
                onConfirmed: habit.resetCount()
                onCanceled: habit.resetTarget = null
                TouchButton {
                    id: resetButton
                    objectName: "widgetHabitReset"
                    theme: settings.theme
                    Layout.fillWidth: true
                    plain: true
                    text: "횟수 초기화"
                    label: "습관 실천 횟수 초기화"
                    enabled: habit.writable && habit.count > 0 && !habit.resetPending
                    onClicked: habit.askReset()
                }
            }
            Caption {
                objectName: "widgetHabitResetStatus"
                visible: text !== ""
                text: habit.resetStatus
                color: habit.resetFailed ? settings.theme.berry : settings.theme.secondary
                Accessible.role: habit.resetFailed ? Accessible.AlertMessage : Accessible.StaticText
            }
        }
    }
    Group {
        theme: settings.theme
        ListRow {
            objectName: "desktopWidgetToggle"
            theme: settings.theme
            text: "바탕 화면 카드"
            Accessible.description: "끄면 바탕 화면에 카드를 놓지 않습니다"
            toggle: true
            current: settings.options.desktopWidget
            divider: false
            onClicked: settings.theme.toggleOption("desktopWidget")
        }
    }
    TouchButton {
        objectName: "enableClockCard"
        theme: settings.theme
        visible: settings.options.desktopWidget && settings.options.widgetEnabled.length === 0
        text: "시계 카드 켜기"
        accent: true
        onClicked: {
            settings.theme.toggleWidget("clock");
            const clock = cardRows.itemAt(settings.options.widgetOrder.indexOf("clock"));
            if (clock) clock.focusToggle();
        }
    }
    ColumnLayout {
        objectName: "widgetMeasuredLayout"
        Layout.fillWidth: true
        visible: settings.options.desktopWidget && settings.measuredLayout !== null
        spacing: 8
        Caption { text: "화면별 실제 배치"; Accessible.role: Accessible.Heading }
        ComboBox {
            id: displayChoice
            objectName: "widgetDisplayChoice"
            Layout.fillWidth: true
            Layout.minimumHeight: 48
            visible: settings.displayKeys.length > 1
            model: settings.displayKeys
            currentIndex: settings.displayKeys.indexOf(settings.activeDisplay)
            Accessible.name: "배치를 확인할 화면"
            font.family: settings.theme.fontFamily
            font.pixelSize: settings.theme.typeScale.control
            onActivated: index => settings.selectedDisplay = model[index]
            contentItem: Text {
                leftPadding: 12
                rightPadding: 30
                text: displayChoice.displayText
                textFormat: Text.PlainText
                elide: Text.ElideRight
                verticalAlignment: Text.AlignVCenter
                font: displayChoice.font
                color: settings.theme.ink
            }
            background: Rectangle {
                radius: Math.max(4,Math.min(14,settings.theme.radius))
                color: settings.theme.card
                border.width: displayChoice.activeFocus ? 2 : 1
                border.color: displayChoice.activeFocus ? settings.theme.berry : settings.theme.stroke
            }
        }
        Caption {
            objectName: "widgetMeasuredStatus"
            text: {
                const report = settings.measuredLayout;
                if (!report) return "";
                return settings.activeDisplay + " · 사용 가능 " + Math.round(report.width) + "×" + Math.round(report.height)
                    + " · " + report.columns + "열 · 카드 " + report.cards.length + "개"
                    + (report.autoCompact ? " · 자동 축소" : report.compact ? " · 작게" : "");
            }
        }
        Loader {
            Layout.fillWidth: true
            active: settings.measuredLayout !== null && settings.options.desktopWidget && settings.visible
            sourceComponent: WidgetLayoutMap {
                theme: settings.theme
                report: settings.measuredLayout
            }
        }
        Caption {
            objectName: "widgetMeasuredOmitted"
            visible: settings.measuredLayout !== null && settings.measuredLayout.omitted.length > 0
            text: visible ? "이 화면에 표시되지 않음: " + settings.measuredLayout.omitted.map(id => settings.cardName(id)).join(", ") : ""
            color: settings.theme.berry
        }
        Caption {
            text: settings.theme.optionsSaving === true ? "저장 중 · 현재 바탕 화면의 배치입니다."
                : "현재 측정된 좌표만 표시합니다. 개인 내용이나 실제 위젯은 불러오지 않습니다."
        }
    }
    Caption {
        visible: settings.options.desktopWidget && settings.measuredLayout === null
        text: "바탕 화면의 배치가 확인되면 화면별 미리보기가 나타납니다."
    }
    Caption { text: "카드와 순서"; Accessible.role: Accessible.Heading; enabled: settings.options.desktopWidget; opacity: enabled ? 1 : 0.48 }
    // The list, place, size, clock style and mascot only affect the desktop board.
    ColumnLayout {
        objectName: "widgetBoardChoices"
        Layout.fillWidth: true
        spacing: 8
        enabled: settings.options.desktopWidget
        Repeater {
            id: cardRows
            model: widgetRowsModel
            ColumnLayout {
                id: widgetRow
                required property string widgetKey
                readonly property string modelData: widgetKey
                required property int index
                function focusToggle() { cardToggle.forceActiveFocus(Qt.OtherFocusReason); }
                function focusArrow(request) {
                    if (!request || request.id !== modelData) return;
                    const preferred = request.offset < 0 ? upArrow : downArrow;
                    (preferred.enabled ? preferred : request.offset < 0 ? downArrow : upArrow).forceActiveFocus(Qt.TabFocusReason);
                }
                Layout.fillWidth: true
                spacing: 6
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 6
                    ListRow {
                        id: cardToggle
                        objectName: "widgetToggle_" + widgetRow.modelData
                        theme: settings.theme
                        Layout.fillWidth: true
                        text: settings.cardName(widgetRow.modelData)
                        toggle: true
                        current: settings.options.widgetEnabled.indexOf(widgetRow.modelData) >= 0
                        note: settings.omitted.includes(widgetRow.modelData) ? "자리 없음" : ""
                        divider: false
                        onClicked: settings.theme.toggleWidget(widgetRow.modelData)
                    }
                    TouchButton {
                        id: upArrow
                        theme: settings.theme
                        objectName: "widgetUp_" + widgetRow.modelData
                        text: "↑"
                        label: settings.cardName(widgetRow.modelData) + " 위로 이동"
                        Layout.preferredWidth: 48
                        implicitWidth: 48
                        enabled: widgetRow.index > 0
                        onClicked: settings.move(widgetRow.modelData, -1, activeFocus)
                    }
                    TouchButton {
                        id: downArrow
                        theme: settings.theme
                        objectName: "widgetDown_" + widgetRow.modelData
                        text: "↓"
                        label: settings.cardName(widgetRow.modelData) + " 아래로 이동"
                        Layout.preferredWidth: 48
                        implicitWidth: 48
                        enabled: widgetRow.index < settings.options.widgetOrder.length - 1
                        onClicked: settings.move(widgetRow.modelData, 1, activeFocus)
                    }
                }
                Loader {
                    Layout.fillWidth: true
                    visible: active
                    active: cardToggle.current && (widgetRow.modelData === "dday" || widgetRow.modelData === "habit")
                    sourceComponent: widgetRow.modelData === "dday" ? ddayFields : habitFields
                }
            }
        }
    }
    Caption {
        objectName: "widgetOverflowNote"
        visible: settings.options.desktopWidget && settings.omitted.length > 0
        text: "자리 부족: " + settings.omitted.map(id => settings.cardName(id)).join(", ")
            + " · 순서를 바꾸거나 일부를 끄세요"
        Accessible.description: "목록 아래쪽의 카드부터 빠집니다."
        color: settings.theme.berry
    }
    GridLayout {
        Layout.fillWidth: true
        columns: width >= 620 ? 2 : 1
        columnSpacing: 28
        rowSpacing: 16
        ColumnLayout {
            Layout.fillWidth: true
            Layout.preferredWidth: 1
            Layout.alignment: Qt.AlignTop
            spacing: 10
            ColumnLayout {
                objectName: "widgetBoardLayout"
                Layout.fillWidth: true
                spacing: 10
                enabled: settings.options.desktopWidget
                opacity: enabled ? 1 : 0.48
            Caption { text: "위치"; Accessible.role: Accessible.Heading }
            // Two short choices instead of four long ones: "오른쪽 위" and
            // "오른쪽 아래" were cut to "오른쪽…" in a half-width column.
            Segmented {
                objectName: "widgetPositionVertical"
                theme: settings.theme
                Layout.fillWidth: true
                label: "카드 세로 위치"
                options: [["top", "위"], ["bottom", "아래"]]
                current: settings.options.widgetPosition.split("-")[0]
                onChosen: value => settings.theme.setOption("widgetPosition", value + "-" + settings.options.widgetPosition.split("-")[1])
            }
            Segmented {
                objectName: "widgetPositionHorizontal"
                theme: settings.theme
                Layout.fillWidth: true
                label: "카드 가로 위치"
                options: [["left", "왼쪽"], ["right", "오른쪽"]]
                current: settings.options.widgetPosition.split("-")[1]
                onChosen: value => settings.theme.setOption("widgetPosition", settings.options.widgetPosition.split("-")[0] + "-" + value)
            }
            Caption { text: "카드 크기"; Accessible.role: Accessible.Heading }
            Segmented {
                theme: settings.theme
                Layout.fillWidth: true
                label: "카드 크기"
                options: [["compact", "작게"], ["comfortable", "여유롭게"]]
                current: settings.options.widgetSize
                onChosen: value => settings.theme.setOption("widgetSize", value)
            }
            Caption { text: "카드 너비"; Accessible.role: Accessible.Heading }
            Segmented {
                objectName: "widgetWidth"
                theme: settings.theme
                Layout.fillWidth: true
                label: "카드 너비"
                options: [["narrow","좁게"],["standard","기본"],["wide","넓게"]]
                current: settings.options.widgetWidth || "standard"
                onChosen: value => settings.theme.setOption("widgetWidth", value)
            }
            Caption { text: "카드 간격"; Accessible.role: Accessible.Heading }
            Segmented {
                objectName: "widgetSpacing"
                theme: settings.theme
                Layout.fillWidth: true
                label: "카드 간격"
                options: [["tight","촘촘"],["normal","기본"],["airy","여유"]]
                current: settings.options.widgetSpacing || "normal"
                onChosen: value => settings.theme.setOption("widgetSpacing", value)
            }
            Caption { text: "최대 열 수"; Accessible.role: Accessible.Heading }
            Segmented {
                objectName: "widgetColumnLimit"
                theme: settings.theme
                Layout.fillWidth: true
                label: "최대 열 수"
                options: [[0,"자동"],[1,"1"],[2,"2"],[3,"3"]]
                current: settings.options.widgetColumnLimit || 0
                onChosen: value => settings.theme.setOption("widgetColumnLimit", value)
            }
            Caption { text: "열의 시작 방향"; Accessible.role: Accessible.Heading }
            Segmented {
                objectName: "widgetFlow"
                theme: settings.theme
                Layout.fillWidth: true
                label: "열의 시작 방향"
                options: [["reading","왼쪽부터"],["edge","화면 끝부터"]]
                current: settings.options.widgetFlow || "reading"
                onChosen: value => settings.theme.setOption("widgetFlow", value)
            }
            Caption { text: "화면에 맞춰 열과 카드 크기를 줄입니다. 자리가 부족하면 뒤쪽 카드가 표시되지 않을 수 있습니다." }
            Caption { text: "시각 표시"; Accessible.role: Accessible.Heading }
            Segmented {
                theme: settings.theme
                Layout.fillWidth: true
                label: "시각 표시"
                options: [["24h", "24시간"], ["12h", "12시간"]]
                current: settings.options.widgetClockFormat
                onChosen: value => settings.theme.setOption("widgetClockFormat", value)
            }
            Group {
                theme: settings.theme
                ListRow {
                    objectName: "widgetMascotToggle"
                    theme: settings.theme
                    text: "마시멜로 표시"
                    toggle: true
                    current: settings.options.widgetShowMascot
                    divider: false
                    onClicked: settings.theme.toggleOption("widgetShowMascot")
                }
            }
            }
            Caption { text: "달력의 첫 요일"; Accessible.role: Accessible.Heading }
            Segmented {
                objectName: "calendarWeekStart"
                theme: settings.theme
                Layout.fillWidth: true
                label: "달력의 첫 요일"
                options: [["system", "시스템"], ["monday", "월요일"], ["sunday", "일요일"]]
                current: settings.options.calendarWeekStart
                onChosen: value => settings.theme.setOption("calendarWeekStart", value)
            }
            Group {
                theme: settings.theme
                ListRow {
                    objectName: "tasksShowCompleted"
                    theme: settings.theme
                    text: "완료한 할 일 표시"
                    toggle: true
                    current: settings.options.tasksShowCompleted
                    divider: false
                    onClicked: settings.theme.toggleOption("tasksShowCompleted")
                }
            }
        }
        ColumnLayout {
            Layout.fillWidth: true
            Layout.preferredWidth: 1
            Layout.alignment: Qt.AlignTop
            spacing: 10
            Caption { text: "타이머"; Accessible.role: Accessible.Heading }
            Group {
                theme: settings.theme
                AdjustRow {
                    theme: settings.theme
                    title: "집중 시간"
                    keyName: "focusMinutes"
                    value: settings.options.focusMinutes
                    minimum: 5
                    maximum: 120
                    increment: 5
                    unit: "분"
                    onSettled: amount => settings.theme.setOption("focusMinutes", amount)
                }
                AdjustRow {
                    theme: settings.theme
                    title: "쉬는 시간"
                    keyName: "breakMinutes"
                    value: settings.options.breakMinutes
                    minimum: 1
                    maximum: 30
                    increment: 1
                    unit: "분"
                    divider: false
                    onSettled: amount => settings.theme.setOption("breakMinutes", amount)
                }
            }
            Caption { text: "다음 타이머부터 적용" }
        }
    }
}
