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
    property int failures: 0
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
    function accept(line) {
        if (!helper.running) return;
        let value;
        try { value = JSON.parse(line); } catch (_) {
            snapshot = null; complete(false, "창 데몬 응답이 잘못되었습니다."); return;
        }
        if (value && value.kind === "device") {
            deviceRecords = Logic.updateDeviceRecords(deviceRecords, value);
            return;
        }
        if (value && value.kind === "action") {
            if (pending && value.version === 1 && snapshot && value.backend === snapshot.backend && value.requestId === pending)
            {
                const ok = value.ok === true && value.completed === pendingCount;
                complete(ok, ok ? "" : "창 작업을 완료하지 못했습니다. 열린 창을 확인하세요.");
            }
            return;
        }
        const previousBackend = snapshot ? snapshot.backend : "";
        snapshot = Logic.decode(line);
        if (snapshot) {
            failures = 0;
            if (pending && previousBackend && previousBackend !== snapshot.backend)
                complete(false, "컴포지터가 변경되었습니다. 창 작업을 다시 확인하세요.");
        }
        if (!snapshot) complete(false, value && value.error === "window-protocol-unavailable" ? "컴포지터 창 관리 프로토콜 또는 권한을 확인하세요." : "컴포지터 연결이 끊겼습니다.");
    }
    function send(verb, rows, owner, workspace) {
        if (!ready || !helper.running || pending || !rows.length || rows.length > 16) return false;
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
        helper.write(JSON.stringify(request) + "\n");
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
        interval: 65000
        onTriggered: monitor.complete(false, "창 작업 응답이 없습니다. 자동 재실행하지 않습니다.")
    }
    readonly property Timer restartTimer: Timer {
        interval: Math.min(30000, 1000 * Math.pow(2, monitor.failures))
        onTriggered: if (!helper.running) helper.running = true
    }
    readonly property string executable: Quickshell.env("MARSHMALLOW_DAEMON") || "marshmallow-daemon"
    readonly property Process helper: Process {
        command: [monitor.executable, "--interactive", "--devices"]
        stdinEnabled: true
        running: true
        stdout: SplitParser { onRead: line => monitor.accept(line) }
        onRunningChanged: if (!running) {
            monitor.snapshot = null;
            monitor.deviceRecords = ({});
            monitor.complete(false, "창 데몬이 종료되었습니다.");
            monitor.failures = Math.min(5, monitor.failures + 1);
            restartTimer.restart();
        }
    }
}
