// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "CivilDate.js" as CivilDate

ToolPage {
    id: calculator
    required property var theme
    property date today: new Date()
    readonly property var startDate: CivilDate.parseInput(startField.text)
    readonly property var endDate: CivilDate.parseInput(endField.text)
    readonly property var difference: CivilDate.difference(startDate, endDate)
    readonly property bool weekdaysOnly: countingMode.currentValue === "weekdays"
    readonly property bool inclusivePeriod: countingMode.currentValue === "inclusive"
    readonly property var periodCount: weekdaysOnly ? CivilDate.weekdaysBetween(startDate, endDate)
        : inclusivePeriod ? CivilDate.calendarDaysBetween(startDate, endDate) : difference
    readonly property var offset: CivilDate.parseDays(offsetField.text)
    readonly property string offsetUnit: weekdaysOnly ? "weekday" : (offsetUnitChoice.currentValue || "day")
    readonly property string offsetLabel: ({day: "일", weekday: "평일", week: "주", month: "개월", year: "년"})[offsetUnit] || "일"
    readonly property var shiftedDate: CivilDate.shiftDate(startDate, offset, offsetUnit)
    readonly property bool clampedDay: !!shiftedDate && !!startDate
        && (offsetUnit === "month" || offsetUnit === "year") && shiftedDate.day !== startDate.day
    readonly property string shiftedIso: CivilDate.formatIso(shiftedDate)
    readonly property bool canUseShifted: shiftedIso !== "" && visible && enabled
        && !startField.inputMethodComposing && !endField.inputMethodComposing && !offsetField.inputMethodComposing
    signal copyRequested(string text)
    function useShiftedAsComparison() {
        if (!canUseShifted) return false;
        endField.text = shiftedIso;
        // The next relevant action is the period result, not another text
        // edit. Reuse ToolPage's focus scrolling without opening an IME.
        differenceCopy.forceActiveFocus(Qt.TabFocusReason);
        return true;
    }
    // The fields start at today and today + 7 once. They never follow the
    // clock afterwards: a minute tick must not overwrite a typed date.
    // "오늘" is the explicit way to move the start date to the current day.
    Component.onCompleted: {
        scroller.objectName = "dateCalculatorScroll";
        const start = CivilDate.fromLocalDate(today);
        startField.text = CivilDate.formatIso(start);
        endField.text = CivilDate.formatIso(CivilDate.addDays(start, 7));
    }

    component Caption: Text {
        Layout.fillWidth: true
        color: calculator.theme.secondary
        wrapMode: Text.Wrap
        font.family: calculator.theme.fontFamily
        font.pixelSize: calculator.theme.typeScale.caption
    }
    component Heading: Text {
        Layout.fillWidth: true
        color: calculator.theme.ink
        wrapMode: Text.Wrap
        font.family: calculator.theme.fontFamily
        font.variableAxes: calculator.theme.fontAxes(Font.Bold)
        font.weight: Font.Bold
        font.pixelSize: calculator.theme.typeScale.body
        Accessible.role: Accessible.Heading
    }
    component Input: TextField {
        // Mark the field that holds the mistake, not only the caption below.
        property bool invalid: false
        Layout.fillWidth: true
        Layout.preferredHeight: 50
        leftPadding: 12
        rightPadding: 12
        selectByMouse: true
        color: calculator.theme.ink
        placeholderTextColor: calculator.theme.secondary
        selectionColor: calculator.theme.tint
        selectedTextColor: calculator.theme.ink
        font.family: calculator.theme.fontFamily
        font.variableAxes: calculator.theme.fontAxes(Font.Normal)
        font.pixelSize: calculator.theme.typeScale.body
        maximumLength: 32
        background: Rectangle {
            color: calculator.theme.card
            radius: 14
            border.width: parent.activeFocus || parent.invalid ? 2 : 1
            border.color: parent.activeFocus || parent.invalid ? calculator.theme.berry : calculator.theme.stroke
        }
        // Accept "2026.12.3" while typing; show the canonical form once done.
        onEditingFinished: {
            const parsed = CivilDate.parseInput(text);
            if (parsed && CivilDate.formatIso(parsed) !== text) text = CivilDate.formatIso(parsed);
        }
    }

    ColumnLayout {
        id: content
        Layout.fillWidth: true
        spacing: 12
        ToolChoice {
            id: countingMode
            objectName: "dateCountingMode"
            theme: calculator.theme
            label: "날짜 계산 방식"
            model: [{id: "calendar", label: "날짜 차이"}, {id: "weekdays", label: "평일만 · 월~금"},
                    {id: "inclusive", label: "기간 · 양 끝 포함"}]
        }
        Caption {
            objectName: "dateWeekdayNotice"
            visible: calculator.weekdaysOnly
            text: "토·일만 뺍니다. 공휴일은 포함하고, 양 끝 날짜도 셉니다."
        }
        Caption {
            objectName: "dateInclusiveNotice"
            visible: calculator.inclusivePeriod
            text: "시작일과 종료일을 모두 셉니다."
        }
        Caption { text: "기준 날짜" }
        RowLayout {
            Layout.fillWidth: true
            spacing: 8
            Input {
                id: startField
                objectName: "dateStart"
                invalid: !calculator.startDate
                placeholderText: "2026-12-02"
                inputMethodHints: Qt.ImhDate
                Accessible.name: "기준 날짜, 연-월-일"
                Accessible.description: "예: 2026-12-02"
            }
            TouchButton {
                objectName: "dateUseToday"
                theme: calculator.theme
                text: "오늘"
                label: "기준 날짜를 오늘로"
                onClicked: startField.text = CivilDate.formatIso(CivilDate.fromLocalDate(calculator.today))
            }
        }
        Caption {
            objectName: "dateStartError"
            visible: !calculator.startDate
            text: "날짜를 확인하세요. 예: 2026-12-02"
            color: calculator.theme.berry
            Accessible.role: Accessible.AlertMessage
        }
        Caption { text: "비교 날짜" }
        RowLayout {
            Layout.fillWidth: true
            spacing: 8
            Input {
                id: endField
                objectName: "dateEnd"
                invalid: !calculator.endDate
                placeholderText: "2026-12-09"
                inputMethodHints: Qt.ImhDate
                Accessible.name: "비교 날짜, 연-월-일"
                Accessible.description: "예: 2026-12-09"
            }
            TouchButton {
                objectName: "dateSwap"
                theme: calculator.theme
                text: "교환"
                label: "기준 날짜와 비교 날짜 교환"
                onClicked: {
                    const previous = startField.text;
                    startField.text = endField.text;
                    endField.text = previous;
                }
            }
        }
        Caption {
            objectName: "dateEndError"
            visible: !calculator.endDate
            text: "날짜를 확인하세요. 예: 2026-12-09"
            color: calculator.theme.berry
            Accessible.role: Accessible.AlertMessage
        }
        Rectangle {
            Layout.fillWidth: true
            implicitHeight: differenceContent.implicitHeight + 24
            radius: 16
            color: calculator.theme.card
            ColumnLayout {
                id: differenceContent
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.top: parent.top
                anchors.margins: 12
                spacing: 8
                Heading {
                    objectName: "dateDifferenceResult"
                    font.pixelSize: 24
                    text: calculator.periodCount === null ? "날짜를 확인하세요"
                          : calculator.weekdaysOnly ? "평일 " + Math.abs(calculator.periodCount) + "일"
                              + (calculator.periodCount < 0 ? " · 역순" : "")
                          : calculator.inclusivePeriod ? "기간 " + Math.abs(calculator.periodCount) + "일"
                              + (calculator.periodCount < 0 ? " · 역순" : "")
                          : calculator.difference === 0 ? "같은 날짜 · 0일"
                          : Math.abs(calculator.difference) + (calculator.difference > 0 ? "일 뒤" : "일 전")
                }
                TouchButton {
                    id: differenceCopy
                    objectName: "dateCopyDifference"
                    theme: calculator.theme
                    Layout.fillWidth: true
                    text: calculator.weekdaysOnly ? "평일 수 복사"
                        : calculator.inclusivePeriod ? "기간 일수 복사" : "일수 복사"
                    label: calculator.periodCount === null ? text : text + ", " + calculator.periodCount
                    enabled: calculator.periodCount !== null
                    onClicked: calculator.copyRequested(String(calculator.periodCount))
                }
            }
        }
        Heading { Layout.topMargin: 8; text: calculator.weekdaysOnly ? "기준 날짜에서 평일 더하기" : "기준 날짜에서 더하기" }
        ToolChoice {
            id: offsetUnitChoice
            objectName: "dateOffsetUnit"
            theme: calculator.theme
            label: "날짜 이동 단위"
            visible: !calculator.weekdaysOnly
            model: [{id: "day", label: "일"}, {id: "week", label: "주 · 7일"},
                    {id: "month", label: "개월"}, {id: "year", label: "년"}]
        }
        RowLayout {
            Layout.fillWidth: true
            spacing: 8
            Input {
                id: offsetField
                objectName: "dateOffset"
                invalid: calculator.offset === null
                text: "7"
                maximumLength: 9
                inputMethodHints: Qt.ImhFormattedNumbersOnly
                Accessible.name: calculator.weekdaysOnly ? "더하거나 뺄 평일 수" : "더하거나 뺄 " + calculator.offsetLabel + " 수"
                Accessible.description: calculator.weekdaysOnly ? "기준 날짜 제외, 월요일부터 금요일까지 정수 일수" : "음수는 이전 날짜, 정수만 입력"
            }
            TouchButton {
                objectName: "dateReverseOffset"
                theme: calculator.theme
                text: "±"
                label: "날짜 이동 방향 바꾸기"
                enabled: calculator.offset !== null && calculator.offset !== 0
                onClicked: offsetField.text = String(-calculator.offset)
            }
        }
        Caption {
            objectName: "dateOffsetError"
            visible: !calculator.shiftedDate
            text: !calculator.startDate ? "기준 날짜를 먼저 확인하세요."
                : calculator.offset === null ? calculator.offsetLabel + " 단위는 정수로 입력하세요. 빼려면 -를 붙이세요."
                : "0001년~9999년 범위를 벗어납니다."
            color: calculator.theme.berry
            Accessible.role: Accessible.AlertMessage
        }
        Rectangle {
            Layout.fillWidth: true
            implicitHeight: shiftedContent.implicitHeight + 24
            radius: 16
            color: calculator.theme.card
            ColumnLayout {
                id: shiftedContent
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.top: parent.top
                anchors.margins: 12
                spacing: 8
                Heading {
                    objectName: "dateOffsetResult"
                    font.pixelSize: 24
                    text: calculator.shiftedDate ? CivilDate.fullLabel(calculator.shiftedDate) : "날짜와 일수를 확인하세요"
                }
                Caption {
                    objectName: "dateClampNotice"
                    visible: calculator.clampedDay
                    text: "해당 월에 " + (calculator.startDate ? calculator.startDate.day : 0) + "일이 없어 마지막 날짜로 계산했습니다."
                }
                TouchButton {
                    objectName: "dateCopyResult"
                    theme: calculator.theme
                    Layout.fillWidth: true
                    text: "날짜 복사"
                    enabled: calculator.shiftedDate !== null
                    onClicked: calculator.copyRequested(calculator.shiftedIso)
                }
                TouchButton {
                    objectName: "dateUseShifted"
                    theme: calculator.theme
                    Layout.fillWidth: true
                    plain: true
                    text: "비교 날짜로 적용"
                    label: calculator.shiftedIso ? calculator.shiftedIso + " 비교 날짜로 적용" : text
                    enabled: calculator.canUseShifted
                    onClicked: calculator.useShiftedAsComparison()
                }
            }
        }
    }
}
