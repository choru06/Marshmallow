// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import Quickshell
import "design.js" as Design

// Personal file backups, not the separate theme and settings rescue copy.
// Only the native status helper is queried. No backup or timer is started.
Group {
    id: card
    required property bool requested
    property QtObject clock: null
    property bool sessionActive: true
    readonly property bool presented: requested && visible && enabled
        && Window.visibility !== Window.Hidden && Window.visibility !== Window.Minimized
    property bool ready: false
    property int generation: 0
    property var snapshot: null
    readonly property double deadline: snapshot && snapshot.configured && snapshot.timer.state === "scheduled"
        && snapshot.schedule !== "manual" ? timestamp(snapshot.timer.nextTrigger) : NaN
    readonly property bool scheduled: deadline > Date.now()

    function timestamp(value) {
        if (typeof value !== "string" || !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/.test(value)) return NaN;
        const time = Date.parse(value);
        return Number.isFinite(time) && new Date(time).toISOString() === value.slice(0, -1) + ".000Z" ? time : NaN;
    }
    function localTime(value) {
        return Qt.formatDateTime(new Date(timestamp(value)), "yyyy-MM-dd HH:mm");
    }
    function observed(value) {
        if (!value || typeof value.configured !== "boolean" || !value.timer
                || !["daily","weekly","manual"].includes(value.schedule)
                || typeof value.timer.state !== "string") return null;
        // A valid appointment says nothing about the files covered by an
        // earlier run. Older helpers cannot attest to the configured roots.
        const current = value.configured && value.historyScope === "current"
            && ["success","partial","failure","missing"].includes(value.lastResult)
            && (Number.isFinite(timestamp(value.lastSuccess))
                || (value.lastSuccess === null && value.lastResult !== "success"));
        const empty = value.lastSuccess === null && value.lastResult === null;
        return {configured: value.configured, schedule: value.schedule, timer: value.timer,
                prior: value.configured && empty && value.historyScope === "prior",
                lastResult: current ? value.lastResult : empty && value.historyScope === "none" ? null : "unknown",
                lastSuccess: current ? value.lastSuccess : null};
    }
    function stateText() {
        if (!sessionActive) return qsTr("백업 상태 확인 일시 중지");
        if (request.running) return qsTr("백업 상태 확인 중…");
        const unknown = qsTr("백업 예약 확인 불가");
        if (!snapshot) return unknown;
        if (!snapshot.configured) return qsTr("파일 백업 설정 안 됨");
        if (scheduled) return snapshot.schedule === "daily" ? qsTr("매일 예약됨") : qsTr("매주 예약됨");
        switch (snapshot.timer.state) {
        case "manual": return snapshot.schedule === "manual" ? qsTr("수동 백업") : unknown;
        case "disabled": case "inactive": return qsTr("백업 예약 꺼짐");
        case "timer-missing": case "service-missing": case "service-mismatch": case "timer-mismatch":
        case "command-unavailable": return qsTr("백업 예약 재설치 필요");
        case "reload-needed": return qsTr("백업 예약 다시 불러오기 필요");
        default: return unknown;
        }
    }
    function refresh() {
        if (!presented || !sessionActive || request.running) return;
        snapshot = null;
        request.generation = generation;
        request.start([Quickshell.env("MARSHMALLOW_DAEMON") || "marshmallow-daemon",
                       "--helper", "file-backup-status"]);
    }
    function refreshIfPending() {
        // A second resume can finish its own read before this queued retry.
        if (request.generation !== generation) refresh();
    }
    function resetPresentation() {
        generation++;
        snapshot = null;
        if (presented) refresh();
    }
    Component.onCompleted: { ready = true; resetPresentation(); }
    onPresentedChanged: if (ready) resetPresentation()
    onSessionActiveChanged: {
        if (!ready || !presented) return;
        if (!sessionActive) {
            expiry.stop();
            // A reply already in flight may describe the pre-sleep session.
            if (request.running) generation++;
        } else if (request.generation !== generation) {
            // Deferred opening or retired request. The in-flight case is
            // completed by onFinished, never by a second concurrent read.
            refresh();
        } else {
            expiry.reconcile();
        }
    }
    // Only a new, future appointment can arm another read. A late or
    // unchanged reply stays unknown until the user requests a refresh.
    onScheduledChanged: {
        if (scheduled) expiry.arm();
        else expiry.stop();
    }
    Window.onActiveChanged: if (Window.active) expiry.reconcile()
    BridgeProcess {
        id: request
        objectName: "fileBackupRequest"
        timeoutMs: 10000
        property int generation: -1
        onFinished: result => {
            if (!card.presented || !card.sessionActive) return;
            if (generation !== card.generation) {
                Qt.callLater(card.refreshIfPending);
                return;
            }
            card.snapshot = result.ok === true ? card.observed(result.value) : null;
        }
    }
    // An elapsed Qt timer can outlive its wall-clock deadline across
    // suspend or clock corrections. Use the shell minute tick and focus
    // return only as notifications; the rounded clock may be early.
    Connections {
        target: card.scheduled && card.sessionActive ? card.clock : null
        function onDateChanged() { expiry.reconcile(); }
    }
    Timer {
        id: expiry
        objectName: "fileBackupExpiry"
        function arm() {
            const remaining = card.deadline - Date.now();
            interval = Math.max(1, Math.min(2147483647, remaining));
            restart();
        }
        onTriggered: reconcile()
        function reconcile() {
            if (!card.presented || !card.sessionActive || !card.scheduled) return;
            // Qt timer intervals are signed ints. A long wait may be
            // split, and the wall clock may have moved backwards.
            if (card.deadline > Date.now()) arm();
            else card.refresh();
        }
    }
    ColumnLayout {
        Layout.fillWidth: true
        Layout.margins: Design.spacing[2]
        spacing: Design.spacing[1]
        ToolLabel {
            theme: card.theme
            objectName: "fileBackupState"
            heading: true
            text: card.stateText()
        }
        ToolLabel {
            theme: card.theme
            objectName: "fileBackupNextTrigger"
            text: card.sessionActive && card.scheduled
                ? qsTr("다음 실행: %1").arg(card.localTime(card.snapshot.timer.nextTrigger)) : ""
            visible: text !== ""
        }
        ToolLabel {
            theme: card.theme
            objectName: "fileBackupLastSuccess"
            visible: text !== ""
            text: !card.sessionActive || request.running ? "" : qsTr("현재 설정의 마지막 성공: %1").arg(
                !card.snapshot || card.snapshot.lastResult === "unknown" ? qsTr("확인 불가")
                : card.snapshot.lastSuccess ? card.localTime(card.snapshot.lastSuccess) : qsTr("기록 없음"))
        }
        ToolLabel {
            theme: card.theme
            objectName: "fileBackupLastResult"
            color: card.theme.ink
            visible: text !== ""
            text: !card.sessionActive ? ""
                : card.snapshot?.prior ? qsTr("이전 기록만 있습니다. 현재 설정으로 다시 백업하세요.")
                : card.snapshot?.lastResult === "partial" ? qsTr("최근 백업이 불완전합니다. 파일을 확인한 뒤 다시 백업하세요.")
                : card.snapshot?.lastResult === "failure" ? qsTr("최근 백업에 실패했습니다.")
                : card.snapshot?.lastResult === "missing" ? qsTr("최근 백업 때 저장 장치를 찾지 못했습니다.") : ""
        }
        TouchButton {
            theme: card.theme
            objectName: "fileBackupRefresh"
            Layout.fillWidth: true
            text: qsTr("다시 확인")
            label: qsTr("파일 백업 상태 다시 확인")
            enabled: card.presented && card.sessionActive && !request.running
            onClicked: card.refresh()
        }
    }
}
