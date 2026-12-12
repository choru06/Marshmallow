// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import Quickshell.Io
import "NightLightLogic.js" as Logic

// One night light for every output of the standalone session. The colour
// temperature itself belongs to a compositor-side helper (hyprsunset on
// Hyprland, gammastep or wlsunset on wlroots-style compositors); this only
// decides what it should be, starts and stops that helper, and reports
// honestly when none is installed. Plasma and KWin keep their own night colour.
//
// The helper holds the filter while it runs; ending it gives the display back,
// so the shell leaves the screen neutral when it exits.
Scope {
    id: night
    property var theme: null
    property bool standalone: Quickshell.env("MARSHMALLOW_STANDALONE") === "1"
    property string compositor: Quickshell.env("MARSHMALLOW_COMPOSITOR") || ""
    property var programs: ({hyprsunset: "hyprsunset", hyprctl: "hyprctl", gammastep: "gammastep", wlsunset: "wlsunset"})
    property bool autoProbe: true
    property real rampMinutes: Logic.defaultRampMinutes
    // Milliseconds since the epoch; refreshed by the timer below.
    property double now: Date.now()

    // ---- What should happen --------------------------------------------------
    // undefined while probing, null when the probe failed, else {role: bool}.
    property var installed: undefined
    readonly property var choice: Logic.chooseBackend(compositor, installed, standalone)
    readonly property bool hidden: choice.hidden
    readonly property bool supported: choice.supported
    readonly property string backend: choice.backend
    readonly property var settings: Logic.settingsFrom(theme ? {
        nightLightEnabled: theme.nightLightEnabled, nightLightSchedule: theme.nightLightSchedule,
        nightLightTemperature: theme.nightLightTemperature, nightLightStartMinute: theme.nightLightStartMinute,
        nightLightEndMinute: theme.nightLightEndMinute, weatherLocationName: theme.weatherLocationName,
        weatherLatitude: theme.weatherLatitude, weatherLongitude: theme.weatherLongitude} : {})
    onSettingsChanged: {
        // A temporary tile override belongs to one enabled schedule. Turning
        // the feature off in Settings retires it even if its edge is future.
        if (!settings.enabled) {
            override = null;
            // Disabling is an explicit cancellation, even if the desired
            // temperature was already neutral while retrying or failed.
            Qt.callLater(reconcile);
        }
        now = Date.now();
    }
    // A tap in the control centre, kept only until the schedule's next edge.
    // Runtime only: a restarted shell follows the saved settings and schedule.
    property var override: null
    readonly property string scheduleKey: [settings.schedule, settings.startMinute, settings.endMinute,
        settings.location ? settings.location.latitude + "," + settings.location.longitude : ""].join("|")
    onScheduleKeyChanged: override = null
    readonly property var plan: Logic.evaluate(settings, now, override, rampMinutes)
    // hyprctl failed against our own helper: change values by restarting it.
    property bool controlBroken: false
    // A stopped Process still owns its result until finishControl consumes
    // it. Non-notifying gates also cover synchronous property observers.
    readonly property var controlGate: ({launching:false, finishing:false, ownedHelper:false, dispatched:false})
    function controlPending() {
        return control.running || control.purpose !== "" || controlGate.launching || controlGate.finishing;
    }
    readonly property bool liveAdjust: choice.liveAdjust && !controlBroken
    readonly property int desired: supported ? Logic.commandTemperature(plan, liveAdjust, settings.temperature) : 0
    onDesiredChanged: Qt.callLater(reconcile)
    onSupportedChanged: Qt.callLater(reconcile)

    // ---- What is happening -----------------------------------------------------
    // "off", "starting", "on" or "failed" (gave up after bounded restarts).
    property string phase: "off"
    property string message: ""
    // Kelvin believed to be on screen; 0 is neutral.
    property int applied: 0
    // A hyprsunset someone else started (reached over hyprctl), not ours.
    property bool external: false
    property bool attachTried: false
    property int failures: 0
    property bool gaveUp: false
    property bool destroying: false

    // What the tile shows: the filter the schedule or a tap asks for.
    readonly property bool on: supported && plan.wanted
    readonly property string statusText: hidden ? ""
        : choice.pending ? "확인 중…"
        : !supported ? "도우미 없음"
        : phase === "failed" ? "도우미 오류"
        : Logic.statusText(plan, settings, now)
    readonly property string detailText: !supported ? choice.message : message

    // The tile's tap. Returns "settings" when the settings page should open.
    function toggle() {
        if (hidden) return "";
        if (!supported || phase === "failed") return "settings";
        const stamp = Date.now();
        // The display plan is sampled by a timer. A tap must use the
        // schedule/override at the instant of the tap, not the last tick.
        const current = Logic.evaluate(settings, stamp, override, rampMinutes);
        const action = Logic.toggleAction(settings, current, stamp);
        now = stamp;
        if (override && !Logic.overrideActive(override, stamp)) override = null;
        if (action.openSettings) return "settings";
        if (action.options && (!theme || typeof theme.setOptions !== "function" || !theme.setOptions(action.options)))
            return "";
        override = action.override;
        return "";
    }
    function retry() {
        gaveUp = false;
        failures = 0;
        controlBroken = false;
        attachTried = false;
        message = "";
        if (phase === "failed") phase = applied ? "on" : "off";
        if (installed === null || (!supported && !choice.pending && !hidden)) probe();
        else reconcile();
    }

    // ---- Probe -------------------------------------------------------------------
    // One process owns its stdout and exit until both have been retired.
    // In Quickshell streamFinished precedes exited and runningChanged.
    readonly property var probeGate: ({active:false,launching:false,expired:false,
        finishing:false,output:"",exitOk:false})
    function probe() {
        if (destroying || !standalone || compositor === "kwin" || probeGate.active || prober.running) return false;
        const command = Logic.probeCommand(programs, Quickshell.env("MARSHMALLOW_DAEMON") || "");
        if (!command) { installed = null; return false; }
        probeGate.active = true;
        probeGate.launching = true;
        probeGate.expired = false;
        probeGate.output = "";
        probeGate.exitOk = false;
        let dispatched = false;
        try {
            installed = undefined;
            prober.command = command;
            if (destroying || probeGate.expired) return false;
            // Arm before dispatch, including the pre-postReload startup window.
            probeDeadline.restart();
            if (destroying || probeGate.expired) return false;
            dispatched = true;
            prober.running = true;
            return true;
        } finally {
            probeGate.launching = false;
            if (!dispatched) {
                probeDeadline.stop();
                probeGate.active = false;
            }
        }
    }
    function probeOutput(text) {
        if (probeGate.active && !probeGate.expired) probeGate.output = text;
    }
    function probeExited(code, status) {
        if (probeGate.active && !probeGate.expired) probeGate.exitOk = code === 0 && status === 0;
    }
    function finishProbe() {
        if (!probeGate.active || probeGate.launching || probeGate.finishing || prober.running) return;
        probeGate.finishing = true;
        try {
            probeDeadline.stop();
            if (!destroying && !probeGate.expired)
                installed = probeGate.exitOk ? Logic.parseProbe(probeGate.output) : null;
        } finally {
            probeGate.output = "";
            probeGate.active = false;
            probeGate.finishing = false;
        }
    }
    function stopProbe() {
        if (!probeGate.active || probeGate.expired) return;
        probeGate.expired = true;
        probeDeadline.stop();
        // Cancel an unstarted request too; signal() must never see PID 0.
        if (prober.running) signalProcess(prober, 9);
        else prober.running = false;
        if (!prober.running) Qt.callLater(finishProbe);
    }
    function probeTimedOut() {
        if (!probeGate.active || probeGate.expired) return;
        stopProbe();
        if (!destroying) installed = null;
    }
    function probeStarted() {
        if (destroying || probeGate.expired) signalProcess(prober, 9);
    }
    Process {
        id: prober
        objectName: "nightLightProbe"
        stdout: StdioCollector { onStreamFinished: night.probeOutput(text) }
        onExited: (exitCode, exitStatus) => night.probeExited(exitCode, exitStatus)
        onStarted: night.probeStarted()
        onRunningChanged: if (!running) Qt.callLater(night.finishProbe)
    }
    Timer {
        id: probeDeadline
        interval: 8000
        onTriggered: night.probeTimedOut()
    }
    Component.onCompleted: if (autoProbe && standalone && compositor !== "kwin") probe()

    // ---- Reconcile ---------------------------------------------------------------
    property int helperTemperature: 0
    property bool helperReady: false
    property bool helperStopping: false
    property double helperStarted: 0
    // A stopped helper still owns its exit until the deferred callback
    // consumes it. Keep reservation/retirement non-notifying.
    readonly property var helperGate: ({pending:false,launching:false,retiring:false,stopSignal:0,
        started:false,startExpired:false,settling:false,role:"",program:""})
    function helperPending() {
        return helperGate.launching || helperGate.retiring || helperGate.settling
            || (helperGate.pending && !helper.running);
    }
    function reconcile() {
        if (destroying) return;
        // A deferred PostReloadHook request has no QProcess yet. Retire it
        // when its intent changes rather than allowing the old filter to start.
        if (helperGate.pending && !helperGate.started && !helper.running
                && !helperGate.launching && !helperGate.retiring && !helperStopping
                && (!supported || desired !== helperTemperature
                    || backend !== helperGate.role || programs[backend] !== helperGate.program)) {
            helperGate.stopSignal = 15;
            helperStopping = true;
            settle.stop();
            helper.running = false;
            Qt.callLater(helperExited);
            return;
        }
        if (helperPending()) return;
        if (!settings.enabled) {
            retryTimer.stop();
            gaveUp = false;
            failures = 0;
            message = "";
        }
        if (controlPending()) return;
        if (!supported) {
            if (helper.running && !helperStopping) stopHelper();
            else if (!helper.running && external && applied !== 0) runControl(0, "set");
            return;
        }
        if (helperStopping) return;
        const want = desired;
        if (want === 0) {
            // A retry delay must never postpone turning the filter off.
            retryTimer.stop();
            attachTried = false;
            if (helper.running) { stopHelper(); return; }
            if (external && applied !== 0) { runControl(0, "set"); return; }
            applied = 0;
            if (!gaveUp) { phase = "off"; message = ""; }
            return;
        }
        if (gaveUp || retryTimer.running) return;
        if (helper.running && !helperReady) return;
        if (backend === "hyprsunset" && liveAdjust) {
            if (helper.running || external) {
                if (applied !== want) runControl(want, "set");
                return;
            }
            // An already running hyprsunset (exec-once, or one left by an
            // earlier shell) is used as it is: never a second instance.
            if (!attachTried) {
                runControl(want, "attach");
                return;
            }
            startHelper(want);
            return;
        }
        if (helper.running) {
            if (helperTemperature !== want) stopHelper();
            return;
        }
        startHelper(want);
    }

    // ---- hyprctl ------------------------------------------------------------------
    // Quickshell's signal() calls kill(processId(), number). A starting
    // QProcess can report PID 0, which would signal the whole process group.
    // Request termination through QProcess until a child PID is available.
    function signalProcess(process, number) {
        if (!process.running) return;
        const pid = process.processId;
        if (Number.isSafeInteger(pid) && pid > 0 && pid <= 2147483647) process.signal(number);
        else process.running = false;
    }
    function controlTimedOut() {
        if (!control.running) { finishControl(); return; }
        controlGate.expired = true;
        signalProcess(control, 9);
    }
    function controlStarted() {
        if (controlGate.expired) signalProcess(control, 9);
    }
    function runControl(kelvin, purpose) {
        if (destroying || controlPending()) return false;
        controlGate.launching = true;
        // Reconcile cannot start a replacement helper while control is pending.
        // Capture the original owner and intent before publishing notifying fields.
        const ownedHelper = helper.running;
        const wasExternal = external;
        const wasAttachTried = attachTried;
        const role = backend, program = programs.hyprctl;
        controlGate.ownedHelper = ownedHelper;
        let dispatched = false, reconsider = false;
        const current = () => !destroying && desired === kelvin && backend === role
            && programs.hyprctl === program && helper.running === ownedHelper
            && external === wasExternal
            && (kelvin === 0 || (supported && liveAdjust && !helperStopping && !gaveUp));
        try {
            // Even the attach-attempt flag can synchronously call reconcile.
            if (purpose === "attach") attachTried = true;
            const command = Logic.hyprctlCommand(program, kelvin);
            if (!command) return false;
            control.purpose = purpose;
            control.kelvin = kelvin;
            control.exitCode = -1;
            controlGate.expired = false;
            control.command = command;
            // A canceled intent is not a failed write. In particular, do not
            // retire a healthy helper or consume an unattempted external attach.
            if (!current()) { reconsider = true; return false; }
            if (kelvin !== 0 && phase !== "on") phase = "starting";
            if (!current()) { reconsider = true; return false; }
            // Arm before launch; a synchronous exit must not rearm it.
            controlDeadline.restart();
            if (!current()) { reconsider = true; return false; }
            dispatched = true;
            controlGate.dispatched = true;
            control.running = true;
            return true;
        } finally {
            if (!dispatched || (destroying && !control.running)) {
                controlDeadline.stop();
                control.purpose = "";
                controlGate.ownedHelper = false;
                controlGate.dispatched = false;
                if (purpose === "attach" && reconsider && !destroying)
                    attachTried = wasAttachTried;
            }
            controlGate.launching = false;
            if (!destroying) {
                if (dispatched && !control.running) Qt.callLater(finishControl);
                else if (reconsider) Qt.callLater(reconcile);
            }
        }
    }
    function finishControl() {
        if (control.running || control.purpose === "" || controlGate.launching || controlGate.finishing) return;
        controlGate.finishing = true;
        try {
            controlDeadline.stop();
            if (destroying) return;
            const ok = control.exitCode === 0;
            const purpose = control.purpose;
            const kelvin = control.kelvin;
            // A late success from our retired helper is not an external attach.
            // Its exit path owns the reset and bounded retry, even on failure.
            if (controlGate.ownedHelper && !helper.running) return;
            if (ok) {
                if (!helper.running) external = true;
                if (destroying) return;
                applied = kelvin;
                if (destroying) return;
                phase = kelvin ? "on" : "off";
                if (!destroying && !gaveUp) message = "";
            } else if (helper.running) {
                // A failed live write leaves its effect uncertain. The
                // startup temperature is not proof of the current filter:
                // it might have been changed by a previous successful write.
                // Retire this owned helper even if its startup value equals
                // desired; the next helper starts from a known temperature.
                controlBroken = true;
                if (!destroying && !helperStopping) stopHelper();
            } else if (purpose !== "attach") {
                // The other hyprsunset went away; its filter went with it.
                external = false;
                if (destroying) return;
                applied = 0;
                if (!destroying) attachTried = false;
            }
        } finally {
            control.purpose = "";
            controlGate.ownedHelper = false;
            controlGate.dispatched = false;
            controlGate.finishing = false;
            if (!destroying) Qt.callLater(reconcile);
        }
    }
    Process {
        id: control
        objectName: "nightLightControl"
        property string purpose: ""
        property int kelvin: 0
        property int exitCode: -1
        onStarted: night.controlStarted()
        onExited: (exitCode, exitStatus) => control.exitCode = exitStatus === 0 ? exitCode : -1
        onRunningChanged: if (!running) Qt.callLater(night.finishControl)
    }
    Timer {
        id: controlDeadline
        interval: 5000
        onTriggered: night.controlTimedOut()
    }

    // ---- Helper process ---------------------------------------------------------------
    function startHelper(kelvin) {
        if (destroying || helper.running || helperGate.pending || helperPending()) return;
        const role = backend, program = programs[role];
        helperGate.launching = true;
        let dispatched = false;
        try {
            const command = Logic.helperCommand(role, program, kelvin);
            if (!command) {
                giveUp("야간 모드 도우미 실행 명령을 만들 수 없습니다. 프로그램 경로를 확인하세요.");
                return;
            }
            helperTemperature = kelvin;
            helperReady = false;
            helperStopping = false;
            helperGate.stopSignal = 0;
            helperGate.started = false;
            helperGate.startExpired = false;
            helperGate.role = role;
            helperGate.program = program;
            helperStarted = Date.now();
            phase = "starting";
            helper.command = command;
            // QProcess can exist before its started signal. Bound startup
            // separately from the post-start stability interval.
            settle.interval = 8000;
            settle.restart();
            // A synchronous observer may disable or change the filter.
            if (destroying || !supported || desired !== kelvin || backend !== role || programs[role] !== program) {
                settle.stop();
                Qt.callLater(reconcile);
                return;
            }
            helperGate.pending = true;
            dispatched = true;
            helper.running = true;
        } finally {
            helperGate.launching = false;
            // running=false can also be a deferred PostReloadHook launch.
            // The actual exit signal or the bounded startup deadline owns retirement.
            if (dispatched && helper.running) Qt.callLater(reconcile);
        }
    }
    function stopHelper() {
        if (!helper.running || helperStopping) return;
        helperGate.stopSignal = 15;
        helperStopping = true;
        settle.stop();
        // Reserve the deadline before signalling: synchronous retirement
        // must be able to stop it, not leave it armed for the next child.
        if (!helper.running || !helperStopping) return;
        stopDeadline.restart();
        if (helper.running && helperStopping) signalProcess(helper, helperGate.stopSignal);
    }
    function helperTimedOut() {
        if (!helper.running || !helperStopping) return;
        helperGate.stopSignal = 9;
        signalProcess(helper, 9);
    }
    function helperStartedProcess() {
        if (destroying || helperStopping || helperGate.startExpired) {
            signalProcess(helper, helperGate.startExpired ? 9 : helperGate.stopSignal || 15);
            return;
        }
        if (!helperGate.pending || helperGate.retiring || helperGate.started || !helper.running) return;
        if (!supported || desired === 0 || backend !== helperGate.role
                || programs[backend] !== helperGate.program) { stopHelper(); return; }
        helperGate.started = true;
        helperStarted = Date.now();
        if (destroying || helperStopping || !helper.running || !helperGate.pending) return;
        settle.interval = 1500;
        if (!destroying && !helperStopping && helper.running && helperGate.pending) settle.restart();
    }
    function settleHelper() {
        if (destroying || helperStopping || helperGate.retiring || helperGate.settling
                || !helperGate.pending || helperGate.startExpired || helperReady) return;
        if (!helperGate.started) {
            // The startup deadline expired, not the stability interval.
            // Cancel a pending launch and kill a late started child safely.
            helperGate.startExpired = true;
            settle.stop();
            if (helper.running) signalProcess(helper, 9);
            else helper.running = false;
            if (!helper.running) Qt.callLater(helperExited);
            return;
        }
        const current = () => !destroying && !helperStopping && helper.running
            && helperGate.pending && helperGate.started && !helperGate.retiring;
        if (!current()) return;
        helperGate.settling = true;
        try {
            applied = helperTemperature;
            if (!current()) return;
            phase = "on";
            if (!current()) return;
            if (!gaveUp) message = "";
            if (!current()) return;
            helperReady = true;
        } finally {
            helperGate.settling = false;
            if (!destroying) Qt.callLater(reconcile);
        }
    }
    function helperExited() {
        if (helper.running || !helperGate.pending || helperGate.launching || helperGate.retiring) return;
        helperGate.retiring = true;
        try {
            const expected = helperStopping;
            settle.stop();
            stopDeadline.stop();
            helperReady = false;
            // The compositor resets gamma/CTM when the helper's client goes away.
            applied = 0;
            helperStopping = false;
            helperGate.stopSignal = 0;
            helperGate.started = false;
            helperGate.startExpired = false;
            if (destroying) return;
            if (expected || desired === 0) {
                if (desired === 0) phase = "off";
                return;
            }
            // Unexpected: restart a few times with growing pauses, then stop visibly.
            failures = Date.now() - helperStarted > 30000 ? 1 : failures + 1;
            if (failures > Logic.maxRestarts) {
                giveUp("야간 모드 도우미(" + backend + ")가 계속 종료되어 멈췄습니다. 설치 상태와 컴포지터 지원을 확인한 뒤 다시 시도하세요.");
                return;
            }
            phase = "starting";
            message = "야간 모드 도우미가 종료되어 다시 시작합니다…";
            retryTimer.interval = Logic.restartDelay(failures);
            retryTimer.restart();
        } finally {
            helperGate.pending = false;
            helperGate.retiring = false;
            // Reconcile the newest settings only after all old fields retire.
            if (!destroying) Qt.callLater(reconcile);
        }
    }
    function giveUp(text) {
        gaveUp = true;
        retryTimer.stop();
        phase = "failed";
        message = text;
    }
    Process {
        id: helper
        objectName: "nightLightHelper"
        onStarted: night.helperStartedProcess()
        onRunningChanged: if (!running) Qt.callLater(night.helperExited)
    }
    // Bound startup, then wait the full stability interval after started.
    Timer {
        id: settle
        objectName: "nightLightSettle"
        interval: 1500
        onTriggered: night.settleHelper()
    }
    Timer {
        id: stopDeadline
        interval: 2000
        onTriggered: night.helperTimedOut()
    }
    Timer {
        id: retryTimer
        objectName: "nightLightRetry"
        onTriggered: night.reconcile()
    }
    // ---- Clock -------------------------------------------------------------------------
    Timer {
        objectName: "nightLightClock"
        interval: night.plan.ramping ? 10000 : 30000
        repeat: true
        running: night.supported && (night.settings.enabled || night.applied !== 0)
        onTriggered: {
            night.now = Date.now();
            if (night.override && !Logic.overrideActive(night.override, night.now)) night.override = null;
        }
    }

    // Leave the display neutral: ending the helper resets it; a hyprsunset we
    // did not start is told to show identity instead. Detached, because this
    // object (and its Process) is going away with the shell.
    property var runDetached: command => Quickshell.execDetached(command)
    function shutdown() {
        if (destroying) return;
        // A successful external control may have exited before its deferred
        // completion publishes applied/external. Capture that result before
        // notifying destruction; a synchronous observer may retire it.
        const completedExternal = backend === "hyprsunset" && choice.liveAdjust
            && controlGate.dispatched && !controlGate.ownedHelper && !control.running
            && control.purpose !== "" && control.exitCode === 0;
        const reset = backend === "hyprsunset" && choice.liveAdjust
            && (completedExternal ? control.kelvin !== 0 : (external || helper.running) && applied !== 0);
        const identity = reset ? Logic.hyprctlCommand(programs.hyprctl, 0) : null;
        destroying = true;
        stopProbe();
        retryTimer.stop();
        settle.stop();
        if (identity) runDetached(identity);
        if (helper.running) signalProcess(helper, 15);
        else helper.running = false; // cancel a deferred targetRunning request
        applied = 0;
        phase = "off";
    }
    Component.onDestruction: shutdown()
}
