// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import Quickshell.Io
import "SessionExtrasLogic.js" as Logic

// One session-local owner across all outputs. Nothing here is a saved preference.
Scope {
    id: extras
    readonly property string helper: Quickshell.shellPath("session_extras.py")
    property var history: []
    property bool recording: false
    property bool recordingReady: false
    property string clipboardMessage: ""
    property bool awakeRequested: false
    property bool awake: false
    property int awakeMinutes: 30
    property real awakeDeadline: 0
    property string awakeMessage: ""
    readonly property int awakeRemaining: awakeDeadline > 0 ? Math.max(0, Math.ceil((awakeDeadline - now) / 60000)) : 0
    property real now: Date.now()
    Timer {
        interval: 1000
        repeat: true
        running: extras.awakeRequested
        onTriggered: {
            extras.now = Date.now();
            if (extras.awakeDeadline > 0 && extras.now >= extras.awakeDeadline) {
                extras.setAwake(false);
                extras.awakeMessage = "설정한 시간이 지나 화면 꺼짐 방지를 해제했습니다.";
            }
        }
    }
    property var power: null
    property string powerMessage: ""
    readonly property bool powerBusy: powerRequest.running

    function parse(line) {
        try { return JSON.parse(line); } catch (_) { return null; }
    }
    function setRecording(wanted) {
        if (wanted && clipboardWatcher.running) return;
        recording = wanted;
        recordingReady = false;
        clipboardMessage = wanted ? "준비 중…" : "";
        if (!wanted) {
            clipboardStart.stop();
            history = [];
            if (clipboardWatcher.running) clipboardWatcher.signal(15);
        } else {
            clipboardWatcher.running = true;
            clipboardStart.restart();
        }
    }
    function clearHistory() { history = []; }
    function forgetText(value) {
        history = history.filter(item => item !== value);
    }
    function copy(value) {
        if (!recording || !history.includes(value)) return;
        Quickshell.clipboardText = value;
        clipboardMessage = "복사했습니다. 원래 앱에서 붙여넣으세요.";
    }
    Process {
        id: clipboardWatcher
        command: ["python3", extras.helper, "clipboard-watch"]
        stdout: SplitParser {
            onRead: line => {
                if (!extras.recording) return;
                const value = extras.parse(line);
                if (value && value.ready === true) {
                    extras.recordingReady = true;
                    extras.clipboardMessage = "";
                    clipboardStart.stop();
                } else if (value && typeof value.text === "string") {
                    extras.history = Logic.addText(extras.history, value.text);
                }
            }
        }
        onExited: {
            clipboardStart.stop();
            if (extras.recording) extras.clipboardMessage = "클립보드 감시를 시작할 수 없습니다. wl-clipboard와 Wayland 지원을 확인하세요.";
            extras.recording = false;
            extras.recordingReady = false;
            extras.history = [];
        }
    }
    Timer {
        id: clipboardStart
        interval: 5000
        onTriggered: if (!extras.recordingReady) {
            extras.setRecording(false);
            extras.clipboardMessage = "클립보드 감시를 시작할 수 없습니다.";
        }
    }

    function setAwake(wanted) {
        if (wanted && awakeLease.running) return;
        awakeRequested = wanted;
        awakeMessage = wanted ? "준비 중…" : "";
        if (wanted) {
            now = Date.now();
            awakeDeadline = awakeMinutes > 0 ? now + awakeMinutes * 60000 : 0;
            awakeLease.command = ["python3", helper, "keep-awake", String(awakeMinutes)];
            awakeLease.running = true;
            awakeStart.restart();
        } else {
            awakeDeadline = 0;
            awakeStart.stop();
            awake = false;
            if (awakeLease.running) awakeLease.signal(15);
        }
    }
    Process {
        id: awakeLease
        command: ["python3", extras.helper, "keep-awake", "30"]
        stdout: SplitParser {
            onRead: line => {
                const value = extras.parse(line);
                if (extras.awakeRequested && value && value.ready === true) {
                    extras.awake = true;
                    extras.awakeMessage = "";
                    awakeStart.stop();
                }
            }
        }
        onExited: {
            awakeStart.stop();
            if (extras.awakeRequested) extras.awakeMessage = "화면 절전 방지를 사용할 수 없습니다. Plasma 화면 보호기와 python3-dbus를 확인하세요.";
            extras.awakeRequested = false;
            extras.awakeDeadline = 0;
            extras.awake = false;
        }
    }
    Timer {
        id: awakeStart
        interval: 8000
        onTriggered: if (!extras.awake) {
            extras.setAwake(false);
            extras.awakeMessage = "화면 절전 방지 요청에 응답하지 않습니다.";
        }
    }

    function refreshPower() {
        if (!powerBusy) powerRequest.start(["python3", helper, "power"]);
    }
    function choosePower(name) {
        if (powerBusy || !Logic.validPower(power) || !power.profiles.includes(name) || power.active === name) return;
        powerMessage = "";
        powerRequest.start(["python3", helper, "power-set", name]);
    }
    BridgeProcess {
        id: powerRequest
        timeoutMs: 20000
        onFinished: result => {
            if (result && result.ok && Logic.validPower(result.value)) {
                extras.power = result.value;
                extras.powerMessage = "";
            } else {
                extras.powerMessage = "전원 프로필을 읽거나 변경하지 못했습니다.";
                extras.power = null;
            }
        }
    }
}
