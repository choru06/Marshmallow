// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "CivilDate.js" as CivilDate

Item {
    id: calculator
    required property var theme
    property date today: new Date()
    readonly property var startDate: CivilDate.parseIso(startField.text)
    readonly property var endDate: CivilDate.parseIso(endField.text)
    readonly property var difference: CivilDate.difference(startDate, endDate)
    readonly property var offset: CivilDate.parseDays(offsetField.text)
    readonly property var shiftedDate: CivilDate.addDays(startDate, offset)
    signal copyRequested(string text)
    implicitHeight: content.implicitHeight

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

    Flickable {
        id: scroll
        objectName: "dateCalculatorScroll"
        anchors.fill: parent
        contentWidth: width
        contentHeight: content.implicitHeight
        boundsBehavior: Flickable.StopAtBounds
        flickableDirection: Flickable.VerticalFlick
        clip: true
        ScrollIndicator.vertical: ScrollIndicator {}
        function reveal(item) {
            if (!item) return;
            let ancestor = item;
            while (ancestor && ancestor !== content) ancestor = ancestor.parent;
            if (!ancestor) return;
            const point = item.mapToItem(content, 0, 0);
            if (point.y < contentY) contentY = Math.max(0, point.y - 6);
            else if (point.y + item.height > contentY + height)
                contentY = Math.min(Math.max(0, contentHeight - height), point.y + item.height - height + 6);
        }
        Connections {
            target: calculator.Window.window
            function onActiveFocusItemChanged() { scroll.reveal(calculator.Window.window.activeFocusItem); }
        }
        ColumnLayout {
            id: content
            width: scroll.width
            spacing: 12
            Heading { text: "날짜 사이의 일수" }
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
                        text: calculator.difference === null ? "날짜를 확인해 주세요"
                              : calculator.difference === 0 ? "같은 날짜 · 0일"
                              : Math.abs(calculator.difference) + (calculator.difference > 0 ? "일 뒤" : "일 전")
                    }
                    Caption { text: "같은 날짜는 0일입니다. 이전 날짜의 일수는 음수로 복사합니다." }
                    TouchButton {
                        objectName: "dateCopyDifference"
                        theme: calculator.theme
                        Layout.fillWidth: true
                        text: "일수 복사"
                        label: calculator.difference === null ? "일수 복사" : "일수 " + calculator.difference + " 복사"
                        enabled: calculator.difference !== null
                        onClicked: calculator.copyRequested(String(calculator.difference))
                    }
                }
            }
            Heading { Layout.topMargin: 8; text: "며칠 뒤·전 날짜" }
            Caption { text: "위 기준 날짜에서 더하거나 뺍니다. 음수는 이전 날짜입니다." }
            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                Input {
                    id: offsetField
                    objectName: "dateOffset"
                    text: "7"
                    maximumLength: 9
                    inputMethodHints: Qt.ImhFormattedNumbersOnly
                    Accessible.name: "더하거나 뺄 일수"
                    Accessible.description: "음수는 이전 날짜, 정수만 입력"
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
}
