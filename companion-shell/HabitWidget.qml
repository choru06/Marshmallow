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
    readonly property bool countSaving: count !== theme.habitCount
        || (requestedCount >= 0 && theme.optionsSaving === true)
    property int requestedCount: -1
    property string saveError: ""
    spacing: 8

    MotionStyle {
        id: motion
        theme: widget.theme
        channel: "controls"
        onSignatureChanged: {
            if (countLabel) countLabel.settle();
            if (habitFill) habitFill.snap();
        }
    }

    function changeCount(delta) {
        const next = Math.max(0, Math.min(maximumCount, count + delta));
        if (!writable || next === count) return false;
        saveError = "";
        requestedCount = next;
        if (theme.setOption("habitCount", next) === false) {
            requestedCount = -1;
            saveError = "횟수를 저장하지 못했습니다. 다시 시도하세요.";
            return false;
        }
        if (theme.optionsSaving !== true) requestedCount = -1;
        return true;
    }
    Connections {
        target: widget.theme
        ignoreUnknownSignals: true
        function onOptionsSaved(snapshot) {
            if (widget.requestedCount < 0) return;
            // A preceding write can finish while our newer count is queued.
            if (widget.theme.optionsSaving !== true || snapshot.habitCount === widget.requestedCount)
                widget.requestedCount = -1;
        }
        function onOptionsSaveFailed() {
            if (widget.requestedCount < 0) return;
            if (widget.theme.habitCount !== widget.requestedCount)
                widget.saveError = "횟수를 저장하지 못했습니다. 다시 시도하세요.";
            widget.requestedCount = -1;
        }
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
            id: habitFill
            property bool snapping: false
            readonly property real targetWidth: parent.width * widget.progress
            function snap() {
                snapping = true;
                width = Qt.binding(() => targetWidth);
                snapping = false;
            }
            width: targetWidth
            height: parent.height
            radius: Math.min(width, height) / 2
            color: widget.theme.berry
            // The fill follows the count instead of jumping; reduced motion snaps.
            Behavior on width {
                enabled: motion.spatial && widget.visible && !habitFill.snapping
                NumberAnimation {
                    duration: motion.duration("settle")
                    easing.type: Easing.OutCubic
                }
            }
        }
    }
    RowLayout {
        Layout.fillWidth: true
        spacing: 8
        Text {
            id: countLabel
            objectName: "widgetHabitCount"
            property int previousCount: 0
            Component.onCompleted: previousCount = widget.count
            function settle() {
                countPop.stop();
                scale = 1;
            }
            onVisibleChanged: if (!visible && countPop) settle()
            Layout.fillWidth: true
            text: widget.count + " / " + widget.goal
            elide: Text.ElideRight
            // Visual-only pop: scale never changes the layout or input areas.
            transformOrigin: Item.Left
            SequentialAnimation {
                id: countPop
                NumberAnimation {
                    target: countLabel; property: "scale"; to: 1.12
                    duration: motion.duration("press")
                    easing.type: Easing.OutCubic
                }
                NumberAnimation {
                    target: countLabel; property: "scale"; to: 1
                    duration: motion.duration("settle")
                    easing.type: motion.easing("settle")
                    easing.bezierCurve: motion.bezierCurve("settle")
                    easing.overshoot: motion.overshoot
                }
            }
            Connections {
                target: widget
                function onCountChanged() {
                    const grew = widget.count > countLabel.previousCount;
                    countLabel.previousCount = widget.count;
                    if (grew && countLabel.visible && motion.spatial) countPop.restart();
                }
            }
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
    Text {
        objectName: "widgetHabitSaveStatus"
        Layout.fillWidth: true
        visible: text !== ""
        text: widget.saveError || (widget.countSaving ? "횟수 저장 중…" : "")
        textFormat: Text.PlainText
        wrapMode: Text.Wrap
        color: widget.saveError ? widget.theme.berry : widget.theme.secondary
        font.family: widget.theme.fontFamily
        font.pixelSize: widget.theme.typeScale.caption
        Accessible.role: widget.saveError ? Accessible.AlertMessage : Accessible.StaticText
    }
}
