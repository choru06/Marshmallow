// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "../../companion-shell" as Shell

Item {
    id: root
    Component {
        id: batteryComponent
        Shell.BatteryStatus { nativeEnabled: false }
    }
    QtObject {
        id: palette
        property color ink: "#222222"
        property color berry: "#b23c55"
        property bool highContrast: false
    }
    Component {
        id: indicatorComponent
        Shell.BatteryIndicator { theme: palette; width: implicitWidth; height: implicitHeight }
    }
    TestCase {
        id: tests
        name: "BatteryStatus"
        property var battery: null
        SignalSpy { id: notices; target: tests.battery; signalName: "notice" }
        function init() {
            battery = createTemporaryObject(batteryComponent, root);
            verify(battery !== null);
            notices.clear();
        }
        function cleanup() { battery = null; }
        function row(percent, plugged) {
            return {present: true, plugged: plugged === true, percent: percent};
        }
        function test_low_on_start_and_escalation() {
            battery.daemonReading = row(19);
            verify(battery.present);
            compare(battery.percent, 19);
            verify(battery.onBatteryPower);
            wait(10);
            compare(notices.count, 0);
            battery.armed = true;
            tryCompare(notices, "count", 1);
            compare(notices.signalArguments[0][0], "low");
            battery.daemonReading = row(21);
            wait(10);
            battery.daemonReading = row(19);
            wait(10);
            compare(notices.count, 1);
            battery.daemonReading = row(5);
            tryCompare(notices, "count", 2);
            compare(notices.signalArguments[1][0], "critical");
            verify(battery.critical);
        }
        function test_short_runtime_updates_warning_and_notice_without_duplicate() {
            battery.armed = true;
            battery.daemonReading = Object.assign(row(80), {state:"discharging",remainingSeconds:600});
            verify(battery.low);
            verify(!battery.critical);
            compare(battery.spokenSummary, "배터리 80%, 배터리 부족");
            tryCompare(notices, "count", 1);
            compare(notices.signalArguments[0][0], "low");
            compare(notices.signalArguments[0][1], "배터리 80% · 약 10분 남음 · 충전기를 연결하세요");
            battery.daemonReading = Object.assign(row(79), {state:"discharging",remainingSeconds:180});
            verify(battery.critical);
            tryCompare(notices, "count", 2);
            compare(notices.signalArguments[1][0], "critical");
            compare(notices.signalArguments[1][1], "배터리 79% · 약 3분 남음 · 지금 충전기를 연결하세요");
            battery.daemonReading = row(79);
            verify(!battery.low);
            wait(10);
            battery.daemonReading = Object.assign(row(79), {state:"discharging",remainingSeconds:179});
            verify(battery.critical);
            wait(10);
            compare(notices.count, 2, "missing estimate does not re-arm the warning");
            battery.daemonReading = Object.assign(row(79,true), {state:"charging",remainingSeconds:60});
            verify(!battery.low);
            tryCompare(notices, "count", 3);
            compare(notices.signalArguments[2][0], "plugged");
        }

        function test_detail_summary_has_only_the_observed_estimate() {
            compare(battery.detailSummary, "");
            battery.daemonReading = Object.assign(row(80), {state:"discharging",remainingSeconds:600});
            compare(battery.detailSummary, "배터리 80%, 배터리 부족, 약 10분 사용 가능");
            battery.daemonReading = Object.assign(row(80), {state:"discharging",remainingSeconds:180});
            compare(battery.detailSummary, "배터리 80%, 배터리 매우 부족, 약 3분 사용 가능");
            battery.daemonReading = Object.assign(row(80, true), {state:"charging",remainingSeconds:3600});
            compare(battery.detailSummary, "배터리 80%, 충전 중, 완충까지 약 1시간");
            battery.daemonReading = Object.assign(row(80, true), {state:"pending-charge",remainingSeconds:180});
            compare(battery.detailSummary, "배터리 80%, 충전 대기");
            battery.daemonReading = Object.assign(row(100, true), {state:"full",remainingSeconds:180});
            compare(battery.detailSummary, "배터리 100%, 충전 완료");
            battery.daemonReading = null;
            compare(battery.detailSummary, "");
        }

        function test_spoken_summary_follows_the_reading() {
            compare(battery.spokenSummary, "");
            battery.daemonReading = Object.assign(row(42, true), {state: "charging"});
            compare(battery.spokenSummary, "배터리 42%, 충전 중");
            battery.daemonReading = row(19);
            compare(battery.spokenSummary, "배터리 19%, 배터리 부족");
            battery.daemonReading = null;
            compare(battery.spokenSummary, "");
        }
        function test_estimate_is_optional_and_never_crosses_power_sources() {
            battery.daemonReading = Object.assign(row(50), {state:"discharging",remainingSeconds:3601});
            compare(battery.reading.remainingSeconds,3601);
            battery.daemonReading = Object.assign(row(50,true), {state:"discharging",remainingSeconds:3601});
            compare(battery.reading.state,undefined);
            compare(battery.reading.remainingSeconds,undefined);
            battery.daemonReading = Object.assign(row(51,true), {state:"charging",remainingSeconds:0});
            compare(battery.reading.state,"charging");
            compare(battery.reading.remainingSeconds,undefined);
            battery.nativeState = row(50,true);
            battery.daemonReading = undefined;
            verify(battery.present);
            compare(battery.reading.remainingSeconds,undefined);
            battery.daemonReading = null;
            compare(battery.reading,null);
        }
        function test_native_runtime_survives_daemon_loss_and_recovery() {
            battery.armed = true;
            battery.nativeState = Object.assign(row(80), {deviceState:2,timeToEmpty:600,timeToFull:0});
            verify(battery.low);
            tryCompare(notices, "count", 1);
            compare(notices.signalArguments[0][0], "low");
            battery.nativeState = Object.assign(row(80), {deviceState:2,timeToEmpty:180,timeToFull:0});
            verify(battery.critical);
            compare(battery.spokenSummary, "배터리 80%, 배터리 매우 부족");
            tryCompare(notices, "count", 2);
            compare(notices.signalArguments[1][1], "배터리 80% · 약 3분 남음 · 지금 충전기를 연결하세요");
            battery.daemonReading = Object.assign(row(80), {state:"discharging",remainingSeconds:180});
            wait(10);
            compare(notices.count, 2);
            battery.daemonReading = undefined;
            wait(10);
            compare(notices.count, 2, "provider switch must not duplicate the warning");
            battery.daemonReading = null;
            verify(!battery.present);
            battery.daemonReading = undefined;
            verify(battery.critical);
            wait(10);
            compare(notices.count, 2);
            battery.nativeState = Object.assign(row(80,true), {deviceState:1,timeToEmpty:180,timeToFull:3600});
            verify(!battery.low);
            compare(battery.reading.remainingSeconds,3600);
            compare(battery.spokenSummary,"배터리 80%, 충전 중");
            tryCompare(notices, "count", 3);
            compare(notices.signalArguments[2][0], "plugged");
        }
        function test_provider_loss_and_recovery() {
            battery.armed = true;
            battery.daemonReading = row(5);
            tryCompare(notices, "count", 1);
            battery.daemonReading = undefined;
            verify(!battery.present);
            verify(!battery.onBatteryPower);
            wait(10);
            battery.daemonReading = row(4);
            wait(10);
            compare(notices.count, 1);
            battery.nativeState = row(60, true);
            battery.daemonReading = null;
            verify(!battery.present, "confirmed absence wins over a stale native value");
            battery.daemonReading = undefined;
            verify(battery.present);
            compare(battery.percent, 60);
            verify(battery.plugged);
            verify(!battery.onBatteryPower);
        }
        function test_unplugged_warning_wins_and_is_rearmed_after_power() {
            battery.armed = true;
            battery.daemonReading = row(10, true);
            wait(10);
            compare(notices.count, 0);
            battery.daemonReading = row(10);
            tryCompare(notices, "count", 1);
            compare(notices.signalArguments[0][0], "low");
            battery.daemonReading = row(10, true);
            tryCompare(notices, "count", 2);
            compare(notices.signalArguments[1][0], "plugged");
            battery.daemonReading = row(10);
            tryCompare(notices, "count", 3);
            compare(notices.signalArguments[2][0], "low");
        }
    }
}
