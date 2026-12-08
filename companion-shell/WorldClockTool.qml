// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "WorldClock.js" as WorldClock
import "CivilDate.js" as CivilDate
import "design.js" as Design

// Current time in chosen cities, or one typed time converted to each of them.
// The minute clock is bound from the shell; this page adds no timer.
ToolPage {
    id: tool
    required property var theme
    property date now: new Date()
    property string baseId: "seoul"
    property var selected: WorldClock.defaultSelection.slice()
    signal copyRequested(string text)

    readonly property bool dateTyped: dateField.text.trim() !== ""
    readonly property bool typed: timeField.text.trim() !== "" || dateTyped
    readonly property var typedMinutes: WorldClock.parseTime(timeField.text)
    readonly property var baseToday: WorldClock.localParts(baseId, now.getTime())
    readonly property var conversionDate: dateTyped ? CivilDate.parseInput(dateField.text) : baseToday
    readonly property bool dateValid: !!conversionDate && conversionDate.year >= 1900 && conversionDate.year <= 9998
    // Keep the explicit choice across minute ticks, not different input.
    property bool preferLater: false
    readonly property string conversionKey: typed && typedMinutes !== null && dateValid
        ? [baseId, conversionDate.year, conversionDate.month, conversionDate.day, typedMinutes].join(":") : ""
    onConversionKeyChanged: preferLater = false
    readonly property var conversion: typed && typedMinutes !== null && dateValid
        && !timeField.inputMethodComposing && !dateField.inputMethodComposing
        ? WorldClock.toUtc(baseId, conversionDate.year, conversionDate.month, conversionDate.day, typedMinutes, preferLater) : null
    readonly property bool repeatedTime: !!conversion && conversion.repeated === true
    readonly property bool valid: !timeField.inputMethodComposing && !dateField.inputMethodComposing
        && (typed ? conversion !== null : baseToday !== null)
    readonly property real instant: conversion ? conversion.utcMs : now.getTime()
    readonly property var shownIds: [baseId].concat(selected.filter(id => id !== baseId))
    readonly property var rows: valid ? WorldClock.rows(shownIds, baseId, instant, dateTyped) : []

    function toggle(id) {
        const next = selected.filter(other => other !== id);
        if (next.length === selected.length) next.push(id);
        // Keep the catalogue order so the list does not jump around.
        selected = WorldClock.cities.map(c => c.id).filter(other => next.indexOf(other) >= 0);
    }

    ToolChoice {
        id: baseChoice
        objectName: "worldBaseCity"
        theme: tool.theme
        label: "기준 도시"
        model: WorldClock.cities.map(c => ({id: c.id, label: c.name}))
        currentIndex: WorldClock.cities.findIndex(c => c.id === tool.baseId)
        onActivated: index => tool.baseId = WorldClock.cities[index].id
    }
    ToolField {
        id: dateField
        objectName: "worldDate"
        theme: tool.theme
        Layout.fillWidth: true
        label: "기준 도시 날짜, 비우면 오늘"
        placeholderText: "오늘 · 예: 2027-07-01"
        inputMethodHints: Qt.ImhPreferNumbers
        Accessible.description: "1900년부터 9998년까지, 연-월-일"
    }
    RowLayout {
        Layout.fillWidth: true
        spacing: 8
        ToolField {
            id: timeField
            objectName: "worldTime"
            theme: tool.theme
            label: tool.dateTyped ? "변환할 시각 (필수)" : "변환할 시각, 비우면 지금"
            maximumLength: 16
            placeholderText: tool.dateTyped ? "예: 14:30" : "지금 · 예: 14:30"
            inputMethodHints: Qt.ImhPreferNumbers
            Accessible.description: "선택한 기준 도시 날짜의 시각, 24시간 또는 오전·오후, 정오와 자정"
            background: Rectangle {
                radius: 14
                color: tool.theme.card
                border.color: timeField.activeFocus || !tool.valid ? tool.theme.berry : tool.theme.stroke
                border.width: timeField.activeFocus || !tool.valid ? 2 : 1
            }
        }
        TouchButton {
            objectName: "worldUseNow"
            theme: tool.theme
            text: "지금"
            label: "변환할 날짜와 시각 지우고 지금 시각 보기"
            enabled: tool.typed && !timeField.inputMethodComposing && !dateField.inputMethodComposing
            onClicked: { dateField.clear(); timeField.clear(); timeField.forceActiveFocus(); }
        }
    }
    ToolLabel {
        objectName: "worldTimeError"
        theme: tool.theme
        visible: !tool.valid
        text: dateField.inputMethodComposing || timeField.inputMethodComposing ? "입력 중…"
            : !tool.typed ? "현재 시각을 확인할 수 없습니다."
            : !tool.dateValid ? "날짜를 확인하세요. 예: 2027-07-01 (1900~9998년)"
            : tool.dateTyped && timeField.text.trim() === "" ? "선택한 날짜의 시각을 입력하세요."
            : "시각을 확인하세요. 예: 14:30, 오후 2시 반, 정오"
        color: tool.theme.berry
        Accessible.role: Accessible.AlertMessage
    }
    ToolLabel {
        objectName: "worldShiftNotice"
        theme: tool.theme
        visible: !!tool.conversion && tool.conversion.shifted
        text: "서머타임으로 건너뛴 시각이라 한 시간 뒤로 계산했습니다."
    }

    ToolLabel {
        objectName: "worldRepeatedNotice"
        theme: tool.theme
        visible: tool.repeatedTime
        text: "서머타임 종료로 같은 시각이 두 번 나타납니다. 어느 시각인지 선택하세요."
    }
    ToolChoice {
        objectName: "worldOccurrence"
        theme: tool.theme
        visible: tool.repeatedTime
        enabled: visible
        label: "반복 시각 선택"
        model: [{id: "earlier", label: "첫 번째 · 서머타임"},
                {id: "later", label: "두 번째 · 표준시"}]
        currentIndex: tool.preferLater ? 1 : 0
        onActivated: index => tool.preferLater = index === 1
    }

    Rectangle {
        Layout.fillWidth: true
        implicitHeight: resultContent.implicitHeight + 24
        radius: 20
        color: tool.theme.card
        ColumnLayout {
            id: resultContent
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.top: parent.top
            anchors.margins: 12
            spacing: 4
            ToolLabel {
                theme: tool.theme
                heading: true
                objectName: "worldHeading"
                text: !tool.valid ? "날짜와 시각을 확인하세요"
                    : !tool.typed ? "지금"
                    : WorldClock.city(tool.baseId).name + " "
                        + (tool.dateTyped ? CivilDate.formatIso(WorldClock.localParts(tool.baseId, tool.instant)) : "오늘")
                        + " " + WorldClock.formatTime(WorldClock.localParts(tool.baseId, tool.instant)) + " 기준"
                        + (tool.repeatedTime ? " · " + WorldClock.formatOffset(WorldClock.offsetAt(tool.baseId, tool.instant)) : "")
                Accessible.role: Accessible.Heading
            }
            Repeater {
                model: tool.rows
                RowLayout {
                    id: row
                    required property var modelData
                    objectName: "worldRow_" + modelData.id
                    Layout.fillWidth: true
                    Layout.minimumHeight: 48
                    spacing: 8
                    Accessible.role: Accessible.StaticText
                    Accessible.name: modelData.name + " " + modelData.date + " " + modelData.time + ", " + modelData.difference
                        + (modelData.day !== "같은 날" ? ", " + modelData.day : "") + ", " + modelData.offset
                        + (modelData.summer ? ", 서머타임" : "")
                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 0
                        ToolLabel { theme: tool.theme; heading: true; text: row.modelData.name; Accessible.ignored: true }
                        ToolLabel {
                            theme: tool.theme
                            font.pixelSize: tool.theme.typeScale.caption
                            text: row.modelData.date + " · " + row.modelData.difference
                                + (row.modelData.day !== "같은 날" ? " · " + row.modelData.day : "")
                                + " · " + row.modelData.offset + (row.modelData.summer ? " · 서머타임" : "")
                            Accessible.ignored: true
                        }
                    }
                    Text {
                        objectName: "worldTime_" + row.modelData.id
                        text: row.modelData.time
                        textFormat: Text.PlainText
                        color: tool.theme.ink
                        font.family: tool.theme.fontFamily
                        font.variableAxes: tool.theme.fontAxes(Font.Bold)
                        font.weight: Font.Bold
                        font.pixelSize: tool.theme.typeScale.section ?? Design.typeScale.section
                        font.features: ({"tnum": 1})
                        Accessible.ignored: true
                    }
                }
            }
            TouchButton {
                objectName: "worldCopy"
                theme: tool.theme
                Layout.fillWidth: true
                Layout.topMargin: 8
                text: "복사"
                label: "도시별 시각 복사"
                enabled: tool.rows.length > 0
                onClicked: {
                    const summary = WorldClock.summary(tool.rows);
                    tool.copyRequested(tool.repeatedTime
                        ? "기준 시각: " + WorldClock.formatOffset(WorldClock.offsetAt(tool.baseId, tool.instant)) + "\n" + summary
                        : summary);
                }
            }
        }
    }

    ToolLabel { theme: tool.theme; heading: true; Layout.topMargin: 8; text: "도시"; Accessible.role: Accessible.Heading }
    Flow {
        Layout.fillWidth: true
        spacing: 8
        Repeater {
            model: WorldClock.cities
            TouchButton {
                id: cityChip
                required property var modelData
                readonly property bool isBase: modelData.id === tool.baseId
                objectName: "worldCity_" + modelData.id
                theme: tool.theme
                text: modelData.name
                accent: isBase || tool.selected.indexOf(modelData.id) >= 0
                // The base city is always listed; choose another base first.
                enabled: !isBase
                label: modelData.name + (isBase ? ", 기준 도시" : "")
                Accessible.checkable: true
                Accessible.checked: accent
                onClicked: tool.toggle(modelData.id)
            }
        }
    }
    ToolLabel {
        objectName: "worldRuleNotice"
        theme: tool.theme
        font.pixelSize: tool.theme.typeScale.caption
        text: "서머타임은 현재 규칙으로 계산합니다. 규칙이 다른 해는 실제와 다를 수 있습니다."
    }
}
