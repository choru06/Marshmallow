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
        if (probeProcess.running) return false;
        loading = true;
        probeProcess.reply = "";
        probeProcess.superseded = false;
        probeProcess.command = ["python3", "-B", helper, "probe"];
        probeProcess.running = true;
        return true;
    }

    function saveProfile(profile, password, savePassword) {
        if (manageProcess.running) return false;
        saving = true;
        errorMessage = "";
        statusText = "프로필을 저장하고 있습니다.";
        manageProcess.reply = "";
        manageProcess.action = "save";
        manageProcess.command = ["python3", "-B", helper, "save-profile"];
        manageProcess.environment = ({
            MARSHMALLOW_RDP_PAYLOAD: JSON.stringify({
                profile: profile,
                password: password || "",
                savePassword: savePassword === true
            })
        });
        manageProcess.running = true;
        return true;
    }

    function deleteProfile(profileId) {
        if (!profileId || manageProcess.running) return false;
        saving = true;
        errorMessage = "";
        manageProcess.reply = "";
        manageProcess.action = "delete";
        manageProcess.command = ["python3", "-B", helper, "delete-profile", String(profileId)];
        manageProcess.environment = ({});
        manageProcess.running = true;
        return true;
    }

    function clearSecret(server) {
        if (!server || manageProcess.running) return false;
        saving = true;
        errorMessage = "";
        manageProcess.reply = "";
        manageProcess.action = "clear-secret";
        manageProcess.command = ["python3", "-B", helper, "clear-secret", String(server)];
        manageProcess.environment = ({});
        manageProcess.running = true;
        return true;
    }

    function connect(profile, password, savePassword) {
        if (active || sessionProcess.running) return false;
        if (!available) {
            errorMessage = "FreeRDP 3(sdl-freerdp3)을 설치한 뒤 다시 시도하세요.";
            return false;
        }
        errorMessage = "";
        statusText = "원격 PC에 연결하고 있습니다…";
        phase = "connecting";
        activeServer = profile && profile.server ? String(profile.server) : "";
        activeMonitor = "";
        activeDpi = 0;
        activeCodec = profile && profile.codec ? String(profile.codec) : "rfx";
        activeBrightness = -1;
        sessionProcess.finishedReported = false;
        sessionProcess.exitObserved = false;
        sessionDrain.stop();
        sessionProcess.command = ["python3", "-B", helper, "connect"];
        sessionProcess.environment = ({
            MARSHMALLOW_RDP_PAYLOAD: JSON.stringify({
                profile: profile,
                password: password || "",
                savePassword: savePassword === true
            })
        });
        sessionProcess.running = true;
        sessionLaunchCheck.restart();
        if (profile && profile.fullscreen !== false) hideRequested();
        return true;
    }

    function disconnect() {
        if (!active || phase === "disconnecting") return false;
        phase = "disconnecting";
        statusText = "원격 연결을 종료하고 있습니다…";
        if (sessionProcess.running) sessionProcess.signal(15);
        return true;
    }

    function finishSession(ok, message, announce) {
        if (!active || sessionProcess.finishedReported) return;
        sessionProcess.finishedReported = true;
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
        phase = "idle";
        if (announce) notified(ok ? statusText : errorMessage);
        refresh();
    }

    function handleSessionLine(line) {
        if (!line || !line.trim()) return;
        let msg = null;
        try { msg = JSON.parse(line); } catch (_) { return; }
        if (!msg || typeof msg !== "object" || !active || sessionProcess.finishedReported) return;
        // SIGTERM and buffered stdout can cross. Once cancellation starts,
        // only a terminal event may leave that state; never announce success.
        if (phase === "disconnecting" && msg.event !== "finished") return;
        if (msg.event === "connecting") {
            if (phase !== "connecting") return;
            phase = "connecting";
            activeServer = msg.server || activeServer;
            activeMonitor = msg.monitor || "";
            activeDpi = msg.dpi || 0;
            activeCodec = msg.codec || activeCodec;
            activeBrightness = typeof msg.brightnessApplied === "number" ? msg.brightnessApplied : -1;
            statusText = activeBrightness >= 0
                ? "원격 PC에 연결 중… (HDR 눈부심 보정 " + activeBrightness + "%)"
                : "원격 PC에 연결하고 있습니다…";
        } else if (msg.event === "client-running" || msg.event === "connected") {
            if (phase !== "connecting") return;
            phase = "client-running";
            activeServer = msg.server || activeServer;
            activeMonitor = msg.monitor || activeMonitor;
            activeDpi = msg.dpi || activeDpi;
            activeCodec = msg.codec || activeCodec;
            activeBrightness = typeof msg.brightnessApplied === "number" ? msg.brightnessApplied : activeBrightness;
            statusText = "원격 클라이언트 실행 중 · 연결 상태는 원격 창에서 확인하세요.";
        } else if (msg.event === "finished" && typeof msg.ok === "boolean") {
            finishSession(msg.ok, typeof msg.message === "string" ? msg.message : "", true);
        }
    }

    Component.onCompleted: refresh()

    Process {
        id: probeProcess
        objectName: "remoteProbeProcess"
        property string reply: ""
        property bool superseded: false
        stdout: StdioCollector {
            onStreamFinished: probeProcess.reply = text
        }
        stderr: StdioCollector {}
        onExited: (code, status) => {
            remote.loading = false;
            if (probeProcess.superseded) return;
            let parsed = null;
            try { parsed = JSON.parse(probeProcess.reply); } catch (_) {}
            if (code === 0 && status === 0 && parsed && parsed.ok && parsed.value
                    && typeof parsed.value.available === "boolean") {
                remote.applyProbe(parsed.value);
            } else {
                remote.probeError = "원격 데스크톱 상태를 확인하지 못했습니다. 다시 시도하세요.";
                remote.probedOnce = true;
            }
        }
    }

    Process {
        id: manageProcess
        objectName: "remoteManageProcess"
        property string reply: ""
        property string action: ""
        stdout: StdioCollector {
            onStreamFinished: manageProcess.reply = text
        }
        stderr: StdioCollector {}
        onExited: (code, status) => {
            let parsed = null;
            try { parsed = JSON.parse(manageProcess.reply); } catch (_) {}
            if (code === 0 && status === 0 && parsed && parsed.ok && parsed.value) {
                // A probe already in flight can contain an older profile list.
                if (remote.loading) probeProcess.superseded = true;
                remote.applyProbe(parsed.value);
                if (manageProcess.action === "save") {
                    if (remote.statusText === "프로필을 저장하고 있습니다.")
                        remote.statusText = "프로필을 저장했습니다.";
                    remote.profileSaved(parsed.value.savedId || "");
                } else if (manageProcess.action === "delete") remote.statusText = "프로필을 삭제했습니다.";
                else if (manageProcess.action === "clear-secret") remote.statusText = "저장된 비밀번호를 삭제했습니다.";
            } else {
                if (!remote.active && !remote.errorMessage) remote.statusText = "";
                if (!remote.errorMessage)
                    remote.errorMessage = (parsed && parsed.message) || "요청을 처리하지 못했습니다.";
            }
            remote.saving = false;
        }
    }

    Process {
        id: sessionProcess
        objectName: "remoteSessionProcess"
        property bool finishedReported: false
        property bool exitObserved: false
        property int exitCode: -1
        property int exitStatus: -1
        stdout: SplitParser {
            onRead: line => remote.handleSessionLine(line)
        }
        stderr: StdioCollector {}
        onStarted: {
            // A cancel can be requested while executable startup is pending.
            if (remote.phase === "disconnecting") sessionProcess.signal(15);
        }
        onRunningChanged: {
            if (!running && remote.active && !finishedReported && !exitObserved)
                sessionLaunchCheck.restart();
        }
        onExited: (code, status) => {
            if (!remote.active || finishedReported) return;
            exitObserved = true;
            exitCode = code;
            exitStatus = status;
            sessionLaunchCheck.stop();
            // SplitParser can still deliver the terminal line after exited.
            // Keep the session unavailable until the line or bounded fallback.
            sessionDrain.restart();
        }
    }
    Timer {
        id: sessionLaunchCheck
        interval: 1000
        onTriggered: {
            if (remote.active && !sessionProcess.running && !sessionProcess.exitObserved)
                remote.finishSession(false, "원격 도구를 시작하지 못했습니다. 다시 시도하세요.", true);
        }
    }
    Timer {
        id: sessionDrain
        interval: 500
        onTriggered: {
            const ok = sessionProcess.exitCode === 0 && sessionProcess.exitStatus === 0;
            const message = ok ? "원격 연결을 마쳤습니다."
                : remote.phase === "disconnecting"
                    ? "연결 종료를 확인하지 못했습니다. 열린 원격 창을 확인하세요."
                    : "원격 도구가 종료되었습니다. 다시 연결하세요.";
            remote.finishSession(ok, message, true);
        }
    }
}
