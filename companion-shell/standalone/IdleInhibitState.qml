// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import Quickshell.Io

// Shared by all outputs. Never replay after exit or after a shell restart.
Scope {
    id: lease
    property string executable: Quickshell.env("MARSHMALLOW_DAEMON") || "marshmallow-daemon"
    property string phase: "idle"
    property string message: ""
    property int minutes: 0
    property bool screenAvailable: false
    property bool sessionAllowed: true
    readonly property var launchGate: ({attempt:null,retiring:false})
    onSessionAllowedChanged: if (!sessionAllowed) revoke()
    function revoke() {
        if (launchGate.attempt) launchGate.attempt.retired=true;
        if (!busy) return false;
        if (mode==="screen") return releaseScreen("세션 상태가 변경되어 화면 유휴 억제를 해제했습니다.");
        if (phase==="stopping") return false;
        return stopSystem("세션 상태가 변경되어 시스템 유휴 억제를 해제합니다.");
    }
    property string mode: ""
    // The screen request and the approximate system readout use elapsed
    // monotonic milliseconds, never calendar time. The daemon still owns
    // the actual system inhibitor deadline. Session loss revokes either.
    ElapsedTimer { id: elapsedClock; objectName: "idleInhibitElapsedClock" }
    property double screenDeadline: 0
    property double lastScreenTick: 0
    // The system helper owns its actual monotonic deadline. These values
    // are only a local, approximate readout after its active acknowledgement.
    property double systemDeadline: 0
    property double lastSystemTick: 0
    readonly property int remainingMinutes: phase !== "active" ? 0
        : mode === "screen" ? Math.max(0, Math.ceil((screenDeadline-lastScreenTick)/60000))
        : mode === "system" ? Math.max(0, Math.ceil((systemDeadline-lastSystemTick)/60000)) : 0
    readonly property bool screenRequested: mode === "screen" && phase === "active" && screenAvailable && sessionAllowed
    onScreenAvailableChanged: if (!screenAvailable) {
        const attempt=launchGate.attempt;
        if (attempt && attempt.kind==="screen") attempt.retired=true;
        if (mode==="screen") releaseScreen("화면 유휴 억제 프로토콜 연결이 종료되었습니다.");
        else if (attempt && attempt.kind==="screen" && phase==="starting")
            stopSystem("화면 유휴 억제 프로토콜 연결이 종료되었습니다.");
    }
    function stillStarting(generation, kind) {
        return generation===ticket && phase==="starting" && mode===kind && sessionAllowed
            && (!launchGate.attempt || !launchGate.attempt.retired)
            && (kind!=="screen" || screenAvailable);
    }
    function startScreen(duration) {
        if (busy || launchGate.attempt || launchGate.retiring || !sessionAllowed || !screenAvailable || ![15,30,60].includes(duration)) return false;
        const attempt={retired:false,kind:"screen"};
        launchGate.attempt=attempt;
        try {
            const generation=++ticket;
            if (attempt.retired || !sessionAllowed || !screenAvailable) return false;
            phase="starting";
            if (generation!==ticket || phase!=="starting") return false;
            if (!sessionAllowed || !screenAvailable) {
                stopSystem("화면 유휴 억제 연결이 변경되었습니다.");
                return false;
            }
            mode="screen";
            if (!stillStarting(generation,"screen")) return false;
            minutes=duration;
            if (!stillStarting(generation,"screen")) return false;
            elapsedClock.restart();
            lastScreenTick=0;
            if (!stillStarting(generation,"screen")) return false;
            screenDeadline=lastScreenTick+duration*60000;
            if (!stillStarting(generation,"screen")) return false;
            message=duration+"분 동안 화면 유휴 억제 요청 중 (컴포지터 정책에 따름)";
            if (!stillStarting(generation,"screen")) return false;
            phase="active";
            return !attempt.retired && generation===ticket && screenRequested;
        } finally {
            launchGate.attempt=null;
        }
    }
    function releaseScreen(notice) {
        if (mode!=="screen" || phase==="stopping") return false;
        // Invalidate the visible screen request before clearing its fields.
        // Keep the phase busy until all state from the retired lease is gone.
        phase="stopping";
        mode="";
        minutes=0;
        screenDeadline=0;
        lastScreenTick=0;
        message=notice;
        phase="idle";
        return true;
    }
    function tickScreen(now) {
        if (!screenRequested || !Number.isFinite(now) || now<lastScreenTick) return;
        const generation=ticket;
        lastScreenTick=now;
        // Publishing a property can synchronously release this lease and
        // start another. The old timer sample must not expire the new lease.
        if (generation===ticket && screenRequested && now>=screenDeadline)
            releaseScreen("화면 유휴 억제 시간이 끝났습니다.");
    }
    function tickSystem(now) {
        if (mode!=="system" || phase!=="active" || !Number.isFinite(now) || now<lastSystemTick) return;
        lastSystemTick=now;
        // An elapsed readout is not evidence that the logind FD was released.
        // Only the helper's terminal reply/exit can change this lease's phase.
    }
    Timer {
        interval:1000
        repeat:true
        running:lease.screenRequested || (lease.mode==="system" && lease.phase==="active")
        onTriggered: {
            const now=elapsedClock.elapsedMs();
            if (lease.screenRequested) lease.tickScreen(now);
            else lease.tickSystem(now);
        }
    }
    property int ticket: 0
    readonly property bool busy: phase !== "idle" || worker.running
    function start(duration) {
        if (busy || launchGate.attempt || launchGate.retiring || !sessionAllowed || ![15,30,60].includes(duration)) return false;
        const attempt={retired:false,kind:"system"};
        launchGate.attempt=attempt;
        try {
            const generation=++ticket;
            if (attempt.retired || !sessionAllowed) return false;
            phase="starting";
            if (generation!==ticket || phase!=="starting") return false;
            mode="system";
            if (!stillStarting(generation,"system")) return false;
            minutes=duration;
            if (!stillStarting(generation,"system")) return false;
            message="유휴 절전 억제를 요청하는 중입니다.";
            if (!stillStarting(generation,"system")) return false;
            worker.command=[executable,"--idle-inhibit",String(duration)];
            // Arm before dispatch so synchronous exit cannot rearm the timer.
            if (!stillStarting(generation,"system")) return false;
            startup.restart();
            if (!stillStarting(generation,"system")) { startup.stop(); return false; }
            worker.running=true;
            return !attempt.retired && generation===ticket && (phase==="starting" || phase==="active");
        } finally {
            launchGate.attempt=null;
        }
    }
    function stop(revoked) {
        if (mode==="screen") return releaseScreen("화면 유휴 억제 요청을 해제했습니다.");
        return stopSystem(revoked === true ? "세션 상태가 변경되어 시스템 유휴 억제를 해제합니다."
            : "유휴 절전 억제를 해제하는 중입니다.");
    }
    // Process.running is true as soon as QProcess exists; its PID may still
    // be 0. Quickshell signal() forwards to kill(pid, signal), where 0
    // targets the process group. Request QProcess termination until the
    // actual child has a positive PID, then use child-only escalation.
    function signalWorker(number) {
        if (!worker.running) return;
        const pid=worker.processId;
        if (Number.isSafeInteger(pid) && pid>0) worker.signal(number);
        else worker.running=false;
    }
    function stopSystem(notice) {
        return beginSystemStop(notice,true,false);
    }
    function beginSystemStop(notice, terminate, lateStart) {
        if (launchGate.retiring || phase==="stopping" || (phase==="idle" && !lateStart)) return false;
        const generation=ticket;
        let awaitExit=false;
        // Publish the stop and arm its watchdog under the same ownership as
        // finish(). A synchronous observer must not finish and start another
        // request while this stack still owns the old worker and timers.
        launchGate.retiring=true;
        try {
            phase="stopping";
            startup.stop();
            message=notice;
            awaitExit=worker.running;
            if (awaitExit) {
                shutdown.restart();
                if (terminate) signalWorker(15);
            }
        } finally {
            launchGate.retiring=false;
        }
        // A running worker's runningChanged handler owns deferred completion.
        if (!awaitExit) finish(generation);
        return true;
    }
    function startedWorker() {
        // A stop/revocation can be requested before the executable starts.
        // Reassert termination once there is a real process to signal.
        if (sessionAllowed && mode==="system" && ["starting","active"].includes(phase)) return;
        if (phase==="idle") {
            beginSystemStop("늦게 시작된 유휴 절전 억제 요청을 종료합니다.",true,true);
            return;
        }
        if (launchGate.retiring) return;
        const generation=ticket;
        launchGate.retiring=true;
        try {
            if (!shutdown.running) shutdown.restart();
            signalWorker(15);
        } finally {
            launchGate.retiring=false;
        }
        if (!worker.running) finish(generation);
    }
    function accept(line) {
        if (mode!=="system" || phase==="idle" || phase==="stopping") return;
        let value;
        try {value=JSON.parse(line);} catch (_) {return;}
        if (!value || value.version!==1 || value.kind!=="idle-inhibit") return;
        if (value.state==="active" && phase==="starting" && value.minutes===minutes) {
            const generation=ticket;
            startup.stop();
            if (!stillStarting(generation,"system")) return;
            elapsedClock.restart();
            if (!stillStarting(generation,"system")) return;
            lastSystemTick=0;
            if (!stillStarting(generation,"system")) return;
            systemDeadline=lastSystemTick+minutes*60000;
            if (!stillStarting(generation,"system")) return;
            message=minutes+"분 동안 시스템 유휴 절전 억제 중";
            if (!stillStarting(generation,"system")) return;
            phase="active";
        } else if (["expired","unavailable","cancelled"].includes(value.state)) {
            beginSystemStop(value.state==="expired"?"유휴 절전 억제가 끝났습니다."
                :value.state==="unavailable"?"유휴 절전 억제를 사용할 수 없습니다.":"유휴 절전 억제를 해제했습니다.",false,false);
        }
    }
    function finish(generation) {
        if (generation!==ticket || worker.running || phase==="idle" || launchGate.retiring) return;
        const previousPhase=phase;
        // Keep terminal ownership while notifying observers. A stop() from
        // messageChanged must not recursively finish and admit a new lease.
        launchGate.retiring=true;
        try {
            phase="stopping";
            startup.stop();
            shutdown.stop();
            if (previousPhase==="starting" || previousPhase==="active") message="유휴 절전 억제 연결이 종료되었습니다.";
            else if (message==="유휴 절전 억제를 해제하는 중입니다.") message="유휴 절전 억제를 해제했습니다.";
            else if (message==="세션 상태가 변경되어 시스템 유휴 억제를 해제합니다.")
                message="세션 상태가 변경되어 시스템 유휴 억제를 해제했습니다.";
            mode="";
            minutes=0;
            systemDeadline=0;
            lastSystemTick=0;
        } finally {
            launchGate.retiring=false;
        }
        phase="idle";
    }
    Process {
        id: worker
        objectName:"idleInhibitWorker"
        stdinEnabled:true
        stdout: SplitParser {onRead: line=>lease.accept(line)}
        onStarted: lease.startedWorker()
        onRunningChanged: if (!running && lease.phase!=="idle") {
            const generation=lease.ticket;
            Qt.callLater(()=>lease.finish(generation));
        }
    }
    Timer {
        id: startup
        objectName:"idleInhibitStartup"
        interval: 7000
        onTriggered: {
            if (lease.phase!=="starting") return;
            lease.stopSystem("유휴 절전 억제 응답이 없습니다.");
        }
    }
    Timer {
        id: shutdown
        objectName:"idleInhibitShutdown"
        interval:2000
        onTriggered:if (worker.running && lease.phase==="stopping") lease.signalWorker(9)
    }
}
