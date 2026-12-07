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
        function test_indicator_tracks_charge_power_and_provider_loss() {
            const icon = createTemporaryObject(indicatorComponent, root);
            verify(icon !== null);
            icon.reading = Qt.binding(() => battery.reading);
            const fill = findChild(icon, "batteryLevelFill");
            const plug = findChild(icon, "batteryPowerPlug");
            verify(!icon.visible);
            battery.daemonReading = row(0);
            verify(icon.visible);
            compare(fill.width, 0);
            verify(!plug.visible);
            compare(icon.tone, palette.berry);
            battery.daemonReading = row(50);
            compare(fill.width, 6);
            compare(icon.tone, palette.ink);
            battery.daemonReading = row(50, true);
            compare(fill.width, 6);
            verify(plug.visible);
            battery.daemonReading = Object.assign(row(100, true), {state:"full"});
            compare(fill.width, 12);
            verify(plug.visible);
            palette.highContrast = true;
            compare(fill.width, 12);
            compare(icon.width, 26);
            palette.highContrast = false;
            battery.daemonReading = null;
            verify(!icon.visible);
            compare(fill.width, 0);
            verify(!plug.visible);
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
