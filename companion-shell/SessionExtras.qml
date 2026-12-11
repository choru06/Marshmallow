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
    // Set in the standalone session, whose daemon watches without Python.
    property string daemon: Quickshell.env("MARSHMALLOW_DAEMON") || ""
    property var clipboardHistory: ({pinned: [], recent: []})
    readonly property var pinnedHistory: clipboardHistory.pinned
    readonly property var history: pinnedHistory.concat(clipboardHistory.recent)
    readonly property int historyLimit: Logic.historyLimit
    readonly property int pinLimit: Logic.pinLimit
    // Session opt-in: capturing windows is never enabled merely by hovering.
    property bool liveThumbnails: false
    property bool automaticPaste: false
    onRecordingChanged: if (!recording) automaticPaste = false
    readonly property ImeState ime: ImeState {}
    property bool recordingAllowed: true
    // A non-notifying owner spans QML publication, process startup and exit.
    // A transient session loss retires consent permanently, not just while
    // recordingAllowed happens to be false.
    readonly property var recordingGate: ({launch:null, worker:null, closing:false})
    onRecordingAllowedChanged: if (!recordingAllowed) stopForSessionBoundary()
    function stopForSessionBoundary() {
        if (!recordingGate || (!recording && !recordingGate.launch)) return;
        setRecording(false);
        clipboardMessage = "세션 상태가 바뀌어 기록을 중지하고 지웠습니다. 활성 세션에서 다시 시작하세요.";
    }
    property bool recording: false
    property bool recordingReady: false
    // Keep the old watcher fenced off until its exit handler has finished,
    // even if Process.running changes before exited is delivered.
    property bool recordingStopping: false
    property int recordingMinutes: 30
    onRecordingMinutesChanged: {
        if (recordingGate && recordingGate.launch && !recordingGate.worker)
            recordingGate.launch.retired = true;
    }
    property real recordingDeadline: 0
    readonly property int recordingRemaining: recordingDeadline > 0 ? Math.max(0, Math.ceil((recordingDeadline - now) / 60000)) : 0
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
        running: extras.awakeRequested || extras.recording
        onTriggered: {
            extras.now = Date.now();
            if (extras.recording) extras.recordingUsable(extras.now);
            if (extras.awakeDeadline > 0 && extras.now >= extras.awakeDeadline) {
                extras.setAwake(false);
                extras.awakeMessage = "설정한 시간이 지나 화면 꺼짐 방지를 해제했습니다.";
            }
        }
    }
    property var power: null
    property string powerMessage: ""
    readonly property bool powerBusy: powerRequest.running
    property var powerViewers: []
    readonly property bool powerVisible: powerViewers.length > 0
    property bool powerWatchReady: false
    property bool powerWatchFailed: false
    property bool powerWatchStopping: false
    property bool powerRefreshPending: false
    property int powerEpoch: 0
    property bool powerWriteFeedback: false

    function watchPower(owner, wanted) {
        const present = powerViewers.includes(owner);
        if (wanted && !present) powerViewers = powerViewers.concat([owner]);
        else if (!wanted && present) powerViewers = powerViewers.filter(viewer => viewer !== owner);
    }
    onPowerVisibleChanged: {
        powerEpoch++;
        power = null;
        powerMessage = "";
        powerWriteFeedback = false;
        if (powerVisible) {
            powerWatchFailed = false;
            refreshPower();
            startPowerWatcher();
        } else {
            powerWatchReady = false;
            powerRefreshPending = false;
            powerWatchStart.stop();
            if (powerWatcher.running) {
                powerWatchStopping = true;
                powerWatcher.signal(15);
            }
        }
    }
    function startPowerWatcher() {
        if (!powerVisible || powerWatchFailed || powerWatcher.running || powerWatchStopping) return;
        powerWatcher.running = true;
        powerWatchStart.restart();
    }
    Process {
        id: powerWatcher
        objectName: "powerWatcher"
        command: ["python3", "-B", extras.helper, "power-watch"]
        stdout: SplitParser {
            onRead: line => {
                const value = extras.parse(line);
                if (!extras.powerVisible || extras.powerWatchStopping || !value) return;
                if (value.ready === true) {
                    extras.powerWatchReady = true;
                    powerWatchStart.stop();
                    extras.refreshPower();
                } else if (value.changed === true) extras.refreshPower();
            }
        }
        onExited: {
            powerWatchStart.stop();
            extras.powerWatchReady = false;
            const expected = extras.powerWatchStopping;
            extras.powerWatchStopping = false;
            // A page reopened while its previous watcher was draining can
            // restart exactly once; real startup failure uses the fallback.
            if (extras.powerVisible && expected) Qt.callLater(extras.startPowerWatcher);
            else if (extras.powerVisible) extras.powerWatchFailed = true;
        }
    }
    Timer {
        id: powerWatchStart
        interval: 4000
        onTriggered: {
            if (extras.powerWatchReady) return;
            extras.powerWatchFailed = true;
            if (powerWatcher.running) powerWatcher.signal(15);
        }
    }
    Timer {
        // A rare reconciliation read even with signals, faster only on fallback.
        interval: extras.powerWatchReady ? 60000 : 5000
        repeat: true
        running: extras.powerVisible
        onTriggered: extras.refreshPower()
    }

    function parse(line) {
        try { return JSON.parse(line); } catch (_) { return null; }
    }
    function recordingIntentCurrent(intent) {
        return !intent.retired && recordingAllowed && recording && !recordingStopping
            && !recordingGate.closing && recordingMinutes === intent.minutes;
    }
    function setRecording(wanted) {
        if (typeof wanted !== "boolean") return false;
        if (!wanted) return stopRecording();
        const gate = recordingGate;
        if (recording || recordingStopping || gate.launch || gate.worker || gate.closing
                || !recordingAllowed || clipboardWatcher.running || ![15, 30, 60, 0].includes(recordingMinutes))
            return false;
        const intent = {minutes:recordingMinutes, retired:false, started:false};
        gate.launch = intent;
        try {
            recording = true;
            if (!recordingIntentCurrent(intent)) return false;
            recordingReady = false;
            if (!recordingIntentCurrent(intent)) return false;
            clipboardMessage = "준비 중…";
            if (!recordingIntentCurrent(intent)) return false;
            now = Date.now();
            if (!recordingIntentCurrent(intent)) return false;
            recordingDeadline = intent.minutes > 0 ? now + intent.minutes * 60000 : 0;
            if (!recordingIntentCurrent(intent)) return false;
            clipboardWatcher.command = daemon ? [daemon, "--clipboard-watch", String(intent.minutes)]
                : ["python3", "-B", helper, "clipboard-watch", String(intent.minutes)];
            if (!recordingIntentCurrent(intent)) return false;
            // Arm before dispatch. A synchronous exit or cancellation must
            // never be followed by another timer or a new process launch.
            clipboardStart.restart();
            if (!recordingIntentCurrent(intent)) return false;
            gate.worker = intent;
            clipboardWatcher.running = true;
            return gate.worker === intent && !intent.retired && recording && recordingAllowed;
        } finally {
            if (gate.worker !== intent || intent.retired) {
                if (recording) stopRecording();
                clipboardStart.stop();
            }
            gate.launch = null;
        }
    }
    function stopRecording() {
        const gate = recordingGate;
        const intent = gate.launch;
        if (intent) intent.retired = true;
        if (gate.closing || recordingStopping || !recording) return !!intent && !gate.closing;
        gate.closing = true;
        const worker = gate.worker;
        if (worker) worker.retired = true;
        try {
            recordingStopping = !!worker;
            recording = false;
            recordingReady = false;
            clipboardMessage = "";
            clipboardStart.stop();
            recordingDeadline = 0;
            clearHistory();
            // Quickshell can expose running before QProcess has a PID.
            // Request termination through QProcess until started; never use
            // Process.signal() on an unstarted child.
            if (worker && gate.worker === worker) {
                if (worker.started) {
                    if (clipboardWatcher.running) clipboardWatcher.signal(15);
                } else {
                    clipboardWatcher.running = false;
                    Qt.callLater(() => extras.checkRecordingLaunch(worker));
                }
            }
        } finally {
            recordingStopping = !!gate.worker;
            gate.closing = false;
        }
        return true;
    }
    function checkRecordingLaunch(owner) {
        if (owner && recordingGate.worker === owner && !owner.started && !clipboardWatcher.running)
            finishRecordingWatcher();
    }
    function startedRecordingWatcher() {
        const gate = recordingGate;
        // A stopped launch may still reach started(). Fence it until exit and
        // reassert termination now that a process really exists.
        if (!gate.worker) gate.worker = {retired:true, started:true};
        gate.worker.started = true;
        if (gate.worker.retired || !recording || !recordingAllowed) {
            recordingStopping = true;
            if (clipboardWatcher.running) clipboardWatcher.signal(15);
        }
    }
    function finishRecordingWatcher() {
        const gate = recordingGate, owner = gate.worker;
        if (!owner) return;
        owner.retired = true;
        gate.worker = null;
        // A synchronous exit during stop belongs to that same cleanup.
        if (gate.closing) return;
        gate.closing = true;
        try {
            clipboardStart.stop();
            const unexpected = recording;
            recording = false;
            recordingDeadline = 0;
            recordingReady = false;
            clearHistory();
            if (unexpected) clipboardMessage = "클립보드 감시를 시작할 수 없습니다. wl-clipboard와 Wayland 지원을 확인하세요.";
            recordingStopping = false;
        } finally {
            gate.closing = false;
        }
    }
    // A resumed event loop may deliver input or watcher output before the
    // periodic timer or the helper's CLOCK_BOOTTIME expiry message.
    function recordingUsable(at = Date.now()) {
        if (!recording) return false;
        if (!recordingAllowed) {
            stopForSessionBoundary();
            return false;
        }
        if (!recordingGate.worker || recordingGate.worker.retired || recordingGate.closing) return false;
        if (recordingDeadline > 0 && at >= recordingDeadline) {
            setRecording(false);
            clipboardMessage = "설정한 시간이 지나 기록을 중지하고 지웠습니다.";
            return false;
        }
        return true;
    }
    function clearHistory() { clipboardHistory = {pinned: [], recent: []}; }
    function clearConfirmedHistory(expected, keepPinned) {
        if (!recordingUsable() || !recordingReady) return false;
        const next = Logic.clearRecorded(clipboardHistory, expected, keepPinned);
        if (next === clipboardHistory) return false;
        clipboardHistory = next;
        clipboardMessage = keepPinned ? "고정한 기록을 제외하고 지웠습니다." : "모든 기록을 지웠습니다.";
        return true;
    }
    function togglePin(value) {
        if (recordingUsable() && recordingReady) clipboardHistory = Logic.togglePin(clipboardHistory, value);
    }
    function forgetText(value) {
        if (!recordingUsable()) return;
        clipboardHistory = {
            pinned: clipboardHistory.pinned.filter(item => item !== value),
            recent: clipboardHistory.recent.filter(item => item !== value)
        };
    }
    function copy(value) {
        if (!recordingUsable() || !recordingReady || !history.includes(value)) return false;
        Quickshell.clipboardText = value;
        clipboardMessage = "복사했습니다. 원래 앱에서 붙여넣으세요.";
        return true;
    }
    function acceptRecordingLine(line) {
        if (!recordingUsable()) return;
        const owner = recordingGate.worker, value = parse(line);
        if (value && value.ready === true) {
            owner.started = true;
            recordingReady = true;
            if (!recordingUsable() || recordingGate.worker !== owner) return;
            clipboardMessage = "";
            clipboardStart.stop();
        } else if (value && value.expired === true) {
            setRecording(false);
            clipboardMessage = "설정한 시간이 지나 기록을 중지하고 지웠습니다.";
        } else if (recordingReady && value && typeof value.text === "string") {
            const history = clipboardHistory;
            const recent = Logic.addText(history.recent, value.text, history.pinned);
            if (recent !== history.recent) clipboardHistory = {pinned: history.pinned, recent: recent};
        }
    }
    Process {
        id: clipboardWatcher
        objectName: "clipboardWatcher"
        command: ["python3", "-B", extras.helper, "clipboard-watch", "30"]
        stdout: SplitParser { onRead: line => extras.acceptRecordingLine(line) }
        onStarted: extras.startedRecordingWatcher()
        onExited: extras.finishRecordingWatcher()
        // A failed executable start need not emit exited. As with
        // BridgeProcess, settle after the process state has been published.
        onRunningChanged: if (!running) {
            const owner = extras.recordingGate.worker;
            if (owner && !owner.started) Qt.callLater(() => extras.checkRecordingLaunch(owner));
        }
    }
    Timer {
        id: clipboardStart
        interval: 5000
        onTriggered: if (!extras.recordingReady) {
            const owner = extras.recordingGate.worker;
            extras.setRecording(false);
            extras.clipboardMessage = "클립보드 감시를 시작할 수 없습니다.";
            extras.checkRecordingLaunch(owner);
        }
    }

    function setAwake(wanted) {
        if (wanted && (awakeLease.running || ![0, 15, 30, 60].includes(awakeMinutes))) return;
        awakeRequested = wanted;
        awakeMessage = wanted ? "준비 중…" : "";
        if (wanted) {
            now = Date.now();
            awakeDeadline = awakeMinutes > 0 ? now + awakeMinutes * 60000 : 0;
            awakeLease.command = ["python3", "-B", helper, "keep-awake", String(awakeMinutes)];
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
        objectName: "awakeLease"
        command: ["python3", "-B", extras.helper, "keep-awake", "30"]
        stdout: SplitParser {
            onRead: line => {
                const value = extras.parse(line);
                if (!extras.awakeRequested || !value) return;
                if (value.expired === true) {
                    // The helper uses CLOCK_BOOTTIME, so it can expire first
                    // after a suspend or a wall-clock change.
                    extras.setAwake(false);
                    extras.awakeMessage = "설정한 시간이 지나 화면 꺼짐 방지를 해제했습니다.";
                } else if (value.ready === true) {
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
        if (!powerVisible) return;
        if (powerBusy) {
            powerRefreshPending = true;
            return;
        }
        powerRefreshPending = false;
        powerRequest.epoch = powerEpoch;
        powerRequest.target = "";
        if (!powerRequest.start(["python3", "-B", helper, "power"])) {
            power = null;
            powerMessage = "전원 모드를 읽지 못했습니다. 다시 확인하세요.";
        }
    }
    function choosePower(name) {
        if (!powerVisible || powerBusy || !Logic.validPower(power) || !power.profiles.includes(name) || power.active === name) return false;
        powerMessage = "";
        powerWriteFeedback = true;
        powerRequest.epoch = powerEpoch;
        powerRequest.target = name;
        if (powerRequest.start(["python3", "-B", helper, "power-set", name])) return true;
        powerMessage = "전원 모드를 변경하지 못했습니다. 다시 시도하세요.";
        return false;
    }
    BridgeProcess {
        id: powerRequest
        objectName: "powerRequest"
        timeoutMs: 20000
        property int epoch: -1
        property string target: ""
        onFinished: result => {
            // A read or write from a retired provider/view must not restore
            // stale options after the last viewer closes or the daemon returns.
            if (extras.powerVisible && epoch === extras.powerEpoch) {
                const observed = result && result.ok && Logic.validPower(result.value);
                extras.power = observed ? result.value : null;
                if (!observed || (target !== "" && result.value.active !== target))
                    extras.powerMessage = "전원 모드를 확인하지 못했습니다. 다시 시도하세요.";
                else if (target !== "")
                    extras.powerMessage = "전원 모드를 변경했습니다.";
                else if (!extras.powerWriteFeedback)
                    extras.powerMessage = "";
            }
            if (extras.powerRefreshPending && extras.powerVisible)
                Qt.callLater(() => { if (extras.powerVisible && extras.powerRefreshPending) extras.refreshPower(); });
        }
    }
}
