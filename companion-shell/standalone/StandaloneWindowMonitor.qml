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
    // Publish each app summary field independently. Focus, titles and
    // geometry can change without changing the running apps or their badges.
    property var appIdRows: []
    property var appCountMap: ({})
    property var attentionIdRows: []
    readonly property bool exactAppIds: ready && snapshot.appIdExact === true
    readonly property var appIds: appIdRows
    readonly property var appCounts: appCountMap
    // Apps with a window asking for attention, for the app bar.
    readonly property var attentionIds: attentionIdRows
    readonly property var windows: ready ? Logic.windowsWithOutputs(snapshot.windows, Array.from(Quickshell.screens)) : []
    readonly property var capabilities: ready ? snapshot.capabilities : []
    property var workspaceRows: []
    property var displayRows: []
    readonly property var workspaces: workspaceRows
    readonly property var displays: displayRows
    property var displayRecords: null
    property bool idleInhibitAvailable: false
    property bool idleNotifyAvailable: false
    property bool outputPowerAvailable: false
    onSnapshotChanged: {
        publishAppSummary();
        publishAuxiliary();
        observeWorkspaceUndo();
    }
    onDisplayRecordsChanged: publishAuxiliary()
    function publishAppSummary() {
        const ids = snapshot ? snapshot.appIds : [];
        const counts = snapshot ? snapshot.appCounts : ({});
        const attention = snapshot ? snapshot.attentionIds : [];
        if (!Logic.sameAppIds(appIdRows, ids)) appIdRows = ids;
        if (!Logic.sameAppCounts(appCountMap, counts)) appCountMap = counts;
        if (!Logic.sameAppIds(attentionIdRows, attention)) attentionIdRows = attention;
    }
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
        const topology = Logic.windowOutputTopology(Array.from(Quickshell.screens));
        const screen = topology && topology.find(row => row.name === activeOutput);
        return screen ? Qt.rect(screen.left, screen.top, screen.right-screen.left, screen.bottom-screen.top)
            : Qt.rect(0, 0, 0, 0);
    }
    property int serial: 0
    property int pending: 0
    // A non-notifying reservation protects synchronous property handlers
    // while a request is being published or its old metadata is retired.
    readonly property var windowRequestGate: ({launching:false,retiring:false,receipt:null})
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
    // One reply slot per service, but only a daemon advertising the
    // concurrent action contract can receive multiple device writes.
    property bool parallelRadioActions: false
    property int radioGeneration: 0
    property var radioServiceEpochs: ({})
    property var radioSlots: ({})
    readonly property bool radioBusy: Object.keys(radioSlots).length > 0
    property string recoveryMessage: ""
    function radioService(verb) {
        return verb === "brightness" ? "backlight" : Logic.radioService(verb);
    }
    function radioQueueEpoch(verb) {
        const service = radioService(verb);
        return service ? radioGeneration + ":" + (radioServiceEpochs[service] || 0) : "";
    }
    function retireRadioService(service) {
        const next = Object.assign({},radioServiceEpochs);
        next[service] = (next[service] || 0) + 1;
        radioServiceEpochs = next;
    }
    function radioBusyFor(verb) {
        if (terminating || windowRecoveryPending) return true;
        const service = radioService(verb);
        return !service || !parallelRadioActions ? radioBusy : !!radioSlots[service];
    }
    function nextRequestId() {
        do {
            serial = serial >= 2147483646 ? 1 : serial + 1;
        } while (serial === pending || Object.keys(radioSlots).some(key => radioSlots[key].id === serial));
        return serial;
    }
    function radioTimer(service) {
        if (service === "network") return networkDeadline;
        if (service === "bluetooth") return bluetoothDeadline;
        if (service === "backlight") return backlightDeadline;
        if (service === "power-profiles") return profileDeadline;
        return null;
    }
    function registerRadio(service, verb, setting, owner) {
        const timer = radioTimer(service);
        if (!timer || radioBusyFor(verb)) return 0;
        const id = nextRequestId();
        const slots = Object.assign({}, radioSlots);
        // A secured Wi-Fi setting contains only name and BSSID.
        slots[service] = {id:id, verb:verb, setting:setting, owner:owner || null};
        radioSlots = slots;
        timer.restart();
        return id;
    }
    signal actionFinished(var owner, string verb, bool ok, string message)
    signal deviceActionFinished(var owner, string verb, var result)
    // Bluetooth discovery and pairing run beside window and radio actions:
    // a pairing prompt must stay answerable while Pair() is in flight.
    property var btPairing: null
    // In send order: the last successful start/pair and any later contenders.
    // A failed takeover leaves the previous screen's close intent intact.
    property var btSessionClaims: []
    readonly property var btPairingOwner: btSessionClaims.length ? btSessionClaims[btSessionClaims.length - 1].owner : null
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
        const entry = {id: id, owner: owner || null, verb: verb, released: false};
        pending[id] = entry;
        btPairingRequests = pending;
        if (verb === "discover-start" || verb === "pair") btSessionClaims = btSessionClaims.concat([entry]);
        else if (verb === "discover-stop" || verb === "cancel") {
            const ended = verb === "discover-stop" ? "discover-start" : "pair";
            btSessionClaims = btSessionClaims.filter(claim => claim.verb !== ended);
        }
        try { helper.write(JSON.stringify(request) + "\n"); }
        catch (_) { stopUnresponsive("블루투스 요청을 전달하지 못했습니다."); }
        // Like radio requests, a failed write may still have arrived. Never replay.
        return true;
    }
    function releaseBtSession(owner) {
        for (const claim of btSessionClaims)
            if (claim.owner === owner) claim.released = true;
        finishBtRelease();
    }
    function finishBtRelease() {
        const claim = btSessionClaims[btSessionClaims.length - 1];
        if (!claim || !claim.released || btPairingRequests[claim.id]) return;
        if (claim.verb === "discover-start") sendBtPairing("discover-stop", null, claim.owner);
        else if (btPairing?.pairing && btPairing.pairing.phase !== "connecting")
            sendBtPairing("cancel", null, claim.owner);
    }
    function resetBtPairing(message) {
        const pending = btPairingRequests;
        btPairing = null;
        btSessionClaims = [];
        btPairingRequests = ({});
        for (const id of Object.keys(pending))
            btPairingReplied(pending[id].owner, pending[id].verb, false, message);
    }
    signal sessionRequested(string request)
    function complete(ok, message) {
        if (!pending || windowRequestGate.retiring) return;
        const owner = pendingOwner, verb = pendingVerb, receipt = windowRequestGate.receipt;
        windowRequestGate.retiring = true;
        try {
            if (verb === "move-workspace-ref" && workspaceUndoRecord) {
                const next = Logic.workspaceUndoAck(workspaceUndoRecord,ok);
                if (next) { workspaceUndoRecord = next; observeWorkspaceUndo(); }
                else clearWorkspaceUndo();
            }
            clearPending();
        } finally { windowRequestGate.retiring = false; }
        actionFinished(owner, verb, ok, message);
        // Only this request owns the receipt, even if a signal handler has
        // already started another action on the same output.
        if (receipt) {
            try { receipt(ok); }
            catch (_) { console.warn("Window action receipt handler failed"); }
        }
    }
    function clearPending() {
        deadline.stop();
        windowRequestGate.receipt = null;
        pendingCount = 0; pendingOwner = null; pendingVerb = "";
        // Publish idle only after all previous metadata and timers are gone.
        pending = 0;
    }
    function completeRadio(service, result) {
        const slot = radioSlots[service];
        if (!slot) return;
        const slots = Object.assign({}, radioSlots);
        delete slots[service];
        radioTimer(service).stop();
        radioSlots = slots;
        deviceActionFinished(slot.owner, slot.verb, result);
        if (windowRecoveryPending && !radioBusy) stopUnresponsive(recoveryMessage);
    }
    function failRadios(message) {
        const slots = radioSlots;
        for (const service of Object.keys(slots)) radioTimer(service).stop();
        radioSlots = ({});
        for (const service of Object.keys(slots)) {
            const slot = slots[service];
            deviceActionFinished(slot.owner, slot.verb, {ok:false,message:message});
        }
    }
    function deferRecovery(message) {
        if (!windowRecoveryPending) radioGeneration++;
        windowRecoveryPending = true;
        recoveryMessage = message;
        invalidate(message);
    }
    function windowTimedOut() {
        const message = "창 작업 응답이 없습니다. 자동 재실행하지 않습니다.";
        if (radioBusy) deferRecovery(message);
        else stopUnresponsive(message);
    }
    function radioTimedOut(service) {
        if (!radioSlots[service]) return;
        const message = "무선 제어 결과를 확인하지 못했습니다. 자동 재실행하지 않습니다.";
        // Retire only this request. A different active Wi-Fi join may still
        // need its bounded verification/cleanup before restarting the daemon.
        deferRecovery(message);
        completeRadio(service, {ok:false,message:message});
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
                if (nativeFields.brightnessControl === true && fields.brightnessControl !== true)
                    retireRadioService("backlight");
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
        controls[service + "HiddenJoin"] = service === "network" && !!record && !!record.value && value.value.hiddenJoinControl === true;
        if (service === "bluetooth") controls.bluetoothPairing = !!record && !!record.value && value.value.pairingControl === true;
        if (service === "network") {
            // Saved VPN rows are live-only, like brightness: never cached.
            const vpn = !!record && !!record.value && value.value.vpnControl === true ? Logic.decodeVpnProfiles(value.value.vpn) : null;
            controls.networkVpn = vpn !== null;
            if (JSON.stringify(vpn) !== JSON.stringify(nativeFields.vpnProfiles === undefined ? null : nativeFields.vpnProfiles)) {
                const fields = Object.assign({}, nativeFields);
                delete fields.vpnProfiles;
                if (vpn !== null) fields.vpnProfiles = vpn;
                nativeFields = fields;
            }
        }
        if ([service, service + "Connection", service + "Join", service + "HiddenJoin", service + "Vpn"].some(key => radioControls[key] === true && controls[key] !== true))
            retireRadioService(service);
        radioControls = controls;
    }
    function canRadio(verb) {
        if (windowRecoveryPending) return false;
        if (verb === "brightness") return nativeFields.brightnessControl === true && helper.running && !terminating;
        const service = Logic.radioService(verb);
        const kind = verb === "wifi-join-secure" ? "Join"
            : verb === "wifi-join-hidden" ? "HiddenJoin"
            : ["wifi-connect","bt-connect","bt-disconnect"].includes(verb) ? "Connection"
            : ["vpn-connect","vpn-disconnect"].includes(verb) ? "Vpn" : "";
        return !!service && radioControls[service + kind] === true && helper.running && !terminating;
    }
    // Join a scanned secured network. The password goes into this one
    // request line and nowhere else: not the pending setting, not a result.
    function sendWifiJoin(network, password, owner) {
        const setting = Logic.wifiJoinSetting(network);
        if (!setting || !Logic.validWifiPassword(password) || !canRadio("wifi-join-secure")) return false;
        const requestId = registerRadio("network", "wifi-join-secure", setting, owner);
        if (!requestId) return false;
        try { helper.write(JSON.stringify({version:1,kind:"device-action",requestId:requestId,verb:"wifi-join-secure",
                                           setting:{name:setting.name,bssid:setting.bssid,password:password}}) + "\n"); }
        catch (_) { stopUnresponsive("Wi-Fi 연결 요청을 전달하지 못했습니다."); }
        // A failed write might have reached the daemon. Never replay it.
        return true;
    }
    // Join a hidden network by name. As above, a password travels only in
    // this one request line; the pending setting holds name and security.
    function sendWifiHiddenJoin(network, password, owner) {
        const setting = network ? Logic.hiddenWifiSetting(network.name, network.security) : null;
        if (!setting || !canRadio("wifi-join-hidden")) return false;
        const open = setting.security === "open";
        if (open ? password !== "" : !Logic.validWifiPassword(password)) return false;
        const requestId = registerRadio("network", "wifi-join-hidden", setting, owner);
        if (!requestId) return false;
        const sent = open ? {name:setting.name,security:setting.security}
            : {name:setting.name,security:setting.security,password:password};
        try { helper.write(JSON.stringify({version:1,kind:"device-action",requestId:requestId,verb:"wifi-join-hidden",setting:sent}) + "\n"); }
        catch (_) { stopUnresponsive("Wi-Fi 연결 요청을 전달하지 못했습니다."); }
        // A failed write might have reached the daemon. Never replay it.
        return true;
    }
    function sendRadio(verb, setting, owner) {
        if (verb === "brightness") {
            if (!/^(?:100|[0-9]{1,2})$/.test(String(setting))) return false;
            setting = Math.max(5, Number(setting));
        }
        if (!canRadio(verb) || (verb === "brightness" ? !Number.isInteger(setting) || setting < 0 || setting > 100 : !Logic.validDeviceSetting(verb, setting))) return false;
        const requestId = registerRadio(radioService(verb), verb, setting, owner);
        if (!requestId) return false;
        try { helper.write(JSON.stringify({version:1,kind:"device-action",requestId:requestId,verb:verb,setting:setting}) + "\n"); }
        catch (_) { stopUnresponsive("무선 제어 요청을 전달하지 못했습니다."); }
        // A failed write might have reached the service. Never fall back/replay.
        return true;
    }
    function stopUnresponsive(message) {
        if (terminating) return;
        terminating = true;
        radioGeneration++;
        windowRecoveryPending = false;
        recoveryMessage = "";
        parallelRadioActions = false;
        connectionState = "restarting";
        connectionDetail = message;
        displayRecords = null;
        idleInhibitAvailable = false;
        idleNotifyAvailable = false;
        outputPowerAvailable = false;
        deviceRecords = ({});
        nativeFields = ({});
        radioControls = ({});
        resetBtPairing(message);
        invalidate(message);
        failRadios(message);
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
        radioGeneration++;
        windowRecoveryPending = false;
        recoveryMessage = "";
        parallelRadioActions = false;
        initialDeadline.stop();
        stableTimer.stop();
        launchCheck.stop();
        displayRecords = null;
        idleInhibitAvailable = false;
        idleNotifyAvailable = false;
        outputPowerAvailable = false;
        deviceRecords = ({});
        nativeFields = ({});
        radioControls = ({});
        resetBtPairing("시스템 데몬이 종료되었습니다.");
        connectionState = "restarting";
        if (!connectionDetail) connectionDetail = "창 데몬이 종료되었습니다. 다시 시작하는 중입니다.";
        invalidate("창 데몬이 종료되었습니다.");
        failRadios("시스템 데몬이 종료되었습니다.");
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
            outputPowerAvailable = value.version === 1 && value.outputPowerAvailable === true;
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
        if (value && value.kind === "device") {
            // An additive record field is ignored by older shells. Do not
            // infer capability from the presence of a radio-control field.
            if (value.version === 1 && value.parallelActions === true &&
                    ["network","bluetooth","power-profiles","backlight"].includes(value.service))
                parallelRadioActions = true;
            updateDevice(value);
            return;
        }
        if (value && value.kind === "bt-pairing") {
            const state = Logic.decodeBtPairing(value);
            if (!state) stopUnresponsive("블루투스 페어링 상태 형식이 올바르지 않습니다.");
            else {
                // Deadline expiry, power-off or completed pairing retires the
                // acknowledged session. Pending claims still need their own reply.
                btSessionClaims = btSessionClaims.filter(claim => btPairingRequests[claim.id]
                    || (claim.verb === "discover-start" ? state.discovering : !!state.pairing));
                btPairing = state;
            }
            return;
        }
        if (value && value.kind === "bt-pairing-action") {
            const reply = Logic.btPairingReply(value);
            const pending = reply ? btPairingRequests[reply.requestId] : undefined;
            if (!reply && value.requestId !== null) { stopUnresponsive("블루투스 페어링 응답 형식이 올바르지 않습니다."); return; }
            if (!pending) return;
            const rest = Object.assign({}, btPairingRequests);
            delete rest[reply.requestId];
            const index = btSessionClaims.indexOf(pending);
            if (index >= 0) {
                btSessionClaims = reply.ok ? btSessionClaims.slice(index)
                    : btSessionClaims.filter(claim => claim !== pending);
            }
            btPairingRequests = rest;
            finishBtRelease();
            btPairingReplied(pending.owner, pending.verb, reply.ok, reply.ok ? "" : Logic.btPairingReplyMessage(reply.error));
            return;
        }
        if (value && value.kind === "device-action") {
            const service = value.service;
            const slot = Object.prototype.hasOwnProperty.call(radioSlots, service) ? radioSlots[service] : null;
            if (slot && value.requestId === slot.id) {
                const result = slot.verb === "brightness" ? Logic.backlightResult(value) : Logic.radioResult(value, slot.verb, slot.setting);
                if (!result) {
                    const message = "무선 제어 응답 형식이 올바르지 않습니다.";
                    deferRecovery(message);
                    completeRadio(service, {ok:false,message:message});
                } else {
                    updateDevice({version:1,kind:"device",service:service,ok:value.value !== null,value:value.value});
                    completeRadio(service,result);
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
    function windowRequestAvailable() {
        return ready && helper.running && !actionBusy
            && !windowRequestGate.launching && !windowRequestGate.retiring;
    }
    // The request belongs to the observation used to validate its targets.
    // Publishing pending/undo properties can synchronously retire it. Never
    // stamp the newer connection epoch onto a request from the old one.
    function dispatchWindowRequest(request, owner, resetUndo, undoRecord, errorMessage, receipt) {
        if (!windowRequestAvailable()) return false;
        const observed = snapshot;
        windowRequestGate.launching = true;
        let sent = false;
        try {
            const id = nextRequestId();
            request.requestId = id;
            if (observed.sessionEpoch) request.sessionEpoch = observed.sessionEpoch;
            if (resetUndo) {
                clearWorkspaceUndo();
                if (undoRecord) {
                    workspaceUndoRecord = undoRecord;
                    workspaceUndoExpiry.restart();
                }
            }
            pendingCount = request.targets.length || 1;
            pendingOwner = owner || null;
            pendingVerb = request.verb;
            pending = id;
            deadline.restart();
            if (pending !== id || snapshot !== observed || !helper.running || terminating || windowRecoveryPending)
                return false;
            try {
                windowRequestGate.receipt = receipt || null;
                helper.write(JSON.stringify(request) + "\n");
                sent = true;
                return true;
            } catch (_) {
                windowRequestGate.receipt = null;
                stopUnresponsive(errorMessage);
                return false;
            }
        } finally {
            if (!sent) {
                // An invalidation may already have completed this request.
                // The reservation prevents another request from taking the slot.
                clearPending();
                if (resetUndo) clearWorkspaceUndo();
            }
            windowRequestGate.launching = false;
        }
    }
    function send(verb, rows, owner, workspace, receipt) {
        if (!windowRequestAvailable() || !rows.length || rows.length > 16) return false;
        if (!rows.every(row => Logic.canWindowAction(row, verb, capabilities))) return false;
        if (verb === "move-workspace") {
            if (rows.length !== 1 || !Logic.canMoveWorkspace(rows[0], workspace, capabilities)) return false;
        } else if (workspace !== undefined) return false;
        const request = {version:1, verb:verb, targets:rows.map(row => ({id:row.id,appId:row.appId}))};
        if (workspace !== undefined) request.workspace = workspace;
        return dispatchWindowRequest(request,owner,verb==="move-workspace",null,"창 작업을 전달하지 못했습니다.",receipt);
    }
    function moveToWorkspace(windowId,id,owner,expected) {
        return dispatchWorkspaceMove(windowId,id,owner,false,expected);
    }
    function dispatchWorkspaceMove(windowId,id,owner,undoing,expected) {
        const row = windows.find(w=>w.id===windowId);
        if (!windowRequestAvailable() || !Logic.canMoveToWorkspace(row,workspaces,id,capabilities)) return false;
        if (expected !== undefined) {
            if (!expected || expected.sessionEpoch!==snapshot.sessionEpoch || expected.appId!==row.appId
                    || expected.from!==row.workspaceRef
                    || typeof expected.fromOutput!=="string" || !expected.fromOutput
                    || typeof expected.output!=="string" || !expected.output) return false;
            const from=workspaces.find(ws=>ws.id===row.workspaceRef), to=workspaces.find(ws=>ws.id===id);
            if (!from || !to || from.output!==expected.fromOutput || to.output!==expected.output
                    || (expected.destinationActive===true && to.active!==true)) return false;
        }
        const undoRecord = undoing === true ? null : Logic.workspaceUndoStart(snapshot,row,id);
        const request = {version:1,verb:"move-workspace-ref",
            targets:[{id:row.id,appId:row.appId}],workspaceRef:id,sourceWorkspaceRef:row.workspaceRef};
        if (expected !== undefined) {
            request.sourceOutput=expected.fromOutput;
            request.destinationOutput=expected.output;
            request.destinationActive=expected.destinationActive===true;
        }
        return dispatchWindowRequest(request,owner,true,undoRecord,"작업공간 이동 요청을 전달하지 못했습니다.");
    }
    function moveToOutput(choice, owner) {
        if (!ready || actionBusy || !choice) return false;
        const row=windows.find(w=>w.id===choice.id);
        if (!Logic.validOutputMove(row,choice,workspaces,Quickshell.screens,
                                   capabilities,snapshot.sessionEpoch)) return false;
        return moveToWorkspace(choice.id,choice.workspaceRef,owner,
            Object.assign({},choice,{destinationActive:true}));
    }
    function focusWorkspace(id, owner) {
        if (!windowRequestAvailable() || !Logic.canFocusWorkspace(workspaces,id,capabilities)) return false;
        const request = {version:1,verb:"focus-workspace",targets:[],workspaceRef:id};
        return dispatchWindowRequest(request,owner,false,null,"작업공간 전환 요청을 전달하지 못했습니다.");
    }
    function windowAction(verb, id, owner, workspace) {
        return send(verb, windows.filter(row => row.id === id), owner, workspace);
    }
    // A true return means the focus request was sent, not that it succeeded.
    // Only the matching daemon result or retirement settles the receipt.
    function windowActionWithResult(verb, id, owner, receipt) {
        if (verb !== "activate" || typeof receipt !== "function") return false;
        return send(verb, windows.filter(row => row.id === id), owner, undefined, receipt);
    }
    function activateApp(appId, rect, owner, outputName) {
        const output = Logic.dockOutput(Array.from(Quickshell.screens), rect, outputName);
        if (output === null) return false;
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
    readonly property Timer networkDeadline: Timer {
        interval: monitor.actionTimeoutMs
        onTriggered: monitor.radioTimedOut("network")
    }
    readonly property Timer bluetoothDeadline: Timer {
        interval: monitor.actionTimeoutMs
        onTriggered: monitor.radioTimedOut("bluetooth")
    }
    readonly property Timer backlightDeadline: Timer {
        interval: monitor.actionTimeoutMs
        onTriggered: monitor.radioTimedOut("backlight")
    }
    readonly property Timer profileDeadline: Timer {
        interval: monitor.actionTimeoutMs
        onTriggered: monitor.radioTimedOut("power-profiles")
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
