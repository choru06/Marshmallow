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
    readonly property var startDate: CivilDate.parseIso(startField.text)
    readonly property var endDate: CivilDate.parseIso(endField.text)
    readonly property var difference: CivilDate.difference(startDate, endDate)
    readonly property bool weekdaysOnly: countingMode.currentIndex === 1
    readonly property var periodCount: weekdaysOnly ? CivilDate.weekdaysBetween(startDate, endDate) : difference
    readonly property var offset: CivilDate.parseDays(offsetField.text)
    readonly property var shiftedDate: weekdaysOnly ? CivilDate.addWeekdays(startDate, offset) : CivilDate.addDays(startDate, offset)
    signal copyRequested(string text)
    Component.onCompleted: scroller.objectName = "dateCalculatorScroll"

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
            border.width: parent.activeFocus ? 2 : 1
            border.color: parent.activeFocus ? calculator.theme.berry : calculator.theme.tint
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
            model: [{id: "calendar", label: "모든 날짜"}, {id: "weekdays", label: "평일만 · 월~금"}]
        }
        Caption {
            objectName: "dateWeekdayNotice"
            visible: calculator.weekdaysOnly
            text: "토·일은 제외하고 공휴일은 포함합니다.\n기간의 평일 수는 양 끝 날짜를 포함해 셉니다."
        }
        Heading { text: calculator.weekdaysOnly ? "기간에 포함된 평일" : "날짜 사이의 일수" }
        Caption { text: "날짜는 YYYY-MM-DD로 입력하세요. 0001년부터 9999년까지 계산합니다." }
        Heading { text: "기준 날짜" }
        RowLayout {
            Layout.fillWidth: true
            spacing: 8
            Input {
                id: startField
                objectName: "dateStart"
                text: CivilDate.formatIso(CivilDate.fromLocalDate(calculator.today))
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
            text: "기준 날짜를 확인해 주세요. 예: 2026-12-02"
            color: calculator.theme.berry
        }
        Heading { text: "비교 날짜" }
        RowLayout {
            Layout.fillWidth: true
            spacing: 8
            Input {
                id: endField
                objectName: "dateEnd"
                text: CivilDate.formatIso(CivilDate.addDays(CivilDate.fromLocalDate(calculator.today), 7))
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
            text: "비교 날짜를 확인해 주세요. 예: 2026-12-09"
            color: calculator.theme.berry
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
                    text: calculator.periodCount === null ? "날짜를 확인해 주세요"
                          : calculator.weekdaysOnly ? "평일 " + Math.abs(calculator.periodCount) + "일"
                              + (calculator.periodCount < 0 ? " · 역순" : "")
                          : calculator.difference === 0 ? "같은 날짜 · 0일"
                          : Math.abs(calculator.difference) + (calculator.difference > 0 ? "일 뒤" : "일 전")
                }
                Caption {
                    text: calculator.weekdaysOnly
                        ? "같은 평일은 1일, 같은 주말은 0일입니다. 비교 날짜가 이전이면 음수로 복사합니다."
                        : "같은 날짜는 0일입니다. 이전 날짜의 일수는 음수로 복사합니다."
                }
                TouchButton {
                    objectName: "dateCopyDifference"
                    theme: calculator.theme
                    Layout.fillWidth: true
                    text: calculator.weekdaysOnly ? "평일 수 복사" : "일수 복사"
                    label: calculator.periodCount === null ? text : text + ", " + calculator.periodCount
                    enabled: calculator.periodCount !== null
                    onClicked: calculator.copyRequested(String(calculator.periodCount))
                }
            }
        }
        Heading { Layout.topMargin: 8; text: calculator.weekdaysOnly ? "평일로 이동한 날짜" : "며칠 뒤·전 날짜" }
        Caption {
            text: calculator.weekdaysOnly
                ? "기준 날짜는 세지 않고 월~금만 더하거나 뺍니다. 0은 기준 날짜를 그대로 유지합니다."
                : "위 기준 날짜에서 더하거나 뺍니다. 음수는 이전 날짜입니다."
        }
        RowLayout {
            Layout.fillWidth: true
            spacing: 8
            Input {
                id: offsetField
                objectName: "dateOffset"
                text: "7"
                maximumLength: 9
                inputMethodHints: Qt.ImhFormattedNumbersOnly
                Accessible.name: calculator.weekdaysOnly ? "더하거나 뺄 평일 수" : "더하거나 뺄 일수"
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
            text: !calculator.startDate ? "기준 날짜를 먼저 확인해 주세요."
                : calculator.offset === null ? "일수는 부호를 포함한 정수로 입력해 주세요."
                : "계산 결과가 0001년부터 9999년까지의 범위를 벗어납니다."
            color: calculator.theme.berry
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
                    text: calculator.shiftedDate ? CivilDate.fullLabel(calculator.shiftedDate) : "날짜와 일수를 확인해 주세요"
                }
                Caption { text: CivilDate.formatIso(calculator.shiftedDate); visible: text.length > 0 }
                TouchButton {
                    objectName: "dateCopyResult"
                    theme: calculator.theme
                    Layout.fillWidth: true
                    text: "계산한 날짜 복사"
                    enabled: calculator.shiftedDate !== null
                    onClicked: calculator.copyRequested(CivilDate.formatIso(calculator.shiftedDate))
                }
            }
        }
    }
}
