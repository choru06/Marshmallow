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
        return stop(true);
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
    function startScreen(duration) {
        if (busy || !sessionAllowed || !screenAvailable || ![15,30,60].includes(duration)) return false;
        mode="screen";
        minutes=duration;
        lastScreenTick=Date.now();
        screenDeadline=lastScreenTick+duration*60000;
        phase="active";
        message=duration+"분 동안 화면 유휴 억제 요청 중 (컴포지터 정책에 따름)";
        return true;
    }
    function releaseScreen(notice) {
        if (mode!=="screen") return false;
        phase="idle";
        mode="";
        minutes=0;
        screenDeadline=0;
        lastScreenTick=0;
        message=notice;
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
        ++ticket;
        mode="system";
        minutes=duration;
        phase="starting";
        message="유휴 절전 억제를 요청하는 중입니다.";
        worker.command=[executable,"--idle-inhibit",String(duration)];
        startup.restart();
        worker.running=true;
        return true;
    }
    function stop(revoked) {
        if (mode==="screen") return releaseScreen("화면 유휴 억제 요청을 해제했습니다.");
        if (phase==="idle" || phase==="stopping") return false;
        phase="stopping";
        startup.stop();
        message=revoked === true ? "세션 상태가 변경되어 시스템 유휴 억제를 해제합니다."
            : "유휴 절전 억제를 해제하는 중입니다.";
        if (worker.running) { shutdown.restart(); worker.signal(15); }
        else finish(ticket);
        return true;
    }
    function startedWorker() {
        // A stop/revocation can be requested before the executable starts.
        // Reassert termination once there is a real process to signal.
        if (mode!=="system" || phase!=="stopping") return;
        if (!shutdown.running) shutdown.restart();
        worker.signal(15);
    }
    function accept(line) {
        if (mode!=="system" || phase==="idle" || phase==="stopping") return;
        let value;
        try {value=JSON.parse(line);} catch (_) {return;}
        if (!value || value.version!==1 || value.kind!=="idle-inhibit") return;
        if (value.state==="active" && phase==="starting" && value.minutes===minutes) {
            startup.stop();
            lastSystemTick=Date.now();
            systemDeadline=lastSystemTick+minutes*60000;
            phase="active";
            message=minutes+"분 동안 시스템 유휴 절전 억제 중";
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
        phase="idle";
        mode="";
        minutes=0;
        systemDeadline=0;
        lastSystemTick=0;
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
        interval: 7000
        onTriggered: {
            if (lease.phase!=="starting") return;
            lease.message="유휴 절전 억제 응답이 없습니다.";
            lease.phase="stopping";
            if (worker.running) { shutdown.restart(); worker.signal(15); }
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
