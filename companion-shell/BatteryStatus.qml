// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import "BatteryLogic.js" as Logic

// One source and one discharge latch for the entire shell. Keep the optional
// Quickshell UPower module isolated; the standalone daemon is an existing source.
QtObject {
    id: status
    property bool nativeEnabled: true
    property var nativeState: nativeLoader.item
    property var daemonReading: undefined
    readonly property var reading: Logic.reading(nativeState ? {
        present: nativeState.present, plugged: nativeState.plugged, percent: nativeState.percent,
        deviceState: nativeState.deviceState, timeToEmpty: nativeState.timeToEmpty, timeToFull: nativeState.timeToFull
    } : undefined, daemonReading)
    readonly property bool present: reading !== null
    readonly property bool plugged: present && reading.plugged
    readonly property int percent: present ? reading.percent : 0
    readonly property bool onBatteryPower: present && !plugged
    readonly property int warningLevel: Logic.warningLevel(reading)
    readonly property bool low: warningLevel > 0
    readonly property bool critical: warningLevel === 2
    // "배터리 42%, 충전 중" for screen readers; empty while unknown.
    readonly property string spokenSummary: Logic.spokenSummary(reading)
    readonly property string detailSummary: {
        const estimate = Logic.estimateLabel(reading);
        return estimate ? spokenSummary + ", " + estimate : spokenSummary;
    }
    property bool armed: false
    property var history: Logic.initial()
    signal notice(string kind, string message)

    function sample() {
        if (!armed) return;
        const result = Logic.advance(history, reading);
        history = result.history;
        const kind = result.event;
        if (!kind) return;
        let message = "";
        if (kind === "critical" || kind === "low") {
            const seconds = Logic.dischargeSeconds(reading);
            const threshold = kind === "critical" ? 180 : 600;
            const estimate = seconds > 0 && seconds <= threshold
                ? " · 약 " + Logic.estimateMinutes(seconds) + "분 남음" : "";
            message = "배터리 " + percent + "%" + estimate
                + (kind === "critical" ? " · 지금 충전기를 연결하세요" : " · 충전기를 연결하세요");
        }
        else
            message = (kind === "plugged" ? "전원 연결" : "배터리 사용") + " · " + percent + "%";
        notice(kind, message);
    }
    onReadingChanged: Qt.callLater(sample)
    onArmedChanged: if (armed) Qt.callLater(sample)
    readonly property Loader nativeLoader: Loader {
        active: status.nativeEnabled
        source: Qt.resolvedUrl("BatteryState.qml")
    }
    readonly property Timer startup: Timer {
        interval: 3000
        running: !status.armed
        onTriggered: status.armed = true
    }
}
