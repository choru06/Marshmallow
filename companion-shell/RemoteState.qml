// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import Quickshell.Io

// Shared across every output in shell.qml so closing the sheet never drops an active RDP session.
Scope {
    id: remote
    property bool available: false
    property bool keyringAvailable: false
    property bool brightnessAvailable: false
    property bool loading: false
    property bool saving: false
    property var monitors: []
    property var profiles: []
    property string phase: "idle" // idle | connecting | client-running | disconnecting
    readonly property bool active: phase === "connecting" || phase === "client-running" || phase === "disconnecting"
    // The CLI exposes no verified protocol-ready event. Do not infer it from
    // process survival, even if an older helper calls the event "connected".
    readonly property bool clientRunning: phase === "client-running"
    property string activeServer: ""
    property string activeMonitor: ""
    property int activeDpi: 0
    property string activeCodec: ""
    property int activeBrightness: -1
    property string statusText: ""
    property string errorMessage: ""
    property string probeError: ""
    readonly property string helper: Quickshell.shellPath("remote.py")
    property bool probedOnce: false
    // ShellRoot defers the optional discovery to RemotePanel's first open.
    property bool preloadProbe: true
    // Busy properties notify synchronously. Keep the previous probe's
    // supersession evidence private until its publication is complete.
    readonly property var probeGate: ({launching:false, finishing:false})

    signal hideRequested()
    signal notified(string message)
    signal profileSaved(string savedId)

    function applyProbe(data) {
        if (!data || typeof data !== "object") return;
        available = data.available === true;
        keyringAvailable = data.keyringAvailable === true;
        brightnessAvailable = data.brightnessAvailable === true;
        monitors = Array.isArray(data.monitors) ? data.monitors : [];
        profiles = Array.isArray(data.profiles) ? data.profiles : [];
        probeError = "";
        probedOnce = true;
    }

    function refresh() {
        if (loading || probeProcess.running || probeGate.launching || probeGate.finishing) return false;
        probeGate.launching = true;
        try {
            probeProcess.superseded = false;
            loading = true;
            if (probeProcess.start(["python3", "-B", helper, "probe"])) return true;
            finishProbe({ok: false});
            return false;
        } finally { probeGate.launching = false; }
    }

    function startManagement(action, args, environment, message) {
        if (saving || manageProcess.running) return false;
        saving = true;
        errorMessage = "";
        if (message) statusText = message;
        manageProcess.action = action;
        if (manageProcess.startWithEnvironment(["python3", "-B", helper].concat(args), environment)) return true;
        finishManagement({ok: false});
        return false;
    }
    function saveProfile(profile, password, savePassword) {
        return startManagement("save", ["save-profile"], {
            MARSHMALLOW_RDP_PAYLOAD: JSON.stringify({profile: profile, password: password || "",
                savePassword: savePassword === true})
        }, "프로필을 저장하고 있습니다.");
    }
    function deleteProfile(profileId) {
        return !!profileId && startManagement("delete", ["delete-profile", String(profileId)], {}, "");
    }
    function clearSecret(server) {
        return !!server && startManagement("clear-secret", ["clear-secret", String(server)], {}, "");
    }

    // Qt 6.8 accepts a native QVariantHash, not a JS object, on a running
    // shell's Process. As in BridgeProcess, use initial property conversion.
    Component {
        id: sessionEnvironmentCarrier
        Process {}
    }
    // A commandless template keeps cleanup independent of object creation.
    Process { id: emptySessionEnvironment }
    function setSessionEnvironment(payload) {
        const carrier = sessionEnvironmentCarrier.createObject(remote, {
            environment: {MARSHMALLOW_RDP_PAYLOAD: payload}
        });
        if (!carrier) throw new Error("Unable to prepare session environment");
        try {
            sessionProcess.environment = carrier.environment;
        } finally {
            carrier.destroy();
        }
    }
    function clearSessionEnvironment() {
        // Cleanup must not strand cancellation or retirement. Every launch
        // requires its own successful replacement before dispatch.
        try { sessionProcess.environment = emptySessionEnvironment.environment; } catch (_) {}
    }

    // Reserve the request before any notifying property or caller-owned
    // payload accessor is evaluated. Cancel is monotonic until dispatch.
    readonly property var sessionLaunchGate: ({attempt:null,finishing:false})
    function connect(profile, password, savePassword) {
        if (active || sessionProcess.running || sessionLaunchGate.attempt || sessionLaunchGate.finishing) return false;
        if (!available) {
            errorMessage = "FreeRDP 3(sdl-freerdp3)을 설치한 뒤 다시 시도하세요.";
            return false;
        }
        const attempt = {cancelled:false, dispatched:false};
        sessionLaunchGate.attempt = attempt;
        let launched = false;
        try {
            // One owned payload also supplies the visible launch identity.
            const payload = JSON.stringify({profile:profile,password:password || "",savePassword:savePassword === true});
            const snapshot = JSON.parse(payload).profile;
            if (attempt.cancelled || !available) return false;
            errorMessage = "";
            statusText = "원격 PC에 연결하고 있습니다…";
            phase = "connecting";
            activeServer = snapshot && snapshot.server ? String(snapshot.server) : "";
            activeMonitor = "";
            activeDpi = 0;
            activeCodec = snapshot && snapshot.codec ? String(snapshot.codec) : "rfx";
            activeBrightness = -1;
            sessionProcess.ticket++;
            sessionProcess.finishedReported = false;
            sessionProcess.exitObserved = false;
            sessionProcess.terminal = null;
            sessionDrain.stop();
            if (attempt.cancelled || phase !== "connecting" || !available) return false;
            sessionProcess.command = ["python3", "-B", helper, "connect"];
            setSessionEnvironment(payload);
            if (attempt.cancelled || phase !== "connecting" || !available) return false;
            // Arm before dispatch: a synchronous terminal callback can stop
            // the timer without the old launch rearming it afterward.
            sessionLaunchCheck.ticket=sessionProcess.ticket;
            sessionLaunchCheck.restart();
            if (attempt.cancelled || phase !== "connecting" || !available) return false;
            attempt.dispatched = true;
            sessionProcess.running = true;
            launched = true;
            if ((phase === "connecting" || phase === "client-running") && snapshot && snapshot.fullscreen !== false)
                hideRequested();
            return true;
        } catch (_) {
            if (!attempt.dispatched) errorMessage = "원격 연결 요청을 준비하지 못했습니다. 다시 시도하세요.";
            return false;
        } finally {
            if (!launched && !attempt.dispatched) {
                clearSessionEnvironment();
                sessionLaunchCheck.stop();
                sessionDrain.stop();
                activeBrightness = -1;
                if (attempt.cancelled) {
                    errorMessage = "";
                    statusText = "원격 연결을 취소했습니다.";
                } else statusText = "";
                phase = "idle";
            }
            sessionLaunchGate.attempt = null;
        }
    }

    function sessionCurrent(ticket) {
        const attempt=sessionLaunchGate.attempt;
        return active && !sessionLaunchGate.finishing && (!attempt || attempt.dispatched)
            && !sessionProcess.finishedReported && ticket===sessionProcess.ticket;
    }
    function signalSession(ticket) {
        if (ticket!==sessionProcess.ticket || !sessionProcess.running || (active && sessionProcess.exitObserved)) return;
        // Process.running may precede PID allocation. Quickshell signal()
        // calls kill(qint32(pid), signal); zero targets the process group.
        const pid=sessionProcess.processId;
        if (Number.isSafeInteger(pid) && pid>0 && pid<=2147483647) sessionProcess.signal(15);
        else sessionProcess.running=false;
    }
    function sessionStarted() {
        const ticket=sessionProcess.ticket;
        // The child inherited its launch environment; release the secret.
        clearSessionEnvironment();
        if (ticket!==sessionProcess.ticket) return;
        if (!sessionCurrent(ticket) || phase==="disconnecting") signalSession(ticket);
    }
    function disconnect() {
        const attempt = sessionLaunchGate.attempt;
        if (attempt && !attempt.dispatched) {
            if (attempt.cancelled) return false;
            attempt.cancelled = true;
            if (active) {
                phase = "disconnecting";
                statusText = "원격 연결을 종료하고 있습니다…";
            }
            return true;
        }
        const ticket=sessionProcess.ticket;
        if (!sessionCurrent(ticket) || phase === "disconnecting") return false;
        phase = "disconnecting";
        if (!sessionCurrent(ticket)) return true;
        statusText = "원격 연결을 종료하고 있습니다…";
        if (sessionCurrent(ticket)) signalSession(ticket);
        return true;
    }

    function finishSession(ok, message, announce) {
        if (!sessionCurrent(sessionProcess.ticket) || sessionProcess.running) return;
        sessionLaunchGate.finishing=true;
        let notice;
        try {
            sessionProcess.finishedReported = true;
            // Also covers FailedToStart, which never emits started.
            clearSessionEnvironment();
            sessionLaunchCheck.stop();
            sessionDrain.stop();
            activeBrightness = -1;
            if (ok) {
                errorMessage = "";
                statusText = message || "원격 연결을 마쳤습니다.";
            } else {
                statusText = "";
                errorMessage = message || "원격 연결에 실패했습니다. 다시 시도하세요.";
            }
            notice = ok ? statusText : errorMessage;
            sessionProcess.terminal = null;
            phase = "idle";
        } finally { sessionLaunchGate.finishing=false; }
        if (announce) notified(notice);
        refresh();
    }

    function observeSessionStopped() {
        const ticket=sessionProcess.ticket;
        if (!sessionCurrent(ticket) || sessionProcess.running) return;
        if (sessionProcess.exitObserved) {
            // The drain may have fired while running was still true.
            // Start a bounded drain only when it is no longer running.
            if (!finishObservedSession() && sessionCurrent(ticket) && !sessionDrain.running) {
                sessionDrain.ticket=ticket;
                sessionDrain.restart();
            }
        } else {
            sessionLaunchCheck.ticket=ticket;
            sessionLaunchCheck.restart();
        }
    }
    function finishObservedSession() {
        const terminal = sessionProcess.terminal;
        if (!sessionCurrent(sessionProcess.ticket) || !sessionProcess.exitObserved
                || sessionProcess.running || !terminal) return false;
        const normal = sessionProcess.exitStatus === 0;
        if (normal && !terminal.ok)
            finishSession(false, terminal.message, true);
        else if (normal && sessionProcess.exitCode === 0 && terminal.ok)
            finishSession(true, terminal.message, true);
        else
            finishSession(false, "원격 도구 종료를 확인하지 못했습니다. 화면 밝기와 열린 원격 창을 확인하세요.", true);
        return true;
    }

    function handleSessionLine(line) {
        if (!line || !line.trim()) return;
        let msg = null;
        try { msg = JSON.parse(line); } catch (_) { return; }
        const ticket=sessionProcess.ticket;
        if (!msg || typeof msg !== "object" || !sessionCurrent(ticket) || sessionProcess.terminal) return;
        // SIGTERM and buffered stdout can cross. Once cancellation starts,
        // only a terminal event may leave that state; never announce success.
        if (phase === "disconnecting" && msg.event !== "finished") return;
        if (msg.event === "connecting" || msg.event === "client-running" || msg.event === "connected") {
            if (phase !== "connecting") return;
            const connecting=msg.event==="connecting";
            const next=connecting ? "connecting" : "client-running";
            phase=next;
            // Each notifying property can synchronously trigger disconnect.
            // Never let the old progress line overwrite cancellation or a new lease.
            const current=()=>sessionCurrent(ticket) && phase===next && !sessionProcess.terminal;
            if (!current()) return;
            activeServer=msg.server || activeServer;
            if (!current()) return;
            activeMonitor=msg.monitor || (connecting ? "" : activeMonitor);
            if (!current()) return;
            activeDpi=msg.dpi || (connecting ? 0 : activeDpi);
            if (!current()) return;
            activeCodec=msg.codec || activeCodec;
            if (!current()) return;
            activeBrightness=typeof msg.brightnessApplied==="number" ? msg.brightnessApplied
                : (connecting ? -1 : activeBrightness);
            if (!current()) return;
            statusText=connecting ? (activeBrightness>=0
                ? "원격 PC에 연결 중… (HDR 눈부심 보정 " + activeBrightness + "%)"
                : "원격 PC에 연결하고 있습니다…")
                : "원격 클라이언트 실행 중 · 연결 상태는 원격 창에서 확인하세요.";
        } else if (msg.event === "finished" && typeof msg.ok === "boolean") {
            // A terminal line is evidence, not process exit. Keep the lease
            // until the first exit observation agrees with that result.
            sessionProcess.terminal = {ok:msg.ok, message:typeof msg.message === "string" ? msg.message : ""};
            if (sessionCurrent(ticket) && !finishObservedSession() && sessionCurrent(ticket)) {
                phase = "disconnecting";
                if (sessionCurrent(ticket)) statusText = "원격 도구 종료를 확인하고 있습니다…";
            }
        }
    }

    Component.onCompleted: if (preloadProbe) refresh()

    function finishProbe(result) {
        if (!loading || probeGate.finishing) return;
        probeGate.finishing = true;
        try {
            if (probeProcess.superseded) return;
            if (result.ok === true && result.value && typeof result.value.available === "boolean")
                applyProbe(result.value);
            else {
                probeError = "원격 데스크톱 상태를 확인하지 못했습니다. 다시 시도하세요.";
                probedOnce = true;
            }
        } finally {
            // Release loading last, after all profile/availability/error
            // updates. A reentrant refresh must not reset superseded during
            // the previous completion or launch from a partial snapshot.
            loading = false;
            probeGate.finishing = false;
        }
    }
    function finishManagement(result) {
        if (result.ok === true && result.value && typeof result.value.available === "boolean") {
            // A probe already in flight can contain an older profile list.
            if (loading) probeProcess.superseded = true;
            applyProbe(result.value);
            if (manageProcess.action === "save") {
                if (statusText === "프로필을 저장하고 있습니다.") statusText = "프로필을 저장했습니다.";
                profileSaved(result.value.savedId || "");
            } else if (manageProcess.action === "delete") statusText = "프로필을 삭제했습니다.";
            else if (manageProcess.action === "clear-secret") statusText = "저장된 비밀번호를 삭제했습니다.";
        } else {
            if (!active && !errorMessage) statusText = "";
            if (!errorMessage)
                errorMessage = result.message || "요청 결과를 확인하지 못했습니다. 새로 고침한 뒤 다시 시도하세요.";
        }
        saving = false;
    }
    // A full probe may perform multiple bounded keyring lookups for each of
    // twelve profiles. Allow that work to finish; never retry a mutation.
    BridgeProcess {
        id: probeProcess
        objectName: "remoteProbeProcess"
        timeoutMs: 240000
        property bool superseded: false
        onFinished: result => remote.finishProbe(result)
    }
    BridgeProcess {
        id: manageProcess
        objectName: "remoteManageProcess"
        timeoutMs: 240000
        property string action: ""
        onFinished: result => remote.finishManagement(result)
    }

    Process {
        id: sessionProcess
        objectName: "remoteSessionProcess"
        property int ticket: 0
        property bool finishedReported: false
        property bool exitObserved: false
        property var terminal: null
        property int exitCode: -1
        property int exitStatus: -1
        stdout: SplitParser {
            onRead: line => remote.handleSessionLine(line)
        }
        stderr: StdioCollector {}
        onStarted: remote.sessionStarted()
        onRunningChanged: {
            if (!running) remote.observeSessionStopped();
        }
        onExited: (code, status) => {
            const done=ticket;
            if (!remote.sessionCurrent(done) || exitObserved) return;
            exitCode = code;
            if (!remote.sessionCurrent(done)) return;
            exitStatus = status;
            if (!remote.sessionCurrent(done)) return;
            exitObserved = true;
            if (!remote.sessionCurrent(done)) return;
            sessionLaunchCheck.stop();
            // SplitParser can still deliver the terminal line after exited.
            // Keep the session unavailable until the line or bounded fallback.
            if (!remote.finishObservedSession() && remote.sessionCurrent(done)) {
                sessionDrain.ticket=done;
                sessionDrain.restart();
            }
        }
    }
    Timer {
        id: sessionLaunchCheck
        objectName: "remoteSessionLaunchCheck"
        property int ticket: 0
        interval: 1000
        onTriggered: {
            if (remote.sessionCurrent(ticket) && !sessionProcess.running && !sessionProcess.exitObserved)
                remote.finishSession(false, "원격 도구를 시작하지 못했습니다. 다시 시도하세요.", true);
        }
    }
    Timer {
        id: sessionDrain
        objectName: "remoteSessionDrain"
        property int ticket: 0
        interval: 500
        onTriggered: {
            if (!remote.sessionCurrent(ticket) || !sessionProcess.exitObserved || sessionProcess.running) return;
            if (remote.finishObservedSession()) return;
            // Exit without the terminal record cannot confirm cleanup or
            // brightness restoration, even if the executable returned zero.
            remote.finishSession(false, remote.phase === "disconnecting"
                ? "연결 종료를 확인하지 못했습니다. 열린 원격 창을 확인하세요."
                : "원격 도구의 결과를 확인하지 못했습니다. 다시 연결하세요.", true);
        }
    }
}
