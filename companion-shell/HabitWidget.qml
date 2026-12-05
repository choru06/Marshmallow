// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts

ColumnLayout {
    id: widget
    required property var theme
    readonly property int count: theme.editingOptions?.habitCount ?? theme.habitCount
    readonly property int goal: theme.editingOptions?.habitGoal ?? theme.habitGoal
    readonly property string title: (theme.editingOptions?.habitTitle ?? theme.habitTitle).trim() || "습관"
    signal resetRequested()
    readonly property int maximumCount: 99
    readonly property bool achieved: count >= goal
    readonly property bool writable: theme.settingsWritable !== false
    readonly property real progress: Math.min(1, count / goal)
    spacing: 8

    function changeCount(delta) {
        const next = Math.max(0, Math.min(maximumCount, count + delta));
        if (writable && next !== count) theme.setOption("habitCount", next);
    }

    RowLayout {
        Layout.fillWidth: true
        spacing: 8
        Text {
            Layout.fillWidth: true
            text: widget.title
            textFormat: Text.PlainText
            elide: Text.ElideRight
            color: widget.theme.ink
            font.family: widget.theme.fontFamily
            font.pixelSize: widget.theme.typeScale.control
            font.weight: Font.DemiBold
            font.variableAxes: widget.theme.fontAxes(Font.DemiBold)
        }
        Text {
            objectName: "widgetHabitAchieved"
            visible: widget.achieved
            text: "✓ 목표 달성"
            color: widget.theme.berry
            font.family: widget.theme.fontFamily
            font.pixelSize: widget.theme.typeScale.caption
        }
        // Open the existing settings confirmation, rather than expanding a
        // desktop card that may no longer fit on the current screen.
        TouchButton {
            objectName: "widgetHabitResetShortcut"
            theme: widget.theme
            Layout.preferredWidth: 48
            baseHeight: 48
            plain: true
            symbol: "restart"
            label: "습관 횟수 초기화 설정"
            enabled: widget.writable && widget.count > 0
            onClicked: widget.resetRequested()
        }
    }
    Rectangle {
        objectName: "widgetHabitProgress"
        Layout.fillWidth: true
        implicitHeight: 6
        radius: height / 2
        color: widget.theme.tint
        Accessible.role: Accessible.ProgressBar
        Accessible.name: "습관 진행률 " + Math.round(widget.progress * 100) + "%"
        Rectangle {
            width: parent.width * widget.progress
            height: parent.height
            radius: Math.min(width, height) / 2
            color: widget.theme.berry
        }
    }
    RowLayout {
        Layout.fillWidth: true
        spacing: 8
        Text {
            objectName: "widgetHabitCount"
            Layout.fillWidth: true
            text: widget.count + " / " + widget.goal
            elide: Text.ElideRight
            color: widget.theme.ink
            font.family: widget.theme.fontFamily
            font.pixelSize: widget.theme.typeScale.section
            font.weight: Font.Bold
            font.variableAxes: widget.theme.fontAxes(Font.Bold)
            font.features: ({"tnum": 1})
        }
        TouchButton {
            objectName: "widgetHabitMinus"
            theme: widget.theme
            Layout.preferredWidth: 48
            baseHeight: 48
            plain: true
            text: "−"
            label: "실천 횟수 빼기"
            enabled: widget.writable && widget.count > 0
            onClicked: widget.changeCount(-1)
        }
        TouchButton {
            objectName: "widgetHabitPlus"
            theme: widget.theme
            Layout.preferredWidth: 48
            baseHeight: 48
            accent: true
            text: "+"
            label: "실천 횟수 더하기"
            enabled: widget.writable && widget.count < widget.maximumCount
            onClicked: widget.changeCount(1)
        }
    }
}
