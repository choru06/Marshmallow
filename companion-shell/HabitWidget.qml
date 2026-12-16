// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import "HabitProgress.js" as Progress

ColumnLayout {
    id: widget
    required property var theme
    readonly property int count: theme.editingOptions?.habitCount ?? theme.habitCount
    readonly property int goal: theme.editingOptions?.habitGoal ?? theme.habitGoal
    readonly property string title: (theme.editingOptions?.habitTitle ?? theme.habitTitle).trim() || "습관"
    signal resetRequested()
    readonly property int maximumCount: 99
    property bool presentationActive: true
    readonly property bool paintActive: visible && presentationActive
        && Window.visibility !== Window.Hidden && Window.visibility !== Window.Minimized
    readonly property bool achieved: goal > 0 && count >= goal
    readonly property bool confirmedAchieved: theme.habitGoal > 0 && theme.habitCount >= theme.habitGoal
    readonly property bool writable: theme.settingsWritable !== false
    readonly property var reading: Progress.reading(theme.habitCount, theme.habitGoal, count, goal)
    readonly property real progress: reading.proposed
    readonly property real confirmedProgress: reading.confirmed
    readonly property bool pendingProgress: reading.pending
    readonly property bool achievementConfirmed: achieved && confirmedAchieved && !pendingProgress
    onPaintActiveChanged: if (!paintActive) {
        if (countLabel) countLabel.settle();
        if (habitFill) habitFill.snap();
    }
    readonly property bool countSaving: count !== theme.habitCount
        || (requestedCount >= 0 && theme.optionsSaving === true)
    onPendingProgressChanged: if (pendingProgress && habitFill) habitFill.snap()
    property int requestedCount: -1
    property string saveError: ""
    spacing: 8
    readonly property int countColumns: Progress.countColumns(width,countMetrics.advanceWidth)
    readonly property bool headerStacked: width < Math.ceil(achievementMetrics.advanceWidth)+124
    TextMetrics { id: countMetrics; text: "99 / 99"; font: countLabel.font }
    TextMetrics { id: achievementMetrics; text: "목표 달성 · 저장 중"; font: achievement.font }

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

    GridLayout {
        Layout.fillWidth: true
        columns: widget.headerStacked ? 2 : 3
        columnSpacing: 8; rowSpacing: 4
        Text {
            Layout.row: 0; Layout.column: 0
            Layout.minimumWidth: 0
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
            id: achievement
            objectName: "widgetHabitAchieved"
            Layout.row: widget.headerStacked ? 1 : 0
            Layout.column: widget.headerStacked ? 0 : 1
            Layout.columnSpan: widget.headerStacked ? 2 : 1
            Layout.minimumWidth: 0
            Layout.fillWidth: widget.headerStacked
            wrapMode: Text.WrapAnywhere
            visible: widget.achieved
            text: widget.achievementConfirmed ? "✓ 목표 달성" : "목표 달성 · 저장 중"
            Accessible.name: widget.achievementConfirmed ? "목표 달성" : "목표에 도달했지만 아직 저장되지 않았습니다."
            color: widget.theme.berry
            font.family: widget.theme.fontFamily
            font.pixelSize: widget.theme.typeScale.caption
        }
        // Open the existing settings confirmation, rather than expanding a
        // desktop card that may no longer fit on the current screen.
        TouchButton {
            objectName: "widgetHabitResetShortcut"
            Layout.row: 0; Layout.column: widget.headerStacked ? 1 : 2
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
        id: track
        objectName: "widgetHabitProgress"
        Layout.fillWidth: true
        implicitHeight: 8
        radius: height / 2
        color: widget.theme.tint
        border.width: widget.theme.highContrast === true || widget.theme.reduceTransparency === true ? 1 : 0
        border.color: widget.theme.berry
        Accessible.role: Accessible.ProgressBar
        Accessible.name: "습관 진행률 " + Math.round(widget.progress * 100) + "%"
        Accessible.description: widget.pendingProgress
            ? "저장된 횟수 " + widget.theme.habitCount + ", 목표 " + widget.theme.habitGoal
                + ", 저장 중인 횟수 " + widget.count + ", 목표 " + widget.goal
                + (widget.reading.goalChanged ? ", 목표 변경" : "")
                + (widget.count > widget.theme.habitCount ? ", 횟수 증가"
                    : widget.count < widget.theme.habitCount ? ", 횟수 감소" : "")
            : "저장된 횟수 " + widget.theme.habitCount + ", 목표 " + widget.theme.habitGoal
        // Paint only one normalized fraction. Resize is exact geometry, not
        // another animation. Pending changes use a separate outlined segment.
        Rectangle {
            id: habitFill
            objectName: "widgetHabitConfirmedFill"
            property bool ready: false
            property real paintedFraction: 0
            readonly property real targetFraction: Math.min(widget.progress, widget.confirmedProgress)
            readonly property bool mirrored: widget.LayoutMirroring.enabled
            function snap() {
                if (!ready) return;
                fillClock.stop();
                paintedFraction = targetFraction;
            }
            function retarget() {
                if (!ready) return;
                if (!widget.paintActive || !motion.spatial || widget.pendingProgress || !motion.duration("settle")) { snap(); return; }
                fillClock.stop();
                if (paintedFraction !== targetFraction) {
                    fillClock.to = targetFraction;
                    fillClock.start();
                }
            }
            Component.onCompleted: { ready = true; snap(); }
            onTargetFractionChanged: retarget()
            width: track.width * Math.max(0, Math.min(1, paintedFraction))
            x: mirrored ? track.width - width : 0
            height: track.height
            radius: Math.min(width, height) / 2
            visible: width > 0
            color: widget.theme.berry
            NumberAnimation {
                id: fillClock
                target: habitFill; property: "paintedFraction"
                duration: motion.duration("settle"); easing.type: Easing.OutCubic
            }
        }
        Rectangle {
            id: pendingFill
            objectName: "widgetHabitPendingFill"
            readonly property var span: Progress.span(track.width, widget.confirmedProgress,
                widget.progress, habitFill.mirrored)
            readonly property int direction: span.direction
            width: span.width
            x: span.x
            height: track.height
            radius: Math.min(width, height) / 2
            color: "transparent"
            border.color: widget.theme.berry
            border.width: 1
            visible: widget.pendingProgress && width > 0
            Accessible.ignored: true
            // A plus/minus pressed into the pending outline makes the
            // two opposite transactions distinguishable without hue or motion.
            Item {
                objectName: "widgetHabitPendingMark"
                anchors.centerIn: parent
                width: 7
                height: 6
                visible: pendingFill.span.markVisible && pendingFill.direction !== 0
                    && widget.reading.mark === "count"
                Accessible.ignored: true
                Rectangle {
                    anchors.centerIn: parent
                    width: 7; height: 1.5; radius: 0.75
                    color: widget.theme.berry
                }
                Rectangle {
                    objectName: "widgetHabitPendingIncrease"
                    anchors.centerIn: parent
                    width: 1.5; height: 6; radius: 0.75
                    color: widget.theme.berry
                    visible: pendingFill.direction > 0
                }
            }
            // A small target diamond denotes denominator changes; never
            // present a changed goal as a count addition/removal.
            Rectangle {
                objectName: "widgetHabitPendingGoal"
                anchors.centerIn: parent
                width: 4.5
                height: width
                rotation: 45
                color: "transparent"
                border.width: 1
                border.color: widget.theme.berry
                visible: pendingFill.span.markVisible && track.height >= 7
                    && widget.reading.goalChanged
                Accessible.ignored: true
            }
        }
    }
    GridLayout {
        Layout.fillWidth: true
        columns: widget.countColumns
        columnSpacing: 8; rowSpacing: 4
        Item {
            objectName: "widgetHabitCountSlot"
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            Layout.columnSpan: widget.countColumns === 3 ? 1 : widget.countColumns
            // Reserve the full pop and retain half-pixel centers for odd gaps.
            implicitHeight: Math.ceil(countLabel.implicitHeight * 1.12)
            Text {
                id: countLabel
                width: parent.width/1.12
                x: widget.LayoutMirroring.enabled ? parent.width-width : 0
                y: (parent.height - height) / 2
                property real paintedScale: 1
                scale: Progress.popScale(paintedScale)
                objectName: "widgetHabitCount"
                property int previousCount: 0
                Component.onCompleted: previousCount = widget.count
                function settle() {
                    countPop.stop();
                    paintedScale = 1;
                }
                onVisibleChanged: if (!visible && countPop) settle()
                text: widget.count + " / " + widget.goal
                wrapMode: Text.WrapAnywhere
                Accessible.name: "실천 횟수 " + widget.count + ", 목표 " + widget.goal
                // Visual-only pop: scale never changes the layout or input areas.
                transformOrigin: widget.LayoutMirroring.enabled ? Item.Right : Item.Left
                SequentialAnimation {
                    id: countPop
                    NumberAnimation {
                        target: countLabel; property: "paintedScale"; to: 1.12
                        duration: motion.duration("press")
                        easing.type: Easing.OutCubic
                    }
                    NumberAnimation {
                        target: countLabel; property: "paintedScale"; to: 1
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
                        if (grew && countLabel.visible && widget.paintActive && motion.spatial) countPop.restart();
                    }
                }
                color: widget.theme.ink
                font.family: widget.theme.fontFamily
                font.pixelSize: widget.theme.typeScale.section
                font.weight: Font.Bold
                font.variableAxes: widget.theme.fontAxes(Font.Bold)
                font.features: ({"tnum": 1})
            }
        }
        TouchButton {
            objectName: "widgetHabitMinus"
            Layout.fillWidth: widget.countColumns < 3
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
            Layout.fillWidth: widget.countColumns < 3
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
        text: widget.saveError || (widget.reading.goalChanged
            ? (widget.countSaving ? "횟수와 목표 저장 중…" : "목표 저장 중…")
            : widget.countSaving ? "횟수 저장 중…" : "")
        textFormat: Text.PlainText
        wrapMode: Text.Wrap
        color: widget.saveError ? widget.theme.berry : widget.theme.secondary
        font.family: widget.theme.fontFamily
        font.pixelSize: widget.theme.typeScale.caption
        Accessible.role: widget.saveError ? Accessible.AlertMessage : Accessible.StaticText
    }
}
