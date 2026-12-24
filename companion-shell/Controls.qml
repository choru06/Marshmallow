pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQml.Models
import "FocusGeometry.js" as Geometry
import "mallow-kit" as Kit
import "mallow-kit/SemanticKeys.js" as SemanticKeys
import "mallow-kit/LayoutOrder.js" as LayoutOrder
import Quickshell
import Quickshell.Io
import "icons/Fluent.js" as Fluent
import "Accessibility.js" as A11y
import "SettingsSchema.js" as SettingsSchema
import "Format.js" as Format
import "design.js" as Design
import "BatteryLogic.js" as BatteryLogic
import "ControlTileFinish.js" as TileFinish
import "ThemeCatalog.js" as Catalog
import "standalone/StandaloneLogic.js" as Standalone
import "standalone/SwitchUserLogic.js" as SwitchUser

// The standalone sheet and its settings page share the same live controls.
// Embedded hosts keep the full, single-page presentation.
Item {
    id: controls
    required property var stateModel
    property bool compactMode: false
    property bool settingsMode: false
    signal settingsRequested()
    readonly property bool settings: settingsMode && stateModel.standaloneMode === true
    readonly property bool compact: compactMode && !settings && stateModel.standaloneMode === true
    property string settingsCategory: "general"
    readonly property bool general: !settings || settingsCategory === "general"
    readonly property bool network: !settings || settingsCategory === "network"
    readonly property bool hardware: !settings || settingsCategory === "device"
    readonly property bool tools: !settings || settingsCategory === "tools"
    readonly property var theme: stateModel.theme
    readonly property var recording: stateModel.recordingTool ?? null
    MotionStyle { id: motion; theme: controls.theme; channel: "controls" }
    readonly property var device: stateModel.device
    // Read the shared, validated source rather than caching a device snapshot.
    readonly property var batteryReading: BatteryLogic.presentation(stateModel.batteryState?.reading)
    function batteryStateLabel(reading) {
        if (!reading) return "";
        switch (reading.state) {
        case "charging": return qsTr("충전 중");
        case "discharging": return qsTr("배터리 사용");
        case "full": return qsTr("충전 완료");
        case "empty": return qsTr("배터리 방전");
        case "pending-charge": return qsTr("충전 대기");
        case "pending-discharge": return qsTr("방전 대기");
        default: return reading.plugged ? qsTr("전원 연결") : qsTr("배터리 사용");
        }
    }
    // PipeWire's default output, read live so hardware keys and a new output show
    // at once. The polled snapshot is the fallback where PipeWire is unavailable.
    readonly property var liveVolume: stateModel.liveVolume || null
    readonly property var sound: liveVolume
        ? (Number.isFinite(liveVolume.percent) && liveVolume.percent >= 0
            ? {value: liveVolume.percent, muted: liveVolume.muted === true} : null)
        : (device && device.sound) || null
    readonly property var mic: (device && device.mic) || null
    // A microphone can be present even when there is no default speaker.
    readonly property var microphoneState: stateModel.audioState || liveVolume
    readonly property var privacyState: stateModel.privacyState || null
    readonly property bool audioInputActive: !!privacyState && privacyState.active === true
    readonly property bool liveMic: !!microphoneState && microphoneState.sourceReady === true
    // Object identity matters: PipeWire can reuse a node's numeric id.
    readonly property var microphoneTarget: liveMic && !sourceSelectionBusy ? microphoneState.source ?? null : null
    readonly property bool micAvailable: liveMic || (!!mic && mic.available === true)
    readonly property bool micMuted: liveMic ? microphoneState.micMuted === true : !!mic && mic.muted === true
    readonly property real micLevel: {
        const level = liveMic ? microphoneState.micPercent : micAvailable && mic ? mic.value : -1;
        return Number.isFinite(level) && level >= 0 ? Math.min(100, level) : -1;
    }
    // The independent session shares VolumeState across all outputs.
    readonly property var sourceChoices: stateModel.standaloneMode === true && microphoneState
        && Array.isArray(microphoneState.sourceNodes) ? microphoneState.sourceNodes : []
    // Repeater's modelData may be converted through a QVariant map. Carry a
    // snapshot index and revision, then resolve the original live object
    // rather than comparing a copied delegate value with the provider.
    property int sourceChoiceRevision: 0
    onSourceChoicesChanged: sourceChoiceRevision++
    readonly property var sourceChoiceRows: sourceChoices.map((node, index) => ({
        id: node.id, index: index, revision: sourceChoiceRevision
    }))
    function sourceChoiceNode(row) {
        if (!row || row.revision !== sourceChoiceRevision || !Number.isInteger(row.index)
                || row.index < 0 || row.index >= sourceChoices.length) return null;
        const node = sourceChoices[row.index];
        return node && node.id === row.id ? node : null;
    }
    readonly property var activeSource: microphoneState
        ? sourceChoices.find(node => node === microphoneState.source) || null : null
    readonly property bool sourceSelectionBusy: stateModel.standaloneMode === true && !!microphoneState
        && microphoneState.sourceSelectionBusy === true
    function sourceName(node) {
        return node ? String(node.description || node.nickname || node.name || ("입력 장치 " + node.id)) : "";
    }
    readonly property var outputState: stateModel.audioState || liveVolume
    readonly property bool nativeOutputSelection: !!outputState && outputState.outputSelectionAvailable === true
    readonly property bool sinkSelectionBusy: !!outputState && outputState.sinkSelectionBusy === true
    readonly property string sinkSelectionMessage: outputState ? outputState.sinkSelectionMessage || "" : ""
    readonly property var outputChoices: nativeOutputSelection && Array.isArray(outputState.outputNodes)
        ? outputState.outputNodes : []
    property int outputChoiceRevision: 0
    onOutputChoicesChanged: outputChoiceRevision++
    readonly property var outputChoiceRows: outputChoices.map((node, index) => ({
        id: node.id, name: node.description || node.nickname || node.name,
        index: index, revision: outputChoiceRevision
    }))
    function outputChoiceNode(row) {
        if (!row || !nativeOutputSelection || row.revision !== outputChoiceRevision
                || !Number.isInteger(row.index) || row.index < 0 || row.index >= outputChoices.length) return null;
        const node = outputChoices[row.index];
        return node && node.id === row.id ? node : null;
    }
    readonly property bool hasLiveOutputs: !!liveVolume && Array.isArray(liveVolume.outputs) && liveVolume.outputs.length > 0
    readonly property var outputs: nativeOutputSelection ? outputChoiceRows
        : hasLiveOutputs ? liveVolume.outputs : device && Array.isArray(device.sinks) ? device.sinks : []
    readonly property var activeSinkId: nativeOutputSelection ? outputState.defaultSink
        : liveVolume && liveVolume.defaultSink !== null && liveVolume.defaultSink !== undefined
        ? liveVolume.defaultSink : device ? device.defaultSink : null
    readonly property var activeOutput: outputs.find(output => output.id === activeSinkId) || null
    readonly property var volumeTarget: sinkSelectionBusy ? null
        : liveVolume && liveVolume.sinkReady === true && liveVolume.sink
        ? liveVolume.sink : activeSinkId ?? null
    readonly property bool hasOutputs: outputs.length > 0 || (!!sound && sound.value >= 0) || sinkSelectionMessage !== ""
    readonly property var wifi: (device && device.wifi) || null
    // "off" is the radio switched off in software; "blocked" is rfkill (airplane
    // mode or a hardware switch). Native radio events carry only enabled/name.
    readonly property string wifiState: {
        if (!wifi) return "";
        if (wifi.blocked === true || wifi.state === "blocked") return "blocked";
        if (wifi.enabled !== true) return "off";
        if (["connected", "connecting", "disconnected"].includes(wifi.state)) return wifi.state;
        return wifi.name ? "connected" : "disconnected";
    }
    readonly property var wifiPresentation: Standalone.wifiConnectivityPresentation(wifi, wifiState)
    readonly property bool wifiOffline: wifiPresentation.needsHelp
    readonly property string wifiStatusText: wifiPresentation.status
    property bool networkInfoExpanded: false
    // The saved profile a tap in the network list is activating.
    property string wifiConnecting: ""
    property string nearbyJoining: ""
    function connectWifi(name) {
        if (wifiConnecting !== "" || nearbyJoining !== "") return;
        wifiConnecting = name;
        wifiConnectDeadline.restart();
        stateModel.runAction("wifi-connect", name);
    }
    function connectSavedWifi(candidate) {
        if (!radioDrawer.expanded || !radioDrawer.isWifi || !radioDrawer.radioOn
                || radioDrawer.page?.savedWifiField.inputMethodComposing === true || wifiConnecting !== "" || nearbyJoining !== ""
                || stateModel.deviceState?.mutationBusy === true || stateModel.deviceState?.stale === true) return false;
        const target = Standalone.savedWifiTarget(radioDrawer.shownSavedWifiRows, candidate);
        if (!target || target.active) return false;
        connectWifi(target.name);
        return true;
    }
    function finishWifiConnect() { wifiConnecting = ""; wifiConnectDeadline.stop(); }
    // bridge.py gives nmcli 20 s; a reply always arrives before this.
    Timer { id: wifiConnectDeadline; interval: 25000; onTriggered: controls.wifiConnecting = "" }
    Connections {
        target: controls.stateModel
        ignoreUnknownSignals: true
        function onActionMessageChanged() {
            if (controls.stateModel.actionMessage) {
                controls.finishWifiConnect();
                controls.nearbyJoining = "";
            }
        }
        // A failure can still be a joined network whose autoconnect could not
        // be switched off; the helper's own message says which.
        function onBtPairingReplied(verb, ok, message) {
            if (!ok) controls.btPairingNotice = message;
            else if (verb === "remove") controls.btPairingNotice = "기기를 지웠습니다. 다시 쓰려면 새 기기 찾기로 페어링하세요.";
        }
        function onWifiOpenJoinFinished(ok, message) {
            controls.nearbyJoining = "";
            if (!radioDrawer.nearbyOpen) return;
            radioDrawer.nearbyRows = [];
            radioDrawer.nearbyMessage = ok ? "연결했습니다. 다시 검색하세요." : message || "연결하지 못했습니다. 다시 검색하세요.";
        }
        // Wrong passwords and timeouts keep the form open for another try by
        // hand; anything else closes it and says why. Nothing retries itself.
        function onWifiSecureJoinFinished(ok, error, message) {
            controls.nearbyJoining = "";
            if (!radioDrawer.nearbyOpen || controls.secureJoinTarget === null) return;
            if (!ok && ["wrong-password", "auth-timeout", "timeout", "join-failed"].includes(error)) {
                controls.secureJoinError = message || "연결하지 못했습니다. 암호를 확인하세요.";
                Qt.callLater(controls.focusSecurePassword, true);
                return;
            }
            controls.closeSecureJoin(false);
            radioDrawer.nearbyRows = [];
            radioDrawer.nearbyMessage = ok ? "연결했습니다. 다시 검색하세요." : message || "연결하지 못했습니다. 다시 검색하세요.";
        }
        // A hidden network keeps its form for anything the user can fix by
        // hand (password, name, security choice); nothing retries itself.
        function onWifiHiddenJoinFinished(ok, error, message) {
            if (controls.nearbyJoining === "hidden") controls.nearbyJoining = "";
            if (!radioDrawer.nearbyOpen || !controls.hiddenJoinOpen) return;
            if (!ok && ["wrong-password", "auth-timeout", "timeout", "join-failed", "not-found", "security-mismatch"].includes(error)) {
                controls.hiddenJoinError = message || "연결하지 못했습니다. 이름과 보안 방식을 확인하세요.";
                const password = ["wrong-password", "auth-timeout"].includes(error) && controls.hiddenJoinSecurity !== "open";
                Qt.callLater(password ? controls.focusHiddenPassword : controls.focusHiddenName, true);
                return;
            }
            const name = radioDrawer.page ? radioDrawer.page.hiddenNameField.text : "";
            controls.closeHiddenJoin(false);
            radioDrawer.nearbyMessage = ok ? "‘" + name + "’에 연결했습니다."
                : message || "숨겨진 네트워크에 연결하지 못했습니다.";
        }
    }
    // Password entry for a scanned secured network without a saved profile,
    // only where the standalone daemon can join it. The password lives in the
    // field until the form closes; it is handed to the daemon once per tap.
    readonly property bool secureJoinReady: stateModel.standaloneMode === true && stateModel.wifiSecureJoinReady === true
        && typeof stateModel.joinSecureWifi === "function"
    property var secureJoinTarget: null
    property var secureJoinOpener: null
    property string secureJoinError: ""
    property bool securePasswordVisible: false
    function nearbySecurity(row) {
        return row.open ? "open" : ["personal", "enterprise", "other"].includes(row.security) ? row.security : "unknown";
    }
    function savedWifi(name) {
        const list = device && Array.isArray(device.wifiList) ? device.wifiList : [];
        return list.some(row => row && row.name === name);
    }
    // Saved profiles are addressed by name, not by the scanned BSSID or
    // security kind. A same-name security collision cannot safely identify
    // which saved profile the user intended from a nearby row.
    function ambiguousSavedWifi(row) {
        return savedWifi(row.name) && radioDrawer.nearbyRows.some(item =>
            item.name === row.name && nearbySecurity(item) !== nearbySecurity(row));
    }
    function openSecureJoin(row, opener) {
        const kind = nearbySecurity(row);
        if (kind === "enterprise" || kind === "other") {
            closeSecureJoin(false);
            radioDrawer.nearbyMessage = kind === "enterprise"
                ? "‘" + row.name + "’은(는) 회사·학교용(802.1X) 보안을 씁니다. 이 보안 방식은 아직 지원하지 않습니다."
                : "‘" + row.name + "’의 보안 방식은 아직 지원하지 않습니다.";
            return;
        }
        const target = Standalone.wifiJoinSetting(row);
        if (!target) return;
        closeHiddenJoin(false);
        radioDrawer.nearbyMessage = "";
        secureJoinTarget = target;
        secureJoinOpener = opener || null;
        secureJoinError = "";
        securePasswordVisible = false;
        if (radioDrawer.page) radioDrawer.page.passwordField.text = "";
        Qt.callLater(focusSecurePassword, false);
    }
    function focusSecurePassword(select) {
        const field = radioDrawer.page ? radioDrawer.page.passwordField : null;
        if (secureJoinTarget === null || !field || !field.visible) return;
        field.forceActiveFocus(Qt.TabFocusReason);
        if (select) field.selectAll();
    }
    function closeSecureJoin(restoreFocus) {
        const opener = secureJoinOpener;
        if (radioDrawer.page) radioDrawer.page.passwordField.text = "";
        secureJoinTarget = null;
        secureJoinOpener = null;
        secureJoinError = "";
        securePasswordVisible = false;
        if (restoreFocus && opener && opener.visible) opener.forceActiveFocus(Qt.TabFocusReason);
    }
    function cancelSecureJoin() {
        if (nearbyJoining !== "") return;
        closeSecureJoin(true);
    }
    function submitSecureJoin() {
        if (secureJoinTarget === null || nearbyJoining !== "" || wifiConnecting !== "" || nearbyScan.running) return;
        const password = radioDrawer.page ? radioDrawer.page.passwordField.text : "";
        const problem = Standalone.wifiPasswordProblem(password);
        if (problem !== "") {
            secureJoinError = passwordProblemText(problem);
            focusSecurePassword(false);
            return;
        }
        if (!stateModel.joinSecureWifi(secureJoinTarget, password)) {
            secureJoinError = "지금은 연결을 시작할 수 없습니다. 잠시 뒤 다시 시도하세요.";
            return;
        }
        secureJoinError = "";
        nearbyJoining = secureJoinTarget.bssid;
    }
    function passwordProblemText(problem) {
        return problem === "short" ? "암호는 8자 이상이어야 합니다."
            : problem === "long" ? "암호가 너무 깁니다. 63자까지 입력할 수 있습니다."
            : problem === "invalid" ? "암호에 쓸 수 없는 문자가 있습니다."
            : "암호를 입력하세요.";
    }
    // A hidden network (its name is not broadcast) is named by hand, only
    // where the standalone daemon offers it (hiddenJoinControl). Like the
    // password above, name and password live in the form until it closes.
    // Company/school 802.1X is not offered.
    readonly property bool hiddenJoinReady: stateModel.standaloneMode === true && stateModel.wifiHiddenJoinReady === true
        && typeof stateModel.joinHiddenWifi === "function"
    readonly property var hiddenSecurityOptions: [["personal", "개인용 암호"], ["wpa3", "WPA3 전용"], ["open", "암호 없음"]]
    property bool hiddenJoinOpen: false
    property var hiddenJoinOpener: null
    property string hiddenJoinSecurity: "personal"
    property string hiddenJoinError: ""
    property bool hiddenPasswordVisible: false
    function openHiddenJoin(opener) {
        if (!hiddenJoinReady || !radioDrawer.expanded || !radioDrawer.isWifi || !radioDrawer.radioOn || !radioDrawer.nearbyOpen
                || nearbyScan.running || nearbyJoining !== "" || wifiConnecting !== "") return;
        closeSecureJoin(false);
        radioDrawer.nearbyMessage = "";
        if (radioDrawer.page) {
            radioDrawer.page.hiddenNameField.text = "";
            radioDrawer.page.hiddenPasswordField.text = "";
        }
        hiddenJoinSecurity = "personal";
        hiddenJoinError = "";
        hiddenPasswordVisible = false;
        hiddenJoinOpener = opener || null;
        hiddenJoinOpen = true;
        Qt.callLater(focusHiddenName, false);
    }
    function focusHiddenName(select) {
        const field = radioDrawer.page ? radioDrawer.page.hiddenNameField : null;
        if (!hiddenJoinOpen || !field || !field.visible) return;
        field.forceActiveFocus(Qt.TabFocusReason);
        if (select) field.selectAll();
    }
    function focusHiddenPassword(select) {
        const field = radioDrawer.page ? radioDrawer.page.hiddenPasswordField : null;
        if (!hiddenJoinOpen || !field || !field.visible) return;
        field.forceActiveFocus(Qt.TabFocusReason);
        if (select) field.selectAll();
    }
    function chooseHiddenSecurity(value) {
        if (nearbyJoining !== "" || !hiddenSecurityOptions.some(option => option[0] === value)) return;
        hiddenJoinSecurity = value;
        hiddenJoinError = "";
        // A password typed for another choice is not kept for "no password".
        if (value === "open" && radioDrawer.page) radioDrawer.page.hiddenPasswordField.text = "";
    }
    function closeHiddenJoin(restoreFocus) {
        const opener = hiddenJoinOpener;
        if (radioDrawer.page) {
            radioDrawer.page.hiddenNameField.text = "";
            radioDrawer.page.hiddenPasswordField.text = "";
        }
        hiddenJoinOpen = false;
        hiddenJoinOpener = null;
        hiddenJoinError = "";
        hiddenJoinSecurity = "personal";
        hiddenPasswordVisible = false;
        if (restoreFocus && opener && opener.visible) opener.forceActiveFocus(Qt.TabFocusReason);
    }
    function cancelHiddenJoin() {
        if (nearbyJoining !== "") return;
        closeHiddenJoin(true);
    }
    function submitHiddenJoin() {
        if (!hiddenJoinOpen || nearbyJoining !== "" || wifiConnecting !== "" || nearbyScan.running || !radioDrawer.page) return;
        const name = radioDrawer.page.hiddenNameField.text;
        const nameProblem = Standalone.hiddenWifiNameProblem(name);
        if (nameProblem !== "" || savedWifi(name)) {
            hiddenJoinError = nameProblem === "long" ? "네트워크 이름이 너무 깁니다. 32바이트(한글은 10자 정도)까지 입력할 수 있습니다."
                : nameProblem === "invalid" ? "네트워크 이름에 쓸 수 없는 문자가 있습니다."
                : nameProblem === "empty" ? "네트워크 이름을 입력하세요."
                : "이미 저장된 네트워크입니다. 저장된 네트워크 목록에서 연결하세요.";
            focusHiddenName(false);
            return;
        }
        const open = hiddenJoinSecurity === "open";
        const password = open ? "" : radioDrawer.page.hiddenPasswordField.text;
        const problem = open ? "" : Standalone.wifiPasswordProblem(password);
        if (problem !== "") {
            hiddenJoinError = passwordProblemText(problem);
            focusHiddenPassword(false);
            return;
        }
        if (!stateModel.joinHiddenWifi({name: name, security: hiddenJoinSecurity}, password)) {
            hiddenJoinError = "지금은 연결을 시작할 수 없습니다. 잠시 뒤 다시 시도하세요.";
            return;
        }
        hiddenJoinError = "";
        nearbyJoining = "hidden";
    }
    // Nearby networks are transient and read only on a deliberate gesture.
    // A late response after closing the drawer or switching radios is ignored.
    BridgeProcess {
        id: nearbyScan
        objectName: "nearbyWifiRequest"
        timeoutMs: 15000
        property int generation: -1
        onFinished: result => {
            if (generation !== radioDrawer.nearbyGeneration || !radioDrawer.nearbyOpen
                    || !radioDrawer.radioOn || !radioDrawer.isWifi) return;
            const rows = result.ok && result.value ? result.value.wifiNearby : null;
            if (!controls.validNearbyRows(rows)) {
                radioDrawer.nearbyRows = [];
                radioDrawer.nearbyMessage = result.message || "주변 Wi-Fi를 찾지 못했습니다. 다시 시도하세요.";
                return;
            }
            radioDrawer.nearbyRows = rows;
            radioDrawer.nearbyMessage = rows.length ? "" : "주변 Wi-Fi가 없습니다.";
        }
    }
    function validNearbyRows(rows) {
        return Array.isArray(rows) && rows.length <= 40
            && rows.every(row => row && typeof row.name === "string" && row.name.length > 0 && row.name.length <= 256
                && typeof row.bssid === "string" && /^(?:[0-9A-F]{2}:){5}[0-9A-F]{2}$/.test(row.bssid)
                && Number.isInteger(row.signal) && row.signal >= 0 && row.signal <= 100
                && typeof row.open === "boolean" && typeof row.active === "boolean"
                && (row.band === undefined || ["2.4","5","6"].includes(row.band)))
            && new Set(rows.map(row => row.bssid)).size === rows.length;
    }
    function scanNearbyWifi() {
        if (!radioDrawer.expanded || !radioDrawer.isWifi || !radioDrawer.radioOn || nearbyScan.running || nearbyJoining !== "") return;
        controls.closeSecureJoin(false);
        controls.closeHiddenJoin(false);
        radioDrawer.nearbyOpen = true;
        radioDrawer.resetNearbyFilter();
        radioDrawer.nearbyRows = [];
        radioDrawer.nearbyMessage = "";
        nearbyScan.generation = ++radioDrawer.nearbyGeneration;
        if (!nearbyScan.start(["python3", "-B", Quickshell.shellPath("bridge.py"), "wifi-nearby"]))
            radioDrawer.nearbyMessage = "주변 Wi-Fi 검색을 시작하지 못했습니다. 다시 시도하세요.";
    }
    function joinNearbyWifi(row, opener) {
        if (!radioDrawer.expanded || !radioDrawer.isWifi || !radioDrawer.radioOn
                || !radioDrawer.nearbyOpen || nearbyScan.running || nearbyJoining !== "" || wifiConnecting !== ""
                || !radioDrawer.shownNearbyRows.some(item => item.bssid === row.bssid && item.name === row.name
                    && item.open === row.open && nearbySecurity(item) === nearbySecurity(row) && !item.active)) return;
        if (!row.open) {
            if (secureJoinReady) {
                // A saved profile is joined by name, never added a second time.
                if (ambiguousSavedWifi(row)) {
                    closeSecureJoin(false);
                    radioDrawer.nearbyMessage = "같은 이름에 다른 보안 방식이 있습니다. 저장된 네트워크 목록에서 직접 선택하세요.";
                } else if (savedWifi(row.name)) connectWifi(row.name);
                else openSecureJoin(row, opener);
            } else if (radioDrawer.moduleReady) openModule(radioDrawer.module);
            return;
        }
        closeSecureJoin(false);
        closeHiddenJoin(false);
        nearbyJoining = row.bssid;
        stateModel.runAction("wifi-join-open", JSON.stringify({bssid: row.bssid, name: row.name}));
    }
    // New Bluetooth devices, standalone daemon only (pairingControl). The
    // daemon bounds discovery, runs one pairing and owns the passkey prompt;
    // this sheet starts and answers each step on an explicit tap.
    readonly property bool btPairingAvailable: stateModel.btPairingAvailable === true
        && typeof stateModel.btPairingAction === "function"
    readonly property var btPairing: btPairingAvailable ? stateModel.btPairing || null : null
    readonly property var btSession: btPairing && btPairing.pairing ? btPairing.pairing : null
    readonly property bool btPairingShown: radioDrawer.expanded && !radioDrawer.isWifi && radioDrawer.radioOn && btPairingAvailable
    property bool btListNeedsRelease: false
    onBtPairingShownChanged: {
        if (btPairingShown) btListNeedsRelease = true;
        else releaseBtList();
    }
    property string btPairingNotice: ""
    property string btForgetAddress: ""
    property string btForgetName: ""
    readonly property var btPaired: device ? device.btDevices : undefined
    readonly property var btSummary: Standalone.btPairedSummary(btPaired)
    readonly property var btNameIndex: radioDrawer.rowsBuilt && !radioDrawer.isWifi
        ? Standalone.btPairedNameIndex(btPaired) : null
    readonly property bool btFresh: stateModel.deviceState?.stale !== true
    readonly property bool btRowsEditable: btFresh && stateModel.deviceState?.mutationBusy !== true
        && !btSession
    function changePairedBt(candidate) {
        if (!radioDrawer.expanded || radioDrawer.isWifi || !radioDrawer.radioOn || !btRowsEditable) return false;
        const target = Standalone.btPairedTarget(btPaired, candidate);
        if (!target || !radioDrawer.shownBtRows.some(row => row.address === target.address)) return false;
        stateModel.runAction(target.connected ? "bt-disconnect" : "bt-connect", target.address);
        return true;
    }
    function btAction(verb, arg) {
        if (!btPairingAvailable) return false;
        btPairingNotice = "";
        const sent = stateModel.btPairingAction(verb, arg);
        if (!sent) btPairingNotice = "블루투스 요청을 시작할 수 없습니다.";
        return sent;
    }
    function toggleBtDiscovery() {
        if (!btPairingShown || btSession) return;
        btForgetAddress = "";
        radioDrawer.btNearbyOpen = true;
        btAction(btPairing && btPairing.discovering ? "discover-stop" : "discover-start");
    }
    function pairBtDevice(row) {
        if (!btPairingShown || btSession || !btPairing
                || !btPairing.nearby.some(item => item.address === row.address)) return;
        btForgetAddress = "";
        btAction("pair", row.address);
    }
    function askForgetBtDevice(row) {
        if (!btPairingShown || btSession) return;
        btForgetAddress = row.address;
        btForgetName = row.name || row.address;
        Qt.callLater(() => { const button = radioDrawer.page?.forgetCancelButton; if (button && button.visible) button.forceActiveFocus(Qt.TabFocusReason); });
    }
    function forgetBtDevice() {
        const address = btForgetAddress;
        btForgetAddress = "";
        if (address !== "" && btPairingShown && !btSession) btAction("remove", address);
    }
    // Hiding the drawer, losing the radio and destroying the sheet can overlap.
    function releaseBtList() {
        if (!btListNeedsRelease) return;
        btListNeedsRelease = false;
        if (btPairingAvailable) stateModel.releaseBtSession();
    }
    function endBtSession() {
        radioDrawer.btNearbyOpen = false;
        radioDrawer.btStateFilter = "";
        const field = radioDrawer.page ? radioDrawer.page.btField : null;
        if (field) {
            if (field.inputMethodComposing) Qt.inputMethod.reset();
            field.clear();
        }
        btForgetAddress = "";
        btPairingNotice = "";
    }
    onBtSessionChanged: if (btSession && btSession.phase === "confirm" && btPairingShown)
        Qt.callLater(() => { const button = radioDrawer.page?.pairingRejectButton; if (button && button.visible) button.forceActiveFocus(Qt.TabFocusReason); })
    onDeviceChanged: {
        if (wifiConnecting === "" || !device) return;
        const list = Array.isArray(device.wifiList) ? device.wifiList : [];
        if (list.some(row => row.name === wifiConnecting && row.active === true)
                || (wifi && wifi.state === "connected" && wifi.name === wifiConnecting)) finishWifiConnect();
    }
    readonly property bool captureAvailable: stateModel.captureReady === true
        || (!!stateModel.captureTool && stateModel.captureTool.available === true)
    readonly property var bluetooth: (device && device.bluetooth) || null
    readonly property var dnd: (device && device.dnd) || null
    readonly property bool hasBrightness: !!device && typeof device.brightness === "number" && Number.isFinite(device.brightness)
    readonly property var modules: stateModel.standaloneMode === true ? [] : stateModel.modules || []
    readonly property var displays: stateModel.standaloneMode === true ? (stateModel.standaloneDisplays || []) : []
    readonly property var displayLayout: Standalone.screenLayout(stateModel.standaloneMode === true ? (stateModel.standaloneScreens || []) : [])
    readonly property string currentDisplay: stateModel.targetScreen ? String(stateModel.targetScreen.name) : ""
    readonly property var displayIdentityRows: Standalone.displayIdentificationRows(
        stateModel.standaloneMode === true ? (stateModel.standaloneScreens || []) : [])
    readonly property bool displayIdentifyActive: stateModel.displayIdentificationActive === true
    readonly property bool displayIdentifyReady: displayOpen && displayIdentityRows.length > 1
        && stateModel.displayIdentificationAvailable === true
        && typeof stateModel.identifyDisplays === "function" && typeof stateModel.cancelDisplayIdentification === "function"
        && !displayApply.running && displayRequest === null
    function displayIdentityName(name) {
        const row = displayIdentityRows.find(item => item.name === name);
        return row ? row.number + " · " + name : name;
    }
    function displayIdentityNumber(name) {
        const row = displayIdentityRows.find(item => item.name === name);
        return row ? row.number : 0;
    }
    function toggleDisplayIdentification() {
        if (!displayIdentifyReady) return false;
        if (displayIdentifyActive) {
            stateModel.cancelDisplayIdentification();
            return true;
        }
        return stateModel.identifyDisplays();
    }
    function stopDisplayIdentification() {
        if (typeof stateModel.cancelDisplayIdentification === "function") stateModel.cancelDisplayIdentification();
    }
    function displayGeometry(name) { return displayLayout.find(row=>row.name===name) || null; }
    readonly property bool standaloneVisible: visible && stateModel.standaloneMode === true
    readonly property bool nativePower: stateModel.standaloneMode === true && sessionRequest.compositor !== "kwin"
    // Publish both lists together: a transition between available and blocked
    // must not momentarily remove the opener and dismiss its explanation.
    readonly property var sessionPowerOptions: {
        const snapshot = standaloneVisible ? device?.powerCapabilities : null;
        const actions = Standalone.powerActions(snapshot);
        const blocked = nativePower && standaloneVisible
            ? Standalone.blockedPowerActions(snapshot, stateModel.sessionBlocked) : [];
        return { snapshot, actions, blocked };
    }
    readonly property var powerActions: sessionPowerOptions.actions
    // 사용자 전환 is added only after this opening's own --check said so.
    readonly property bool switchUserShellLock: stateModel.lockRouter?.nativeEffective === true
    readonly property var baseSessionActions: SwitchUser.offeredActions(stateModel.sessionActions,
        standaloneVisible && nativePower ? switchUserOffer : null, switchUserShellLock)
    readonly property var sessionActions: baseSessionActions.concat(powerActions)
    readonly property var sessionMenu: Array.from(new Set(baseSessionActions
        .concat(sessionPowerOptions.actions, sessionPowerOptions.blocked)))
    // A preview can be superseded while its process drains. Only queue a
    // replacement read, never a session action. All dispatch is user-driven.
    property int powerEpoch: 0
    property int readingPower: 0
    property int sendingPower: 0
    property bool checkingPower: false
    property var reviewedPower: null
    property string powerFailure: ""
    readonly property bool inspectingPower: nativePower && powerConfirmation
    // Can* may still say inhibited on the daemon's last periodic snapshot.
    // Only a *new* verified read for that same live observation can lift it.
    // A startup hint alone, a revoked session or a newer block never qualifies.
    property var previewSnapshot: null
    readonly property bool powerPermission: !!reviewedPower && reviewedPower.allowed && !reviewedPower.blocked
        && !!previewSnapshot && previewSnapshot === sessionPowerOptions.snapshot
        && (sessionPowerOptions.actions.includes(confirmKind) || sessionPowerOptions.blocked.includes(confirmKind))
    readonly property bool mayRequestPower: inspectingPower && standaloneVisible && !checkingPower
        && !sessionRequest.running && sendingPower === 0 && powerFailure === "" && powerPermission
    readonly property string powerStatus: {
        if (!inspectingPower) return "";
        if (sendingPower) return qsTr("요청 중…");
        if (checkingPower) return qsTr("작업 중인 앱을 확인 중…");
        if (powerFailure) return powerFailure;
        if (!reviewedPower) return qsTr("앱 상태를 확인하지 못했습니다. 다시 확인하세요.");
        if (reviewedPower.blocked || (!powerPermission && sessionPowerOptions.blocked.includes(confirmKind)))
            return qsTr("작업 중인 앱이 막고 있습니다. 작업을 마친 뒤 다시 확인하세요.");
        if (!powerPermission)
            return qsTr("현재 세션에서 권한을 확인하지 못했습니다. 다시 확인하세요.");
        if (reviewedPower.delayed) return qsTr("앱이 작업을 마무리하는 동안 잠시 지연될 수 있습니다. 먼저 저장하세요.");
        return qsTr("저장하지 않은 작업을 먼저 저장하세요.");
    }
    readonly property string powerDetails: {
        if (!inspectingPower || !reviewedPower || sendingPower) return "";
        const lines = reviewedPower.rows.map(row => {
            const name = row.other ? qsTr("다른 사용자의 앱") : row.name || qsTr("앱");
            const mode = row.delayed ? qsTr("지연") : qsTr("차단");
            return mode + " · " + name + (row.reason ? " — " + row.reason : "");
        });
        if (reviewedPower.truncated) lines.push(qsTr("일부 앱만 표시됩니다."));
        return lines.join("\n");
    }
    function readPower() {
        if (!inspectingPower || !standaloneVisible || !checkingPower || powerPreview.running) return;
        readingPower = powerEpoch;
        previewSnapshot = sessionPowerOptions.snapshot || null;
        if (!powerPreview.start(["python3","-B",Quickshell.shellPath("bridge.py"),"session-inhibitors",confirmKind])) {
            readingPower = 0;
            checkingPower = false;
        }
    }
    function refreshPower() {
        if (!inspectingPower || !standaloneVisible || checkingPower || sendingPower || sessionRequest.running) return;
        powerEpoch++;
        reviewedPower = null;
        powerFailure = "";
        checkingPower = true;
        suspendDeadline.restart();
        if (typeof stateModel.refreshCapabilities === "function") stateModel.refreshCapabilities();
        readPower();
    }
    BridgeProcess {
        id: powerPreview
        objectName: "standalonePowerPreview"
        timeoutMs: 10000
        onFinished: result => {
            const ticket = controls.readingPower;
            controls.readingPower = 0;
            if (!ticket || !controls.inspectingPower || !controls.checkingPower || !controls.standaloneVisible) return;
            if (ticket !== controls.powerEpoch) {
                controls.readPower();
                return;
            }
            controls.reviewedPower = result.ok ? Standalone.powerReview(result.value, controls.confirmKind) : null;
            controls.checkingPower = false;
            suspendDeadline.restart();
        }
    }
    function finishPower(result) {
        const ticket = sendingPower;
        if (ticket !== powerEpoch || !inspectingPower || !standaloneVisible) {
            sendingPower = 0;
            return;
        }
        const review = Standalone.powerReview(result.value, confirmKind);
        if (result.ok && review?.allowed && !review.blocked) {
            if (idleInhibit) idleInhibit.revoke();
            closeSessionConfirmation(true);
        } else {
            reviewedPower = result.error === "power-inhibited" && review?.blocked ? review : null;
            if (!reviewedPower) {
                if (result.error === "power-unavailable")
                    powerFailure = qsTr("전원 제어 권한을 확인하지 못해 요청하지 않았습니다.");
                else if (result.error === "power-unchecked")
                    powerFailure = qsTr("앱 상태를 확인하지 못해 요청하지 않았습니다.");
                else if (result.error === "power-inhibited")
                    powerFailure = qsTr("작업 중인 앱이 막고 있습니다. 다시 확인하세요.");
                else powerFailure = qsTr("요청 결과를 확인하지 못했습니다. 다시 시도하기 전 상태를 확인하세요.");
            }
            suspendDeadline.restart();
        }
        sendingPower = 0;
    }
    BridgeProcess {
        id: sessionRequest
        objectName: "standaloneSessionRequest"
        onFinished: result => {
            if (controls.sendingPower) controls.finishPower(result);
            else if (!result.ok && controls.sessionRequestKind === "switch-user")
                controls.stateModel.actionMessage = SwitchUser.failureMessage(result);
            else if (!result.ok) controls.stateModel.actionMessage = result.message || qsTr("세션 작업에 실패했습니다.");
            // 사용자 전환 is not retried; only its offer is read again.
            if (controls.sessionRequestKind === "switch-user" && SwitchUser.refreshAfter(result)) {
                controls.switchUserOffer = null;
                controls.checkSwitchUser();
            }
            controls.sessionRequestKind = "";
        }
    }
    property string sessionRequestKind: ""
    // The last `session switch-user --check` reply, read on every opening.
    property var switchUserOffer: null
    property int switchUserTicket: 0
    function checkSwitchUser() {
        if (!standaloneVisible || !nativePower || switchUserCheck.running) return;
        const command = SwitchUser.checkCommand(sessionRequest.daemon);
        if (!command) return;
        switchUserCheck.ticket = ++switchUserTicket;
        switchUserCheck.start(command);
    }
    onStandaloneVisibleChanged: {
        // Never a stale offer: hide it until this opening's check answers.
        switchUserTicket++;
        switchUserOffer = null;
        if (standaloneVisible) checkSwitchUser();
    }
    BridgeProcess {
        id: switchUserCheck
        objectName: "standaloneSwitchUserCheck"
        timeoutMs: 10000
        property int ticket: 0
        onFinished: result => {
            if (!controls.standaloneVisible) return;
            // An answer from an earlier opening: ask once more for this one.
            if (ticket !== controls.switchUserTicket) controls.checkSwitchUser();
            else controls.switchUserOffer = result;
        }
    }
    // With the Marshmallow lock the shell locks itself first (as the sleep
    // guards do) and asks the daemon only once the compositor confirmed it.
    property var switchUserRouter: null
    property real switchUserLockStarted: 0
    readonly property bool switchUserLocking: switchUserRouter !== null
    Timer {
        id: switchUserLockWait
        objectName: "switchUserLockWait"
        interval: 100
        repeat: true
        onTriggered: controls.pollSwitchUserLock()
    }
    function pollSwitchUserLock() {
        const router = switchUserRouter;
        if (!router) { switchUserLockWait.stop(); return; }
        const state = router.lockState;
        const elapsed = Date.now() - switchUserLockStarted;
        if (state === "secure") {
            finishSwitchUserLock();
            const command = SwitchUser.command(sessionRequest.daemon, Quickshell.shellPath("shell.qml"), true);
            sessionRequestKind = "switch-user";
            if (!command || !sessionRequest.start(command)) {
                sessionRequestKind = "";
                stateModel.actionMessage = qsTr("사용자 전환을 시작하지 못했습니다. 화면은 잠긴 채로 남습니다.");
            }
        } else if (state !== "pending" || !(elapsed >= 0 && elapsed < 8000)) {
            // Never unlocked here: a lock that did take stays.
            finishSwitchUserLock();
            stateModel.actionMessage = SwitchUser.failureMessage({ok:false, error:"switch-user-lock-unconfirmed"});
        }
    }
    function finishSwitchUserLock() {
        switchUserLockWait.stop();
        switchUserRouter = null;
    }
    function runSession(kind) {
        if (!sessionActions.includes(kind) || sessionRequest.running || switchUserLocking) return;
        // These operations have only the checked confirmation path below.
        if (nativePower && ["reboot","poweroff"].includes(kind)) return;
        if (standaloneVisible && idleInhibit && ["lock","switch-user","suspend","logout","reboot","poweroff"].includes(kind))
            idleInhibit.revoke();
        // Lock first, confirm the lock, and only then ask the display manager
        // for its login screen (the daemon checks both again).
        if (kind === "switch-user") {
            const router = standaloneVisible ? stateModel.lockRouter : null;
            if (standaloneVisible && router && router.nativeEffective === true) {
                let state = "unavailable";
                try { state = router.lockForSleep(); } catch (_) { state = "unavailable"; }
                if (state !== "secure" && state !== "pending") {
                    stateModel.actionMessage = SwitchUser.failureMessage({ok:false, error:"switch-user-lock-unconfirmed"});
                    return;
                }
                switchUserRouter = router;
                switchUserLockStarted = Date.now();
                switchUserLockWait.start();
                pollSwitchUserLock();
                return;
            }
            const command = standaloneVisible ? SwitchUser.command(sessionRequest.daemon, "", false) : null;
            sessionRequestKind = "switch-user";
            if (!command || !sessionRequest.start(command)) {
                sessionRequestKind = "";
                stateModel.actionMessage = qsTr("사용자 전환을 시작하지 못했습니다.");
            }
            return;
        }
        // The Marshmallow lock (standalone/LockRouter.qml) when it is the
        // provider; swaylock keeps the direct bridge request below.
        const router = standaloneVisible ? stateModel.lockRouter : null;
        if (!standaloneVisible || kind === "logout" || (!!router && router.handles(kind))) {
            stateModel.runAction("session", kind);
            return;
        }
        const command = ["python3","-B",Quickshell.shellPath("bridge.py"),"session",kind];
        if (kind === "lock" || kind === "suspend") {
            for (const color of [theme.paper, theme.berry])
                command.push(Qt.rgba(color.r, color.g, color.b, 1).toString());
        }
        sessionRequest.start(command);
    }

    readonly property bool displayOpen: standaloneVisible && infoExpanded
    readonly property string displayNames: JSON.stringify(displayLayout.map(row => row.name))
    onDisplayNamesChanged: {
        displayPreviewEpoch++;
        if (displayRequest !== null && displayApply.running) answerDisplay(false);
        if (displayOpen) refreshDisplay();
    }
    // Every output of the last preview; one of them is edited at a time.
    property var displayOutputs: []
    property string selectedDisplayName: ""
    property var editableOutput: null
    property var draftDisplayScale: null
    property string draftDisplayRotation: ""
    property var draftDisplayMode: null
    // "left:eDP-1": the screen to edit goes on that side of eDP-1.
    property var draftDisplayPlace: null
    onEditableOutputChanged: resetDisplayDraft()
    readonly property var displayDraftChange: Standalone.displayChange(editableOutput,draftDisplayScale,draftDisplayRotation,draftDisplayMode,draftDisplayPlace,displayOutputs)
    readonly property bool displayDraftEditable: displayOpen && !!editableOutput && !!displayExpectedState
        && !displayPreview.running && !displayApply.running && displayRequest === null
    readonly property var displayModeChoices: Standalone.displayModeChoices(editableOutput)
    // Placement beside each other screen, for the draft size of this one.
    readonly property var displayArrangeChoices: editableOutput ? Standalone.displayArrangeChoices(displayOutputs,editableOutput.name,
        {scale: draftDisplayScale, rotation: draftDisplayRotation, mode: draftDisplayMode}) : []
    readonly property var displayRelation: editableOutput ? Standalone.displayRelation(displayOutputs,editableOutput.name) : null
    function displayPlaceSelected(place) {
        return draftDisplayPlace !== null ? draftDisplayPlace === place : !!displayRelation && displayRelation.place === place;
    }
    function displayPlaceText(place) {
        const parts = typeof place === "string" ? place.split(":") : [];
        const side = ({left: qsTr("왼쪽"), right: qsTr("오른쪽"), above: qsTr("위"), below: qsTr("아래")})[parts[0]];
        return side && parts[1] ? qsTr("%1의 %2").arg(displayIdentityName(parts[1])).arg(side) : "";
    }
    function resetDisplayDraft() {
        draftDisplayScale = editableOutput ? editableOutput.scale : null;
        draftDisplayRotation = editableOutput ? editableOutput.rotation : "";
        draftDisplayMode = editableOutput ? editableOutput.mode : null;
        draftDisplayPlace = null;
    }
    function selectDisplay(name) {
        if (!displayDraftEditable) return false;
        const row = displayOutputs.find(item => item.name === name);
        if (!row) return false;
        selectedDisplayName = name;
        if (editableOutput !== row) editableOutput = row;
        return true;
    }
    function displayModeLabel(mode) {
        const choice = displayModeChoices.find(item => item.mode === mode);
        return choice ? choice.label : "";
    }
    function stageDisplay(option,value) {
        if (!displayDraftEditable) return false;
        if (option === "--scale" && [1,1.25,1.5,1.75,2,2.5,3].includes(value))
            draftDisplayScale = value;
        else if (option === "--rotation" && ["normal","90","180","270"].includes(value))
            draftDisplayRotation = value;
        else if (option === "--mode" && displayModeChoices.some(item => item.mode === value))
            draftDisplayMode = value;
        else if (option === "--place" && displayArrangeChoices.some(group => group.choices.some(item => item.place === value && item.valid)))
            draftDisplayPlace = value;
        else return false;
        return true;
    }
    function applyDisplayDraft() {
        if (!displayDraftEditable || !displayDraftChange) return false;
        return startDisplayChange(draftDisplayScale,draftDisplayRotation,draftDisplayMode,draftDisplayPlace);
    }
    property string displayExpectedState: ""
    property int displayPreviewEpoch: 0
    property var displayRequest: null
    property bool displayDecisionSent: false
    property bool displayStale: false
    property string displayMessage: ""
    property int remainingSeconds: 0
    property double confirmationEnd: 0
    property bool displayReturnFocus: false
    // Keep focus on a reachable control while the confirmation is removed.
    // Only return to display settings if the user stays on that fallback.
    function dismissDisplayDecision() {
        if (displayOpen && (infoSection.page?.revertButton.activeFocus || infoSection.page?.keepButton.activeFocus)) {
            displayReturnFocus = true;
            infoToggle.forceActiveFocus(Qt.TabFocusReason);
        }
        remainingSeconds = 0;
    }
    function restoreDisplayFocus() {
        const restore = displayReturnFocus && displayOpen && infoToggle.activeFocus;
        displayReturnFocus = false;
        if (restore) Qt.callLater(() => {
            if (displayOpen && infoToggle.activeFocus)
                focusControl(displayDraftEditable ? "displayDraftScale" : "displayRefresh");
        });
    }
    readonly property var outputCommand: [Quickshell.env("MARSHMALLOW_DAEMON") || "marshmallow-daemon", "--outputctl"]
    function refreshDisplay() {
        editableOutput = null;
        displayOutputs = [];
        displayExpectedState = "";
        if (!displayOpen || displayRequest !== null || displayApply.running || displayPreview.running) return;
        displayPreview.epoch = displayPreviewEpoch;
        if (!displayPreview.start(outputCommand.concat(["--preview"])))
            displayMessage = qsTr("화면 설정을 확인하지 못했습니다. 다시 열어 주세요.");
    }
    onDisplayOpenChanged: {
        displayPreviewEpoch++;
        displayMessage = "";
        if (!displayOpen) {
            displayReturnFocus = false;
            stopDisplayIdentification();
            if (displayApply.running) answerDisplay(false);
        }
        refreshDisplay();
    }
    BridgeProcess {
        id: displayPreview
        objectName: "displayPreview"
        property int epoch: -1
        onFinished: result => {
            if (!controls.displayOpen) return;
            if (epoch !== controls.displayPreviewEpoch) {
                Qt.callLater(controls.refreshDisplay);
                return;
            }
            const value = result.ok && result.value;
            // The token covers every output: keep the user's choice of screen
            // across refreshes, else start from the screen this panel is on.
            const rows = Standalone.displayPreviewRows(value);
            const row = rows ? rows.find(item => item.name === controls.selectedDisplayName)
                || rows.find(item => item.name === controls.currentDisplay) || rows[0] : null;
            controls.displayOutputs = rows || [];
            if (row) controls.selectedDisplayName = row.name;
            controls.editableOutput = row;
            controls.displayExpectedState = row ? value.expectedState : "";
            if (!row) controls.displayMessage = (value && typeof value.reason === "string" && value.reason) || qsTr("화면 변경 기능을 확인할 수 없습니다.");
            controls.restoreDisplayFocus();
        }
    }
    // Keep the single-attribute entry point for existing callers/tests.
    function changeDisplay(option,value) {
        if (!displayDraftEditable) return false;
        if (option === "--rotation" && ["normal","90","180","270"].includes(value))
            return startDisplayChange(editableOutput.scale,value);
        if (option === "--scale" && [1,1.25,1.5,1.75,2,2.5,3].includes(value))
            return startDisplayChange(value,editableOutput.rotation);
        return false;
    }
    function startDisplayChange(scale,rotation,mode,place) {
        if (!displayDraftEditable) return false;
        const change=Standalone.displayChange(editableOutput,scale,rotation,mode,place,displayOutputs);
        if (!change) return false;
        stopDisplayIdentification();
        displayMessage = "";
        displayStale = false;
        displayDecisionSent = false;
        confirmationEnd = 0;
        remainingSeconds = 0;
        displayRequest = {output: editableOutput.name, scale: change.scale, rotation: change.rotation, mode: change.mode || null,
            place: change.place || null};
        displayApply.command = outputCommand.concat(["--expected-state",displayExpectedState,
            "--apply","--gui-confirm","--output",editableOutput.name],change.args);
        displayApply.running = true;
        displayLaunchCheck.restart();
        return true;
    }
    function answerDisplay(keep) {
        if (!displayApply.running || !displayRequest || displayDecisionSent
                || (keep && (!displayOpen || !remainingSeconds || Date.now() >= confirmationEnd))) return false;
        // Latch before writing: a late pending event cannot reopen confirmation
        // after the sheet closed or after the first decision was sent.
        displayDecisionSent = true;
        dismissDisplayDecision();
        try { displayApply.write(keep ? "KEEP\n" : "REVERT\n"); }
        catch (_) { displayMessage = qsTr("확인 요청을 전달하지 못했습니다. 자동 복구를 기다려 주세요."); }
        return true;
    }
    function finishDisplay(code, status) {
        displayLaunchCheck.stop();
        dismissDisplayDecision();
        displayRequest = null;
        displayDecisionSent = true;
        if (!displayStale && (code !== 0 || status !== 0))
            displayMessage = qsTr("화면 변경에 실패했습니다. 현재 설정을 확인하세요.");
        Qt.callLater(refreshDisplay);
    }
    Timer {
        id: displayLaunchCheck
        interval: 1000
        onTriggered: if (controls.displayRequest !== null && !displayApply.running) controls.finishDisplay(-1, 0)
    }
    Process {
        id: displayApply
        objectName: "displayApply"
        stdinEnabled: true
        stdout: SplitParser {
            onRead: line => {
                let event;
                try { event = JSON.parse(line); } catch (_) { return; }
                if (!event || !controls.displayRequest) return;
                if (event.event === "pending") {
                    if (controls.displayDecisionSent || controls.confirmationEnd !== 0) return;
                    const request = controls.displayRequest;
                    if (!controls.displayOpen || event.seconds !== 15 || event.output !== request.output
                            || event.transform !== request.rotation || event.scale !== request.scale
                            || (request.mode ? event.mode !== request.mode : event.mode !== undefined)
                            || (request.place ? event.place !== request.place : event.place !== undefined)) {
                        controls.answerDisplay(false);
                        return;
                    }
                    controls.confirmationEnd = Date.now() + event.seconds * 1000;
                    controls.remainingSeconds = event.seconds;
                    Qt.callLater(() => {
                        if (controls.displayOpen && controls.displayRequest === request
                                && controls.remainingSeconds > 0 && !controls.displayDecisionSent) {
                            if (infoSection.page) controls.revealItem(infoSection.page.decision);
                            controls.focusControl("displayRevert");
                        }
                    });
                } else if (event.event === "stale") {
                    controls.displayStale = true;
                    controls.dismissDisplayDecision();
                    controls.displayDecisionSent = true;
                    controls.displayMessage = qsTr("화면 설정이 바뀌었습니다. 갱신된 값에서 다시 선택하세요.");
                } else if (event.event === "kept" || event.event === "reverted") {
                    controls.dismissDisplayDecision();
                    controls.displayDecisionSent = true;
                    controls.displayMessage = event.event === "kept" ? qsTr("변경을 유지했습니다.") : qsTr("이전 설정으로 되돌렸습니다.");
                }
            }
        }
        onExited: (code, status) => controls.finishDisplay(code, status)
    }
    Timer {
        interval: 200
        repeat: true
        running: controls.remainingSeconds > 0
        onTriggered: {
            const left = Math.max(0, Math.ceil((controls.confirmationEnd - Date.now()) / 1000));
            if (left === 0) controls.dismissDisplayDecision();
            else controls.remainingSeconds = left;
        }
    }
    readonly property var idleInhibit: stateModel.standaloneMode === true ? (stateModel.idleInhibit || null) : null
    readonly property var autoLock: stateModel.standaloneMode === true ? (stateModel.autoLockState || null) : null
    // Standalone night light; hidden under Plasma and KWin, which have their own.
    readonly property var nightLight: stateModel.standaloneMode === true && stateModel.nightLight
        && stateModel.nightLight.hidden !== true ? stateModel.nightLight : null
    readonly property var autoRotate: stateModel.standaloneMode === true && stateModel.autoRotate
        && stateModel.autoRotate.hidden !== true ? stateModel.autoRotate : null
    function toggleNightLight() {
        if (!nightLight) return;
        if (nightLight.toggle() === "settings") stateModel.openPage("nightlight");
    }
    readonly property var extras: stateModel.sessionExtras || null

    // ONE power mode control. The bridge's status is preferred; the session
    // helper (SessionExtras) answers where the bridge does not report profiles.
    readonly property bool devicePower: !!device && Array.isArray(device.powerProfiles) && device.powerProfiles.length > 0
    readonly property var powerState: devicePower ? {profiles: device.powerProfiles, active: device.powerProfile || ""}
        : !!extras && !!extras.power && Array.isArray(extras.power.profiles) && extras.power.profiles.length > 0
        ? {profiles: extras.power.profiles, active: extras.power.active || ""} : null
    readonly property var powerOptions: powerState
        ? [["power-saver", "절전"], ["balanced", "균형"], ["performance", "성능"]].filter(option => powerState.profiles.includes(option[0]))
        : []
    readonly property var powerPolicy: stateModel.standaloneMode === true ? stateModel.powerPolicy || null : null
    readonly property bool powerBusy: stateModel.powerProfileBusy === true || (!!powerPolicy && powerPolicy.busy) || (!!extras && extras.powerBusy === true)
    readonly property string powerMessage: devicePower
        ? String(stateModel.deviceState && stateModel.deviceState.powerProfileMessage || "")
        : String(extras && extras.powerMessage || stateModel.deviceState && stateModel.deviceState.powerProfileMessage || "")
    function choosePower(name) {
        if (powerBusy || !powerState || !powerState.profiles.includes(name) || powerState.active === name) return false;
        if (devicePower) return stateModel.runAction("power-profile", name);
        if (extras) return extras.choosePower(name);
        return false;
    }
    // The helper reads profiles only while someone is looking at them.
    property var watchedExtras: null
    readonly property bool wantsExtrasPower: visible && !compact && hardware && !!extras && !devicePower
    onWantsExtrasPowerChanged: syncPowerWatch()
    onExtrasChanged: syncPowerWatch()
    function syncPowerWatch() {
        const next = wantsExtrasPower ? extras : null;
        if (watchedExtras && watchedExtras !== next) watchedExtras.watchPower(controls, false);
        if (next) next.watchPower(controls, true);
        watchedExtras = next;
    }
    Component.onCompleted: syncPowerWatch()
    Component.onDestruction: {
        releaseBtList();
        if (watchedExtras) watchedExtras.watchPower(controls, false);
    }

    // ONE "화면 켜 두기" row: the standalone session's idle inhibitor (screen
    // first, system idle as the fallback) or the Plasma keep-awake helper.
    readonly property bool keepAwakeAvailable: idleInhibit !== null || !!extras
    readonly property bool keepAwakeAllowed: !idleInhibit || idleInhibit.sessionAllowed !== false
    readonly property bool keepAwakeActive: idleInhibit ? idleInhibit.busy === true
        : !!extras && extras.awakeRequested === true
    readonly property int keepAwakeMinutes: idleInhibit ? (idleInhibit.busy ? idleInhibit.minutes : 0)
        : !!extras && extras.awakeRequested ? extras.awakeMinutes : 0
    readonly property bool keepAwakeStoppable: idleInhibit ? idleInhibit.busy && idleInhibit.phase !== "stopping" : keepAwakeActive
    readonly property string keepAwakeStatus: {
        if (idleInhibit) {
            if (idleInhibit.phase === "starting") return "준비 중…";
            if (idleInhibit.phase === "stopping") return "끄는 중…";
            if (idleInhibit.phase === "active") {
                const remaining = idleInhibit.remainingMinutes;
                if (idleInhibit.mode === "screen")
                    return "화면 유휴 억제 · 약 " + remaining + "분 남음";
                return remaining > 0 ? "시스템 유휴 억제 · 약 " + remaining + "분 남음"
                    : "시스템 유휴 억제 · 해제 확인 중";
            }
            if (!keepAwakeAllowed) return "활성 상태의 잠금 해제된 세션에서만 사용할 수 있습니다";
            return String(idleInhibit.message || "").includes("사용할 수 없") ? "이 기기에서는 사용할 수 없습니다"
                : "화면이 저절로 꺼지지 않게 합니다";
        }
        if (extras) {
            if (extras.awake) return extras.awakeDeadline > 0 ? "약 " + extras.awakeRemaining + "분 뒤 꺼집니다" : "켜 둠";
            if (extras.awakeRequested) return "준비 중…";
            return extras.awakeMessage || "화면이 저절로 꺼지지 않게 합니다";
        }
        return "";
    }
    function startKeepAwake(minutes) {
        if (keepAwakeActive || !keepAwakeAllowed) return false;
        if (idleInhibit) {
            if (stateModel.screenIdleReady === true && idleInhibit.startScreen(minutes)) return true;
            return idleInhibit.start(minutes);
        }
        if (!extras) return false;
        extras.awakeMinutes = minutes;
        extras.setAwake(true);
        return true;
    }
    function stopKeepAwake() {
        if (idleInhibit) return idleInhibit.stop();
        if (extras && extras.awakeRequested) extras.setAwake(false);
        return true;
    }

    // Disclosures. "더 보기" keeps its state while the shell runs; device
    // information always opens closed.
    property bool moreExpanded: false
    property bool accessibilityExpanded: false
    readonly property var accessibilityOptions: theme.editingOptions || ({})
    readonly property bool accessibilityAvailable: typeof theme.setOption === "function"
        && typeof accessibilityOptions.textScale === "number"
        && typeof accessibilityOptions.highContrast === "boolean"
        && typeof accessibilityOptions.reduceTransparency === "boolean"
        && typeof accessibilityOptions.reducedMotion === "boolean"
        && typeof accessibilityOptions.animationsEnabled === "boolean"
    readonly property bool accessibilityWritable: accessibilityAvailable && theme.settingsWritable !== false
    function setAccessibilityOption(key,value) {
        if (!accessibilityExpanded || !visible || !accessibilityWritable) return false;
        if (key === "textScale") {
            if (![0.9,1,1.15,1.3].includes(value)) return false;
        } else if (!["highContrast","reduceTransparency","reducedMotion"].includes(key)
                || typeof value !== "boolean"
                || (key === "reducedMotion" && !accessibilityOptions.animationsEnabled)) return false;
        return theme.setOption(key,value);
    }
    property bool infoExpanded: false
    property bool inputCheckExpanded: false
    property bool pointerSettingsExpanded: false
    // The compositor's own file holds these, so only its session edits them.
    property string pointerBackend: Quickshell.env("MARSHMALLOW_COMPOSITOR") || ""
    readonly property bool pointerSettingsAvailable: stateModel.standaloneMode === true && pointerBackend === "marshmallow"
    property bool startupAppsExpanded: false
    property bool recentFilesExpanded: false
    property bool autoLockExpanded: false
    property bool systemTimeExpanded: false
    property bool systemUpdatesExpanded: false
    property bool fileBackupExpanded: false
    property bool diskSpaceExpanded: false
    property bool diskHealthExpanded: false
    property bool favoriteFoldersExpanded: false
    property bool audioDevicesExpanded: false
    property bool defaultAppsExpanded: false
    property bool magnifierExpanded: false
    property var storageSpace: null
    readonly property var storageOverview: Format.storageOverview(storageSpace)
    property string storageMessage: ""
    property bool storageAccept: false
    property var storageBreakdown: null
    property bool breakdownAccept: false
    property string breakdownMessage: ""
    property bool storageGroupAccept: false
    function openStorageGroup(candidate) {
        if (!infoExpanded || !visible || breakdownRequest.running || storageGroupRequest.running) return false;
        const row = Format.storageOpenTarget(storageBreakdown, candidate);
        if (!row) return false;
        storageGroupAccept = true;
        breakdownMessage = qsTr("폴더 열기 요청 중…");
        if (storageGroupRequest.start(["python3","-B",Quickshell.shellPath("bridge.py"),
                "open-storage-group",row.kind,row.name,row.openToken])) return true;
        storageGroupAccept = false;
        breakdownMessage = qsTr("폴더를 열지 못했습니다. 다시 확인하세요.");
        return false;
    }
    BridgeProcess {
        id: storageGroupRequest
        objectName: "storageGroupRequest"
        timeoutMs: 8000
        onFinished: result => {
            if (!controls.visible || !controls.infoExpanded || !controls.storageGroupAccept) return;
            controls.storageGroupAccept = false;
            if (result.ok && result.value && result.value.requested === true)
                controls.breakdownMessage = qsTr("폴더 열기 요청을 전달했습니다.");
            else {
                if (result.error === "storage-changed") controls.storageBreakdown = null;
                controls.breakdownMessage = result.message || qsTr("폴더를 열지 못했습니다. 다시 확인하세요.");
            }
        }
    }
    function refreshStorageBreakdown() {
        if (!infoExpanded || !visible || breakdownRequest.running || storageGroupRequest.running) return false;
        storageBreakdown = null;
        breakdownMessage = qsTr("폴더별 용량을 확인하는 중입니다.");
        breakdownAccept = true;
        if (breakdownRequest.start(["python3","-B",Quickshell.shellPath("bridge.py"),"storage-breakdown"])) return true;
        breakdownAccept = false;
        breakdownMessage = qsTr("폴더별 용량을 확인하지 못했습니다. 다시 시도하세요.");
        return false;
    }
    BridgeProcess {
        id: breakdownRequest
        objectName: "storageBreakdownRequest"
        timeoutMs: 8000
        onFinished: result => {
            if (!controls.visible || !controls.infoExpanded || !controls.breakdownAccept) return;
            controls.breakdownAccept = false;
            controls.storageBreakdown = result.ok ? Format.storageBreakdown(result.value) : null;
            const data = controls.storageBreakdown;
            controls.breakdownMessage = !data ? qsTr("폴더별 용량을 확인하지 못했습니다. 다시 시도하세요.")
                : data.partial ? qsTr("일부 항목만 확인했습니다. 아래 순서는 확인된 용량 기준입니다.")
                : data.rows.length === 0 ? qsTr("표시할 할당 용량이 없습니다.") : "";
        }
    }
    onInfoExpandedChanged: if (!infoExpanded) {
        inputCheckExpanded = false;
        pointerSettingsExpanded = false;
        breakdownAccept = false;
        storageGroupAccept = false;
        storageBreakdown = null;
        breakdownMessage = "";
        storageAccept = false;
        storageSpace = null;
        storageMessage = "";
        diagnosticsExpanded = false;
    }
    function refreshStorage() {
        if (!infoExpanded || storageRequest.running) return;
        storageSpace = null;
        storageMessage = qsTr("확인하는 중입니다.");
        storageAccept = true;
        if (!storageRequest.start(["python3", "-B", Quickshell.shellPath("bridge.py"), "storage"])) {
            storageAccept = false;
            storageMessage = qsTr("저장 공간을 확인하지 못했습니다. 다시 확인하세요.");
        }
    }
    BridgeProcess {
        id: storageRequest
        objectName: "storageRequest"
        timeoutMs: 5000
        onFinished: result => {
            if (!controls.infoExpanded || !controls.storageAccept) return;
            controls.storageAccept = false;
            controls.storageSpace = result.ok ? Format.storageSpace(result.value) : null;
            controls.storageMessage = !controls.storageSpace
                ? qsTr("저장 공간을 확인하지 못했습니다. 다시 확인하세요.")
                : controls.storageOverview.warning === "absolute"
                    ? qsTr("사용 가능한 공간이 1 GB 미만입니다. 파일을 옮기거나 정리해 주세요.")
                    : controls.storageOverview.warning === "relative"
                        ? qsTr("사용 가능한 공간이 전체의 5% 이하입니다. 파일을 옮기거나 정리해 주세요.") : "";
        }
    }

    property bool logoutConfirmation: false
    readonly property string logoutFocus: confirmActions.item?.logoutFocus ?? "open"
    property bool suspendConfirmation: false
    property bool switchUserConfirmation: false
    property bool powerConfirmation: false
    readonly property bool confirming: logoutConfirmation || suspendConfirmation || switchUserConfirmation || powerConfirmation
    readonly property string confirmLabel: ({logout:"로그아웃", suspend:"절전", "switch-user":"사용자 전환", reboot:"다시 시작", poweroff:"종료"})[confirmKind] || ""
    readonly property string confirmSuffix: confirmKind.split("-").map(part => part[0].toUpperCase() + part.slice(1)).join("")
    // The last confirmation kind, kept while the bar slides away.
    property string confirmKind: "logout"
    property var sessionOpener: null
    property var externalStorage: null
    property string externalStorageMessage: ""
    property bool externalStorageAccept: false
    // The confirmation is a panel-local selection, never a queued command.
    property string externalUnmountToken: ""
    // The row an unmount, lock or power-off request was made for.
    property var externalStorageTarget: null
    property string externalMountDevice: ""
    // The passphrase form runs its own helper; the panel waits for either.
    property bool externalUnlockRunning: false
    readonly property bool externalStorageBusy: externalStorageRequest.running || externalUnlockRunning
    // "list", "open", "mount", "unmount", "lock", "poweroff" or "manager".
    property string externalStorageMode: "list"
    // The printer card reads CUPS only while this and the info section are open.
    property bool printersExpanded: false
    Connections {
        target: controls
        function onInfoExpandedChanged() {
            if (controls.infoExpanded) return;
            controls.printersExpanded = false;
            controls.externalStorageAccept = false;
            controls.externalUnmountToken = "";
            controls.externalStorageTarget = null;
            controls.externalMountDevice = "";
            if (infoSection.page) infoSection.page.storageUnlock.close();
            controls.externalStorage = null;
            controls.externalStorageMessage = "";
        }
    }
    function startExternalStorage(mode, args, pending) {
        if (!infoExpanded || externalStorageBusy) return;
        externalStorageMode = mode;
        externalUnmountToken = "";
        externalStorageAccept = true;
        externalStorageMessage = pending;
        if (!externalStorageRequest.start(["python3","-B",Quickshell.shellPath("bridge.py")].concat(args))) {
            externalStorageAccept = false;
            externalStorageTarget = null;
            if (["list", "unmount", "mount", "lock", "poweroff"].includes(mode)) externalStorage = null;
            externalStorageMessage = mode === "list" ? qsTr("외부 저장 장치를 확인하지 못했습니다. 다시 확인하세요.")
                : mode === "mount" ? qsTr("장치 연결을 시작하지 못했습니다. 다시 확인하세요.")
                : mode === "unmount" ? qsTr("마운트 해제를 시작하지 못했습니다. 다시 확인하세요.")
                : mode === "lock" ? qsTr("다시 잠그기를 시작하지 못했습니다. 장치를 빼지 말고 다시 확인하세요.")
                : mode === "poweroff" ? qsTr("전원 끄기를 시작하지 못했습니다. 장치를 빼지 말고 다시 확인하세요.")
                : qsTr("파일 관리자를 열지 못했습니다. 기본 파일 관리자를 확인하세요.");
        }
    }
    function refreshExternalStorage() {
        startExternalStorage("list", ["external-storage"], qsTr("확인하는 중입니다."));
    }
    // The bridge re-reads UDisks and only opens a folder that is still this
    // device's automount; the shell never opens or runs the path itself.
    function openExternalStorage(row) {
        if (!infoExpanded || externalStorageBusy || externalUnmountToken || !externalStorage
                || !row || !row.openToken) return;
        const current = externalStorage.rows.find(item => item.device === row.device
            && item.openToken === row.openToken && item.url === row.url && item.mounted);
        if (!current) return;
        startExternalStorage("open", ["open-external-storage", current.device, current.openToken], qsTr("폴더를 여는 중입니다."));
    }
    function mountExternalStorage(row) {
        if (!infoExpanded || stateModel.standaloneMode !== true || externalStorageBusy
                || externalUnmountToken || !externalStorage || !row || !row.mountToken) return;
        const current = externalStorage.rows.find(item=>item.device === row.device && item.mountToken === row.mountToken);
        if (!current || current.mounted) return;
        externalMountDevice = current.device;
        startExternalStorage("mount", ["mount-external-storage", current.device, current.mountToken],
            qsTr("장치를 연결하는 중입니다."));
        Qt.callLater(() => { if (infoExpanded && infoSection.page) infoSection.page.storageRefreshButton.forceActiveFocus(Qt.OtherFocusReason); });
    }
    function chooseExternalUnmount(row) {
        if (!infoExpanded || stateModel.standaloneMode !== true || externalStorageBusy
                || !row || !row.unmountToken) return;
        if (infoSection.page) infoSection.page.storageUnlock.close();
        externalUnmountToken = row.unmountToken;
    }
    function confirmExternalUnmount() {
        if (!infoExpanded || stateModel.standaloneMode !== true || externalStorageBusy
                || !externalStorage || !externalUnmountToken) return;
        const row = externalStorage.rows.find(item => item.unmountToken === externalUnmountToken);
        if (!row) { externalUnmountToken = ""; return; }
        externalStorageTarget = row;
        startExternalStorage("unmount", ["unmount-external-storage", row.device, row.unmountToken], qsTr("마운트를 해제하는 중입니다."));
        focusStorageRefresh();
    }
    function currentExternalRow(row, key) {
        if (!externalStorage || !row || !row[key]) return null;
        return externalStorage.rows.find(item => item.device === row.device && item[key] === row[key]) || null;
    }
    // The passphrase never passes through this panel: the form hands it to
    // the daemon helper's stdin and reports only the outcome.
    function openExternalUnlock(row) {
        if (!infoExpanded || stateModel.standaloneMode !== true || externalStorageBusy
                || externalUnmountToken || !infoSection.page) return;
        const current = currentExternalRow(row, "unlockToken");
        if (!current || !current.locked) return;
        externalStorageMessage = "";
        infoSection.page.storageUnlock.open(current);
    }
    function lockExternalStorage(row) {
        if (!infoExpanded || stateModel.standaloneMode !== true || externalStorageBusy || externalUnmountToken) return;
        const current = currentExternalRow(row, "lockToken");
        if (!current || !current.lockDevice) return;
        externalStorageTarget = current;
        // The token belongs to the container, which may be another row's device.
        startExternalStorage("lock", ["lock-external-storage", current.lockDevice, current.lockToken], qsTr("다시 잠그는 중입니다."));
        focusStorageRefresh();
    }
    // "이제 뽑아도 됩니다" is shown only after UDisks reports the drive off.
    function powerOffExternalStorage(row) {
        if (!infoExpanded || stateModel.standaloneMode !== true || externalStorageBusy || externalUnmountToken) return;
        const current = currentExternalRow(row, "powerOffToken");
        if (!current || current.mounted) return;
        externalStorageTarget = current;
        startExternalStorage("poweroff", ["power-off-external-storage", current.device, current.powerOffToken],
            qsTr("전원을 끄는 중입니다. 아직 빼지 마세요."));
        focusStorageRefresh();
    }
    function applyExternalStorageOutcome(outcome) {
        if (outcome.storage !== undefined) externalStorage = outcome.storage;
        externalStorageMessage = outcome.message;
    }
    function finishExternalUnlock(outcome) {
        if (!infoExpanded) return;
        applyExternalStorageOutcome(outcome);
        focusStorageRefresh();
    }
    function focusStorageRefresh() {
        Qt.callLater(() => { if (infoExpanded && infoSection.page) infoSection.page.storageRefreshButton.forceActiveFocus(Qt.OtherFocusReason); });
    }
    function openStorageManager() {
        startExternalStorage("manager", ["open-file-manager"], qsTr("파일 관리자를 여는 중입니다."));
    }
    BridgeProcess {
        id: externalStorageRequest
        objectName: "externalStorageRequest"
        // Unmount, lock and power off may wait for an authentication prompt.
        timeoutMs: controls.externalStorageMode === "mount" ? 32000
            : ["unmount","lock","poweroff"].includes(controls.externalStorageMode) ? 120000 : 8000
        onFinished: result => {
            if (!controls.infoExpanded || !controls.externalStorageAccept) return;
            controls.externalStorageAccept = false;
            if (controls.externalStorageMode === "mount") {
                const checked = result.ok ? Standalone.externalStorageRows(result.value) : null;
                const confirmed = checked && checked.rows.some(row=>row.device === controls.externalMountDevice
                    && row.mounted && row.url && row.unmountToken);
                controls.externalMountDevice = "";
                controls.externalStorage = confirmed ? checked : null;
                controls.externalStorageMessage = confirmed ? qsTr("장치 연결을 확인했습니다.")
                    : result.error === "storage-changed" ? qsTr("장치 상태가 바뀌었습니다. 다시 확인하세요.")
                    : result.error === "storage-mount-failed" ? qsTr("장치를 연결하지 못했습니다. 파일 관리자에서 확인하세요.")
                    : qsTr("장치 연결 상태를 확인하지 못했습니다. 다시 확인하세요.");
                return;
            }
            if (["unmount","lock","poweroff"].includes(controls.externalStorageMode)) {
                const outcome = Standalone.externalStorageOutcome(controls.externalStorageMode, result, controls.externalStorageTarget);
                controls.externalStorageTarget = null;
                controls.applyExternalStorageOutcome(outcome);
                return;
            }
            if (controls.externalStorageMode !== "list") {
                if (result.ok) {
                    controls.externalStorageMessage = "";
                } else if (result.error === "storage-changed") {
                    controls.externalStorage = null;
                    controls.externalStorageMessage = qsTr("장치 상태가 바뀌었습니다. 다시 확인하세요.");
                } else {
                    controls.externalStorageMessage = controls.externalStorageMode === "open"
                        ? qsTr("폴더를 열지 못했습니다. 파일 관리자에서 확인하세요.")
                        : qsTr("파일 관리자를 열지 못했습니다. 기본 파일 관리자를 확인하세요.");
                }
                return;
            }
            const checked = result.ok ? Standalone.externalStorageRows(result.value) : null;
            controls.externalStorage = checked;
            controls.externalStorageMessage = !checked
                ? qsTr("외부 저장 장치를 확인하지 못했습니다. 다시 확인하세요.")
                : checked.rows.length === 0 ? qsTr("표시할 이동식 파일시스템이 없습니다.")
                : checked.truncated ? qsTr("처음 32개만 표시합니다.") : "";
        }
    }
    property bool diagnosticsExpanded: false
    property var diagnosticRows: []
    property string diagnosticMessage: ""
    property string diagnosticReport: ""
    property bool diagnosticAccept: false
    readonly property bool diagnosticCopyReady: visible && infoExpanded && diagnosticsExpanded
        && stateModel.standaloneMode === true && !diagnosticsRequest.running && diagnosticReport !== ""
    onDiagnosticsExpandedChanged: if (!diagnosticsExpanded) {
        diagnosticAccept = false;
        diagnosticRows = [];
        diagnosticReport = "";
        diagnosticMessage = "";
    }
    function refreshDiagnostics() {
        if (stateModel.standaloneMode !== true || !diagnosticsExpanded || !infoExpanded) return;
        diagnosticRows=[];
        diagnosticReport="";
        if (diagnosticsRequest.running) {
            diagnosticMessage=qsTr("이전 점검이 끝나면 다시 확인하세요.");
            return;
        }
        diagnosticMessage=qsTr("확인하는 중입니다.");
        diagnosticAccept=true;
        if (!diagnosticsRequest.start(["python3","-B",Quickshell.shellPath("standalone/session_diagnostics.py"),"--bridge"])) {
            diagnosticAccept=false;
            diagnosticMessage=qsTr("점검을 시작하지 못했습니다.");
        }
    }
    function copyDiagnostics() {
        if (!diagnosticCopyReady) return false;
        Quickshell.clipboardText = diagnosticReport;
        diagnosticMessage=qsTr("개인 정보가 제외된 점검 결과를 복사했습니다.");
        return true;
    }
    BridgeProcess {
        id: diagnosticsRequest
        objectName: "standaloneDiagnosticRequest"
        onFinished: result => {
            if (!controls.diagnosticAccept || !controls.diagnosticsExpanded || !controls.infoExpanded
                    || controls.stateModel.standaloneMode !== true) return;
            controls.diagnosticAccept=false;
            const rows=result.ok ? Standalone.diagnosticRows(result.value) : null;
            const owners = result.ok && result.value && result.value.ownership;
            controls.diagnosticRows=rows ? rows.concat(owners ? Standalone.diagnosticOwnershipRows(owners) : [],
                SwitchUser.diagnosticRow(controls.switchUserOffer, controls.switchUserShellLock)) : [];
            controls.diagnosticReport=rows ? Standalone.diagnosticReport(result.value) : "";
            controls.diagnosticMessage=rows ? qsTr("지금 관측된 상태입니다. 실제 동작까지 보장하지는 않습니다.")
                : qsTr("점검에 실패했습니다. 다시 확인하세요.");
        }
    }
    Timer { id: logoutDeadline; objectName: "logoutDeadline"; interval: 15000; onTriggered: controls.closeSessionConfirmation(false) }
    Timer { id: suspendDeadline; interval: 15000; onTriggered: controls.closeSessionConfirmation(false) }
    onSessionMenuChanged: {
        if (confirming && !sessionMenu.includes(confirmKind) && !sendingPower) closeSessionConfirmation(false);
    }
    onNativePowerChanged: if (powerConfirmation) closeSessionConfirmation(false)
    // System Settings modules offered by name, when installed.
    readonly property var systemPages: [["kcm_kscreen", "화면", "display"], ["kcm_networkmanagement", "인터넷", "wifi"],
                                        ["kcm_pulseaudio", "소리", "audio-volume-high"], ["kcm_bluetooth", "블루투스", "bluetooth"],
                                        ["kcm_keys", "시스템 단축키", "input-keyboard"], ["kcm_keyboard", "키보드", "input-keyboard"],
                                        ["kcm_mouse", "마우스", "configure"], ["kcm_touchpad", "터치패드", "configure"]]
    readonly property bool hasSystemPages: systemPages.some(page => modules.includes(page[0]))
    implicitHeight: contents.implicitHeight + (sessionFooter.visible ? sessionFooter.height + 8 : 0)
        + (categories.visible ? categories.height + 8 : 0)
    // Cards follow the roundness setting like every Group on this sheet.
    readonly property real cardRadius: Catalog.roleRadius(theme, "panel", theme.surfaceRoundness ?? theme.radius)
    // Compact split tiles have a fixed outer contour unless the role is customized.
    readonly property real splitTileRadius: Catalog.roleRadius(theme, "control", Design.spacing[2])
    readonly property real tileRadius: Catalog.controlRadius(theme)

    onVisibleChanged: if (!visible) closeSections()
    onSettingsCategoryChanged: {
        // Leave forms exactly as when closing the sheet: cancel pending
        // confirmations, release devices and retire requests for private data.
        closeSections();
        audioDevicesExpanded = false;
        moreExpanded = false;
        scroller.cancelFlick();
        scroller.contentY = scroller.originY;
    }
    function closeSections() {
        networkInfoExpanded = false;
        radioDrawer.expanded = false;
        closeSessionConfirmation(false);
        diagnosticsExpanded = false;
        diagnosticRows = [];
        diagnosticMessage = "";
        infoExpanded = false;
        startupAppsExpanded = false;
        recentFilesExpanded = false;
        autoLockExpanded = false;
        systemTimeExpanded = false;
        systemUpdatesExpanded = false;
        fileBackupExpanded = false;
        diskSpaceExpanded = false;
        diskHealthExpanded = false;
        accessibilityExpanded = false;
        favoriteFoldersExpanded = false;
        defaultAppsExpanded = false;
        magnifierExpanded = false;
        editingShortcuts = false;
        timerCard.optionsOpen = false;
    }
    onWifiChanged: if (!wifi && radioDrawer.isWifi) radioDrawer.expanded = false
    onBluetoothChanged: if (!bluetooth && !radioDrawer.isWifi) radioDrawer.expanded = false

    // The same "04:57" / "1:02:03" the island and the desktop timer show.
    function clock(seconds) { return Format.countdown(seconds); }

    function openModule(module) {
        if (!modules.includes(module) || !systemPages.some(page => page[0] === module)) return;
        if (typeof stateModel.openModule === "function") {
            stateModel.openModule(module);
        } else {
            Quickshell.execDetached(["systemsettings", module]);
            stateModel.page = "";
        }
    }

    function toggleRadioDrawer(action) {
        const wifiDrawer = action === "wifi";
        if (radioDrawer.expanded && radioDrawer.isWifi === wifiDrawer) {
            radioDrawer.expanded = false;
            return;
        }
        radioDrawer.isWifi = wifiDrawer;
        radioDrawer.expanded = true;
        stateModel.runAction(wifiDrawer ? "wifi-list" : "bt-list", "");
    }
    // A Wi-Fi radio that is on but not joined: the tile shows the networks
    // instead of switching the radio off, the action people usually want.
    function openWifiNetworks() {
        if (radioDrawer.expanded && radioDrawer.isWifi) stateModel.runAction("wifi-list", "");
        else toggleRadioDrawer("wifi");
    }

    // 절전 always asks first; 로그아웃 asks in the managed session (Plasma shows
    // its own dialog). The confirmation replaces the session row in place and
    // keyboard users land on "취소", so Space/Enter backs out at once.
    // 사용자 전환 asks first too: it locks this screen before the login screen.
    function needsSessionConfirmation(kind) {
        return kind === "suspend" || (["logout","switch-user","reboot","poweroff"].includes(kind) && stateModel.standaloneMode === true);
    }
    function openSessionConfirmation(kind, fromKeyboard, opener) {
        if (!sessionMenu.includes(kind) || sessionRequest.running || sendingPower || switchUserLocking) return;
        if (confirming) closeSessionConfirmation(false);
        confirmKind = kind;
        sessionOpener = opener || null;
        powerConfirmation = ["reboot","poweroff"].includes(kind);
        logoutConfirmation = kind === "logout";
        suspendConfirmation = kind === "suspend";
        switchUserConfirmation = kind === "switch-user";
        if (logoutConfirmation) { suspendDeadline.stop(); logoutDeadline.restart(); }
        else { logoutDeadline.stop(); suspendDeadline.restart(); }
        if (inspectingPower) refreshPower();
        const cancel = confirmActions.item?.cancelButton;
        if (cancel?.visible) cancel.forceActiveFocus(fromKeyboard ? Qt.TabFocusReason : Qt.OtherFocusReason);
    }
    // Closing returns keyboard focus to the session button that asked.
    function closeSessionConfirmation(restoreFocus) {
        const hadFocus = confirmActions.activeFocus;
        powerEpoch++;
        checkingPower = false;
        previewSnapshot = null;
        reviewedPower = null;
        powerFailure = "";
        powerConfirmation = false;
        logoutConfirmation = false;
        suspendConfirmation = false;
        switchUserConfirmation = false;
        logoutDeadline.stop();
        suspendDeadline.stop();
        const opener = sessionOpener;
        sessionOpener = null;
        if ((restoreFocus || hadFocus) && opener && opener.visible) opener.forceActiveFocus(Qt.TabFocusReason);
    }
    function confirmSessionAction() {
        const kind = confirmKind;
        if (!confirming) return;
        if (inspectingPower) {
            if (!mayRequestPower) return;
            sendingPower = powerEpoch;
            suspendDeadline.stop();
            confirmActions.item?.cancelButton.forceActiveFocus(Qt.TabFocusReason);
            if (!sessionRequest.start(["python3","-B",Quickshell.shellPath("bridge.py"),"session",kind,"--check"])) {
                finishPower({ok:false,error:"power-unchecked"});
            }
            return;
        }
        if (!sessionActions.includes(kind)) return;
        closeSessionConfirmation(true);
        runSession(kind);
    }

    // Use painted geometry and the same ownership rules as FocusScrollView.
    // A narrower reach-mode viewport must never jump beneath a held control.
    function revealItem(item) {
        if (!visible || !Geometry.focusPath(item, scroller.contentItem).length) return;
        scroller.followFocus = true;
        if (scroller.interactionLocks > 0) {
            scroller.pendingReveal = item;
            return;
        }
        scroller.revealPainted(item, true);
    }
    function findControl(item, name) {
        if (!item) return null;
        if (item.objectName === name) return item;
        for (const child of item.children) {
            const match = findControl(child, name);
            if (match) return match;
        }
        return null;
    }
    // Builds closed disclosures that have not been opened yet, nested ones too.
    function buildDisclosures(item = contents) {
        if (item.deferredDisclosure === true) item.build();
        for (const child of item.children) buildDisclosures(child);
    }
    // Opens every closed disclosure (더 보기, 기기 정보와 문제 해결, the timer's
    // choices) that holds the item, so a named control is never left hidden.
    function openDisclosuresAround(item) {
        for (let node = item ? item.parent : null; node && node !== controls; node = node.parent)
            if (node.revealDisclosure === true && !node.expanded && typeof node.opener === "function") node.opener();
    }
    // Navigate before resolving nested targets: hidden settings do not start
    // a probe, change a value, or build another category's forms on entry.
    function selectCategoryFor(name) {
        if (["wifiToggle", "wifiSettings", "bluetoothToggle", "bluetoothSettings", "networkInfoToggle"].includes(name))
            settingsCategory = "network";
        else if (["screenRecordingToggle", "clipboardCurrent", "timerCurrent", "timerStartToggle",
                  "focusStart", "breakStart", "favoriteFoldersToggle", "recentFilesToggle"].includes(name)
                || name.startsWith("timerCustom"))
            settingsCategory = "tools";
        else if (["settingsAppearance", "settingsBrowseSearch", "quickAccessibilityToggle", "autoLockToggle",
                  "systemTimeToggle", "systemUpdatesToggle", "fileBackupToggle", "diskSpaceToggle", "diskHealthToggle", "defaultAppsToggle", "magnifierToggle",
                  "dndToggle", "nightLightToggle"].includes(name))
            settingsCategory = "general";
        else if (["brightnessSlider", "volumeSlider", "audioOutputPicker", "audioInputPicker", "audioDevicesToggle",
                  "autoPowerModeToggle", "batteryInfoStatus", "keepAwakeCurrent", "deviceInfoToggle"].includes(name)
                || inDeviceInfo(name))
            settingsCategory = "device";
    }
    function inDeviceInfo(name) {
        return ["homeStorageRefresh", "externalStorageRefresh", "standaloneDiagnosticsToggle", "inputCheckToggle",
                "displaySettingsHeading", "pointerSettingsToggle", "startupAppsToggle", "printersToggle"].includes(name)
            || name.startsWith("kcm_");
    }
    // Moves keyboard focus to a named control (e.g. "wifiToggle",
    // "brightnessSlider") and scrolls it into view without activating it.
    // Returns false when that control is absent, hidden or disabled.
    function focusControl(targetName, reason = Qt.TabFocusReason) {
        // Resolve the timer's current surface when focus arrives, not when
        // the launcher created its search result (completion can race navigation).
        let name = String(targetName || "");
        if (settings) selectCategoryFor(name);
        if (name === "timerCurrent")
            name = timerCard.counting ? "timerPause" : timerCard.finished ? "timerCancel" : "timerStartToggle";
        else if (name === "clipboardCurrent") {
            if (!extras) return false;
            moreExpanded = true; // instantiate the existing lazy card, never start recording
            name = extras.recording ? "clipboardHistorySearch" : "clipboardRecordingToggle";
        } else if (name === "keepAwakeCurrent") {
            name = keepAwakeActive ? "keepAwakeOff" : "keepAwake-15";
        }
        const find = () => findControl(contents, name) || findControl(sessionFooter, name);
        let target = name ? find() : null;
        if (!target && name) {
            // Launcher destinations have known owners. A storage search must
            // not instantiate every unrelated form and its service bindings.
            if (inDeviceInfo(name))
                infoSection.build();
            else if (name === "focusStart" || name === "breakStart" || name.startsWith("timerCustom"))
                timerOptions.build();
            else if (Object.keys(shortcutInfo).some(key => shortcutInfo[key][0] === name))
                secondaryGrid.build();
            else
                buildDisclosures();
            target = find();
        }
        if (!target) return false;
        openDisclosuresAround(target);
        if (!target.visible || !target.enabled) return false;
        target.forceActiveFocus(reason);
        if (!target.activeFocus) return false;
        revealItem(target);
        // A section that just opened is laid out on a later frame. The owned
        // timer is canceled by manual scrolling; no unguarded callLater.
        revealFollow.target = target;
        revealFollow.remaining = 4;
        revealFollow.restart();
        return true;
    }
    Timer {
        id: revealFollow
        property var target: null
        property int remaining: 0
        interval: 30
        repeat: true
        onTriggered: {
            if (scroller.followFocus && target && target.activeFocus) scroller.revealPainted(target, false);
            if (--remaining <= 0 || !scroller.followFocus || !target || !target.activeFocus) { stop(); target = null; }
        }
    }

    component ActionButton: TouchButton {
        theme: controls.theme
        baseHeight: 48
        property var keyboardAction: () => click()
        function activateFromKey(event) {
            SemanticKeys.buttonPress(event, enabled, () => keyboardAction());
        }
        Keys.onReturnPressed: event => activateFromKey(event)
        Keys.onEnterPressed: event => activateFromKey(event)
    }

    // Related controls share one milk-glass bed; rows remain independent
    // keyboard/touch targets, with no additional input layer over them.
    component SpecularEdge: Rectangle {
        required property real corner
        anchors.top: parent.top
        anchors.topMargin: 1
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.leftMargin: corner
        anchors.rightMargin: corner
        height: 1
        color: Qt.rgba(1, 1, 1, controls.theme.isDark ? 0.16 : 0.64)
        visible: controls.theme.highContrast !== true && controls.theme.reduceTransparency !== true
        Accessible.ignored: true
    }

    component SectionDivider: Rectangle {
        Layout.fillWidth: true
        implicitHeight: 1
        color: Qt.rgba(controls.theme.ink.r, controls.theme.ink.g, controls.theme.ink.b, 0.10)
        Accessible.ignored: true
    }

    component AcrylicSection: MaterialSurface {
        id: section
        theme: controls.theme
        surfaceRole: "panel"
        decorative: false
        default property alias rows: sectionBody.data
        Layout.fillWidth: true
        implicitHeight: sectionBody.implicitHeight + 16
        radius: Math.min(controls.cardRadius, width / 2, height / 2)
        color: Qt.rgba(controls.theme.card.r, controls.theme.card.g, controls.theme.card.b,
            controls.theme.reduceTransparency === true || controls.theme.highContrast === true ? 1 : 0.84)
        border.width: controls.theme.highContrast === true ? 2 : 1
        border.color: controls.theme.highContrast === true ? controls.theme.ink
            : Qt.rgba(controls.theme.ink.r, controls.theme.ink.g, controls.theme.ink.b, 0.10)
        SpecularEdge { parent: section; corner: section.radius }
        ColumnLayout {
            id: sectionBody
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.top: parent.top
            anchors.margins: 8
            spacing: 8
        }
    }

    component Chevron: ShellGlyph {
        id: glyph
        property bool expanded: false
        property bool snappingMotion: false
        theme: controls.theme
        source: Fluent.urlFor("next")
        width: 18
        height: 18
        rotation: expanded ? 90 : 0
        Behavior on rotation {
            enabled: motion.spatial && controls.visible && !glyph.snappingMotion
            NumberAnimation { duration: motion.duration("settle"); easing.type: Easing.OutCubic }
        }
        Connections {
            target: motion
            function onSignatureChanged() {
                glyph.snappingMotion = true;
                glyph.rotation = Qt.binding(() => glyph.expanded ? 90 : 0);
                glyph.snappingMotion = false;
            }
        }
    }

    // Every disclosure on this sheet opens the same way: its height grows
    // while the content settles from a slightly smaller, raised pose (scale +
    // slide, not a plain fade). Reduced motion or disabled animations snap.
    component Reveal: Item {
        id: disclosure
        default property alias content: body.data
        readonly property bool revealDisclosure: true
        property bool expanded: false
        // Called by focusControl() to open a closed disclosure.
        property var opener: null
        property bool animateFirstOpen: false
        readonly property alias transition: pose
        readonly property real reveal: pose.progress
        readonly property real effectProgress: pose.retained ? pose.paintOpacity : 0
        readonly property real shown: reveal
        readonly property real poseScale: pose.paintScale
        signal settled()
        Layout.fillWidth: true
        implicitHeight: body.implicitHeight * shown
        visible: pose.paintVisible
        clip: reveal < 1

        // A shared transition may stop and restart in the same turn. Deliver
        // the scroll/focus callback only after the final target has settled,
        // including when reduced/disabled motion makes the change immediate.
        onExpandedChanged: if (settleTurn) settleTurn.restart()
        Timer {
            id: settleTurn
            interval: 0
            onTriggered: {
                if (pose.running) return;
                if (disclosure.expanded) scroller.scheduleFocusReveal();
                disclosure.settled();
            }
        }
        ColumnLayout {
            id: body
            objectName: "controlsDisclosureBody"
            width: disclosure.width
            spacing: 8
            enabled: disclosure.expanded
            opacity: pose.paintOpacity
            transform: [
                Scale {
                    origin.x: body.width / 2
                    origin.y: 0
                    xScale: disclosure.poseScale
                    yScale: xScale
                },
                Translate { y: pose.paintY }
            ]
        }
        DisclosureMotion {
            id: pose
            style: motion
            shown: disclosure.expanded
            animateOnCompleted: disclosure.animateFirstOpen
            presentationActive: controls.visible
            collapsedScale: Math.max(0.9, Math.min(0.97, motion.entryScale))
            travelLimit: Math.min(18, motion.travel / 2)
            onRunningChanged: if (!running && settleTurn) settleTurn.restart()
        }
    }

    // Synchronous activation keeps the first key event and all subsequent
    // focus, layout and transition state on the same visual instance.
    component FirstUseLoader: Loader {
        required property bool requested
        Layout.fillWidth: true
        active: false
        visible: requested
        function build() { active = true; }
        onRequestedChanged: if (requested) build()
        Component.onCompleted: if (requested) build()
    }

    // Defer the layout and motion clocks along with the page. Build synchronously
    // for first-frame focus and keep the same instance for drafts and reversals.
    component LazyReveal: FirstUseLoader {
        id: lazy
        default property Component pageComponent: null
        readonly property bool deferredDisclosure: true
        readonly property bool revealDisclosure: true
        property bool expanded: false
        property var opener: null
        property bool wanted: false
        readonly property var page: item?.loadedPage ?? null
        readonly property real reveal: item?.reveal ?? 0
        readonly property real effectProgress: item?.effectProgress ?? 0
        requested: expanded || wanted
        visible: item?.transition.paintVisible ?? false
        sourceComponent: Reveal {
            // Qt 6.10 cannot resolve an alias into this inline component's Loader.
            readonly property Item loadedPage: pageLoader.item
            expanded: lazy.expanded
            animateFirstOpen: true
            Loader {
                id: pageLoader
                Layout.fillWidth: true
                sourceComponent: lazy.pageComponent
            }
        }
    }

    // A short Korean heading above each tier.
    component SectionHeader: Text {
        Layout.fillWidth: true
        leftPadding: Design.spacing[0]
        textFormat: Text.PlainText
        elide: Text.ElideRight
        font.family: controls.theme.fontFamily
        font.variableAxes: controls.theme.fontAxes(Font.Bold)
        font.weight: Font.Bold
        font.pixelSize: controls.theme.typeScale.body
        color: controls.theme.ink
        Accessible.role: Accessible.Heading
        Accessible.name: text
    }

    // A full-width row that opens or closes a Reveal below it.
    component DisclosureRow: ActionButton {
        id: disclosureRow
        property bool expanded: false
        property string note: ""
        Layout.fillWidth: true
        leftPadding: 12
        rightPadding: 12
        Component.onCompleted: A11y.bindDisclosure(Accessible, () => disclosureRow.expanded)
        Accessible.description: note
        contentItem: RowLayout {
            spacing: 8
            transform: Translate {
                x: disclosureRow.background.contentOffsetX
                y: disclosureRow.background.contentOffset
            }
            ShellGlyph {
                visible: disclosureRow.symbol !== ""
                theme: controls.theme
                source: Fluent.urlFor(disclosureRow.symbol)
                tone: disclosureRow.background.foreground
                Layout.preferredWidth: 18
                Layout.preferredHeight: 18
            }
            Text {
                text: disclosureRow.text
                textFormat: Text.PlainText
                elide: Text.ElideRight
                Layout.fillWidth: disclosureRow.note === ""
                font.family: controls.theme.fontFamily
                font.variableAxes: controls.theme.fontAxes(Font.DemiBold)
                font.weight: Font.DemiBold
                font.pixelSize: controls.theme.typeScale.control
                color: disclosureRow.background.foreground
            }
            Text {
                visible: disclosureRow.note !== ""
                Layout.fillWidth: true
                text: disclosureRow.note
                textFormat: Text.PlainText
                elide: Text.ElideRight
                horizontalAlignment: Text.AlignRight
                font.family: controls.theme.fontFamily
                font.variableAxes: controls.theme.fontAxes(Font.Normal)
                font.pixelSize: controls.theme.typeScale.caption
                color: controls.theme.secondary
            }
            Chevron {
                expanded: disclosureRow.expanded
                tone: disclosureRow.background.foreground
                Layout.preferredWidth: 18
                Layout.preferredHeight: 18
            }
        }
    }

    // One choice in a short row of mutually exclusive chips.
    component ChoiceChip: TouchButton {
        property bool selected: false
        theme: controls.theme
        Layout.fillWidth: true
        Layout.preferredWidth: 1
        baseHeight: 48
        plain: !selected
        accent: selected
        Accessible.role: Accessible.RadioButton
        Accessible.checkable: true
        Accessible.checked: selected
    }

    // Timer starts share one look in the slim timer row's choices.
    component TimerChip: TouchButton {
        theme: controls.theme
        baseHeight: 48
    }


    component DrawerRow: ActionButton {
        id: row
        property string detail: ""
        property bool wrapDetail: false
        property string status: ""
        property bool current: false
        property bool navigation: false
        plain: true
        Layout.fillWidth: true
        leftPadding: 12
        rightPadding: 12
        baseHeight: detail ? Math.max(48, rowContent.implicitHeight + 12) : 48
        Accessible.description: [status, detail].filter(value => value !== "").join(", ")
        contentItem: RowLayout {
            id: rowContent
            spacing: 8
            transform: Translate { x: row.background.contentOffsetX; y: row.background.contentOffset }
            ShellGlyph {
                visible: row.symbol !== ""
                theme: controls.theme
                source: row.symbol !== "" ? Fluent.urlFor(row.symbol) : ""
                tone: row.background.foreground
                Layout.preferredWidth: 18
                Layout.preferredHeight: 18
                Accessible.ignored: true
            }
            ColumnLayout {
                Layout.fillWidth: true
                spacing: 2
                Text {
                    Layout.fillWidth: true
                    text: row.text
                    textFormat: Text.PlainText
                    elide: Text.ElideRight
                    font.family: controls.theme.fontFamily
                    font.variableAxes: controls.theme.fontAxes(Font.Normal)
                    font.pixelSize: controls.theme.typeScale.control
                    color: row.navigation && !row.visualFocus && !row.down ? controls.theme.berry : row.background.foreground
                }
                Text {
                    visible: row.detail !== ""
                    Layout.fillWidth: true
                    text: row.detail
                    textFormat: Text.PlainText
                    wrapMode: row.wrapDetail ? Text.WrapAnywhere : Text.NoWrap
                    elide: row.wrapDetail ? Text.ElideNone : Text.ElideRight
                    font.family: controls.theme.fontFamily
                    font.variableAxes: controls.theme.fontAxes(Font.Normal)
                    font.pixelSize: controls.theme.typeScale.caption
                    color: controls.theme.secondary
                    Accessible.ignored: true
                }
            }
            Rectangle {
                visible: row.current
                implicitWidth: 8
                implicitHeight: 8
                radius: 4
                color: controls.theme.berry
            }
            Text {
                visible: text !== ""
                text: row.status
                font.family: controls.theme.fontFamily
                font.variableAxes: controls.theme.fontAxes(Font.Normal)
                font.pixelSize: controls.theme.typeScale.caption
                color: controls.theme.secondary
            }
            Chevron {
                visible: row.navigation
                tone: controls.theme.berry
                Layout.preferredWidth: 18
                Layout.preferredHeight: 18
            }
        }
    }

    component DrawerMessage: Text {
        Layout.fillWidth: true
        Layout.preferredHeight: 48
        leftPadding: 12
        rightPadding: 12
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
        font.family: controls.theme.fontFamily
        font.variableAxes: controls.theme.fontAxes(Font.Normal)
        font.pixelSize: controls.theme.typeScale.control
        color: controls.theme.secondary
    }

    component ShortcutTile: ActionButton {
        id: shortcut
        property string note: ""
        property bool stacked: false
        property bool wrapLabel: true
        property bool hasChevron: false
        property bool expanded: false
        Layout.fillWidth: true
        Layout.preferredWidth: 1
        implicitWidth: 48
        implicitHeight: Math.max(Design.touchTarget, shortcutContent.implicitHeight + (stacked ? Design.spacing[3] : Design.spacing[2]))
        leftPadding: 8
        rightPadding: 8
        Accessible.description: note
        contentItem: GridLayout {
            id: shortcutContent
            transform: Translate {
                x: shortcut.background.contentOffsetX
                y: shortcut.background.contentOffset
            }
            columns: shortcut.stacked ? 1 : 3
            rowSpacing: Design.spacing[0]
            columnSpacing: 6
            ShellGlyph {
                visible: shortcut.symbol !== ""
                theme: controls.theme
                source: Fluent.urlFor(shortcut.symbol)
                tone: shortcut.background.foreground
                Layout.alignment: shortcut.stacked ? Qt.AlignHCenter : Qt.AlignVCenter
                Layout.preferredWidth: 18
                Layout.preferredHeight: 18
            }
            ColumnLayout {
                Layout.fillWidth: true
                spacing: 2
                Text {
                    objectName: "shortcutTileTitle"
                    Layout.fillWidth: true
                    horizontalAlignment: shortcut.stacked ? Text.AlignHCenter : Text.AlignLeft
                    text: shortcut.text
                    textFormat: Text.PlainText
                    wrapMode: shortcut.wrapLabel ? Text.Wrap : Text.NoWrap
                    maximumLineCount: 2
                    elide: shortcut.wrapLabel && !shortcut.stacked ? Text.ElideNone : Text.ElideRight
                    font.family: controls.theme.fontFamily
                    font.variableAxes: controls.theme.fontAxes(Font.DemiBold)
                    font.weight: Font.DemiBold
                    font.pixelSize: controls.theme.typeScale.control
                    color: shortcut.background.foreground
                }
                Text {
                    visible: shortcut.note !== ""
                    Layout.fillWidth: true
                    horizontalAlignment: shortcut.stacked ? Text.AlignHCenter : Text.AlignLeft
                    text: shortcut.note
                    textFormat: Text.PlainText
                    elide: Text.ElideRight
                    font.family: controls.theme.fontFamily
                    font.variableAxes: controls.theme.fontAxes(Font.Normal)
                    font.pixelSize: controls.theme.typeScale.caption
                    color: shortcut.background.foreground
                }
            }
            Chevron {
                visible: shortcut.hasChevron
                expanded: shortcut.expanded
                tone: shortcut.background.foreground
                Layout.preferredWidth: 18
                Layout.preferredHeight: 18
            }
        }
    }

    property bool editingShortcuts: false
    readonly property var shortcutInfo: ({
        notifications: ["notificationCenter", "알림", "notifications"],
        memo: ["openMemo", "메모", "edit"],
        tasks: ["openTasks", "할 일", "list"],
        capture: ["captureScreen", "화면 캡처", "camera"],
        appearance: ["appearanceTab", "모양 바꾸기", "palette"],
        tips: ["openTips", "쓰는 법", "help"],
        tools: ["openTools", "빠른 도구", "grid"],
        remote: ["openRemote", "원격 데스크톱", "display"],
        weather: ["openWeather", "날씨와 배경", "sun"],
        applab: ["openAppLab", "앱 꾸미기", "apps"],
        search: ["settingsSearch", "설정 검색", "search"],
        pairing: ["openPairing", "두 창 나란히", "columns"]
    })
    // Include queued edits so consecutive key presses compose before disk acknowledgement.
    readonly property var layoutOptions: theme.queuedOptions || theme.pendingOptions || theme
    readonly property var hiddenShortcuts: layoutOptions.controlCenterHidden || []
    readonly property string orderedKeys: {
        return LayoutOrder.resolve(SettingsSchema.shortcutIds,
            layoutOptions.controlCenterShortcuts || SettingsSchema.defaultShortcuts).join(",");
    }
    readonly property var shortcutOrder: orderedKeys.split(",")
    function lockedShortcut(id) { return id === "appearance" || id === "tips"; }
    readonly property string visibleKeys: shortcutOrder.filter(id =>
        (lockedShortcut(id) || !hiddenShortcuts.includes(id))
        && (id !== "remote" || !!stateModel.remoteTool)
        && (id !== "search" || typeof stateModel.openAppSearch === "function")
        && (id !== "pairing" || stateModel.pairingVerified === true)).join(",")
    readonly property var visibleShortcuts: visibleKeys.split(",")
    // The unchanged layout gets a single notification action next to Settings.
    // Any saved reorder or hide choice keeps the user's original six slots.
    readonly property bool foldedShortcuts: compact && hiddenShortcuts.length === 0
        && orderedKeys === SettingsSchema.shortcutIds.join(",")
    readonly property int shortcutCapacity: SettingsSchema.defaultShortcuts.length
    readonly property string dragShortcutId: shortcutEditor.page?.picked ?? ""
    readonly property string dropShortcutId: shortcutEditor.page?.anchor ?? ""
    readonly property bool dropShortcutAfter: shortcutEditor.page?.after ?? false
    function shortcutNote(id) {
        switch (id) {
        case "notifications": {
            const notify = stateModel.notify;
            if (!notify) return "";
            const unread = typeof notify.unreadCount === "number" ? notify.unreadCount : notify.count;
            return unread ? "새 " + unread + "개" : notify.count ? "기록 " + notify.count + "개" : "없음";
        }
        case "memo": return theme.memo.trim().split("\n")[0].slice(0, 18);
        case "tasks":
            const count = (theme.tasks || []).filter(task => !task.done).length;
            return count ? count + "개 남음" : "";
        case "capture": return captureAvailable ? "" : "설치 필요";
        case "appearance": return theme.palette.name;
        case "remote": return stateModel.remoteTool && stateModel.remoteTool.clientRunning === true ? "클라이언트 실행 중"
            : stateModel.remoteTool && stateModel.remoteTool.active ? "연결 중…" : "Windows RDP";
        case "weather": return theme.weatherLocationName || "";
        default: return "";
        }
    }
    function activateShortcut(id) {
        if (id === "notifications" && !stateModel.notify) stateModel.openNotifications();
        else if (id === "search") stateModel.openAppSearch("설정:");
        else if (id === "pairing") {
            stateModel.pairingRequested = true;
            if (stateModel.openPage("windows") === false) stateModel.pairingRequested = false;
        } else stateModel.openPage(id === "applab" ? "app-lab" : id);
    }
    component ShortcutGrid: GridLayout {
        id: grid
        required property var keys
        Layout.fillWidth: true
        readonly property bool threeAcross: keys.length >= 3 && width >= 328 && controls.theme.typeScale.control <= 17
        columns: threeAcross ? 3 : width >= 240 ? 2 : 1
        columnSpacing: 6
        rowSpacing: 6
        Repeater {
            model: grid.keys
            ShortcutTile {
                required property string modelData
                readonly property var info: controls.shortcutInfo[modelData]
                objectName: info[0]
                text: info[1]
                symbol: info[2]
                plain: controls.foldedShortcuts && modelData === "notifications" && !contrastMode
                stacked: grid.threeAcross
                Layout.fillHeight: true
                note: controls.shortcutNote(modelData)
                enabled: modelData !== "notifications" || !!controls.stateModel.notify
                    || (typeof controls.stateModel.openNotifications === "function" && !controls.stateModel.notificationBusy)
                onClicked: controls.activateShortcut(modelData)
            }
        }
    }

    // A split tile reserves room for a four-syllable name and a separate
    // 48px action. A missing partner always leaves the full row available.
    component TileRow: GridLayout {
        required property bool paired
        property bool split: true
        readonly property real nameWidth: Math.ceil(4.5 * controls.theme.typeScale.control)
        readonly property real minimumCell: Design.spacing[5] + 3 * Design.spacing[1] + nameWidth
            + (split ? Design.touchTarget + Design.spacing[0] : 0)
        Layout.fillWidth: true
        columns: paired && width >= 2 * minimumCell + columnSpacing ? 2 : 1
        uniformCellWidths: true
        columnSpacing: Design.spacing[1]
        rowSpacing: Design.spacing[1]
    }

    component TileDetail: ActionButton {
        curve: controls.splitTileRadius
        Layout.preferredWidth: Design.touchTarget
        Layout.fillHeight: true
        // The two short inner corners frame the gap between independent targets.
        Binding { target: background; property: "topLeftRadius"; value: Design.spacing[0] }
        Binding { target: background; property: "bottomLeftRadius"; value: Design.spacing[0] }
    }

    component RadioTile: Item {
        id: radio
        property alias text: power.text
        property alias on: power.on
        property alias status: power.status
        required property string action
        required property string drawerLabel
        // When set, a tap opens the radio's list instead of switching it off.
        property bool opensList: false
        readonly property bool expanded: radioDrawer.expanded && radioDrawer.isWifi === (action === "wifi")
        // High contrast and full settings keep their separate button faces.
        readonly property bool quiet: controls.compact && !controls.theme.highContrast
        objectName: action + "RadioTile"
        z: Math.max(power.z, toggleDrawer.z)
        Layout.fillWidth: true
        Layout.preferredWidth: 1
        Layout.fillHeight: true
        implicitHeight: radioRow.implicitHeight

        // One shared card, still two independent targets. Keep the seam
        // stationary in the gap while either face follows a press or drag.
        Rectangle {
            visible: radio.quiet
            anchors.fill: parent
            color: controls.theme.card
            radius: Math.min(controls.splitTileRadius, width / 2, height / 2)
            Accessible.ignored: true
            Rectangle {
                anchors.verticalCenter: parent.verticalCenter
                x: toggleDrawer.x - radioRow.spacing / 2
                width: Catalog.controlStroke(Design.spacing, false)
                height: Design.spacing[4]
                color: controls.theme.stroke
                Accessible.ignored: true
            }
        }

        RowLayout {
            id: radioRow
            anchors.fill: parent
            spacing: Design.spacing[0]

            ToggleTile {
                id: power
                quietRadio: radio.quiet
                split: true
                objectName: radio.action + "Toggle"
                symbol: radio.action
                Accessible.description: radio.opensList ? status + ". 누르면 네트워크 목록을 엽니다" : status
                onClicked: {
                    if (radio.opensList) {
                        controls.openWifiNetworks();
                        return;
                    }
                    controls.stateModel.runAction(radio.action, on ? "off" : "on");
                    if (!on && radio.expanded)
                        controls.stateModel.runAction(radio.action === "wifi" ? "wifi-list" : "bt-list", "");
                }
            }
            TileDetail {
                id: toggleDrawer
                objectName: radio.action + "Settings"
                label: radio.drawerLabel
                accent: radio.expanded
                plain: radio.quiet
                Component.onCompleted: A11y.bindDisclosure(Accessible, () => radio.expanded)
                contentItem: Item {
                    transform: Translate {
                        x: toggleDrawer.background.contentOffsetX
                        y: toggleDrawer.background.contentOffset
                    }
                    Chevron {
                        anchors.centerIn: parent
                        expanded: radio.expanded
                        tone: toggleDrawer.background.foreground
                    }
                }
                onClicked: controls.toggleRadioDrawer(radio.action)
            }
        }
    }

    // Resolve shared optics once, independently of each face's colour animation.
    readonly property real tileGloss: Catalog.opticalStrength(theme, "control", "glossStrength", 60)
    readonly property real tileTexture: Catalog.opticalStrength(theme, "control", "textureStrength", 45)
    readonly property bool tileFinishAllowed: visible && !theme.highContrast
        && (theme.effectiveGraphicsQuality || theme.graphicsQuality) !== "simple"

    component ToggleTile: Kit.MallowAction {
        id: tile
        property bool on: false
        property bool split: false
        property bool quietRadio: false
        property string title: text
        property string symbol: ""
        property string status: ""
        Layout.fillWidth: true
        Layout.preferredWidth: 1
        Layout.minimumWidth: Design.touchTarget
        Layout.fillHeight: true
        implicitWidth: Design.touchTarget
        // Reserve both lines before layout so the first tap stays on its target.
        readonly property bool tall: split && (!quietRadio || tileTextColumn.stackedStatus)
        implicitHeight: Math.max(Design.touchTarget + (tall ? Design.spacing[4] : Design.spacing[2]),
                                 tileTextColumn.implicitHeight + Design.spacing[3])
        padding: 0
        leftPadding: width < 160 ? Design.spacing[1] : Design.spacing[2]
        rightPadding: leftPadding
        Accessible.name: text
        Accessible.description: status
        Accessible.role: Accessible.CheckBox
        Accessible.checkable: true
        Accessible.checked: on
        Accessible.onToggleAction: if (tile.enabled) tile.click()
        readonly property bool visualPressed: pressed || down || tilePull.tracking
        z: (visualPressed || tilePull.activeMotion) ? 20 : 0
        readonly property bool strongFace: on && !quietRadio
        readonly property bool lit: strongFace && (visualPressed || !visualFocus)
        PointerPull { id: tilePull; objectName: "tilePointerPull"; control: tile; theme: controls.theme; pressed: tile.pressed || tile.down }
        background: Rectangle {
            id: tileFace
            transform: Translate { x: tilePull.offset.x; y: tilePull.offset.y }
            property bool snappingMotion: false
            radius: Math.min(tile.split ? controls.splitTileRadius : controls.tileRadius, width / 2, height / 2)
            topRightRadius: tile.split ? Design.spacing[0] : radius
            bottomRightRadius: topRightRadius
            border.width: tile.visualFocus || controls.theme.highContrast ? 2 : 0
            border.color: tile.visualFocus ? controls.theme.berry : controls.theme.ink
            readonly property color targetColor: tile.visualPressed && tile.strongFace ? controls.theme.pressedStrong
                : tile.visualPressed || tile.visualFocus ? controls.theme.pressed
                : tile.strongFace ? controls.theme.berry
                : tile.hovered ? controls.theme.hover : controls.theme.card
            color: targetColor
            // Restrict the sugar-coated finish to the edges. The central
            // semantic fill, including text and icons, stays unchanged.
            readonly property bool solidFace: color.a === 1
            readonly property var finishProfile: !controls.tileFinishAllowed || !tile.visible
                || !tile.enabled || tile.visualFocus || tile.visualPressed || !solidFace
                ? TileFinish.flat
                : TileFinish.profile(width, height, tileTextColumn.implicitHeight,
                    controls.tileGloss, controls.tileTexture, false, tile.hovered)
            readonly property bool finishEnabled: finishProfile.enabled
            readonly property real edgeFraction: finishProfile.edge / Math.max(1, height)
            readonly property color rimLight: controls.theme.isDark ? controls.theme.ink : controls.theme.paper
            readonly property color rimShade: controls.theme.isDark ? controls.theme.paper : controls.theme.ink
            gradient: finishEnabled ? candyGradient : null
            Gradient {
                id: candyGradient
                GradientStop {
                    position: 0
                    color: Qt.tint(tileFace.color, Qt.rgba(tileFace.rimLight.r, tileFace.rimLight.g,
                        tileFace.rimLight.b, tileFace.finishProfile.light))
                }
                GradientStop { position: tileFace.edgeFraction; color: tileFace.color }
                GradientStop { position: 1 - tileFace.edgeFraction; color: tileFace.color }
                GradientStop {
                    position: 1
                    color: Qt.tint(tileFace.color, Qt.rgba(tileFace.rimShade.r, tileFace.rimShade.g,
                        tileFace.rimShade.b, tileFace.finishProfile.shade))
                }
            }
            Behavior on color {
                enabled: tile.visible && motion.enabled && !tileFace.snappingMotion
                ColorAnimation { id: tileColorMotion; duration: motion.duration(tile.visualPressed ? "press" : "fade") }
            }
            // A tile dips a little under the finger.
            readonly property real targetScale: tile.visualPressed ? motion.pressedScale : 1
            scale: targetScale
            Behavior on scale {
                id: tileScaleBehavior
                enabled: tile.visible && motion.spatial && !tileFace.snappingMotion
                NumberAnimation {
                    id: tileScaleMotion
                    duration: motion.duration(tileScaleBehavior.targetValue < 1 ? "press" : "release")
                    easing.type: motion.easing(tileScaleBehavior.targetValue < 1 ? "press" : "release")
                    easing.bezierCurve: motion.bezierCurve(tileScaleBehavior.targetValue < 1 ? "press" : "release")
                    easing.overshoot: motion.overshoot
                }
            }
            Connections {
                target: motion
                function onSignatureChanged() {
                    tileFace.snappingMotion = true;
                    tileFace.scale = Qt.binding(() => tileFace.targetScale);
                    tileFace.color = Qt.binding(() => tileFace.targetColor);
                    tileFace.snappingMotion = false;
                }
            }
        }
        contentItem: Item {
            id: tileTextColumn
            readonly property bool stackedStatus: tile.width < 148
            readonly property real titleHeight: stackedStatus ? Math.max(iconPlate.height, tileTitle.implicitHeight)
                                                              : tileTitle.implicitHeight
            readonly property real statusGap: stackedStatus ? Design.spacing[1] : Design.spacing[0]
            implicitHeight: titleHeight + statusGap + tileStatus.implicitHeight
            readonly property real topInset: Math.round((height - implicitHeight) / 2)
            transform: Translate { x: tilePull.offset.x; y: tilePull.offset.y }
            Rectangle {
                id: iconPlate
                objectName: "tileCandyPlate"
                width: Design.spacing[5]
                height: width
                y: tileTextColumn.stackedStatus ? tileTextColumn.topInset : Math.round((parent.height - height) / 2)
                radius: tile.on ? 10 : 15
                readonly property bool accented: tile.quietRadio && tile.on
                color: accented ? controls.theme.berry : tile.lit ? controls.theme.paper : controls.theme.tint
                Accessible.ignored: true
                ShellGlyph {
                    objectName: "tileCandyGlyph"
                    anchors.centerIn: parent
                    width: 18
                    height: width
                    theme: controls.theme
                    tone: iconPlate.accented ? controls.theme.paper : controls.theme.berry
                    source: Fluent.urlFor(tile.symbol)
                }
                // Shape follows reported state, not a press or a pending command.
                // The mark is inside the existing icon slot and adds no hit area.
                ControlTileMark {
                    objectName: "tileCandyCheck"
                    anchors.right: parent.right
                    anchors.bottom: parent.bottom
                    anchors.margins: -6
                    visible: tile.on
                    color: controls.theme.berry
                    markColor: controls.theme.paper
                }
            }
            Text {
                id: tileTitle
                objectName: "tileTitle"
                x: iconPlate.width + Design.spacing[2]
                y: tileTextColumn.topInset + Math.round((tileTextColumn.titleHeight - height) / 2)
                width: Math.max(0, parent.width - x)
                text: tile.title
                textFormat: Text.PlainText
                elide: Text.ElideRight
                Accessible.ignored: true
                font.family: controls.theme.fontFamily
                font.variableAxes: controls.theme.fontAxes(Font.Bold)
                font.weight: Font.Bold
                font.pixelSize: controls.theme.typeScale.control
                color: tile.lit ? controls.theme.paper : controls.theme.ink
            }
            Text {
                id: tileStatus
                objectName: "tileStatus"
                x: tileTextColumn.stackedStatus ? 0 : tileTitle.x
                y: tileTextColumn.topInset + tileTextColumn.titleHeight + tileTextColumn.statusGap
                width: Math.max(0, parent.width - x)
                text: tile.status
                textFormat: Text.PlainText
                elide: Text.ElideRight
                Accessible.ignored: true
                font.family: controls.theme.fontFamily
                font.variableAxes: controls.theme.fontAxes(Font.Normal)
                font.pixelSize: controls.theme.typeScale.caption
                color: tile.lit ? controls.theme.paper : controls.theme.secondary
            }
        }
    }

    Segmented {
        id: categories
        objectName: "settingsCategories"
        anchors.top: parent.top
        anchors.left: parent.left
        anchors.right: parent.right
        visible: controls.settings
        enabled: controls.displayRequest === null && !scroller.holdLocked
        theme: controls.theme
        label: qsTr("설정 분류")
        options: [["general", qsTr("일반")], ["network", qsTr("연결")],
                  ["device", qsTr("기기")], ["tools", qsTr("도구")]]
        current: controls.settingsCategory
        onChosen: value => controls.settingsCategory = value
    }

    Flickable {
        id: scroller
        objectName: "controlsScroller"
        // Held controls keep the sheet still (see PointerPull). The sheet is
        // covered with tiles and rows, so a drag that starts at once still
        // scrolls it: only a slider, or a press that stays put, takes the hold.
        readonly property int interactionLocks: sheetHold.count
        readonly property bool holdLocked: sheetHold.locked
        property bool followFocus: true
        property var pendingReveal: null
        readonly property var focusedItem: controls.Window.window?.activeFocusItem || null
        readonly property var focusPath: Geometry.focusPath(focusedItem, contentItem)
        function suspendFollowing() {
            followFocus = false;
            pendingReveal = null;
            if (focusReveal) focusReveal.stop();
            if (revealFollow) { revealFollow.stop(); revealFollow.target = null; }
        }
        function revealPainted(item, alignTall) {
            if (!controls.visible || !followFocus || height <= 0 || dragging) return;
            if (interactionLocks > 0) {
                if (!pendingReveal) pendingReveal = item;
                return;
            }
            const bounds = Geometry.visibleBounds(item, contentItem, contentX, contentX + width);
            if (!bounds) return;
            const next = Geometry.reveal(contentY, originY, contentHeight, height, bounds.top, bounds.bottom, 4, alignTall);
            if (Math.abs(next-contentY) > 0.5) {
                cancelFlick();
                contentY = next;
            }
        }
        function scheduleFocusReveal() {
            if (controls.visible && followFocus && focusReveal) focusReveal.restart();
        }
        Timer {
            id: focusReveal
            interval: 0
            onTriggered: scroller.revealPainted(scroller.focusedItem, false)
        }
        function acquireScrollLock(immediate) { return sheetHold.acquire(immediate); }
        function releaseScrollLock(token) { sheetHold.release(token); }
        onInteractionLocksChanged: {
            if (interactionLocks !== 0) return;
            const item = pendingReveal;
            pendingReveal = null;
            if (!sheetHold.presentationActive) return;
            clampContent();
            // Focus may have moved to a different control while held.
            if (followFocus && item && item.activeFocus) revealPainted(item, true);
            else scheduleFocusReveal();
        }
        onDraggingChanged: if (dragging) suspendFollowing()
        onMovementStarted: suspendFollowing()
        ScrollContactLock {
            id: sheetHold
            presentationActive: scroller.visible && scroller.enabled && !!scroller.Window.window
                && scroller.Window.visibility !== Window.Hidden && scroller.Window.visibility !== Window.Minimized
            dragging: scroller.dragging
            onLockStarted: scroller.cancelFlick()
        }
        Connections {
            target: scroller.Window.window
            function onActiveChanged() {
                if (!scroller.Window.window || !scroller.Window.window.active) {
                    scroller.suspendFollowing();
                    sheetHold.reset();
                }
            }
        }
        onEnabledChanged: if (!enabled) suspendFollowing()
        interactive: !holdLocked
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: categories.visible ? categories.bottom : parent.top
        anchors.topMargin: categories.visible ? 8 : 0
        anchors.bottom: sessionFooter.visible ? sessionFooter.top : parent.bottom
        anchors.bottomMargin: sessionFooter.visible ? 8 : 0
        contentWidth: width
        contentHeight: contents.implicitHeight
        flickableDirection: Flickable.VerticalFlick
        boundsBehavior: Flickable.StopAtBounds
        clip: contentHeight > height
        ScrollIndicator.vertical: ScrollIndicator {}
        // A section that folds away must not leave the sheet scrolled past its end.
        function clampContent() {
            const range = Geometry.range(originY, contentHeight, height);
            if (interactionLocks === 0) {
                const next = Geometry.clamp(contentY, range.low, range.high);
                if (next !== contentY) contentY = next;
            }
        }
        onContentHeightChanged: { clampContent(); scheduleFocusReveal(); }
        onHeightChanged: { clampContent(); scheduleFocusReveal(); }
        onWidthChanged: scheduleFocusReveal()
        onFocusPathChanged: scheduleFocusReveal()
        onFocusedItemChanged: {
            if (Geometry.focusPath(focusedItem, contentItem).length) controls.revealItem(focusedItem);
            else pendingReveal = null;
        }
        Connections {
            target: controls
            function onVisibleChanged() {
                if (!controls.visible) scroller.suspendFollowing();
                else if (scroller.focusedItem) controls.revealItem(scroller.focusedItem);
            }
        }
        Connections {
            target: scroller.focusedItem
            ignoreUnknownSignals: true
            function onTextEdited() { controls.revealItem(scroller.focusedItem); }
            function onActivated() { controls.revealItem(scroller.focusedItem); }
            function onClicked() { controls.revealItem(scroller.focusedItem); }
        }
        Instantiator {
            model: scroller.focusPath
            delegate: Connections {
                required property var modelData
                target: modelData
                function onXChanged() { scroller.scheduleFocusReveal(); }
                function onYChanged() { scroller.scheduleFocusReveal(); }
                function onHeightChanged() { scroller.scheduleFocusReveal(); }
                function onWidthChanged() { scroller.scheduleFocusReveal(); }
                function onScaleChanged() { scroller.scheduleFocusReveal(); }
                function onRotationChanged() { scroller.scheduleFocusReveal(); }
                function onTransformOriginChanged() { scroller.scheduleFocusReveal(); }
                function onClipChanged() { scroller.scheduleFocusReveal(); }
                function onVisibleChanged() { scroller.scheduleFocusReveal(); }
            }
        }
        ColumnLayout {
            id: contents
            width: scroller.width
            spacing: controls.compact ? 8 : 12

            GridLayout {
                visible: controls.compact
                Layout.fillWidth: true
                columns: controls.foldedShortcuts ? 2 : 1
                uniformCellWidths: true
                columnSpacing: 8
                ShortcutTile {
                    objectName: "openSettings"
                    plain: !contrastMode
                    Layout.fillHeight: true
                    text: width >= 5 * controls.theme.typeScale.control + 50 ? qsTr("모든 설정") : qsTr("설정")
                    symbol: "settings"
                    onClicked: controls.settingsRequested()
                }
                ShortcutGrid {
                    visible: controls.foldedShortcuts
                    Layout.minimumWidth: Design.touchTarget
                    Layout.preferredWidth: 1
                    keys: controls.foldedShortcuts ? ["notifications"] : []
                }
            }
            GridLayout {
                visible: controls.settings && controls.general
                Layout.fillWidth: true
                columns: width >= 320 && controls.theme.typeScale.control <= 17 ? 2 : 1
                uniformCellWidths: true
                columnSpacing: 8
                rowSpacing: 8
                ActionButton {
                    objectName: "settingsAppearance"
                    Layout.fillWidth: true
                    text: qsTr("모양과 움직임")
                    symbol: "palette"
                    onClicked: controls.stateModel.openPage("appearance")
                }
                ActionButton {
                    objectName: "settingsBrowseSearch"
                    Layout.fillWidth: true
                    visible: typeof controls.stateModel.openAppSearch === "function"
                    text: qsTr("설정 검색")
                    symbol: "search"
                    onClicked: controls.stateModel.openAppSearch("설정:")
                }
            }

            Group {
                objectName: "beginnerWelcome"
                visible: !controls.settings && !controls.compact && controls.theme.tipsSeen !== true
                theme: controls.theme
                color: "transparent"
                ListRow {
                    objectName: "beginnerOpenTips"
                    theme: controls.theme
                    text: "쓰는 법"
                    note: ""
                    symbol: "help"
                    divider: false
                    function activateFromKey(event) {
                        event.accepted = true;
                        if (!event.isAutoRepeat && enabled) click();
                    }
                    Keys.onReturnPressed: event => activateFromKey(event)
                    Keys.onEnterPressed: event => activateFromKey(event)
                    onClicked: controls.stateModel.openPage("tips")
                }
            }

            // Month view, opened from the date under the clock. It is only built while open.
            Loader {
                Layout.fillWidth: true
                active: !controls.settings && controls.stateModel.calendarOpen === true
                visible: active
                sourceComponent: Rectangle {
                    implicitHeight: calendar.implicitHeight + 28
                    radius: Math.min(controls.cardRadius, height / 2)
                    color: controls.theme.card
                    CalendarWidget {
                        id: calendar
                        objectName: "controlCalendar"
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.top: parent.top
                        anchors.margins: 14
                        theme: controls.theme
                        today: controls.stateModel.clock.date
                    }
                }
            }

            // ── Tier 1: 연결과 소리 ─────────────────────────────────────
            SectionHeader {
                objectName: "connectionHeader"
                visible: !controls.compact && (toggles.visible || levels.visible)
                text: !controls.settings ? "연결과 소리" : controls.network ? qsTr("무선 연결") : qsTr("밝기와 소리")
            }

            TileRow {
                id: toggles
                visible: controls.network && (controls.wifi !== null || controls.bluetooth !== null)
                paired: controls.wifi !== null && controls.bluetooth !== null
                RadioTile {
                    id: wifiTile
                    visible: controls.wifi !== null
                    action: "wifi"
                    drawerLabel: "저장된 Wi-Fi"
                    text: "Wi-Fi"
                    on: !!controls.wifi && controls.wifi.enabled === true && controls.wifiState !== "blocked"
                    status: controls.wifiStatusText
                    opensList: controls.wifiState === "disconnected" || controls.wifiOffline
                }
                RadioTile {
                    id: bluetoothTile
                    visible: controls.bluetooth !== null
                    action: "bluetooth"
                    drawerLabel: "페어링된 블루투스 기기"
                    text: "블루투스"
                    on: !!controls.bluetooth && controls.bluetooth.enabled === true
                    status: !on ? "꺼짐" : !controls.btFresh || !controls.btSummary ? "켜짐"
                        : controls.btSummary.connected > 0 ? qsTr("%1개 연결됨").arg(controls.btSummary.connected)
                        : qsTr("켜짐 · 연결 안 됨")
                }
            }

            LazyReveal {
                id: radioDrawer
                objectName: "radioDrawer"
                property bool isWifi: true
                readonly property var radio: isWifi ? controls.wifi : controls.bluetooth
                readonly property bool radioOn: !!radio && radio.enabled && radio.blocked !== true
                    && (!isWifi || controls.wifiState !== "blocked")
                readonly property var entries: controls.device
                    ? (isWifi ? controls.device.wifiList : controls.device.btDevices) : undefined
                readonly property bool loadFailed: radioOn && !entries && !!controls.stateModel.actionMessage
                readonly property string module: isWifi ? "kcm_networkmanagement" : "kcm_bluetooth"
                readonly property bool moduleReady: controls.modules.includes(module)
                readonly property var savedWifiRows: rowsBuilt && isWifi ? Standalone.savedWifiFilter(entries, "") : []
                readonly property string savedWifiSearch: page?.savedWifiField.text ?? ""
                readonly property var shownSavedWifiRows: savedWifiSearch === "" ? savedWifiRows
                    : Standalone.savedWifiFilter(savedWifiRows, savedWifiSearch)
                function resetSavedWifiFilter() {
                    if (page) page.savedWifiField.clear();
                }
                property bool nearbyOpen: false
                property int nearbyGeneration: 0
                property var nearbyRows: []
                property string nearbyMessage: ""
                property string nearbyBand: ""
                readonly property var nearbyBands: Standalone.nearbyWifiBandOptions(nearbyRows)
                readonly property var nearbyBandChoices: [{id:"",label:qsTr("모든 대역")}].concat(
                    nearbyBands.map(band => ({id:band,label:band === "unknown" ? qsTr("대역 미확인") : band + " GHz"})))
                readonly property var shownNearbyRows: Standalone.nearbyWifiFilter(nearbyRows, nearbyBand, page?.nearbyWifiField.text ?? "")
                readonly property bool nearbyFilterEditable: !nearbyScan.running && controls.nearbyJoining === ""
                    && controls.wifiConnecting === "" && controls.secureJoinTarget === null && !controls.hiddenJoinOpen
                function resetNearbyFilter() {
                    nearbyBand = "";
                    if (page) page.nearbyWifiField.clear();
                }
                function clearNearby() {
                    controls.closeSecureJoin(false);
                    controls.closeHiddenJoin(false);
                    nearbyGeneration++;
                    nearbyOpen = false;
                    resetNearbyFilter();
                    nearbyRows = [];
                    nearbyMessage = "";
                }
                property bool btNearbyOpen: false
                property string btStateFilter: ""
                readonly property bool btSearchActive: btSearch.trim() !== ""
                readonly property string btSearch: page?.btField.text ?? ""
                readonly property var shownBtRows: rowsBuilt && !isWifi
                    ? Standalone.btPairedRows(controls.btPaired, btStateFilter, btSearch) : []
                readonly property var btStateChoices: [
                    {id:"",label: controls.btFresh && controls.btSummary ? qsTr("모든 기기 · %1개").arg(controls.btSummary.total) : qsTr("모든 기기")},
                    {id:"connected",label: controls.btFresh && controls.btSummary ? qsTr("연결됨 · %1개").arg(controls.btSummary.connected) : qsTr("연결됨")},
                    {id:"disconnected",label: controls.btFresh && controls.btSummary ? qsTr("연결 안 됨 · %1개").arg(controls.btSummary.disconnected) : qsTr("연결 안 됨")}
                ]
                // Do not build saved-network/device delegates before the user
                // first opens the drawer. Retain them for focus and exit motion.
                property bool rowsBuilt: false
                onExpandedChanged: {
                    if (expanded) rowsBuilt = true;
                    else { resetSavedWifiFilter(); clearNearby(); controls.endBtSession(); }
                }
                onIsWifiChanged: {
                    resetSavedWifiFilter();
                    if (!isWifi) clearNearby(); else controls.endBtSession();
                }
                onRadioOnChanged: if (!radioOn) { resetSavedWifiFilter(); clearNearby(); if (!isWifi) controls.endBtSession(); }

                Group {
                    property alias savedWifiField: savedWifiNameFilter
                    property alias nearbyWifiField: wifiNameFilter
                    property alias btField: btNameFilter
                    property alias passwordField: securePassword
                    property alias hiddenNameField: hiddenName
                    property alias hiddenPasswordField: hiddenPassword
                    property alias pairingRejectButton: btPairingReject
                    property alias forgetCancelButton: btForgetCancel
                    theme: controls.theme
                    DrawerMessage {
                        objectName: "radioDrawerMessage"
                        visible: !radioDrawer.radioOn || !radioDrawer.entries || radioDrawer.entries.length === 0
                            || (!radioDrawer.isWifi && !controls.btSummary)
                        text: {
                            if (!radioDrawer.radioOn) {
                                if (!radioDrawer.isWifi) return "블루투스가 꺼져 있습니다";
                                return radioDrawer.radio && radioDrawer.radio.blocked ? "Wi-Fi가 차단되어 있습니다" : "Wi-Fi가 꺼져 있습니다";
                            }
                            if (!radioDrawer.entries)
                                return radioDrawer.loadFailed ? "목록을 불러오지 못했습니다" : "목록을 불러오는 중";
                            if (!radioDrawer.isWifi && !controls.btSummary)
                                return qsTr("기기 목록을 확인할 수 없습니다. 다시 열어 확인하세요.");
                            return radioDrawer.isWifi ? "저장된 네트워크가 없습니다" : "페어링된 기기가 없습니다";
                        }
                    }
                    ToolLabel {
                        objectName: "wifiConnectivityGuidance"
                        theme: controls.theme
                        Layout.fillWidth: true
                        Layout.leftMargin: 12
                        Layout.rightMargin: 12
                        visible: radioDrawer.isWifi && radioDrawer.radioOn && controls.wifiOffline
                        text: controls.wifiPresentation.guidance
                        Accessible.role: Accessible.AlertMessage
                    }
                    DrawerRow {
                        objectName: "radioDrawerRetry"
                        visible: radioDrawer.loadFailed
                        text: "다시 시도"
                        label: radioDrawer.isWifi ? "Wi-Fi 목록 다시 불러오기" : "블루투스 기기 목록 다시 불러오기"
                        onClicked: controls.stateModel.runAction(radioDrawer.isWifi ? "wifi-list" : "bt-list", "")
                    }
                    DrawerRow {
                        objectName: "wifiNearbyScan"
                        visible: radioDrawer.isWifi && radioDrawer.radioOn
                        enabled: !nearbyScan.running && controls.nearbyJoining === "" && controls.wifiConnecting === ""
                        text: nearbyScan.running && radioDrawer.nearbyOpen ? "찾는 중…" : "주변 Wi-Fi 찾기"
                        onClicked: controls.scanNearbyWifi()
                    }
                    DrawerRow {
                        objectName: "btDiscover"
                        visible: controls.btPairingShown
                        enabled: !controls.btSession
                        symbol: "search"
                        readonly property bool discovering: !!controls.btPairing && controls.btPairing.discovering
                        text: discovering ? "찾기 멈추기" : "새 기기 찾기"
                        status: discovering ? "찾는 중…" : ""
                        label: discovering ? "새 블루투스 기기 찾기 멈추기" : "새 블루투스 기기 찾기"
                        onClicked: controls.toggleBtDiscovery()
                    }
                    ToolField {
                        id: btNameFilter
                        objectName: "btPairedNameFilter"
                        theme: controls.theme
                        Layout.fillWidth: true
                        Layout.leftMargin: 12
                        Layout.rightMargin: 12
                        visible: !radioDrawer.isWifi && radioDrawer.radioOn && !!controls.btSummary
                            && (controls.btSummary.total > 1 || text.length > 0)
                        enabled: controls.btRowsEditable
                        label: qsTr("페어링된 블루투스 기기 이름 또는 주소 검색")
                        placeholderText: qsTr("기기 이름·주소 검색")
                        maximumLength: 120
                        Keys.onEscapePressed: event => {
                            if (inputMethodComposing || !text.length) { event.accepted = false; return; }
                            clear();
                            event.accepted = true;
                        }
                    }
                    ToolChoice {
                        id: btStateChoice
                        objectName: "btPairedStateFilter"
                        theme: controls.theme
                        Layout.fillWidth: true
                        Layout.leftMargin: 12
                        Layout.rightMargin: 12
                        visible: !radioDrawer.isWifi && radioDrawer.radioOn && !!controls.btSummary
                            && (controls.btSummary.total > 1 || radioDrawer.btStateFilter !== "")
                        enabled: controls.btRowsEditable && !btNameFilter.inputMethodComposing
                        label: qsTr("페어링된 블루투스 기기 연결 상태")
                        model: radioDrawer.btStateChoices
                        currentIndex: radioDrawer.btStateChoices.findIndex(option => option.id === radioDrawer.btStateFilter)
                        onModelChanged: currentIndex = Qt.binding(() => radioDrawer.btStateChoices.findIndex(option => option.id === radioDrawer.btStateFilter))
                        onActivated: index => {
                            if (enabled && index >= 0 && index < radioDrawer.btStateChoices.length)
                                radioDrawer.btStateFilter = radioDrawer.btStateChoices[index].id;
                            currentIndex = Qt.binding(() => radioDrawer.btStateChoices.findIndex(option => option.id === radioDrawer.btStateFilter));
                        }
                    }
                    ToolLabel {
                        objectName: "btPairedFilterEmpty"
                        theme: controls.theme
                        Layout.leftMargin: 12
                        Layout.rightMargin: 12
                        visible: !radioDrawer.isWifi && radioDrawer.radioOn
                            && (radioDrawer.btStateFilter !== "" || radioDrawer.btSearchActive)
                            && !!controls.btSummary && radioDrawer.shownBtRows.length === 0 && controls.btFresh
                        text: radioDrawer.btSearchActive ? qsTr("검색 조건에 맞는 기기가 없습니다. 검색어 또는 상태를 바꾸세요.")
                            : qsTr("이 상태의 기기가 없습니다. 다른 조건을 선택하세요.")
                    }
                    ToolLabel {
                        objectName: "btPairedSearchCount"
                        theme: controls.theme
                        Layout.leftMargin: 12
                        Layout.rightMargin: 12
                        visible: !radioDrawer.isWifi && radioDrawer.radioOn && radioDrawer.btSearchActive
                            && controls.btFresh && !!controls.btSummary && radioDrawer.shownBtRows.length > 0
                        text: visible ? qsTr("검색 결과 %1개 / %2개").arg(radioDrawer.shownBtRows.length).arg(controls.btSummary.total) : ""
                        Accessible.role: Accessible.AlertMessage
                    }
                    TouchButton {
                        objectName: "btPairedSearchClear"
                        theme: controls.theme
                        Layout.fillWidth: true
                        Layout.leftMargin: 12
                        Layout.rightMargin: 12
                        visible: !radioDrawer.isWifi && radioDrawer.radioOn && btNameFilter.visible && btNameFilter.text.length > 0
                        enabled: controls.btRowsEditable
                        text: qsTr("검색어 지우기")
                        onClicked: {
                            if (btNameFilter.inputMethodComposing) Qt.inputMethod.reset();
                            btNameFilter.forceActiveFocus(Qt.TabFocusReason);
                            btNameFilter.clear();
                        }
                    }
                    ToolLabel {
                        objectName: "btPairedStale"
                        theme: controls.theme
                        Layout.leftMargin: 12
                        Layout.rightMargin: 12
                        visible: !radioDrawer.isWifi && radioDrawer.radioOn && !controls.btFresh
                        text: qsTr("기기 상태를 다시 확인하는 중입니다.")
                    }
                    ColumnLayout {
                        objectName: "wifiSavedFilters"
                        Layout.fillWidth: true
                        Layout.leftMargin: 12
                        Layout.rightMargin: 12
                        visible: radioDrawer.isWifi && radioDrawer.radioOn && !!radioDrawer.entries
                            && (radioDrawer.savedWifiRows.length > 1 || savedWifiNameFilter.text !== "")
                        spacing: 6
                        ToolField {
                            id: savedWifiNameFilter
                            objectName: "wifiSavedNameFilter"
                            theme: controls.theme
                            label: qsTr("저장된 Wi-Fi 이름 검색")
                            placeholderText: qsTr("저장된 Wi-Fi 검색")
                            maximumLength: 256
                            onTextChanged: if (radioList) radioList.contentY = 0
                            Keys.onEscapePressed: event => {
                                if (inputMethodComposing || !text.length) { event.accepted = false; return; }
                                clear();
                                event.accepted = true;
                            }
                        }
                        ToolLabel {
                            objectName: "wifiSavedFilterCount"
                            theme: controls.theme
                            visible: savedWifiNameFilter.text.trim() !== ""
                            text: radioDrawer.shownSavedWifiRows.length
                                ? qsTr("저장된 Wi-Fi %1개 / %2개").arg(radioDrawer.shownSavedWifiRows.length).arg(radioDrawer.savedWifiRows.length)
                                : qsTr("조건에 맞는 저장된 Wi-Fi가 없습니다.")
                            Accessible.role: Accessible.AlertMessage
                        }
                        TouchButton {
                            objectName: "wifiSavedFilterReset"
                            theme: controls.theme
                            Layout.fillWidth: true
                            visible: savedWifiNameFilter.text.length > 0
                            text: qsTr("저장된 Wi-Fi 검색 지우기")
                            onClicked: {
                                savedWifiNameFilter.forceActiveFocus(Qt.TabFocusReason);
                                radioDrawer.resetSavedWifiFilter();
                            }
                        }
                    }
                    ColumnLayout {
                        objectName: "wifiNearbyFilters"
                        Layout.fillWidth: true
                        Layout.leftMargin: 12
                        Layout.rightMargin: 12
                        visible: radioDrawer.isWifi && radioDrawer.radioOn && radioDrawer.nearbyOpen
                            && radioDrawer.nearbyRows.length > 0
                        spacing: 6
                        ToolField {
                            id: wifiNameFilter
                            objectName: "wifiNearbyNameFilter"
                            theme: controls.theme
                            label: qsTr("주변 Wi-Fi 이름 검색")
                            placeholderText: qsTr("Wi-Fi 이름 검색")
                            maximumLength: 120
                            enabled: radioDrawer.nearbyFilterEditable
                            Keys.onEscapePressed: event => {
                                if (inputMethodComposing || !text.length) { event.accepted = false; return; }
                                clear();
                                event.accepted = true;
                            }
                        }
                        ToolChoice {
                            objectName: "wifiNearbyBandFilter"
                            theme: controls.theme
                            label: qsTr("검색된 Wi-Fi 주파수 대역")
                            visible: radioDrawer.nearbyBands.length > 0
                            enabled: radioDrawer.nearbyFilterEditable && !wifiNameFilter.inputMethodComposing
                            model: radioDrawer.nearbyBandChoices
                            currentIndex: radioDrawer.nearbyBandChoices.findIndex(option => option.id === radioDrawer.nearbyBand)
                            onModelChanged: currentIndex = Qt.binding(() => radioDrawer.nearbyBandChoices.findIndex(option => option.id === radioDrawer.nearbyBand))
                            onActivated: index => {
                                if (index >= 0 && index < radioDrawer.nearbyBandChoices.length)
                                    radioDrawer.nearbyBand = radioDrawer.nearbyBandChoices[index].id;
                                currentIndex = Qt.binding(() => radioDrawer.nearbyBandChoices.findIndex(option => option.id === radioDrawer.nearbyBand));
                            }
                        }
                        ToolLabel {
                            objectName: "wifiNearbyFilterCount"
                            theme: controls.theme
                            visible: radioDrawer.nearbyBand !== "" || wifiNameFilter.text.trim() !== ""
                            text: radioDrawer.shownNearbyRows.length
                                ? qsTr("검색 결과 %1개 / %2개").arg(radioDrawer.shownNearbyRows.length).arg(radioDrawer.nearbyRows.length)
                                : qsTr("조건에 맞는 주변 Wi-Fi가 없습니다.")
                            Accessible.role: Accessible.AlertMessage
                        }
                        ToolLabel {
                            theme: controls.theme
                            visible: radioDrawer.nearbyBand !== ""
                            text: qsTr("검색된 대표 접속점의 대역입니다. 저장된 Wi-Fi는 연결 대역이 달라질 수 있습니다.")
                        }
                        TouchButton {
                            objectName: "wifiNearbyFilterReset"
                            theme: controls.theme
                            Layout.fillWidth: true
                            visible: radioDrawer.nearbyBand !== "" || wifiNameFilter.text.length > 0
                            enabled: radioDrawer.nearbyFilterEditable
                            text: qsTr("필터 초기화")
                            onClicked: {
                                wifiNameFilter.forceActiveFocus(Qt.TabFocusReason);
                                radioDrawer.resetNearbyFilter();
                            }
                        }
                    }
                    Flickable {
                        id: radioList
                        objectName: "radioDrawerList"
                        // As for the sheet: the list is all rows, so only a resting press holds it.
                        readonly property int interactionLocks: radioHold.count
                        readonly property bool holdLocked: radioHold.locked
                        property bool focusRevealPending: false
                        function acquireScrollLock(immediate) { return radioHold.acquire(immediate); }
                        function releaseScrollLock(token) { radioHold.release(token); }
                        onInteractionLocksChanged: {
                            if (interactionLocks !== 0 || !focusRevealPending) return;
                            focusRevealPending = false;
                            if (radioHold.presentationActive) revealFocus();
                        }
                        ScrollContactLock {
                            id: radioHold
                            presentationActive: radioList.visible && radioList.enabled && !!radioList.Window.window
                                && radioList.Window.visibility !== Window.Hidden && radioList.Window.visibility !== Window.Minimized
                            dragging: radioList.dragging
                            onLockStarted: radioList.cancelFlick()
                        }
                        Connections {
                            target: radioList.Window.window
                            function onActiveChanged() {
                                if (!radioList.Window.window || !radioList.Window.window.active) {
                                    radioList.focusRevealPending = false;
                                    radioHold.reset();
                                }
                            }
                        }
                        onVisibleChanged: if (!visible) focusRevealPending = false
                        onEnabledChanged: if (!enabled) focusRevealPending = false
                        onDraggingChanged: if (dragging) focusRevealPending = false
                        Layout.fillWidth: true
                        implicitHeight: Math.min(contentHeight, 240)
                        contentWidth: width
                        contentHeight: radioRows.implicitHeight
                        interactive: contentHeight > height && !holdLocked
                        flickableDirection: Flickable.VerticalFlick
                        boundsBehavior: Flickable.StopAtBounds
                        clip: true
                        ScrollIndicator.vertical: ScrollIndicator {}
                        function revealFocus() {
                                const focused = controls.Window.window?.activeFocusItem;
                                if (!focused) return;
                                let ancestor = focused.parent;
                                while (ancestor && ancestor !== radioRows) ancestor = ancestor.parent;
                                if (!ancestor) return;
                                if (interactionLocks > 0) { focusRevealPending = true; return; }
                                const pos = focused.mapToItem(radioRows, 0, 0);
                                if (pos.y < radioList.contentY) radioList.contentY = Math.max(0, pos.y);
                                else if (pos.y + focused.height > radioList.contentY + radioList.height)
                                    radioList.contentY = Math.min(Math.max(0, radioList.contentHeight - radioList.height),
                                                                  pos.y + focused.height - radioList.height);
                        }
                        Connections {
                            target: controls.Window.window
                            function onActiveFocusItemChanged() { radioList.revealFocus(); }
                        }
                        ColumnLayout {
                            id: radioRows
                            width: radioList.width
                            spacing: 0
                            Repeater {
                                model: (radioDrawer.expanded || radioDrawer.rowsBuilt) && radioDrawer.radioOn
                                    ? (radioDrawer.isWifi ? radioDrawer.shownSavedWifiRows : radioDrawer.shownBtRows) : []
                                RowLayout {
                                    id: entryRow
                                    required property var modelData
                                    Layout.fillWidth: true
                                    spacing: 0
                                DrawerRow {
                                    readonly property var modelData: entryRow.modelData
                                    objectName: radioDrawer.isWifi ? "wifiProfile_" + modelData.name : "btDevice_" + modelData.address
                                    text: modelData.name || modelData.address
                                    readonly property bool connecting: radioDrawer.isWifi && !current
                                        && controls.wifiConnecting !== "" && controls.wifiConnecting === modelData.name
                                    current: radioDrawer.isWifi ? modelData.active === true : controls.btFresh && modelData.connected === true
                                    status: !radioDrawer.isWifi && !controls.btFresh ? qsTr("확인 중")
                                        : current ? "연결됨" : connecting ? "연결 중…" : radioDrawer.isWifi ? "" : "연결"
                                    readonly property var batteryPercent: radioDrawer.isWifi || !controls.btFresh ? null : Standalone.bluetoothBatteryPercent(modelData)
                                    readonly property string deviceKind: radioDrawer.isWifi || !controls.btFresh ? "" : Standalone.btPairedKind(modelData)
                                    readonly property bool duplicateName: !radioDrawer.isWifi && Standalone.btPairedDuplicateName(controls.btPaired,modelData,controls.btNameIndex)
                                    symbol: deviceKind ? Standalone.btKindSymbol(deviceKind) : ""
                                    wrapDetail: duplicateName
                                    detail: [deviceKind ? Standalone.btKindLabel(deviceKind) : "",
                                        batteryPercent === null ? "" : qsTr("배터리 %1%").arg(batteryPercent),
                                        duplicateName ? modelData.address : ""].filter(Boolean).join(" · ")
                                    label: radioDrawer.isWifi ? text : (current ? qsTr("%1 연결 해제") : qsTr("%1 연결"))
                                        .arg(text) + (duplicateName ? " · " + modelData.address : "")
                                    enabled: radioDrawer.isWifi
                                        ? !savedWifiNameFilter.inputMethodComposing
                                            && controls.stateModel.deviceState?.mutationBusy !== true
                                            && controls.stateModel.deviceState?.stale !== true
                                        : controls.btRowsEditable
                                    property var pressedBtTarget: null
                                    property var pressedWifiTarget: null
                                    onPressed: {
                                        if (radioDrawer.isWifi) pressedWifiTarget = modelData;
                                        else pressedBtTarget = modelData;
                                    }
                                    onCanceled: { pressedBtTarget = null; pressedWifiTarget = null; }
                                    onClicked: {
                                        if (radioDrawer.isWifi) {
                                            const target = pressedWifiTarget || modelData;
                                            pressedWifiTarget = null;
                                            if (target.name === modelData.name) controls.connectSavedWifi(target);
                                        } else {
                                            const target = pressedBtTarget || modelData;
                                            pressedBtTarget = null;
                                            if (radioDrawer.btSearchActive) {
                                                controls.focusControl("bluetoothSettings");
                                            } else if (radioDrawer.btStateFilter !== "") {
                                                btStateChoice.forceActiveFocus(Qt.TabFocusReason);
                                            }
                                            controls.changePairedBt(target);
                                        }
                                    }
                                }
                                ActionButton {
                                    readonly property string targetId: typeof entryRow.modelData.disconnectId === "string"
                                        ? entryRow.modelData.disconnectId : ""
                                    objectName: "wifiDisconnect_" + targetId
                                    visible: radioDrawer.isWifi && controls.stateModel.standaloneMode === true
                                        && controls.wifiState === "connected" && entryRow.modelData.active === true
                                        && /^[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}@[1-9][0-9]{0,19}$/.test(targetId)
                                    enabled: visible && radioDrawer.expanded && controls.wifiConnecting === ""
                                        && controls.nearbyJoining === "" && !nearbyScan.running
                                        && controls.stateModel.deviceState?.mutationBusy !== true
                                        && controls.stateModel.deviceState?.stale !== true
                                    plain: true
                                    text: controls.stateModel.wifiDisconnecting === targetId ? "해제 중…" : "연결 해제"
                                    label: entryRow.modelData.name + " Wi-Fi 연결 해제"
                                    Layout.minimumWidth: implicitWidth
                                    property string pressedDisconnectId: ""
                                    onPressed: pressedDisconnectId = targetId
                                    onCanceled: pressedDisconnectId = ""
                                    onClicked: {
                                        const expectedId = pressedDisconnectId || targetId;
                                        pressedDisconnectId = "";
                                        if (!enabled || expectedId !== targetId || savedWifiNameFilter.inputMethodComposing
                                                || !radioDrawer.shownSavedWifiRows.some(row => row.active === true
                                                && row.disconnectId === expectedId)) return;
                                        // The active row can disappear as soon as the state is published.
                                        controls.focusControl("wifiSettings");
                                        controls.stateModel.runAction("wifi-disconnect", targetId);
                                    }
                                }
                                ActionButton {
                                    objectName: "btForget_" + entryRow.modelData.address
                                    visible: controls.btPairingShown
                                    enabled: controls.btRowsEditable
                                    plain: true
                                    symbol: "dismiss"
                                    text: ""
                                    label: (entryRow.modelData.name || entryRow.modelData.address) + " 기기 지우기"
                                    Layout.preferredWidth: 48
                                    onClicked: controls.askForgetBtDevice(entryRow.modelData)
                                }
                                }
                            }
                            DrawerMessage {
                                visible: radioDrawer.isWifi && radioDrawer.nearbyOpen && radioDrawer.nearbyRows.length > 0
                                text: "주변 Wi-Fi"
                                Accessible.role: Accessible.Heading
                            }
                            Repeater {
                                model: radioDrawer.isWifi && radioDrawer.radioOn && radioDrawer.nearbyOpen ? radioDrawer.shownNearbyRows : []
                                DrawerRow {
                                    id: nearbyRow
                                    required property var modelData
                                    // Standalone: personal networks ask for a password here;
                                    // other security is named, not offered.
                                    readonly property string security: controls.nearbySecurity(modelData)
                                    readonly property bool inlineJoin: !modelData.open && controls.secureJoinReady
                                    readonly property bool unsupported: inlineJoin && (security === "enterprise" || security === "other")
                                    readonly property bool ambiguousSaved: inlineJoin && controls.ambiguousSavedWifi(modelData)
                                    readonly property string kindText: modelData.open ? "암호 없음"
                                        : !inlineJoin ? "보안 설정"
                                        : ambiguousSaved ? "보안 방식 확인 필요"
                                        : unsupported ? "지원하지 않는 보안"
                                        : controls.savedWifi(modelData.name) ? "저장됨" : "암호 필요"
                                    objectName: "wifiNearby_" + modelData.bssid
                                    text: modelData.name
                                    label: modelData.name + (modelData.active ? " 연결됨" : modelData.open ? " 암호 없는 Wi-Fi 연결"
                                        : !inlineJoin ? " 보안 설정 열기" : ambiguousSaved ? " 저장된 네트워크 목록에서 선택 필요"
                                        : unsupported ? " 지원하지 않는 보안 방식"
                                        : controls.savedWifi(modelData.name) ? " 저장된 Wi-Fi 연결" : " 암호 입력")
                                    readonly property string band: Standalone.nearbyWifiBand(modelData)
                                    detail: band ? band + " GHz" : ""
                                    current: modelData.active
                                    enabled: !current && !nearbyScan.running && !wifiNameFilter.inputMethodComposing && controls.nearbyJoining === "" && controls.wifiConnecting === ""
                                        && (modelData.open || radioDrawer.moduleReady || inlineJoin)
                                    navigation: !modelData.open && radioDrawer.moduleReady && !current && !inlineJoin
                                    status: current ? "연결됨" : controls.nearbyJoining === modelData.bssid ? "연결 중…"
                                        : kindText + " · " + modelData.signal + "%"
                                    onClicked: controls.joinNearbyWifi(modelData, nearbyRow)
                                }
                            }
                            DrawerRow {
                                id: hiddenJoinEntry
                                objectName: "wifiHiddenJoin"
                                visible: radioDrawer.isWifi && radioDrawer.radioOn && radioDrawer.nearbyOpen
                                    && controls.hiddenJoinReady && !nearbyScan.running
                                enabled: !controls.hiddenJoinOpen && controls.nearbyJoining === "" && controls.wifiConnecting === ""
                                    && !wifiNameFilter.inputMethodComposing
                                text: "숨겨진 네트워크에 연결"
                                status: controls.nearbyJoining === "hidden" ? "연결 중…" : ""
                                label: "이름이 보이지 않는 숨겨진 Wi-Fi 네트워크에 연결"
                                onClicked: controls.openHiddenJoin(hiddenJoinEntry)
                            }
                            DrawerMessage {
                                objectName: "btNearbyHeading"
                                visible: controls.btPairingShown && radioDrawer.btNearbyOpen
                                text: controls.btPairing && controls.btPairing.nearby.length > 0 ? "주변 기기"
                                    : controls.btPairing && controls.btPairing.discovering ? "주변 기기를 찾는 중…"
                                    : controls.btPairing ? "새 기기를 찾지 못했습니다. 기기를 페어링 모드로 두고 다시 찾아 보세요." : ""
                                wrapMode: Text.Wrap
                                elide: Text.ElideNone
                                Layout.preferredHeight: Math.max(48, implicitHeight)
                                Accessible.role: Accessible.Heading
                            }
                            Repeater {
                                model: controls.btPairingShown && radioDrawer.btNearbyOpen && controls.btPairing ? controls.btPairing.nearby : []
                                DrawerRow {
                                    required property var modelData
                                    objectName: "btNearby_" + modelData.address
                                    symbol: Standalone.btKindSymbol(modelData.kind)
                                    text: modelData.name
                                    readonly property bool pairing: !!controls.btSession && controls.btSession.address === modelData.address
                                    enabled: !controls.btSession
                                    status: pairing ? "페어링 중…" : Standalone.btNearbyStatus(modelData)
                                    label: modelData.name + " 페어링"
                                    onClicked: controls.pairBtDevice(modelData)
                                }
                            }
                        }
                    }
                    ColumnLayout {
                        id: secureJoinForm
                        objectName: "wifiSecureJoinForm"
                        visible: radioDrawer.isWifi && radioDrawer.nearbyOpen && controls.secureJoinTarget !== null
                        Layout.fillWidth: true
                        Layout.leftMargin: 12
                        Layout.rightMargin: 12
                        Layout.topMargin: 4
                        Layout.bottomMargin: 6
                        spacing: 6
                        // Escape from the field or a button closes the form, never the sheet.
                        Keys.onEscapePressed: event => { event.accepted = true; controls.cancelSecureJoin(); }
                        Text {
                            objectName: "wifiSecureJoinTitle"
                            Layout.fillWidth: true
                            text: controls.secureJoinTarget ? "‘" + controls.secureJoinTarget.name + "’ 암호" : ""
                            textFormat: Text.PlainText
                            wrapMode: Text.Wrap
                            font.family: controls.theme.fontFamily
                            font.variableAxes: controls.theme.fontAxes(Font.DemiBold)
                            font.pixelSize: controls.theme.typeScale.control
                            color: controls.theme.ink
                            Accessible.role: Accessible.Heading
                            Accessible.name: text
                        }
                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 6
                            ToolField {
                                id: securePassword
                                objectName: "wifiSecurePassword"
                                theme: controls.theme
                                label: (controls.secureJoinTarget ? controls.secureJoinTarget.name + " " : "") + "Wi-Fi 암호"
                                placeholderText: "Wi-Fi 암호"
                                echoMode: controls.securePasswordVisible ? TextInput.Normal : TextInput.Password
                                inputMethodHints: Qt.ImhSensitiveData | Qt.ImhNoPredictiveText | Qt.ImhNoAutoUppercase
                                    | (controls.securePasswordVisible ? 0 : Qt.ImhHiddenText)
                                enabled: controls.nearbyJoining === ""
                                Accessible.description: controls.secureJoinError || "8자 이상"
                                onTextEdited: controls.secureJoinError = ""
                                Keys.onReturnPressed: event => { event.accepted = true; controls.submitSecureJoin(); }
                                Keys.onEnterPressed: event => { event.accepted = true; controls.submitSecureJoin(); }
                            }
                            TouchButton {
                                objectName: "wifiSecurePasswordToggle"
                                theme: controls.theme
                                plain: true
                                baseHeight: 52
                                text: controls.securePasswordVisible ? "숨김" : "보기"
                                label: controls.securePasswordVisible ? "암호 숨기기" : "암호 보기"
                                onClicked: controls.securePasswordVisible = !controls.securePasswordVisible
                            }
                        }
                        Text {
                            objectName: "wifiSecureJoinError"
                            visible: text !== ""
                            Layout.fillWidth: true
                            text: controls.secureJoinError
                            textFormat: Text.PlainText
                            wrapMode: Text.Wrap
                            font.family: controls.theme.fontFamily
                            font.variableAxes: controls.theme.fontAxes(Font.Normal)
                            font.pixelSize: controls.theme.typeScale.caption
                            color: controls.theme.berry
                            Accessible.role: Accessible.AlertMessage
                            Accessible.name: text
                        }
                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 6
                            TouchButton {
                                objectName: "wifiSecureJoinCancel"
                                theme: controls.theme
                                Layout.fillWidth: true
                                Layout.preferredWidth: 1
                                baseHeight: 48
                                plain: true
                                text: "취소"
                                label: "Wi-Fi 암호 입력 취소"
                                enabled: controls.nearbyJoining === ""
                                onClicked: controls.cancelSecureJoin()
                            }
                            TouchButton {
                                objectName: "wifiSecureJoinSubmit"
                                theme: controls.theme
                                Layout.fillWidth: true
                                Layout.preferredWidth: 1
                                baseHeight: 48
                                accent: true
                                text: controls.nearbyJoining !== "" ? "연결 중…" : "연결"
                                label: (controls.secureJoinTarget ? controls.secureJoinTarget.name + " " : "") + "Wi-Fi에 연결"
                                enabled: controls.nearbyJoining === "" && securePassword.text !== ""
                                onClicked: controls.submitSecureJoin()
                            }
                        }
                    }
                    ColumnLayout {
                        id: hiddenJoinForm
                        objectName: "wifiHiddenJoinForm"
                        visible: radioDrawer.isWifi && radioDrawer.nearbyOpen && controls.hiddenJoinOpen
                        Layout.fillWidth: true
                        Layout.leftMargin: 12
                        Layout.rightMargin: 12
                        Layout.topMargin: 4
                        Layout.bottomMargin: 6
                        spacing: 6
                        // Escape from a field or a button closes the form, never the sheet.
                        Keys.onEscapePressed: event => { event.accepted = true; controls.cancelHiddenJoin(); }
                        Text {
                            objectName: "wifiHiddenJoinTitle"
                            Layout.fillWidth: true
                            text: "숨겨진 네트워크에 연결"
                            textFormat: Text.PlainText
                            wrapMode: Text.Wrap
                            font.family: controls.theme.fontFamily
                            font.variableAxes: controls.theme.fontAxes(Font.DemiBold)
                            font.pixelSize: controls.theme.typeScale.control
                            color: controls.theme.ink
                            Accessible.role: Accessible.Heading
                            Accessible.name: text
                        }
                        ToolField {
                            id: hiddenName
                            objectName: "wifiHiddenName"
                            theme: controls.theme
                            Layout.fillWidth: true
                            label: "숨겨진 Wi-Fi 네트워크 이름(SSID)"
                            placeholderText: "네트워크 이름"
                            maximumLength: 32
                            inputMethodHints: Qt.ImhNoPredictiveText | Qt.ImhNoAutoUppercase
                            enabled: controls.nearbyJoining === ""
                            Accessible.description: controls.hiddenJoinError || "대소문자와 띄어쓰기까지 정확히 입력"
                            onTextEdited: controls.hiddenJoinError = ""
                            Keys.onReturnPressed: event => { event.accepted = true; controls.submitHiddenJoin(); }
                            Keys.onEnterPressed: event => { event.accepted = true; controls.submitHiddenJoin(); }
                        }
                        Segmented {
                            objectName: "wifiHiddenSecurity"
                            theme: controls.theme
                            Layout.fillWidth: true
                            label: "숨겨진 Wi-Fi 보안 방식"
                            options: controls.hiddenSecurityOptions
                            current: controls.hiddenJoinSecurity
                            enabled: controls.nearbyJoining === ""
                            onChosen: value => controls.chooseHiddenSecurity(value)
                        }
                        Text {
                            objectName: "wifiHiddenSecurityHint"
                            Layout.fillWidth: true
                            text: controls.hiddenJoinSecurity === "open" ? "암호 없이 연결합니다. 다음에 자동으로 연결하지 않습니다."
                                : controls.hiddenJoinSecurity === "wpa3" ? "WPA3(SAE)만 쓰는 네트워크입니다. 회사·학교용(802.1X)은 지원하지 않습니다."
                                : "WPA·WPA2·WPA3 개인용 암호입니다. 회사·학교용(802.1X)은 지원하지 않습니다."
                            textFormat: Text.PlainText
                            wrapMode: Text.Wrap
                            font.family: controls.theme.fontFamily
                            font.variableAxes: controls.theme.fontAxes(Font.Normal)
                            font.pixelSize: controls.theme.typeScale.caption
                            color: controls.theme.secondary
                            Accessible.role: Accessible.StaticText
                            Accessible.name: text
                        }
                        RowLayout {
                            Layout.fillWidth: true
                            visible: controls.hiddenJoinSecurity !== "open"
                            spacing: 6
                            ToolField {
                                id: hiddenPassword
                                objectName: "wifiHiddenPassword"
                                theme: controls.theme
                                label: "숨겨진 Wi-Fi 암호"
                                placeholderText: "Wi-Fi 암호"
                                echoMode: controls.hiddenPasswordVisible ? TextInput.Normal : TextInput.Password
                                inputMethodHints: Qt.ImhSensitiveData | Qt.ImhNoPredictiveText | Qt.ImhNoAutoUppercase
                                    | (controls.hiddenPasswordVisible ? 0 : Qt.ImhHiddenText)
                                enabled: controls.nearbyJoining === ""
                                Accessible.description: controls.hiddenJoinError || "8자 이상"
                                onTextEdited: controls.hiddenJoinError = ""
                                Keys.onReturnPressed: event => { event.accepted = true; controls.submitHiddenJoin(); }
                                Keys.onEnterPressed: event => { event.accepted = true; controls.submitHiddenJoin(); }
                            }
                            TouchButton {
                                objectName: "wifiHiddenPasswordToggle"
                                theme: controls.theme
                                plain: true
                                baseHeight: 52
                                text: controls.hiddenPasswordVisible ? "숨김" : "보기"
                                label: controls.hiddenPasswordVisible ? "암호 숨기기" : "암호 보기"
                                onClicked: controls.hiddenPasswordVisible = !controls.hiddenPasswordVisible
                            }
                        }
                        Text {
                            objectName: "wifiHiddenJoinError"
                            visible: text !== ""
                            Layout.fillWidth: true
                            text: controls.hiddenJoinError
                            textFormat: Text.PlainText
                            wrapMode: Text.Wrap
                            font.family: controls.theme.fontFamily
                            font.variableAxes: controls.theme.fontAxes(Font.Normal)
                            font.pixelSize: controls.theme.typeScale.caption
                            color: controls.theme.berry
                            Accessible.role: Accessible.AlertMessage
                            Accessible.name: text
                        }
                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 6
                            TouchButton {
                                objectName: "wifiHiddenJoinCancel"
                                theme: controls.theme
                                Layout.fillWidth: true
                                Layout.preferredWidth: 1
                                baseHeight: 48
                                plain: true
                                text: "취소"
                                label: "숨겨진 네트워크 연결 취소"
                                enabled: controls.nearbyJoining === ""
                                onClicked: controls.cancelHiddenJoin()
                            }
                            TouchButton {
                                objectName: "wifiHiddenJoinSubmit"
                                theme: controls.theme
                                Layout.fillWidth: true
                                Layout.preferredWidth: 1
                                baseHeight: 48
                                accent: true
                                text: controls.nearbyJoining === "hidden" ? "연결 중…" : "연결"
                                label: "숨겨진 네트워크에 연결"
                                enabled: controls.nearbyJoining === "" && hiddenName.text !== ""
                                    && (controls.hiddenJoinSecurity === "open" || hiddenPassword.text !== "")
                                onClicked: controls.submitHiddenJoin()
                            }
                        }
                    }
                    Text {
                        objectName: "wifiNearbyMessage"
                        visible: radioDrawer.isWifi && radioDrawer.nearbyOpen && radioDrawer.nearbyMessage !== ""
                        Layout.fillWidth: true
                        leftPadding: 12
                        rightPadding: 12
                        topPadding: 6
                        bottomPadding: 6
                        text: radioDrawer.nearbyMessage
                        textFormat: Text.PlainText
                        wrapMode: Text.Wrap
                        font.family: controls.theme.fontFamily
                        font.variableAxes: controls.theme.fontAxes(Font.Normal)
                        font.pixelSize: controls.theme.typeScale.caption
                        color: controls.theme.secondary
                        Accessible.role: Accessible.StaticText
                    }
                    // One pairing step at a time; the number is never typed here.
                    Rectangle {
                        objectName: "btPairingPrompt"
                        visible: controls.btPairingShown && !!controls.btSession
                        Layout.fillWidth: true
                        implicitHeight: promptColumn.implicitHeight + 24
                        radius: Math.min(controls.cardRadius, width / 2, height / 2)
                        color: controls.theme.card
                        Accessible.role: Accessible.AlertMessage
                        Accessible.name: promptText.text + (passkeyText.visible ? " " + passkeyText.text.split("").join(" ") : "")
                        ColumnLayout {
                            id: promptColumn
                            anchors.left: parent.left
                            anchors.right: parent.right
                            anchors.top: parent.top
                            anchors.margins: 12
                            spacing: 8
                            Text {
                                id: promptText
                                objectName: "btPairingStep"
                                Layout.fillWidth: true
                                text: Standalone.btPairingMessage(controls.btPairing)
                                textFormat: Text.PlainText
                                wrapMode: Text.Wrap
                                color: controls.theme.ink
                                font.family: controls.theme.fontFamily
                                font.variableAxes: controls.theme.fontAxes(Font.Normal)
                                font.pixelSize: controls.theme.typeScale.control
                            }
                            Text {
                                id: passkeyText
                                objectName: "btPairingPasskey"
                                visible: !!controls.btSession && controls.btSession.passkey !== ""
                                Layout.fillWidth: true
                                horizontalAlignment: Text.AlignHCenter
                                text: controls.btSession ? controls.btSession.passkey : ""
                                textFormat: Text.PlainText
                                color: controls.theme.ink
                                font.family: controls.theme.fontFamily
                                font.variableAxes: controls.theme.fontAxes(Font.Bold)
                                font.weight: Font.Bold
                                font.pixelSize: controls.theme.typeScale.section || Math.round(controls.theme.typeScale.control * 1.6)
                                font.letterSpacing: 4
                                Accessible.ignored: true
                            }
                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 8
                                visible: !!controls.btSession && controls.btSession.phase !== "connecting"
                                TouchButton {
                                    id: btPairingReject
                                    objectName: "btPairingReject"
                                    theme: controls.theme
                                    Layout.fillWidth: true
                                    Layout.preferredWidth: 1
                                    baseHeight: 48
                                    plain: true
                                    text: "취소"
                                    label: "블루투스 페어링 취소"
                                    onClicked: controls.btSession && controls.btSession.phase === "confirm"
                                        ? controls.btAction("confirm", false) : controls.btAction("cancel")
                                }
                                TouchButton {
                                    objectName: "btPairingAccept"
                                    visible: !!controls.btSession && controls.btSession.phase === "confirm"
                                    theme: controls.theme
                                    Layout.fillWidth: true
                                    Layout.preferredWidth: 1
                                    baseHeight: 48
                                    strong: true
                                    text: "같은 숫자예요"
                                    label: "두 기기의 숫자가 같음, 페어링 확인"
                                    onClicked: controls.btAction("confirm", true)
                                }
                            }
                        }
                    }
                    Rectangle {
                        objectName: "btForgetConfirm"
                        visible: controls.btPairingShown && controls.btForgetAddress !== "" && !controls.btSession
                        Layout.fillWidth: true
                        implicitHeight: forgetColumn.implicitHeight + 24
                        radius: Math.min(controls.cardRadius, width / 2, height / 2)
                        color: controls.theme.card
                        Accessible.role: Accessible.AlertMessage
                        Accessible.name: forgetText.text
                        ColumnLayout {
                            id: forgetColumn
                            anchors.left: parent.left
                            anchors.right: parent.right
                            anchors.top: parent.top
                            anchors.margins: 12
                            spacing: 8
                            Text {
                                id: forgetText
                                Layout.fillWidth: true
                                text: "‘" + controls.btForgetName + "’ 기기를 지울까요? 다시 쓰려면 새로 페어링해야 합니다."
                                textFormat: Text.PlainText
                                wrapMode: Text.Wrap
                                color: controls.theme.ink
                                font.family: controls.theme.fontFamily
                                font.variableAxes: controls.theme.fontAxes(Font.Normal)
                                font.pixelSize: controls.theme.typeScale.control
                            }
                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 8
                                TouchButton {
                                    id: btForgetCancel
                                    objectName: "btForgetCancel"
                                    theme: controls.theme
                                    Layout.fillWidth: true
                                    Layout.preferredWidth: 1
                                    baseHeight: 48
                                    plain: true
                                    text: "취소"
                                    label: "기기 지우기 취소"
                                    onClicked: controls.btForgetAddress = ""
                                }
                                TouchButton {
                                    objectName: "btForgetAccept"
                                    theme: controls.theme
                                    Layout.fillWidth: true
                                    Layout.preferredWidth: 1
                                    baseHeight: 48
                                    strong: true
                                    text: "기기 지우기"
                                    label: controls.btForgetName + " 기기 지우기 확인"
                                    onClicked: controls.forgetBtDevice()
                                }
                            }
                        }
                    }
                    Text {
                        objectName: "btPairingMessage"
                        readonly property string resultText: radioDrawer.btNearbyOpen && controls.btPairing && !controls.btSession
                            ? Standalone.btPairingMessage(controls.btPairing) : ""
                        visible: controls.btPairingShown && text !== ""
                        Layout.fillWidth: true
                        leftPadding: 12
                        rightPadding: 12
                        topPadding: 6
                        bottomPadding: 6
                        text: controls.btPairingNotice || resultText
                        textFormat: Text.PlainText
                        wrapMode: Text.Wrap
                        font.family: controls.theme.fontFamily
                        font.variableAxes: controls.theme.fontAxes(Font.Normal)
                        font.pixelSize: controls.theme.typeScale.caption
                        color: controls.theme.secondary
                        Accessible.role: Accessible.StaticText
                        Accessible.name: text
                    }
                    // Share this connection over Wi-Fi; shown only with the standalone daemon.
                    HotspotCard {
                        theme: controls.theme
                        active: radioDrawer.expanded && radioDrawer.isWifi && radioDrawer.radioOn
                    }
                    DrawerRow {
                        objectName: "radioDrawerSettings"
                        visible: radioDrawer.moduleReady
                        text: radioDrawer.isWifi ? "인터넷 설정 열기" : "블루투스 설정 열기"
                        navigation: true
                        onClicked: controls.openModule(radioDrawer.module)
                    }
                    // Without a network settings screen here, say where to go
                    // instead of showing a missing link.
                    Text {
                        objectName: "radioDrawerSettingsHint"
                        visible: radioDrawer.isWifi && !radioDrawer.moduleReady
                        Layout.fillWidth: true
                        leftPadding: 12
                        rightPadding: 12
                        topPadding: 6
                        bottomPadding: 6
                        text: "이 기기에서는 인터넷 설정 화면을 열 수 없습니다. 새 Wi-Fi는 기기 설정에서 추가하세요."
                        textFormat: Text.PlainText
                        wrapMode: Text.Wrap
                        font.family: controls.theme.fontFamily
                        font.variableAxes: controls.theme.fontAxes(Font.Normal)
                        font.pixelSize: controls.theme.typeScale.caption
                        color: controls.theme.secondary
                    }
                    // The tile opens this list while Wi-Fi is on but not joined, so the
                    // radio can still be switched off from here.
                    DrawerRow {
                        objectName: "wifiDrawerTurnOff"
                        visible: radioDrawer.isWifi && (controls.wifiState === "disconnected" || controls.wifiOffline)
                        text: "Wi-Fi 끄기"
                        onClicked: controls.stateModel.runAction("wifi", "off")
                    }
                }
            }

            // Saved VPN and WireGuard profiles from NetworkManager. Shown only
            // where the standalone daemon reads them and at least one exists.
            // A tap sends one request for the row as it was pressed; nothing
            // queues or retries, and secrets stay with the session's agent.
            AcrylicSection {
                id: vpnCard
                objectName: "vpnCard"
                readonly property var profiles: controls.stateModel.standaloneMode === true && controls.stateModel.vpnReady === true
                    && !!controls.device && Array.isArray(controls.device.vpnProfiles) ? controls.device.vpnProfiles : []
                visible: !controls.compact && controls.network && profiles.length > 0
                property string pendingUuid: ""
                property string pendingVerb: ""
                property string failedUuid: ""
                property string message: ""
                readonly property bool editable: pendingUuid === ""
                    && controls.stateModel.deviceState?.mutationBusy !== true
                    && controls.stateModel.deviceState?.stale !== true
                function statusText(row) {
                    if (row.uuid === pendingUuid && pendingVerb === "vpn-disconnect") return "연결 끊는 중…";
                    if (row.state === "active") return "연결됨";
                    if (row.state === "activating" || row.uuid === pendingUuid) return "연결 중…";
                    if (row.state === "deactivating") return "연결 끊는 중…";
                    return row.uuid === failedUuid ? "실패" : "";
                }
                function toggle(candidate) {
                    if (!editable) return false;
                    const target = Standalone.vpnTarget(profiles, candidate);
                    const verb = Standalone.vpnVerb(target);
                    if (!target || verb === "") return false;
                    pendingUuid = target.uuid;
                    pendingVerb = verb;
                    failedUuid = "";
                    message = "";
                    vpnDeadline.restart();
                    if (controls.stateModel.runAction(verb, target.uuid) === false) {
                        pendingUuid = "";
                        pendingVerb = "";
                        vpnDeadline.stop();
                        message = controls.stateModel.actionMessage || "VPN 요청을 보내지 못했습니다. 다시 시도하세요.";
                        return false;
                    }
                    return true;
                }
                onVisibleChanged: if (!visible) { pendingUuid = ""; pendingVerb = ""; failedUuid = ""; message = ""; vpnDeadline.stop(); }
                Connections {
                    target: controls.stateModel
                    ignoreUnknownSignals: true
                    function onVpnActionFinished(verb, ok, error, message) {
                        if (vpnCard.pendingUuid === "" || verb !== vpnCard.pendingVerb) return;
                        if (!ok && verb === "vpn-connect") vpnCard.failedUuid = vpnCard.pendingUuid;
                        vpnCard.pendingUuid = "";
                        vpnCard.pendingVerb = "";
                        vpnDeadline.stop();
                        vpnCard.message = ok ? "" : message || Standalone.vpnResultMessage(verb, error);
                    }
                }
                // The daemon answers within 45 s; this only frees a lost reply.
                Timer {
                    id: vpnDeadline
                    interval: 70000
                    onTriggered: {
                        vpnCard.pendingUuid = "";
                        vpnCard.pendingVerb = "";
                        vpnCard.message = "VPN 응답을 받지 못했습니다. 목록에서 상태를 확인하세요.";
                    }
                }
                Text {
                    Layout.fillWidth: true
                    leftPadding: 12
                    rightPadding: 12
                    topPadding: 4
                    text: "VPN"
                    textFormat: Text.PlainText
                    font.family: controls.theme.fontFamily
                    font.variableAxes: controls.theme.fontAxes(Font.DemiBold)
                    font.pixelSize: controls.theme.typeScale.caption
                    color: controls.theme.secondary
                    Accessible.role: Accessible.Heading
                    Accessible.name: text
                }
                Repeater {
                    model: vpnCard.profiles
                    delegate: DrawerRow {
                        required property var modelData
                        objectName: "vpnProfile_" + modelData.uuid
                        text: modelData.name
                        symbol: "lock"
                        current: modelData.state === "active"
                        status: vpnCard.statusText(modelData)
                        detail: Standalone.vpnKindLabel(modelData.kind)
                        readonly property string verb: Standalone.vpnVerb(modelData)
                        label: modelData.name + " VPN " + (modelData.state === "activating" ? "연결 취소"
                            : verb === "vpn-disconnect" ? "연결 끊기" : "연결")
                        enabled: vpnCard.editable && verb !== ""
                        disabledReason: vpnCard.pendingUuid !== "" ? "VPN 요청을 처리하는 중입니다." : ""
                        property var pressedTarget: null
                        onPressed: pressedTarget = modelData
                        onCanceled: pressedTarget = null
                        onClicked: {
                            const target = pressedTarget || modelData;
                            pressedTarget = null;
                            if (target.uuid === modelData.uuid) vpnCard.toggle(target);
                        }
                    }
                }
                Text {
                    objectName: "vpnMessage"
                    visible: vpnCard.message !== ""
                    Layout.fillWidth: true
                    leftPadding: 12
                    rightPadding: 12
                    bottomPadding: 6
                    text: vpnCard.message
                    textFormat: Text.PlainText
                    wrapMode: Text.Wrap
                    font.family: controls.theme.fontFamily
                    font.variableAxes: controls.theme.fontAxes(Font.Normal)
                    font.pixelSize: controls.theme.typeScale.caption
                    color: controls.theme.ink
                    Accessible.role: Accessible.AlertMessage
                    Accessible.name: text
                }
            }

            AcrylicSection {
                id: levels
                Layout.fillWidth: true
                visible: controls.hardware && (controls.sound !== null || controls.hasBrightness || controls.micAvailable
                    || controls.audioInputActive || (!controls.compact && (controls.hasOutputs || controls.sourceChoices.length > 0)))
                LevelBar {
                    objectName: "brightnessSlider"
                    theme: controls.theme
                    Layout.fillWidth: true
                    visible: controls.hasBrightness
                    label: "밝기"
                    symbol: "video-display-brightness"
                    level: controls.hasBrightness ? controls.device.brightness : 0
                    onSettled: level => controls.stateModel.runAction("brightness", String(level))
                }
                LevelBar {
                    objectName: "volumeSlider"
                    theme: controls.theme
                    enabled: !controls.sinkSelectionBusy
                    targetKey: controls.volumeTarget
                    Layout.fillWidth: true
                    visible: controls.sound !== null
                    label: controls.sound && controls.sound.muted ? "음량 · 음소거" : "음량"
                    symbol: "audio-volume-high"
                    level: controls.sound ? Math.min(100, controls.sound.value) : 0
                    onSettled: level => {
                        if (enabled && !controls.sinkSelectionBusy)
                            controls.stateModel.runAction("volume", String(level));
                    }
                }
                RowLayout {
                    objectName: "audioInputPrivacyStatus"
                    visible: controls.audioInputActive
                    Layout.fillWidth: true
                    spacing: 8
                    ShellGlyph {
                        theme: controls.theme
                        tone: controls.theme.berry
                        source: Fluent.urlFor("audio-input-microphone")
                        Layout.preferredWidth: 20
                        Layout.preferredHeight: 20
                        Accessible.ignored: true
                    }
                    ToolLabel {
                        theme: controls.theme
                        Layout.fillWidth: true
                        objectName: "audioInputPrivacyLabel"
                        text: qsTr("마이크 사용 중")
                        Accessible.role: Accessible.StaticText
                    }
                }
                LevelBar {
                    objectName: "micVolumeSlider"
                    theme: controls.theme
                    targetKey: controls.microphoneTarget
                    Layout.fillWidth: true
                    visible: !controls.compact && controls.micAvailable && controls.micLevel >= 0
                    enabled: !controls.sourceSelectionBusy
                    adaptiveLabel: levels.width < 360
                    label: "마이크 음량"
                    symbol: "audio-input-microphone"
                    level: Math.max(0, controls.micLevel)
                    onSettled: level => {
                        if (visible && enabled && !controls.sourceSelectionBusy)
                            controls.stateModel.runAction("mic-volume", String(level));
                    }
                }
                TileRow {
                    visible: controls.sound !== null || controls.micAvailable
                    paired: controls.sound !== null && controls.micAvailable
                    split: false
                    ToggleTile {
                        objectName: "muteToggle"
                        visible: controls.sound !== null
                        enabled: !controls.sinkSelectionBusy
                        text: qsTr("음소거")
                        symbol: on ? "audio-volume-muted" : "audio-volume-high"
                        on: !!controls.sound && controls.sound.muted === true
                        status: on ? qsTr("소리 꺼짐") : qsTr("소리 켜짐")
                        onClicked: controls.stateModel.runAction("sound", "mute")
                    }
                    ToggleTile {
                        objectName: "micToggle"
                        visible: controls.micAvailable
                        enabled: !controls.sourceSelectionBusy
                        text: on ? qsTr("마이크 음소거") : qsTr("마이크 켜짐")
                        title: qsTr("마이크")
                        symbol: "audio-input-microphone"
                        on: controls.micMuted
                        status: on ? qsTr("음소거") : qsTr("켜짐")
                        Accessible.description: on ? qsTr("누르면 마이크를 켭니다.") : qsTr("누르면 마이크를 음소거합니다.")
                        onClicked: {
                            if (controls.liveMic) controls.microphoneState.toggleMic();
                            else controls.stateModel.runAction("mic", "toggle");
                        }
                    }
                }
                SectionDivider { visible: outputChoicesRow.visible }
                TileRow {
                    id: outputChoicesRow
                    visible: !controls.compact && (controls.hasOutputs || controls.sourceChoices.length > 0)
                    paired: controls.hasOutputs && controls.sourceChoices.length > 0
                    split: false
                    ShortcutTile {
                        id: outputPicker
                        plain: true
                        objectName: "audioOutputPicker"
                        visible: controls.hasOutputs
                        text: "소리 출력"
                        label: "소리 출력 선택"
                        note: (controls.activeOutput && controls.activeOutput.name) || (controls.nativeOutputSelection ? "기본 출력 미확인" : "기본 출력")
                        Accessible.description: note + (controls.sinkSelectionMessage ? " · " + controls.sinkSelectionMessage : "")
                        hasChevron: true
                        Component.onCompleted: A11y.bindDisclosure(Accessible, () => outputPicker.expanded)
                        onClicked: {
                            expanded = !expanded;
                            if (expanded) sourcePicker.expanded = false;
                            if (expanded && !controls.nativeOutputSelection && (!controls.hasLiveOutputs || !controls.liveVolume.sinkReady))
                                controls.stateModel.runAction("sinks", "");
                        }
                        onVisibleChanged: if (!visible) expanded = false
                    }
                    ShortcutTile {
                        id: sourcePicker
                        objectName: "audioInputPicker"
                        visible: controls.sourceChoices.length > 0
                        text: "소리 입력"
                        plain: true
                        hasChevron: true
                        Component.onCompleted: A11y.bindDisclosure(Accessible, () => sourcePicker.expanded)
                        note: controls.sourceName(controls.activeSource) || "기본 입력 미확인"
                        Accessible.name: "소리 입력 선택"
                        Accessible.description: note + (controls.sourceSelectionBusy ? " · 입력 전환 중" : "")
                        onClicked: {
                            expanded = !expanded;
                            if (expanded) outputPicker.expanded = false;
                        }
                        onVisibleChanged: if (!visible) expanded = false
                    }
                }
                DrawerMessage {
                    objectName: "audioOutputSelectionStatus"
                    visible: controls.sinkSelectionMessage !== ""
                    text: controls.sinkSelectionMessage
                    Accessible.role: Accessible.StaticText
                }
                LazyReveal {
                    id: audioOutputDrawer
                    objectName: "audioOutputDrawer"
                    expanded: outputPicker.expanded
                    property bool rowsBuilt: false
                    onExpandedChanged: if (expanded) rowsBuilt = true
                    Group {
                        theme: controls.theme
                        DrawerMessage {
                            visible: controls.outputs.length === 0
                            text: {
                                if (controls.nativeOutputSelection || (controls.device && controls.device.sinks !== undefined)) return "소리 출력 장치가 없습니다";
                                return controls.stateModel.actionMessage ? "소리 출력 장치를 불러오지 못했습니다"
                                                                         : "소리 출력 장치를 불러오는 중";
                            }
                        }
                        Repeater {
                            model: audioOutputDrawer.expanded || audioOutputDrawer.rowsBuilt ? controls.outputs : []
                            DrawerRow {
                                id: output
                                required property var modelData
                                objectName: "audioOutput_" + modelData.id
                                text: modelData.name || "출력 장치 " + modelData.id
                                readonly property var liveNode: controls.outputChoiceNode(modelData)
                                current: controls.nativeOutputSelection
                                    ? !!liveNode && liveNode === controls.outputState.sink
                                    : modelData.id === controls.activeSinkId
                                enabled: !controls.sinkSelectionBusy
                                    && (controls.nativeOutputSelection || modelData.revision !== undefined
                                        ? !!liveNode : true)
                                status: current ? "사용 중" : liveNode && controls.sinkSelectionBusy
                                    && liveNode === controls.outputState.pendingSink ? "전환 중…" : ""
                                Accessible.role: Accessible.RadioButton
                                Accessible.checkable: true
                                Accessible.checked: current
                                onClicked: {
                                    if (!outputPicker.expanded || controls.sinkSelectionBusy) return;
                                    const id = modelData.id;
                                    if (activeFocus) outputPicker.forceActiveFocus(focusReason);
                                    // A vanished native provider must not turn a stale row into a CLI write.
                                    if (controls.nativeOutputSelection || modelData.revision !== undefined) {
                                        const node = controls.outputChoiceNode(modelData);
                                        if (node) controls.outputState.selectOutputNode(node);
                                        return;
                                    }
                                    outputPicker.expanded = false;
                                    if (id === controls.activeSinkId) return;
                                    if (controls.liveVolume && controls.liveVolume.sinkReady) controls.liveVolume.selectSink(id);
                                    else controls.stateModel.runAction("set-sink", String(id));
                                }
                            }
                        }
                    }
                }
                LazyReveal {
                    objectName: "audioInputDrawer"
                    expanded: sourcePicker.expanded
                    Group {
                        theme: controls.theme
                        DrawerMessage {
                            visible: !!controls.microphoneState && !!controls.microphoneState.sourceSelectionMessage
                            text: controls.microphoneState ? controls.microphoneState.sourceSelectionMessage || "" : ""
                            Accessible.role: Accessible.StaticText
                        }
                        Repeater {
                            model: sourcePicker.expanded ? controls.sourceChoiceRows : []
                            DrawerRow {
                                id: input
                                required property var modelData
                                objectName: "audioInput_" + (modelData ? modelData.id : "")
                                readonly property var sourceNode: controls.sourceChoiceNode(modelData)
                                text: controls.sourceName(sourceNode)
                                current: !!sourceNode && sourceNode === controls.activeSource
                                status: current ? "사용 중" : ""
                                enabled: !!sourceNode && !controls.sourceSelectionBusy
                                Accessible.role: Accessible.RadioButton
                                Accessible.checkable: true
                                Accessible.checked: current
                                onClicked: {
                                    const node = controls.sourceChoiceNode(modelData);
                                    if (!sourcePicker.expanded || !node || !controls.microphoneState) return;
                                    if (activeFocus) sourcePicker.forceActiveFocus(focusReason);
                                    controls.microphoneState.selectSource(node);
                                }
                                Keys.onEscapePressed: event => {
                                    event.accepted = true;
                                    sourcePicker.forceActiveFocus(Qt.TabFocusReason);
                                    sourcePicker.expanded = false;
                                }
                            }
                        }
                    }
                }
                // Output and input devices and per-app volume, read straight from
                // PipeWire. The panel and its node bindings exist only while open.
                SectionDivider { visible: audioDevicesToggle.visible }
                DisclosureRow {
                    id: audioDevicesToggle
                    objectName: "audioDevicesToggle"
                    visible: !controls.compact && (controls.micAvailable || controls.hasOutputs)
                    plain: true
                    symbol: "speaker"
                    text: "장치 · 앱 음량"
                    label: controls.audioDevicesExpanded ? "소리 장치와 앱 음량 접기" : "소리 장치와 앱 음량 열기"
                    expanded: controls.audioDevicesExpanded
                    onClicked: controls.audioDevicesExpanded = !controls.audioDevicesExpanded
                }
                Reveal {
                    id: audioDevicesSection
                    objectName: "audioDevicesSection"
                    expanded: controls.audioDevicesExpanded && audioDevicesToggle.visible
                    opener: () => { controls.audioDevicesExpanded = true; }
                    Loader {
                        objectName: "audioDevicesLoader"
                        Layout.fillWidth: true
                        active: audioDevicesSection.visible && controls.visible
                        sourceComponent: AudioDevicePanel {
                            theme: controls.theme
                            fallbackFocus: audioDevicesToggle
                            microphoneTestRequested: controls.visible && controls.audioDevicesExpanded && audioDevicesToggle.visible
                        }
                    }
                }
            }

            // ── Tier 2: 지금 ────────────────────────────────────────────
            SectionHeader {
                objectName: "nowHeader"
                visible: !controls.compact && (!controls.settings || (controls.general && quietModes.visible))
                text: controls.settings ? qsTr("알림과 야간 모드") : "지금"
            }
            TileRow {
                id: quietModes
                readonly property bool hasQuiet: !!controls.stateModel.notify || controls.dnd !== null
                visible: controls.general && (hasQuiet || controls.nightLight !== null)
                paired: hasQuiet && controls.nightLight !== null
                ToggleTile {
                    objectName: "dndToggle"
                    // With the shell's own notifications this is a shell setting. Otherwise it is Plasma's.
                    visible: quietModes.hasQuiet
                    text: "방해 금지"
                    symbol: "moon"
                    // Keep the pending manual/focus choice reversible, and
                    // display the shared temporary period on every output.
                    readonly property bool persistentOn: controls.stateModel.notify
                        ? (controls.theme.editingOptions ? controls.theme.editingOptions.doNotDisturb === true
                            : controls.theme.doNotDisturb === true) : controls.stateModel.quiet === true
                    readonly property bool timedQuiet: !!controls.stateModel.notify
                        && controls.stateModel.notify.temporaryQuietRemaining > 0
                    on: persistentOn || timedQuiet
                    status: persistentOn ? "알림 숨김" : timedQuiet
                        ? controls.stateModel.notify.temporaryQuietRemaining + "분 남음" : "꺼짐"
                    onClicked: {
                        if (!controls.stateModel.notify) {
                            controls.stateModel.runAction("dnd", on ? "off" : "on");
                            return;
                        }
                        const wasTimed = timedQuiet;
                        const wasPersistent = persistentOn;
                        if (wasTimed) controls.stateModel.notify.stopTemporaryQuiet();
                        if (wasPersistent || !wasTimed)
                            controls.theme.setOption("doNotDisturb", !wasPersistent);
                    }
                }
                RowLayout {
                    objectName: "nightLightRow"
                    visible: controls.nightLight !== null
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    spacing: Design.spacing[0]
                    ToggleTile {
                        id: nightLightTile
                        split: true
                        objectName: "nightLightToggle"
                        text: "야간 모드"
                        symbol: "night-light"
                        on: !!controls.nightLight && controls.nightLight.on === true
                        status: controls.nightLight ? controls.nightLight.statusText : ""
                        Accessible.description: controls.nightLight && controls.nightLight.supported !== true
                            ? status + ". 누르면 야간 모드 설정을 엽니다" : status
                        onClicked: controls.toggleNightLight()
                    }
                    TileDetail {
                        objectName: "nightLightSettings"
                        symbol: "settings"
                        label: "야간 모드 설정"
                        onClicked: controls.stateModel.openPage("nightlight")
                    }
                }
            }
            // Shown only on a device whose accelerometer the daemon found.
            TileRow {
                objectName: "rotationRow"
                visible: controls.hardware && controls.autoRotate !== null
                paired: false
                split: false
                ToggleTile {
                    objectName: "autoRotateToggle"
                    text: "자동 회전"
                    symbol: "display"
                    on: !!controls.autoRotate && controls.autoRotate.on === true
                    status: controls.autoRotate ? controls.autoRotate.statusText : ""
                    onClicked: if (controls.autoRotate) controls.autoRotate.toggle()
                }
            }

            Loader {
                id: media
                objectName: "controlMediaLoader"
                Layout.fillWidth: true
                // The shared player model already observes MPRIS. A host without
                // one still needs the card's own observer to discover players.
                active: !controls.settings && (controls.stateModel.standaloneMode !== true || controls.stateModel.shellMedia?.present !== false)
                visible: status === Loader.Ready && item?.present === true
                Component.onCompleted: setSource(Qt.resolvedUrl("MediaCard.qml"), {theme: controls.theme})
                Binding {
                    target: media.item
                    property: "media"
                    value: controls.stateModel.shellMedia || null
                    when: media.item !== null
                }
            }

            Group {
                objectName: "screenRecordingCard"
                visible: controls.tools && controls.stateModel.standaloneMode === true && !!controls.recording
                    && (!controls.compact || controls.recording.busy)
                theme: controls.theme
                ColumnLayout {
                    Layout.fillWidth: true
                    Layout.margins: 12
                    spacing: 8
                    ToolLabel {
                        theme: controls.theme
                        heading: true
                        text: controls.recording && controls.recording.busy
                            ? controls.recording.statusLabel + (controls.recording.phase === "recording" ? " · " + controls.recording.elapsedLabel : "")
                            : "화면 녹화"
                    }
                    ToolLabel {
                        theme: controls.theme
                        text: controls.recording && controls.recording.message
                            ? controls.recording.message : "화면 하나 · 소리 없음"
                        Accessible.role: Accessible.StaticText
                    }
                    TouchButton {
                        objectName: "screenRecordingToggle"
                        theme: controls.theme
                        Layout.fillWidth: true
                        text: controls.recording && controls.recording.busy
                            ? controls.recording.phase === "stopping" ? "종료 중" : controls.recording.phase === "selecting" ? (controls.recording.nativeMode ? "요청 취소" : "선택 취소") : "녹화 중지"
                            : "녹화 시작"
                        enabled: !!controls.recording && (controls.recording.busy ? controls.recording.stoppable : controls.recording.allowed && !controls.recording.resultBusy)
                        strong: true
                        property var pressedIntent
                        function intent() {
                            const recording = controls.recording;
                            return recording ? {target:recording, generation:recording.generation, stop:recording.busy} : null;
                        }
                        onPressed: pressedIntent = intent()
                        onCanceled: pressedIntent = undefined
                        onClicked: {
                            const target = pressedIntent === undefined ? intent() : pressedIntent;
                            pressedIntent = undefined;
                            const current = intent();
                            if (!target || !current || target.target !== current.target
                                    || target.generation !== current.generation || target.stop !== current.stop) return;
                            if (target.stop) target.target.stop();
                            else target.target.start();
                        }
                    }
                    ToolLabel {
                        theme: controls.theme
                        Layout.fillWidth: true
                        text: controls.recording && controls.recording.nativeMode
                            ? "자체 화면 · 최대 60초 · 소리 없음" : "최대 30분 · 약 2 GiB까지 녹화합니다."
                        visible: !!controls.recording && !controls.recording.busy
                    }
                    Loader {
                        Layout.fillWidth: true
                        active: !controls.compact && controls.tools && (controls.recording?.recentRecordings?.length ?? 0) > 0
                        visible: active
                        sourceComponent: RecordingResults {
                            theme: controls.theme
                            recording: controls.recording
                        }
                    }
                }
            }

            // The same timer is available in the widget board and the island.
            // Idle, it is one slim "타이머 시작" row whose choices open in place;
            // running or finished, it becomes the full card.
            Rectangle {
                id: timerCard
                objectName: "timerCard"
                readonly property var timer: controls.stateModel.shellTimer
                readonly property bool counting: !!timer && (timer.running || timer.paused)
                readonly property bool finished: !!timer && timer.finished
                readonly property bool idle: !counting && !finished
                visible: controls.tools && (!controls.compact || !idle)
                property bool optionsOpen: false
                onIdleChanged: {
                    if (idle) return;
                    // A start from the choices keeps keyboard focus on the card.
                    const focusInside = timerStartRow.activeFocus || timerOptions.holds(controls.Window.window?.activeFocusItem);
                    optionsOpen = false;
                    if (focusInside && counting) Qt.callLater(() => {
                        if (counting && timerActions.item) timerActions.item.pauseButton.forceActiveFocus(Qt.TabFocusReason);
                    });
                }
                Layout.fillWidth: true
                implicitHeight: timerLayout.implicitHeight + (idle ? 8 : 24)
                radius: Math.min(controls.cardRadius, height / 2)
                color: controls.theme.card
                ColumnLayout {
                    id: timerLayout
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.top: parent.top
                    anchors.margins: timerCard.idle ? 4 : 12
                    spacing: 8
                    DisclosureRow {
                        id: timerStartRow
                        objectName: "timerStartToggle"
                        visible: timerCard.idle
                        plain: true
                        symbol: "timer"
                        text: "타이머 시작"
                        note: "집중 " + controls.theme.focusMinutes + "분 · 휴식 " + controls.theme.breakMinutes + "분"
                        expanded: timerCard.optionsOpen
                        onClicked: timerCard.optionsOpen = !timerCard.optionsOpen
                    }
                    LazyReveal {
                        id: timerOptions
                        objectName: "timerOptions"
                        expanded: timerCard.optionsOpen && timerCard.idle
                        opener: () => { timerCard.optionsOpen = true; }
                        function holds(item) {
                            for (let node = item; node; node = node.parent) if (node === timerOptions) return true;
                            return false;
                        }
                        ColumnLayout {
                            spacing: 8
                            Flow {
                                Layout.fillWidth: true
                                Layout.leftMargin: 6
                                Layout.rightMargin: 6
                                Layout.bottomMargin: 6
                                spacing: 6
                                enabled: !!timerCard.timer
                                Repeater {
                                    model: [5, 10]
                                    TimerChip {
                                        required property int modelData
                                        plain: true
                                        accent: true
                                        text: modelData + "분"
                                        label: modelData + "분 타이머 시작"
                                        onClicked: timerCard.timer.start(modelData)
                                    }
                                }
                                TimerChip {
                                    objectName: "focusStart"
                                    strong: true
                                    text: "집중 " + controls.theme.focusMinutes + "분"
                                    label: text + (controls.stateModel.standaloneMode === true || controls.theme.shellNotifications ? ", 끝날 때까지 알림 팝업을 숨깁니다" : " 시작")
                                    onClicked: timerCard.timer.startFocus()
                                }
                                TimerChip {
                                    objectName: "breakStart"
                                    plain: true
                                    text: "휴식 " + controls.theme.breakMinutes + "분"
                                    label: text + " 시작"
                                    onClicked: timerCard.timer.startBreak()
                                }
                            }
                            ListRow {
                                objectName: "timerCompletionSoundToggle"
                                Layout.fillWidth: true
                                visible: controls.stateModel.standaloneMode === true
                                theme: controls.theme
                                toggle: true
                                text: "완료 효과음"
                                note: "짧은 알림음 · 음소거와 방해 금지 존중"
                                current: controls.theme.editingOptions?.timerCompletionSound === true
                                enabled: controls.theme.settingsWritable !== false
                                onClicked: controls.theme.setOption("timerCompletionSound", !current)
                            }
                            ColumnLayout {
                                Layout.fillWidth: true
                                Layout.leftMargin: 6
                                Layout.rightMargin: 6
                                Layout.bottomMargin: 6
                                spacing: 6
                                enabled: !!timerCard.timer
                                readonly property var duration: Format.timerDuration(customMinutes.text, customSeconds.text)
                                function startCustom() {
                                    if (duration === null || !timerCard.idle) return;
                                    if (timerCard.timer.startSeconds(duration)) {
                                        customMinutes.clear();
                                        customSeconds.clear();
                                    }
                                }
                                id: customTimer
                                ToolLabel {
                                    theme: controls.theme
                                    text: "직접 시간 설정"
                                    heading: true
                                }
                                GridLayout {
                                    Layout.fillWidth: true
                                    columns: width < 220 || controls.theme.typeScale.control > 18 ? 1 : 2
                                    rowSpacing: 4
                                    columnSpacing: 6
                                    ColumnLayout {
                                        Layout.fillWidth: true
                                        Layout.preferredWidth: 1
                                        Layout.minimumWidth: 48
                                        spacing: 2
                                        ToolLabel { theme: controls.theme; text: "분" }
                                        ToolField {
                                            id: customMinutes
                                            objectName: "timerCustomMinutes"
                                            theme: controls.theme
                                            label: "타이머 분, 0에서 180"
                                            placeholderText: "0"
                                            // Keep overlong pasted values intact for validation.
                                            Layout.minimumWidth: 48
                                            inputMethodHints: Qt.ImhDigitsOnly
                                            onAccepted: customTimer.startCustom()
                                        }
                                    }
                                    ColumnLayout {
                                        Layout.fillWidth: true
                                        Layout.preferredWidth: 1
                                        Layout.minimumWidth: 48
                                        spacing: 2
                                        ToolLabel { theme: controls.theme; text: "초" }
                                        ToolField {
                                            id: customSeconds
                                            objectName: "timerCustomSeconds"
                                            theme: controls.theme
                                            label: "타이머 초, 0에서 59"
                                            placeholderText: "0"
                                            Layout.minimumWidth: 48
                                            inputMethodHints: Qt.ImhDigitsOnly
                                            onAccepted: customTimer.startCustom()
                                        }
                                    }
                                }
                                ToolLabel {
                                    objectName: "timerCustomHint"
                                    theme: controls.theme
                                    text: customTimer.duration !== null ? "설정 시간 · " + controls.clock(customTimer.duration)
                                        : "1초~180분, 초는 0~59로 입력하세요."
                                    Accessible.role: Accessible.StaticText
                                }
                                TimerChip {
                                    objectName: "timerCustomStart"
                                    Layout.fillWidth: true
                                    Layout.minimumWidth: 48
                                    text: "설정한 시간 시작"
                                    label: customTimer.duration !== null ? controls.clock(customTimer.duration) + " 타이머 시작" : text
                                    enabled: timerCard.idle && customTimer.duration !== null
                                    strong: true
                                    onClicked: customTimer.startCustom()
                                }
                            }
                        }
                    }
                    RowLayout {
                        visible: !timerCard.idle
                        Layout.fillWidth: true
                        spacing: 10
                        ShellGlyph {
                            theme: controls.theme
                            tone: controls.theme.berry
                            source: Fluent.urlFor("timer")
                            Layout.preferredWidth: 22
                            Layout.preferredHeight: 22
                        }
                        Text {
                            Layout.fillWidth: true
                            objectName: "timerHeading"
                            text: timerCard.finished ? "타이머가 끝났습니다" : timerCard.counting
                                ? (timerCard.timer.focus ? "집중 · " : timerCard.timer.rest === true ? "휴식 · " : "") + controls.clock(timerCard.timer.remaining)
                                : "타이머"
                            textFormat: Text.PlainText
                            elide: Text.ElideRight
                            font.family: controls.theme.fontFamily
                            font.variableAxes: controls.theme.fontAxes(Font.Bold)
                            font.weight: Font.Bold
                            font.pixelSize: timerCard.counting ? 22 : controls.theme.typeScale.body
                            color: controls.theme.ink
                            Accessible.role: Accessible.Heading
                        }
                        Text {
                            visible: timerCard.counting && timerCard.timer.paused
                            text: "일시 정지"
                            font.family: controls.theme.fontFamily
                            font.pixelSize: controls.theme.typeScale.caption
                            color: controls.theme.secondary
                        }
                    }
                    Rectangle {
                        visible: !timerCard.idle
                        Layout.fillWidth: true
                        Layout.preferredHeight: 5
                        radius: 2.5
                        color: controls.theme.tint
                        Rectangle {
                            width: parent.width * (timerCard.timer ? timerCard.timer.progress : 0)
                            height: parent.height
                            radius: parent.radius
                            color: controls.theme.berry
                        }
                    }
                    // Actions wrap on narrow sheets instead of squeezing the time label.
                    FirstUseLoader {
                        id: timerActions
                        requested: !timerCard.idle
                        sourceComponent: Flow {
                            readonly property alias pauseButton: timerPause
                            spacing: 6
                            enabled: !!timerCard.timer
                            TimerChip {
                                id: timerPause
                                objectName: "timerPause"
                                visible: timerCard.counting
                                strong: true
                                symbol: timerCard.timer && timerCard.timer.paused ? "play" : "pause"
                                text: timerCard.timer && timerCard.timer.paused ? "재개" : "일시 정지"
                                label: "타이머 " + text
                                onClicked: timerCard.timer.togglePause()
                            }
                            TimerChip {
                                objectName: "timerResetPaused"
                                visible: timerCard.counting && timerCard.timer.paused
                                enabled: visible && timerCard.timer.canResetPaused === true
                                plain: true
                                text: qsTr("시간 초기화")
                                label: qsTr("일시 정지한 타이머를 전체 설정 시간으로 초기화")
                                onClicked: {
                                    if (activeFocus) timerPause.forceActiveFocus(Qt.TabFocusReason);
                                    timerCard.timer.resetPaused();
                                }
                            }
                            TimerChip {
                                objectName: "timerSubtractMinute"
                                visible: timerCard.counting
                                enabled: visible && timerCard.timer.canSubtractMinute === true
                                plain: true
                                text: "−1분"
                                label: "타이머 1분 빼기"
                                disabledReason: "남은 시간이 1분 이하면 줄일 수 없습니다."
                                onClicked: timerCard.timer.subtractMinute()
                            }
                            TimerChip {
                                objectName: "timerAddMinute"
                                visible: timerCard.counting
                                enabled: visible && timerCard.timer.total < 180 * 60
                                plain: true
                                accent: true
                                text: "+1분"
                                label: "타이머 1분 더하기"
                                onClicked: timerCard.timer.add(1)
                            }
                            TimerChip {
                                objectName: "timerCancel"
                                symbol: "window-close"
                                text: timerCard.finished ? "확인" : "취소"
                                label: timerCard.finished ? "타이머 완료 확인" : "타이머 취소"
                                onClicked: timerCard.timer.cancel()
                            }
                            TimerChip {
                                id: repeatTimer
                                objectName: "timerRepeat"
                                visible: timerCard.finished && timerCard.timer.canRepeat === true
                                strong: true
                                text: visible ? controls.clock(timerCard.timer.total) + " 다시" : "다시"
                                label: visible ? controls.clock(timerCard.timer.total) + " 타이머 다시 시작" : "타이머 다시 시작"
                                onClicked: {
                                    const restoreFocus = activeFocus;
                                    if (timerCard.timer.repeatCompleted() && restoreFocus)
                                        Qt.callLater(() => {
                                            if (timerCard.counting && timerPause.visible && timerPause.enabled)
                                                timerPause.forceActiveFocus(Qt.TabFocusReason);
                                        });
                                }
                            }
                            TimerChip {
                                objectName: "breakNext"
                                visible: timerCard.finished
                                plain: true
                                text: "휴식 " + controls.theme.breakMinutes + "분"
                                label: text + " 시작"
                                onClicked: timerCard.timer.startBreak()
                            }
                        }
                    }
                }
            }

            // Keep the current battery reading, power mode and keep-awake together.
            Group {
                objectName: "powerAndAwake"
                theme: controls.theme
                visible: !controls.compact && controls.hardware && (controls.batteryReading !== null || controls.powerOptions.length > 0
                    || controls.keepAwakeAvailable || controls.powerMessage !== "" || controls.powerPolicy !== null)
                ColumnLayout {
                    Layout.fillWidth: true
                    Layout.margins: 12
                    spacing: 8
                    ColumnLayout {
                        objectName: "batteryInfoGroup"
                        visible: controls.batteryReading !== null
                        Layout.fillWidth: true
                        spacing: 4
                        Text {
                            Layout.fillWidth: true
                            text: qsTr("배터리")
                            color: controls.theme.ink
                            font.family: controls.theme.fontFamily
                            font.variableAxes: controls.theme.fontAxes(Font.DemiBold)
                            font.weight: Font.DemiBold
                            font.pixelSize: controls.theme.typeScale.control
                            Accessible.role: Accessible.Heading
                        }
                        Text {
                            id: batteryInfoStatus
                            objectName: "batteryInfoStatus"
                            Layout.fillWidth: true
                            activeFocusOnTab: false
                            Accessible.role: Accessible.StaticText
                            Accessible.name: batteryInfoEstimate.text
                                ? text + ", " + batteryInfoEstimate.text : text
                            Rectangle {
                                objectName: "batteryInfoFocusRing"
                                anchors.fill: parent
                                anchors.margins: -2
                                color: "transparent"
                                radius: 4
                                border.width: controls.theme.highContrast ? 3 : 2
                                border.color: controls.theme.berry
                                visible: batteryInfoStatus.activeFocus
                            }
                            text: controls.batteryReading
                                ? qsTr("%1% · %2").arg(controls.batteryReading.percent).arg(controls.batteryStateLabel(controls.batteryReading)) : ""
                            color: controls.batteryReading?.low ? controls.theme.berry : controls.theme.ink
                            font.family: controls.theme.fontFamily
                            font.pixelSize: controls.theme.typeScale.control
                            wrapMode: Text.Wrap
                        }
                        Text {
                            id: batteryInfoEstimate
                            objectName: "batteryInfoEstimate"
                            Layout.fillWidth: true
                            text: BatteryLogic.estimateLabel(controls.batteryReading)
                            visible: text !== ""
                            color: controls.theme.secondary
                            font.family: controls.theme.fontFamily
                            font.pixelSize: controls.theme.typeScale.caption
                            wrapMode: Text.Wrap
                        }
                    }
                    GridLayout {
                        id: powerModeRow
                        objectName: "powerModeRow"
                        visible: controls.powerOptions.length > 0
                        Layout.fillWidth: true
                        columns: width >= powerModeLabel.implicitWidth + powerModeTrack.implicitWidth + 10 ? 2 : 1
                        columnSpacing: 10
                        rowSpacing: 4
                        Text {
                            id: powerModeLabel
                            Layout.fillWidth: powerModeRow.columns === 1
                            text: "전원 모드"
                            textFormat: Text.PlainText
                            font.family: controls.theme.fontFamily
                            font.variableAxes: controls.theme.fontAxes(Font.DemiBold)
                            font.weight: Font.DemiBold
                            font.pixelSize: controls.theme.typeScale.control
                            color: controls.theme.ink
                            Accessible.ignored: true
                        }
                        Segmented {
                            id: powerModeTrack
                            objectName: "powerModeControl"
                            theme: controls.theme
                            Layout.fillWidth: true
                            label: "전원 모드"
                            options: controls.powerOptions
                            current: controls.powerState ? controls.powerState.active : ""
                            enabled: !controls.powerBusy
                            onChosen: value => controls.choosePower(value)
                        }
                    }
                    Loader {
                        Layout.fillWidth: true
                        active: !controls.compact && controls.hardware && controls.powerPolicy !== null
                        visible: active
                        sourceComponent: PowerPolicyCard {
                            theme: controls.theme
                            policy: controls.powerPolicy
                        }
                    }
                    ToolLabel {
                        objectName: "powerModeStatus"
                        theme: controls.theme
                        visible: (controls.powerOptions.length > 0 && controls.powerBusy) || controls.powerMessage !== ""
                        text: controls.powerBusy ? qsTr("앞선 작업을 마치는 중…") : controls.powerMessage
                        Accessible.role: Accessible.AlertMessage
                    }
                    ColumnLayout {
                        objectName: "keepAwakeRow"
                        visible: controls.keepAwakeAvailable
                        Layout.fillWidth: true
                        spacing: 6
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 3
                            Text {
                                Layout.fillWidth: true
                                text: "화면 켜 두기"
                                textFormat: Text.PlainText
                                font.family: controls.theme.fontFamily
                                font.variableAxes: controls.theme.fontAxes(Font.DemiBold)
                                font.weight: Font.DemiBold
                                font.pixelSize: controls.theme.typeScale.control
                                color: controls.theme.ink
                                Accessible.role: Accessible.Heading
                            }
                            Text {
                                objectName: "keepAwakeStatus"
                                Layout.fillWidth: true
                                text: controls.keepAwakeStatus
                                textFormat: Text.PlainText
                                wrapMode: Text.Wrap
                                Accessible.name: text
                                font.family: controls.theme.fontFamily
                                font.variableAxes: controls.theme.fontAxes(Font.Normal)
                                font.pixelSize: controls.theme.typeScale.caption
                                color: controls.theme.secondary
                            }
                        }
                        FirstUseLoader {
                            requested: !controls.compact && controls.hardware && controls.keepAwakeAvailable
                            sourceComponent: RowLayout {
                                spacing: 4
                                Repeater {
                                    model: [[15, "15분"], [30, "30분"], [60, "1시간"]]
                                    ChoiceChip {
                                        required property var modelData
                                        objectName: "keepAwake-" + modelData[0]
                                        text: modelData[1]
                                        label: "화면 " + modelData[1] + " 켜 두기"
                                        selected: controls.keepAwakeActive && controls.keepAwakeMinutes === modelData[0]
                                        enabled: controls.keepAwakeAllowed && (!controls.keepAwakeActive || selected)
                                        onClicked: if (!selected) controls.startKeepAwake(modelData[0])
                                    }
                                }
                                ChoiceChip {
                                    objectName: "keepAwakeOff"
                                    text: "끄기"
                                    label: "화면 켜 두기 끄기"
                                    selected: !controls.keepAwakeActive
                                    enabled: controls.keepAwakeStoppable
                                    onClicked: controls.stopKeepAwake()
                                }
                            }
                        }
                    }
                }
            }

            // ── Tier 3: 바로 가기 ───────────────────────────────────────
            RowLayout {
                visible: !controls.settings
                Layout.fillWidth: true
                SectionHeader {
                    objectName: "shortcutsHeader"
                    visible: !controls.foldedShortcuts
                    text: "바로 가기"
                }
                DisclosureRow {
                    objectName: "compactShortcutsToggle"
                    visible: controls.foldedShortcuts
                    text: qsTr("바로 가기")
                    symbol: width >= 190 ? "apps" : ""
                    expanded: controls.moreExpanded
                    onClicked: controls.moreExpanded = !controls.moreExpanded
                }
                ActionButton {
                    objectName: "editShortcuts"
                    text: controls.editingShortcuts ? "완료" : "편집"
                    label: controls.editingShortcuts ? "바로 가기 편집 완료" : "바로 가기 편집"
                    plain: true
                    Component.onCompleted: A11y.bindDisclosure(Accessible, () => controls.editingShortcuts)
                    onClicked: controls.editingShortcuts = !controls.editingShortcuts
                }
            }
            LazyReveal {
                id: shortcutEditor
                objectName: "shortcutEditor"
                expanded: controls.editingShortcuts
                opener: () => { controls.editingShortcuts = true; }
                ColumnLayout {
                    id: editList
                    spacing: Design.spacing[1]
                    // The model never moves during a gesture. Only an explicit
                    // drop on another currently visible shortcut may write it.
                    property string picked: ""
                    property string anchor: ""
                    property bool after: false
                    property bool pointerMode: false
                    property point pointInView
                    property bool atScrollLimit: false
                    onPointInViewChanged: atScrollLimit = false
                    readonly property bool inView: pointInView.x >= 0 && pointInView.x < scroller.width
                        && pointInView.y >= 0 && pointInView.y < scroller.height
                    readonly property real edgeBand: Math.min(Design.touchTarget, scroller.height / 4)
                    readonly property real edgeSpeed: !pointerMode || !picked || !inView || edgeBand <= 0 ? 0
                        : Math.max(0, 1 - (scroller.height - pointInView.y) / edgeBand)
                         - Math.max(0, 1 - pointInView.y / edgeBand)

                    function clear() {
                        picked = "";
                        anchor = "";
                        after = false;
                        pointerMode = false;
                    }
                    function start(id, pointer) {
                        clear();
                        if (!controls.editingShortcuts || !controls.visibleShortcuts.includes(id)) return;
                        pointerMode = pointer;
                        atScrollLimit = false;
                        picked = id;
                        scroller.suspendFollowing();
                        scroller.cancelFlick();
                    }
                    function commit() {
                        const id = picked;
                        const target = anchor;
                        const placeAfter = after;
                        const reason = pointerMode ? Qt.MouseFocusReason : Qt.TabFocusReason;
                        clear();
                        if (!controls.editingShortcuts || !controls.visibleShortcuts.includes(id)
                                || !controls.visibleShortcuts.includes(target)) return;
                        const order = LayoutOrder.place(controls.shortcutOrder, id, target, placeAfter);
                        if (order.indexOf(id) === controls.shortcutOrder.indexOf(id)) return;
                        if (controls.theme.setOption("controlCenterShortcuts", order))
                            Qt.callLater(() => {
                                if (controls.editingShortcuts) controls.focusControl("drag_" + id, reason);
                            });
                    }
                    function preview(point) {
                        pointInView = point;
                        anchor = "";
                        if (!inView || !picked || !pointerMode) return;
                        const rows = [];
                        for (let i = 0; i < items.count; i++) {
                            const row = items.itemAt(i);
                            if (!row) return;
                            rows.push({id: row.slot < 0 ? "" : row.modelData, top: row.y, height: row.height});
                        }
                        const y = mapFromItem(scroller, point.x, point.y).y;
                        const hit = LayoutOrder.targetAt(rows, y, picked);
                        if (hit) {
                            anchor = hit.anchor;
                            after = hit.after;
                        }
                    }
                    function keyboardStep(key) {
                        const ids = controls.visibleShortcuts;
                        const from = ids.indexOf(picked);
                        if (from < 0 || pointerMode) return;
                        const current = anchor ? ids.indexOf(anchor) : from;
                        const to = key === Qt.Key_Home ? 0 : key === Qt.Key_End ? ids.length - 1
                            : Geometry.clamp(current + (key === Qt.Key_Up ? -1 : 1), 0, ids.length - 1);
                        anchor = to === from ? "" : ids[to];
                        after = to > from;
                        const row = items.itemAt(controls.shortcutOrder.indexOf(ids[to]));
                        if (!row) return;
                        controls.revealItem(row);
                        scroller.suspendFollowing();
                    }
                    onVisibleChanged: if (!visible) clear()
                    Connections {
                        target: controls
                        function onEditingShortcutsChanged() { editList.clear(); }
                        function onOrderedKeysChanged() { editList.clear(); }
                        function onVisibleKeysChanged() { editList.clear(); }
                    }
                    Connections {
                        target: scroller.Window.window
                        function onWidthChanged() { editList.clear(); }
                        function onHeightChanged() { editList.clear(); }
                        function onActiveChanged() {
                            if (!scroller.Window.window?.active) editList.clear();
                        }
                    }
                    // One viewport overlay, even for a long list. Clamp the stroke
                    // to the visible edge when only part of the destination is on screen.
                    Rectangle {
                        id: cue
                        parent: scroller
                        readonly property Item row: editList.anchor
                            ? items.itemAt(controls.shortcutOrder.indexOf(editList.anchor)) : null
                        objectName: "dropLine_" + editList.anchor
                        visible: !!row && editList.visible
                        x: Design.spacing[0]
                        width: scroller.width - 2 * x
                        height: Catalog.controlStroke(Design.spacing, true)
                        y: {
                            if (!row) return 0;
                            const edge = row.y + (editList.after ? row.height + editList.spacing / 2 : -editList.spacing / 2);
                            const local = editList.mapToItem(scroller.contentItem, 0, edge).y - scroller.contentY;
                            return Geometry.clamp(local - height / 2, 0, scroller.height - height);
                        }
                        radius: height / 2
                        color: controls.theme.berry
                        Accessible.ignored: true
                    }
                    Label {
                        parent: scroller
                        objectName: "shortcutCarry"
                        visible: editList.pointerMode && editList.inView && !!editList.picked
                        text: controls.shortcutInfo[editList.picked]?.[1] ?? ""
                        padding: Design.spacing[1]
                        font.family: controls.theme.fontFamily
                        font.pixelSize: controls.theme.typeScale.control
                        font.weight: Font.DemiBold
                        color: controls.theme.paper
                        x: Geometry.clamp(editList.pointInView.x + padding, 0, scroller.width - width)
                        y: {
                            const edge = cue.visible ? cue.y : editList.pointInView.y;
                            const above = edge - height - padding;
                            return above >= 0 ? above : Math.min(edge + padding, scroller.height - height);
                        }
                        background: Rectangle {
                            color: controls.theme.berry
                            radius: Catalog.controlFaceRadius(controls.theme, width, height, 0)
                        }
                        Accessible.ignored: true
                    }
                    FrameAnimation {
                        running: !editList.atScrollLimit && editList.edgeSpeed !== 0
                        onTriggered: {
                            const first = items.itemAt(0);
                            const last = items.itemAt(items.count - 1);
                            if (!first || !last) return;
                            const range = Geometry.range(scroller.originY, scroller.contentHeight, scroller.height);
                            const step = editList.edgeSpeed * Design.touchTarget * Math.min(1, frameTime * 1000 / Design.closeMs);
                            const edge = step < 0 ? first.mapToItem(scroller, 0, 0).y
                                : last.mapToItem(scroller, 0, last.height).y - scroller.height;
                            if (edge * step <= 0) {
                                editList.atScrollLimit = true;
                                return;
                            }
                            const delta = step < 0 ? Math.max(step, edge) : Math.min(step, edge);
                            const next = Geometry.clamp(scroller.contentY + delta, range.low, range.high);
                            editList.atScrollLimit = next === scroller.contentY;
                            scroller.contentY = next;
                            editList.preview(editList.pointInView);
                        }
                    }
                    Text {
                        Layout.fillWidth: true
                        wrapMode: Text.Wrap
                        font.family: controls.theme.fontFamily
                        font.pixelSize: controls.theme.typeScale.caption
                        color: controls.theme.secondary
                        text: qsTr("왼쪽 손잡이를 끌어 원하는 자리에 놓으세요. 모양 바꾸기와 쓰는 법은 숨길 수 없습니다.")
                    }
                    Repeater {
                        id: items
                        model: shortcutEditor.visible ? controls.shortcutOrder : []
                        Item {
                            id: editRow
                            required property string modelData
                            required property int index
                            readonly property string title: controls.shortcutInfo[modelData][1]
                            readonly property bool hidden: controls.hiddenShortcuts.includes(modelData)
                            readonly property int slot: controls.visibleShortcuts.indexOf(modelData)
                            readonly property bool lifted: editList.picked === modelData
                            objectName: "editRow_" + modelData
                            Layout.fillWidth: true
                            Layout.leftMargin: Design.spacing[0]
                            Layout.rightMargin: Layout.leftMargin
                            implicitHeight: line.implicitHeight

                            RowLayout {
                                id: line
                                anchors.fill: parent
                                spacing: Design.spacing[0]
                                ActionButton {
                                    id: grip
                                    objectName: "drag_" + editRow.modelData
                                    enabled: editRow.slot >= 0
                                    implicitWidth: Design.touchTarget
                                    baseHeight: Design.touchTarget
                                    plain: !contrastMode
                                    accent: editRow.lifted
                                    label: qsTr("%1, %2, 위치 변경").arg(editRow.title).arg(slotLabel.text)
                                    Accessible.description: editRow.lifted && editList.anchor
                                        ? qsTr("%1 %2에 놓기").arg(controls.shortcutInfo[editList.anchor][1])
                                            .arg(editList.after ? qsTr("뒤") : qsTr("앞"))
                                        : qsTr("끌어 놓거나 Enter로 선택 후 방향키로 자리를 고르고 Enter로 놓으세요. Esc로 취소합니다.")
                                    onClicked: {
                                        if (editList.pointerMode) return;
                                        if (editRow.lifted) editList.commit();
                                        else editList.start(editRow.modelData, false);
                                    }
                                    onActiveFocusChanged: if (!activeFocus && editRow.lifted && !editList.pointerMode) editList.clear()
                                    Keys.onShortcutOverride: event => {
                                        if (editRow.lifted && event.key === Qt.Key_Escape) event.accepted = true;
                                    }
                                    Keys.onPressed: event => {
                                        if (editRow.lifted && event.key === Qt.Key_Escape) {
                                            event.accepted = true;
                                            editList.clear();
                                            controls.revealItem(grip);
                                        } else if (editRow.lifted && !editList.pointerMode && event.modifiers === Qt.NoModifier
                                                && [Qt.Key_Up, Qt.Key_Down, Qt.Key_Home, Qt.Key_End].includes(event.key)) {
                                            event.accepted = true;
                                            editList.keyboardStep(event.key);
                                        }
                                        // MallowAction itself handles Enter, Space and Select.
                                        // Handling them here too would lift and drop at once.
                                    }
                                    contentItem: Item {
                                        Grid {
                                            anchors.centerIn: parent
                                            columns: 2
                                            spacing: Catalog.controlStroke(Design.spacing, true)
                                            Repeater {
                                                model: 6
                                                Rectangle {
                                                    width: Design.spacing[0]
                                                    height: width
                                                    radius: width / 2
                                                    color: grip.background.foreground
                                                }
                                            }
                                        }
                                    }
                                    MouseArea {
                                        id: contact
                                        anchors.fill: parent
                                        preventStealing: true
                                        cursorShape: pressed ? Qt.ClosedHandCursor : Qt.OpenHandCursor
                                        property point origin
                                        property bool armed: false
                                        onPressed: mouse => {
                                            armed = true;
                                            editList.clear();
                                            scroller.suspendFollowing();
                                            scroller.cancelFlick();
                                            origin = mapToItem(scroller, mouse.x, mouse.y);
                                        }
                                        onPositionChanged: mouse => {
                                            if (!pressed) return;
                                            const p = mapToItem(scroller, mouse.x, mouse.y);
                                            if (armed && !editList.picked && Math.hypot(p.x - origin.x, p.y - origin.y) >= Qt.styleHints.startDragDistance) {
                                                armed = false;
                                                grip.forceActiveFocus(Qt.MouseFocusReason);
                                                editList.start(editRow.modelData, true);
                                            }
                                            if (editRow.lifted && editList.pointerMode) editList.preview(p);
                                        }
                                        onReleased: mouse => {
                                            if (!editRow.lifted || !editList.pointerMode) return;
                                            editList.preview(mapToItem(scroller, mouse.x, mouse.y));
                                            editList.commit();
                                        }
                                        onCanceled: editList.clear()
                                    }
                                }
                                ColumnLayout {
                                    Layout.fillWidth: true
                                    spacing: 0
                                    Text {
                                        Layout.fillWidth: true
                                        text: editRow.title
                                        font.weight: Font.DemiBold
                                        font.family: controls.theme.fontFamily
                                        font.pixelSize: controls.theme.typeScale.control
                                        color: editRow.lifted ? controls.theme.berry : controls.theme.ink
                                        wrapMode: Text.Wrap
                                    }
                                    Text {
                                        id: slotLabel
                                        objectName: "slot_" + editRow.modelData
                                        Layout.fillWidth: true
                                        text: editRow.hidden ? qsTr("숨김")
                                            : editRow.slot < 0 ? qsTr("현재 사용 불가")
                                            : controls.foldedShortcuts ? (editRow.slot === 0 ? qsTr("상단") : qsTr("펼치면 표시"))
                                            : editRow.slot < controls.shortcutCapacity ? qsTr("바로 가기 %1").arg(editRow.slot + 1)
                                            : qsTr("더 보기 %1").arg(editRow.slot + 1 - controls.shortcutCapacity)
                                        color: controls.theme.secondary
                                        font.family: controls.theme.fontFamily
                                        font.pixelSize: controls.theme.typeScale.caption
                                        wrapMode: Text.Wrap
                                    }
                                }
                                ActionButton {
                                    objectName: "visibility_" + editRow.modelData
                                    enabled: !controls.lockedShortcut(editRow.modelData)
                                    plain: !contrastMode
                                    text: !enabled ? qsTr("필수") : editRow.hidden ? qsTr("보이기") : qsTr("숨기기")
                                    label: editRow.title + " " + (!enabled ? qsTr("항상 표시") : qsTr("표시"))
                                    Accessible.checkable: true
                                    Accessible.checked: !editRow.hidden
                                    onClicked: {
                                        const key = editRow.modelData;
                                        const hidden = controls.hiddenShortcuts;
                                        controls.theme.setOption("controlCenterHidden", hidden.includes(key)
                                            ? hidden.filter(id => id !== key) : hidden.concat(key));
                                    }
                                }
                            }
                        }
                    }
                    ActionButton {
                        objectName: "resetShortcuts"
                        Layout.fillWidth: true
                        text: "기본값 복원"
                        onClicked: controls.theme.setOptions({controlCenterShortcuts: SettingsSchema.defaultShortcuts.slice(), controlCenterHidden: []})
                    }
                }
            }
            ShortcutGrid {
                objectName: "shellPageShortcuts"
                visible: !controls.settings && !controls.foldedShortcuts
                keys: controls.settings || controls.foldedShortcuts ? [] : controls.visibleShortcuts.slice(0, controls.shortcutCapacity)
            }

            Loader {
                Layout.fillWidth: true
                active: !controls.settings && !!controls.stateModel.trayParentWindow
                    && (!controls.foldedShortcuts || controls.moreExpanded)
                visible: active
                sourceComponent: TrayDrawer {
                    theme: controls.theme
                    panelWindow: controls.stateModel.trayParentWindow
                }
            }

            DisclosureRow {
                id: moreToggle
                objectName: "moreShortcutsToggle"
                visible: controls.tools && !controls.foldedShortcuts
                    && ((!controls.settings && controls.visibleShortcuts.length > controls.shortcutCapacity) || !!controls.stateModel.sessionExtras)
                text: controls.settings ? qsTr("클립보드와 세션 도구") : "더 보기"
                label: controls.settings ? text : controls.moreExpanded ? "바로 가기 접기" : "바로 가기 더 보기"
                note: ""
                symbol: "apps"
                expanded: controls.moreExpanded
                onClicked: controls.moreExpanded = !controls.moreExpanded
            }

            Reveal {
                id: moreSection
                objectName: "moreShortcuts"
                expanded: controls.moreExpanded
                opener: () => { controls.moreExpanded = true; }
                onSettled: sessionCard.scrollIntoView()
                FirstUseLoader {
                    id: secondaryGrid
                    readonly property bool deferredDisclosure: true
                    requested: !controls.settings && moreSection.expanded
                    visible: active && !controls.settings
                    sourceComponent: ShortcutGrid {
                        objectName: "secondaryShortcuts"
                        keys: controls.visibleShortcuts.slice(controls.foldedShortcuts ? 1 : controls.shortcutCapacity)
                    }
                }
                // Clipboard history, the input candidate window and window previews.
                Loader {
                    id: sessionCard
                    objectName: "sessionExtrasLoader"
                    Layout.fillWidth: true
                    // Keep the shared session state running, but construct its
                    // expensive UI only on disclosure or a direct clipboard request.
                    active: false
                    visible: active
                    readonly property bool hasExtras: !!controls.stateModel.sessionExtras
                    readonly property bool requested: moreSection.expanded
                        || Number(controls.stateModel.sessionExtrasRequest) > 0
                    function syncActivation() {
                        const next = hasExtras && (active || requested);
                        if (active !== next) active = next;
                    }
                    onHasExtrasChanged: syncActivation()
                    onRequestedChanged: syncActivation()
                    Component.onCompleted: syncActivation()
                    property int handledRequest: 0
                    property bool scrollPending: false
                    function revealRequested() {
                        const request = Number(controls.stateModel.sessionExtrasRequest) || 0;
                        if (!item || !request || request === handledRequest) return;
                        handledRequest = request;
                        scrollPending = true;
                        controls.moreExpanded = true;
                        Qt.callLater(scrollIntoView);
                    }
                    // Waits for "더 보기" to finish opening before scrolling.
                    function scrollIntoView() {
                        if (!scrollPending || !item || !visible || moreSection.transition.running
                                || moreSection.reveal < 1) return;
                        scrollPending = false;
                        const y = sessionCard.mapToItem(contents, 0, 0).y;
                        scroller.contentY = Math.max(0, Math.min(y, scroller.contentHeight - scroller.height));
                        if (controls.stateModel.sessionExtrasFocusRequested === true)
                            controls.focusControl(item.extras.recording ? "clipboardHistorySearch" : "clipboardRecordingToggle");
                    }
                    onActiveChanged: if (!active) {
                        handledRequest = 0;
                        scrollPending = false;
                    }
                    onLoaded: Qt.callLater(sessionCard.revealRequested)
                    Connections {
                        target: controls.stateModel
                        ignoreUnknownSignals: true
                        function onSessionExtrasRequestChanged() { sessionCard.revealRequested(); }
                    }
                    sourceComponent: SessionExtrasCard {
                        theme: controls.theme
                        extras: controls.stateModel.sessionExtras
                        stateModel: controls.stateModel
                        artwork: controls.stateModel.shellMedia ? controls.stateModel.shellMedia.artworkUrl || "" : ""
                    }
                }
            }

            DisclosureRow {
                id: accessibilityToggle
                objectName: "quickAccessibilityToggle"
                visible: !controls.compact && controls.general && controls.accessibilityAvailable
                text: qsTr("접근성")
                label: controls.accessibilityExpanded ? qsTr("접근성 접기") : qsTr("접근성 열기")
                symbol: "configure"
                expanded: controls.accessibilityExpanded
                onClicked: controls.accessibilityExpanded = !controls.accessibilityExpanded
            }
            LazyReveal {
                objectName: "quickAccessibilitySection"
                expanded: controls.accessibilityExpanded && accessibilityToggle.visible
                opener: () => { controls.accessibilityExpanded = true; }
                Group {
                    theme: controls.theme
                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 4
                        Text {
                            Layout.fillWidth: true
                            Layout.margins: 12
                            text: qsTr("마시멜로 셸의 화면과 움직임을 조절합니다.")
                            color: controls.theme.secondary
                            font.family: controls.theme.fontFamily
                            font.pixelSize: controls.theme.typeScale.caption
                            wrapMode: Text.Wrap
                        }
                        ListRow {
                            objectName: "quickHighContrast"
                            theme: controls.theme
                            toggle: true
                            text: qsTr("고대비 모드")
                            current: controls.accessibilityOptions.highContrast === true
                            enabled: controls.accessibilityWritable
                            onClicked: controls.setAccessibilityOption("highContrast", !current)
                        }
                        ListRow {
                            objectName: "quickReduceTransparency"
                            theme: controls.theme
                            toggle: true
                            text: qsTr("투명도 줄이기")
                            current: controls.accessibilityOptions.reduceTransparency === true
                            enabled: controls.accessibilityWritable
                            onClicked: controls.setAccessibilityOption("reduceTransparency", !current)
                        }
                        ListRow {
                            objectName: "quickReducedMotion"
                            theme: controls.theme
                            toggle: true
                            text: qsTr("움직임 줄이기")
                            note: controls.accessibilityOptions.animationsEnabled === false ? qsTr("애니메이션 꺼짐") : qsTr("페이드만 사용")
                            current: controls.accessibilityOptions.reducedMotion === true
                            enabled: controls.accessibilityWritable && controls.accessibilityOptions.animationsEnabled === true
                            onClicked: controls.setAccessibilityOption("reducedMotion", !current)
                        }
                        Text {
                            Layout.fillWidth: true
                            Layout.leftMargin: 12
                            Layout.rightMargin: 12
                            text: qsTr("글자 크기 · %1%").arg(Math.round((controls.accessibilityOptions.textScale || 1) * 100))
                            color: controls.theme.ink
                            font.family: controls.theme.fontFamily
                            font.pixelSize: controls.theme.typeScale.control
                            wrapMode: Text.Wrap
                            Accessible.role: Accessible.Heading
                        }
                        GridLayout {
                            Layout.fillWidth: true
                            Layout.margins: 12
                            columns: width >= 320 ? 4 : 2
                            uniformCellWidths: true
                            Repeater {
                                model: [0.9,1,1.15,1.3]
                                ActionButton {
                                    required property real modelData
                                    objectName: "quickTextScale-" + Math.round(modelData * 100)
                                    Layout.fillWidth: true
                                    Layout.preferredWidth: 1
                                    text: Math.round(modelData * 100) + "%"
                                    label: qsTr("글자 크기 %1%").arg(Math.round(modelData * 100))
                                    accent: controls.accessibilityOptions.textScale === modelData
                                    Accessible.role: Accessible.RadioButton
                                    Accessible.checkable: true
                                    Accessible.checked: accent
                                    enabled: controls.accessibilityWritable
                                    onClicked: if (!accent) controls.setAccessibilityOption("textScale",modelData)
                                }
                            }
                        }
                        Text {
                            objectName: "quickAccessibilitySaveStatus"
                            Layout.fillWidth: true
                            Layout.margins: 12
                            visible: text !== ""
                            text: controls.theme.settingsWritable === false ? qsTr("설정을 저장할 수 없습니다. 모양 설정에서 복구하세요.")
                                : controls.theme.savingSettings === true ? qsTr("저장 중…")
                                : controls.theme.saveStatus === "failed" ? qsTr("저장 실패. 다시 시도하세요.") : ""
                            color: controls.theme.secondary
                            font.family: controls.theme.fontFamily
                            font.pixelSize: controls.theme.typeScale.caption
                            wrapMode: Text.Wrap
                            Accessible.role: Accessible.StaticText
                        }
                    }
                }
            }

            DisclosureRow {
                id: favoriteFoldersToggle
                objectName: "favoriteFoldersToggle"
                visible: !controls.compact && controls.tools
                text: qsTr("즐겨찾는 폴더")
                label: controls.favoriteFoldersExpanded ? qsTr("즐겨찾는 폴더 접기") : qsTr("즐겨찾는 폴더 보기")
                symbol: "home"
                expanded: controls.favoriteFoldersExpanded
                onClicked: controls.favoriteFoldersExpanded = !controls.favoriteFoldersExpanded
            }
            LazyReveal {
                id: favoriteFoldersSection
                expanded: controls.favoriteFoldersExpanded
                // The recent file list reads and edits the same favorites.
                wanted: controls.recentFilesExpanded
                opener: () => { controls.favoriteFoldersExpanded = true; }
                FavoriteFoldersCard {
                    objectName: "favoriteFoldersCard"
                    theme: controls.theme
                    requested: controls.visible && controls.favoriteFoldersExpanded
                }
            }

            DisclosureRow {
                id: recentFilesToggle
                objectName: "recentFilesToggle"
                visible: !controls.compact && controls.tools
                text: "최근 파일"
                label: controls.recentFilesExpanded ? "최근 파일 접기" : "최근 파일 보기"
                symbol: "list"
                expanded: controls.recentFilesExpanded
                onClicked: controls.recentFilesExpanded = !controls.recentFilesExpanded
            }
            LazyReveal {
                expanded: controls.recentFilesExpanded
                opener: () => { controls.recentFilesExpanded = true; }
                RecentFilesCard {
                    theme: controls.theme
                    requested: controls.visible && controls.recentFilesExpanded
                    favoriteFolders: favoriteFoldersSection.page?.folders ?? []
                    favoriteReady: favoriteFoldersSection.page?.canAccept === true
                    addFavoriteFolder: path => {
                        const card = favoriteFoldersSection.page;
                        if (!controls.visible || !controls.recentFilesExpanded || !card || !card.canAccept)
                            return false;
                        controls.favoriteFoldersExpanded = true;
                        // Show the existing writer's status and resulting list.
                        // Keep the recent list open, so the user can return to it.
                        controls.focusControl("favoriteFoldersToggle");
                        return card.addPath(path);
                    }
                }
            }

            DisclosureRow {
                id: autoLockToggle
                objectName: "autoLockToggle"
                visible: !controls.compact && controls.general && controls.autoLock !== null
                text: qsTr("자동 잠금")
                label: text
                symbol: "lock"
                expanded: controls.autoLockExpanded
                onClicked: controls.autoLockExpanded = !controls.autoLockExpanded
            }
            LazyReveal {
                expanded: controls.autoLockExpanded && autoLockToggle.visible
                opener: () => { controls.autoLockExpanded = true; }
                AutoLockCard {
                    theme: controls.theme
                    policy: controls.autoLock
                }
            }

            DisclosureRow {
                id: systemTimeToggle
                objectName: "systemTimeToggle"
                visible: !controls.compact && controls.general && controls.stateModel.standaloneMode === true
                text: qsTr("날짜와 시간")
                label: text
                symbol: "calendar"
                expanded: controls.systemTimeExpanded
                onClicked: controls.systemTimeExpanded = !controls.systemTimeExpanded
            }
            LazyReveal {
                expanded: controls.systemTimeExpanded && systemTimeToggle.visible
                opener: () => { controls.systemTimeExpanded = true; }
                SystemTimeCard {
                    objectName: "systemTimeCard"
                    theme: controls.theme
                    requested: controls.visible && controls.systemTimeExpanded && systemTimeToggle.visible
                }
            }

            DisclosureRow {
                id: systemUpdatesToggle
                objectName: "systemUpdatesToggle"
                visible: !controls.compact && controls.general && controls.stateModel.standaloneMode === true
                text: qsTr("시스템 업데이트")
                label: controls.systemUpdatesExpanded ? qsTr("시스템 업데이트 접기") : qsTr("시스템 업데이트 확인")
                symbol: "restart"
                expanded: controls.systemUpdatesExpanded
                onClicked: controls.systemUpdatesExpanded = !controls.systemUpdatesExpanded
            }
            LazyReveal {
                expanded: controls.systemUpdatesExpanded && systemUpdatesToggle.visible
                opener: () => { controls.systemUpdatesExpanded = true; }
                SystemUpdatesCard {
                    objectName: "systemUpdatesCard"
                    theme: controls.theme
                    launcher: controls.stateModel.appLauncher || null
                    requested: controls.visible && controls.systemUpdatesExpanded && systemUpdatesToggle.visible
                }
            }

            DisclosureRow {
                id: fileBackupToggle
                objectName: "fileBackupToggle"
                visible: controls.settings && controls.general
                text: qsTr("파일 백업")
                label: expanded ? qsTr("파일 백업 접기") : qsTr("파일 백업 예약과 마지막 성공 확인")
                symbol: "restore"
                expanded: controls.fileBackupExpanded
                onClicked: controls.fileBackupExpanded = !controls.fileBackupExpanded
            }
            LazyReveal {
                expanded: controls.fileBackupExpanded && fileBackupToggle.visible
                opener: () => { controls.fileBackupExpanded = true; }
                FileBackupCard {
                    objectName: "fileBackupCard"
                    theme: controls.theme
                    requested: controls.visible && controls.fileBackupExpanded && fileBackupToggle.visible
                    clock: controls.stateModel.clock ?? null
                    // A read-only status display needs no power permission.
                    // Defer on observed sleep/lock, not on missing telemetry.
                    sessionActive: Standalone.idleSessionAllowed(controls.stateModel.taskMonitor?.sessionLifecycle,
                        false, controls.stateModel.lockRouter?.lockState, controls.stateModel.lockRouter?.pending)
                }
            }

            DisclosureRow {
                id: diskSpaceToggle
                objectName: "diskSpaceToggle"
                visible: controls.settings && controls.general
                text: qsTr("저장 장치별 여유 공간")
                label: expanded ? qsTr("저장 장치별 여유 공간 접기") : qsTr("저장 장치별 여유 공간 보기")
                symbol: "list"
                expanded: controls.diskSpaceExpanded
                onClicked: controls.diskSpaceExpanded = !controls.diskSpaceExpanded
            }
            LazyReveal {
                expanded: controls.diskSpaceExpanded && diskSpaceToggle.visible
                opener: () => { controls.diskSpaceExpanded = true; }
                DiskSpaceCard {
                    objectName: "diskSpaceCard"
                    theme: controls.theme
                    requested: controls.visible && controls.diskSpaceExpanded && diskSpaceToggle.visible
                    sessionActive: Standalone.idleSessionAllowed(controls.stateModel.taskMonitor?.sessionLifecycle,
                        false, controls.stateModel.lockRouter?.lockState, controls.stateModel.lockRouter?.pending)
                }
            }

            DisclosureRow {
                id: diskHealthToggle
                objectName: "diskHealthToggle"
                visible: controls.settings && controls.general
                text: qsTr("디스크 상태")
                label: expanded ? qsTr("디스크 상태 접기") : qsTr("디스크 상태 보기")
                symbol: "heart"
                expanded: controls.diskHealthExpanded
                onClicked: controls.diskHealthExpanded = !controls.diskHealthExpanded
            }
            LazyReveal {
                expanded: controls.diskHealthExpanded && diskHealthToggle.visible
                opener: () => { controls.diskHealthExpanded = true; }
                DiskHealthCard {
                    objectName: "diskHealthCard"
                    theme: controls.theme
                    requested: controls.visible && controls.diskHealthExpanded && diskHealthToggle.visible
                    sessionActive: Standalone.idleSessionAllowed(controls.stateModel.taskMonitor?.sessionLifecycle,
                        false, controls.stateModel.lockRouter?.lockState, controls.stateModel.lockRouter?.pending)
                }
            }

            DisclosureRow {
                id: defaultAppsToggle
                objectName: "defaultAppsToggle"
                visible: !controls.compact && controls.general && controls.stateModel.standaloneMode === true
                text: qsTr("기본 앱과 연결 프로그램")
                label: text
                symbol: "apps"
                expanded: controls.defaultAppsExpanded
                onClicked: controls.defaultAppsExpanded = !controls.defaultAppsExpanded
            }
            LazyReveal {
                expanded: controls.defaultAppsExpanded && defaultAppsToggle.visible
                opener: () => { controls.defaultAppsExpanded = true; }
                Group {
                    id: associations
                    objectName: "defaultAppsCard"
                    theme: controls.theme
                    readonly property bool requested: controls.visible && controls.defaultAppsExpanded && defaultAppsToggle.visible
                    property int generation: 0
                    property string mime: ""
                    property var snapshot: null
                    property string chosen: ""
                    property string message: ""
                    // Only the native helper supports checking and writing a pair together.
                    readonly property bool groupsAvailable: !!associationRequest.daemon
                    readonly property var groups: [
                        {id:"web", label:qsTr("웹 브라우저 (HTTP·HTTPS)"), members:["x-scheme-handler/http", "x-scheme-handler/https"]},
                        {id:"image", label:qsTr("이미지 뷰어 (JPEG·PNG)"), members:["image/jpeg", "image/png"]}
                    ]
                    readonly property var members: groups.find(row => row.id === mime)?.members ?? []
                    readonly property bool grouped: members.length > 0
                    readonly property var types: groupsAvailable ? groups.concat(singleTypes) : singleTypes
                    readonly property var singleTypes: [
                        {id:"x-scheme-handler/https", label:qsTr("웹 링크 (HTTPS)")},
                        {id:"x-scheme-handler/http", label:qsTr("웹 링크 (HTTP)")},
                        {id:"x-scheme-handler/mailto", label:qsTr("이메일 링크")},
                        {id:"inode/directory", label:qsTr("폴더")},
                        {id:"application/pdf", label:qsTr("PDF 문서")},
                        {id:"text/plain", label:qsTr("일반 텍스트")},
                        {id:"image/jpeg", label:qsTr("JPEG 이미지")},
                        {id:"image/png", label:qsTr("PNG 이미지")},
                        {id:"audio/mpeg", label:qsTr("MP3 오디오")},
                        {id:"video/mp4", label:qsTr("MP4 동영상")}
                    ]
                    readonly property bool canApply: requested && !associationRequest.running && !!snapshot && chosen !== ""
                        && snapshot.apps.some(row => row.id === chosen)
                        && (grouped ? groupsAvailable && !confirmed(snapshot, chosen) : snapshot.current?.id !== chosen)

                    function validApp(row) {
                        return row && typeof row.id === "string" && /^[A-Za-z0-9_][A-Za-z0-9_.+-]{0,247}\.desktop$/.test(row.id)
                            && typeof row.label === "string" && row.label.length > 0 && row.label.length <= 320
                            && !/[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]/.test(row.label);
                    }
                    function readSnapshot(value) {
                        if (!value || (value.current !== null && !validApp(value.current))
                                || !Array.isArray(value.apps) || value.apps.length > 100 || !value.apps.every(validApp)
                                || new Set(value.apps.map(row => row.id)).size !== value.apps.length) return null;
                        if (!grouped) return value.mime === mime ? value : null;
                        // Expected IDs are positional. Never reorder, fill in or omit a missing member.
                        if (!groupsAvailable || value.category !== mime || typeof value.truncated !== "boolean"
                                || !Array.isArray(value.types) || value.types.length !== members.length
                                || !Array.isArray(value.byType) || value.byType.length !== members.length
                                || !value.byType.every((row, i) => row && row.mime === members[i] && value.types[i] === row.mime
                                    && (row.current === null || (validApp(row.current)
                                        && ["default", "fallback"].includes(row.current.source))))) return null;
                        // The native category's current mirrors the first type, even for a mixed pair.
                        const first = value.byType[0].current;
                        const mixed = value.byType.some(row => row.current?.id !== first?.id);
                        if (value.current?.id !== first?.id || value.mismatch !== mixed) return null;
                        return {current:mixed ? null : first, mismatch:mixed, byType:value.byType,
                            apps:value.apps, truncated:value.truncated};
                    }
                    function confirmed(row, id) {
                        if (!grouped) return row.current?.id === id;
                        return row.byType.every(item => item.current?.id === id && item.current.source === "default");
                    }
                    function refresh() {
                        if (!requested || associationRequest.running || (grouped && !groupsAvailable)) return false;
                        snapshot = null;
                        chosen = "";
                        message = qsTr("확인하는 중입니다.");
                        associationRequest.generation = generation;
                        associationRequest.kind = "read";
                        if (associationRequest.start(["python3", "-B", Quickshell.shellPath("bridge.py"),
                                grouped ? "default-apps" : "default-app", mime])) return true;
                        message = qsTr("기본 앱을 확인하지 못했습니다. 다시 시도하세요.");
                        return false;
                    }
                    function selectType(value) {
                        if (!requested || associationRequest.running || value === mime || !types.some(row => row.id === value)) return;
                        snapshot = null;
                        mime = value;
                        generation++;
                        refresh();
                    }
                    function apply() {
                        if (!canApply) return false;
                        const command = ["python3", "-B", Quickshell.shellPath("bridge.py"), "set-default-app", mime, chosen];
                        const expected = grouped ? ["--confirm"].concat(snapshot.byType.map(row => row.current?.id ?? ""))
                            : [snapshot.current?.id ?? ""];
                        associationRequest.generation = generation;
                        associationRequest.kind = "write";
                        associationRequest.expected = chosen;
                        message = qsTr("변경하는 중입니다.");
                        if (associationRequest.start(command.concat(expected))) return true;
                        message = qsTr("변경을 시작하지 못했습니다. 다시 시도하세요.");
                        return false;
                    }
                    onRequestedChanged: {
                        generation++;
                        snapshot = null;
                        chosen = "";
                        message = "";
                        if (requested && !types.some(row => row.id === mime)) mime = types[0].id;
                        if (requested && !associationRequest.running) refresh();
                    }
                    BridgeProcess {
                        id: associationRequest
                        objectName: "defaultAppsRequest"
                        // The native group checks two effective defaults both before and after writing.
                        timeoutMs: associations.grouped ? 20000 : 10000
                        property int generation: -1
                        property string kind: ""
                        property string expected: ""
                        onFinished: result => {
                            if (!associations.requested) return;
                            if (generation !== associations.generation) {
                                Qt.callLater(associations.refresh);
                                return;
                            }
                            associations.chosen = "";
                            const observed = result.ok ? associations.readSnapshot(result.value) : null;
                            if (!observed || (kind === "write" && !associations.confirmed(observed, expected))) {
                                associations.snapshot = null;
                                const uncertain = kind === "write" && associations.grouped;
                                associations.message = (!result.ok && result.message) || (uncertain
                                    ? qsTr("두 형식 모두 변경됐는지 확인하지 못했습니다. 새로 고침하세요.")
                                    : qsTr("기본 앱을 확인하지 못했습니다. 새로 고침하세요."));
                                return;
                            }
                            associations.snapshot = observed;
                            associations.message = kind === "write" ? qsTr("기본 앱을 변경했습니다.")
                                : observed.apps.length ? "" : qsTr("선택할 수 있는 연결 프로그램이 없습니다.");
                        }
                    }
                    ColumnLayout {
                        id: associationForm
                        Layout.fillWidth: true
                        Layout.margins: Design.spacing[2]
                        spacing: Design.spacing[1]
                        readonly property var byType: associations.grouped ? associations.snapshot?.byType ?? [] : []
                        // Hide desktop IDs in the common case, not when two
                        // apps (including a current-only one) share a name.
                        readonly property var ambiguous: {
                            const ids = new Map(), names = new Set();
                            if (byType.length && associations.snapshot) {
                                for (const app of associations.snapshot.apps.concat(byType.map(row => row.current))) {
                                    if (!app) continue;
                                    if (ids.has(app.label) && ids.get(app.label) !== app.id) names.add(app.label);
                                    ids.set(app.label, app.id);
                                }
                            }
                            return names;
                        }
                        function appName(app) {
                            return byType.length && !ambiguous.has(app.label) ? app.label : app.label + " (" + app.id + ")";
                        }
                        function effectiveName(app) {
                            if (!app) return qsTr("지정되지 않음");
                            return app.source === "fallback" ? qsTr("%1 (자동 선택)").arg(appName(app)) : appName(app);
                        }
                        function currentText() {
                            const value = associations.snapshot;
                            if (!value) return qsTr("현재 기본 앱: 확인되지 않음");
                            if (!byType.length || (!value.mismatch && byType.every(row => row.current?.source === byType[0].current?.source))) {
                                if (value.current?.source === "fallback") return qsTr("자동 선택: %1").arg(appName(value.current));
                                return qsTr("현재 기본 앱: %1").arg(effectiveName(value.current));
                            }
                            const lines = byType.map(row => {
                                const format = associations.singleTypes.find(item => item.id === row.mime);
                                return qsTr("%1: %2").arg(format.label).arg(effectiveName(row.current));
                            });
                            if (value.mismatch) lines.unshift(qsTr("형식마다 연결된 앱이 다릅니다."));
                            return lines.join("\n");
                        }
                        ToolLabel {
                            theme: controls.theme
                            text: associations.grouped ? qsTr("따로 설정하려면 목록에서 한 형식만 선택하세요.")
                                : qsTr("선택한 형식의 기본 앱만 변경합니다.")
                        }
                        ToolChoice {
                            objectName: "defaultAppType"
                            theme: controls.theme
                            label: associations.groupsAvailable ? qsTr("기본 앱 종류 또는 파일 형식") : qsTr("파일 형식 또는 링크")
                            model: associations.types
                            currentIndex: associations.types.findIndex(row => row.id === associations.mime)
                            enabled: associations.requested && !associationRequest.running
                            onActivated: associations.selectType(currentValue)
                        }
                        ToolLabel {
                            objectName: "defaultAppCurrent"
                            theme: controls.theme
                            text: associationForm.currentText()
                        }
                        ToolLabel {
                            objectName: "defaultAppTruncated"
                            theme: controls.theme
                            visible: associations.snapshot?.truncated === true
                            text: qsTr("연결 가능한 앱이 많아 일부만 표시합니다.")
                        }
                        ToolChoice {
                            id: associationChoice
                            objectName: "defaultAppChoice"
                            theme: controls.theme
                            label: qsTr("연결 프로그램 선택")
                            model: [{id:"", label:qsTr("연결 프로그램 선택")}].concat(associations.snapshot
                                ? associations.snapshot.apps.map(row => ({id:row.id, label:associationForm.appName(row)})) : [])
                            currentIndex: Math.max(0, model.findIndex(row => row.id === associations.chosen))
                            enabled: associations.requested && !associationRequest.running && !!associations.snapshot && associations.snapshot.apps.length > 0
                            onActivated: associations.chosen = currentValue
                        }
                        ToolLabel {
                            id: associationConfirmation
                            objectName: "defaultAppConfirmation"
                            theme: controls.theme
                            visible: associations.grouped && associations.canApply
                            text: qsTr("%1 모두에 적용: %2")
                                .arg(associations.mime === "web" ? qsTr("HTTP·HTTPS") : qsTr("JPEG·PNG"))
                                .arg(associationChoice.currentText)
                        }
                        TouchButton {
                            objectName: "defaultAppApply"
                            theme: controls.theme
                            Layout.fillWidth: true
                            text: associations.grouped ? qsTr("두 형식에 적용") : qsTr("기본 앱으로 지정")
                            label: associationConfirmation.visible ? text + " · " + associationConfirmation.text : text
                            enabled: associations.canApply
                            strong: enabled
                            disabledReason: associationRequest.running || !associations.snapshot?.apps.length ? associations.message
                                : !associations.chosen ? qsTr("먼저 앱을 선택하세요.") : qsTr("이미 기본 앱입니다.")
                            onClicked: associations.apply()
                        }
                        TouchButton {
                            objectName: "defaultAppRefresh"
                            theme: controls.theme
                            Layout.fillWidth: true
                            text: qsTr("새로 고침")
                            plain: true
                            enabled: associations.requested && !associationRequest.running
                            onClicked: associations.refresh()
                        }
                        ToolLabel {
                            objectName: "defaultAppMessage"
                            theme: controls.theme
                            visible: associations.message !== ""
                            text: associations.message
                            Accessible.role: Accessible.AlertMessage
                        }
                    }
                }
            }

            DisclosureRow {
                id: magnifierToggle
                objectName: "magnifierToggle"
                visible: !controls.compact && controls.general && controls.stateModel.magnifierAvailable === true
                text: qsTr("화면 돋보기")
                label: text
                symbol: "search"
                expanded: controls.magnifierExpanded
                onClicked: controls.magnifierExpanded = !controls.magnifierExpanded
            }
            LazyReveal {
                expanded: controls.magnifierExpanded && magnifierToggle.visible
                opener: () => { controls.magnifierExpanded = true; }
                MagnifierCard {
                    objectName: "magnifierCard"
                    theme: controls.theme
                    requested: controls.visible && controls.magnifierExpanded && magnifierToggle.visible
                }
            }

            // This is independent of the Wi-Fi tile: wired and virtual
            // interfaces are visible even without a wireless adapter.
            DisclosureRow {
                id: networkInfoToggle
                objectName: "networkInfoToggle"
                visible: !controls.compact && controls.network
                text: qsTr("네트워크 정보")
                label: controls.networkInfoExpanded ? qsTr("네트워크 정보 접기") : qsTr("네트워크 정보 열기")
                symbol: "configure"
                filled: false
                expanded: controls.networkInfoExpanded
                onClicked: controls.networkInfoExpanded = !controls.networkInfoExpanded
            }
            LazyReveal {
                expanded: controls.networkInfoExpanded
                opener: () => { controls.networkInfoExpanded = true; }
                NetworkInfoCard {
                    objectName: "networkInfoCard"
                    theme: controls.theme
                    requested: controls.visible && controls.networkInfoExpanded
                }
            }
            // Wired IPv4/DNS under the network details. It reads once when the
            // section opens and stays hidden without the standalone daemon,
            // NetworkManager or a wired device.
            LazyReveal {
                expanded: controls.networkInfoExpanded
                opener: () => { controls.networkInfoExpanded = true; }
                WiredSettingsCard {
                    objectName: "wiredSettingsCard"
                    theme: controls.theme
                    requested: controls.visible && controls.networkInfoExpanded
                }
            }

            // ── 기기 정보와 문제 해결 (closed by default) ──────────────────
            DisclosureRow {
                id: infoToggle
                objectName: "deviceInfoToggle"
                visible: !controls.compact && controls.hardware
                text: controls.settings ? qsTr("화면 · 입력 · 기기 정보") : "기기 정보와 문제 해결"
                label: controls.settings ? text : controls.infoExpanded ? "기기 정보와 문제 해결 접기" : "기기 정보와 문제 해결 열기"
                symbol: "configure"
                filled: false
                expanded: controls.infoExpanded
                onClicked: controls.infoExpanded = !controls.infoExpanded
            }

            LazyReveal {
                id: infoSection
                objectName: "deviceInfoSection"
                expanded: controls.infoExpanded && infoToggle.visible
                opener: () => { controls.infoExpanded = true; }
                // Display rows follow a visit, not a build: focusControl() may
                // build this section just to find a named settings shortcut.
                property bool displayRowsBuilt: false
                onExpandedChanged: if (expanded) displayRowsBuilt = true
                readonly property bool displayRowsRequested: expanded || displayRowsBuilt

                ColumnLayout {
                    property alias decision: displayDecision
                    property alias revertButton: displayRevert
                    property alias keepButton: displayKeep
                    property alias storageRefreshButton: externalStorageRefresh
                    property alias storageUnlock: externalUnlock
                    spacing: 8
                    Group {
                        objectName: "keyboardShortcutsGroup"
                        theme: controls.theme
                        ListRow {
                            objectName: "openShortcutGuide"
                            theme: controls.theme
                            text: "키보드 단축키"
                            symbol: "input-keyboard"
                            divider: false
                            Accessible.description: "기본으로 쓸 수 있는 단축키를 봅니다."
                            onClicked: controls.stateModel.openPage("shortcuts")
                        }
                    }

                    DisclosureRow {
                        objectName: "inputCheckToggle"
                        text: qsTr("키보드·마우스 테스트")
                        symbol: "input-keyboard"
                        expanded: controls.inputCheckExpanded
                        onClicked: controls.inputCheckExpanded = !controls.inputCheckExpanded
                    }
                    LazyReveal {
                        expanded: controls.inputCheckExpanded && controls.infoExpanded
                        opener: () => { controls.inputCheckExpanded = true; }
                        InputCheckCard {
                            objectName: "inputCheckCard"
                            theme: controls.theme
                            requested: controls.visible && controls.infoExpanded && controls.inputCheckExpanded
                        }
                    }

                    DisclosureRow {
                        objectName: "pointerSettingsToggle"
                        visible: controls.pointerSettingsAvailable
                        text: "마우스·터치패드 설정"
                        symbol: "configure"
                        expanded: controls.pointerSettingsExpanded
                        onClicked: controls.pointerSettingsExpanded = !controls.pointerSettingsExpanded
                    }
                    LazyReveal {
                        expanded: controls.pointerSettingsAvailable && controls.pointerSettingsExpanded && controls.infoExpanded
                        opener: () => { controls.pointerSettingsExpanded = true; }
                        PointerSettingsCard {
                            objectName: "pointerSettingsCard"
                            theme: controls.theme
                            requested: controls.visible && controls.infoExpanded && controls.pointerSettingsAvailable
                                && controls.pointerSettingsExpanded
                        }
                    }

                    Group {
                        theme: controls.theme
                        visible: controls.hasSystemPages
                        // Keep the actual system settings route, with names people can read.
                        Item {
                            id: shortcuts
                            Layout.fillWidth: true
                            implicitHeight: shortcutColumn.implicitHeight + 28
                            ColumnLayout {
                                id: shortcutColumn
                                anchors.left: parent.left
                                anchors.right: parent.right
                                anchors.top: parent.top
                                anchors.margins: 14
                                spacing: 8
                                Text {
                                    Layout.fillWidth: true
                                    text: "기기 설정"
                                    color: controls.theme.ink
                                    font.family: controls.theme.fontFamily
                                    font.variableAxes: controls.theme.fontAxes(Font.Bold)
                                    font.weight: Font.Bold
                                    font.pixelSize: controls.theme.typeScale.control
                                    Accessible.role: Accessible.Heading
                                }
                                GridLayout {
                                    objectName: "systemSettingsShortcuts"
                                    Layout.fillWidth: true
                                    columns: width >= 260 ? 2 : 1
                                    columnSpacing: 8
                                    rowSpacing: 8
                                    Repeater {
                                        model: controls.systemPages
                                        ActionButton {
                                            required property var modelData
                                            objectName: modelData[0]
                                            visible: controls.modules.includes(modelData[0])
                                            Layout.fillWidth: true
                                            Layout.preferredWidth: 1
                                            filled: false
                                            text: modelData[1]
                                            symbol: modelData[2]
                                            label: modelData[1] + " 설정 열기"
                                            Accessible.description: "시스템 설정에서 자세한 내용을 조절합니다."
                                            onClicked: controls.openModule(modelData[0])
                                        }
                                    }
                                }
                            }
                        }
                    }

                    DisclosureRow {
                        id: startupToggle
                        objectName: "startupAppsToggle"
                        visible: controls.stateModel.startupAppsAvailable === true
                        text: qsTr("자동 시작 앱")
                        label: text
                        symbol: "apps"
                        expanded: controls.startupAppsExpanded
                        onClicked: controls.startupAppsExpanded = !controls.startupAppsExpanded
                    }
                    LazyReveal {
                        expanded: controls.startupAppsExpanded && startupToggle.visible && controls.infoExpanded
                        opener: () => { controls.startupAppsExpanded = true; }
                        Group {
                            id: startupCard
                            objectName: "startupAppsCard"
                            theme: controls.theme
                            readonly property bool requested: controls.visible && controls.infoExpanded && controls.startupAppsExpanded && startupToggle.visible
                            property int generation: 0
                            property var snapshot: null
                            property string choice: ""
                            property string message: ""
                            function validRow(row) {
                                return row && typeof row.id === "string" && /^[A-Za-z0-9_][A-Za-z0-9_.+-]{0,247}\.desktop$/.test(row.id)
                                    && typeof row.label === "string" && row.label.length > 0 && row.label.length <= 320
                                    && !/[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]/.test(row.label);
                            }
                            function valid(value) {
                                if (!value || !Array.isArray(value.selected) || value.selected.length > 20
                                        || !Array.isArray(value.apps) || value.apps.length > 300 || typeof value.truncated !== "boolean"
                                        || !value.selected.every(row => validRow(row) && typeof row.available === "boolean")
                                        || !value.apps.every(validRow)) return false;
                                const ids = value.selected.concat(value.apps).map(row => row.id);
                                return new Set(ids).size === ids.length;
                            }
                            function start(kind, key) {
                                if (!requested || startupRequest.running) return false;
                                const args = ["python3", "-B", Quickshell.shellPath("bridge.py"), "startup-apps"];
                                let expected = [];
                                if (kind !== "list") {
                                    if (!snapshot || !["add", "remove"].includes(kind)) return false;
                                    expected = snapshot.selected.map(row => row.id);
                                    if (kind === "add" && (expected.length >= 20 || !snapshot.apps.some(row => row.id === key))) return false;
                                    if (kind === "remove" && !expected.includes(key)) return false;
                                    args.push(kind, key, JSON.stringify(expected));
                                }
                                startupRequest.generation = generation;
                                startupRequest.kind = kind;
                                startupRequest.expected = kind === "add" ? expected.concat([key])
                                    : kind === "remove" ? expected.filter(id => id !== key) : [];
                                choice = "";
                                message = qsTr("확인하는 중입니다.");
                                if (startupRequest.start(args)) return true;
                                snapshot = null;
                                message = qsTr("요청을 시작하지 못했습니다. 다시 시도하세요.");
                                return false;
                            }
                            onRequestedChanged: {
                                generation++;
                                snapshot = null;
                                choice = "";
                                message = "";
                                if (requested && !startupRequest.running) start("list", "");
                            }
                            BridgeProcess {
                                id: startupRequest
                                objectName: "startupAppsRequest"
                                timeoutMs: 10000
                                property int generation: -1
                                property string kind: ""
                                property var expected: []
                                onFinished: result => {
                                    if (!startupCard.requested) return;
                                    if (generation !== startupCard.generation) {
                                        Qt.callLater(() => startupCard.start("list", ""));
                                        return;
                                    }
                                    if (!result.ok || !startupCard.valid(result.value)
                                            || (kind !== "list" && JSON.stringify(result.value.selected.map(row => row.id)) !== JSON.stringify(expected))) {
                                        startupCard.snapshot = null;
                                        startupCard.message = result.message || qsTr("자동 시작 목록을 확인하지 못했습니다. 새로 고침하세요.");
                                        return;
                                    }
                                    startupCard.snapshot = result.value;
                                    startupCard.message = kind !== "list" ? qsTr("저장했습니다. 다음 로그인부터 적용됩니다.") : "";
                                }
                            }
                            ColumnLayout {
                                Layout.fillWidth: true
                                Layout.margins: 12
                                spacing: 8
                                ToolLabel {
                                    theme: controls.theme
                                    text: qsTr("이 프로필로 다음 로그인할 때 선택한 앱을 한 번 실행합니다. 지금 실행 중인 앱은 닫지 않습니다.")
                                }
                                ToolLabel {
                                    theme: controls.theme
                                    heading: true
                                    text: startupCard.snapshot ? qsTr("자동 시작 앱 %1/20").arg(startupCard.snapshot.selected.length) : qsTr("자동 시작 앱")
                                }
                                Repeater {
                                    model: startupCard.snapshot ? startupCard.snapshot.selected : []
                                    ColumnLayout {
                                        id: startupRow
                                        required property var modelData
                                        Layout.fillWidth: true
                                        ToolLabel {
                                            theme: controls.theme
                                            text: startupRow.modelData.label + " (" + startupRow.modelData.id + ")"
                                        }
                                        ToolLabel {
                                            theme: controls.theme
                                            visible: !startupRow.modelData.available
                                            text: qsTr("설치된 앱을 찾을 수 없습니다.")
                                        }
                                        TouchButton {
                                            objectName: "startupRemove_" + startupRow.modelData.id
                                            theme: controls.theme
                                            Layout.fillWidth: true
                                            text: qsTr("자동 시작에서 제외")
                                            label: startupRow.modelData.label + " · " + text
                                            enabled: startupCard.requested && !startupRequest.running
                                            onClicked: startupCard.start("remove", startupRow.modelData.id)
                                        }
                                    }
                                }
                                ToolChoice {
                                    objectName: "startupAppChoice"
                                    theme: controls.theme
                                    label: qsTr("자동 시작에 추가할 앱")
                                    model: [{id:"", label:qsTr("앱 선택")}].concat(startupCard.snapshot
                                        ? startupCard.snapshot.apps.map(row => ({id:row.id, label:row.label + " (" + row.id + ")"})) : [])
                                    currentIndex: Math.max(0, model.findIndex(row => row.id === startupCard.choice))
                                    enabled: startupCard.requested && !!startupCard.snapshot && startupCard.snapshot.selected.length < 20 && !startupRequest.running
                                    onActivated: startupCard.choice = currentValue
                                }
                                TouchButton {
                                    objectName: "startupAppAdd"
                                    theme: controls.theme
                                    Layout.fillWidth: true
                                    text: qsTr("자동 시작에 추가")
                                    enabled: startupCard.requested && !!startupCard.snapshot && startupCard.snapshot.selected.length < 20 && startupCard.choice !== "" && !startupRequest.running
                                    onClicked: startupCard.start("add", startupCard.choice)
                                }
                                ToolLabel {
                                    theme: controls.theme
                                    visible: !!startupCard.snapshot && startupCard.snapshot.truncated
                                    text: qsTr("설치된 앱 중 처음 300개를 표시합니다.")
                                }
                                TouchButton {
                                    objectName: "startupAppsRefresh"
                                    theme: controls.theme
                                    Layout.fillWidth: true
                                    text: qsTr("새로 고침")
                                    enabled: startupCard.requested && !startupRequest.running
                                    onClicked: startupCard.start("list", "")
                                }
                                ToolLabel {
                                    theme: controls.theme
                                    visible: startupCard.message !== ""
                                    text: startupCard.message
                                    Accessible.role: Accessible.AlertMessage
                                }
                            }
                        }
                    }

                    Group {
                        objectName: "homeStorageGroup"
                        theme: controls.theme
                        ColumnLayout {
                            Layout.fillWidth: true
                            Layout.margins: 12
                            spacing: 8
                            Text {
                                Layout.fillWidth: true
                                text: qsTr("내 파일 저장 공간")
                                font.family: controls.theme.fontFamily
                                font.pixelSize: controls.theme.typeScale.control
                                color: controls.theme.ink
                                Accessible.role: Accessible.Heading
                                wrapMode: Text.Wrap
                            }
                            Text {
                                objectName: "homeStorageCapacity"
                                Layout.fillWidth: true
                                visible: controls.storageSpace !== null
                                text: controls.storageSpace
                                    ? qsTr("%1 사용 가능 / 전체 %2").arg(Format.storageBytes(controls.storageSpace.available))
                                        .arg(Format.storageBytes(controls.storageSpace.total)) : ""
                                color: controls.theme.ink
                                font.family: controls.theme.fontFamily
                                font.pixelSize: controls.theme.typeScale.control
                                wrapMode: Text.Wrap
                            }
                            StorageMeter {
                                objectName: "homeStorageTrack"
                                fillName: "homeStorageUnavailableFill"
                                theme: controls.theme
                                visible: controls.storageOverview !== null
                                availableFraction: controls.storageOverview?.availableFraction ?? 1
                            }
                            ToolLabel {
                                objectName: "homeStoragePercent"
                                theme: controls.theme
                                visible: controls.storageOverview !== null
                                text: controls.storageOverview
                                    ? qsTr("사용 가능 %1% · 나머지는 사용 중 또는 예약 등").arg(controls.storageOverview.availablePercent) : ""
                            }
                            Text {
                                objectName: "homeStorageMessage"
                                Layout.fillWidth: true
                                visible: text !== ""
                                text: controls.storageMessage || (!controls.storageSpace && !storageRequest.running
                                    ? qsTr("내 파일이 저장되는 공간을 확인합니다.") : "")
                                color: controls.theme.secondary
                                font.family: controls.theme.fontFamily
                                font.pixelSize: controls.theme.typeScale.caption
                                wrapMode: Text.Wrap
                                Accessible.role: Accessible.StaticText
                            }
                            ActionButton {
                                objectName: "homeStorageRefresh"
                                Layout.fillWidth: true
                                enabled: !storageRequest.running
                                text: controls.storageSpace || controls.storageMessage ? qsTr("다시 확인") : qsTr("저장 공간 확인")
                                label: qsTr("내 파일 저장 공간 확인")
                                plain: true
                                onClicked: controls.refreshStorage()
                            }
                            ActionButton {
                                objectName: "homeStorageBreakdownRefresh"
                                Layout.fillWidth: true
                                enabled: !breakdownRequest.running && !storageGroupRequest.running
                                text: breakdownRequest.running ? qsTr("폴더별 용량 확인 중…")
                                    : controls.storageBreakdown ? qsTr("폴더별 용량 다시 확인") : qsTr("폴더별 용량 확인")
                                plain: true
                                onClicked: controls.refreshStorageBreakdown()
                            }
                            Text {
                                Layout.fillWidth: true
                                text: qsTr("홈의 같은 파일시스템에서 확인한 일반 파일의 할당 용량 상위 8곳입니다. 삭제 가능한 용량이나 전체 디스크 사용량은 아닙니다.")
                                wrapMode: Text.Wrap
                                color: controls.theme.secondary
                                font.family: controls.theme.fontFamily
                                font.pixelSize: controls.theme.typeScale.caption
                            }
                            Text {
                                objectName: "homeStorageBreakdownMessage"
                                Layout.fillWidth: true
                                visible: text !== ""
                                text: controls.breakdownMessage
                                wrapMode: Text.Wrap
                                color: controls.theme.secondary
                                font.family: controls.theme.fontFamily
                                font.pixelSize: controls.theme.typeScale.caption
                                Accessible.role: Accessible.StaticText
                            }
                            Repeater {
                                model: controls.storageBreakdown ? controls.storageBreakdown.rows : []
                                ColumnLayout {
                                    id: homeGroupRow
                                    required property var modelData
                                    required property int index
                                    objectName: "homeStorageBreakdownRow-" + index
                                    Layout.fillWidth: true
                                    spacing: 4
                                    Text {
                                        Layout.fillWidth: true
                                        text: modelData.kind === "files" ? qsTr("홈에 직접 있는 파일") : modelData.name
                                        textFormat: Text.PlainText
                                        wrapMode: Text.WrapAnywhere
                                        font.family: controls.theme.fontFamily
                                        font.pixelSize: controls.theme.typeScale.control
                                        color: controls.theme.ink
                                    }
                                    Text {
                                        Layout.fillWidth: true
                                        text: Format.storageBytes(modelData.bytes)
                                        font.family: controls.theme.fontFamily
                                        font.pixelSize: controls.theme.typeScale.caption
                                        color: controls.theme.secondary
                                    }
                                    ActionButton {
                                        objectName: "homeStorageGroupOpen-" + homeGroupRow.index
                                        Layout.fillWidth: true
                                        visible: !!homeGroupRow.modelData.openToken
                                        enabled: !breakdownRequest.running && !storageGroupRequest.running
                                        text: qsTr("폴더 열기")
                                        label: homeGroupRow.modelData.kind === "files" ? qsTr("홈 폴더 열기")
                                            : qsTr("%1 폴더 열기").arg(homeGroupRow.modelData.name)
                                        property var pressedTarget: null
                                        onPressed: pressedTarget = homeGroupRow.modelData
                                        onCanceled: pressedTarget = null
                                        onClicked: {
                                            const target = pressedTarget || homeGroupRow.modelData;
                                            pressedTarget = null;
                                            controls.openStorageGroup(target);
                                        }
                                    }
                                }
                            }
                        }
                    }

                    Group {
                        objectName: "standaloneDisplayGroup"
                        theme: controls.theme
                        visible: controls.stateModel.standaloneMode === true
                        Item {
                            Layout.fillWidth: true
                            implicitHeight: displayHeading.implicitHeight + 24
                            Text {
                                id: displayHeading
                                objectName: "displaySettingsHeading"
                                activeFocusOnTab: controls.settingsMode
                                Rectangle {
                                    anchors.fill: parent
                                    anchors.margins: -4
                                    radius: 4
                                    color: "transparent"
                                    border.color: controls.theme.berry
                                    border.width: controls.theme.highContrast ? 3 : 2
                                    visible: displayHeading.activeFocus
                                }
                                anchors.left: parent.left
                                anchors.right: parent.right
                                anchors.verticalCenter: parent.verticalCenter
                                anchors.margins: 14
                                text: controls.displayLayout.length || controls.displays.length
                                    ? qsTr("연결된 화면 · %1개").arg(controls.displayLayout.length || controls.displays.length)
                                    : qsTr("화면 정보를 아직 받지 못했습니다.")
                                wrapMode: Text.Wrap
                                color: controls.theme.ink
                                font.family: controls.theme.fontFamily
                                font.pixelSize: controls.theme.typeScale.control
                                Accessible.role: Accessible.Heading
                            }
                        }
                        Item {
                            id: displayMap
                            objectName: "standaloneDisplayLayout"
                            Layout.fillWidth: true
                            visible: controls.displayLayout.length > 0
                            Layout.preferredHeight: visible ? 154 : 0
                            implicitHeight: visible ? 154 : 0
                            Accessible.role: Accessible.Graphic
                            Accessible.name: qsTr("화면 배치")
                            readonly property var preview: infoSection.displayRowsRequested ? Standalone.layoutPreview(controls.displayLayout,width,height,12) : []
                            Repeater {
                                model: displayMap.preview
                                Rectangle {
                                    required property var modelData
                                    objectName: "displayLayout-" + modelData.name
                                    x: modelData.x; y: modelData.y
                                    width: modelData.width; height: modelData.height
                                    radius: Math.min(8,width/4,height/4)
                                    color: modelData.name === controls.currentDisplay ? controls.theme.card : "transparent"
                                    border.color: modelData.name === controls.currentDisplay ? controls.theme.ink : controls.theme.secondary
                                    border.width: modelData.name === controls.currentDisplay ? 2 : 1
                                    clip: true
                                    Text {
                                        anchors.centerIn: parent
                                        width: Math.max(0,parent.width-8)
                                        text: controls.displayIdentityName(modelData.name)
                                        textFormat: Text.PlainText
                                        horizontalAlignment: Text.AlignHCenter
                                        elide: Text.ElideRight
                                        color: controls.theme.ink
                                        font.family: controls.theme.fontFamily
                                        font.pixelSize: 11
                                        visible: parent.width>=24 && parent.height>=16
                                    }
                                }
                            }
                        }
                        Repeater {
                            model: infoSection.displayRowsRequested ? controls.displayLayout.filter(row=>!controls.displays.some(detail=>detail.name===row.name)) : []
                            Item {
                                required property var modelData
                                objectName: "standaloneDisplayFallback-" + modelData.name
                                Layout.fillWidth: true
                                implicitHeight: fallbackInfo.implicitHeight + 20
                                Text {
                                    id: fallbackInfo
                                    anchors.left: parent.left
                                    anchors.right: parent.right
                                    anchors.verticalCenter: parent.verticalCenter
                                    anchors.margins: 14
                                    text: controls.displayIdentityName(modelData.name) + (modelData.name===controls.currentDisplay ? qsTr(" · 이 화면") : "")
                                        + "\n" + qsTr("크기 %1 × %2 · 위치 (%3, %4)").arg(modelData.width).arg(modelData.height).arg(modelData.x).arg(modelData.y)
                                    textFormat: Text.PlainText
                                    wrapMode: Text.Wrap
                                    color: controls.theme.secondary
                                    font.family: controls.theme.fontFamily
                                    font.pixelSize: controls.theme.typeScale.caption
                                }
                            }
                        }
                        Repeater {
                            model: infoSection.displayRowsRequested ? controls.displays : []
                            Item {
                                required property var modelData
                                objectName: "standaloneDisplay-" + modelData.name
                                Layout.fillWidth: true
                                implicitHeight: displayInfo.implicitHeight + 20
                                ColumnLayout {
                                    id: displayInfo
                                    anchors.left: parent.left
                                    anchors.right: parent.right
                                    anchors.verticalCenter: parent.verticalCenter
                                    anchors.margins: 14
                                    spacing: 4
                                    Text {
                                        Layout.fillWidth: true
                                        text: controls.displayIdentityName(modelData.name) + (controls.stateModel.targetScreen && controls.stateModel.targetScreen.name === modelData.name ? qsTr(" · 이 화면") : "")
                                        textFormat: Text.PlainText
                                        color: controls.theme.ink
                                        font.family: controls.theme.fontFamily
                                        font.pixelSize: controls.theme.typeScale.control
                                        elide: Text.ElideRight
                                    }
                                    Text {
                                        objectName: "standaloneDisplayMode-" + modelData.name
                                        Layout.fillWidth: true
                                        text: qsTr("%1 × %2 · %3 Hz").arg(modelData.width).arg(modelData.height)
                                            .arg(Math.round(modelData.refreshHz * 100) / 100)
                                            + (modelData.scaleKind === "integer-buffer" ? qsTr(" · 버퍼 배율 %1×").arg(modelData.scale)
                                                : qsTr(" · %1%").arg(Math.round(modelData.scale * 100)))
                                            + (modelData.transform && modelData.transform !== "normal" ? qsTr(" · 변환 %1").arg(modelData.transform) : "")
                                        color: controls.theme.secondary
                                        font.family: controls.theme.fontFamily
                                        font.pixelSize: controls.theme.typeScale.caption
                                        wrapMode: Text.Wrap
                                    }
                                    Text {
                                        readonly property var geometry: controls.displayGeometry(modelData.name)
                                        visible: geometry !== null
                                        Layout.fillWidth: true
                                        text: geometry ? qsTr("크기 %1 × %2 · 위치 (%3, %4)").arg(geometry.width).arg(geometry.height).arg(geometry.x).arg(geometry.y) : ""
                                        color: controls.theme.secondary
                                        font.family: controls.theme.fontFamily
                                        font.pixelSize: controls.theme.typeScale.caption
                                        wrapMode: Text.Wrap
                                    }
                                }
                            }
                        }
                        ActionButton {
                            objectName: "displayIdentify"
                            Layout.fillWidth: true
                            visible: controls.displayIdentityRows.length > 1 && controls.stateModel.displayIdentificationAvailable === true
                            enabled: controls.displayIdentifyReady
                            text: controls.displayIdentifyActive ? qsTr("화면 식별 끝내기") : qsTr("화면 식별")
                            label: controls.displayIdentifyActive ? qsTr("화면 번호 표시 끝내기") : qsTr("각 화면에 번호와 이름을 5초 동안 표시")
                            plain: true
                            onClicked: controls.toggleDisplayIdentification()
                        }
                        ToolLabel {
                            objectName: "displayIdentifyStatus"
                            theme: controls.theme
                            Layout.leftMargin: 14
                            Layout.rightMargin: 14
                            visible: controls.displayIdentifyActive
                            text: qsTr("각 화면의 번호를 배치도와 비교하세요. 5초 후 자동으로 사라집니다.")
                            Accessible.role: Accessible.AlertMessage
                        }
                        ActionButton {
                            objectName: "displayRefresh"
                            Layout.fillWidth: true
                            text: displayPreview.running ? qsTr("화면 설정 확인 중…") : qsTr("화면 설정 다시 확인")
                            plain: true
                            enabled: !displayPreview.running && !displayApply.running && controls.displayRequest === null
                            onClicked: { controls.displayMessage = ""; controls.refreshDisplay(); }
                        }
                        ColumnLayout {
                            Layout.fillWidth: true
                            visible: !!controls.editableOutput
                            enabled: controls.displayDraftEditable
                            // Several screens: choose the one to edit. Each is
                            // its own 48 px row, named as in the identify overlay.
                            Text {
                                objectName: "displaySelectHeading"
                                Layout.fillWidth: true
                                visible: controls.displayOutputs.length > 1
                                text: qsTr("변경할 화면")
                                color: controls.theme.ink
                                font.family: controls.theme.fontFamily
                                font.pixelSize: controls.theme.typeScale.control
                                Accessible.role: Accessible.Heading
                            }
                            Repeater {
                                model: controls.displayOutputs.length > 1 ? controls.displayOutputs : []
                                ActionButton {
                                    required property var modelData
                                    objectName: "displaySelect-" + modelData.name
                                    Layout.fillWidth: true
                                    text: Standalone.displayOutputTitle(modelData, controls.displayIdentityNumber(modelData.name))
                                        + (modelData.name === controls.currentDisplay ? qsTr(" · 이 화면") : "")
                                    accent: controls.selectedDisplayName === modelData.name
                                    Accessible.checkable: true
                                    Accessible.checked: accent
                                    onClicked: controls.selectDisplay(modelData.name)
                                }
                            }
                            Text {
                                Layout.fillWidth: true
                                text: controls.displayModeChoices.length
                                    ? qsTr("%1의 해상도·주사율, 배율과 회전을 선택한 뒤 변경 미리보기를 누르세요.").arg(controls.selectedDisplayName)
                                    : controls.displayOutputs.length > 1
                                    ? qsTr("%1의 배율과 회전을 선택한 뒤 변경 미리보기를 누르세요.").arg(controls.selectedDisplayName)
                                    : qsTr("배율과 회전을 선택한 뒤 변경 미리보기를 누르세요.")
                                textFormat: Text.PlainText
                                font.family: controls.theme.fontFamily
                                font.pixelSize: controls.theme.typeScale.caption
                                color: controls.theme.secondary
                                wrapMode: Text.Wrap
                            }
                            ColumnLayout {
                                Layout.fillWidth: true
                                visible: controls.displayModeChoices.length > 0
                                spacing: 4
                                Text {
                                    font.family: controls.theme.fontFamily
                                    text: qsTr("해상도·주사율")
                                    color: controls.theme.ink
                                    Layout.fillWidth: true
                                }
                                ComboBox {
                                    id: modeSelector
                                    PointerPull { id: modePull; control: modeSelector; theme: controls.theme; pressed: modeSelector.pressed }
                                    z: (modeSelector.pressed || modePull.activeMotion) ? 20 : 0
                                    Translate { id: modeShift; x: modePull.offset.x; y: modePull.offset.y }
                                    Component.onCompleted: {
                                        if (background) background.transform = [modeShift];
                                        if (contentItem) contentItem.transform = [modeShift];
                                    }
                                    objectName: "displayDraftMode"
                                    Layout.fillWidth: true
                                    Accessible.name: qsTr("변경할 해상도와 주사율")
                                    implicitHeight: 48
                                    model: controls.displayModeChoices
                                    textRole: "label"
                                    currentIndex: controls.displayModeChoices.findIndex(item => item.mode === controls.draftDisplayMode)
                                    displayText: controls.displayModeLabel(controls.draftDisplayMode)
                                    delegate: ItemDelegate {
                                        id: modeChoice
                                        readonly property bool visualPressed: pressed || down || modeChoicePull.tracking
                                        down: pressed || modeChoicePull.tracking
                                        z: (visualPressed || modeChoicePull.activeMotion) ? 20 : 0
                                        PointerPull { id: modeChoicePull; control: modeChoice; theme: controls.theme; pressed: modeChoice.pressed || modeChoice.down }
                                        Binding { target: modeChoice.background; property: "scale"; value: modeChoice.visualPressed ? motion.pressedScale : 1; when: modeChoice.background !== null }
                                        Binding { target: modeChoice.contentItem; property: "scale"; value: modeChoice.visualPressed ? motion.pressedScale : 1; when: modeChoice.contentItem !== null }
                                        Component.onCompleted: {
                                            for (const part of [background, contentItem])
                                                if (part) part.transform = [modeChoiceShift];
                                        }
                                        Translate { id: modeChoiceShift; x: modeChoicePull.offset.x; y: modeChoicePull.offset.y }
                                        required property var modelData
                                        width: modeSelector.width
                                        height: 48
                                        text: modelData.label + (modelData.current ? qsTr(" · 현재") : "")
                                    }
                                    onActivated: index => controls.stageDisplay("--mode", controls.displayModeChoices[index].mode)
                                }
                            }
                            GridLayout {
                                Layout.fillWidth: true
                                columns: width >= 440 ? 4 : 2
                                uniformCellWidths: true
                                Repeater {
                                    model: ["normal","90","180","270"]
                                    ActionButton {
                                        required property string modelData
                                        Layout.fillWidth: true
                                        Layout.preferredWidth: 1
                                        text: modelData === "normal" ? "기본 0°" : modelData + "°"
                                        objectName: "displayDraftRotation-" + modelData
                                        accent: controls.draftDisplayRotation === modelData
                                        Accessible.checkable: true
                                        Accessible.checked: accent
                                        onClicked: controls.stageDisplay("--rotation", modelData)
                                    }
                                }
                            }
                            RowLayout {
                                Layout.fillWidth: true
                                Text {
                                    font.family: controls.theme.fontFamily
                                    text: qsTr("배율")
                                    color: controls.theme.ink
                                    Layout.fillWidth: true
                                }
                                ComboBox {
                                    id: scaleSelector
                                    PointerPull { id: scalePull; control: scaleSelector; theme: controls.theme; pressed: scaleSelector.pressed }
                                    z: (scaleSelector.pressed || scalePull.activeMotion) ? 20 : 0
                                    Translate { id: scaleShift; x: scalePull.offset.x; y: scalePull.offset.y }
                                    Component.onCompleted: {
                                        if (background) background.transform = [scaleShift];
                                        if (contentItem) contentItem.transform = [scaleShift];
                                    }
                                    objectName: "displayDraftScale"
                                    Accessible.name: qsTr("변경할 화면 배율")
                                    implicitHeight: 48
                                    model: [1,1.25,1.5,1.75,2,2.5,3]
                                    currentIndex: model.indexOf(controls.draftDisplayScale)
                                    displayText: controls.draftDisplayScale !== null ? Math.round(controls.draftDisplayScale * 100) + "%" : ""
                                    delegate: ItemDelegate {
                                        id: scaleChoice
                                        readonly property bool visualPressed: pressed || down || choicePull.tracking
                                        down: pressed || choicePull.tracking
                                        z: (visualPressed || choicePull.activeMotion) ? 20 : 0
                                        PointerPull { id: choicePull; control: scaleChoice; theme: controls.theme; pressed: scaleChoice.pressed || scaleChoice.down }
                                        Binding { target: scaleChoice.background; property: "scale"; value: scaleChoice.visualPressed ? motion.pressedScale : 1; when: scaleChoice.background !== null }
                                        Binding { target: scaleChoice.contentItem; property: "scale"; value: scaleChoice.visualPressed ? motion.pressedScale : 1; when: scaleChoice.contentItem !== null }
                                        Component.onCompleted: {
                                            for (const part of [background, contentItem])
                                                if (part) part.transform = [choiceShift];
                                        }
                                        Translate { id: choiceShift; x: choicePull.offset.x; y: choicePull.offset.y }
                                        required property real modelData
                                        width: scaleSelector.width
                                        height: 48
                                        text: Math.round(modelData * 100) + "%"
                                    }
                                    onActivated: index => controls.stageDisplay("--scale", model[index])
                                }
                            }
                            // Placement beside another screen (Marshmallow
                            // compositor): 48 px choices, keyboard and touch,
                            // no dragging. Impossible places are disabled.
                            ColumnLayout {
                                objectName: "displayArrange"
                                Layout.fillWidth: true
                                visible: controls.displayArrangeChoices.length > 0
                                spacing: 4
                                Text {
                                    Layout.fillWidth: true
                                    text: qsTr("화면 배치")
                                    color: controls.theme.ink
                                    font.family: controls.theme.fontFamily
                                    Accessible.role: Accessible.Heading
                                }
                                Repeater {
                                    model: controls.displayArrangeChoices
                                    ColumnLayout {
                                        id: arrangeGroup
                                        required property var modelData
                                        readonly property string anchorTitle: controls.displayIdentityName(modelData.anchor)
                                        Layout.fillWidth: true
                                        spacing: 4
                                        Text {
                                            Layout.fillWidth: true
                                            text: qsTr("%1 기준").arg(arrangeGroup.anchorTitle)
                                            textFormat: Text.PlainText
                                            font.family: controls.theme.fontFamily
                                            font.pixelSize: controls.theme.typeScale.caption
                                            color: controls.theme.secondary
                                            wrapMode: Text.Wrap
                                        }
                                        GridLayout {
                                            Layout.fillWidth: true
                                            columns: width >= 440 ? 4 : 2
                                            uniformCellWidths: true
                                            Repeater {
                                                model: arrangeGroup.modelData.choices
                                                ActionButton {
                                                    required property var modelData
                                                    objectName: "displayPlace-" + modelData.place
                                                    Layout.fillWidth: true
                                                    Layout.preferredWidth: 1
                                                    text: modelData.label
                                                    Accessible.name: qsTr("%1의 %2").arg(arrangeGroup.anchorTitle).arg(modelData.label)
                                                    enabled: modelData.valid
                                                    accent: controls.displayPlaceSelected(modelData.place)
                                                    Accessible.checkable: true
                                                    Accessible.checked: accent
                                                    onClicked: controls.stageDisplay("--place", modelData.place)
                                                }
                                            }
                                        }
                                    }
                                }
                                // The layout the staged placement would give.
                                Item {
                                    id: arrangeMap
                                    objectName: "displayArrangePreview"
                                    readonly property var layout: controls.displayDraftChange && controls.displayDraftChange.layout
                                        ? controls.displayDraftChange.layout : []
                                    Layout.fillWidth: true
                                    visible: layout.length > 0
                                    Layout.preferredHeight: visible ? 112 : 0
                                    implicitHeight: visible ? 112 : 0
                                    Accessible.role: Accessible.Graphic
                                    Accessible.name: qsTr("변경 후 화면 배치")
                                    Accessible.description: controls.displayDraftChange && controls.displayDraftChange.place
                                        ? controls.displayPlaceText(controls.displayDraftChange.place) : ""
                                    Repeater {
                                        model: arrangeMap.visible ? Standalone.layoutPreview(arrangeMap.layout, arrangeMap.width, arrangeMap.height, 8) : []
                                        Rectangle {
                                            required property var modelData
                                            readonly property bool chosen: !!controls.editableOutput && modelData.name === controls.editableOutput.name
                                            x: modelData.x; y: modelData.y
                                            width: modelData.width; height: modelData.height
                                            radius: Math.min(8, width / 4, height / 4)
                                            color: chosen ? controls.theme.card : "transparent"
                                            border.color: chosen ? controls.theme.ink : controls.theme.secondary
                                            border.width: chosen ? 2 : 1
                                            clip: true
                                            Text {
                                                anchors.centerIn: parent
                                                width: Math.max(0, parent.width - 8)
                                                text: controls.displayIdentityName(modelData.name)
                                                textFormat: Text.PlainText
                                                horizontalAlignment: Text.AlignHCenter
                                                elide: Text.ElideRight
                                                color: controls.theme.ink
                                                font.family: controls.theme.fontFamily
                                                font.pixelSize: 11
                                                visible: parent.width >= 24 && parent.height >= 16
                                            }
                                        }
                                    }
                                }
                            }
                            Text {
                                objectName: "displayDraftSummary"
                                Layout.fillWidth: true
                                visible: !!controls.displayDraftChange && !!controls.editableOutput
                                text: controls.displayDraftChange && controls.editableOutput ? qsTr("현재 %1% · %2 → 변경 %3% · %4")
                                    .arg(Math.round(controls.editableOutput.scale * 100))
                                    .arg(controls.editableOutput.rotation === "normal" ? "0°" : controls.editableOutput.rotation + "°")
                                    .arg(Math.round(controls.draftDisplayScale * 100))
                                    .arg(controls.draftDisplayRotation === "normal" ? "0°" : controls.draftDisplayRotation + "°")
                                    + (controls.displayDraftChange.mode ? "\n" + qsTr("해상도 %1 → %2")
                                        .arg(controls.displayModeLabel(controls.editableOutput.mode))
                                        .arg(controls.displayModeLabel(controls.displayDraftChange.mode)) : "")
                                    + (controls.displayDraftChange.place ? "\n" + qsTr("배치: %1")
                                        .arg(controls.displayPlaceText(controls.displayDraftChange.place)) : "") : ""
                                font.family: controls.theme.fontFamily
                                font.pixelSize: controls.theme.typeScale.caption
                                color: controls.theme.secondary
                                wrapMode: Text.Wrap
                                Accessible.role: Accessible.StaticText
                            }
                            GridLayout {
                                Layout.fillWidth: true
                                columns: width >= 300 ? 2 : 1
                                uniformCellWidths: true
                                ActionButton {
                                    objectName: "displayDraftReset"
                                    Layout.fillWidth: true
                                    text: qsTr("변경 취소")
                                    plain: true
                                    enabled: !!controls.displayDraftChange
                                    onClicked: controls.resetDisplayDraft()
                                }
                                ActionButton {
                                    objectName: "displayDraftApply"
                                    Layout.fillWidth: true
                                    text: qsTr("변경 미리보기")
                                    accent: true
                                    enabled: !!controls.displayDraftChange
                                    onClicked: controls.applyDisplayDraft()
                                }
                            }
                        }
                        Reveal {
                            id: displayDecision
                            expanded: controls.remainingSeconds > 0
                            Text {
                                font.family: controls.theme.fontFamily
                                text: qsTr("%1초 후 되돌립니다").arg(controls.remainingSeconds)
                                color: controls.theme.ink
                                Accessible.role: Accessible.AlertMessage
                            }
                            RowLayout {
                                Layout.fillWidth: true
                                ActionButton {
                                    id: displayRevert
                                    objectName: "displayRevert"
                                    text: "되돌리기"
                                    Layout.fillWidth: true
                                    onClicked: controls.answerDisplay(false)
                                    Keys.onEscapePressed: event => { event.accepted = controls.answerDisplay(false); }
                                    KeyNavigation.tab: displayKeep
                                    KeyNavigation.backtab: displayKeep
                                }
                                ActionButton {
                                    id: displayKeep
                                    objectName: "displayKeep"
                                    text: "변경 유지"
                                    Layout.fillWidth: true
                                    onClicked: controls.answerDisplay(true)
                                    Keys.onEscapePressed: event => { event.accepted = controls.answerDisplay(false); }
                                    KeyNavigation.tab: displayRevert
                                    KeyNavigation.backtab: displayRevert
                                }
                            }
                        }
                        Text {
                            font.family: controls.theme.fontFamily
                            Layout.fillWidth: true
                            visible: !!text
                            text: controls.displayMessage
                            color: controls.theme.secondary
                            wrapMode: Text.Wrap
                        }
                    }

                    Group {
                        objectName: "externalStorageGroup"
                        theme: controls.theme
                        ColumnLayout {
                            Layout.fillWidth: true
                            Layout.margins: 12
                            spacing: 8
                            Text {
                                Layout.fillWidth: true
                                text: qsTr("외부 저장 장치")
                                color: controls.theme.ink
                                font.family: controls.theme.fontFamily
                                font.pixelSize: controls.theme.typeScale.control
                                Accessible.role: Accessible.Heading
                            }
                            Text {
                                objectName: "externalStorageMessage"
                                Layout.fillWidth: true
                                text: controls.externalStorageMessage || (!controls.externalStorage
                                    ? qsTr("연결된 USB와 이동식 파일시스템을 확인합니다.") : "")
                                visible: text !== ""
                                color: controls.theme.secondary
                                font.family: controls.theme.fontFamily
                                font.pixelSize: controls.theme.typeScale.caption
                                wrapMode: Text.Wrap
                            }
                            Repeater {
                                model: controls.externalStorage ? controls.externalStorage.rows : []
                                ColumnLayout {
                                    id: storageRow
                                    required property var modelData
                                    required property int index
                                    Layout.fillWidth: true
                                    spacing: 4
                                    Text {
                                        objectName: "externalStorageLabel-" + storageRow.index
                                        Layout.fillWidth: true
                                        text: storageRow.modelData.label + " · " + storageRow.modelData.device
                                        textFormat: Text.PlainText
                                        wrapMode: Text.WrapAnywhere
                                        color: controls.theme.ink
                                        font.family: controls.theme.fontFamily
                                        font.pixelSize: controls.theme.typeScale.control
                                    }
                                    Text {
                                        objectName: "externalStorageState-" + storageRow.index
                                        Layout.fillWidth: true
                                        text: Standalone.externalStorageState(storageRow.modelData)
                                        color: controls.theme.secondary
                                        font.family: controls.theme.fontFamily
                                        font.pixelSize: controls.theme.typeScale.caption
                                        wrapMode: Text.Wrap
                                    }
                                    ActionButton {
                                        objectName: "externalStorageOpen-" + storageRow.index
                                        Layout.fillWidth: true
                                        visible: !!storageRow.modelData.openToken
                                        enabled: !controls.externalStorageBusy && controls.externalUnmountToken === ""
                                        plain: true
                                        text: qsTr("폴더 열기")
                                        label: qsTr("%1 폴더 열기").arg(storageRow.modelData.label)
                                        onClicked: controls.openExternalStorage(storageRow.modelData)
                                    }
                                    ToolLabel {
                                        theme: controls.theme
                                        visible: storageRow.modelData.url !== "" && !storageRow.modelData.openToken
                                        text: qsTr("장치 식별을 확인할 수 없습니다. 파일 관리자에서 폴더를 여세요.")
                                    }
                                    ActionButton {
                                        objectName: "externalStorageMount-" + storageRow.index
                                        Layout.fillWidth: true
                                        visible: !!storageRow.modelData.mountToken && controls.stateModel.standaloneMode === true
                                        enabled: !controls.externalStorageBusy && controls.externalUnmountToken === ""
                                        plain: true
                                        text: qsTr("장치 연결")
                                        label: qsTr("%1 연결").arg(storageRow.modelData.label)
                                        onClicked: controls.mountExternalStorage(storageRow.modelData)
                                    }
                                    ActionButton {
                                        objectName: "externalStorageUnlock-" + storageRow.index
                                        Layout.fillWidth: true
                                        visible: !!storageRow.modelData.unlockToken && controls.stateModel.standaloneMode === true
                                        enabled: !controls.externalStorageBusy && controls.externalUnmountToken === ""
                                        plain: true
                                        text: qsTr("잠금 해제")
                                        label: qsTr("%1 잠금 해제").arg(storageRow.modelData.label)
                                        onClicked: controls.openExternalUnlock(storageRow.modelData)
                                    }
                                    ActionButton {
                                        objectName: "externalStorageLock-" + storageRow.index
                                        Layout.fillWidth: true
                                        visible: !!storageRow.modelData.lockToken && controls.stateModel.standaloneMode === true
                                        enabled: !controls.externalStorageBusy && controls.externalUnmountToken === ""
                                        plain: true
                                        text: qsTr("다시 잠그기")
                                        label: qsTr("%1 다시 잠그기").arg(storageRow.modelData.label)
                                        onClicked: controls.lockExternalStorage(storageRow.modelData)
                                    }
                                    ActionButton {
                                        objectName: "externalStoragePowerOff-" + storageRow.index
                                        Layout.fillWidth: true
                                        visible: !!storageRow.modelData.powerOffToken && storageRow.modelData.powerOffShown === true
                                            && controls.stateModel.standaloneMode === true
                                        enabled: !controls.externalStorageBusy && controls.externalUnmountToken === ""
                                        plain: true
                                        text: qsTr("전원 끄기")
                                        label: qsTr("%1 장치 전원 끄기").arg(storageRow.modelData.label)
                                        onClicked: controls.powerOffExternalStorage(storageRow.modelData)
                                    }
                                    ActionButton {
                                        id: unmountOpener
                                        objectName: "externalStorageUnmount-" + storageRow.index
                                        Layout.fillWidth: true
                                        visible: !!storageRow.modelData.unmountToken && controls.stateModel.standaloneMode === true
                                        enabled: !controls.externalStorageBusy && controls.externalUnmountToken === ""
                                        plain: true
                                        text: qsTr("마운트 해제")
                                        label: qsTr("%1 마운트 해제").arg(storageRow.modelData.label)
                                        onClicked: {
                                            controls.chooseExternalUnmount(storageRow.modelData);
                                            Qt.callLater(() => { if (unmountCancel.visible) unmountCancel.forceActiveFocus(Qt.OtherFocusReason); });
                                        }
                                    }
                                    ColumnLayout {
                                        Layout.fillWidth: true
                                        visible: !!storageRow.modelData.unmountToken
                                            && controls.externalUnmountToken === storageRow.modelData.unmountToken
                                        spacing: 4
                                        Text {
                                            Layout.fillWidth: true
                                            text: qsTr("%1의 열린 파일을 닫고 마운트를 해제할까요?").arg(storageRow.modelData.label)
                                            textFormat: Text.PlainText
                                            wrapMode: Text.WrapAnywhere
                                            color: controls.theme.ink
                                            font.family: controls.theme.fontFamily
                                            font.pixelSize: controls.theme.typeScale.caption
                                        }
                                        ActionButton {
                                            id: unmountCancel
                                            objectName: "externalStorageCancel-" + storageRow.index
                                            Layout.fillWidth: true
                                            text: qsTr("취소")
                                            onClicked: {
                                                controls.externalUnmountToken = "";
                                                unmountOpener.forceActiveFocus(Qt.OtherFocusReason);
                                            }
                                            Keys.onEscapePressed: click()
                                        }
                                        ActionButton {
                                            objectName: "externalStorageConfirm-" + storageRow.index
                                            Layout.fillWidth: true
                                            text: qsTr("해제 확인")
                                            label: qsTr("%1 마운트 해제 확인").arg(storageRow.modelData.label)
                                            enabled: !controls.externalStorageBusy
                                            onClicked: controls.confirmExternalUnmount()
                                            Keys.onEscapePressed: unmountCancel.click()
                                        }
                                    }
                                }
                            }
                            ExternalStorageUnlock {
                                id: externalUnlock
                                objectName: "externalStorageUnlockForm"
                                theme: controls.theme
                                blocked: externalStorageRequest.running
                                onRunningChanged: controls.externalUnlockRunning = externalUnlock.running
                                onFinished: outcome => controls.finishExternalUnlock(outcome)
                                onClosed: if (controls.infoExpanded) controls.focusStorageRefresh()
                            }
                            ActionButton {
                                id: externalStorageRefresh
                                objectName: "externalStorageRefresh"
                                Layout.fillWidth: true
                                enabled: !controls.externalStorageBusy
                                plain: true
                                text: controls.externalStorage || controls.externalStorageMessage ? qsTr("다시 확인") : qsTr("장치 확인")
                                label: qsTr("외부 저장 장치 확인")
                                onClicked: controls.refreshExternalStorage()
                            }
                            Text {
                                Layout.fillWidth: true
                                text: qsTr("장치를 빼기 전 마운트를 해제하고, 전원 끄기가 보이면 누르세요. ‘이제 뽑아도 됩니다’가 나오기 전에는 마운트되지 않았다는 표시만으로 제거 가능 여부를 판단할 수 없습니다.")
                                color: controls.theme.secondary
                                font.family: controls.theme.fontFamily
                                font.pixelSize: controls.theme.typeScale.caption
                                wrapMode: Text.Wrap
                            }
                            ActionButton {
                                objectName: "externalStorageManager"
                                Layout.fillWidth: true
                                plain: true
                                enabled: !controls.externalStorageBusy
                                text: qsTr("파일 관리자 열기")
                                onClicked: controls.openStorageManager()
                            }
                        }
                    }

                    // Shown only when the CUPS client tools exist; the session
                    // check lists them, so a hidden row still has a reason.
                    DisclosureRow {
                        id: printersToggle
                        objectName: "printersToggle"
                        text: qsTr("프린터와 인쇄 작업")
                        label: controls.printersExpanded ? qsTr("프린터와 인쇄 작업 접기") : qsTr("프린터와 인쇄 작업 열기")
                        symbol: "configure"
                        filled: false
                        visible: controls.stateModel.standaloneMode === true && printerCard.available
                        expanded: controls.printersExpanded
                        onClicked: controls.printersExpanded = !controls.printersExpanded
                    }
                    Reveal {
                        expanded: controls.printersExpanded && printersToggle.visible
                        opener: () => { if (printersToggle.visible) controls.printersExpanded = true; }
                        PrinterCard {
                            id: printerCard
                            objectName: "printerCard"
                            theme: controls.theme
                            probing: controls.visible && controls.infoExpanded && controls.stateModel.standaloneMode === true
                            requested: probing && controls.printersExpanded
                        }
                    }

                    Group {
                        objectName:"standaloneDiagnosticsGroup"
                        theme:controls.theme
                        visible:controls.stateModel.standaloneMode === true
                        ActionButton {
                            objectName:"standaloneDiagnosticsToggle"
                            Layout.fillWidth:true
                            text:controls.diagnosticsExpanded ? qsTr("점검 결과 닫기") : qsTr("연결 상태 점검")
                            symbol:"help"
                            plain:true
                            onClicked:{
                                controls.diagnosticsExpanded=!controls.diagnosticsExpanded;
                                if (controls.diagnosticsExpanded) controls.refreshDiagnostics();
                                else { controls.diagnosticRows=[]; controls.diagnosticMessage=""; }
                            }
                        }
                        ColumnLayout {
                            Layout.fillWidth:true
                            Layout.margins:12
                            visible:controls.diagnosticsExpanded
                            Text {
                                objectName:"standaloneDiagnosticMessage"
                                Layout.fillWidth:true
                                text:controls.diagnosticMessage
                                wrapMode:Text.Wrap
                                font.family:controls.theme.fontFamily
                                font.pixelSize:controls.theme.typeScale.caption
                                color:controls.theme.secondary
                                Accessible.role:Accessible.StaticText
                            }
                            Repeater {
                                model:controls.diagnosticRows
                                RowLayout {
                                    required property var modelData
                                    Layout.fillWidth:true
                                    Text {
                                        Layout.fillWidth:true
                                        text:modelData.label
                                        textFormat:Text.PlainText
                                        elide:Text.ElideRight
                                        color:controls.theme.ink
                                        font.family:controls.theme.fontFamily
                                        font.pixelSize:controls.theme.typeScale.caption
                                    }
                                    Text {
                                        text:modelData.value
                                        textFormat:Text.PlainText
                                        color:controls.theme.secondary
                                        font.family:controls.theme.fontFamily
                                        font.pixelSize:controls.theme.typeScale.caption
                                    }
                                }
                            }
                            ActionButton {
                                objectName:"standaloneDiagnosticsCopy"
                                Layout.fillWidth:true
                                text:qsTr("점검 결과 복사")
                                plain:true
                                enabled:controls.diagnosticCopyReady
                                Accessible.description:qsTr("개인 경로와 입력기 이름을 제외한 연결 상태를 복사합니다.")
                                onClicked:controls.copyDiagnostics()
                            }
                            ActionButton {
                                objectName:"standaloneDiagnosticsRefresh"
                                Layout.fillWidth:true
                                text:qsTr("다시 확인")
                                plain:true
                                enabled:!diagnosticsRequest.running
                                onClicked:controls.refreshDiagnostics()
                            }
                        }
                    }
                }
            }
        }
    }

    // ── Session footer, pinned below the scrolling area ─────────────────
    // 로그아웃 / 절전 swap the row in place for a confirmation bar. Both
    // share one clock: the row sinks and shrinks while the bar rises.
    Rectangle {
        id: sessionFooter
        objectName: "sessionFooter"
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        // Keep the edit viewport for layout targets, not system actions.
        // Do not hide an already-open system confirmation.
        visible: !controls.settings && (controls.sessionMenu.length > 0 || controls.powerConfirmation)
            && (!controls.editingShortcuts || controls.confirming)
        radius: Math.min(controls.cardRadius, width / 2, height / 2)
        color: Qt.rgba(controls.theme.card.r, controls.theme.card.g, controls.theme.card.b,
            controls.theme.reduceTransparency === true || controls.theme.highContrast === true ? 1 : 0.84)
        border.width: controls.theme.highContrast === true ? 2 : 1
        border.color: controls.theme.highContrast === true ? controls.theme.ink
            : Qt.rgba(controls.theme.ink.r, controls.theme.ink.g, controls.theme.ink.b, 0.10)
        SpecularEdge { corner: sessionFooter.radius }
        readonly property alias transition: sessionExchange
        readonly property real confirmReveal: sessionExchange.progress
        readonly property real confirmEffect: sessionExchange.effect
        readonly property real shown: confirmReveal
        readonly property real hiddenScale: Math.max(0.9, Math.min(0.97, motion.entryScale))
        height: visible ? sessionRow.implicitHeight + (confirmBar.implicitHeight - sessionRow.implicitHeight) * shown : 0
        clip: sessionExchange.clipping
        ConfirmationMotion {
            id: sessionExchange
            objectName: "sessionConfirmationTransition"
            style: motion
            shown: controls.confirming
            presentationActive: controls.visible && sessionFooter.visible
        }

        // Leaving the session. Plasma's log out, restart and shut down open its
        // own confirmation; the shell asks only where nothing else will.
        Item {
            id: sessionRow
            objectName: "sessionRow"
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.top: parent.top
            implicitHeight: sessionRowContent.implicitHeight + 16
            height: implicitHeight
            visible: sessionExchange.normalVisible
            Accessible.ignored: controls.confirming
            enabled: !controls.confirming
            opacity: motion.fade ? 1 - Math.max(0, Math.min(1, sessionFooter.confirmEffect)) : 1
            transform: [
                Scale {
                    origin.x: sessionRow.width / 2
                    origin.y: sessionRow.height
                    xScale: motion.spatial ? 1 - sessionFooter.confirmReveal * (1 - sessionFooter.hiddenScale) : 1
                    yScale: xScale
                },
                Translate { y: motion.spatial ? sessionFooter.confirmReveal * Math.min(24, 2 * motion.travel) : 0 }
            ]
            GridLayout {
                id: sessionRowContent
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.top: parent.top
                anchors.margins: 8
                columnSpacing: Design.spacing[0]
                rowSpacing: Design.spacing[1]
                uniformCellWidths: true
                // Fit the widest Korean caption ("사용자 전환") as well as the actual button.
                readonly property real cellWidth: Math.max(Design.touchTarget, Math.ceil(5.5 * controls.theme.typeScale.caption))
                readonly property int count: controls.sessionMenu.length
                readonly property bool wrapActions: count > 3 && width < count * cellWidth + (count - 1) * columnSpacing
                columns: wrapActions ? Math.ceil(count / 2) : Math.max(1, count)
                Repeater {
                    model: [["lock", "잠금", "lock"], ["switch-user", "사용자 전환", "swap"], ["suspend", "절전", "moon"], ["logout", "로그아웃", "logout"],
                            ["reboot", "다시 시작", "restart"], [controls.stateModel.standaloneMode === true ? "poweroff" : "shutdown", "종료", "power"]]
                    Item {
                        id: leave
                        required property var modelData
                        visible: controls.sessionMenu.includes(modelData[0])
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        Layout.minimumWidth: Design.touchTarget
                        implicitHeight: leaveColumn.implicitHeight
                        ColumnLayout {
                            id: leaveColumn
                            anchors.horizontalCenter: parent.horizontalCenter
                            spacing: 2
                            ActionButton {
                                id: leaveButton
                                objectName: "session_" + leave.modelData[0]
                                Layout.alignment: Qt.AlignHCenter
                                Layout.preferredWidth: 48
                                Layout.preferredHeight: 48
                                curve: height / 2
                                symbol: leave.modelData[2]
                                label: leave.modelData[1]
                                onClicked: {
                                    const kind = leave.modelData[0];
                                    if (controls.needsSessionConfirmation(kind))
                                        controls.openSessionConfirmation(kind, visualFocus, leaveButton);
                                    else controls.runSession(kind);
                                }
                            }
                            Text {
                                Layout.alignment: Qt.AlignHCenter
                                text: leave.modelData[1]
                                font.family: controls.theme.fontFamily
                                font.variableAxes: controls.theme.fontAxes(Font.Normal)
                                font.pixelSize: controls.theme.typeScale.caption
                                color: controls.theme.secondary
                                Accessible.ignored: true
                            }
                        }
                    }
                }
            }
        }

        Rectangle {
            id: confirmBar
            objectName: "sessionConfirmBar"
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.top: parent.top
            implicitHeight: confirmColumn.implicitHeight + 2 * Design.spacing[2]
            height: implicitHeight
            visible: sessionExchange.confirmationVisible
            enabled: controls.confirming
            Accessible.ignored: !controls.confirming
            radius: sessionFooter.radius
            color: controls.theme.card
            opacity: motion.fade ? Math.max(0, Math.min(1, sessionFooter.confirmEffect)) : 1
            Accessible.role: Accessible.AlertMessage
            Accessible.name: [confirmText.text, controls.powerStatus, controls.powerDetails].filter(Boolean).join(" ")
            Keys.onEscapePressed: event => {
                if (!controls.confirming) return;
                event.accepted = true;
                controls.closeSessionConfirmation(true);
            }
            transform: [
                Scale {
                    origin.x: confirmBar.width / 2
                    origin.y: confirmBar.height
                    xScale: motion.spatial ? 1 - (1 - sessionFooter.confirmReveal) * (1 - sessionFooter.hiddenScale) : 1
                    yScale: xScale
                },
                Translate { y: motion.spatial ? (1 - sessionFooter.confirmReveal) * Math.min(24, 2 * motion.travel) : 0 }
            ]
            ColumnLayout {
                id: confirmColumn
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.top: parent.top
                anchors.margins: Design.spacing[2]
                spacing: Design.spacing[1]
                Text {
                    id: confirmText
                    objectName: "sessionConfirmMessage"
                    Layout.fillWidth: true
                    text: controls.confirmKind === "logout"
                        ? "로그아웃하면 열린 창이 모두 닫힙니다. 저장하지 않은 작업을 먼저 저장하세요."
                        : controls.confirmKind === "suspend" ? "화면을 잠그고 절전합니다."
                        : controls.confirmKind === "switch-user" ? "화면을 잠근 뒤 로그인 화면을 엽니다. 열린 앱은 이 세션에 그대로 남습니다."
                        : controls.confirmKind === "reboot" ? "컴퓨터를 다시 시작할까요?" : "컴퓨터를 종료할까요?"
                    textFormat: Text.PlainText
                    wrapMode: Text.Wrap
                    color: controls.theme.ink
                    font.family: controls.theme.fontFamily
                    font.variableAxes: controls.theme.fontAxes(Font.Normal)
                    font.pixelSize: controls.theme.typeScale.control
                }
                Text {
                    id: reviewStatus
                    objectName: "sessionPowerStatus"
                    Layout.fillWidth: true
                    visible: controls.inspectingPower
                    text: controls.powerStatus
                    textFormat: Text.PlainText
                    wrapMode: Text.Wrap
                    color: controls.theme.secondary
                    font.family: controls.theme.fontFamily
                    font.variableAxes: controls.theme.fontAxes(Font.Normal)
                    font.pixelSize: controls.theme.typeScale.caption
                }
                Flickable {
                    id: reviewViewport
                    visible: controls.powerDetails !== ""
                    Layout.fillWidth: true
                    Layout.preferredHeight: Math.min(contentHeight, Math.max(Design.touchTarget,
                        Math.min(controls.height / 3, controls.height - confirmText.implicitHeight
                            - reviewStatus.implicitHeight - confirmActions.implicitHeight
                            - 2 * Design.spacing[2] - 3 * confirmColumn.spacing)))
                    contentWidth: width
                    contentHeight: reviewDetails.implicitHeight
                    clip: true
                    boundsBehavior: Flickable.StopAtBounds
                    flickableDirection: Flickable.VerticalFlick
                    activeFocusOnTab: visible && contentHeight > height
                    Keys.onDownPressed: contentY = Math.min(contentHeight - height, contentY + Design.touchTarget)
                    Keys.onUpPressed: contentY = Math.max(0, contentY - Design.touchTarget)
                    ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }
                    Text {
                        id: reviewDetails
                        objectName: "sessionPowerDetails"
                        width: reviewViewport.width - Design.spacing[1]
                        text: controls.powerDetails
                        onTextChanged: reviewViewport.contentY = 0
                        textFormat: Text.PlainText
                        wrapMode: Text.Wrap
                        color: controls.theme.ink
                        font.family: controls.theme.fontFamily
                        font.variableAxes: controls.theme.fontAxes(Font.Normal)
                        font.pixelSize: controls.theme.typeScale.caption
                    }
                }
                FirstUseLoader {
                    id: confirmActions
                    requested: controls.confirming
                    visible: active
                    sourceComponent: GridLayout {
                        id: confirmationGrid
                        readonly property alias cancelButton: sessionCancel
                        // Qt can keep activeFocus on a hidden layer between two
                        // offers. Report a keyboard target only after this visible
                        // confirmation has had a frame on its own active window.
                        readonly property var logoutWindow: controls.logoutConfirmation && visible && enabled
                            && confirmBar.opacity > 0 && Window.window?.visible && Window.active ? Window.window : null
                        property bool logoutPresented: false
                        onLogoutWindowChanged: {
                            logoutPresented = false;
                            if (logoutWindow) logoutWindow.update();
                        }
                        Connections {
                            target: confirmationGrid.logoutPresented ? null : confirmationGrid.logoutWindow
                            function onFrameSwapped() { confirmationGrid.logoutPresented = true; }
                        }
                        readonly property string logoutFocus: !logoutPresented || !logoutWindow ? "open"
                            : sessionCancel.activeFocus && logoutWindow.activeFocusItem === sessionCancel ? "cancel"
                            : sessionSubmit.activeFocus && logoutWindow.activeFocusItem === sessionSubmit ? "confirm" : "open"
                        readonly property bool stacked: controls.inspectingPower
                            && width < sessionCancel.implicitWidth + sessionRefresh.implicitWidth
                                + sessionSubmit.implicitWidth + 2 * columnSpacing
                        columns: controls.inspectingPower && !stacked ? 3 : 2
                        columnSpacing: Design.spacing[1]
                        rowSpacing: columnSpacing
                        enabled: controls.confirming
                        TouchButton {
                            id: sessionCancel
                            objectName: "cancelStandalone" + controls.confirmSuffix
                            theme: controls.theme
                            Layout.fillWidth: true
                            Layout.preferredWidth: controls.inspectingPower && !confirmationGrid.stacked ? implicitWidth : 1
                            baseHeight: Design.touchTarget
                            plain: true
                            text: controls.sendingPower ? qsTr("닫기") : qsTr("취소")
                            label: controls.confirmLabel + " " + text
                            onClicked: controls.closeSessionConfirmation(true)
                        }
                        TouchButton {
                            id: sessionRefresh
                            objectName: "refreshStandalonePower"
                            theme: controls.theme
                            visible: controls.inspectingPower
                            Layout.fillWidth: true
                            Layout.preferredWidth: confirmationGrid.stacked ? 1 : implicitWidth
                            baseHeight: Design.touchTarget
                            leftPadding: Design.spacing[0]
                            rightPadding: leftPadding
                            text: qsTr("다시 확인")
                            enabled: !controls.checkingPower && !controls.sendingPower && !sessionRequest.running
                            onClicked: {
                                sessionCancel.forceActiveFocus(Qt.TabFocusReason);
                                controls.refreshPower();
                            }
                        }
                        TouchButton {
                            id: sessionSubmit
                            objectName: "confirmStandalone" + controls.confirmSuffix
                            theme: controls.theme
                            Layout.fillWidth: true
                            Layout.columnSpan: confirmationGrid.stacked ? 2 : 1
                            Layout.preferredWidth: controls.inspectingPower ? implicitWidth : 1
                            baseHeight: Design.touchTarget
                            leftPadding: controls.inspectingPower ? Design.spacing[0] : Design.spacing[1]
                            rightPadding: leftPadding
                            strong: enabled
                            text: controls.confirmLabel
                            label: controls.confirmLabel + " 확인"
                            disabledReason: controls.powerStatus
                            enabled: controls.inspectingPower ? controls.mayRequestPower
                                : controls.sessionActions.includes(controls.confirmKind)
                            onClicked: controls.confirmSessionAction()
                        }
                    }
                }
            }
        }
    }
}
