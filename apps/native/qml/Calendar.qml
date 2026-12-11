import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Marshmallow.Kit 1.0

MallowWindow {
    id: root
    title: qsTr("마시멜로 캘린더")
    width: 1020
    height: 760
    minimumHeight: 560
    property string today: host.localToday()
    property string selectedDay: today
    property bool weekly: false
    // A clipped short month must not erase the user's intended day.
    property int preferredMonthDay: Number(today.slice(8, 10))
    readonly property string previousDay: stepTarget(-1)
    readonly property string nextDay: stepTarget(1)
    property bool steppingMonth: false
    onSelectedDayChanged: if (!steppingMonth) preferredMonthDay = Number(selectedDay.slice(8, 10))
    property var snapshot: ({days: [], events: [], label: ""})
    property var gridDays: []
    property string statusText: ""
    property string viewError: ""
    property string snapshotScope: ""
    readonly property string currentScope: JSON.stringify([selectedDay,weekly])
    readonly property bool viewReady: host.calendarAvailable && !viewError && snapshotScope === currentScope
    readonly property var displayedEvents: snapshotScope === currentScope ? snapshot.events : []
    readonly property string periodLabel: weekly && gridDays.length
        ? gridDays[0].iso + " ~ " + gridDays[gridDays.length-1].iso : selectedDay.slice(0,7)
    readonly property bool wide: width >= 800
    // Keep the date controls alive when only the selection or counts change.
    function sameGrid(previous, next) {
        if (previous.length !== next.length) return false
        for (let i = 0; i < next.length; ++i) {
            if (previous[i].iso !== next[i].iso) return false
        }
        return true
    }
    function refresh() {
        const result = host.calendarView(selectedDay, weekly)
        if (!result.ok) {
            // Civil dates do not depend on storage. Retain date controls
            // and only present an earlier agenda for its exact scope.
            viewError = result.error || qsTr("일정을 다시 읽지 못했습니다.")
            const dates = host.calendarDays(selectedDay, weekly)
            if (!sameGrid(gridDays, dates)) gridDays = dates
            return false
        }
        snapshot = result.value
        snapshotScope = currentScope
        if (!sameGrid(gridDays, snapshot.days)) gridDays = snapshot.days
        viewError = ""
        statusText = ""
        return true
    }
    function select(day) {
        if (!steppingMonth) preferredMonthDay = Number(day.slice(8, 10))
        if (day !== selectedDay) statusText = ""
        selectedDay = day
        return refresh()
    }
    function stepTarget(amount) {
        return weekly ? host.stepCalendar(selectedDay, amount, true)
                      : host.stepCalendarMonth(selectedDay, amount, preferredMonthDay)
    }
    function stepPeriod(amount) {
        if (weekly) {
            select(host.stepCalendar(selectedDay, amount, true))
            return
        }
        steppingMonth = true
        try {
            select(host.stepCalendarMonth(selectedDay, amount, preferredMonthDay))
        } finally {
            steppingMonth = false
        }
    }
    function focusDay(day) {
        if (selectedDay !== day) return
        const index = gridDays.findIndex(entry => entry.iso === day)
        const button = index >= 0 ? dateRepeater.itemAt(index) : null
        if (!button || !button.enabled) return
        button.forceActiveFocus(Qt.TabFocusReason)
        // In a narrow window some dates are outside the horizontal viewport.
        const view = calendarScroll.contentItem
        const point = button.mapToItem(view.contentItem, 0, 0)
        const left = view.originX, top = view.originY
        view.cancelFlick()
        view.contentX = Math.max(left, Math.min(left + Math.max(0, view.contentWidth - view.width),
            point.x < view.contentX ? point.x : point.x + button.width > view.contentX + view.width
                ? point.x + button.width - view.width : view.contentX))
        view.contentY = Math.max(top, Math.min(top + Math.max(0, view.contentHeight - view.height),
            point.y < view.contentY ? point.y : point.y + button.height > view.contentY + view.height
                ? point.y + button.height - view.height : view.contentY))
    }
    function navigateDay(day, event) {
        if ((event.modifiers & ~Qt.KeypadModifier) !== Qt.NoModifier) {
            event.accepted = false
            return
        }
        const amount = event.key === Qt.Key_Left ? -1 : event.key === Qt.Key_Right ? 1
            : event.key === Qt.Key_Up ? -7 : event.key === Qt.Key_Down ? 7 : 0
        if (!amount) return
        event.accepted = true
        const next = host.shiftCalendarDay(day, amount)
        if (next === day) return
        select(next)
        Qt.callLater(() => focusDay(next))
    }
    function changeView(value) {
        if (weekly !== value) {
            preferredMonthDay = Number(selectedDay.slice(8, 10))
            statusText = ""
        }
        weekly = value
        refresh()
    }
    Component.onCompleted: refresh()
    onActiveChanged: if (active) { today = host.localToday(); refresh() }
    Timer {
        interval: 60000
        running: root.visible
        repeat: true
        onTriggered: root.today = root.host.localToday()
    }
    onClosing: event => discardDraft.intercept(event)
    PlanningDiscardDialog {
        id: discardDraft
        parent: Overlay.overlay
        theme: root.theme
        ownerWindow: root
        editor: editor
    }
    CalendarEditor {
        id: editor
        parent: Overlay.overlay
        theme: root.theme
        host: root.host
        onSaved: day => { root.select(day); root.statusText = qsTr("일정을 저장했습니다.") }
        onRemoved: { root.refresh(); root.statusText = qsTr("일정을 삭제했습니다.") }
    }
    PlanningDateDialog {
        id: jumpDialog
        parent: Overlay.overlay
        theme: root.theme
        width: Math.min(380, parent.width - 24)
        title: qsTr("날짜로 이동")
        confirmationText: qsTr("이동")
        message: qsTr("날짜를 YYYY-MM-DD 형식으로 입력하세요.")
        fieldName: "calendarJumpDate"
        fieldLabel: qsTr("이동할 날짜")
        dateAccepted: root.host.validCalendarDay(dateText.trim())
        onAccepted: root.select(dateText.trim())
    }
    Dialog {
        id: quickDialog
        parent: Overlay.overlay
        title: qsTr("빠른 일정 추가")
        modal: true
        focus: true
        anchors.centerIn: parent
        width: Math.min(480, parent.width - 20)
        padding: 12
        closePolicy: quickInput.inputMethodComposing ? Popup.NoAutoClose : Popup.CloseOnEscape
        property var draft: null
        property string previewError: ""
        function parse() {
            draft = null
            if (quickInput.inputMethodComposing) return
            const response = root.host.previewQuickEvent(quickInput.text)
            draft = response.ok ? response.value : null
            previewError = response.ok ? "" : response.error
        }
        onOpened: { quickInput.clear(); draft = null; previewError = ""; quickInput.forceActiveFocus() }
        background: Rectangle { color: root.theme.card; radius: root.theme.radius; border.color: root.theme.tint }
        contentItem: ColumnLayout {
            MallowField {
                id: quickInput
                objectName: "calendarQuickInput"
                theme: root.theme
                Layout.fillWidth: true
                maximumLength: 256
                placeholderText: qsTr("다음 주 금요일 오후3시 회의")
                Accessible.name: qsTr("자연어 일정")
                onTextEdited: { quickDialog.draft = null; quickDialog.previewError = "" }
                onInputMethodComposingChanged: { quickDialog.draft = null; quickDialog.previewError = "" }
                onAccepted: quickDialog.parse()
            }
            MallowLabel {
                theme: root.theme
                Layout.fillWidth: true
                textFormat: Text.PlainText
                text: quickDialog.draft ? quickDialog.draft.day + " · " + (quickDialog.draft.allDay ? qsTr("종일") : quickDialog.draft.start + "–" + quickDialog.draft.end) + "\n" + quickDialog.draft.title
                    : quickDialog.previewError || qsTr("요일과 월/일은 오늘부터 가장 가까운 날짜, 이번/다음 주는 월요일 기준입니다. 예: 12월25일 휴일, 2027년1월2일 오후3시 회의, 내일 14:00-15:30 작업. 종료 생략 시 1시간, 자정 넘김 불가.")
            }
            RowLayout {
                Layout.fillWidth: true
                MallowButton { theme: root.theme; text: qsTr("취소"); Layout.fillWidth: true; onClicked: quickDialog.close() }
                MallowButton { theme: root.theme; objectName: "calendarQuickPreview"; text: qsTr("미리보기"); Layout.fillWidth: true; enabled: !!quickInput.text.trim() && !quickInput.inputMethodComposing; onClicked: quickDialog.parse() }
                MallowButton {
                    theme: root.theme
                    objectName: "calendarQuickContinue"
                    text: qsTr("편집")
                    primary: true
                    Layout.fillWidth: true
                    enabled: quickDialog.draft !== null && !quickInput.inputMethodComposing
                    onClicked: {
                        const draft = quickDialog.draft
                        quickDialog.close()
                        editor.createFromDraft(draft)
                    }
                }
            }
        }
    }
    Dialog {
        id: searchDialog
        parent: Overlay.overlay
        title: qsTr("일정 검색")
        modal: true
        focus: true
        anchors.centerIn: parent
        width: Math.min(620, parent.width - 16)
        height: Math.min(580, parent.height - 16)
        closePolicy: eventQuery.inputMethodComposing ? Popup.NoAutoClose : Popup.CloseOnEscape
        property var matches: []
        property string searchStatus: ""
        function run() {
            if (eventQuery.inputMethodComposing) return
            const response = root.host.searchCalendar(eventQuery.text)
            matches = response.ok ? response.value : []
            searchStatus = response.ok ? qsTr("%1개 원본 일정").arg(matches.length) : response.error
        }
        onOpened: { eventQuery.clear(); matches = []; searchStatus = ""; eventQuery.forceActiveFocus() }
        background: Rectangle { color: root.theme.card; radius: root.theme.radius; border.color: root.theme.tint }
        contentItem: ColumnLayout {
            MallowField {
                id: eventQuery
                objectName: "calendarSearchInput"
                theme: root.theme
                Layout.fillWidth: true
                maximumLength: 120
                placeholderText: qsTr("제목, 설명, 시작 날짜")
                Accessible.name: placeholderText
                onTextEdited: { searchDialog.matches = []; searchDialog.searchStatus = "" }
                onInputMethodComposingChanged: { searchDialog.matches = []; searchDialog.searchStatus = "" }
                onAccepted: searchDialog.run()
            }
            RowLayout {
                Layout.fillWidth: true
                MallowLabel { theme: root.theme; Layout.fillWidth: true; text: searchDialog.searchStatus || qsTr("반복 일정은 원본 한 건으로 표시합니다.") }
                MallowButton { theme: root.theme; text: qsTr("찾기"); enabled: !eventQuery.inputMethodComposing; onClicked: searchDialog.run() }
            }
            ListView {
                id: searchResults
                Layout.fillWidth: true
                Layout.fillHeight: true
                clip: true
                model: searchDialog.matches
                spacing: 4
                ScrollBar.vertical: ScrollBar {}
                delegate: MallowButton {
                    required property var modelData
                    theme: root.theme
                    width: searchResults.width
                    text: modelData.day + " · " + modelData.title
                    onClicked: {
                        const event = modelData
                        searchDialog.close()
                        root.select(event.day)
                        editor.edit(event, event.day)
                    }
                }
            }
            MallowButton { theme: root.theme; Layout.fillWidth: true; text: qsTr("닫기"); onClicked: searchDialog.close() }
        }
    }
    PlanningBackupDialog {
        id: backupDialog
        parent: Overlay.overlay
        theme: root.theme
        backup: root.host.planningBackup
        onRestored: root.refresh()
    }
    Shortcut {
        sequences: [StandardKey.Find]
        enabled: !backupDialog.visible && !editor.visible && !quickDialog.visible && !searchDialog.visible && !jumpDialog.visible
        onActivated: searchDialog.open()
    }
    Shortcut {
        sequences: [StandardKey.New]
        enabled: !backupDialog.visible && !editor.visible && !quickDialog.visible && !searchDialog.visible && !jumpDialog.visible && root.viewReady
        onActivated: editor.edit(null, root.selectedDay)
    }
    Shortcut {
        sequence: "F5"
        enabled: !backupDialog.visible && !editor.visible && !quickDialog.visible && !searchDialog.visible && !jumpDialog.visible
        onActivated: root.refresh()
    }
    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 10
        spacing: 6
        RowLayout {
            Layout.fillWidth: true
            MallowLabel {
                theme: root.theme
                heading: true
                text: qsTr("캘린더")
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                elide: Text.ElideRight
            }
            MallowButton {
                theme: root.theme
                objectName: "calendarBackup"
                text: qsTr("백업")
                enabled: root.host.calendarAvailable
                onClicked: backupDialog.open()
            }
            MallowButton {
                theme: root.theme
                objectName: "calendarToday"
                text: qsTr("오늘")
                onClicked: { root.today = root.host.localToday(); root.select(root.today) }
            }
            MallowButton {
                theme: root.theme
                objectName: "calendarNew"
                primary: true
                text: qsTr("새 일정")
                enabled: root.viewReady
                onClicked: editor.edit(null, root.selectedDay)
            }
        }
        RowLayout {
            Layout.fillWidth: true
            MallowButton {
                theme: root.theme
                objectName: "calendarPrevious"
                text: "‹"
                Accessible.name: root.weekly ? qsTr("이전 주") : qsTr("이전 달")
                enabled: root.previousDay !== root.selectedDay
                onClicked: root.stepPeriod(-1)
            }
            MallowButton {
                theme: root.theme
                objectName: "calendarPeriod"
                Layout.fillWidth: true
                text: root.weekly && !root.wide ? root.selectedDay : root.periodLabel
                Accessible.name: qsTr("현재 %1 · 날짜로 이동").arg(root.periodLabel)
                onClicked: {
                    jumpDialog.dateText = root.selectedDay
                    jumpDialog.open()
                }
            }
            MallowButton {
                theme: root.theme
                objectName: "calendarNext"
                text: "›"
                Accessible.name: root.weekly ? qsTr("다음 주") : qsTr("다음 달")
                enabled: root.nextDay !== root.selectedDay
                onClicked: root.stepPeriod(1)
            }
        }
        RowLayout {
            Layout.fillWidth: true
            MallowButton {
                theme: root.theme
                objectName: "calendarMonth"
                text: qsTr("월간")
                primary: !root.weekly
                Layout.fillWidth: true
                onClicked: root.changeView(false)
            }
            MallowButton {
                theme: root.theme
                objectName: "calendarWeek"
                text: qsTr("주간")
                primary: root.weekly
                Layout.fillWidth: true
                onClicked: root.changeView(true)
            }
            MallowButton {
                theme: root.theme
                objectName: "calendarRetryView"
                text: root.viewError ? qsTr("다시 읽기") : "↻"
                Accessible.name: qsTr("저장된 일정 다시 읽기")
                onClicked: root.refresh()
            }
        }
        RowLayout {
            Layout.fillWidth: true
            MallowButton { theme: root.theme; objectName: "calendarQuick"; text: qsTr("빠른 일정"); Layout.fillWidth: true; enabled: root.viewReady; onClicked: quickDialog.open() }
            MallowButton { theme: root.theme; objectName: "calendarSearch"; text: qsTr("검색"); Layout.fillWidth: true; enabled: root.host.calendarAvailable; onClicked: searchDialog.open() }
        }
        GridLayout {
            columns: root.wide ? 2 : 1
            columnSpacing: 10
            rowSpacing: 6
            Layout.fillWidth: true
            Layout.fillHeight: true
            ScrollView {
                id: calendarScroll
                objectName: "calendarGrid"
                Layout.fillWidth: true
                Layout.fillHeight: root.wide
                Layout.preferredWidth: root.wide ? 540 : -1
                Layout.preferredHeight: root.wide ? -1 : Math.min(calendarGrid.implicitHeight + 10, root.height * 0.47)
                Layout.minimumHeight: root.weekly ? 90 : 120
                clip: true
                contentWidth: Math.max(availableWidth, 7 * root.theme.target + 12)
                contentHeight: calendarGrid.implicitHeight
                ScrollBar.horizontal.policy: ScrollBar.AsNeeded
                ScrollBar.vertical.policy: ScrollBar.AsNeeded
                GridLayout {
                    id: calendarGrid
                    width: calendarScroll.contentWidth
                    columns: 7
                    columnSpacing: 2
                    rowSpacing: 2
                    Repeater {
                        model: [qsTr("월"), qsTr("화"), qsTr("수"), qsTr("목"), qsTr("금"), qsTr("토"), qsTr("일")]
                        MallowLabel {
                            required property string modelData
                            theme: root.theme
                            text: modelData
                            Layout.fillWidth: true
                            horizontalAlignment: Text.AlignHCenter
                        }
                    }
                    Repeater {
                        id: dateRepeater
                        model: root.gridDays
                        MallowButton {
                            id: dayButton
                            required property var modelData
                            required property int index
                            readonly property bool isToday: modelData.iso === root.today
                            readonly property var currentDay: {
                                const day = root.snapshot.days[index]
                                return day && day.iso === modelData.iso ? day : modelData
                            }
                            readonly property int eventCount: root.viewReady ? currentDay.count : -1
                            theme: root.theme
                            objectName: "calendarDay" + modelData.iso
                            Layout.fillWidth: true
                            Layout.preferredWidth: root.theme.target
                            Layout.preferredHeight: root.wide ? 64 : root.theme.target
                            enabled: modelData.allowed
                            padding: 4
                            primary: modelData.iso === root.selectedDay
                            text: modelData.number + (isToday ? " ·" : "")
                            Accessible.name: modelData.iso + (isToday ? qsTr(" · 오늘") : "")
                                + (primary ? qsTr(" · 선택됨") : "")
                                + (eventCount < 0 ? qsTr(" · 일정 수 확인 안 됨") : qsTr(" · 일정 %1개").arg(eventCount))
                            contentItem: ColumnLayout {
                                spacing: 0
                                Text {
                                    Layout.fillWidth: true
                                    text: dayButton.text
                                    horizontalAlignment: Text.AlignHCenter
                                    color: dayButton.currentDay.inMonth || root.weekly ? dayButton.contentInk : dayButton.secondaryContentInk
                                    font.pixelSize: root.theme.body
                                }
                                Text {
                                    Layout.fillWidth: true
                                    text: dayButton.eventCount < 0 && dayButton.modelData.allowed ? "—"
                                        : dayButton.eventCount > 0 ? qsTr("%1개").arg(dayButton.eventCount) : ""
                                    horizontalAlignment: Text.AlignHCenter
                                    color: dayButton.secondaryContentInk
                                    font.pixelSize: root.theme.caption
                                    elide: Text.ElideRight
                                }
                            }
                            Accessible.description: qsTr("방향키로 하루 또는 일주일 이동")
                            Keys.onLeftPressed: event => root.navigateDay(modelData.iso, event)
                            Keys.onRightPressed: event => root.navigateDay(modelData.iso, event)
                            Keys.onUpPressed: event => root.navigateDay(modelData.iso, event)
                            Keys.onDownPressed: event => root.navigateDay(modelData.iso, event)
                            onClicked: root.select(modelData.iso)
                        }
                    }
                }
            }
            ColumnLayout {
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.preferredWidth: root.wide ? 340 : -1
                Layout.minimumHeight: 90
                MallowLabel {
                    theme: root.theme
                    heading: true
                    text: root.weekly ? qsTr("선택한 주 일정") : root.selectedDay + qsTr(" 일정")
                    Layout.fillWidth: true
                }
                MallowLabel {
                    theme: root.theme
                    objectName: "calendarViewStatus"
                    text: root.viewError
                        ? [root.statusText, qsTr("일정 목록을 다시 읽지 못했습니다."),
                           root.displayedEvents.length ? qsTr("이전 목록 · 참고용") : "",
                           root.viewError].filter(value => value).join(" · ")
                        : !root.viewReady ? qsTr("일정 확인 중…")
                        : root.statusText || (root.displayedEvents.length ? qsTr("%1개 일정").arg(root.displayedEvents.length) + (root.snapshot.limited ? qsTr(" · 일부만 표시") : "") : qsTr("일정이 없습니다."))
                    textFormat: Text.PlainText
                    wrapMode: Text.WrapAtWordBoundaryOrAnywhere
                    Accessible.role: root.viewError ? Accessible.AlertMessage : Accessible.StaticText
                    Layout.fillWidth: true
                }
                ListView {
                    id: events
                    objectName: "calendarAgenda"
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    clip: true
                    spacing: 4
                    model: root.displayedEvents
                    ScrollBar.vertical: ScrollBar {}
                    delegate: MallowButton {
                        id: entry
                        required property var modelData
                        required property int index
                        theme: root.theme
                        objectName: "calendarEvent" + index
                        enabled: root.viewReady
                        width: events.width
                        height: Math.max(root.theme.target, 64)
                        text: modelData.title
                        Accessible.name: modelData.occurrenceDay + " · " + modelData.title + " · " + (modelData.allDay ? qsTr("종일") : modelData.start + "–" + modelData.end)
                        contentItem: ColumnLayout {
                            spacing: 2
                            Text {
                                text: entry.text
                                textFormat: Text.PlainText
                                font.bold: true
                                font.pixelSize: root.theme.body
                                color: entry.contentInk
                                elide: Text.ElideRight
                                Layout.fillWidth: true
                            }
                            Text {
                                text: (root.weekly ? entry.modelData.occurrenceDay + " · " : "")
                                      + (entry.modelData.allDay ? qsTr("종일") : entry.modelData.start + "–" + entry.modelData.end)
                                      + (entry.modelData.repeat !== "none" ? qsTr(" · 반복") : entry.modelData.endDay !== entry.modelData.day ? qsTr(" · 여러 날") : "")
                                color: entry.secondaryContentInk
                                font.pixelSize: root.theme.caption
                                elide: Text.ElideRight
                                Layout.fillWidth: true
                            }
                        }
                        onClicked: if (root.viewReady) editor.edit(modelData, root.selectedDay)
                    }
                }
            }
        }
    }
}
