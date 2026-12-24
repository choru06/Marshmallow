// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import ".."
import "IdleScreenLogic.js" as Logic

// Idle dim and screen off for the Marshmallow compositor session. Shared by
// every output: one pair of ext-idle-notify monitors per login, never one
// per screen. The dim is a veil each screen draws (IdleDimOverlay.qml); the
// screen goes off through the daemon's one-shot wlr-output-power request.
// Any input ends the idle period: the veil goes at once and the compositor
// powers the outputs back on by itself. Keep-awake and the idle-inhibit
// protocol (video players, "화면 켜 두기") hold both stages.
Scope {
    id: idle
    // Config: the four idle*Minutes settings are read from it.
    property var theme: null
    property bool onBattery: false
    // The existing auto-lock time, shown in the order and never changed here.
    property int lockMinutes: 0
    property bool protocolAvailable: false
    property bool outputPowerAvailable: false
    // A system keep-awake lease the compositor cannot see (logind).
    property bool inhibited: false
    property var lifecycle: null
    property url monitorSource: Quickshell.shellPath("standalone/AutoLockMonitor.qml")
    property string executable: Quickshell.env("MARSHMALLOW_DAEMON") || "marshmallow-daemon"
    property bool started: false

    readonly property var profile: Logic.profile(theme, onBattery)
    readonly property var plan: Logic.schedule(profile.dim, profile.off, lockMinutes, outputPowerAvailable)
    readonly property string summary: Logic.summary(plan)
    readonly property var notes: Logic.notes(plan)
    readonly property bool sessionActive: lifecycle === null || lifecycle === undefined
        || (lifecycle.active === true && lifecycle.preparingForSleep === false)
    readonly property bool available: protocolAvailable && dimMonitor.status === Loader.Ready
        && offMonitor.status === Loader.Ready
    readonly property bool watching: started && available && sessionActive && !inhibited
        && (plan.dim > 0 || plan.off > 0)
    // A monitor counts only after its full timeout has passed since it was
    // armed, so a re-created notification can never darken the screen early.
    property bool dimGracePassed: false
    property bool offGracePassed: false
    readonly property bool dimIdle: dimGracePassed && dimMonitor.item !== null && dimMonitor.item.isIdle === true
    readonly property bool offIdle: offGracePassed && offMonitor.item !== null && offMonitor.item.isIdle === true
    readonly property string phase: Logic.phase({watching: watching, dimIdle: dimIdle, offIdle: offIdle,
        dim: plan.dim, off: plan.off})
    // Each screen draws the veil while any idle stage holds. Under a screen
    // that went dark it costs nothing; if the display refused, it still dims.
    readonly property bool veiled: phase !== "awake"
    readonly property bool busy: power.running
    // This shell turned outputs off and owes one "on" when the period ends.
    property bool owesWake: false
    property bool attempted: false
    property bool screenOff: false
    property string requestedMode: ""
    property string message: ""

    function reconcile() {
        if (!started) return false;
        if (phase !== "off") attempted = false;
        const mode = Logic.powerRequest({supported: outputPowerAvailable, busy: power.running,
            phase: phase, owesWake: owesWake, attempted: attempted});
        if (!mode) return false;
        if (mode === "off") attempted = true;
        requestedMode = mode;
        if (power.start([executable, "--output-power", mode])) return true;
        requestedMode = "";
        if (mode === "on") { owesWake = false; screenOff = false; }
        message = mode === "off" ? qsTr("화면을 끄지 못해 어둡게만 둡니다.")
            : qsTr("화면을 다시 켜지 못했습니다. 키를 누르거나 포인터를 움직여 보세요.");
        return false;
    }
    function finish(result) {
        const mode = requestedMode;
        requestedMode = "";
        const ok = !!result && result.ok === true;
        if (mode === "off") {
            // Even a partial failure may have darkened one head: always owe
            // the "on". It is idempotent in the compositor.
            owesWake = true;
            screenOff = ok;
            message = ok ? "" : qsTr("화면을 끄지 못해 어둡게만 둡니다.");
        } else if (mode === "on") {
            owesWake = false;
            screenOff = false;
            if (!ok) message = qsTr("화면을 다시 켜지 못했습니다. 키를 누르거나 포인터를 움직여 보세요.");
            else if (phase === "awake") message = "";
        }
        Qt.callLater(idle.reconcile);
    }
    function rearm() {
        dimGrace.stop();
        offGrace.stop();
        dimGracePassed = false;
        offGracePassed = false;
        if (!watching) return;
        if (plan.dim > 0) dimGrace.restart();
        if (plan.off > 0) offGrace.restart();
    }
    onWatchingChanged: rearm()
    onPlanChanged: rearm()
    onPhaseChanged: reconcile()
    onOutputPowerAvailableChanged: if (!outputPowerAvailable) {
        // The global went away; the compositor no longer holds any output off for us.
        owesWake = false;
        screenOff = false;
    }
    Component.onCompleted: {
        started = true;
        rearm();
    }
    Component.onDestruction: {
        started = false;
        // A shell restart while dark: hand the screen back, without waiting.
        if (owesWake) Quickshell.execDetached([executable, "--output-power", "on"]);
    }

    // AutoLockMonitor.qml is a plain IdleMonitor (respectInhibitors: true),
    // loaded dynamically so an older Quickshell still starts the desktop.
    Loader {
        id: dimMonitor
        objectName: "idleDimMonitor"
        active: idle.protocolAvailable
        source: idle.monitorSource
    }
    Binding { target: dimMonitor.item; property: "timeout"; value: Math.max(1, idle.plan.dim) * 60; when: dimMonitor.item !== null }
    Binding { target: dimMonitor.item; property: "enabled"; value: idle.watching && idle.plan.dim > 0; when: dimMonitor.item !== null }
    Loader {
        id: offMonitor
        objectName: "idleOffMonitor"
        active: idle.protocolAvailable
        source: idle.monitorSource
    }
    Binding { target: offMonitor.item; property: "timeout"; value: Math.max(1, idle.plan.off) * 60; when: offMonitor.item !== null }
    Binding { target: offMonitor.item; property: "enabled"; value: idle.watching && idle.plan.off > 0; when: offMonitor.item !== null }
    Timer {
        id: dimGrace
        objectName: "idleDimGrace"
        interval: Math.max(1, idle.plan.dim) * 60000
        onTriggered: if (idle.watching) idle.dimGracePassed = true
    }
    Timer {
        id: offGrace
        objectName: "idleOffGrace"
        interval: Math.max(1, idle.plan.off) * 60000
        onTriggered: if (idle.watching) idle.offGracePassed = true
    }
    BridgeProcess {
        id: power
        objectName: "idleOutputPower"
        timeoutMs: 10000
        onFinished: result => idle.finish(result)
    }
}
