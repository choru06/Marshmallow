pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Quickshell
import "CivilDate.js" as CivilDate
import "CalendarGrid.js" as CalendarGrid
import "CalendarInteraction.js" as Interaction
import "templates" as Templates

// A local month calendar. Only the selected date joins the Tab order; arrow
// keys move by day/week and Page Up/Down move by month (Shift moves by year).
FocusScope {
    id: calendar
    required property var theme
    property date today: new Date()
    // The week starts as the system locale says (unless chosen in settings),
    // but names are Korean like every other date in the shell (the clock card
    // above, the top bar): a non-Korean system locale must not mix languages.
    property var locale: Qt.locale()
    property var textLocale: Qt.locale("ko_KR")
    property date selectedDate: dateAtNoon(today.getFullYear(), today.getMonth(), today.getDate())
    property bool followingToday: true
    // Retain the requested day across shorter months and non-leap years.
    // Only an explicit day selection (including Today) replaces the anchor.
    property int monthAnchorDay: 0
    property bool jumpOpen: false
    property bool jumpError: false
    readonly property int year: selectedDate.getFullYear()
    readonly property int month: selectedDate.getMonth()
    readonly property int firstWeekday: theme.calendarWeekStart === "monday" ? 1
        : theme.calendarWeekStart === "sunday" ? 0 : locale.firstDayOfWeek % 7
    readonly property date firstOfMonth: dateAtNoon(year, month, 1)
    readonly property var civilGrid: CalendarGrid.monthGrid(year, month + 1, firstWeekday)
    readonly property int leadingDays: civilGrid.leading
    readonly property date firstCell: dateAtNoon(year, month, 1 - leadingDays)
    readonly property int selectedIndex: CalendarGrid.selectionIndex(civilGrid, selectedCivil)
    readonly property alias gridViewport: dates
    readonly property bool mirroredDays: grid.effectiveLayoutDirection === Qt.RightToLeft
    readonly property var selectedCivil: CivilDate.fromLocalDate(selectedDate)
    readonly property string selectedIso: CivilDate.formatIso(selectedCivil)
    // One civil-day conversion per clock tick, not one in each of 42 cells.
    readonly property var todayCivil: CivilDate.fromLocalDate(today)
    readonly property string todayIso: CivilDate.formatIso(todayCivil)
    readonly property string relativeDay: CivilDate.relativeDayLabel(todayCivil, selectedCivil)
    property string copyMessage: ""
    readonly property bool browsing: !followingToday
    readonly property bool ddayAvailable: theme.settingsLoaded === true && typeof theme.setOption === "function"
    readonly property string savedDday: ddayAvailable && typeof theme.ddayDate === "string" ? theme.ddayDate : ""
    readonly property string goalTitle: ddayAvailable && typeof theme.ddayTitle === "string" ? theme.ddayTitle.trim() || "목표일" : "목표일"
    property var ddayTarget: null
    property string pendingDday: ""
    property string ddayMessage: ""
    readonly property bool canSetDday: visible && browsing && ddayAvailable && theme.settingsWritable === true
        && theme.optionsSaving !== true && !pendingDday && selectedIso !== "" && selectedIso !== savedDday
    function askDday() {
        if (!canSetDday) return false;
        ddayTarget = {next:selectedIso, previous:savedDday, title:goalTitle};
        ddayMessage = "";
        ddayBar.ask(ddayButton);
        return true;
    }
    function acceptDday() {
        const target = ddayTarget;
        ddayTarget = null;
        if (!canSetDday || !target || target.next !== selectedIso
                || target.previous !== savedDday || target.title !== goalTitle) return false;
        pendingDday = target.next;
        ddayMessage = "목표 날짜 저장 중…";
        if (!theme.setOption("ddayDate", target.next)) {
            pendingDday = "";
            ddayMessage = "목표 날짜를 저장하지 못했습니다.";
            return false;
        }
        Qt.callLater(calendar.settleDday);
        return true;
    }
    function settleDday() {
        if (!pendingDday || theme.optionsSaving === true) return;
        const expected = pendingDday;
        pendingDday = "";
        ddayMessage = savedDday === expected ? "디데이 설정됨 · " + expected : "목표 날짜를 저장하지 못했습니다. 다시 시도하세요.";
    }
    function cancelDday() {
        if (ddayBar && ddayBar.confirming) ddayBar.cancelConfirmation(false);
        ddayTarget = null;
    }
    onSelectedIsoChanged: cancelDday()
    onSavedDdayChanged: cancelDday()
    onGoalTitleChanged: cancelDday()
    onCanSetDdayChanged: if (!canSetDday) cancelDday()
    Connections {
        target: calendar.ddayAvailable ? calendar.theme : null
        ignoreUnknownSignals: true
        function onOptionsSaved(snapshot) { Qt.callLater(calendar.settleDday); }
        function onOptionsSaveFailed() { Qt.callLater(calendar.settleDday); }
        function onOptionsSavingChanged() { Qt.callLater(calendar.settleDday); }
    }
    // 7 × 44 px fits the control centre at 1280×800; wider panels stretch cells.
    // Narrow desktop cards may lower this so all seven days fit without scrolling.
    property int minimumCell: 44
    implicitHeight: layout.implicitHeight
    signal dateSelected(date value)

    Timer { id: copyReset; interval: 1800; onTriggered: calendar.copyMessage = "" }
    function copySelected() {
        if (!browsing || !selectedIso) return false;
        Quickshell.clipboardText = selectedIso;
        copyMessage = "복사함 · " + selectedIso;
        copyReset.restart();
        return true;
    }
    function dateAtNoon(year, month, day) {
        const result = new Date(0);
        result.setHours(12, 0, 0, 0);
        result.setFullYear(year, month, day);
        return result;
    }
    function sameDate(a, b) {
        return a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth() && a.getDate() === b.getDate();
    }
    function dateLabel(value) { return textLocale.toString(value, textLocale.dateFormat(Locale.LongFormat)); }
    function cellCivil(index) { return civilGrid.cells[index] || null; }
    function cellDate(index) { return CalendarGrid.localDate(cellCivil(index)); }
    function dayHasFocus() {
        if (!dayCells) return false;
        for (let index = 0; index < dayCells.count; index++) {
            const day = dayCells.itemAt(index);
            if (day && day.activeFocus) return true;
        }
        return false;
    }
    function revealSelected(focusDate) {
        if (!visible || !enabled || !dayCells || !dates || selectedIndex < 0) return;
        const day = dayCells.itemAt(selectedIndex);
        if (!day) return;
        // Positioners update in polish, including after a live mirror or
        // width change. Read the actual painted slot in content coordinates.
        grid.forceLayout();
        const left = day.mapToItem(dates.contentItem, 0, 0).x;
        const next = Interaction.reveal(dates.contentX, dates.originX,
            dates.contentWidth, dates.width, left, day.width);
        if (Math.abs(next - dates.contentX) > 0.001) {
            dates.cancelFlick();
            dates.contentX = next;
        }
        if (focusDate && day.enabled) day.forceActiveFocus(Qt.TabFocusReason);
    }
    function select(value, focusDate, anchorDay) {
        if (!(value instanceof Date) || !Number.isFinite(value.getTime()) || value.getFullYear() < 1 || value.getFullYear() > 9999) return false;
        monthAnchorDay = Number.isInteger(anchorDay) && anchorDay >= 1 && anchorDay <= 31 ? anchorDay : value.getDate();
        copyMessage = "";
        followingToday = false;
        selectedDate = dateAtNoon(value.getFullYear(), value.getMonth(), value.getDate());
        // The 42 date delegates are stable across month changes. Transfer
        // focus now, while the user's request still owns it. Defer only the
        // scroll correction so a subsequent Tab or text-field focus wins.
        if (focusDate === true) revealSelected(true);
        dateSelected(selectedDate);
        Qt.callLater(() => calendar.revealSelected(false));
        return true;
    }
    function openJump() {
        jumpError = false;
        jumpField.text = CivilDate.formatIso(CivilDate.fromLocalDate(selectedDate));
        jumpOpen = true;
        jumpField.forceActiveFocus(Qt.TabFocusReason);
        jumpField.selectAll();
    }
    function closeJump(restoreFocus) {
        jumpOpen = false;
        jumpError = false;
        if (restoreFocus && visible) monthButton.forceActiveFocus(Qt.TabFocusReason);
    }
    function applyJump() {
        if (!jumpOpen || jumpField.inputMethodComposing) return false;
        const parsed = CivilDate.parseInput(jumpField.text);
        if (parsed) {
            const target = CalendarGrid.localDate(parsed);
            // A civil date skipped by a historical local time-zone change
            // must not silently select the following day.
            if (target && select(target, true)) {
                closeJump(false);
                return true;
            }
        }
        jumpError = true;
        jumpField.forceActiveFocus(Qt.TabFocusReason);
        return false;
    }
    onVisibleChanged: if (!visible) {
        if (jumpOpen) closeJump(false);
        cancelDday();
    }
    function moveMonth(amount, focusDate) {
        if (!Number.isInteger(amount)) return false;
        const first = CivilDate.shiftDate({year: year, month: month + 1, day: 1}, amount, "month");
        if (!first) return false;
        const lastDay = CivilDate.daysInMonth(first.year, first.month);
        const anchor = monthAnchorDay || selectedDate.getDate();
        const desired = Math.min(anchor, lastDay);
        // Preserve the original anchor. If the local zone skipped the
        // desired day, find the nearest representable day in this month.
        for (let distance = 0; distance < lastDay; ++distance) {
            for (const day of distance ? [desired - distance, desired + distance] : [desired]) {
                if (day < 1 || day > lastDay) continue;
                const target = CalendarGrid.localDate({year: first.year, month: first.month, day: day});
                if (target) return select(target, focusDate, anchor);
            }
        }
        return false;
    }
    function showToday() {
        // The Today button disappears after selecting today. Return its
        // keyboard focus to the selected cell instead of losing the Tab stop.
        const focusDate = dayHasFocus() || !!(todayButton && todayButton.activeFocus);
        select(today, focusDate);
        followingToday = true;
    }
    function moveDay(amount) {
        if (!Number.isInteger(amount)) return false;
        let candidate = CivilDate.addDays(selectedCivil, amount);
        // A timezone can skip a whole civil day. Step over it instead of
        // getting stuck when a backwards arrow normalizes to the same date.
        for (let attempt = 0; candidate && attempt < 8; ++attempt) {
            const target = CalendarGrid.localDate(candidate);
            if (target) return select(target, true);
            if (amount === 0) return false;
            candidate = CivilDate.addDays(candidate, amount < 0 ? -1 : 1);
        }
        return false;
    }
    function handleDateKey(event) {
        // Ignore the keypad flag, but never consume unrelated shortcuts
        // from the enclosing sheet (e.g. Alt+Left or Ctrl+Shift+Home).
        const modifiers = event.modifiers & ~Qt.KeypadModifier;
        event.accepted = false;
        if (modifiers === Qt.ControlModifier) {
            if (event.key === Qt.Key_C && browsing) {
                event.accepted = true;
                if (!event.isAutoRepeat) copySelected();
            } else if (event.key === Qt.Key_Home || event.key === Qt.Key_End) {
                const day = event.key === Qt.Key_Home ? 1 : CivilDate.daysInMonth(year, month + 1);
                const target = CalendarGrid.localDate({year:year, month:month+1, day:day});
                if (target) select(target, true);
                event.accepted = true;
            }
            return;
        }
        if (modifiers === Qt.ShiftModifier) {
            if (event.key === Qt.Key_PageUp || event.key === Qt.Key_PageDown) {
                moveMonth(event.key === Qt.Key_PageUp ? -12 : 12, true);
                event.accepted = true;
            }
            return;
        }
        if (modifiers !== Qt.NoModifier) return;
        if (event.key === Qt.Key_Left) moveDay(Interaction.horizontalDelta(-1, mirroredDays));
        else if (event.key === Qt.Key_Right) moveDay(Interaction.horizontalDelta(1, mirroredDays));
        else if (event.key === Qt.Key_Up) moveDay(-7);
        else if (event.key === Qt.Key_Down) moveDay(7);
        else if (event.key === Qt.Key_Home) moveDay(-((selectedDate.getDay() - firstWeekday + 7) % 7));
        else if (event.key === Qt.Key_End) moveDay(6 - ((selectedDate.getDay() - firstWeekday + 7) % 7));
        else if (event.key === Qt.Key_PageUp) moveMonth(-1, true);
        else if (event.key === Qt.Key_PageDown) moveMonth(1, true);
        else return;
        event.accepted = true;
    }
    // The shared clock changes every minute, not just at midnight. Do not
    // emit a selection or pull a manually scrolled week back on every tick.
    onTodayChanged: if (followingToday && !sameDate(selectedDate, today)) showToday()
    onFirstWeekdayChanged: {
        const focusDate = dayHasFocus();
        Qt.callLater(() => calendar.revealSelected(focusDate && calendar.dayHasFocus()));
    }
    Component.onCompleted: Qt.callLater(() => calendar.revealSelected(false))

    ColumnLayout {
        id: layout
        width: calendar.width
        spacing: 8
        RowLayout {
            Layout.fillWidth: true
            spacing: 6
            TouchButton {
                objectName: "calendarPrevious"
                theme: calendar.theme
                Layout.preferredWidth: 48
                baseHeight: 48
                plain: true
                symbol: "go-previous"
                label: "이전 달"
                enabled: calendar.year > 1 || calendar.month > 0
                onClicked: calendar.moveMonth(-1, false)
            }
            TouchButton {
                id: monthButton
                objectName: "calendarMonth"
                theme: calendar.theme
                Layout.fillWidth: true
                Layout.preferredWidth: 1
                baseHeight: 48
                text: calendar.textLocale.toString(calendar.firstOfMonth, "yyyy · MMMM") + " ⌄"
                label: calendar.textLocale.toString(calendar.firstOfMonth, "yyyy · MMMM") + ", 날짜로 이동"
                Accessible.checkable: true
                Accessible.checked: calendar.jumpOpen
                accent: calendar.jumpOpen
                onClicked: calendar.jumpOpen ? calendar.closeJump(true) : calendar.openJump()
            }
            TouchButton {
                objectName: "calendarNext"
                theme: calendar.theme
                Layout.preferredWidth: 48
                baseHeight: 48
                plain: true
                symbol: "next"
                label: "다음 달"
                enabled: calendar.year < 9999 || calendar.month < 11
                onClicked: calendar.moveMonth(1, false)
            }
        }
        ColumnLayout {
            visible: calendar.jumpOpen
            Layout.fillWidth: true
            spacing: 6
            ToolField {
                id: jumpField
                objectName: "calendarJumpDate"
                theme: calendar.theme
                Layout.minimumWidth: 48
                maximumLength: 32
                label: "이동할 날짜, 연-월-일"
                placeholderText: "예: 2028-02-29"
                inputMethodHints: Qt.ImhDate
                onTextChanged: calendar.jumpError = false
                onAccepted: calendar.applyJump()
                Keys.onEscapePressed: event => {
                    if (!inputMethodComposing) {
                        event.accepted = true;
                        calendar.closeJump(true);
                    }
                }
            }
            Text {
                objectName: "calendarJumpError"
                Layout.fillWidth: true
                visible: calendar.jumpError
                text: "날짜를 확인하세요. 예: 2028-02-29"
                textFormat: Text.PlainText
                wrapMode: Text.Wrap
                color: calendar.theme.berry
                font.family: calendar.theme.fontFamily
                font.pixelSize: calendar.theme.typeScale.caption
                Accessible.role: Accessible.AlertMessage
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                TouchButton {
                    objectName: "calendarJumpCancel"
                    theme: calendar.theme
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    text: "취소"
                    plain: true
                    onClicked: calendar.closeJump(true)
                    Keys.onEscapePressed: event => { event.accepted = true; calendar.closeJump(true); }
                }
                TouchButton {
                    objectName: "calendarJumpApply"
                    theme: calendar.theme
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    text: "이동"
                    label: "입력한 날짜로 이동"
                    strong: true
                    enabled: !jumpField.inputMethodComposing
                    onClicked: calendar.applyJump()
                    Keys.onEscapePressed: event => { event.accepted = true; calendar.closeJump(true); }
                }
            }
        }
        Flickable {
            id: dates
            objectName: "calendarDates"
            Layout.fillWidth: true
            Layout.preferredHeight: 24 + 6 * 48 + (contentWidth > width ? 10 : 0)
            contentWidth: Math.max(7 * calendar.minimumCell, width)
            contentHeight: height
            clip: true
            activeFocusOnTab: true
            flickableDirection: Flickable.HorizontalFlick
            boundsBehavior: Flickable.StopAtBounds
            Accessible.name: "달력 날짜"
            Accessible.description: "방향키로 날짜 이동, Home과 End로 주의 처음과 끝, Ctrl+Home과 Ctrl+End로 월의 처음과 끝, Page Up과 Page Down으로 월 변경, Shift와 함께 누르면 연도 변경"
            onActiveFocusChanged: if (activeFocus) Qt.callLater(() => {
                if (dates.activeFocus) calendar.revealSelected(true);
            })
            Keys.onPressed: event => calendar.handleDateKey(event)
            onWidthChanged: Qt.callLater(() => calendar.revealSelected(false))
            ScrollBar.horizontal: ScrollBar { policy: ScrollBar.AsNeeded }
            Row {
                width: dates.contentWidth
                height: 24
                Repeater {
                    model: 7
                    Text {
                        required property int index
                        readonly property int weekday: (calendar.firstWeekday + index) % 7
                        width: dates.contentWidth / 7
                        height: 24
                        text: calendar.textLocale.standaloneDayName(weekday || 7, Locale.ShortFormat)
                        horizontalAlignment: Text.AlignHCenter
                        verticalAlignment: Text.AlignVCenter
                        elide: Text.ElideRight
                        color: calendar.theme.secondary
                        font.family: calendar.theme.fontFamily
                        font.pixelSize: calendar.theme.typeScale.caption
                    }
                }
            }
            Grid {
                id: grid
                y: 24
                width: dates.contentWidth
                onEffectiveLayoutDirectionChanged: Qt.callLater(() => calendar.revealSelected(false))
                columns: 7
                spacing: 0
                Repeater {
                    id: dayCells
                    model: 42
                    Button {
                        id: day
                        required property int index
                        readonly property var civil: calendar.cellCivil(index)
                        readonly property var value: calendar.cellDate(index)
                        readonly property string iso: CivilDate.formatIso(civil)
                        readonly property bool selected: iso !== "" && iso === calendar.selectedIso
                        readonly property bool currentDay: iso !== "" && iso === calendar.todayIso
                        readonly property bool goalDay: iso !== "" && iso === calendar.savedDday
                        readonly property bool inMonth: civil !== null && civil.month === calendar.month + 1
                        objectName: "calendarDay_" + index
                        width: dates.contentWidth / 7
                        height: 48
                        // The Flickable owns the grid's single Tab stop and
                        // forwards it here. Changing the selected day never
                        // removes Tab focus from a currently focused button.
                        focusPolicy: Qt.ClickFocus
                        enabled: value !== null
                        Accessible.ignored: civil === null
                        Accessible.role: Accessible.RadioButton
                        Accessible.name: (value ? calendar.dateLabel(value) : CivilDate.fullLabel(civil))
                            + (civil && !value ? ", 이 시간대에서 건너뛴 날짜" : "")
                            + (currentDay ? ", 오늘" : "") + (goalDay ? ", 디데이 " + calendar.goalTitle : "")
                        Accessible.checkable: true
                        Accessible.checked: selected
                        onClicked: calendar.select(value, true)
                        onActiveFocusChanged: if (activeFocus) Qt.callLater(() => calendar.revealSelected(false))
                        Keys.onPressed: event => calendar.handleDateKey(event)
                        background: Rectangle {
                            anchors.fill: parent
                            anchors.margins: 2
                            radius: Math.min(14, calendar.theme.radius)
                            color: day.selected ? calendar.theme.berry : day.down || day.visualFocus ? calendar.theme.pressed : "transparent"
                            border.width: day.visualFocus ? (calendar.theme.highContrast ? 3 : 2) : 0
                            border.color: day.selected ? calendar.theme.paper : calendar.theme.berry
                        }
                        // Today is a separate, fixed underline. It cannot be
                        // mistaken for either keyboard focus or selection.
                        Rectangle {
                            objectName: "calendarTodayMark_" + day.index
                            anchors.horizontalCenter: parent.horizontalCenter
                            anchors.bottom: parent.bottom
                            anchors.bottomMargin: 6
                            width: Math.min(14, parent.width / 3)
                            height: 3
                            radius: 1.5
                            visible: day.currentDay
                            color: day.selected ? calendar.theme.paper : calendar.theme.berry
                            Accessible.ignored: true
                        }
                        contentItem: Text {
                            text: day.civil ? day.civil.day : ""
                            horizontalAlignment: Text.AlignHCenter
                            verticalAlignment: Text.AlignVCenter
                            color: day.selected ? calendar.theme.paper : day.inMonth ? calendar.theme.ink : calendar.theme.secondary
                            // The contrast-checked secondary token is enough
                            // to distinguish adjacent months; don't dim it again.
                            opacity: 1
                            font.strikeout: day.civil !== null && !day.value
                            font.family: calendar.theme.fontFamily
                            font.pixelSize: calendar.theme.typeScale.control
                            font.weight: day.selected || day.currentDay ? Font.Bold : Font.Normal
                        }
                        Rectangle {
                            objectName: "calendarGoalDot_" + day.index
                            visible: day.goalDay
                            anchors.right: parent.right
                            anchors.top: parent.top
                            anchors.margins: 5
                            // A small sugar crystal, distinct from today's
                            // underline and the selection/focus surfaces.
                            width: 6
                            height: 6
                            radius: 1
                            rotation: 45
                            color: day.selected ? calendar.theme.paper : calendar.theme.berry
                            Accessible.ignored: true
                        }
                    }
                }
            }
        }
        Item {
            id: selectionRow
            objectName: "calendarSelectionRow"
            // Use a single bounded geometry plan instead of moving delegates
            // between transient GridLayout cells. Text rewraps independently
            // of vertical placement, and the buttons keep their identities.
            // A hidden child is excluded from ColumnLayout polish. Use its
            // known fill-width allocation, not its stale/zero actual width.
            readonly property var slots: Interaction.actionSlots(layout.width,todayButton.implicitWidth,
                copyButton.implicitWidth,calendar.theme.typeScale.control,8,LayoutMirroring.enabled)
            readonly property int columns: slots.columns
            readonly property bool narrow: columns < 3
            readonly property var rows: Interaction.actionRows(columns,selectionDetails.implicitHeight,
                todayButton.implicitHeight,copyButton.implicitHeight,4)
            visible: calendar.browsing
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            implicitHeight: rows.height
            ColumnLayout {
                id: selectionDetails
                x: selectionRow.slots.readingX
                y: selectionRow.rows.readingY
                width: selectionRow.slots.readingWidth
                height: implicitHeight
                spacing: 2
                Text {
                    objectName: "calendarSelectedDate"
                    Layout.fillWidth: true
                    text: calendar.dateLabel(calendar.selectedDate)
                    textFormat: Text.PlainText
                    wrapMode: Text.Wrap
                    color: calendar.theme.secondary
                    font.family: calendar.theme.fontFamily
                    font.pixelSize: calendar.theme.typeScale.caption + 1
                }
                Text {
                    objectName: "calendarRelativeDay"
                    Layout.fillWidth: true
                    text: calendar.relativeDay
                    textFormat: Text.PlainText
                    wrapMode: Text.Wrap
                    color: calendar.theme.ink
                    font.family: calendar.theme.fontFamily
                    font.pixelSize: calendar.theme.typeScale.caption + 1
                    font.weight: Font.DemiBold
                }
                Text {
                    objectName: "calendarIsoWeek"
                    Layout.fillWidth: true
                    text: "ISO 주차 · " + CivilDate.isoWeekLabel(calendar.selectedCivil)
                    textFormat: Text.PlainText
                    wrapMode: Text.Wrap
                    color: calendar.theme.secondary
                    font.family: calendar.theme.fontFamily
                    font.pixelSize: calendar.theme.typeScale.caption
                    Accessible.name: text + ", 월요일 시작 기준"
                }
                Text {
                    objectName: "calendarCopyStatus"
                    Layout.fillWidth: true
                    visible: text !== ""
                    text: calendar.copyMessage
                    textFormat: Text.PlainText
                    wrapMode: Text.Wrap
                    color: calendar.theme.secondary
                    font.family: calendar.theme.fontFamily
                    font.pixelSize: calendar.theme.typeScale.caption
                    Accessible.role: Accessible.StaticText
                }
            }
            TouchButton {
                id: todayButton
                objectName: "calendarToday"
                x: selectionRow.slots.todayX
                y: selectionRow.rows.todayY
                width: selectionRow.slots.todayWidth
                height: implicitHeight
                theme: calendar.theme
                baseHeight: 48
                plain: true
                text: "오늘"
                label: "오늘로 돌아가기"
                onClicked: calendar.showToday()
            }
            TouchButton {
                id: copyButton
                objectName: "calendarCopyDate"
                x: selectionRow.slots.copyX
                y: selectionRow.rows.copyY
                width: selectionRow.slots.copyWidth
                height: implicitHeight
                theme: calendar.theme
                baseHeight: 48
                plain: true
                text: "복사"
                label: calendar.selectedIso + " 날짜 복사 (Ctrl+C)"
                enabled: calendar.selectedIso !== ""
                onClicked: calendar.copySelected()
            }
        }
        Templates.InlineConfirmBar {
            id: ddayBar
            objectName: "calendarDdayConfirmation"
            theme: calendar.theme
            focusFallback: monthButton
            visible: calendar.browsing && calendar.ddayAvailable
            message: !calendar.ddayTarget ? "" : calendar.ddayTarget.previous
                ? calendar.ddayTarget.title + " 목표 날짜를 " + calendar.ddayTarget.previous + "에서 " + calendar.ddayTarget.next + "로 변경합니다."
                : calendar.ddayTarget.title + " 목표 날짜를 " + calendar.ddayTarget.next + "로 설정합니다."
            confirmText: "설정"
            onConfirmed: calendar.acceptDday()
            onCanceled: calendar.ddayTarget = null
            TouchButton {
                id: ddayButton
                objectName: "calendarSetDday"
                theme: calendar.theme
                Layout.fillWidth: true
                baseHeight: 48
                plain: true
                text: calendar.selectedIso === calendar.savedDday ? "디데이 목표일" : "디데이 날짜 설정"
                label: calendar.selectedIso + " " + text
                enabled: calendar.canSetDday
                onClicked: calendar.askDday()
            }
        }
        ToolLabel {
            objectName: "calendarDdayStatus"
            theme: calendar.theme
            visible: calendar.browsing && calendar.ddayAvailable && calendar.ddayMessage !== ""
            text: calendar.ddayMessage
            Layout.fillWidth: true
        }
    }
}
