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
    property string phase: "idle" // idle | connecting | connected | disconnecting
    readonly property bool active: phase === "connecting" || phase === "connected" || phase === "disconnecting"
    readonly property bool connected: phase === "connected"
    property string activeServer: ""
    property string activeMonitor: ""
    property int activeDpi: 0
    property string activeCodec: ""
    property int activeBrightness: -1
    property string statusText: ""
    property string errorMessage: ""
    readonly property string helper: Quickshell.shellPath("remote.py")
    property bool probedOnce: false

    signal hideRequested()
    signal notified(string message)

    function applyProbe(data) {
        if (!data || typeof data !== "object") return;
        available = data.available === true;
        keyringAvailable = data.keyringAvailable === true;
        brightnessAvailable = data.brightnessAvailable === true;
        monitors = Array.isArray(data.monitors) ? data.monitors : [];
        profiles = Array.isArray(data.profiles) ? data.profiles : [];
        probedOnce = true;
    }

    function refresh() {
        if (probeProcess.running) return false;
        loading = true;
        probeProcess.reply = "";
        probeProcess.command = ["python3", "-B", helper, "probe"];
        probeProcess.environment = ({});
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
        sessionProcess.command = ["python3", "-B", helper, "connect"];
        sessionProcess.environment = ({
            MARSHMALLOW_RDP_PAYLOAD: JSON.stringify({
                profile: profile,
                password: password || "",
                savePassword: savePassword === true
            })
        });
        sessionProcess.running = true;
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

    function handleSessionLine(line) {
        if (!line || !line.trim()) return;
        let msg = null;
        try { msg = JSON.parse(line); } catch (_) { return; }
        if (!msg || typeof msg !== "object") return;
        if (msg.event === "connecting") {
            phase = "connecting";
            activeServer = msg.server || activeServer;
            activeMonitor = msg.monitor || "";
            activeDpi = msg.dpi || 0;
            activeCodec = msg.codec || activeCodec;
            activeBrightness = typeof msg.brightnessApplied === "number" ? msg.brightnessApplied : -1;
            statusText = activeBrightness >= 0
                ? "원격 PC에 연결 중… (HDR 눈부심 보정 " + activeBrightness + "%)"
                : "원격 PC에 연결하고 있습니다…";
        } else if (msg.event === "connected") {
            phase = "connected";
            activeServer = msg.server || activeServer;
            activeMonitor = msg.monitor || activeMonitor;
            activeDpi = msg.dpi || activeDpi;
            activeCodec = msg.codec || activeCodec;
            activeBrightness = typeof msg.brightnessApplied === "number" ? msg.brightnessApplied : activeBrightness;
            statusText = "연결됨 · " + activeServer;
            notified("원격 연결됨 · " + activeServer);
        } else if (msg.event === "finished") {
            sessionProcess.finishedReported = true;
            phase = "idle";
            activeBrightness = -1;
            if (msg.ok) {
                errorMessage = "";
                statusText = msg.message || "원격 연결을 마쳤습니다.";
                notified(statusText);
            } else {
                statusText = "";
                errorMessage = msg.message || "원격 연결에 실패했습니다.";
                notified(errorMessage);
            }
            refresh();
        }
    }

    Component.onCompleted: refresh()

    Process {
        id: probeProcess
        objectName: "remoteProbeProcess"
        property string reply: ""
        stdout: StdioCollector {
            onStreamFinished: probeProcess.reply = text
        }
        stderr: StdioCollector {}
        onExited: (code, status) => {
            remote.loading = false;
            if (code !== 0 || status !== 0) return;
            try {
                const parsed = JSON.parse(probeProcess.reply);
                if (parsed && parsed.ok && parsed.value) remote.applyProbe(parsed.value);
            } catch (_) {}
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
            remote.saving = false;
            let parsed = null;
            try { parsed = JSON.parse(manageProcess.reply); } catch (_) {}
            if (code === 0 && status === 0 && parsed && parsed.ok && parsed.value) {
                remote.applyProbe(parsed.value);
                remote.errorMessage = "";
                if (manageProcess.action === "save") remote.statusText = "프로필을 저장했습니다.";
                else if (manageProcess.action === "delete") remote.statusText = "프로필을 삭제했습니다.";
                else if (manageProcess.action === "clear-secret") remote.statusText = "저장된 비밀번호를 삭제했습니다.";
            } else {
                remote.statusText = "";
                remote.errorMessage = (parsed && parsed.message) || "요청을 처리하지 못했습니다.";
            }
        }
    }

    Process {
        id: sessionProcess
        objectName: "remoteSessionProcess"
        property bool finishedReported: false
        stdout: SplitParser {
            onRead: line => remote.handleSessionLine(line)
        }
        stderr: StdioCollector {}
        onExited: (code, status) => {
            if (finishedReported) return;
            remote.phase = "idle";
            remote.activeBrightness = -1;
            if (code === 0 && status === 0) {
                remote.errorMessage = "";
                remote.statusText = "원격 연결을 마쳤습니다.";
            } else {
                remote.statusText = "";
                remote.errorMessage = "원격 연결을 시작하지 못했습니다.";
            }
            remote.refresh();
        }
    }
}
