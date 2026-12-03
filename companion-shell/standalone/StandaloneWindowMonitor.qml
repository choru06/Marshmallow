// SPDX-License-Identifier: MIT
import QtQuick
import Quickshell
import Quickshell.Io
import "StandaloneLogic.js" as Logic

QtObject {
    id: monitor
    readonly property bool standalone: true
    readonly property bool ready: snapshot !== null
    property var snapshot: null
    property var deviceRecords: ({})
    readonly property var deviceFields: Logic.deviceFields(deviceRecords)
    readonly property var appIds: ready ? snapshot.appIds : []
    readonly property var appCounts: ready ? snapshot.appCounts : ({})
    readonly property var windows: ready ? snapshot.windows.map(row => Object.assign({}, row, {output: row.output || Logic.outputForGeometry(row.geometry, Quickshell.screens)})) : []
    readonly property var capabilities: ready ? snapshot.capabilities : []
    readonly property string activeAppId: ready ? snapshot.activeAppId : ""
    readonly property string activeOutput: ready ? (snapshot.activeOutput || (windows.find(row => row.active) || {}).output || "") : ""
    function stateForOutput(output) { return Logic.activeWindowState(windows, output); }
    readonly property bool canClose: capabilities.includes("window-close")
    readonly property bool canActivate: capabilities.includes("window-focus")
    readonly property rect activeScreen: {
        for (const screen of Quickshell.screens)
            if (screen.name === activeOutput)
                return Qt.rect(screen.x, screen.y, screen.width, screen.height);
        return Qt.rect(0, 0, 0, 0);
    }
    property int serial: 0
    property int pending: 0
    property int pendingCount: 0
    property bool started: false
    property bool terminating: false
    property int restartDelay: 1000
    property int restartMinimumMs: 1000
    property int restartMaximumMs: 30000
    property int initialTimeoutMs: 20000
    property int actionTimeoutMs: 65000
    property int stableMs: 30000
    readonly property bool actionBusy: pending !== 0 || terminating
    property var pendingOwner: null
    property string pendingVerb: ""
    signal actionFinished(var owner, string verb, bool ok, string message)
    function complete(ok, message) {
        if (!pending) return;
        const owner = pendingOwner, verb = pendingVerb;
        pending = 0; pendingCount = 0; pendingOwner = null; pendingVerb = "";
        deadline.stop();
        actionFinished(owner, verb, ok, message);
    }
    function invalidate(message) {
        snapshot = null;
        complete(false, message);
    }
    function stopUnresponsive(message) {
        if (terminating) return;
        terminating = true;
        deviceRecords = ({});
        invalidate(message);
        initialDeadline.stop();
        stableTimer.stop();
        if (helper.running) helper.signal(9);
        else helperStopped();
    }
    function startHelper() {
        if (!started || helper.running || terminating) return;
        initialDeadline.restart();
        helper.running = true;
        launchCheck.restart();
    }
    function helperStopped() {
        initialDeadline.stop();
        stableTimer.stop();
        launchCheck.stop();
        deviceRecords = ({});
        invalidate("창 데몬이 종료되었습니다.");
        terminating = false;
        if (!started || restartTimer.running) return;
        restartTimer.interval = restartDelay;
        restartDelay = Logic.nextRestartDelay(restartDelay, restartMinimumMs, restartMaximumMs);
        restartTimer.start();
    }
    Component.onCompleted: {
        started = true;
        restartDelay = restartMinimumMs;
        Qt.callLater(startHelper);
    }
    Component.onDestruction: { started = false; restartTimer.stop(); }
    function accept(line) {
        if (!started || terminating || !helper.running) return;
        let value;
        try { value = JSON.parse(line); } catch (_) { stopUnresponsive("창 데몬 응답 형식이 올바르지 않습니다."); return; }
        if (value && value.kind === "device") {
            const record = Logic.decodeDevice(value);
            if (record || ["network", "bluetooth", "power"].includes(value.service)) {
                const next = Object.assign({}, deviceRecords);
                next[record ? record.service : value.service] = record ? record.value : null;
                deviceRecords = next;
            }
            return;
        }
        if (value && value.kind === "action") {
            if (pending && snapshot && value.requestId === pending && value.backend === snapshot.backend) {
                const result = Logic.actionResult(value, pendingCount);
                if (!result) stopUnresponsive("창 작업 응답 형식이 올바르지 않습니다.");
                else complete(result.ok, result.message);
            }
            return;
        }
        const next = Logic.decode(line);
        if (next && (!expectedBackend || next.backend === expectedBackend)) {
            initialDeadline.stop();
            snapshot = next;
            if (!stableTimer.running) stableTimer.start();
        } else if (value && value.version === 1 && value.ok === false && (!expectedBackend || value.backend === expectedBackend)) {
            initialDeadline.stop();
            stableTimer.stop();
            invalidate(value.error === "window-protocol-unavailable" ? "컴포지터 창 관리 프로토콜 또는 권한을 확인하세요." : "컴포지터 연결이 끊겼습니다.");
        } else stopUnresponsive("창 데몬 응답 형식이 올바르지 않습니다.");
    }
    function send(verb, rows, owner, workspace) {
        if (!ready || !helper.running || actionBusy || !rows.length || rows.length > 16) return false;
        if (!rows.every(row => Logic.canWindowAction(row, verb, capabilities))) return false;
        serial = serial >= 2147483646 ? 1 : serial + 1;
        pending = serial;
        pendingCount = rows.length;
        pendingOwner = owner || null;
        pendingVerb = verb;
        const request = {version: 1, requestId: serial, verb: verb,
                         targets: rows.map(row => ({id: row.id, appId: row.appId}))};
        if (workspace !== undefined) request.workspace = workspace;
        deadline.restart();
        try { helper.write(JSON.stringify(request) + "\n"); }
        catch (_) { stopUnresponsive("창 작업을 전달하지 못했습니다."); return false; }
        return true;
    }
    function windowAction(verb, id, owner, workspace) {
        return send(verb, windows.filter(row => row.id === id), owner, workspace);
    }
    function activateApp(appId, rect, owner) {
        let output = "";
        if (rect) for (const screen of Quickshell.screens)
            if (screen.x === rect.x && screen.y === rect.y) { output = screen.name; break; }
        const action = Logic.dockAction(windows, appId, output, capabilities);
        return action !== null && send(action.verb, [action.row], owner);
    }
    function closeApp(appId, owner) {
        return send("close", windows.filter(row => row.appId === appId && row.closeable !== false), owner);
    }
    readonly property Timer deadline: Timer {
        interval: monitor.actionTimeoutMs
        onTriggered: monitor.stopUnresponsive("창 작업 응답이 없습니다. 자동 재실행하지 않습니다.")
    }
    readonly property Timer restartTimer: Timer { onTriggered: monitor.startHelper() }
    readonly property Timer launchCheck: Timer {
        interval: 1000
        onTriggered: if (!helper.running) monitor.helperStopped()
    }
    readonly property Timer initialDeadline: Timer {
        interval: monitor.initialTimeoutMs
        onTriggered: monitor.stopUnresponsive("창 데몬의 초기 응답이 없습니다.")
    }
    readonly property Timer stableTimer: Timer {
        interval: monitor.stableMs
        onTriggered: monitor.restartDelay = monitor.restartMinimumMs
    }
    readonly property string expectedBackend: Quickshell.env("MARSHMALLOW_COMPOSITOR") || ""
    readonly property string executable: Quickshell.env("MARSHMALLOW_DAEMON") || "marshmallow-daemon"
    readonly property Process helper: Process {
        command: [monitor.executable, "--interactive", "--devices"]
        stdinEnabled: true
        objectName: "standaloneDaemon"
        running: false
        stdout: SplitParser { onRead: line => monitor.accept(line) }
        onRunningChanged: if (!running && monitor.started) monitor.helperStopped()
    }
}
