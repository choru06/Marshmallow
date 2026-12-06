// SPDX-License-Identifier: MIT
import QtQuick
import Quickshell
import Quickshell.Io
import "StandaloneLogic.js" as Logic
import "../SystemMetricFeed.js" as MetricFeed

QtObject {
    id: monitor
    readonly property bool standalone: true
    readonly property bool ready: snapshot !== null
    property string connectionState: "starting"
    property string connectionDetail: ""
    readonly property string connectionMessage: ready ? "" :
        connectionDetail || (connectionState === "restarting" ? "창 데몬을 다시 시작하는 중입니다." : "창 데몬에 연결하는 중입니다.")
    property var snapshot: null
    // High-water mark lives for the daemon process, including disconnects.
    property int observedEpoch: 0
    property bool epochRetired: false
    property var deviceRecords: ({})
    property var radioControls: ({})
    readonly property var deviceFields: Object.assign({}, Logic.deviceFields(deviceRecords), nativeFields)
    property var nativeFields: ({})
    // Observations only; lockedHint must never authorize a power action.
    readonly property var sessionLifecycle: nativeFields.sessionLifecycle || null
    readonly property var appIds: ready ? snapshot.appIds : []
    readonly property var appCounts: ready ? snapshot.appCounts : ({})
    // Apps with a window asking for attention, for the app bar.
    readonly property var attentionIds: ready ? snapshot.attentionIds : []
    readonly property var windows: ready ? snapshot.windows.map(row => Object.assign({}, row, {output: row.output || Logic.outputForGeometry(row.geometry, Quickshell.screens)})) : []
    readonly property var capabilities: ready ? snapshot.capabilities : []
    property var workspaceRows: []
    property var displayRows: []
    readonly property var workspaces: workspaceRows
    readonly property var displays: displayRows
    property var displayRecords: null
    property bool idleInhibitAvailable: false
    property bool idleNotifyAvailable: false
    onSnapshotChanged: {
        publishAuxiliary();
        observeWorkspaceUndo();
    }
    onDisplayRecordsChanged: publishAuxiliary()
    function publishAuxiliary() {
        const nextWorkspaces=snapshot ? (snapshot.workspaces || []) : [];
        const nextDisplays=Logic.mergeDisplayRows(snapshot ? (snapshot.displays || []) : [],displayRecords);
        if (!Logic.sameRows(workspaceRows,nextWorkspaces)) workspaceRows=nextWorkspaces;
        if (!Logic.sameRows(displayRows,nextDisplays)) displayRows=nextDisplays;
    }
    readonly property string activeAppId: ready ? snapshot.activeAppId : ""
    readonly property string activeOutput: ready ? (snapshot.activeOutput || (windows.find(row => row.active) || {}).output || "") : ""
    function stateForOutput(output) { return Logic.activeWindowState(windows, output); }
    readonly property WorkspacePresetState workspacePreset: WorkspacePresetState { backend: monitor }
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
    property bool windowRecoveryPending: false
    readonly property bool actionBusy: pending !== 0 || terminating || windowRecoveryPending
    // Shared across outputs and sheet lifetimes. Only the most recent
    // explicitly requested move to an existing workspace is reversible.
    property var workspaceUndoRecord: null
    readonly property bool workspaceUndoAvailable: !actionBusy && Logic.workspaceUndoReady(workspaceUndoRecord,snapshot)
    readonly property string workspaceUndoLabel: workspaceUndoAvailable
        ? Logic.workspaceLabel({workspaceRef:workspaceUndoRecord.from},workspaces) : ""
    readonly property string workspaceUndoWindow: workspaceUndoAvailable
        ? ((windows.find(row=>row.id===workspaceUndoRecord.id && row.appId===workspaceUndoRecord.appId) || {}).title || workspaceUndoRecord.appId) : ""
    readonly property Timer workspaceUndoExpiry: Timer {
        interval: 60000
        onTriggered: monitor.clearWorkspaceUndo()
    }
    function clearWorkspaceUndo() {
        workspaceUndoExpiry.stop();
        workspaceUndoRecord = null;
    }
    function observeWorkspaceUndo() {
        if (!workspaceUndoRecord) return;
        const next = Logic.workspaceUndoObserve(workspaceUndoRecord,snapshot);
        if (!next) clearWorkspaceUndo();
        else if (next !== workspaceUndoRecord) workspaceUndoRecord = next;
    }
    function undoWorkspaceMove(owner) {
        // Revalidate at dispatch, not just when the button was rendered.
        if (!workspaceUndoAvailable || !Logic.workspaceUndoReady(workspaceUndoRecord,snapshot)) return false;
        const record = workspaceUndoRecord;
        // One shot; no replay or inverse-of-inverse after an uncertain reply.
        return dispatchWorkspaceMove(record.id,record.from,owner,true);
    }
    property var pendingOwner: null
    property string pendingVerb: ""
    // Device writes and compositor commands use independent reply slots and
    // deadlines. DeviceState still serializes device writes across outputs.
    property int pendingRadio: 0
    property var pendingRadioOwner: null
    property string pendingRadioVerb: ""
    property string pendingService: ""
    // A setting string, or {name, bssid} for a secured Wi-Fi join. Never a password.
    property var pendingSetting: ""
    readonly property bool radioBusy: pendingRadio !== 0
    function nextRequestId() {
        do {
            serial = serial >= 2147483646 ? 1 : serial + 1;
        } while (serial === pending || serial === pendingRadio);
        return serial;
    }
    signal actionFinished(var owner, string verb, bool ok, string message)
    signal deviceActionFinished(var owner, string verb, var result)
    // Bluetooth discovery and pairing run beside window and radio actions:
    // a pairing prompt must stay answerable while Pair() is in flight.
    property var btPairing: null
    property var btPairingOwner: null
    property var btPairingRequests: ({})
    property int btPairingSerial: 0
    readonly property bool canBtPairing: radioControls.bluetoothPairing === true && helper.running && !terminating
    signal btPairingReplied(var owner, string verb, bool ok, string message)
    function sendBtPairing(verb, arg, owner) {
        if (!canBtPairing || Object.keys(btPairingRequests).length >= 8) return false;
        const id = btPairingSerial >= 2147483646 ? 1 : btPairingSerial + 1;
        const request = Logic.btPairingRequest(id, verb, arg);
        if (!request) return false;
        btPairingSerial = id;
        const pending = Object.assign({}, btPairingRequests);
        pending[id] = {owner: owner || null, verb: verb};
        btPairingRequests = pending;
        if (verb === "discover-start" || verb === "pair") btPairingOwner = owner || null;
        try { helper.write(JSON.stringify(request) + "\n"); }
        catch (_) { stopUnresponsive("블루투스 요청을 전달하지 못했습니다."); }
        // Like radio requests, a failed write may still have arrived. Never replay.
        return true;
    }
    function resetBtPairing(message) {
        const pending = btPairingRequests;
        btPairing = null;
        btPairingOwner = null;
        btPairingRequests = ({});
        for (const id of Object.keys(pending))
            btPairingReplied(pending[id].owner, pending[id].verb, false, message);
    }
    signal sessionRequested(string request)
    function complete(ok, message) {
        if (!pending) return;
        const owner = pendingOwner, verb = pendingVerb;
        if (verb === "move-workspace-ref" && workspaceUndoRecord) {
            const next = Logic.workspaceUndoAck(workspaceUndoRecord,ok);
            if (next) { workspaceUndoRecord = next; observeWorkspaceUndo(); }
            else clearWorkspaceUndo();
        }
        clearPending();
        actionFinished(owner, verb, ok, message);
    }
    function clearPending() {
        pending = 0; pendingCount = 0; pendingOwner = null; pendingVerb = "";
        deadline.stop();
    }
    function completeRadio(result) {
        if (!radioBusy) return;
        const owner = pendingRadioOwner, verb = pendingRadioVerb;
        pendingRadio = 0; pendingRadioOwner = null; pendingRadioVerb = "";
        pendingService = ""; pendingSetting = "";
        radioDeadline.stop();
        deviceActionFinished(owner, verb, result);
        // A window timeout must not interrupt a secure Wi-Fi join's cleanup.
        if (windowRecoveryPending) stopUnresponsive("창 작업 응답이 없습니다. 자동 재실행하지 않습니다.");
    }
    function windowTimedOut() {
        const message = "창 작업 응답이 없습니다. 자동 재실행하지 않습니다.";
        if (radioBusy) {
            windowRecoveryPending = true;
            invalidate(message);
        } else stopUnresponsive(message);
    }
    function invalidate(message) {
        snapshot = null;
        complete(false, message);
    }
    function updateDevice(value) {
        if (value.service === "system-metrics") {
            // Keep explicit null on failure, even while legacy diagnostics drain.
            const fields = Object.assign({}, nativeFields);
            fields.systemMetrics = MetricFeed.decodeRecord(value);
            nativeFields = fields;
            return;
        }
        if (["backlight", "power-capabilities", "session-services"].includes(value.service)) {
            const fields = Object.assign({}, nativeFields);
            const v = value.value;
            const valid = value.version === 1 && value.kind === "device" && value.ok === true && v && typeof v === "object" && !Array.isArray(v);
            if (value.service === "backlight") {
                delete fields.brightness; delete fields.brightnessControl;
                if (valid && (v.brightness === null || (Number.isInteger(v.brightness) && v.brightness >= 0 && v.brightness <= 100)) && typeof v.brightnessControl === "boolean") {
                    fields.brightness = v.brightness; fields.brightnessControl = v.brightnessControl;
                }
            } else if (value.service === "power-capabilities") {
                delete fields.powerCapabilities;
                const p = valid && v.powerCapabilities;
                if (p && ["available", "suspend", "reboot", "powerOff"].every(k => typeof p[k] === "boolean")) fields.powerCapabilities = p;
            } else {
                delete fields.serviceDiagnostics;
                const d = valid && (v.serviceDiagnostics || v.sessionServices);
                if (d && typeof d.available === "boolean" && d.services && typeof d.services === "object" && !Array.isArray(d.services) &&
                        ["notifications", "statusNotifierWatcher", "impanel", "fcitx5"].every(k => ["owned", "unowned", "unavailable"].includes(d.services[k]))) fields.serviceDiagnostics = d;
            }
            nativeFields = fields;
            return;
        }
        const record = Logic.decodeDevice(value);
        if (!record && !["network", "bluetooth", "power", "power-profiles"].includes(value.service)) return;
        const service = record ? record.service : value.service;
        deviceRecords = Logic.updateDeviceRecords(deviceRecords, value, record);
        const controls = Object.assign({}, radioControls);
        controls[service] = !!record && !!record.value && (value.value.radioControl === true || (service === "power-profiles" && value.value.profileControl === true));
        controls[service + "Connection"] = !!record && !!record.value && value.value.connectionControl === true;
        controls[service + "Join"] = service === "network" && !!record && !!record.value && value.value.joinControl === true;
        if (service === "bluetooth") controls.bluetoothPairing = !!record && !!record.value && value.value.pairingControl === true;
        radioControls = controls;
    }
    function canRadio(verb) {
        if (windowRecoveryPending) return false;
        if (verb === "brightness") return nativeFields.brightnessControl === true && helper.running && !terminating;
        const service = Logic.radioService(verb);
        const kind = verb === "wifi-join-secure" ? "Join" : ["wifi-connect","bt-connect","bt-disconnect"].includes(verb) ? "Connection" : "";
        return !!service && radioControls[service + kind] === true && helper.running && !terminating;
    }
    // Join a scanned secured network. The password goes into this one
    // request line and nowhere else: not the pending setting, not a result.
    function sendWifiJoin(network, password, owner) {
        const setting = Logic.wifiJoinSetting(network);
        if (!setting || !Logic.validWifiPassword(password) || !canRadio("wifi-join-secure") || radioBusy) return false;
        const requestId = nextRequestId();
        pendingService = "network";
        pendingSetting = setting;
        pendingRadioOwner = owner || null;
        pendingRadioVerb = "wifi-join-secure";
        pendingRadio = requestId;
        radioDeadline.restart();
        try { helper.write(JSON.stringify({version:1,kind:"device-action",requestId:requestId,verb:"wifi-join-secure",
                                           setting:{name:setting.name,bssid:setting.bssid,password:password}}) + "\n"); }
        catch (_) { stopUnresponsive("Wi-Fi 연결 요청을 전달하지 못했습니다."); }
        // A failed write might have reached the daemon. Never replay it.
        return true;
    }
    function sendRadio(verb, setting, owner) {
        if (verb === "brightness") {
            if (!/^(?:100|[0-9]{1,2})$/.test(String(setting))) return false;
            setting = Math.max(5, Number(setting));
        }
        if (!canRadio(verb) || radioBusy || (verb === "brightness" ? !Number.isInteger(setting) || setting < 0 || setting > 100 : !Logic.validDeviceSetting(verb, setting))) return false;
        const requestId = nextRequestId();
        pendingService = verb === "brightness" ? "backlight" : Logic.radioService(verb);
        pendingSetting = setting;
        pendingRadioOwner = owner || null;
        pendingRadioVerb = verb;
        pendingRadio = requestId;
        radioDeadline.restart();
        try { helper.write(JSON.stringify({version:1,kind:"device-action",requestId:requestId,verb:verb,setting:setting}) + "\n"); }
        catch (_) { stopUnresponsive("무선 제어 요청을 전달하지 못했습니다."); }
        // A failed write might have reached the service. Never fall back/replay.
        return true;
    }
    function stopUnresponsive(message) {
        if (terminating) return;
        terminating = true;
        windowRecoveryPending = false;
        connectionState = "restarting";
        connectionDetail = message;
        displayRecords = null;
        idleInhibitAvailable = false;
        idleNotifyAvailable = false;
        deviceRecords = ({});
        nativeFields = ({});
        radioControls = ({});
        resetBtPairing(message);
        invalidate(message);
        completeRadio({ok:false,message:message});
        initialDeadline.stop();
        stableTimer.stop();
        if (helper.running) helper.signal(9);
        else helperStopped();
    }
    function startHelper() {
        if (!started || helper.running || terminating) return;
        observedEpoch = 0;
        epochRetired = false;
        connectionState = "connecting";
        connectionDetail = "";
        initialDeadline.restart();
        helper.running = true;
        launchCheck.restart();
    }
    function helperStopped() {
        windowRecoveryPending = false;
        initialDeadline.stop();
        stableTimer.stop();
        launchCheck.stop();
        displayRecords = null;
        idleInhibitAvailable = false;
        idleNotifyAvailable = false;
        deviceRecords = ({});
        nativeFields = ({});
        radioControls = ({});
        resetBtPairing("시스템 데몬이 종료되었습니다.");
        connectionState = "restarting";
        if (!connectionDetail) connectionDetail = "창 데몬이 종료되었습니다. 다시 시작하는 중입니다.";
        invalidate("창 데몬이 종료되었습니다.");
        completeRadio({ok:false,message:"시스템 데몬이 종료되었습니다."});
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
        // Bound parsing work and avoid parsing each snapshot twice.
        if (typeof line !== "string" || line.length > 8 * 1024 * 1024) {
            stopUnresponsive("창 데몬의 응답 크기가 제한을 초과했습니다."); return;
        }
        let value;
        try { value = JSON.parse(line); } catch (_) { stopUnresponsive("창 데몬 응답 형식이 올바르지 않습니다."); return; }
        if (value && value.kind === "display") {
            idleInhibitAvailable = value.version === 1 && value.idleInhibitAvailable === true;
            idleNotifyAvailable = value.version === 1 && value.idleNotifyAvailable === true;
            displayRecords = Logic.decodeDisplayService(value);
            return;
        }
        if (value && value.kind === "session-lifecycle") {
            const fields = Object.assign({}, nativeFields);
            delete fields.sessionLifecycle;
            if (value.version === 1 && value.available === true
                    && ["active", "preparingForSleep", "lockedHint"].every(key => typeof value[key] === "boolean"))
                fields.sessionLifecycle = {active:value.active, preparingForSleep:value.preparingForSleep, lockedHint:value.lockedHint};
            nativeFields = fields;
            return;
        }
        if (value && value.kind === "session-request") {
            // logind's Lock/Unlock for this session (loginctl lock-session /
            // unlock-session), forwarded by the daemon from the pinned logind
            // owner. Only the Marshmallow lock acts on it (LockRouter.qml).
            if (value.version === 1 && (value.request === "lock" || value.request === "unlock"))
                sessionRequested(value.request);
            return;
        }
        if (value && value.kind === "device") { updateDevice(value); return; }
        if (value && value.kind === "bt-pairing") {
            const state = Logic.decodeBtPairing(value);
            if (!state) stopUnresponsive("블루투스 페어링 상태 형식이 올바르지 않습니다.");
            else btPairing = state;
            return;
        }
        if (value && value.kind === "bt-pairing-action") {
            const reply = Logic.btPairingReply(value);
            const pending = reply ? btPairingRequests[reply.requestId] : undefined;
            if (!reply && value.requestId !== null) { stopUnresponsive("블루투스 페어링 응답 형식이 올바르지 않습니다."); return; }
            if (!pending) return;
            const rest = Object.assign({}, btPairingRequests);
            delete rest[reply.requestId];
            btPairingRequests = rest;
            btPairingReplied(pending.owner, pending.verb, reply.ok, reply.ok ? "" : Logic.btPairingReplyMessage(reply.error));
            return;
        }
        if (value && value.kind === "device-action") {
            if (radioBusy && value.requestId === pendingRadio && value.service === pendingService) {
                const result = pendingRadioVerb === "brightness" ? (value.version === 1 && typeof value.ok === "boolean" && typeof value.error === "string" ? {ok:value.ok, value:value.value, message:value.ok ? "" : "화면 밝기를 변경하지 못했습니다."} : null) : Logic.radioResult(value, pendingRadioVerb, pendingSetting);
                if (!result) stopUnresponsive("무선 제어 응답 형식이 올바르지 않습니다.");
                else {
                    updateDevice({version:1,kind:"device",service:pendingService,ok:value.value !== null,value:value.value});
                    completeRadio(result);
                }
            }
            return;
        }
        if (value && value.kind === "action") {
            if (pending && snapshot && value.requestId === pending && value.backend === snapshot.backend) {
                // Ignore acknowledgements from a retired connection.
                if (snapshot.sessionEpoch && value.sessionEpoch !== snapshot.sessionEpoch) return;
                const result = Logic.actionResult(value, pendingCount);
                if (!result) stopUnresponsive("창 작업 응답 형식이 올바르지 않습니다.");
                else complete(result.ok, result.message);
            }
            return;
        }
        if (windowRecoveryPending) return;
        const next = Logic.decodeValue(value);
        if (next && (!expectedBackend || next.backend === expectedBackend)) {
            if (observedEpoch && !next.sessionEpoch) {
                stopUnresponsive("창 데몬의 연결 세대가 누락되었습니다.");
                return;
            }
            if (next.sessionEpoch < observedEpoch || (epochRetired && next.sessionEpoch === observedEpoch)) return;
            // A pending command belongs to the old compositor instance.
            if (snapshot && snapshot.backend !== next.backend) {
                stopUnresponsive("컴포지터가 변경되었습니다. 창 작업을 다시 확인하세요.");
                return;
            }
            if (snapshot && snapshot.sessionEpoch !== next.sessionEpoch) {
                stableTimer.stop();
                invalidate("컴포지터 연결이 변경되었습니다. 창을 다시 선택하세요.");
            }
            observedEpoch = next.sessionEpoch;
            epochRetired = false;
            initialDeadline.stop();
            snapshot = next;
            connectionState = "ready";
            connectionDetail = "";
            if (!stableTimer.running) stableTimer.start();
        } else if (value && value.version === 1 && value.ok === false && (!expectedBackend || value.backend === expectedBackend)) {
            const epoch = value.sessionEpoch;
            if (epoch !== undefined && (!Number.isInteger(epoch) || epoch < 1 || epoch > 2147483647)) {
                stopUnresponsive("창 데몬의 연결 세대가 잘못되었습니다."); return;
            }
            if (observedEpoch && epoch === undefined) {
                stopUnresponsive("창 데몬의 연결 세대가 누락되었습니다."); return;
            }
            if (epoch !== undefined && epoch < observedEpoch) return;
            if (epoch !== undefined) { observedEpoch = epoch; epochRetired = true; }
            initialDeadline.stop();
            stableTimer.stop();
            connectionState = value.error === "window-protocol-unavailable" ? "unavailable" : "reconnecting";
            connectionDetail = Logic.connectionFailure(value.error);
            invalidate(connectionDetail);
        } else stopUnresponsive("창 데몬 응답 형식이 올바르지 않습니다.");
    }
    function send(verb, rows, owner, workspace) {
        if (!ready || !helper.running || actionBusy || !rows.length || rows.length > 16) return false;
        if (!rows.every(row => Logic.canWindowAction(row, verb, capabilities))) return false;
        if (verb === "move-workspace") {
            if (rows.length !== 1 || !Logic.canMoveWorkspace(rows[0], workspace, capabilities)) return false;
            clearWorkspaceUndo();
        } else if (workspace !== undefined) return false;
        const requestId = nextRequestId();
        pending = requestId;
        pendingCount = rows.length;
        pendingOwner = owner || null;
        pendingVerb = verb;
        const request = {version: 1, requestId: requestId, verb: verb,
                         targets: rows.map(row => ({id: row.id, appId: row.appId}))};
        if (snapshot.sessionEpoch) request.sessionEpoch = snapshot.sessionEpoch;
        if (workspace !== undefined) request.workspace = workspace;
        deadline.restart();
        try { helper.write(JSON.stringify(request) + "\n"); }
        catch (_) { stopUnresponsive("창 작업을 전달하지 못했습니다."); return false; }
        return true;
    }
    function moveToWorkspace(windowId,id,owner) {
        return dispatchWorkspaceMove(windowId,id,owner,false);
    }
    function dispatchWorkspaceMove(windowId,id,owner,undoing) {
        const row = windows.find(w=>w.id===windowId);
        if (!ready || !helper.running || actionBusy || !Logic.canMoveToWorkspace(row,workspaces,id,capabilities)) return false;
        clearWorkspaceUndo();
        if (undoing !== true) {
            workspaceUndoRecord = Logic.workspaceUndoStart(snapshot,row,id);
            if (workspaceUndoRecord) workspaceUndoExpiry.restart();
        }
        const requestId = nextRequestId();
        pendingCount = 1;
        pendingOwner = owner || null;
        pendingVerb = "move-workspace-ref";
        pending = requestId;
        const request = {version:1,requestId:requestId,verb:"move-workspace-ref",
            targets:[{id:row.id,appId:row.appId}],workspaceRef:id};
        if (snapshot.backend === "ext-toplevel") request.sourceWorkspaceRef = row.workspaceRef;
        if (snapshot.sessionEpoch) request.sessionEpoch = snapshot.sessionEpoch;
        deadline.restart();
        try { helper.write(JSON.stringify(request) + "\n"); }
        catch (_) { stopUnresponsive("작업공간 이동 요청을 전달하지 못했습니다."); return false; }
        return true;
    }
    function moveToOutput(choice, owner) {
        if (!ready || actionBusy || !choice) return false;
        const row=windows.find(w=>w.id===choice.id);
        if (!Logic.validOutputMove(row,choice,workspaces,Quickshell.screens,
                                   capabilities,snapshot.sessionEpoch)) return false;
        return moveToWorkspace(choice.id,choice.workspaceRef,owner);
    }
    function focusWorkspace(id, owner) {
        if (!ready || !helper.running || actionBusy || !Logic.canFocusWorkspace(workspaces,id,capabilities)) return false;
        const requestId = nextRequestId();
        pendingCount = 1;
        pendingOwner = owner || null;
        pendingVerb = "focus-workspace";
        pending = requestId;
        const request = {version:1,requestId:requestId,verb:"focus-workspace",targets:[],workspaceRef:id};
        if (snapshot.sessionEpoch) request.sessionEpoch = snapshot.sessionEpoch;
        deadline.restart();
        try { helper.write(JSON.stringify(request) + "\n"); }
        catch (_) { stopUnresponsive("작업공간 전환 요청을 전달하지 못했습니다."); return false; }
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
        onTriggered: monitor.windowTimedOut()
    }
    readonly property Timer radioDeadline: Timer {
        interval: monitor.actionTimeoutMs
        onTriggered: monitor.stopUnresponsive("무선 제어 결과를 확인하지 못했습니다. 자동 재실행하지 않습니다.")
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
        command: [monitor.executable, "--interactive", "--devices", "--displays"]
        stdinEnabled: true
        objectName: "standaloneDaemon"
        running: false
        stdout: SplitParser { onRead: line => monitor.accept(line) }
        onRunningChanged: if (!running && monitor.started) monitor.helperStopped()
    }
}
