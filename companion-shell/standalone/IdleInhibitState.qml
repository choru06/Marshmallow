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
    onSessionAllowedChanged: if (!sessionAllowed) revoke()
    function revoke() {
        if (!busy) return false;
        if (mode==="screen") return releaseScreen("세션 상태가 변경되어 화면 유휴 억제를 해제했습니다.");
        if (phase==="stopping") return false;
        return stopSystem("세션 상태가 변경되어 시스템 유휴 억제를 해제합니다.");
    }
    property string mode: ""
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
    onScreenAvailableChanged: if (!screenAvailable && mode === "screen") releaseScreen("화면 유휴 억제 프로토콜 연결이 종료되었습니다.")
    function stillStarting(generation, kind) {
        return generation===ticket && phase==="starting" && mode===kind && sessionAllowed
            && (kind!=="screen" || screenAvailable);
    }
    function startScreen(duration) {
        if (busy || !sessionAllowed || !screenAvailable || ![15,30,60].includes(duration)) return false;
        const generation=++ticket;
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
        lastScreenTick=Date.now();
        if (!stillStarting(generation,"screen")) return false;
        screenDeadline=lastScreenTick+duration*60000;
        if (!stillStarting(generation,"screen")) return false;
        message=duration+"분 동안 화면 유휴 억제 요청 중 (컴포지터 정책에 따름)";
        if (!stillStarting(generation,"screen")) return false;
        phase="active";
        return generation===ticket && screenRequested;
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
        if (!screenRequested || !Number.isFinite(now)) return;
        if (now<lastScreenTick) screenDeadline-=lastScreenTick-now;
        lastScreenTick=now;
        if (now>=screenDeadline) releaseScreen("화면 유휴 억제 시간이 끝났습니다.");
    }
    function tickSystem(now) {
        if (mode!=="system" || phase!=="active" || !Number.isFinite(now)) return;
        if (now<lastSystemTick) systemDeadline-=lastSystemTick-now;
        lastSystemTick=now;
        // A wall-clock jump is not evidence that the logind FD was released.
        // Only the helper's terminal reply/exit can change this lease's phase.
    }
    Timer {
        interval:1000
        repeat:true
        running:lease.screenRequested || (lease.mode==="system" && lease.phase==="active")
        onTriggered: {
            const now=Date.now();
            if (lease.screenRequested) lease.tickScreen(now);
            else lease.tickSystem(now);
        }
    }
    property int ticket: 0
    readonly property bool busy: phase !== "idle" || worker.running
    function start(duration) {
        if (busy || !sessionAllowed || ![15,30,60].includes(duration)) return false;
        const generation=++ticket;
        phase="starting";
        if (generation!==ticket || phase!=="starting") return false;
        mode="system";
        if (!stillStarting(generation,"system")) return false;
        minutes=duration;
        if (!stillStarting(generation,"system")) return false;
        message="유휴 절전 억제를 요청하는 중입니다.";
        if (!stillStarting(generation,"system")) return false;
        worker.command=[executable,"--idle-inhibit",String(duration)];
        // Property changes above may synchronously revoke this lease.
        if (!stillStarting(generation,"system")) return false;
        worker.running=true;
        if (generation===ticket && phase==="starting") startup.restart();
        return generation===ticket && (phase==="starting" || phase==="active");
    }
    function stop() {
        if (mode==="screen") return releaseScreen("화면 유휴 억제 요청을 해제했습니다.");
        return stopSystem("유휴 절전 억제를 해제하는 중입니다.");
    }
    function stopSystem(notice) {
        if (phase==="idle" || phase==="stopping") return false;
        phase="stopping";
        startup.stop();
        message=notice;
        if (worker.running) { worker.signal(15); shutdown.restart(); }
        else finish(ticket);
        return true;
    }
    function accept(line) {
        if (mode!=="system" || phase==="idle" || phase==="stopping") return;
        let value;
        try {value=JSON.parse(line);} catch (_) {return;}
        if (!value || value.version!==1 || value.kind!=="idle-inhibit") return;
        if (value.state==="active" && phase==="starting" && value.minutes===minutes) {
            const generation=ticket;
            startup.stop();
            lastSystemTick=Date.now();
            if (!stillStarting(generation,"system")) return;
            systemDeadline=lastSystemTick+minutes*60000;
            if (!stillStarting(generation,"system")) return;
            message=minutes+"분 동안 시스템 유휴 절전 억제 중";
            if (!stillStarting(generation,"system")) return;
            phase="active";
        } else if (["expired","unavailable","cancelled"].includes(value.state)) {
            startup.stop();
            phase="stopping";
            shutdown.restart();
            message=value.state==="expired"?"유휴 절전 억제가 끝났습니다."
                :value.state==="unavailable"?"유휴 절전 억제를 사용할 수 없습니다.":"유휴 절전 억제를 해제했습니다.";
        }
    }
    function finish(generation) {
        if (generation!==ticket || worker.running || phase==="idle") return;
        startup.stop();
        shutdown.stop();
        if (phase==="starting" || phase==="active") message="유휴 절전 억제 연결이 종료되었습니다.";
        else if (message==="유휴 절전 억제를 해제하는 중입니다.") message="유휴 절전 억제를 해제했습니다.";
        else if (message==="세션 상태가 변경되어 시스템 유휴 억제를 해제합니다.")
            message="세션 상태가 변경되어 시스템 유휴 억제를 해제했습니다.";
        mode="";
        minutes=0;
        systemDeadline=0;
        lastSystemTick=0;
        phase="idle";
    }
    Process {
        id: worker
        objectName:"idleInhibitWorker"
        stdinEnabled:true
        stdout: SplitParser {onRead: line=>lease.accept(line)}
        // The process may be reported started after the requested lease
        // was revoked. Do not let it acquire or retain the logind inhibitor.
        onStarted: {
            if (!lease.sessionAllowed || lease.mode!=="system" || !["starting","active"].includes(lease.phase)) {
                worker.signal(15);
                if (lease.phase==="stopping") shutdown.restart();
            }
        }
        onRunningChanged: if (!running && lease.phase!=="idle") {
            const generation=lease.ticket;
            Qt.callLater(()=>lease.finish(generation));
        }
    }
    Timer {
        id: startup
        interval: 7000
        onTriggered: {
            if (lease.phase!=="starting") return;
            lease.message="유휴 절전 억제 응답이 없습니다.";
            lease.phase="stopping";
            if (worker.running) { worker.signal(15); shutdown.restart(); }
            else lease.finish(lease.ticket);
        }
    }
    Timer {
        id: shutdown
        objectName:"idleInhibitShutdown"
        interval:2000
        onTriggered:if (worker.running && lease.phase==="stopping") worker.signal(9)
    }
}
