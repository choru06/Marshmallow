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
    property int ticket: 0
    readonly property bool busy: phase !== "idle" || worker.running
    function start(duration) {
        if (busy || ![15,30,60].includes(duration)) return false;
        ++ticket;
        minutes=duration;
        phase="starting";
        message="유휴 절전 억제를 요청하는 중입니다.";
        worker.command=[executable,"--idle-inhibit",String(duration)];
        worker.running=true;
        startup.restart();
        return true;
    }
    function stop() {
        if (phase==="idle" || phase==="stopping") return false;
        phase="stopping";
        startup.stop();
        message="유휴 절전 억제를 해제하는 중입니다.";
        if (worker.running) { worker.signal(15); shutdown.restart(); }
        else finish(ticket);
        return true;
    }
    function accept(line) {
        if (phase==="idle" || phase==="stopping") return;
        let value;
        try {value=JSON.parse(line);} catch (_) {return;}
        if (!value || value.version!==1 || value.kind!=="idle-inhibit") return;
        if (value.state==="active" && phase==="starting" && value.minutes===minutes) {
            startup.stop();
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
        phase="idle";
        minutes=0;
    }
    Process {
        id: worker
        objectName:"idleInhibitWorker"
        stdinEnabled:true
        stdout: SplitParser {onRead: line=>lease.accept(line)}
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
