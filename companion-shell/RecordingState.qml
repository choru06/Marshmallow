// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import Quickshell.Io
import "CaptureHistory.js" as History
import "RecordingOptions.js" as Options

// One recording lease across every output. No restart or automatic retries.
Scope {
    id: recording
    property bool allowed: false
    property bool nativeMode: false
    property string phase: "idle"
    readonly property bool busy: phase !== "idle" || worker.running
    readonly property bool stoppable: busy && phase !== "stopping" && !exitSeen && worker.running
    readonly property string statusLabel: phase === "recording" ? "녹화 중"
        : phase === "stopping" ? "녹화 종료 중" : busy ? "녹화 준비" : ""
    property string message: ""
    // Choices for the next portal recording (RecordingSheet.qml). The native
    // backend records one silent screen and ignores them.
    property string audioChoice: "none"
    property string targetKind: "monitor"
    property bool multipleSources: false
    readonly property string optionSummary: nativeMode ? "자체 화면 · 소리 없음"
        : Options.summary({audio:audioChoice,target:targetKind,multiple:multipleSources})
    // The choices of the recording in progress, fixed at start.
    property var activeOptions: ({audio:"none",target:"monitor",multiple:false})
    property var activeStreams: []
    // The last finished recording for the top-bar report:
    // {serial, kind:"saved"|"error", text, path}. A cancel leaves none.
    property var lastResult: null
    property int resultSerial: 0
    function dismissResult(serial) {
        if (lastResult && (serial===undefined || lastResult.serial===serial)) lastResult=null;
    }
    property string lastPath: ""
    property var recentRecordings: []
    readonly property bool resultBusy: resultWorker.running
    property var resultTarget: null
    property string resultKind: ""
    property var resultInfo: null
    property int resultEpoch: 0
    property int resultTicket: 0
    // Own result inspection/playback from first publication through completion.
    // The worker's running property alone does not cover either boundary.
    readonly property var resultGate: ({attempt:null})
    onRecentRecordingsChanged: {
        const attempt=resultGate.attempt;
        if (attempt && lookupRecording(attempt.target.path)!==attempt.target) attempt.retired=true;
        const info=resultInfo;
        if (info && info.target && lookupRecording(info.target.path)!==info.target) resultInfo=null;
    }
    property int elapsed: 0
    property double startedAt: 0
    readonly property string elapsedLabel: String(Math.floor(elapsed / 60)).padStart(2, "0")
        + ":" + String(elapsed % 60).padStart(2, "0")
    property var terminal: null
    property string stopReason: ""
    function stopLimitLabel() {
        return stopReason === "time-limit" ? "30분 녹화 제한" : stopReason === "size-limit" ? "녹화 용량 제한"
            : stopReason === "space-limit" ? "저장 공간 한도" : "";
    }
    property bool aborting: false
    property bool shutdownArmed: false
    property bool exitSeen: false
    property int exitCode: -1
    property int exitStatus: -1
    property int generation: 0
    // A non-notifying attempt latch covers synchronous changes even before
    // phase becomes busy. Recovery must not revive a retired start.
    readonly property var launchGate: ({attempt:null})
    // Completion remains owned until all synchronous publication callbacks return.
    readonly property var finishGate: ({attempt:null})
    // A manual stop may be requested before the child has a usable PID.
    readonly property var stopGate: ({manual:false,expired:false})
    onAllowedChanged: if (!allowed) {
        retireFinish("화면이 잠겼거나 녹화 환경이 바뀌었습니다.");
        if (launchGate.attempt) launchGate.attempt.retired = true;
        if (resultGate.attempt) resultGate.attempt.retired = true;
        resultEpoch++;
        resultInfo=null;
        if (busy) abort("화면이 잠겼거나 녹화 환경이 바뀌었습니다.");
    }
    onNativeModeChanged: {
        retireFinish("녹화 환경이 바뀌었습니다.");
        if (launchGate.attempt) launchGate.attempt.retired = true;
        if (busy) abort("녹화 환경이 바뀌었습니다.");
    }
    function startCurrent(attempt, ticket) {
        return launchGate.attempt === attempt && !attempt.retired && allowed
            && ticket === generation && phase === "selecting" && !aborting && !exitSeen;
    }

    function start() {
        if (!allowed || busy || resultBusy || resultGate.attempt || launchGate.attempt || finishGate.attempt) return false;
        const chosen=nativeMode ? {audio:"none",target:"monitor",multiple:false}
            : {audio:audioChoice,target:targetKind,multiple:multipleSources};
        const extra=nativeMode ? [] : Options.commandArgs(chosen);
        if (!extra) return false;
        const attempt = {retired:false};
        launchGate.attempt = attempt;
        let dispatched = false;
        const ticket = ++generation;
        try {
            resultInfo=null;
            terminal=null;
            stopReason="";
            aborting=false;
            exitSeen=false;
            shutdownArmed=false;
            stopGate.manual=false;
            stopGate.expired=false;
            exitCode=-1;
            exitStatus=-1;
            elapsed=0;
            startedAt=0;
            activeOptions=chosen;
            activeStreams=[];
            lastResult=null;
            if (attempt.retired || !allowed) return false;
            phase="selecting";
            if (!startCurrent(attempt,ticket)) return false;
            message=nativeMode ? "자체 녹화 요청을 보내고 있습니다." : Options.selectingMessage(chosen);
            if (!startCurrent(attempt,ticket)) return false;
            worker.command=["python3","-B",Quickshell.shellPath(nativeMode ? "native_record.py" : "portal_record.py"),"--shell"].concat(extra);
            if (!startCurrent(attempt,ticket)) return false;
            startup.ticket=ticket;
            startup.restart();
            preparation.interval=nativeMode ? 25000 : 285000;
            preparation.restart();
            if (!startCurrent(attempt,ticket)) return false;
            dispatched = true;
            worker.running=true;
            return !attempt.retired && !aborting;
        } finally {
            if (!dispatched) {
                startup.stop();
                preparation.stop();
                if (phase !== "idle") {
                    abort("화면이 잠겼거나 녹화 환경이 바뀌었습니다.");
                    finish(ticket);
                }
            }
            launchGate.attempt = null;
        }
    }
    function transitionCurrent(ticket, expected) {
        return generation===ticket && allowed && !aborting && !finishGate.attempt && phase===expected;
    }
    function stop() {
        if (!stoppable || !allowed || aborting || finishGate.attempt) return false;
        const ticket=generation;
        phase="stopping";
        if (!transitionCurrent(ticket,"stopping")) return false;
        message="녹화를 종료하고 있습니다.";
        if (!transitionCurrent(ticket,"stopping")) return false;
        preparation.stop();
        if (!transitionCurrent(ticket,"stopping")) return false;
        stopGate.manual=true;
        armShutdown();
        if (!transitionCurrent(ticket,"stopping") || exitSeen || !worker.running) return false;
        signalWorker(2,ticket);
        return true;
    }
    // Quickshell can report running while QProcess has no positive PID.
    // Never forward that PID to Unix kill(): zero targets the process group.
    function signalWorker(number, ticket = generation) {
        if (ticket!==generation || exitSeen || !worker.running) return false;
        const pid=worker.processId;
        if (Number.isSafeInteger(pid) && pid>0 && pid<=2147483647) {
            if (number===2) stopGate.manual=false;
            worker.signal(number);
        } else worker.running=false;
        return true;
    }
    function abort(reason) {
        retireFinish(reason);
        if (!busy || aborting) return false;
        const ticket=generation;
        aborting=true;
        phase="stopping";
        message=reason;
        preparation.stop();
        if (worker.running) {
            armShutdown();
            signalWorker(15,ticket);
        }
        return true;
    }
    function handleStarted() {
        const ticket=generation;
        if (phase==="stopping" && stopGate.expired) {
            signalWorker(9,ticket);
            return;
        }
        if (!aborting && allowed && phase !== "idle") {
            if (phase==="stopping" && stopGate.manual) signalWorker(2,ticket);
            return;
        }
        if (phase === "idle") {
            // A start that was reported missing can still arrive late.
            // Reacquire the stopping state solely to drain that process.
            // No recording result from it may be published.
            aborting = true;
            terminal = null;
            exitSeen = false;
            exitCode = -1;
            exitStatus = -1;
            shutdownArmed = false;
            phase = "stopping";
            message = "늦게 시작된 녹화 요청을 종료합니다.";
        } else if (!aborting) {
            abort("화면이 잠겼거나 녹화 환경이 바뀌었습니다.");
            return;
        }
        if (ticket!==generation) return;
        armShutdown();
        signalWorker(stopGate.expired ? 9 : 15,ticket);
    }
    function armShutdown() {
        // The first stop owns the deadline. Progress and terminal lines may
        // not extend it or recreate it after process exit.
        if (exitSeen || shutdownArmed || stopGate.expired || finishGate.attempt || phase!=="stopping") return;
        const ticket=generation;
        shutdown.ticket=ticket;
        if (ticket!==generation || exitSeen || phase!=="stopping" || finishGate.attempt) return;
        shutdownArmed=true;
        if (!exitSeen && generation===ticket && phase==="stopping" && !finishGate.attempt)
            shutdown.start();
    }
    function expireShutdown(ticket) {
        if (ticket!==generation || exitSeen || phase!=="stopping") return;
        // Preserve the expired deadline even if the child has no PID yet.
        stopGate.expired=true;
        aborting=true;
        if (ticket!==generation || exitSeen || phase!=="stopping") return;
        message="녹화 종료 시간이 초과되었습니다. 저장 폴더를 확인하세요.";
        signalWorker(9,ticket);
    }
    function checkLaunch(ticket) {
        if (ticket===generation && phase!=="idle" && !worker.running && !exitSeen)
            finish(ticket);
    }
    function workerStateChanged(ticket) {
        if (ticket!==generation || worker.running || phase==="idle" || finishGate.attempt) return;
        // FailedToStart has no exited signal. A late failure must rearm the
        // watchdog; a normal exit can still cancel it and drain final stdout.
        if (!exitSeen) {
            startup.ticket=ticket;
            startup.restart();
        } else if (!drain.running) {
            // exited may precede running=false by longer than the drain.
            drain.ticket=ticket;
            drain.restart();
        }
    }
    function validPath(path, nativeBackend) {
        if (typeof path!=="string" || path.length>4096 || !path.startsWith("/")
                || /[\x00-\x1f\x7f]/.test(path)) return false;
        const parts=path.split("/");
        if (parts.length<3 || !parts.slice(1).every(part=>part && part!=="." && part!=="..")
                || parts[parts.length-2]!=="Recordings") return false;
        const filename=parts[parts.length-1];
        const portal=/^marshmallow-\d{8}-\d{6}-[0-9a-f]{32}\.webm$/.test(filename);
        const local=/^marshmallow-native-[0-9]{1,20}-[0-9]{9}-[0-9]{1,10}-[0-9]{1,20}\.webm$/.test(filename);
        return nativeBackend===undefined ? portal || local : nativeBackend ? local : portal;
    }
    function accept(line) {
        if (!busy || !allowed || finishGate.attempt || terminal || aborting || typeof line!=="string" || line.length>8192) return;
        let value;
        try { value=JSON.parse(line); } catch (_) { return; }
        if (!value || Array.isArray(value) || typeof value!=="object") return;
        const ticket=generation;
        if (nativeMode && value.phase==="selecting" && phase==="selecting") {
            message="20초 안에 Super+Alt+R(기본 단축키)을 눌러 녹화를 승인하세요. 소리는 녹음하지 않습니다.";
        } else if (value.phase==="connecting" && phase==="selecting") {
            if (exitSeen) return;
            phase="connecting";
            if (!transitionCurrent(ticket,"connecting") || exitSeen) return;
            activeStreams=Array.isArray(value.streams) ? value.streams.slice(0,4) : [];
            if (!transitionCurrent(ticket,"connecting") || exitSeen) return;
            message="녹화 연결 중";
            if (!transitionCurrent(ticket,"connecting") || exitSeen) return;
            preparation.interval=30000;
            if (transitionCurrent(ticket,"connecting") && !exitSeen) preparation.restart();
        } else if (value.phase==="recording" && phase==="connecting") {
            if (exitSeen) return;
            phase="recording";
            if (!transitionCurrent(ticket,"recording") || exitSeen) return;
            startedAt=Date.now();
            if (!transitionCurrent(ticket,"recording") || exitSeen) return;
            preparation.stop();
            if (transitionCurrent(ticket,"recording") && !exitSeen)
                message=Options.recordingMessage(activeOptions,activeStreams);
        } else if (value.phase==="stopping" && ["connecting","recording","stopping"].includes(phase)) {
            phase="stopping";
            if (!transitionCurrent(ticket,"stopping")) return;
            preparation.stop();
            if (!transitionCurrent(ticket,"stopping")) return;
            if (!stopReason && ["manual","time-limit","size-limit","space-limit"].includes(value.reason))
                stopReason=value.reason;
            if (!transitionCurrent(ticket,"stopping")) return;
            const limit=stopLimitLabel();
            message=limit ? limit + "에 도달하여 영상을 저장하고 있습니다." : "녹화 영상을 저장하고 있습니다.";
            if (transitionCurrent(ticket,"stopping")) armShutdown();
        } else if (value.phase==="saved" && phase==="stopping" && validPath(value.path,nativeMode)) {
            terminal={phase:"saved",path:value.path};
        } else if (value.phase==="cancelled") {
            terminal={phase:"cancelled"};
        } else if (value.phase==="error") {
            terminal={phase:"error",message:typeof value.message==="string" ? value.message.slice(0,256) : ""};
        }
        // Keep the lease until exit, even when a terminal line arrives first.
        if (terminal && generation===ticket && allowed && !aborting && !finishGate.attempt && phase!=="idle") {
            phase="stopping";
            if (!transitionCurrent(ticket,"stopping")) return;
            preparation.stop();
            if (transitionCurrent(ticket,"stopping")) armShutdown();
        }
    }
    function retireFinish(reason) {
        const attempt=finishGate.attempt;
        if (attempt && !attempt.retired) {
            attempt.retired=true;
            attempt.reason=reason;
        }
    }
    function finishCurrent(attempt) {
        return finishGate.attempt===attempt && !attempt.retired && allowed && !aborting
            && generation===attempt.ticket && nativeMode===attempt.nativeMode;
    }
    function finish(ticket) {
        if (ticket!==generation || worker.running || phase==="idle" || finishGate.attempt) return;
        const attempt={ticket:ticket,nativeMode:nativeMode,retired:false,reason:"",
            previousPath:lastPath,previousRows:recentRecordings, publishedPath:null,publishedRows:null};
        const receipt=terminal;
        const succeeded=exitSeen && exitStatus===0 && exitCode===0;
        const limit=stopLimitLabel();
        finishGate.attempt=attempt;
        try {
            startup.stop(); preparation.stop(); shutdown.stop(); drain.stop();
            if (finishCurrent(attempt)) {
                if (succeeded && receipt && receipt.phase==="saved") {
                    attempt.publishedPath=receipt.path;
                    lastPath=receipt.path;
                    if (finishCurrent(attempt)) {
                        // Snapshot at the actual history write: a path observer may
                        // have independently changed the history before this point.
                        attempt.previousRows=recentRecordings;
                        attempt.publishedRows=History.remember(attempt.previousRows,{path:receipt.path,savedAt:Date.now()});
                        recentRecordings=attempt.publishedRows;
                    }
                    if (finishCurrent(attempt))
                        message=limit ? limit + "에 도달하여 녹화 영상을 저장했습니다." : "녹화 영상을 저장했습니다.";
                } else if (succeeded && receipt && receipt.phase==="cancelled") {
                    message="녹화를 취소했습니다.";
                } else {
                    message=receipt && receipt.phase==="error" && receipt.message
                        ? receipt.message : "녹화를 확인하지 못했습니다. 저장 폴더를 확인하세요.";
                }
            }
            terminal=null;
            stopReason="";
            startedAt=0;
            phase="idle";
        } finally {
            // A lock or backend change may have happened in ANY property
            // notification, including the final idle notification. Roll back
            // only our own projection, never remove the file from disk.
            if (!finishCurrent(attempt)) {
                if (attempt.publishedRows && recentRecordings===attempt.publishedRows)
                    recentRecordings=attempt.previousRows;
                if (attempt.publishedPath!==null && lastPath===attempt.publishedPath)
                    lastPath=attempt.previousPath;
                if (attempt.reason) message=attempt.reason;
            }
            const saved=attempt.publishedPath!==null && lastPath===attempt.publishedPath;
            const cancelled=!saved && succeeded && !!receipt && receipt.phase==="cancelled" && !attempt.retired;
            finishGate.attempt=null;
            if (!cancelled) {
                const kind=saved ? "saved" : "error";
                lastResult={serial:++resultSerial,kind:kind,path:saved ? attempt.publishedPath : "",
                    text:Options.resultText(kind,attempt.publishedPath,limit ? limit + "에 도달하여" : "",message)};
            }
        }
    }
    function lookupRecording(path) {
        return validPath(path) ? History.find(recentRecordings,path) : null;
    }
    function canUseResult(path) {
        return allowed && !busy && !resultBusy && !launchGate.attempt && !resultGate.attempt && !finishGate.attempt
            && !!lookupRecording(path);
    }
    function openFolder(path) {
        const target=path===undefined ? lastPath : path;
        if (!canUseResult(target)) return false;
        Quickshell.execDetached(["xdg-open", target.slice(0,target.lastIndexOf("/"))]);
        return true;
    }
    function copyPath(path) {
        const target=path===undefined ? lastPath : path;
        if (!canUseResult(target)) return false;
        Quickshell.clipboardText=target;
        message="영상 경로를 복사했습니다.";
        return true;
    }
    function resultCurrent(attempt) {
        return resultGate.attempt===attempt && !attempt.retired && allowed
            && attempt.epoch===resultEpoch && lookupRecording(attempt.target.path)===attempt.target;
    }
    function releaseResult(attempt) {
        if (resultGate.attempt!==attempt) return;
        resultTarget=null;
        resultKind="";
        resultGate.attempt=null;
    }
    function runResult(kind,path) {
        if (!["inspect","play"].includes(kind) || !canUseResult(path)) return false;
        const attempt={target:lookupRecording(path),kind:kind,epoch:resultEpoch,retired:false,finishing:false};
        resultGate.attempt=attempt;
        let dispatched=false;
        try {
            resultTarget=attempt.target;
            resultKind=kind;
            resultTicket=attempt.epoch;
            if (kind==="inspect") resultInfo=null;
            if (!resultCurrent(attempt) || busy || launchGate.attempt || resultWorker.running) return false;
            dispatched=resultWorker.start(["python3","-B",Quickshell.shellPath("recording_result.py"),kind,path]);
            if (!dispatched) return false;
            if (resultCurrent(attempt) && !attempt.finishing)
                message=kind==="inspect" ? "영상 정보를 확인하고 있습니다." : "재생기를 열고 있습니다.";
            return true;
        } finally {
            if (!dispatched) releaseResult(attempt);
        }
    }
    function finishResult(result) {
        const attempt=resultGate.attempt;
        if (!attempt || attempt.finishing) return;
        attempt.finishing=true;
        try {
            if (!resultCurrent(attempt)) return;
            const target=attempt.target,kind=attempt.kind;
            const value=result && result.ok===true ? result.value : null;
            if (value && value.path===target.path) {
                if (kind==="inspect" && Number.isSafeInteger(value.bytes) && value.bytes>4
                        && value.bytes<=2147483648 && (value.duration===null
                            || (Number.isFinite(value.duration) && value.duration>0 && value.duration<=1801))) {
                    resultInfo={target:target,bytes:value.bytes,duration:value.duration};
                    if (resultCurrent(attempt)) message="영상 정보를 확인했습니다.";
                    else if (resultInfo && resultInfo.target===target) resultInfo=null;
                    return;
                }
                if (kind==="play" && value.requested===true) {
                    message="재생 요청을 전달했습니다.";
                    return;
                }
            }
            if (resultCurrent(attempt)) message="녹화 파일 또는 기본 재생기를 확인하세요.";
        } finally { releaseResult(attempt); }
    }
    BridgeProcess {
        id: resultWorker
        objectName: "recordingResultWorker"
        timeoutMs: 10000
        onFinished: result => recording.finishResult(result)
    }
    Process {
        id: worker
        objectName: "recordingWorker"
        stdinEnabled: true
        stdout: SplitParser { onRead: line => recording.accept(line) }
        onStarted: recording.handleStarted()
        onRunningChanged: recording.workerStateChanged(recording.generation)
        onExited: (code,status) => {
            if (recording.phase==="idle" || recording.exitSeen) return;
            recording.exitSeen=true;
            recording.exitCode=code;
            recording.exitStatus=status;
            startup.stop(); preparation.stop(); shutdown.stop();
            drain.ticket=recording.generation;
            drain.restart();
        }
    }
    Timer {
        id: startup
        objectName: "recordingStartup"
        property int ticket: 0
        interval:1000
        onTriggered: recording.checkLaunch(ticket)
    }
    Timer {
        id: preparation
        objectName: "recordingPreparation"
        onTriggered: if (!recording.exitSeen && ["selecting","connecting"].includes(recording.phase))
            recording.abort("녹화 준비 시간이 초과되었습니다.")
    }
    Timer {
        id: shutdown
        objectName: "recordingShutdown"
        property int ticket: 0
        interval:35000
        onTriggered: recording.expireShutdown(ticket)
    }
    Timer {
        id: drain
        property int ticket: 0
        interval:500
        onTriggered: recording.finish(ticket)
    }
    Timer {
        interval:1000
        repeat:true
        running:recording.phase==="recording"
        onTriggered: recording.elapsed=Math.min(recording.nativeMode ? 60 : 1800,Math.max(recording.elapsed,
            Math.floor((Date.now()-recording.startedAt)/1000)))
    }
    Component.onDestruction: recording.signalWorker(15)
}
