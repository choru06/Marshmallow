// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import Quickshell
import Quickshell.Services.Mpris
import "../../companion-shell" as Shell
import "../../companion-shell/standalone" as Standalone

Item {
    id: root
    width: 420
    height: 780
    Shell.Config { id: config }
    Shell.TimerState { id: countdown; theme: config }
    Shell.MediaState { id: sharedMedia }
    Standalone.IdleInhibitState { id: idleLease; executable:"fixture-daemon" }
    Component { id: controlReturnFixture; Shortcut { sequence: "Ctrl+Return" } }
    Component { id: networkCopyFixture; Shell.NetworkCopyButton {} }
    Component { id: recordingComponent; Shell.RecordingState { allowed: true } }
    Component {
        id: shortcutFixture
        Standalone.LogoutShortcut {
            display: "wayland-private"
            endpoint: "/fixture/mm-session-test/control"
            allowed: scene.standaloneMode && scene.sessionActions.includes("logout")
        }
    }
    QtObject {
        id: output
        property string page: ""
        property bool sheetOperationBusy: false
        property var sheetItem: page === "controls" ? { sessionControls: controls } : null
        function openPage(name) { page = name; return true; }
        function closeSheet() { page = ""; return true; }
    }
    Component {
        id: liveSheet
        Loader {
            width: 390
            height: 720
            active: page !== ""
            focus: true
            property string page: ""
            property bool sheetOperationBusy: false
            property var sheetItem: item
            function openPage(name) { page = name; return true; }
            function closeSheet() { page = ""; return true; }
            sourceComponent: Shell.Surface { stateModel: scene }
        }
    }
    Component {
        id: sheetWindow
        Window {
            property int frames: 0
            onFrameSwapped: frames++
        }
    }
    Component { id: extrasComponent; Shell.SessionExtras {} }
    Component { id: timedQuietCenterComponent; Shell.NotifyCenter {} }
    Component {
        id: autoLockFixture
        Standalone.AutoLockState {
            monitorSource: Qt.resolvedUrl("AutoLockMonitorFixture.qml")
            executable: "fixture-daemon"
        }
    }
    Component { id: nightLightComponent; Standalone.NightLightState { theme: config; standalone: true; compositor: "niri" } }
    QtObject { id: clock; property date date: new Date(2026, 11, 2, 18, 30) }
    Shell.DisplayIdentifyState {
        id: identifyFixture
        allowed: scene.standaloneMode
        screens: scene.standaloneScreens
    }
    QtObject {
        id: scene
        property var theme: config
        property var shellTimer: countdown
        property var shellMedia: sharedMedia
        property var clock: clock
        property var taskMonitor: null
        property var lockRouter: null
        property var device: null
        property bool powerProfileBusy: false
        property QtObject deviceState: QtObject {
            property string powerProfileMessage: ""
            property bool mutationBusy: false
            property bool stale: false
        }
        property var batteryState: null
        property string wifiDisconnecting: ""
        property var liveVolume: null
        property var audioState: null
        property var privacyState: null
        property var modules: []
        property var sessionActions: []
        property bool standaloneMode: false
        property bool magnifierAvailable: false
        property bool startupAppsAvailable: false
        property var idleInhibit: null
        property var autoLockState: null
        property var nightLight: null
        property var sessionExtras: null
        property int sessionExtrasRequest: 0
        property bool sessionExtrasFocusRequested: false
        property bool screenIdleReady: false
        property var standaloneDisplays: []
        property var standaloneScreens: []
        property var targetScreen: ({name:"DP-1"})
        property bool displayIdentificationAvailable: identifyFixture.allowed && identifyFixture.rows.length > 1
        property bool displayIdentificationActive: identifyFixture.active && identifyFixture.owner === targetScreen.name
        function identifyDisplays() { return identifyFixture.begin(targetScreen.name); }
        function cancelDisplayIdentification() { identifyFixture.cancel(targetScreen.name); }
        property var notify: null
        property bool quiet: false
        property bool calendarOpen: false
        property var recordingTool: null
        property bool captureReady: false
        property bool pairingVerified: false
        property bool pairingRequested: false
        property bool notificationBusy: false
        property string page: "controls"
        property string displayedPage: page
        property color panelColor: config.paper
        property bool blurAvailable: false
        property string deviceMessage: ""
        property string actionMessage: ""
        property var actions: []
        signal wifiOpenJoinFinished(bool ok, string message)
        signal wifiSecureJoinFinished(bool ok, string error, string message)
        property bool wifiSecureJoinReady: false
        property bool secureJoinAccepts: true
        property var secureJoins: []
        function joinSecureWifi(network, password) {
            secureJoins = secureJoins.concat([{network: network, password: password}]);
            return secureJoinAccepts;
        }
        signal wifiHiddenJoinFinished(bool ok, string error, string message)
        property bool wifiHiddenJoinReady: false
        property bool hiddenJoinAccepts: true
        property var hiddenJoins: []
        function joinHiddenWifi(network, password) {
            hiddenJoins = hiddenJoins.concat([{network: network, password: password}]);
            return hiddenJoinAccepts;
        }
        // Standalone Bluetooth pairing stand-in: records screen intents.
        property int btReleases: 0
        property bool btPairingAvailable: false
        property var btPairing: null
        property bool btPairingOwned: false
        property var btRequests: []
        signal btPairingReplied(string verb, bool ok, string message)
        function btPairingAction(verb, arg) {
            btRequests = btRequests.concat([{verb: verb, arg: arg === undefined ? null : arg}]);
            return true;
        }
        function releaseBtSession() {
            btReleases++;
        }
        function openPage(name) { page = name; }
        function openNotifications() {}
        function showDockFromControls(keyboard) { runAction("dock", keyboard); }
        function captureScreen() {}
        function openModule(name) { runAction("settings", name); }
        property var runActionReturn: undefined
        function runAction(action, value) { actions = actions.concat([{action: action, value: value}]); return runActionReturn; }
        // Standalone VPN stand-in: the screen's readiness and its result signal.
        property bool vpnReady: false
        signal vpnActionFinished(string verb, bool ok, string error, string message)
    }
    QtObject {
        id: pipewire
        property int percent: 30
        property bool muted: false
        property bool micAvailable: sourceReady
        property bool micMuted: false
        property int micPercent: 45
        property bool sourceReady: false
        property bool sinkReady: false
        property var outputs: []
        property bool outputSelectionAvailable: false
        property var outputNodes: []
        property bool sinkSelectionBusy: false
        property string sinkSelectionMessage: ""
        property var requestedSink: null
        readonly property var pendingSink: requestedSink
        function selectOutputNode(node) {
            if (!outputNodes.includes(node) || sinkSelectionBusy) return false;
            requestedSink = node;
            sinkSelectionBusy = true;
            sinkSelectionMessage = "출력 전환 중…";
            return true;
        }
        property var defaultSink: null
        property var sink: null
        property var source: null
        property var sourceNodes: []
        property bool sourceSelectionBusy: false
        property string sourceSelectionMessage: ""
        property var requestedSource: null
        function selectSource(node) {
            if (!sourceNodes.includes(node) || sourceSelectionBusy) return false;
            requestedSource = node;
            sourceSelectionBusy = true;
            sourceSelectionMessage = "입력 전환 중…";
            return true;
        }
        function toggleMic() { micMuted = !micMuted; }
        function selectSink(id) { defaultSink = id; }
    }
    Component {
        id: freshControlsFactory
        Shell.Controls { width: 300; height: 740; stateModel: scene }
    }
    Shell.Controls {
        id: controls
        width: 300
        height: 740
        stateModel: scene
    }
    TestCase {
        name: "ControlCenterActions"
        when: windowShown
        function closeRecording(recording) {
            const worker = findChild(recording, "recordingWorker");
            if (recording.busy) {
                worker.running = false;
                worker.exited(1, 0);
                tryCompare(recording, "busy", false);
            }
            scene.recordingTool = null;
        }
        function test_recording_native_keyboard_start_and_cancel() {
            const recording = createTemporaryObject(recordingComponent, root, {nativeMode: true});
            verify(!!recording, "Component exists");
            scene.recordingTool = recording;
            scene.standaloneMode = true;
            activate("screenRecordingToggle");
            tryCompare(recording, "phase", "selecting");
            const worker = findChild(recording, "recordingWorker");
            verify(worker.command[2].endsWith("/native_record.py"));
            const toggle = button("screenRecordingToggle");
            compare(toggle.text, "요청 취소");
            activate("screenRecordingToggle");
            tryCompare(recording, "phase", "stopping");
            compare(worker.sentSignals.slice(-1)[0], 2);
            closeRecording(recording);
        }
        function test_recording_result_request_blocks_start_across_controls() {
            const recording = createTemporaryObject(recordingComponent, root);
            verify(!!recording, "Component exists");
            scene.recordingTool = recording;
            scene.standaloneMode = true;
            const path = "/tmp/Recordings/marshmallow-20261207-123456-" + "a".repeat(32) + ".webm";
            recording.recentRecordings = [{path:path, savedAt:Date.now()}];
            verify(recording.runResult("inspect", path));
            tryCompare(findChild(controls, "screenRecordingToggle"), "enabled", false);
            const worker = findChild(findChild(recording, "recordingResultWorker"), "bridgeWorker");
            worker.stdout.text = JSON.stringify({ok:true,value:{path:path,bytes:1024,duration:null}});
            worker.stdout.streamFinished();
            worker.running = false;
            worker.exited(0, 0);
            tryCompare(recording, "resultBusy", false);
            tryCompare(findChild(controls, "screenRecordingToggle"), "enabled", true);
            compare(recording.resultInfo.bytes, 1024);
            closeRecording(recording);
        }
        function test_recording_held_stop_never_starts_a_new_generation() {
            const recording = createTemporaryObject(recordingComponent, root);
            verify(!!recording, "Component exists");
            scene.recordingTool = recording;
            scene.standaloneMode = true;
            verify(recording.start());
            controls.focusControl("screenRecordingToggle");
            const toggle = button("screenRecordingToggle");
            tryVerify(() => toggle.mapToItem(controls, 0, 0).y >= 0
                && toggle.mapToItem(controls, 0, 0).y + toggle.height <= controls.height);
            toggle.forceActiveFocus(Qt.TabFocusReason);
            keyPress(Qt.Key_Space);
            tryCompare(toggle, "pressed", true);
            const worker = findChild(recording, "recordingWorker");
            worker.stdout.read(JSON.stringify({phase:"cancelled"}));
            worker.running = false;
            worker.exited(0, 0);
            tryCompare(recording, "phase", "idle");
            keyRelease(Qt.Key_Space);
            tryCompare(recording, "phase", "idle");
            compare(recording.generation, 1);
            closeRecording(recording);
        }
        function test_network_addresses_without_wifi_and_stale_reply() {
            scene.standaloneMode = true;
            scene.device = null;
            const fresh = createTemporaryObject(freshControlsFactory, root, {width: 300});
            verify(fresh !== null);
            fresh.buildDisclosures();
            const toggle = findChild(fresh, "networkInfoToggle");
            const card = findChild(fresh, "networkInfoCard");
            const request = findChild(card, "networkInfoRequest");
            const worker = findChild(request, "bridgeWorker");
            verify(toggle.visible);
            verify(!request.running);
            fresh.networkInfoExpanded = true;
            tryVerify(() => request.running);
            compare(worker.command.slice(-1), ["network-addresses"]);
            const snapshot = {interfaces: [
                {name: "enp2s0", linkState: "down", addresses: [{family: 4, address: "192.0.2.8", prefix: 24},
                    {family: 6, address: "2001:db8:1234:5678:abcd:ef12:3456:7890", prefix: 64}]},
                {name: "wg0", linkState: "unknown", addresses: []}
            ]};
            function reply(value) {
                worker.stdout.text = JSON.stringify(value);
                worker.stdout.streamFinished();
                worker.running = false;
                worker.exited(value.ok ? 0 : 1, 0);
            }
            reply({ok: true, value: snapshot});
            tryVerify(() => !request.running && card.rows !== null);
            compare(card.rows.length, 2);
            tryVerify(() => findChild(card, "networkLinkState_enp2s0") !== null);
            compare(findChild(card, "networkLinkState_enp2s0").text, "링크 연결 안 됨");
            compare(findChild(card, "networkLinkState_wg0").text, "링크 상태 알 수 없음");
            verify(card.validatedRows({interfaces: [{name: "bad", linkState: "invalid", addresses: []}]}) === null);
            for (const invalid of [{family:4,address:"256.1.1.1",prefix:24},
                    {family:4,address:"01.1.1.1",prefix:24},
                    {family:6,address:"2001:::1",prefix:64},
                    {family:6,address:"1:2:3:4:5:6:7:8:9",prefix:64}])
                verify(card.validatedRows({interfaces:[{name:"eth0",linkState:"up",addresses:[invalid]}]})===null);
            tryVerify(() => findChild(card, "networkAddressCopy_enp2s0_0") !== null);
            const copy = findChild(card, "networkAddressCopy_enp2s0_0");
            tryVerify(() => copy.visible && copy.enabled);
            verify(copy.width >= 48 && copy.height >= 48);
            Quickshell.clipboardText = "기존";
            verify(fresh.focusControl(copy.objectName));
            keyClick(Qt.Key_Return);
            compare(Quickshell.clipboardText, "192.0.2.8");
            verify(card.refresh());
            fresh.networkInfoExpanded = false;
            verify(card.rows === null);
            verify(!card.copyAddress("enp2s0", "192.0.2.8", 4, 24));
            fresh.networkInfoExpanded = true;
            reply({ok: true, value: snapshot});
            // Reopening during a pending read automatically requests a fresh
            // snapshot, without ever showing the previous visit's addresses.
            tryVerify(() => request.running && card.acceptReply);
            verify(card.rows === null);
            reply({ok: false, error: "network-unavailable"});
            tryVerify(() => !request.running);
            verify(card.rows === null);
            verify(card.message.includes("도구"));
            verify(card.refresh());
            reply({ok: true, value: {interfaces: []}});
            tryVerify(() => card.rows !== null);
            compare(card.rows.length, 0);
            fresh.visible = false;
            verify(card.rows === null);
        }
        function test_network_routing_is_independent_and_copies_current_values() {
            scene.standaloneMode = true;
            scene.device = null;
            const fresh = createTemporaryObject(freshControlsFactory, root, {width: 300});
            verify(fresh !== null);
            fresh.buildDisclosures();
            const card = findChild(fresh, "networkInfoCard");
            const routing = findChild(card, "networkRoutingCard");
            const addressRequest = findChild(card, "networkInfoRequest");
            const routeRequest = findChild(routing, "networkRoutingRequest");
            verify(!routeRequest.running);
            fresh.networkInfoExpanded = true;
            tryVerify(() => routeRequest.running && addressRequest.running);
            const routeWorker = findChild(routeRequest, "bridgeWorker");
            compare(routeWorker.command.slice(-1), ["network-routing"]);
            function reply(worker, value) {
                worker.stdout.text = JSON.stringify(value);
                worker.stdout.streamFinished();
                worker.running = false;
                worker.exited(value.ok ? 0 : 1, 0);
            }
            reply(findChild(addressRequest, "bridgeWorker"), {ok: false, error: "network-unconfirmed"});
            const snapshot = {ipv4: [{device: "eth0", gateway: "192.0.2.1", metric: 100},
                {device: "wg0", gateway: null, metric: null}], ipv6: null, dns: ["127.0.0.53"]};
            reply(routeWorker, {ok: true, value: snapshot});
            tryVerify(() => routing.snapshot !== null && !routeRequest.running && !addressRequest.running);
            verify(card.rows === null);
            compare(routing.snapshot.ipv4.length, 2);
            verify(routing.snapshot.ipv6 === null);
            tryVerify(() => findChild(routing, "networkDnsCopy_0") !== null);
            const copy = findChild(routing, "networkDnsCopy_0");
            tryVerify(() => copy.visible && copy.enabled);
            verify(copy.width >= 48 && copy.height >= 48);
            Quickshell.clipboardText = "기존";
            verify(fresh.focusControl(copy.objectName));
            keyClick(Qt.Key_Return);
            compare(Quickshell.clipboardText, "127.0.0.53");
            verify(!routing.copyValue("dns", "8.8.8.8", ""));
            verify(routing.copyValue("ipv4", "192.0.2.1", "eth0"));
            compare(Quickshell.clipboardText, "192.0.2.1");
            verify(routing.refresh());
            fresh.networkInfoExpanded = false;
            verify(routing.snapshot === null);
            fresh.networkInfoExpanded = true;
            reply(routeWorker, {ok: true, value: snapshot});
            tryVerify(() => routeRequest.running && routing.acceptReply);
            verify(routing.snapshot === null);
            reply(routeWorker, {ok: true, value: {ipv4: [], ipv6: [], dns: []}});
            tryVerify(() => routing.snapshot !== null);
            compare(routing.snapshot.dns.length, 0);
            verify(!routing.copyValue("dns", "127.0.0.53", ""));
            fresh.visible = false;
            verify(routing.snapshot === null);
        }
        function test_network_connectivity_requires_explicit_action_and_discards_stale_reply() {
            scene.standaloneMode = true;
            scene.device = null;
            const fresh = createTemporaryObject(freshControlsFactory, root, {width: 300});
            verify(fresh !== null);
            fresh.buildDisclosures();
            const card = findChild(fresh, "networkInfoCard");
            const check = findChild(card, "networkConnectivityCard");
            const request = findChild(check, "networkConnectivityRequest");
            const worker = findChild(request, "bridgeWorker");
            const button = findChild(check, "networkConnectivityStart");
            fresh.networkInfoExpanded = true;
            verify(!request.running);
            verify(check.snapshot === null);
            tryVerify(() => button.visible && button.enabled);
            verify(button.width >= 48 && button.height >= 48);
            verify(fresh.focusControl(button.objectName));
            keyClick(Qt.Key_Return);
            tryVerify(() => request.running);
            compare(worker.command.slice(-1), ["network-connectivity-check"]);
            verify(!button.enabled);
            function reply(value) {
                worker.stdout.text = JSON.stringify({ok: true, value: value});
                worker.stdout.streamFinished();
                worker.running = false;
                worker.exited(0, 0);
            }
            fresh.networkInfoExpanded = false;
            fresh.networkInfoExpanded = true;
            reply({connectivity: "full", resolution: "resolved"});
            tryVerify(() => !request.running);
            verify(check.snapshot === null);
            verify(check.startCheck());
            reply({connectivity: "portal", resolution: "unresolved"});
            tryVerify(() => check.snapshot !== null);
            compare(findChild(check, "networkConnectivityStatus").text, "인터넷 검사 · 로그인 필요");
            compare(findChild(check, "networkResolutionStatus").text, "이름 해석 · 확인 실패");
            compare(findChild(check,"networkConnectivitySeal").kind,"attention");
            compare(findChild(check,"networkResolutionSeal").kind,"cross");
            verify(findChild(check, "networkConnectivityAdvice").text.includes("로그인"));
            verify(findChild(check, "networkResolutionAdvice").text.includes("DNS"));
            verify(check.connectivityAdvice("full") === "");
            verify(check.resolutionAdvice("resolved") === "");
            verify(check.validatedSnapshot({connectivity: "invented", resolution: "resolved"}) === null);
            check.reset();
            verify(check.snapshot === null);
            verify(!request.running);
            fresh.visible = false;
            verify(!check.startCheck());
        }
        function test_network_disabled_disclosure_discards_private_observations() {
            scene.standaloneMode = true;
            scene.device = null;
            const fresh = createTemporaryObject(freshControlsFactory,root,{width:300});
            fresh.buildDisclosures();
            const card = findChild(fresh,"networkInfoCard");
            const routing = findChild(card,"networkRoutingCard");
            const check = findChild(card,"networkConnectivityCard");
            const addrReq=findChild(card,"networkInfoRequest");
            const routeReq=findChild(routing,"networkRoutingRequest");
            const checkReq=findChild(check,"networkConnectivityRequest");
            function reply(req,value) {
                const worker=findChild(req,"bridgeWorker");
                worker.stdout.text=JSON.stringify({ok:true,value:value});
                worker.stdout.streamFinished();
                worker.running=false;
                worker.exited(0,0);
            }
            fresh.networkInfoExpanded=true;
            tryVerify(()=>addrReq.running&&routeReq.running);
            reply(addrReq,{interfaces:[{name:"eth0",linkState:"up",addresses:[{family:4,address:"192.0.2.8",prefix:24}]}]});
            reply(routeReq,{ipv4:[],ipv6:[],dns:["127.0.0.53"]});
            tryVerify(()=>card.summaryReady);
            verify(check.startCheck());
            fresh.enabled=false;
            verify(card.rows===null && routing.snapshot===null && check.snapshot===null);
            verify(!card.copyAddress("eth0","192.0.2.8",4,24));
            verify(!routing.copyValue("dns","127.0.0.53",""));
            verify(!card.copySummary() && !check.startCheck());
            reply(checkReq,{connectivity:"full",resolution:"resolved"});
            tryVerify(()=>!checkReq.running);
            verify(check.snapshot===null);
            fresh.enabled=true;
            tryVerify(()=>addrReq.running&&routeReq.running);
            verify(!checkReq.running && check.snapshot===null);
            verify(!card.summaryReady);
        }
        function test_network_copy_contact_cannot_cross_observation_replacement() {
            const button=createTemporaryObject(networkCopyFixture,root,{theme:config,width:160,height:50,z:1000,
                observation:{},payload:"192.0.2.1",text:"복사"});
            verify(button);
            let values=[];
            button.observedCopy.connect(value=>values.push(value));
            const old=button.observation;
            mousePress(button,80,25);
            verify(button.pressed);
            button.observation={};
            button.observation=old;
            mouseRelease(button,80,25);
            compare(values,[]);
            mouseClick(button,80,25);
            compare(values,["192.0.2.1"]);
            mousePress(button,80,25);
            button.payload="192.0.2.2";
            mouseRelease(button,80,25);
            compare(values.length,1);
            button.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(values,["192.0.2.1","192.0.2.2"]);
        }
        function test_network_summary_copy_excludes_addresses_and_waits_for_current_results() {
            scene.standaloneMode = true;
            scene.device = null;
            const fresh = createTemporaryObject(freshControlsFactory, root, {width: 300});
            verify(fresh !== null);
            fresh.buildDisclosures();
            const card = findChild(fresh, "networkInfoCard");
            const routing = findChild(card, "networkRoutingCard");
            const check = findChild(card, "networkConnectivityCard");
            const addressRequest = findChild(card, "networkInfoRequest");
            const routeRequest = findChild(routing, "networkRoutingRequest");
            const checkRequest = findChild(check, "networkConnectivityRequest");
            const button = findChild(card, "networkSummaryCopy");
            function reply(request, value) {
                const worker = findChild(request, "bridgeWorker");
                worker.stdout.text = JSON.stringify(value);
                worker.stdout.streamFinished();
                worker.running = false;
                worker.exited(value.ok ? 0 : 1, 0);
            }
            Quickshell.clipboardText = "기존";
            verify(!card.copySummary());
            fresh.networkInfoExpanded = true;
            tryVerify(() => addressRequest.running && routeRequest.running);
            verify(!card.copySummary());
            reply(addressRequest, {ok: true, value: {interfaces: [
                {name: "private-device", linkState: "up", addresses: [
                    {family: 4, address: "192.0.2.8", prefix: 24},
                    {family: 6, address: "2001:db8::8", prefix: 64}]},
                {name: "other-device", linkState: "down", addresses: []}]}});
            tryVerify(() => card.rows !== null);
            verify(!card.copySummary());
            reply(routeRequest, {ok: true, value: {ipv4: [
                {device: "private-device", gateway: "192.0.2.1", metric: 100},
                {device: "other-device", gateway: null, metric: null}],
                ipv6: null, dns: ["127.0.0.53"]}});
            tryVerify(() => button.visible && button.enabled);
            verify(button.width >= 48 && button.height >= 48);
            compare(Quickshell.clipboardText, "기존");
            verify(fresh.focusControl(button.objectName));
            keyClick(Qt.Key_Return);
            let report = Quickshell.clipboardText;
            verify(report.includes("IPv4 1개"));
            verify(report.includes("IPv6 1개"));
            verify(report.includes("링크 연결 안 됨"));
            verify(report.includes("게이트웨이 1개"));
            verify(report.includes("직접 연결 1개"));
            verify(report.includes("IPv6 기본 경로: 확인 불가"));
            verify(report.includes("시스템 DNS: 1개"));
            verify(report.includes("연결 검사: 미실행"));
            verify(card.summaryCopied);
            const receipt = findChild(card, "networkSummaryReceipt");
            verify(receipt.visible);
            const previous = card.rows;
            verify(fresh.focusControl(button.objectName));
            keyPress(Qt.Key_Space);
            verify(button.pressed);
            card.rows = previous.concat([{name:"extra-private-device",linkState:"pending",addresses:[]}]);
            verify(!card.summaryCopied);
            keyRelease(Qt.Key_Space);
            compare(Quickshell.clipboardText, report, "held copy cannot publish the new report");
            verify(card.summaryRetry && receipt.visible);
            verify(receipt.text.includes("다시 복사"));
            keyClick(Qt.Key_Space);
            verify(card.summaryCopied && !card.summaryRetry);
            verify(Quickshell.clipboardText.includes("활성 네트워크 장치: 3개"));
            verify(!Quickshell.clipboardText.includes("extra-private-device"));
            const obsolete = card.summaryIntent();
            card.rows = previous;
            verify(!card.summaryCopied && !receipt.visible);
            verify(!card.copySummary(obsolete));
            verify(card.copySummary());
            compare(Quickshell.clipboardText, report);
            for (const secret of ["private-device", "other-device", "192.0.2.8",
                    "2001:db8::8", "192.0.2.1", "127.0.0.53"])
                verify(!report.includes(secret), secret);
            verify(check.startCheck());
            verify(!card.copySummary());
            compare(Quickshell.clipboardText, report);
            reply(checkRequest, {ok: true, value: {connectivity: "portal", resolution: "unresolved"}});
            tryVerify(() => button.enabled);
            verify(card.copySummary());
            report = Quickshell.clipboardText;
            verify(report.includes("로그인 필요"));
            verify(report.includes("이름 해석 · 확인 실패"));
            fresh.networkInfoExpanded = false;
            verify(!card.copySummary());
            compare(Quickshell.clipboardText, report);
        }
        function test_recent_folder_favorite_uses_existing_writer_and_keeps_list_open() {
            tryCompare(config,"settingsLoaded",true);
            const store = findChild(config,"settingsStore");
            controls.favoriteFoldersExpanded = false;
            controls.recentFilesExpanded = true;
            const read = findChild(controls,"recentFilesRequest");
            const readWorker = findChild(read,"bridgeWorker");
            tryVerify(() => read.running);
            const key = "a".repeat(64);
            const path = "/home/user/프로젝트";
            readWorker.stdout.text = JSON.stringify({ok:true,value:{rows:[
                {id:key,name:"model.blend",folder:path,canOpen:true}
            ]}});
            readWorker.stdout.streamFinished();
            readWorker.running = false;
            readWorker.exited(0,0);
            tryVerify(() => !read.running);
            const add = findChild(controls,"recentFavoriteFolder_" + key);
            verify(!!add);
            tryVerify(() => add.visible && add.enabled && add.width >= 48 && add.height >= 48);
            verify(controls.focusControl(add.objectName));
            keyClick(Qt.Key_Return);
            verify(controls.favoriteFoldersExpanded);
            verify(controls.recentFilesExpanded);
            const request = findChild(controls,"favoriteFoldersRequest");
            const worker = findChild(request,"bridgeWorker");
            tryVerify(() => request.running);
            compare(worker.command.slice(-2),["validate",path]);
            worker.stdout.text = JSON.stringify({ok:true,value:{path:path}});
            worker.stdout.streamFinished();
            worker.running = false;
            worker.exited(0,0);
            tryVerify(() => config.pendingOptions !== null);
            compare(config.favoriteFolders,[]);
            store.finishSave();
            tryCompare(config,"favoriteFolders",[path]);
            tryCompare(add,"text","등록됨");
            verify(!add.enabled);
            verify(findChild(controls,"favoriteFoldersMessage").text.includes("추가했습니다"));
            controls.recentFilesExpanded = false;
            controls.favoriteFoldersExpanded = false;
        }
        function test_closed_disclosures_build_on_first_open_and_are_kept_data() {
            return ["network", "accessibility", "timer", "favorites", "recent", "info", "more"].map(tag => ({tag: tag}));
        }
        function test_closed_disclosures_build_on_first_open_and_are_kept(data) {
            scene.standaloneMode = true;
            const open = {
                network: ["networkInfoCard", (sheet, on) => { sheet.networkInfoExpanded = on; }],
                accessibility: ["quickHighContrast", (sheet, on) => { sheet.accessibilityExpanded = on; }],
                timer: ["focusStart", (sheet, on) => { findChild(sheet, "timerCard").optionsOpen = on; }],
                favorites: ["favoriteFoldersCard", (sheet, on) => { sheet.favoriteFoldersExpanded = on; }],
                // The recent list can add favorites, so it needs that card too.
                recent: ["favoriteFoldersCard", (sheet, on) => { sheet.recentFilesExpanded = on; }],
                info: ["homeStorageGroup", (sheet, on) => { sheet.infoExpanded = on; }],
                more: ["secondaryShortcuts", (sheet, on) => { sheet.moreExpanded = on; }]
            }[data.tag];
            const fresh = createTemporaryObject(freshControlsFactory, root);
            verify(fresh !== null);
            wait(0);
            compare(findChild(fresh, open[0]), null, "closed content is not built with the sheet");
            open[1](fresh, true);
            const built = findChild(fresh, open[0]);
            verify(built !== null, "opening builds it at once");
            open[1](fresh, false);
            wait(0);
            compare(findChild(fresh, open[0]), built, "closing keeps it");
            open[1](fresh, true);
            compare(findChild(fresh, open[0]), built);
        }
        function test_first_disclosure_constructs_motion_on_demand_and_can_reverse() {
            config.applyOptions(config.normalized({animationsEnabled: true, motionDistance: 12}));
            scene.standaloneMode = true;
            scene.device = {wifi: {enabled: true}, wifiList: [{name: "Home", active: true}]};
            const fresh = createTemporaryObject(freshControlsFactory, root);
            verify(!!fresh, "Component exists");
            const drawer = findChild(fresh, "radioDrawer");
            verify(!!drawer, "Object exists");
            compare(findChild(drawer, "controlsDisclosureBody"), null);
            compare(drawer.savedWifiRows.length, 0);
            fresh.toggleRadioDrawer("wifi");
            const body = findChild(drawer, "controlsDisclosureBody");
            verify(!!body, "Object exists");
            compare(drawer.savedWifiRows.length, 1);
            verify(body.enabled);
            tryVerify(() => drawer.reveal > 0 && drawer.reveal < 1);
            fresh.toggleRadioDrawer("wifi");
            verify(!body.enabled);
            fresh.toggleRadioDrawer("wifi");
            compare(findChild(drawer, "controlsDisclosureBody"), body);
            tryCompare(drawer, "reveal", 1);
        }
        function test_idle_timer_and_empty_history_build_only_when_needed() {
            scene.standaloneMode = true;
            const recording = createTemporaryObject(recordingComponent, root, {nativeMode: true});
            verify(!!recording, "Component exists");
            scene.recordingTool = recording;
            const fresh = createTemporaryObject(freshControlsFactory, root);
            verify(!!fresh, "Component exists");
            verify(findChild(fresh, "timerStartToggle").visible);
            verify(findChild(fresh, "screenRecordingToggle").visible);
            compare(findChild(fresh, "timerPause"), null);
            compare(findChild(fresh, "recordingHistoryChoice"), null);
            verify(countdown.start(3));
            const pause = findChild(fresh, "timerPause");
            verify(!!pause, "Object exists");
            verify(fresh.focusControl("timerCurrent"));
            verify(pause.activeFocus);
            countdown.cancel();
            verify(!pause.visible);
            verify(countdown.start(2));
            compare(findChild(fresh, "timerPause"), pause);
            recording.recentRecordings = [{path: "/tmp/Recordings/marshmallow-native-20261207-123456-" + "a".repeat(32) + ".mp4", savedAt: Date.now()}];
            verify(findChild(fresh, "recordingHistoryChoice").visible);
            recording.recentRecordings = [];
            tryVerify(() => findChild(fresh, "recordingHistoryChoice") === null);
            scene.recordingTool = null;
        }
        function test_focus_route_builds_and_opens_a_closed_disclosure() {
            scene.standaloneMode = true;
            const fresh = createTemporaryObject(freshControlsFactory, root);
            verify(fresh !== null);
            wait(0);
            compare(findChild(fresh, "externalStorageRefresh"), null);
            verify(fresh.focusControl("externalStorageRefresh"));
            verify(fresh.infoExpanded);
            verify(findChild(fresh, "externalStorageRefresh").activeFocus);
            compare(findChild(fresh, "quickHighContrast"), null);
            compare(findChild(fresh, "focusStart"), null);
            compare(findChild(fresh, "networkInfoCard"), null);
            verify(!fresh.focusControl("noSuchControl"));
        }
        function test_closed_device_lists_defer_first_construction() {
            scene.standaloneMode = true;
            scene.device = {wifi: {enabled: true, name: "Home"}, wifiList: [{name: "Home", active: true}],
                sinks: [{id: 9, name: "Speaker"}], defaultSink: 9};
            scene.standaloneDisplays = [{name:"DP-1",width:2560,height:1440,scale:2,refreshHz:60,transform:"normal"}];
            scene.standaloneScreens = [{name:"DP-1",x:0,y:0,width:1280,height:720}];
            const fresh = createTemporaryObject(freshControlsFactory, root);
            verify(fresh !== null);
            wait(0);
            verify(findChild(fresh, "wifiProfile_Home") === null);
            verify(findChild(fresh, "audioOutput_9") === null);
            verify(findChild(fresh, "standaloneDisplay-DP-1") === null);
            verify(findChild(fresh, "displayLayout-DP-1") === null);
            fresh.toggleRadioDrawer("wifi");
            tryVerify(() => findChild(fresh, "wifiProfile_Home") !== null);
            fresh.toggleRadioDrawer("wifi");
            verify(findChild(fresh, "wifiProfile_Home") !== null, "retain delegate through close");
            findChild(fresh, "audioOutputPicker").expanded = true;
            tryVerify(() => findChild(fresh, "audioOutput_9") !== null);
            fresh.infoExpanded = true;
            tryVerify(() => findChild(fresh, "standaloneDisplay-DP-1") !== null);
            tryVerify(() => findChild(fresh, "displayLayout-DP-1") !== null);
            scene.standaloneDisplays = [];
            tryVerify(() => findChild(fresh, "standaloneDisplay-DP-1") === null);
        }
        function test_audio_input_indicator_is_not_a_mute_indicator() {
            const label = findChild(controls, "audioInputPrivacyStatus");
            verify(label !== null);
            scene.device = {mic: {available: true, muted: false, value: 50}};
            verify(!label.visible);
            scene.privacyState = {active: true, activeInputStreams: 2};
            verify(label.visible);
            const status = findChild(controls, "audioInputPrivacyLabel");
            compare(status.text, "마이크 사용 중");
            scene.privacyState = {active: true, activeInputStreams: 4};
            compare(status.text, "마이크 사용 중", "quick controls describe mic use, not stream counts");
            scene.device = {mic: {available: true, muted: true, value: 50}};
            verify(label.visible, "a muted input can still have an active stream");
            scene.privacyState = {active: false, activeInputStreams: 0};
            verify(!label.visible);
            scene.privacyState = null;
            verify(!label.visible);
        }
        function init() {
            scene.recordingTool = null;
            countdown.cancel();
            config.pendingOptions = null;
            config.queuedOptions = null;
            config.applyOptions(config.normalized({focusMinutes: 40, breakMinutes: 7, animationsEnabled: false}));
            countdown.standaloneMode = false;
            controls.height = 740;
            controls.width = 300;
            controls.visible = true;
            scene.calendarOpen = false;
            scene.captureReady = false;
            scene.pairingVerified = false;
            scene.pairingRequested = false;
            scene.modules = [];
            scene.sessionActions = [];
            scene.standaloneMode = false;
            scene.magnifierAvailable = false;
            controls.magnifierExpanded = false;
            scene.startupAppsAvailable = false;
            controls.startupAppsExpanded = false;
            scene.idleInhibit = null;
            scene.autoLockState = null;
            controls.autoLockExpanded = false;
            scene.nightLight = null;
            scene.screenIdleReady=false;
            idleLease.screenAvailable=false;
            idleLease.sessionAllowed=true;
            const idleWorker=findChild(idleLease,"idleInhibitWorker");
            idleWorker.running=false;
            idleWorker.pidReady=true;
            idleLease.finish(idleLease.ticket);
            scene.standaloneDisplays = [];
            scene.standaloneScreens = [];
            controls.logoutConfirmation = false;
            controls.suspendConfirmation = false;
            controls.switchUserConfirmation = false;
            controls.finishSwitchUserLock();
            controls.switchUserOffer = null;
            // A --check another test's opening left unanswered must not hold the next one.
            const switchUserCheck = findChild(controls, "standaloneSwitchUserCheck");
            if (switchUserCheck?.running) {
                const worker = findChild(switchUserCheck, "bridgeWorker");
                worker.stdout.text = JSON.stringify({ok:false, error:"test-reset"});
                worker.stdout.streamFinished();
                worker.running = false;
                worker.exited(1, 0);
                tryVerify(() => !switchUserCheck.running);
            }
            controls.diagnosticsExpanded = false;
            controls.systemTimeExpanded = false;
            controls.systemUpdatesExpanded = false;
            controls.editingShortcuts = false;
            controls.moreExpanded = false;
            controls.accessibilityExpanded = false;
            config.settingsWritable = true;
            controls.infoExpanded = false;
            controls.audioDevicesExpanded = false;
            controls.defaultAppsExpanded = false;
            findChild(controls, "timerCard").optionsOpen = false;
            scene.sessionExtrasRequest = 0;
            scene.sessionExtrasFocusRequested = false;
            scene.sessionExtras = null;
            findChild(controls, "controlsScroller").contentY = 0;
            controls.diagnosticRows = [];
            controls.diagnosticReport = "";
            controls.diagnosticAccept = false;
            controls.diagnosticMessage = "";
            // A saved-network or nearby join left pending by an earlier case
            // would otherwise disable every Wi-Fi row in the next one.
            controls.finishWifiConnect();
            controls.nearbyJoining = "";
            controls.closeSecureJoin(false);
            controls.closeHiddenJoin(false);
            scene.wifiSecureJoinReady = false;
            scene.secureJoinAccepts = true;
            scene.secureJoins = [];
            scene.wifiHiddenJoinReady = false;
            scene.hiddenJoinAccepts = true;
            scene.hiddenJoins = [];
            scene.notify = null;
            scene.page = "controls";
            scene.actionMessage = "";
            scene.device = null;
            scene.deviceState.mutationBusy = false;
            scene.deviceState.stale = false;
            scene.wifiDisconnecting = "";
            scene.powerProfileBusy = false;
            scene.deviceState.powerProfileMessage = "";
            scene.batteryState = null;
            scene.liveVolume = null;
            scene.audioState = null;
            scene.privacyState = null;
            pipewire.percent = 30;
            pipewire.micPercent = 45;
            pipewire.muted = false;
            pipewire.micMuted = false;
            pipewire.sourceReady = false;
            pipewire.sinkReady = false;
            pipewire.outputs = [];
            pipewire.defaultSink = null;
            pipewire.sink = null;
            pipewire.source = null;
            pipewire.sourceNodes = [];
            pipewire.outputSelectionAvailable = false;
            pipewire.outputNodes = [];
            pipewire.sinkSelectionBusy = false;
            pipewire.sinkSelectionMessage = "";
            pipewire.requestedSink = null;
            pipewire.sourceSelectionBusy = false;
            pipewire.sourceSelectionMessage = "";
            pipewire.requestedSource = null;
            scene.actions = [];
            scene.btPairingAvailable = false;
            scene.btPairing = null;
            scene.btPairingOwned = false;
            controls.btForgetAddress = "";
            controls.btPairingNotice = "";
            scene.btRequests = [];
            scene.vpnReady = false;
            scene.runActionReturn = undefined;
            const vpnCard = findChild(controls, "vpnCard");
            vpnCard.pendingUuid = "";
            vpnCard.pendingVerb = "";
            vpnCard.failedUuid = "";
            vpnCard.message = "";
            wait(20);
        }
        function cleanup() { countdown.cancel(); Quickshell.testDaemon = ""; }
        function button(name) {
            const item = findChild(controls, name);
            verify(item !== null, name + " exists");
            verify(item.width >= 48 && item.height >= 48, name + " touch target");
            return item;
        }
        // Opens a closed disclosure around the control first, as settings
        // search does, then presses it from the keyboard.
        function activate(name) {
            controls.focusControl(name);
            const item = button(name);
            item.forceActiveFocus(Qt.TabFocusReason);
            wait(20);
            keyClick(Qt.Key_Space);
            return item;
        }
        function test_vpn_card_shows_saved_profiles_and_sends_one_request_per_tap() {
            const home = {uuid: "0b1e8a4e-5c3d-4f6a-9b2c-1d2e3f4a5b6c", name: "Home OpenVPN", kind: "openvpn", state: "inactive"};
            const office = {uuid: "a1b2c3d4-e5f6-4a7b-8c9d-0e1f2a3b4c5d", name: "사무실 WireGuard", kind: "wireguard", state: "active"};
            const wifi = {enabled: true, name: "Cafe", state: "connected"};
            const homeName = "vpnProfile_" + home.uuid;
            const officeName = "vpnProfile_" + office.uuid;
            const row = (name, state) => {
                const item = findChild(controls, name);
                return item && item.modelData.state === state ? item : null;
            };
            const card = findChild(controls, "vpnCard");
            verify(card !== null);
            scene.device = {wifi: wifi, vpnProfiles: [home, office]};
            verify(!card.visible, "hidden outside the standalone session");
            scene.standaloneMode = true;
            verify(!card.visible, "hidden without the daemon's VPN control");
            scene.vpnReady = true;
            scene.device = {wifi: wifi, vpnProfiles: []};
            verify(!card.visible, "no empty card without a saved profile");
            scene.device = {wifi: wifi};
            verify(!card.visible);
            scene.device = {wifi: wifi, vpnProfiles: [home, office]};
            tryVerify(() => card.visible && row(homeName, "inactive") !== null);
            const homeRow = button(homeName);
            const officeRow = button(officeName);
            compare(homeRow.text, "Home OpenVPN");
            compare(homeRow.detail, "OpenVPN");
            compare(homeRow.status, "");
            compare(officeRow.detail, "WireGuard");
            compare(officeRow.status, "연결됨");
            verify(officeRow.current);
            verify(officeRow.label.includes("연결 끊기"));
            scene.deviceState.mutationBusy = true;
            verify(!homeRow.enabled, "the shared device lease is busy");
            scene.deviceState.mutationBusy = false;
            scene.deviceState.stale = true;
            verify(!homeRow.enabled, "a stale list cannot be acted on");
            scene.deviceState.stale = false;
            verify(homeRow.enabled);
            activate(homeName);
            compare(scene.actions, [{action: "vpn-connect", value: home.uuid}]);
            compare(homeRow.status, "연결 중…");
            verify(!homeRow.enabled && !officeRow.enabled, "one VPN request at a time");
            verify(!card.toggle(office));
            compare(scene.actions.length, 1);
            // A result for another verb is not this card's.
            scene.vpnActionFinished("vpn-disconnect", true, "", "");
            compare(card.pendingUuid, home.uuid);
            scene.vpnActionFinished("vpn-connect", false, "no-secrets",
                "VPN 비밀번호나 인증 정보가 필요합니다. 배포판의 네트워크 설정 도구에서 확인하세요.");
            compare(homeRow.status, "실패");
            const message = findChild(controls, "vpnMessage");
            verify(message.visible);
            verify(message.text.includes("배포판의 네트워크 설정 도구"));
            verify(homeRow.enabled);
            activate(officeName);
            compare(scene.actions[1], {action: "vpn-disconnect", value: office.uuid});
            compare(officeRow.status, "연결 끊는 중…");
            compare(homeRow.status, "", "a new tap clears the old failure");
            verify(!message.visible);
            scene.vpnActionFinished("vpn-disconnect", true, "", "");
            compare(card.pendingUuid, "");
            verify(!message.visible);
            // A starting profile can be cancelled; one that is going down waits.
            scene.device = {wifi: wifi, vpnProfiles: [Object.assign({}, home, {state: "activating"}), Object.assign({}, office, {state: "deactivating"})]};
            tryVerify(() => row(homeName, "activating") !== null && row(officeName, "deactivating") !== null);
            const starting = button(homeName);
            compare(starting.status, "연결 중…");
            verify(starting.label.includes("연결 취소"));
            compare(button(officeName).status, "연결 끊는 중…");
            verify(!button(officeName).enabled);
            // A tap made on a row that has since changed does nothing.
            verify(!card.toggle(home));
            compare(scene.actions.length, 2);
            // The screen may refuse; the card is freed and says why.
            scene.runActionReturn = false;
            scene.actionMessage = "앞선 작업을 마친 뒤 다시 시도하세요.";
            activate(homeName);
            compare(scene.actions[2], {action: "vpn-disconnect", value: home.uuid});
            compare(card.pendingUuid, "");
            compare(message.text, "앞선 작업을 마친 뒤 다시 시도하세요.");
            verify(button(homeName).enabled);
            scene.vpnReady = false;
            verify(!card.visible);
            compare(card.message, "");
        }
        function test_quick_accessibility_uses_shared_pending_settings_and_keyboard() {
            config.applyOptions(config.normalized({animationsEnabled:true,reducedMotion:false,highContrast:false,
                reduceTransparency:false,textScale:1}));
            const store = findChild(config,"settingsStore");
            controls.width = 280;
            const open = findChild(controls,"quickAccessibilityToggle");
            verify(open.visible && open.height >= 48);
            verify(!controls.accessibilityExpanded);
            verify(!controls.setAccessibilityOption("highContrast",true));
            activate("quickAccessibilityToggle");
            verify(controls.accessibilityExpanded);
            const contrast = button("quickHighContrast");
            contrast.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            verify(config.editingOptions.highContrast);
            const solid = button("quickReduceTransparency");
            solid.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Space);
            verify(config.editingOptions.reduceTransparency);
            store.finishSave();
            tryVerify(() => config.pendingOptions !== null, 1000, "Queued setting starts after the first save callback");
            store.finishSave();
            verify(config.highContrast && config.reduceTransparency);
            const large = button("quickTextScale-130");
            large.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Space);
            verify(config.editingOptions.textScale === 1.3);
            store.finishSave();
            compare(config.textScale,1.3);
            verify(large.Accessible.checked);
            verify(!controls.setAccessibilityOption("opacityPercent",50));
            verify(!controls.setAccessibilityOption("textScale",2));
            config.setOption("animationsEnabled",false);
            store.finishSave();
            verify(!findChild(controls,"quickReducedMotion").enabled);
            verify(!controls.setAccessibilityOption("reducedMotion",true));
            config.settingsWritable = false;
            verify(!contrast.enabled);
            verify(findChild(controls,"quickAccessibilitySaveStatus").visible);
            config.settingsWritable = true;
            controls.visible = false;
            verify(!controls.accessibilityExpanded);
        }
        function test_temporary_quiet_tile_cancels_without_writing_preferences() {
            const liveCenter = createTemporaryObject(timedQuietCenterComponent, root);
            verify(liveCenter !== null);
            scene.notify = liveCenter;
            try {
                verify(!config.editingOptions.doNotDisturb);
                verify(liveCenter.startTemporaryQuiet());
                const tile = button("dndToggle");
                tryCompare(tile, "on", true);
                compare(tile.status, "60분 남음");
                tile.forceActiveFocus(Qt.TabFocusReason);
                keyClick(Qt.Key_Space);
                tryCompare(liveCenter, "temporaryQuietRemaining", 0);
                tryCompare(tile, "on", false);
                verify(!config.editingOptions.doNotDisturb);
                compare(config.pendingOptions, null);
            } finally {
                scene.notify = null;
            }
        }
        function test_standalone_focus_owns_quiet_even_without_plasma_preference() {
            scene.standaloneMode=true;
            countdown.standaloneMode=true;
            config.applyOptions(config.normalized({shellNotifications:false,doNotDisturb:false,animationsEnabled:false}));
            verify(!config.shellNotifications);
            verify(countdown.startFocus(5));
            verify(countdown.quietOwned);
            countdown.cancel();
            verify(!countdown.quietOwned);
            verify(!countdown.active);
        }
        function test_configured_focus_pause_resume_cancel() {
            activate("focusStart");
            compare(countdown.running, true);
            compare(countdown.focus, true);
            compare(countdown.total, 2400);
            compare(findChild(controls, "timerHeading").text, "집중 · 40:00", "same clock format as the island");
            compare(controls.clock(299), "04:59");
            compare(controls.clock(3723), "1:02:03");
            activate("timerPause");
            compare(countdown.paused, true);
            activate("timerPause");
            compare(countdown.running, true);
            activate("timerCancel");
            compare(countdown.active, false);
            compare(countdown.finished, false);
        }
        function test_current_timer_focus_follows_live_state_without_starting_or_canceling() {
            countdown.cancel();
            verify(controls.focusControl("timerCurrent"));
            verify(button("timerStartToggle").activeFocus);
            verify(!countdown.active);
            verify(countdown.startFocus(5));
            verify(controls.focusControl("timerCurrent"));
            verify(button("timerPause").activeFocus);
            verify(countdown.running);
            countdown.pause();
            verify(controls.focusControl("timerCurrent"));
            verify(button("timerPause").activeFocus);
            verify(countdown.paused);
            countdown.resume();
            countdown.tick(countdown.endsAt);
            verify(controls.focusControl("timerCurrent"));
            verify(button("timerCancel").activeFocus);
            verify(countdown.finished);
            countdown.cancel();
            verify(controls.focusControl("timerCurrent"));
            verify(button("timerStartToggle").activeFocus);
            verify(!countdown.active && !countdown.finished);
        }
        function test_reset_paused_timer_from_controls() {
            countdown.start(3);
            const reset = button("timerResetPaused");
            verify(!reset.visible);
            countdown.pause();
            countdown.pausedMilliseconds = 45000;
            countdown.remaining = 45;
            tryVerify(() => reset.visible && reset.enabled && reset.width >= 48 && reset.height >= 48);
            activate("timerResetPaused");
            compare(countdown.remaining,180);
            verify(countdown.paused && !countdown.running);
            verify(!reset.enabled);
            verify(button("timerPause").activeFocus);
        }
        function test_timer_subtract_minute_keyboard_and_boundary() {
            countdown.start(3);
            countdown.pause();
            const less = button("timerSubtractMinute");
            tryVerify(() => less.visible && less.enabled && less.width >= 48 && less.height >= 48);
            activate("timerSubtractMinute");
            compare(countdown.total, 120);
            activate("timerSubtractMinute");
            compare(countdown.total, 60);
            verify(!less.enabled);
            verify(countdown.paused && !countdown.finished);
            activate("timerAddMinute");
            compare(countdown.total, 120);
            verify(less.enabled);
        }
        function test_custom_timer_seconds_and_invalid_input() {
            activate("timerStartToggle");
            const mins = button("timerCustomMinutes");
            const secs = button("timerCustomSeconds");
            const start = button("timerCustomStart");
            mins.text = "1800";
            secs.text = "0";
            compare(mins.text, "1800", "do not truncate an invalid paste into a valid duration");
            verify(!start.enabled);
            mins.text = "180";
            secs.text = "01";
            verify(!start.enabled);
            mins.text = "0";
            secs.text = "00";
            verify(!start.enabled);
            secs.text = "30";
            verify(start.enabled);
            for (const item of [mins, secs, start]) {
                const point = item.mapToItem(controls, 0, 0);
                verify(point.x >= 0 && point.x + item.width <= controls.width + 1);
            }
            secs.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            verify(countdown.running);
            compare(countdown.total, 30);
            verify(!countdown.focus && !countdown.rest);
            compare(findChild(controls, "timerHeading").text, "00:30");
            countdown.cancel();
            activate("timerStartToggle");
            compare(mins.text, "");
            compare(secs.text, "");
            mins.text = "2";
            secs.text = "05";
            activate("timerCustomStart");
            compare(countdown.total, 125);
            verify(!countdown.startSeconds(1), "a stale input cannot replace an active countdown");
            countdown.cancel();
        }
        function test_repeat_completed_timer_by_keyboard_on_narrow_sheet() {
            verify(countdown.startSeconds(125));
            countdown.tick(countdown.endsAt);
            tryVerify(() => button("timerRepeat").visible);
            const repeat = button("timerRepeat");
            compare(repeat.text, "02:05 다시");
            verify(repeat.height >= 48);
            const point = repeat.mapToItem(controls, 0, 0);
            verify(point.x >= 0 && point.x + repeat.width <= controls.width + 1);
            repeat.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            verify(countdown.running);
            compare(countdown.total, 125);
            verify(!countdown.focus && !countdown.rest);
            verify(!repeat.visible);
            tryVerify(() => button("timerPause").activeFocus);
            countdown.cancel();
            countdown.startFocus(5);
            countdown.tick(countdown.endsAt);
            verify(!repeat.visible);
            verify(button("breakNext").visible);
        }
        function test_completion_confirmation_and_configured_break() {
            countdown.startFocus(5);
            countdown.tick(countdown.endsAt);
            wait(20);
            verify(button("timerCancel").visible);
            activate("timerCancel");
            compare(countdown.finished, false);
            activate("breakStart");
            compare(countdown.running, true);
            compare(countdown.focus, false);
            compare(countdown.total, 420);
        }
        function test_flow_keeps_buttons_inside_narrow_sheet() {
            // Open the lazy options just as a user does. This test must also
            // work when no earlier case has ever started a countdown.
            verify(controls.focusControl("focusStart"));
            for (const state of ["idle", "running", "finished"]) {
                if (state === "running") countdown.startFocus(5);
                else if (state === "finished") countdown.tick(countdown.endsAt);
                const actions = state === "idle" ? ["focusStart", "breakStart"]
                    : state === "running" ? ["timerPause", "timerCancel"] : ["timerCancel", "breakNext"];
                for (const name of actions) {
                    tryVerify(() => findChild(controls, name)?.visible === true, 2000, name + " is visible");
                    const item = button(name);
                    tryVerify(() => {
                        const point = item.mapToItem(controls, 0, 0);
                        return point.x >= 0 && point.x + item.width <= controls.width + 1;
                    }, 2000, name + " fits the 300px sheet");
                }
            }
        }
        function test_keyboard_focus_scrolls_short_sheet_to_the_action() {
            controls.height = 100;
            countdown.startFocus(5);
            wait(20);
            const cancel = button("timerCancel");
            cancel.forceActiveFocus(Qt.TabFocusReason);
            tryVerify(() => {
                const point = cancel.mapToItem(controls, cancel.width / 2, cancel.height / 2);
                return point.y >= 0 && point.y <= controls.height;
            }, 1000, "focused timer action is scrolled into view");
            keyClick(Qt.Key_Space);
            compare(countdown.active, false);
        }
        function test_focus_reveal_waits_for_last_contact_and_respects_manual_scroll() {
            controls.height = 160;
            countdown.startFocus(5);
            wait(20);
            const scroller = findChild(controls, "controlsScroller");
            const cancel = button("timerCancel");
            scroller.contentY = scroller.originY;
            const first = scroller.acquireScrollLock(true);
            const second = scroller.acquireScrollLock(true);
            try {
                verify(first > 0 && second > 0 && first !== second);
                compare(scroller.interactionLocks, 2);
                const before = scroller.contentY;
                cancel.forceActiveFocus(Qt.TabFocusReason);
                wait(50);
                compare(scroller.contentY, before);
                scroller.releaseScrollLock(first);
                wait(50);
                compare(scroller.interactionLocks, 1);
                compare(scroller.contentY, before);
                scroller.releaseScrollLock(second);
                compare(scroller.interactionLocks, 0);
                tryVerify(() => {
                    const p = cancel.mapToItem(scroller, cancel.width / 2, cancel.height / 2);
                    return p.y >= 0 && p.y <= scroller.height;
                });
            } finally {
                // Leases are idempotent; a failed assertion cannot poison
                // subsequent real keyboard/pointer tests in this fixture.
                scroller.releaseScrollLock(first);
                scroller.releaseScrollLock(second);
            }
            scroller.suspendFollowing();
            scroller.contentY = scroller.originY;
            controls.height += 20;
            wait(50);
            compare(scroller.contentY, scroller.originY);
            verify(cancel.activeFocus);
            compare(countdown.active, true);
        }
        function test_calendar_navigation_and_today_use_the_shared_component() {
            scene.calendarOpen = true;
            tryVerify(() => findChild(controls, "controlCalendar") !== null);
            const calendar = findChild(controls, "controlCalendar");
            compare(calendar.month, 11);
            activate("calendarNext");
            compare(calendar.month, 0);
            compare(calendar.year, 2027);
            // Browsing reveals a layout row that is polished after the key event.
            const today = findChild(calendar, "calendarToday");
            verify(today !== null);
            tryVerify(() => today.visible && today.width >= 48 && today.height >= 48);
            activate("calendarToday");
            compare(calendar.month, 11);
            compare(calendar.selectedDate.getDate(), 2);
        }
        function test_tasks_can_open_when_desktop_widgets_are_disabled() {
            config.desktopWidget = false;
            activate("openTasks");
            compare(scene.page, "tasks");
        }
        function test_standalone_media_constructs_only_when_player_is_present() {
            scene.standaloneMode = true;
            const fresh = createTemporaryObject(freshControlsFactory, root);
            verify(!!fresh, "Component exists");
            const loader = findChild(fresh, "controlMediaLoader");
            verify(!!loader, "Object exists");
            compare(loader.item, null);
            try {
                for (const playing of [false, true]) {
                    Mpris.players.values = [{dbusName: "org.mpris.MediaPlayer2.test", identity: "Test",
                        isPlaying: playing, playbackState: playing ? MprisPlaybackState.Playing : MprisPlaybackState.Paused,
                        canTogglePlaying: true, canGoNext: false, canGoPrevious: false, positionSupported: false}];
                    verify(!!loader.item && loader.visible);
                    compare(loader.item.media, sharedMedia);
                    compare(loader.item.player.dbusName, "org.mpris.MediaPlayer2.test");
                    Mpris.players.values = [];
                    compare(loader.item, null);
                }
            } finally {
                Mpris.players.values = [];
            }
            compare(loader.item, null);
            verify(!loader.visible);
        }
        function test_media_card_receives_the_screens_selected_player_state() {
            const loader = findChild(controls, "controlMediaLoader");
            tryVerify(() => loader !== null && loader.item !== null);
            compare(loader.item.media, sharedMedia);
        }
        function test_first_use_entry_opens_help_and_the_regular_entry_remains_available() {
            const welcome = findChild(controls, "beginnerWelcome");
            verify(welcome.visible);
            activate("beginnerOpenTips");
            compare(scene.page, "tips");
            config.tipsSeen = true;
            tryCompare(welcome, "visible", false);
            scene.page = "controls";
            activate("openTips");
            compare(scene.page, "tips", "help remains available after onboarding");
        }
        function test_system_settings_shortcuts_have_visible_names_and_fit_narrow_layouts() {
            scene.modules = ["kcm_kscreen", "kcm_networkmanagement", "kcm_pulseaudio", "kcm_bluetooth",
                "kcm_keys", "kcm_keyboard", "kcm_mouse", "kcm_touchpad"];
            verify(!findChild(controls, "kcm_kscreen").visible, "device settings start folded away");
            controls.infoExpanded = true;
            for (const width of [300, 240]) {
                controls.width = width;
                wait(30);
                for (const module of scene.modules) {
                    const item = button(module);
                    verify(item.visible);
                    verify(item.text.length > 0, "setting has a visible name, not only an icon");
                    verify(item.label.indexOf(item.text) >= 0, "spoken name matches the visible label");
                    const position = item.mapToItem(controls, 0, 0);
                    verify(position.x >= 0 && position.x + item.width <= controls.width + 1,
                           module + " fits the sheet");
                }
            }
            scene.modules = ["kcm_kscreen"];
            wait(20);
            verify(button("kcm_kscreen").visible);
            verify(!findChild(controls, "kcm_networkmanagement").visible,
                   "unavailable system modules are not offered");
        }
        function test_input_settings_focus_and_activation_are_separate() {
            controls.height = 260;
            scene.modules = ["kcm_keys", "kcm_keyboard", "kcm_mouse", "kcm_touchpad"];
            for (const module of scene.modules) {
                verify(controls.focusControl(module));
                const item = findChild(controls, module);
                verify(item.activeFocus);
                compare(scene.actions.length, 0);
                keyClick(Qt.Key_Return);
                compare(scene.actions.length, 1);
                compare(scene.actions[0], {action:"settings", value:module});
                scene.actions = [];
            }
            scene.modules = ["kcm_keys"];
            verify(!controls.focusControl("kcm_touchpad"));
            controls.openModule("kcm_touchpad");
            controls.openModule("arbitrary");
            compare(scene.actions.length, 0);
            scene.standaloneMode = true;
            verify(!controls.hasSystemPages);
            verify(!controls.focusControl("kcm_keys"));
        }
        function test_radio_tile_activates_once_only_for_plain_keys() {
            const sheet = controlPage(false, 390);
            const wifi = findChild(sheet, "wifiToggle");
            verify(sheet.focusControl("wifiToggle"));
            for (const mod of [Qt.ControlModifier, Qt.ShiftModifier, Qt.AltModifier, Qt.MetaModifier]) {
                keyClick(Qt.Key_Return, mod);
                keyClick(Qt.Key_Enter, mod | Qt.KeypadModifier);
                keyClick(Qt.Key_Select, mod);
            }
            compare(scene.actions.length, 0);
            verify(wifi.activeFocus && wifi.visualFocus);
            for (const key of [Qt.Key_Return, Qt.Key_Enter, Qt.Key_Select, Qt.Key_Space]) {
                keyClick(key, key === Qt.Key_Enter ? Qt.KeypadModifier : Qt.NoModifier);
                compare(scene.actions, [{action: "wifi", value: "off"}]);
                scene.actions = [];
            }
            const shortcut = createTemporaryObject(controlReturnFixture, root);
            let activations = 0;
            shortcut.activated.connect(() => activations++);
            keyClick(Qt.Key_Return, Qt.ControlModifier);
            compare(activations, 1);
            compare(scene.actions.length, 0);
            keyClick(Qt.Key_Tab);
            verify(findChild(sheet, "wifiSettings").activeFocus);
            keyClick(Qt.Key_Backtab, Qt.ShiftModifier);
            verify(wifi.activeFocus);
            mouseClick(wifi);
            compare(scene.actions, [{action: "wifi", value: "off"}]);
        }
        function test_radio_power_and_drawers_have_separate_targets() {
            scene.device = {wifi: {enabled: false, blocked: true}, bluetooth: {enabled: true}};
            scene.modules = ["kcm_networkmanagement", "kcm_bluetooth"];
            wait(20);
            const wifi = button("wifiToggle");
            const bluetooth = button("bluetoothToggle");
            const wifiSettings = button("wifiSettings");
            const bluetoothSettings = button("bluetoothSettings");
            compare(wifi.status, "비행기 모드·하드웨어 스위치로 꺼짐");
            verify(!wifi.on);
            compare(wifiSettings.label, "저장된 Wi-Fi");
            compare(bluetoothSettings.label, "페어링된 블루투스 기기");
            for (const width of [240, 300, 360, 392]) {
                controls.width = width;
                wait(20);
                for (const [power, settings] of [[wifi, wifiSettings], [bluetooth, bluetoothSettings]]) {
                    verify(settings.x >= power.x + power.width, "the actions do not overlap");
                    verify(settings.width >= 48 && settings.height >= 48);
                    verify(settings.mapToItem(controls, settings.width, 0).x <= width);
                }
            }
            mouseClick(wifi);
            compare(scene.actions[0], {action: "wifi", value: "on"});
            wifi.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Tab);
            verify(wifiSettings.activeFocus, "the drawer chevron follows the toggle in the Tab order");
            keyClick(Qt.Key_Return);
            compare(scene.actions[1], {action: "wifi-list", value: ""});
            compare(findChild(controls, "radioDrawerMessage").text, "Wi-Fi가 차단되어 있습니다");
            const settings = button("radioDrawerSettings");
            compare(settings.text, "인터넷 설정 열기");
            activate("radioDrawerSettings");
            compare(scene.actions[2], {action: "settings", value: "kcm_networkmanagement"});
            mouseClick(bluetooth);
            compare(scene.actions[3], {action: "bluetooth", value: "off"});
            mouseClick(bluetoothSettings);
            compare(scene.actions[4], {action: "bt-list", value: ""});
            compare(settings.text, "블루투스 설정 열기");
            activate("radioDrawerSettings");
            compare(scene.actions[5], {action: "settings", value: "kcm_bluetooth"});
            scene.modules = [];
            verify(wifiSettings.visible && bluetoothSettings.visible);
            verify(!settings.visible);
        }
        function controlPage(settings, width) {
            config.tipsSeen = true;
            scene.standaloneMode = true;
            scene.notify = {count: 2, temporaryQuietRemaining: 0};
            scene.device = {wifi: {enabled: true, name: "작업실"}, bluetooth: {enabled: false}, brightness: 61,
                sound: {value: 34, muted: false}, mic: {available: true, value: 47}};
            scene.sessionActions = ["lock", "suspend", "logout"];
            scene.idleInhibit = idleLease;
            scene.recordingTool = createTemporaryObject(recordingComponent, root, {nativeMode: true});
            controls.visible = false;
            const sheet = createTemporaryObject(freshControlsFactory, root, {width: width});
            verify(sheet && "compactMode" in sheet && "settingsMode" in sheet, "standalone pages support quick and detailed modes");
            sheet.compactMode = !settings;
            sheet.settingsMode = settings;
            wait(40);
            return sheet;
        }
        function test_compact_radio_state_is_local_to_the_icon() {
            const sheet = controlPage(false, 360);
            const get = name => findChild(sheet, name);
            scene.device = {wifi: {enabled: true, state: "connected", name: "작업실"}, bluetooth: {enabled: true}};
            const wifi = get("wifiToggle");
            const drawer = get("wifiSettings");
            const plate = findChild(wifi, "tileCandyPlate");
            const check = findChild(wifi, "tileCandyCheck");
            mouseMove(root, 1, 1);
            sheet.forceActiveFocus(Qt.OtherFocusReason);
            verify(waitForPolish(sheet.Window.window));
            for (const tile of [wifi, get("bluetoothToggle")]) {
                compare(tile.background.color, config.card);
                compare(findChild(tile, "tileCandyPlate").color, config.berry);
                compare(findChild(tile, "tileCandyGlyph").tone, config.paper);
                compare(findChild(tile, "tileTitle").color, config.ink);
                compare(findChild(tile, "tileStatus").color, config.secondary);
                verify(tile.Accessible.checked && findChild(tile, "tileCandyCheck").visible);
            }
            compare(wifi.Accessible.description, "연결됨 · 작업실");
            verify(drawer.plain);
            verify(sheet.focusControl("wifiToggle"));
            verify(wifi.visualFocus && check.visible);
            compare(wifi.background.border.width, 2);
            compare(plate.color, config.berry);
            keyClick(Qt.Key_Tab);
            verify(drawer.activeFocus);
            keyClick(Qt.Key_Return);
            compare(scene.actions, [{action: "wifi-list", value: ""}]);
            verify(drawer.accent);
            keyClick(Qt.Key_Return);
            sheet.forceActiveFocus(Qt.OtherFocusReason);
            config.highContrast = true;
            compare(wifi.background.color, config.berry);
            compare(wifi.background.border.width, 2);
            compare(plate.color, config.paper);
            verify(!drawer.plain && check.visible);
            config.highContrast = false;
            scene.standaloneMode = false;
            compare(wifi.background.color, config.berry, "embedded host keeps the full active face");
            verify(!drawer.plain);
        }
        function test_compact_radio_press_and_large_type_keep_independent_targets() {
            config.textScale = 1.3;
            const sheet = controlPage(false, 232);
            const get = name => findChild(sheet, name);
            const wifi = get("wifiToggle");
            const plate = findChild(wifi, "tileCandyPlate");
            const check = findChild(wifi, "tileCandyCheck");
            const drawer = get("wifiSettings");
            for (const key of ["wifi", "bluetooth"]) {
                const tile = get(key + "Toggle");
                const details = get(key + "Settings");
                verify(!findChild(tile, "tileTitle").truncated);
                verify(tile.height >= 48 && tile.width >= 48 && details.height >= 48 && details.width >= 48);
                verify(details.mapToItem(sheet, 0, 0).x >= tile.mapToItem(sheet, tile.width, 0).x);
                verify(details.mapToItem(sheet, details.width, 0).x <= sheet.width);
            }
            const size = Qt.size(wifi.width, wifi.height);
            mousePress(wifi);
            verify(wifi.visualPressed && check.visible);
            compare(wifi.background.color, config.pressed);
            mouseRelease(wifi);
            compare(scene.actions, [{action: "wifi", value: "off"}]);
            verify(check.visible && wifi.Accessible.checked, "wait for observed radio state");
            scene.device = {wifi: {enabled: false}, bluetooth: {enabled: false}};
            verify(!check.visible && !wifi.Accessible.checked);
            compare(plate.color, config.tint);
            compare(Qt.size(wifi.width, wifi.height), size);
            const tap = touchEvent(drawer);
            tap.press(0, drawer, 2, drawer.height / 2).commit();
            tap.release(0, drawer, 2, drawer.height / 2).commit();
            tryCompare(drawer, "accent", true);
            compare(scene.actions[1], {action: "wifi-list", value: ""});
            compare(scene.actions.length, 2);
        }
        function test_compact_header_action_faces() {
            config.reducedMotion = true;
            const sheet = controlPage(false, 390);
            const settings = findChild(sheet, "openSettings");
            const notifications = findChild(sheet, "notificationCenter");
            compare(notifications.note, "새 2개");
            for (const button of [settings, notifications]) {
                verify(button.width >= 48 && button.height >= 48);
                compare(button.background.baseColor.a, 0);
                verify(!button.background.quietEdge && button.background.preserveContentColor);
            }
            verify(sheet.focusControl("openSettings"));
            keyClick(Qt.Key_Tab);
            verify(notifications.visualFocus && notifications.background.keyboardFocus);
            config.highContrast = true;
            for (const button of [settings, notifications]) {
                compare(button.background.baseColor.a, 1);
                compare(button.background.border.width, 2);
            }
            config.highContrast = false;
        }
        function test_compact_header_action_keys_respect_modifiers() {
            const sheet = controlPage(false, 390);
            const settings = findChild(sheet, "openSettings");
            let requests = 0;
            sheet.settingsRequested.connect(() => requests++);
            verify(sheet.focusControl("openSettings"));
            for (const mod of [Qt.ControlModifier, Qt.ShiftModifier, Qt.AltModifier, Qt.MetaModifier]) {
                keyClick(Qt.Key_Return, mod);
                keyClick(Qt.Key_Enter, mod | Qt.KeypadModifier);
                keyClick(Qt.Key_Select, mod);
            }
            compare(requests, 0);
            verify(settings.activeFocus);
            keyClick(Qt.Key_Return);
            compare(requests, 1);
            keyClick(Qt.Key_Enter, Qt.KeypadModifier);
            compare(requests, 2);
            keyClick(Qt.Key_Select);
            compare(requests, 3);
            keyClick(Qt.Key_Space);
            compare(requests, 4);
        }
        function test_standalone_compact_daily_controls_and_navigation() {
            const sheet = controlPage(false, 360);
            const get = name => findChild(sheet, name);
            const scroll = get("controlsScroller");
            const settings = get("openSettings");
            let requests = 0;
            sheet.settingsRequested.connect(() => requests++);
            compare(settings.text, "모든 설정");
            for (const name of ["openSettings", "wifiToggle", "wifiSettings", "bluetoothToggle", "bluetoothSettings",
                     "brightnessSlider", "volumeSlider", "muteToggle", "micToggle", "dndToggle",
                     "notificationCenter", "compactShortcutsToggle", "session_lock"]) {
                const item = get(name);
                verify(item.visible && item.width >= 48 && item.height >= 48, name);
                verify(item.mapToItem(sheet, item.width, 0).x <= sheet.width + 1, name);
            }
            for (const name of ["audioDevicesToggle", "micVolumeSlider", "screenRecordingCard", "timerCard",
                     "powerAndAwake", "systemTimeToggle", "systemUpdatesToggle", "fileBackupToggle", "diskSpaceToggle",
                     "diskHealthToggle", "defaultAppsToggle",
                     "networkInfoToggle", "deviceInfoToggle", "recentFilesToggle", "quickAccessibilityToggle"]) {
                verify(!get(name).visible, name + " waits for settings or activity");
            }
            verify(get("deviceInfoSection").item === null, "no device form or probe on entry");
            verify(get("notificationCenter").mapToItem(sheet, 0, 48).y <= scroll.height, "first shortcut fits above session actions");
            verify(!get("shellPageShortcuts").visible && !get("openTips"));
            verify(sheet.focusControl("compactShortcutsToggle"));
            keyClick(Qt.Key_Return);
            tryVerify(() => get("openTips")?.visible && get("openTips").height >= 48);
            compare(visibleTiles(get("secondaryShortcuts"))[0].objectName, "openMemo");
            keyClick(Qt.Key_Return);
            verify(!sheet.moreExpanded);
            verify(sheet.focusControl("openSettings"));
            keyClick(Qt.Key_Return);
            compare(requests, 1);
            keyClick(Qt.Key_Tab);
            verify(get("notificationCenter").activeFocus);
            keyClick(Qt.Key_Tab);
            verify(get("wifiToggle").activeFocus);
            keyClick(Qt.Key_Tab);
            verify(get("wifiSettings").activeFocus);
            const tap = touchEvent(settings);
            tap.press(0, settings, 30, 25).commit();
            tap.release(0, settings, 30, 25).commit();
            tryVerify(() => requests === 2);
            compare(scene.actions, []);
            scene.standaloneMode = false;
            verify(!settings.visible && get("networkInfoToggle").visible, "embedded host retains its existing page");
        }
        function test_compact_keeps_saved_shortcuts_and_active_jobs() {
            config.controlCenterShortcuts = ["tools", "memo", "appearance", "tasks", "tips", "capture", "notifications"];
            config.controlCenterHidden = ["memo"];
            const sheet = controlPage(false, 300);
            const get = name => findChild(sheet, name);
            compare(visibleTiles(get("shellPageShortcuts")).map(tile => tile.objectName),
                ["openTools", "appearanceTab", "openTasks", "openTips", "captureScreen", "notificationCenter"]);
            verify(!get("notificationCenter").plain, "a reordered grid retains its shortcut faces");
            verify(sheet.focusControl("openWeather"));
            verify(sheet.moreExpanded && get("openWeather").activeFocus);
            verify(!get("timerCard").visible);
            countdown.start(5);
            verify(get("timerCard").visible && sheet.focusControl("timerPause"));
            countdown.cancel();
            verify(!get("timerCard").visible);
            verify(!get("screenRecordingCard").visible);
            verify(scene.recordingTool.start());
            tryVerify(() => get("screenRecordingCard").visible && get("screenRecordingToggle").enabled);
            verify(sheet.focusControl("screenRecordingToggle"));
            keyClick(Qt.Key_Return);
            tryCompare(scene.recordingTool, "phase", "stopping");
            closeRecording(scene.recordingTool);
        }
        function test_layout_edit_reserves_the_viewport_for_blocks_not_power_actions() {
            scene.sessionActions = ["lock", "logout", "reboot", "shutdown"];
            controls.width = 320;
            const footer = findChild(controls, "sessionFooter");
            const scroller = findChild(controls, "controlsScroller");
            tryVerify(() => footer.visible && footer.height > 0 && scroller.y + scroller.height <= footer.y);
            const height = scroller.height;
            activate("editShortcuts");
            verify(controls.editingShortcuts);
            tryVerify(() => !footer.visible && footer.height === 0);
            tryVerify(() => scroller.height > height);
            verify(!findChild(controls, "session_reboot").visible);
            compare(scene.actions, []);
            activate("editShortcuts");
            verify(!controls.editingShortcuts);
            tryVerify(() => footer.visible && findChild(controls, "session_reboot").visible);
            tryVerify(() => scroller.y + scroller.height <= footer.y);
            compare(scene.actions, []);
        }
        function test_settings_categories_and_focused_navigation() {
            const sheet = controlPage(true, 240);
            sheet.pointerBackend = "marshmallow";
            sheet.height = 380;
            config.textScale = 1.3;
            scene.batteryState = {reading:{present:true, plugged:false, percent:75, state:"discharging"}};
            const get = name => findChild(sheet, name);
            const tabs = get("settingsCategories");
            const scroll = get("controlsScroller");
            tryVerify(() => tabs.visible && tabs.height >= 48 && tabs.width <= sheet.width);
            verify(get("settingsAppearance").visible && get("systemUpdatesToggle").visible);
            verify(!get("openSettings").visible && !get("sessionFooter").visible);
            verify(get("deviceInfoSection").item === null && !get("displayPreview").running);
            const first = findChild(tabs, "segmentOption_0");
            verify(first.width >= 48 && first.height >= 48);
            first.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Right);
            tryCompare(tabs, "current", "network");
            keyClick(Qt.Key_Tab);
            verify(get("wifiToggle").activeFocus);
            verify(!get("systemTimeToggle").visible && get("networkInfoToggle").visible);
            for (const [target, category] of [["batteryInfoStatus", "device"], ["volumeSlider", "device"],
                    ["timerCurrent", "tools"], ["favoriteFoldersToggle", "tools"], ["dndToggle", "general"],
                    ["networkInfoToggle", "network"], ["pointerSettingsToggle", "device"], ["displaySettingsHeading", "device"]]) {
                verify(sheet.focusControl(target), target);
                compare(tabs.current, category);
                const item = get(target === "timerCurrent" ? "timerStartToggle" : target);
                tryVerify(() => {
                    const y = item.mapToItem(scroll, 0, 0).y;
                    return item.activeFocus && y >= -1 && y + item.height <= scroll.height + 1;
                }, 1000, target + " receives focus below the category row");
            }
            verify(sheet.infoExpanded);
            verify(!sheet.pointerSettingsExpanded && !sheet.networkInfoExpanded && !sheet.diagnosticsExpanded);
            verify(!countdown.running && !scene.recordingTool.busy);
            compare(scene.actions, []);
            mouseClick(findChild(tabs, "segmentOption_0"));
            tryCompare(tabs, "current", "general");
            verify(!sheet.infoExpanded && !sheet.displayOpen && !get("displaySettingsHeading").visible);
            compare(scroll.contentY, 0);
            verify(sheet.focusControl("settingsAppearance"));
            keyClick(Qt.Key_Return);
            compare(scene.page, "appearance");
        }
        function test_daily_actions_precede_network_details() {
            config.tipsSeen = true;
            scene.standaloneMode = true;
            scene.notify = {count: 2, temporaryQuietRemaining: 0};
            scene.nightLight = nightLight([false, false, true, false]);
            scene.device = {wifi: {enabled: true, name: "작업실"}, bluetooth: {enabled: false},
                brightness: 61, sound: {value: 34, muted: false}, mic: {available: true, value: 47}};
            controls.width = 360;
            verify(waitForPolish(controls.Window.window));
            const top = item => item.mapToItem(controls, 0, 0).y;
            const now = findChild(controls, "nowHeader");
            verify(!!now, "Object exists");
            const dnd = button("dndToggle");
            const night = button("nightLightToggle");
            const volume = button("volumeSlider");
            const mute = button("muteToggle");
            verify(top(button("wifiToggle")) < top(volume));
            verify(top(volume) < top(mute) && top(mute) < top(now));
            verify(top(now) < top(dnd));
            compare(top(dnd), top(night));
            verify(top(button("networkInfoToggle")) > top(button("moreShortcutsToggle")));
            compare(controls.networkInfoExpanded, false);
            verify(controls.focusControl("networkInfoToggle"));
            tryCompare(button("networkInfoToggle"), "activeFocus", true);
            compare(controls.networkInfoExpanded, false);
        }
        function test_daily_tiles_reflow_without_losing_korean_titles() {
            scene.standaloneMode = true;
            scene.nightLight = nightLight([false, false, true, false]);
            scene.device = {wifi: {enabled: true, name: "우리 집 거실 무선 네트워크 5GHz"},
                bluetooth: {enabled: true}, dnd: {}, sound: {value: 42, muted: false}};
            for (const [width, scale] of [[360, 1.3], [240, 1.3], [360, 1], [420, 1]]) {
                config.textScale = scale;
                controls.width = width;
                const wifi = button("wifiToggle");
                const bluetooth = button("bluetoothToggle");
                tryVerify(() => controls.width === button("bluetoothSettings").mapToItem(controls, 48, 0).x
                    && (scale === 1 || bluetooth.mapToItem(controls, 0, 0).y >= wifi.mapToItem(controls, 0, wifi.height).y));
                for (const name of ["wifiToggle", "bluetoothToggle", "nightLightToggle", "dndToggle", "muteToggle"]) {
                    const tile = button(name);
                    const title = findChild(tile, "tileTitle");
                    const status = findChild(tile, "tileStatus");
                    verify(!!title && !!status, "Object exists");
                    tryCompare(title, "truncated", false);
                    verify(status.mapToItem(tile, 0, status.height).y <= tile.height);
                    verify(status.mapToItem(tile, 0, 0).y >= title.mapToItem(tile, 0, title.height).y);
                }
                compare(wifi.Accessible.description, qsTr("연결됨 · 우리 집 거실 무선 네트워크 5GHz"));
            }
        }
        function test_mute_reports_observed_sound_and_keeps_its_target() {
            scene.standaloneMode = true;
            scene.liveVolume = pipewire;
            const mute = button("muteToggle");
            tryCompare(mute, "status", qsTr("소리 켜짐"));
            mute.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(scene.actions, [{action: "sound", value: "mute"}]);
            compare(mute.Accessible.checked, false);
            const before = mute.mapToItem(controls, 0, 0, mute.width, mute.height);
            pipewire.muted = true;
            tryCompare(mute, "symbol", "audio-volume-muted");
            compare(mute.status, qsTr("소리 꺼짐"));
            compare(mute.Accessible.checked, true);
            compare(mute.mapToItem(controls, 0, 0, mute.width, mute.height), before);
            mouseClick(mute);
            tryCompare(scene, "actions", [{action: "sound", value: "mute"}, {action: "sound", value: "mute"}]);
        }
        function test_tile_glyph_is_centered_and_hidden_tiles_skip_finish() {
            config.applyOptions(config.normalized({animationsEnabled: false, graphicsQuality: "balanced",
                graphicsOnBattery: false, glossStrength: 60, textureStrength: 45}));
            scene.device = {wifi: {enabled: false}};
            controls.forceActiveFocus(Qt.OtherFocusReason);
            const tile = button("wifiToggle");
            const plate = findChild(tile, "tileCandyPlate");
            const glyph = findChild(tile, "tileCandyGlyph");
            verify(!!plate && !!glyph, "Object exists");
            tryCompare(tile.background, "finishEnabled", true);
            verify(plate.color.a > 0);
            compare(glyph.x * 2 + glyph.width, plate.width);
            compare(glyph.y * 2 + glyph.height, plate.height);
            controls.visible = false;
            tryCompare(tile.background, "finishEnabled", false);
            controls.visible = true;
            tryCompare(tile.background, "finishEnabled", true);
        }
        function test_footer_preserves_five_separate_targets_with_large_type() {
            scene.standaloneMode = true;
            scene.sessionActions = ["lock", "suspend", "logout", "reboot", "poweroff"];
            config.textScale = 1.3;
            controls.width = 240;
            const footer = findChild(controls, "sessionFooter");
            verify(!!footer, "Object exists");
            const targets = scene.sessionActions.map(action => button("session_" + action));
            tryVerify(() => targets.every(item => item.mapToItem(footer, 0, 0).x >= 0
                && item.mapToItem(footer, item.width, 0).x <= footer.width));
            const rects = targets.map(item => item.mapToItem(footer, 0, 0, item.width, item.height));
            for (let i = 1; i < rects.length; ++i)
                verify(rects[i].left >= rects[i - 1].right || rects[i].top >= rects[i - 1].bottom);
            verify(new Set(rects.map(r => r.y)).size <= 2);
            activate("session_poweroff");
            tryCompare(button("cancelStandalonePoweroff"), "activeFocus", true);
        }
        function test_connected_radios_share_the_row_evenly() {
            // A long network name must not push Bluetooth past the panel edge.
            scene.device = {wifi: {enabled: true, name: "U+Net4830", state: "connected"}, dnd: {enabled: false},
                            bluetooth: {enabled: true}};
            scene.modules = ["kcm_networkmanagement", "kcm_bluetooth"];
            for (const width of [360, 392, 400, 404, 410, 420, 440, 480]) {
                controls.width = width;
                wait(20);
                const wifi = button("wifiToggle");
                const bluetooth = button("bluetoothToggle");
                const bluetoothSettings = button("bluetoothSettings");
                verify(bluetooth.mapToItem(controls, 0, 0).x >= wifi.mapToItem(controls, wifi.width, 0).x,
                       "Bluetooth stays beside Wi-Fi at " + width);
                verify(bluetoothSettings.mapToItem(controls, bluetoothSettings.width, 0).x <= width + 1,
                       "Bluetooth stays inside the panel at " + width);
                verify(Math.abs(wifi.width - bluetooth.width) <= 2,
                       "both radios get the same width at " + width + ": " + wifi.width + " vs " + bluetooth.width);
            }
        }
        function test_candy_tile_follows_observed_state_without_changing_layout() {
            config.applyOptions(config.normalized({animationsEnabled: false, glossStrength: 60,
                textureStrength: 45, graphicsQuality: "balanced", graphicsOnBattery: false}));
            scene.device = {wifi: {enabled: false}, bluetooth: {enabled: false}};
            // Before the first layout both hit targets can still be at (0, 0).
            // Measure and tap the first frame that actually shows the radios.
            verify(waitForPolish(controls.Window.window));
            const tile = button("wifiToggle");
            const plate = findChild(tile, "tileCandyPlate");
            const glyph = findChild(tile, "tileCandyGlyph");
            const check = findChild(tile, "tileCandyCheck");
            verify(plate !== null && glyph !== null && check !== null);
            const size = Qt.size(tile.width, tile.height);
            verify(size.width >= 48 && size.height >= 48);
            compare(check.visible, false);
            compare(plate.radius, 15);
            mouseClick(tile);
            compare(scene.actions[0], {action: "wifi", value: "on"});
            compare(check.visible, false, "a request is not an observed state");
            scene.device = {wifi: {enabled: true, name: "우리 집", state: "connected"},
                bluetooth: {enabled: false}};
            tryCompare(check, "visible", true);
            compare(plate.radius, 10);
            compare(tile.Accessible.checked, true);
            verify(glyph.x + glyph.width <= check.x && glyph.y + glyph.height <= check.y);
            const status = findChild(tile, "tileStatus");
            verify(!!status, "Object exists");
            verify(status.mapToItem(tile, 0, 0).x >= check.mapToItem(tile, check.width, 0).x + 4);
            compare(tile.width, size.width);
            compare(tile.height, size.height);
            keyClick(Qt.Key_Tab);
            tryCompare(button("wifiSettings"), "activeFocus", true);
            keyClick(Qt.Key_Tab, Qt.ShiftModifier);
            tryCompare(tile, "visualFocus", true);
            verify(check.visible);
            compare(tile.background.finishEnabled, false);
            compare(tile.background.border.width, 2);
            keyClick(Qt.Key_Space);
            compare(scene.actions[1], {action: "wifi", value: "off"});
            verify(check.visible, "keep confirmed state while the device responds");
            scene.device = {wifi: {enabled: false}, bluetooth: {enabled: false}};
            tryCompare(check, "visible", false);
        }
        function test_candy_finish_respects_graphics_and_contrast_settings() {
            config.applyOptions(config.normalized({animationsEnabled: false, glossStrength: 60,
                textureStrength: 45, graphicsQuality: "balanced", graphicsOnBattery: false}));
            scene.device = {wifi: {enabled: true, name: "우리 집", state: "connected"}};
            controls.forceActiveFocus(Qt.OtherFocusReason);
            const tile = button("wifiToggle");
            const face = tile.background;
            tryVerify(() => !tile.visualFocus && face.finishEnabled);
            compare(face.color, config.berry);
            verify(face.edgeFraction * face.height <= 5);
            config.glossStrength = 0;
            config.textureStrength = 0;
            tryCompare(face, "finishEnabled", false);
            config.glossStrength = 60;
            tryCompare(face, "finishEnabled", true);
            config.graphicsQuality = "simple";
            tryCompare(face, "finishEnabled", false);
            config.graphicsQuality = "balanced";
            tryCompare(face, "finishEnabled", true);
            config.highContrast = true;
            tryCompare(face, "finishEnabled", false);
            verify(findChild(tile, "tileCandyCheck").visible);
            config.highContrast = false;
            config.reducedMotion = true;
            tryCompare(face, "finishEnabled", true, 1000);
            // Reduced motion keeps static decoration but no extra animation.
            compare(face.scale, 1);
        }
        function test_candy_finish_follows_only_control_optics() {
            config.applyOptions(config.normalized({animationsEnabled: false, glossStrength: 60,
                textureStrength: 45, graphicsQuality: "balanced", graphicsOnBattery: false}));
            scene.device = {wifi: {enabled: true, name: "우리 집", state: "connected"}};
            controls.forceActiveFocus(Qt.OtherFocusReason);
            const tile = button("wifiToggle"), face = tile.background;
            tryVerify(() => !tile.visualFocus && face.finishEnabled);
            const before = Qt.size(tile.width, tile.height);
            const inherited = JSON.stringify(face.finishProfile);
            const optics = config.currentOptions().surfaceOptics;
            optics.panel.glossStrength = 0;
            optics.panel.textureStrength = 0;
            config.surfaceOptics = optics;
            compare(JSON.stringify(face.finishProfile), inherited);
            config.surfaceOptics = Object.assign({}, optics, {control:{glossStrength:0, textureStrength:100}});
            tryCompare(face, "finishEnabled", true);
            compare(face.finishProfile.light, 0);
            verify(face.finishProfile.shade > 0);
            config.surfaceOptics = Object.assign({}, optics, {control:{glossStrength:100, textureStrength:0}});
            verify(face.finishProfile.light > 0);
            compare(face.finishProfile.shade, 0);
            config.surfaceOptics = Object.assign({}, optics, {control:{glossStrength:0, textureStrength:0}});
            tryCompare(face, "finishEnabled", false);
            compare(face.color, config.berry);
            config.surfaceOptics = Object.assign({}, optics, {control:{glossStrength:-1, textureStrength:-1}});
            tryCompare(face, "finishEnabled", true);
            compare(JSON.stringify(face.finishProfile), inherited);
            compare(Qt.size(tile.width, tile.height), before);
            verify(findChild(tile, "tileCandyCheck").visible);
        }
        function test_wifi_status_names_each_state() {
            const cases = [
                [{enabled: true, name: "", state: "connecting"}, "연결 중…", true],
                [{enabled: true, name: "우리 집", state: "connected", connectivity: "full"}, "연결됨 · 우리 집", true],
                [{enabled: true, name: "우리 집", state: "connected"}, "연결됨 · 우리 집", true],
                [{enabled: true, name: "카페", state: "connected", connectivity: "portal"}, "로그인 필요", true],
                [{enabled: true, name: "카페", state: "connected", connectivity: "limited"}, "인터넷 연결 제한", true],
                [{enabled: true, name: "카페", state: "connected", connectivity: "none"}, "인터넷 없음", true],
                [{enabled: true, name: "", state: "disconnected"}, "켜짐 · 연결 안 됨", true],
                [{enabled: false, name: "", state: "blocked"}, "비행기 모드·하드웨어 스위치로 꺼짐", false],
                [{enabled: false, name: "", state: "disconnected"}, "꺼짐", false],
                // Native radio events and older helpers report only enabled/name.
                [{enabled: true, name: "작업실"}, "연결됨 · 작업실", true],
                [{enabled: true, name: ""}, "켜짐 · 연결 안 됨", true]
            ];
            for (const [wifi, status, on] of cases) {
                scene.device = {wifi: wifi};
                const tile = button("wifiToggle");
                compare(tile.status, status, JSON.stringify(wifi));
                compare(tile.on, on, JSON.stringify(wifi));
                compare(tile.Accessible.checked, on);
            }
        }
        function test_wifi_connectivity_help_keeps_radio_on_and_clears_after_recovery() {
            for (const connectivity of ["portal", "limited", "none"]) {
                scene.device = {wifi: {enabled:true, name:"Cafe", state:"connected", connectivity:connectivity},
                    wifiList:[{name:"Cafe",active:true}]};
                const tile = button("wifiToggle");
                const drawer = findChild(controls,"radioDrawer");
                tile.forceActiveFocus(Qt.TabFocusReason);
                keyClick(Qt.Key_Return);
                tryVerify(() => drawer.expanded);
                compare(scene.actions[scene.actions.length-1],{action:"wifi-list",value:""});
                const guidance = findChild(controls,"wifiConnectivityGuidance");
                verify(guidance.visible && guidance.text !== "");
                verify(findChild(controls,"wifiDrawerTurnOff").visible);
                scene.device = {wifi:{enabled:true,name:"Cafe",state:"connected",connectivity:"full"},
                    wifiList:[{name:"Cafe",active:true}]};
                tryVerify(() => !guidance.visible);
                verify(!findChild(controls,"wifiDrawerTurnOff").visible);
            }
            verify(scene.actions.every(action => action.action === "wifi-list"));
        }
        function test_disconnected_wifi_tile_opens_the_network_list() {
            scene.device = {wifi: {enabled: true, name: "", state: "disconnected"},
                            wifiList: [{name: "작업실", active: false}]};
            wait(20); // the tier heading appears with the first radio
            const tile = button("wifiToggle");
            const drawer = findChild(controls, "radioDrawer");
            mouseClick(tile);
            compare(scene.actions, [{action: "wifi-list", value: ""}], "the radio stays on");
            verify(drawer.expanded);
            verify(tile.Accessible.description.indexOf("목록") >= 0);
            mouseClick(tile);
            verify(drawer.expanded, "a second tap refreshes the open list");
            compare(scene.actions[1], {action: "wifi-list", value: ""});
            activate("wifiDrawerTurnOff");
            compare(scene.actions[2], {action: "wifi", value: "off"});
            scene.device = {wifi: {enabled: true, name: "작업실", state: "connected"}};
            verify(!findChild(controls, "wifiDrawerTurnOff").visible);
            mouseClick(tile);
            compare(scene.actions[3], {action: "wifi", value: "off"}, "a connected tile still switches");
        }
        function test_standalone_wifi_can_disconnect_without_switching_the_radio_off() {
            const id = "11111111-1111-1111-1111-111111111111@7";
            scene.standaloneMode = true;
            scene.device = {wifi: {enabled: true, name: "우리 집", state: "connected"},
                            wifiList: [{name: "우리 집", active: true, disconnectId: id},
                                       {name: "작업실", active: false}]};
            activate("wifiSettings");
            const disconnect = button("wifiDisconnect_" + id);
            verify(disconnect.visible);
            scene.deviceState.mutationBusy = true;
            verify(!disconnect.enabled);
            scene.deviceState.mutationBusy = false;
            verify(disconnect.enabled);
            scene.deviceState.mutationBusy = false;
            scene.deviceState.stale = true;
            verify(!disconnect.enabled);
            scene.deviceState.mutationBusy = false;
            scene.deviceState.stale = false;
            disconnect.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Space);
            compare(scene.actions[1], {action: "wifi-disconnect", value: id});
            compare(scene.actions.length, 2);
            scene.wifiDisconnecting = id;
            scene.deviceState.mutationBusy = true;
            compare(disconnect.text, "해제 중…");
            verify(!disconnect.enabled);
            scene.wifiDisconnecting = "";
            scene.deviceState.mutationBusy = false;
            scene.device = {wifi: {enabled: true, name: "", state: "disconnected"},
                            wifiList: [{name: "우리 집", active: false}, {name: "작업실", active: false}]};
            verify(!findChild(controls, "wifiDisconnect_" + id));
            activate("wifiProfile_우리 집");
            compare(scene.actions[2], {action: "wifi-connect", value: "우리 집"});
        }
        function test_saved_wifi_name_filter_is_independent_and_guards_targets() {
            controls.width = 260;
            const home = {name:"Home",active:true};
            const cafe = {name:"Cafe 5G",active:false};
            const work = {name:"한글 작업실",active:false};
            scene.device = {wifi:{enabled:true,name:"Home",state:"connected"},wifiList:[home,cafe,work]};
            activate("wifiSettings");
            const field = findChild(controls,"wifiSavedNameFilter");
            tryVerify(()=>field.visible && field.height>=48);
            field.text = "ＣＡＦＥ";
            tryVerify(()=>findChild(controls,"wifiProfile_Home")===null && findChild(controls,"wifiProfile_한글 작업실")===null);
            compare(findChild(controls,"wifiSavedFilterCount").text,"저장된 Wi-Fi 1개 / 3개");
            const count = scene.actions.length;
            verify(!controls.connectSavedWifi(work));
            compare(scene.actions.length,count);
            activate("wifiProfile_Cafe 5G");
            compare(scene.actions[count],{action:"wifi-connect",value:"Cafe 5G"});
            scene.actionMessage = "연결하지 못했습니다.";
            field.text = "없음";
            verify(findChild(controls,"wifiSavedFilterCount").text.includes("없습니다"));
            field.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Escape);
            compare(field.text,"");
            verify(findChild(controls,"radioDrawer").expanded);
            field.text = "작업실";
            activate("wifiSavedFilterReset");
            compare(field.text,"");
            field.text = "Cafe";
            activate("wifiSettings");
            activate("wifiSettings");
            compare(field.text,"");
            tryVerify(()=>findChild(controls,"wifiProfile_한글 작업실")!==null);
        }
        function test_wifi_rows_show_connecting_until_the_result() {
            scene.device = {wifi: {enabled: true, name: "우리 집", state: "connected"},
                            wifiList: [{name: "우리 집", active: true}, {name: "작업실", active: false},
                                       {name: "카페", active: false}]};
            activate("wifiSettings");
            const work = activate("wifiProfile_작업실");
            compare(scene.actions[1], {action: "wifi-connect", value: "작업실"});
            compare(work.status, "연결 중…");
            compare(button("wifiProfile_카페").status, "");
            activate("wifiProfile_카페");
            compare(scene.actions.length, 2, "one connection at a time");
            scene.device = Object.assign({}, scene.device, {
                wifi: {enabled: true, name: "작업실", state: "connected"},
                wifiList: [{name: "작업실", active: true}, {name: "우리 집", active: false}, {name: "카페", active: false}]
            });
            compare(button("wifiProfile_작업실").status, "연결됨");
            compare(controls.wifiConnecting, "");
            const cafe = activate("wifiProfile_카페");
            compare(cafe.status, "연결 중…");
            scene.actionMessage = "Wi-Fi에 연결하지 못했습니다.";
            compare(cafe.status, "", "a failure ends the indicator");
        }
        function test_wifi_list_failure_offers_retry_and_settings_fallback() {
            scene.device = {wifi: {enabled: true, name: "우리 집", state: "connected"}};
            activate("wifiSettings");
            const message = findChild(controls, "radioDrawerMessage");
            const retry = findChild(controls, "radioDrawerRetry");
            const hint = findChild(controls, "radioDrawerSettingsHint");
            compare(message.text, "목록을 불러오는 중");
            verify(!retry.visible);
            verify(hint.visible, "without the network module the drawer says where to go");
            compare(hint.text, "이 기기에서는 인터넷 설정 화면을 열 수 없습니다. 새 Wi-Fi는 기기 설정에서 추가하세요.");
            for (const jargon of ["nmtui", "KDE", "모듈"]) verify(hint.text.indexOf(jargon) < 0, jargon);
            verify(!findChild(controls, "radioDrawerSettings").visible);
            scene.actionMessage = "기기 상태를 읽지 못했습니다.";
            compare(message.text, "목록을 불러오지 못했습니다");
            activate("radioDrawerRetry");
            compare(scene.actions[1], {action: "wifi-list", value: ""});
            scene.actionMessage = "";
            verify(!retry.visible);
            scene.modules = ["kcm_networkmanagement"];
            verify(!hint.visible);
            verify(button("radioDrawerSettings").visible);
        }
        function test_nearby_wifi_scan_explicit_and_open_join() {
            const open = {name: "Cafe", bssid: "00:11:22:33:44:55", signal: 78, open: true, active: false};
            const secure = {name: "Home", bssid: "00:11:22:33:44:66", signal: 81, open: false, active: false};
            scene.device = {wifi: {enabled: true, name: "", state: "disconnected"}, wifiList: []};
            const request = findChild(controls, "nearbyWifiRequest");
            const worker = findChild(request, "bridgeWorker");
            activate("wifiSettings");
            verify(!request.running, "opening saved networks must not scan");
            activate("wifiNearbyScan");
            verify(request.running);
            compare(worker.command[worker.command.length - 1], "wifi-nearby");
            worker.stdout.text = JSON.stringify({ok: true, value: {wifiNearby: [open, secure]}});
            worker.stdout.streamFinished();
            worker.running = false;
            worker.exited(0, 0);
            tryVerify(() => !request.running);
            verify(!button("wifiNearby_" + secure.bssid).enabled, "no credential UI means no insecure fallback");
            const item = activate("wifiNearby_" + open.bssid);
            compare(scene.actions[1].action, "wifi-join-open");
            compare(JSON.parse(scene.actions[1].value), {bssid: open.bssid, name: open.name});
            compare(item.status, "연결 중…");
            verify(!item.enabled);
            scene.wifiOpenJoinFinished(true, "");
            verify(controls.nearbyJoining === "");
            compare(findChild(controls, "wifiNearbyMessage").text, "연결했습니다. 다시 검색하세요.");
            // A join whose new profile still autoconnects is not reported as success.
            activate("wifiNearbyScan");
            worker.stdout.text = JSON.stringify({ok: true, value: {wifiNearby: [open, secure]}});
            worker.stdout.streamFinished();
            worker.running = false;
            worker.exited(0, 0);
            tryVerify(() => !request.running);
            activate("wifiNearby_" + open.bssid);
            compare(scene.actions[2].action, "wifi-join-open");
            const warning = "연결했지만 자동 연결을 끄지 못했습니다. 인터넷 설정에서 이 네트워크의 자동 연결을 꺼 주세요.";
            scene.wifiOpenJoinFinished(false, warning);
            verify(controls.nearbyJoining === "");
            compare(findChild(controls, "wifiNearbyMessage").text, warning);
            activate("wifiNearbyScan");
            worker.stdout.text = JSON.stringify({ok: true, value: {wifiNearby: [open]}});
            worker.stdout.streamFinished();
            worker.running = false;
            worker.exited(0, 0);
            tryVerify(() => !request.running);
            activate("wifiNearby_" + open.bssid);
            scene.wifiOpenJoinFinished(false, "");
            compare(findChild(controls, "wifiNearbyMessage").text, "연결하지 못했습니다. 다시 검색하세요.");
        }
        function scanNearby(rows) {
            const request = findChild(controls, "nearbyWifiRequest");
            const worker = findChild(request, "bridgeWorker");
            activate("wifiNearbyScan");
            worker.stdout.text = JSON.stringify({ok: true, value: {wifiNearby: rows}});
            worker.stdout.streamFinished();
            worker.running = false;
            worker.exited(0, 0);
            tryVerify(() => !request.running);
        }
        function test_saved_and_nearby_wifi_filters_do_not_hide_each_others_rows() {
            scene.device={wifi:{enabled:true,name:"",state:"disconnected"},
                wifiList:[{name:"Home",active:false},{name:"Office",active:false}]};
            const cafe={name:"Cafe",bssid:"00:11:22:33:44:55",signal:60,open:true,active:false,band:"2.4"};
            activate("wifiSettings");
            scanNearby([cafe]);
            const saved=findChild(controls,"wifiSavedNameFilter");
            const nearby=findChild(controls,"wifiNearbyNameFilter");
            saved.text="office";
            tryVerify(()=>findChild(controls,"wifiProfile_Home")===null);
            verify(button("wifiNearby_"+cafe.bssid).visible);
            nearby.text="no match";
            tryVerify(()=>findChild(controls,"wifiNearby_"+cafe.bssid)===null);
            verify(button("wifiProfile_Office").visible);
            activate("wifiSavedFilterReset");
            compare(nearby.text,"no match");
            verify(button("wifiProfile_Home").visible);
        }
        function test_nearby_wifi_filters_only_the_visible_scan_and_reset_on_close() {
            controls.width=260;
            scene.device={wifi:{enabled:true,name:"",state:"disconnected"},wifiList:[]};
            const a={name:"Cafe",bssid:"00:11:22:33:44:55",signal:60,open:true,active:false,band:"2.4"};
            const b={name:"Cafe",bssid:"00:11:22:33:44:66",signal:80,open:false,active:false,band:"5"};
            const c={name:"Home",bssid:"00:11:22:33:44:77",signal:90,open:true,active:false};
            activate("wifiSettings");
            scanNearby([a,b,c]);
            const name=findChild(controls,"wifiNearbyNameFilter");
            const band=findChild(controls,"wifiNearbyBandFilter");
            tryVerify(()=>name.visible && band.visible && name.height>=48 && band.height>=48);
            compare(button("wifiNearby_"+a.bssid).detail,"2.4 GHz");
            name.text="ＣＡＦＥ";
            tryVerify(()=>findChild(controls,"wifiNearby_"+c.bssid)===null);
            band.activated(2);
            tryVerify(()=>findChild(controls,"wifiNearby_"+a.bssid)===null);
            verify(button("wifiNearby_"+b.bssid).visible);
            const count=scene.actions.length;
            controls.joinNearbyWifi(a,null);
            compare(scene.actions.length,count,"filtered-out access point cannot dispatch");
            compare(findChild(controls,"wifiNearbyFilterCount").text,"검색 결과 1개 / 3개");
            activate("wifiNearbyFilterReset");
            tryCompare(name,"text","");
            tryVerify(()=>findChild(controls,"wifiNearby_"+a.bssid)!==null);
            name.text="no match";
            verify(findChild(controls,"wifiNearbyFilterCount").text.includes("없습니다"));
            activate("wifiSettings");
            activate("wifiSettings");
            scanNearby([a,b,c]);
            compare(name.text,"");
            compare(band.currentValue,"");
            verify(button("wifiNearby_"+a.bssid).visible);
        }
        function test_standalone_secured_wifi_asks_for_a_password_inline() {
            const home = {name: "Home", bssid: "00:11:22:33:44:66", signal: 81, open: false, security: "personal", active: false};
            const corp = {name: "Corp", bssid: "00:11:22:33:44:77", signal: 60, open: false, security: "enterprise", active: false};
            const saved = {name: "Saved", bssid: "00:11:22:33:44:88", signal: 50, open: false, security: "personal", active: false};
            scene.standaloneMode = true;
            scene.device = {wifi: {enabled: true, name: "", state: "disconnected"}, wifiList: [{name: "Saved", active: false}]};
            activate("wifiSettings");
            scanNearby([home, corp, saved]);
            verify(!button("wifiNearby_" + home.bssid).enabled, "without daemon support there is no password form");
            scene.wifiSecureJoinReady = true;
            const row = button("wifiNearby_" + home.bssid);
            verify(row.enabled);
            compare(row.status, "암호 필요 · 81%");
            verify(!row.navigation, "no hand-off to a settings module");
            compare(button("wifiNearby_" + corp.bssid).status, "지원하지 않는 보안 · 60%");

            const form = findChild(controls, "wifiSecureJoinForm");
            const field = findChild(controls, "wifiSecurePassword");
            verify(!form.visible);
            activate("wifiNearby_" + home.bssid);
            tryVerify(() => form.visible && field.activeFocus, 1000, "the form opens with the field focused");
            compare(field.echoMode, TextInput.Password);
            verify(field.height >= 48);
            for (const name of ["wifiSecurePasswordToggle", "wifiSecureJoinCancel", "wifiSecureJoinSubmit"]) button(name);
            verify(!button("wifiSecureJoinSubmit").enabled, "nothing to submit yet");
            mouseClick(button("wifiSecurePasswordToggle"));
            compare(field.echoMode, TextInput.Normal);
            mouseClick(button("wifiSecurePasswordToggle"));
            compare(field.echoMode, TextInput.Password);

            // Too short: Enter explains instead of sending.
            field.forceActiveFocus();
            field.text = "1234567";
            keyClick(Qt.Key_Return);
            compare(scene.secureJoins.length, 0);
            compare(findChild(controls, "wifiSecureJoinError").text, "암호는 8자 이상이어야 합니다.");
            verify(field.activeFocus);
            keyClick(Qt.Key_8);
            compare(findChild(controls, "wifiSecureJoinError").text, "", "typing clears the complaint");

            keyClick(Qt.Key_Return);
            compare(scene.secureJoins.length, 1);
            compare(scene.secureJoins[0].password, "12345678");
            compare(JSON.parse(JSON.stringify(scene.secureJoins[0].network)), {name: "Home", bssid: home.bssid});
            compare(row.status, "연결 중…");
            verify(!field.enabled && !button("wifiSecureJoinSubmit").enabled && !button("wifiSecureJoinCancel").enabled);
            verify(!JSON.stringify(scene.actions).includes("12345678"), "a password never enters the action queue");
            keyClick(Qt.Key_Escape);
            verify(form.visible, "a running join is not hidden");

            // Wrong password: the form stays for another try by hand.
            scene.wifiSecureJoinFinished(false, "wrong-password", "암호가 맞지 않습니다. 확인하고 다시 입력하세요.");
            compare(controls.nearbyJoining, "");
            verify(form.visible);
            compare(findChild(controls, "wifiSecureJoinError").text, "암호가 맞지 않습니다. 확인하고 다시 입력하세요.");
            tryVerify(() => field.activeFocus && field.selectedText === "12345678");
            compare(scene.secureJoins.length, 1, "no automatic retry");

            // Escape cancels and returns focus to the network row.
            keyClick(Qt.Key_Escape);
            verify(!form.visible);
            compare(field.text, "", "the password does not outlive the form");
            verify(row.activeFocus);

            activate("wifiNearby_" + home.bssid);
            tryVerify(() => field.activeFocus);
            compare(field.text, "");
            field.text = "correct horse";
            // The form has just reopened and may still be settling under load, so
            // a pointer position can be stale: submit from the keyboard instead.
            tryVerify(() => button("wifiSecureJoinSubmit").enabled);
            activate("wifiSecureJoinSubmit");
            compare(scene.secureJoins.length, 2);
            scene.wifiSecureJoinFinished(true, "", "");
            verify(!form.visible);
            compare(field.text, "");
            compare(findChild(controls, "wifiNearbyMessage").text, "연결했습니다. 다시 검색하세요.");

            // Other outcomes close the form and say why.
            scanNearby([home, corp, saved]);
            activate("wifiNearby_" + home.bssid);
            tryVerify(() => field.activeFocus);
            field.text = "correct horse";
            keyClick(Qt.Key_Enter);
            scene.wifiSecureJoinFinished(false, "cleanup-failed", "연결하지 못했고 새로 만든 Wi-Fi 설정을 지우지 못했습니다. 저장된 네트워크 목록을 확인하세요.");
            verify(!form.visible);
            verify(findChild(controls, "wifiNearbyMessage").text.includes("지우지 못했습니다"));

            // A refused start keeps the form and says so.
            scanNearby([home, corp, saved]);
            scene.secureJoinAccepts = false;
            activate("wifiNearby_" + home.bssid);
            tryVerify(() => field.activeFocus);
            field.text = "correct horse";
            keyClick(Qt.Key_Return);
            compare(controls.nearbyJoining, "");
            verify(findChild(controls, "wifiSecureJoinError").text.includes("시작할 수 없습니다"));
            scene.secureJoinAccepts = true;

            // Enterprise is named honestly; a saved network joins by name.
            const joins = scene.secureJoins.length;
            activate("wifiNearby_" + corp.bssid);
            verify(!form.visible);
            verify(findChild(controls, "wifiNearbyMessage").text.includes("아직 지원하지 않습니다"));
            activate("wifiNearby_" + saved.bssid);
            compare(scene.actions[scene.actions.length - 1], {action: "wifi-connect", value: "Saved"});
            compare(scene.secureJoins.length, joins);
        }
        function test_same_name_different_security_does_not_join_saved_profile_by_name() {
            const personal = {name: "Campus", bssid: "00:11:22:33:44:66", signal: 50, open: false, security: "personal", active: false};
            const enterprise = {name: "Campus", bssid: "00:11:22:33:44:77", signal: 95, open: false, security: "enterprise", active: false};
            scene.standaloneMode = true;
            scene.wifiSecureJoinReady = true;
            scene.device = {wifi: {enabled: true, name: "", state: "disconnected"}, wifiList: [{name: "Campus", active: false}]};
            activate("wifiSettings");
            scanNearby([enterprise, personal]);
            const first = button("wifiNearby_" + enterprise.bssid);
            const second = button("wifiNearby_" + personal.bssid);
            verify(first.status.includes("보안 방식 확인 필요"));
            verify(second.status.includes("보안 방식 확인 필요"));
            const before = scene.actions.length;
            activate("wifiNearby_" + enterprise.bssid);
            compare(scene.actions.length, before);
            verify(!findChild(controls, "wifiSecureJoinForm").visible);
            verify(findChild(controls, "wifiNearbyMessage").text.includes("저장된 네트워크 목록"));
            activate("wifiNearby_" + personal.bssid);
            compare(scene.actions.length, before);
            compare(scene.secureJoins.length, 0);
            // Without a saved profile the distinct personal row still allows
            // its explicit BSSID-bound password form; enterprise does not.
            scene.device = {wifi: {enabled: true, name: "", state: "disconnected"}, wifiList: []};
            activate("wifiNearby_" + enterprise.bssid);
            verify(!findChild(controls, "wifiSecureJoinForm").visible);
            activate("wifiNearby_" + personal.bssid);
            tryVerify(() => findChild(controls, "wifiSecureJoinForm").visible);
            compare(controls.secureJoinTarget.bssid, personal.bssid);
        }
        function test_standalone_hidden_wifi_form_validates_and_keeps_the_password_out_of_actions() {
            const home = {name: "Home", bssid: "00:11:22:33:44:66", signal: 81, open: false, security: "personal", active: false};
            scene.standaloneMode = true;
            scene.device = {wifi: {enabled: true, name: "", state: "disconnected"}, wifiList: [{name: "Saved", active: false}]};
            activate("wifiSettings");
            scanNearby([home]);
            verify(!findChild(controls, "wifiHiddenJoin").visible, "an older daemon offers no hidden join");
            scene.wifiHiddenJoinReady = true;
            const entry = button("wifiHiddenJoin");
            verify(entry.visible && entry.enabled);
            compare(entry.text, "숨겨진 네트워크에 연결");

            const form = findChild(controls, "wifiHiddenJoinForm");
            const name = findChild(controls, "wifiHiddenName");
            const password = findChild(controls, "wifiHiddenPassword");
            const error = findChild(controls, "wifiHiddenJoinError");
            const track = findChild(controls, "wifiHiddenSecurity");
            verify(!form.visible);
            activate("wifiHiddenJoin");
            tryVerify(() => form.visible && name.activeFocus, 1000, "the form opens with the name focused");
            verify(!entry.enabled, "one form at a time");
            verify(name.height >= 48 && password.height >= 48);
            verify(track.height >= 48 && track.width >= 3 * 48);
            compare(track.current, "personal");
            compare(password.echoMode, TextInput.Password);
            for (const id of ["wifiHiddenPasswordToggle", "wifiHiddenJoinCancel", "wifiHiddenJoinSubmit"]) button(id);
            verify(!button("wifiHiddenJoinSubmit").enabled, "nothing to submit yet");
            verify(findChild(controls, "wifiHiddenSecurityHint").text.includes("802.1X"));

            // Name rules: 1 to 32 UTF-8 bytes, no control characters, not saved.
            name.text = "가".repeat(11);
            password.text = "correct horse";
            keyClick(Qt.Key_Return);
            compare(scene.hiddenJoins.length, 0);
            verify(error.text.includes("32바이트"), error.text);
            verify(name.activeFocus);
            name.text = "Saved";
            keyClick(Qt.Key_Return);
            compare(scene.hiddenJoins.length, 0);
            verify(error.text.includes("저장된 네트워크 목록"), error.text);
            name.text = "";
            keyClick(Qt.Key_Return);
            compare(error.text, "네트워크 이름을 입력하세요.");

            // Password rules are the scanned form's.
            name.text = "연구실 Lab";
            password.text = "1234567";
            keyClick(Qt.Key_Return);
            compare(scene.hiddenJoins.length, 0);
            compare(error.text, "암호는 8자 이상이어야 합니다.");
            verify(password.activeFocus);

            // WPA3 by keyboard on the security track.
            const wpa3 = radioNamed(track, "WPA3 전용");
            verify(wpa3 !== null);
            wpa3.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Space);
            compare(controls.hiddenJoinSecurity, "wpa3");
            verify(findChild(controls, "wifiHiddenSecurityHint").text.includes("SAE"));
            password.text = "12345678";
            password.forceActiveFocus();
            keyClick(Qt.Key_Return);
            compare(scene.hiddenJoins.length, 1);
            compare(JSON.parse(JSON.stringify(scene.hiddenJoins[0])), {network: {name: "연구실 Lab", security: "wpa3"}, password: "12345678"});
            compare(entry.status, "연결 중…");
            verify(!name.enabled && !password.enabled && !track.enabled && !button("wifiHiddenJoinSubmit").enabled
                   && !button("wifiHiddenJoinCancel").enabled);
            verify(!button("wifiNearby_" + home.bssid).enabled && !button("wifiNearbyScan").enabled);
            verify(!JSON.stringify(scene.actions).includes("12345678"), "a password never enters the action queue");
            keyClick(Qt.Key_Escape);
            verify(form.visible, "a running join is not hidden");

            // Fixable outcomes keep the form; a wrong password selects it again.
            scene.wifiHiddenJoinFinished(false, "wrong-password", "암호가 맞지 않습니다. 확인하고 다시 입력하세요.");
            compare(controls.nearbyJoining, "");
            verify(form.visible);
            compare(error.text, "암호가 맞지 않습니다. 확인하고 다시 입력하세요.");
            tryVerify(() => password.activeFocus && password.selectedText === "12345678");
            scene.hiddenJoins = [];
            keyClick(Qt.Key_Return);
            scene.wifiHiddenJoinFinished(false, "not-found", "이 이름의 네트워크를 찾지 못했습니다. 이름과 보안 방식을 확인하세요.");
            verify(form.visible);
            tryVerify(() => name.activeFocus && name.selectedText === "연구실 Lab");
            compare(scene.hiddenJoins.length, 1, "no automatic retry");

            // Choosing no password drops the typed one and sends none.
            track.chosen("open");
            compare(controls.hiddenJoinSecurity, "open");
            compare(password.text, "");
            verify(!password.visible);
            verify(button("wifiHiddenJoinSubmit").enabled);
            name.forceActiveFocus();
            keyClick(Qt.Key_Return);
            compare(JSON.parse(JSON.stringify(scene.hiddenJoins[1])), {network: {name: "연구실 Lab", security: "open"}, password: ""});
            scene.wifiHiddenJoinFinished(true, "", "");
            verify(!form.visible);
            compare(name.text, "");
            compare(findChild(controls, "wifiNearbyMessage").text, "‘연구실 Lab’에 연결했습니다.");

            // Other outcomes close the form and say why; Escape returns focus.
            activate("wifiHiddenJoin");
            tryVerify(() => name.activeFocus);
            compare(track.current, "personal", "each form starts from the default choice");
            name.text = "Lab";
            password.text = "correct horse";
            keyClick(Qt.Key_Return);
            scene.wifiHiddenJoinFinished(false, "profile-exists", "이미 저장된 네트워크입니다. 저장된 네트워크 목록에서 연결하세요.");
            verify(!form.visible);
            compare(password.text, "", "the password does not outlive the form");
            verify(findChild(controls, "wifiNearbyMessage").text.includes("저장된 네트워크 목록"));
            activate("wifiHiddenJoin");
            tryVerify(() => name.activeFocus);
            name.text = "Lab";
            keyClick(Qt.Key_Escape);
            verify(!form.visible);
            compare(name.text, "");
            verify(entry.activeFocus);

            // A refused start keeps the form and says so; the drawer closes it.
            scene.hiddenJoinAccepts = false;
            activate("wifiHiddenJoin");
            tryVerify(() => name.activeFocus);
            name.text = "Lab";
            password.text = "correct horse";
            keyClick(Qt.Key_Return);
            compare(controls.nearbyJoining, "");
            verify(error.text.includes("시작할 수 없습니다"));
            activate("wifiSettings");
            verify(!controls.hiddenJoinOpen);
            compare(password.text, "");
            compare(name.text, "");
        }
        function test_secured_wifi_form_closes_with_the_drawer() {
            const home = {name: "Home", bssid: "00:11:22:33:44:66", signal: 81, open: false, security: "personal", active: false};
            scene.standaloneMode = true;
            scene.wifiSecureJoinReady = true;
            scene.device = {wifi: {enabled: true, name: "", state: "disconnected"}, wifiList: []};
            activate("wifiSettings");
            scanNearby([home]);
            activate("wifiNearby_" + home.bssid);
            const field = findChild(controls, "wifiSecurePassword");
            tryVerify(() => field.activeFocus);
            field.text = "secret-passphrase";
            activate("wifiSettings");
            compare(controls.secureJoinTarget, null);
            compare(field.text, "");
        }
        function test_nearby_wifi_discards_late_results_and_rejects_malformed_rows() {
            scene.device = {wifi: {enabled: true, name: "", state: "disconnected"}, wifiList: []};
            activate("wifiSettings");
            const request = findChild(controls, "nearbyWifiRequest");
            const worker = findChild(request, "bridgeWorker");
            const row = {name: "Cafe", bssid: "00:11:22:33:44:55", signal: 78, open: true, active: false};
            activate("wifiNearbyScan");
            activate("wifiSettings");
            worker.stdout.text = JSON.stringify({ok: true, value: {wifiNearby: [row]}});
            worker.stdout.streamFinished();
            worker.running = false;
            worker.exited(0, 0);
            tryVerify(() => !request.running);
            activate("wifiSettings");
            verify(findChild(controls, "wifiNearby_" + row.bssid) === null);
            activate("wifiNearbyScan");
            worker.stdout.text = JSON.stringify({ok: true, value: {wifiNearby: [Object.assign({}, row, {signal: 101})]}});
            worker.stdout.streamFinished();
            worker.running = false;
            worker.exited(0, 0);
            tryVerify(() => !request.running);
            verify(findChild(controls, "wifiNearbyMessage").text.includes("다시 시도"));
            verify(findChild(controls, "wifiNearby_" + row.bssid) === null);
        }
        function test_bluetooth_battery_is_optional_and_does_not_change_actions() {
            const address = "00:11:22:AA:BB:CC";
            const name = "btDevice_" + address;
            function update(connected, level) {
                const device = {address: address, name: "헤드폰", connected: connected};
                if (level !== undefined) device.batteryPercent = level;
                scene.device = {wifi: {enabled: false, name: ""}, bluetooth: {enabled: true}, btDevices: [device]};
            }
            update(true, 64);
            activate("bluetoothSettings");
            tryVerify(() => findChild(controls, name) !== null);
            compare(button(name).detail, "배터리 64%");
            compare(button(name).status, "연결됨");
            compare(button(name).Accessible.description, "연결됨, 배터리 64%");
            update(true, 0);
            tryCompare(button(name), "detail", "배터리 0%");
            update(true, 101);
            tryCompare(button(name), "detail", "");
            update(true, undefined);
            tryCompare(button(name), "detail", "");
            update(false, 64);
            tryCompare(button(name), "detail", "");
            compare(button(name).status, "연결");
            activate(name);
            compare(scene.actions[scene.actions.length - 1], {action: "bt-connect", value: address});
        }
        function test_paired_bluetooth_overview_filters_by_live_state_and_guards_actions() {
            controls.width=260;
            const a={address:"00:11:22:33:44:55",name:"Headset",connected:false,kind:"audio"};
            const b={address:"00:11:22:33:44:66",name:"Headset",connected:true,kind:"audio",batteryPercent:64};
            const c={address:"00:11:22:33:44:77",name:"Keyboard",connected:true,kind:"keyboard"};
            scene.standaloneMode=true;
            scene.device={bluetooth:{enabled:true},btDevices:[a,b,c]};
            compare(button("bluetoothToggle").status,"2개 연결됨");
            activate("bluetoothSettings");
            const choice=findChild(controls,"btPairedStateFilter");
            tryVerify(()=>choice.visible && choice.height>=48 && choice.width>=48);
            compare(button("btDevice_"+b.address).detail,"오디오 · 배터리 64% · "+b.address);
            verify(button("btDevice_"+a.address).label.includes(a.address));
            verify(button("btDevice_"+a.address).wrapDetail);
            compare(button("btDevice_"+c.address).detail,"키보드");
            const before=scene.actions.length;
            choice.activated(1);
            tryVerify(()=>findChild(controls,"btDevice_"+a.address)===null);
            verify(!controls.changePairedBt(a));
            compare(scene.actions.length,before);
            verify(!controls.changePairedBt(Object.assign({},b,{connected:false})));
            scene.deviceState.mutationBusy=true;
            verify(!button("btDevice_"+b.address).enabled);
            verify(!controls.changePairedBt(b));
            scene.deviceState.mutationBusy=false;
            scene.deviceState.stale=true;
            compare(button("bluetoothToggle").status,"켜짐");
            compare(button("btDevice_"+b.address).status,"확인 중");
            compare(choice.currentText,"연결됨");
            verify(!controls.changePairedBt(b));
            scene.deviceState.stale=false;
            activate("btDevice_"+b.address);
            compare(scene.actions[scene.actions.length-1],{action:"bt-disconnect",value:b.address});
            scene.device={bluetooth:{enabled:true},btDevices:[a,Object.assign({},b,{connected:false}),Object.assign({},c,{connected:false})]};
            tryVerify(()=>findChild(controls,"btPairedFilterEmpty").visible);
            compare(choice.currentValue,"connected");
            compare(button("bluetoothToggle").status,"켜짐 · 연결 안 됨");
            choice.activated(0);
            tryVerify(()=>findChild(controls,"btDevice_"+a.address)!==null);
            activate("bluetoothSettings");
            activate("bluetoothSettings");
            compare(choice.currentValue,"");
            verify(button("btDevice_"+a.address).visible);
            // A fresh snapshot with a renamed peer must immediately remove
            // the old disambiguating address, even when the filter is open.
            scene.device={bluetooth:{enabled:true},btDevices:[a,Object.assign({},b,{name:"Other headset"}),c]};
            tryVerify(()=>!button("btDevice_"+a.address).wrapDetail);
            verify(!button("btDevice_"+a.address).label.includes(a.address));
            scene.device={bluetooth:{enabled:true},btDevices:[a,b,c]};
            tryVerify(()=>button("btDevice_"+a.address).wrapDetail);
        }
        function test_paired_bluetooth_search_composes_with_state_and_rejects_hidden_targets() {
            const a={address:"00:11:22:33:44:55",name:"USB Headset",connected:false};
            const b={address:"00:11:22:33:44:66",name:"ＵＳＢ Headset",connected:true};
            const c={address:"00:11:22:33:44:77",name:"키보드",connected:true};
            scene.device={wifi:{enabled:true,name:"Home"},wifiList:[],bluetooth:{enabled:true},btDevices:[a,b,c]};
            activate("bluetoothSettings");
            const field=findChild(controls,"btPairedNameFilter");
            tryVerify(()=>field.visible && field.height>=48);
            field.text="usb headset";
            tryVerify(()=>findChild(controls,"btDevice_"+c.address)===null);
            compare(findChild(controls,"btPairedSearchCount").text,"검색 결과 2개 / 3개");
            const choice=findChild(controls,"btPairedStateFilter");
            choice.activated(1);
            tryVerify(()=>findChild(controls,"btDevice_"+a.address)===null);
            const before=scene.actions.length;
            verify(!controls.changePairedBt(a));
            verify(!controls.changePairedBt(c));
            compare(scene.actions.length,before);
            field.text="44:55";
            tryVerify(()=>findChild(controls,"btPairedFilterEmpty").visible);
            choice.activated(2);
            tryVerify(()=>findChild(controls,"btDevice_"+a.address)!==null);
            activate("btDevice_"+a.address);
            compare(scene.actions[scene.actions.length-1],{action:"bt-connect",value:a.address});
            scene.deviceState.stale=true;
            verify(!field.enabled);
            verify(!controls.changePairedBt(a));
            scene.deviceState.stale=false;
            field.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Escape);
            compare(field.text,"");
            compare(choice.currentValue,"disconnected","Escape clears only the query");
            field.text="Headset";
            activate("wifiSettings");
            compare(field.text,"");
            activate("bluetoothSettings");
            compare(choice.currentValue,"");
            compare(field.text,"");
        }
        function test_cached_radio_rows_switch_devices_and_close_with_controls() {
            const address = "00:11:22:AA:BB:CC";
            scene.device = {
                wifi: {enabled: true, name: "우리 집"},
                wifiList: [{name: "우리 집", active: true}, {name: "작업실", active: false}],
                bluetooth: {enabled: true},
                btDevices: [{address: address, name: "헤드폰", connected: true}]
            };
            activate("wifiSettings");
            compare(scene.actions[0], {action: "wifi-list", value: ""});
            const drawer = findChild(controls, "radioDrawer");
            verify(drawer.visible);
            const current = button("wifiProfile_우리 집");
            compare(current.status, "연결됨");
            // Rows now lay out a label column; click once the drawer has settled.
            waitForRendering(controls);
            mouseClick(current);
            compare(scene.actions.length, 1);
            const work = button("wifiProfile_작업실");
            work.forceActiveFocus(Qt.TabFocusReason);
            wait(20);
            const tap = touchEvent(work);
            tap.press(0, work, work.width / 2, work.height / 2).commit();
            tap.release(0, work, work.width / 2, work.height / 2).commit();
            compare(scene.actions[1], {action: "wifi-connect", value: "작업실"});
            verify(drawer.visible);

            activate("bluetoothSettings");
            compare(scene.actions[2], {action: "bt-list", value: ""});
            verify(findChild(controls, "wifiProfile_우리 집") === null);
            const headphones = activate("btDevice_" + address);
            compare(headphones.status, "연결됨");
            compare(scene.actions[3], {action: "bt-disconnect", value: address});
            scene.device = Object.assign({}, scene.device, {
                btDevices: [{address: address, name: "헤드폰", connected: false}]
            });
            compare(activate("btDevice_" + address).status, "연결");
            compare(scene.actions[4], {action: "bt-connect", value: address});
            activate("bluetoothSettings");
            verify(!drawer.visible);
            activate("wifiSettings");
            controls.visible = false;
            controls.visible = true;
            verify(!drawer.visible);
        }
        readonly property string btHeadphones: "00:11:22:AA:BB:CC"
        readonly property var btKeyboard: ({address: "AA:BB:CC:00:00:01", name: "키보드", kind: "keyboard", signal: 3})
        function btState(extra) {
            return Object.assign({discovering: false, nearby: [], pairing: null, result: null}, extra || {});
        }
        function openBluetooth(available) {
            scene.device = {bluetooth: {enabled: true}, btDevices: [{address: btHeadphones, name: "헤드폰", connected: false}]};
            scene.btPairingAvailable = available;
            activate("bluetoothSettings");
            verify(findChild(controls, "radioDrawer").visible);
        }
        function test_bluetooth_pairing_hidden_without_daemon_capability() {
            openBluetooth(false);
            verify(!findChild(controls, "btDiscover").visible, "Plasma and older daemons keep kcm_bluetooth only");
            verify(!findChild(controls, "btForget_" + btHeadphones).visible);
            verify(!findChild(controls, "btPairingPrompt").visible);
            scene.btPairing = btState({discovering: true, nearby: [btKeyboard]});
            verify(findChild(controls, "btNearby_" + btKeyboard.address) === null);
            activate("bluetoothSettings");
            scene.btPairingAvailable = true;
            activate("wifiSettings");
            verify(!findChild(controls, "btDiscover").visible, "the Wi-Fi list never offers Bluetooth discovery");
            compare(scene.btRequests.length, 0);
            activate("wifiSettings");
            verify(!findChild(controls, "radioDrawer").visible);
        }
        function test_bluetooth_discovery_lists_nearby_devices_and_confirms_the_passkey() {
            openBluetooth(true);
            const discover = button("btDiscover");
            compare(discover.text, "새 기기 찾기");
            verify(findChild(controls, "btNearby_" + btKeyboard.address) === null, "opening the list does not scan");
            compare(scene.btRequests.length, 0);
            activate("btDiscover");
            compare(scene.btRequests, [{verb: "discover-start", arg: null}]);
            scene.btPairingOwned = true;
            scene.btPairing = btState({discovering: true});
            compare(findChild(controls, "btNearbyHeading").text, "주변 기기를 찾는 중…");
            compare(discover.text, "찾기 멈추기");
            scene.btPairing = btState({discovering: true, nearby: [btKeyboard, {address: "AA:BB:CC:00:00:02", name: "스피커", kind: "audio", signal: null}]});
            compare(findChild(controls, "btNearbyHeading").text, "주변 기기");
            const keyboard = button("btNearby_" + btKeyboard.address);
            compare(keyboard.status, "키보드 · 신호 강함");
            compare(keyboard.symbol, "keyboard");
            compare(button("btNearby_AA:BB:CC:00:00:02").status, "오디오");
            activate("btNearby_" + btKeyboard.address);
            compare(scene.btRequests[1], {verb: "pair", arg: btKeyboard.address});
            scene.btPairing = btState({nearby: [btKeyboard], pairing: {address: btKeyboard.address, name: "키보드", phase: "pairing", passkey: ""}});
            compare(keyboard.status, "페어링 중…");
            verify(!keyboard.enabled && !discover.enabled && !findChild(controls, "btForget_" + btHeadphones).enabled,
                   "one pairing at a time");
            scene.btPairing = btState({nearby: [btKeyboard], pairing: {address: btKeyboard.address, name: "키보드", phase: "confirm", passkey: "123456"}});
            verify(findChild(controls, "btPairingPrompt").visible);
            compare(findChild(controls, "btPairingStep").text, "두 기기에 같은 숫자가 보이나요?");
            compare(findChild(controls, "btPairingPasskey").text, "123456");
            const reject = button("btPairingReject");
            const accept = button("btPairingAccept");
            tryVerify(() => reject.activeFocus, 1000, "keyboard users land on cancel, not on accepting");
            activate("btPairingAccept");
            compare(scene.btRequests[2], {verb: "confirm", arg: true});
            scene.btPairing = btState({nearby: [btKeyboard], pairing: {address: btKeyboard.address, name: "키보드", phase: "connecting", passkey: ""}});
            compare(findChild(controls, "btPairingStep").text, "‘키보드’ 기기에 연결하는 중…");
            verify(!reject.visible && !accept.visible, "connecting cannot be cancelled halfway");
            scene.btPairing = btState({result: {address: btKeyboard.address, name: "키보드", ok: true, error: "", connected: true}});
            verify(!findChild(controls, "btPairingPrompt").visible);
            compare(findChild(controls, "btPairingMessage").text, "‘키보드’ 기기를 페어링하고 연결했습니다.");
            compare(scene.btRequests.length, 3, "no automatic retry or follow-up");
            activate("bluetoothSettings");
        }
        function test_bluetooth_pairing_failures_and_display_passkey() {
            openBluetooth(true);
            activate("btDiscover");
            scene.btPairing = btState({nearby: [btKeyboard], pairing: {address: btKeyboard.address, name: "키보드", phase: "display", passkey: "654321"}});
            compare(findChild(controls, "btPairingStep").text, "‘키보드’ 기기에서 이 숫자를 입력하고 Enter 키를 누르세요.");
            compare(findChild(controls, "btPairingPasskey").text, "654321");
            verify(!findChild(controls, "btPairingAccept").visible, "nothing to confirm on this side");
            activate("btPairingReject");
            compare(scene.btRequests[1], {verb: "cancel", arg: null});
            for (const [error, text] of [["rejected", "페어링이 거절되었습니다."], ["cancelled", "페어링을 취소했습니다."],
                                         ["already-exists", "이미 페어링된 기기입니다. 목록에서 연결하세요."]]) {
                scene.btPairing = btState({nearby: [btKeyboard], result: {address: btKeyboard.address, name: "키보드", ok: false, error: error, connected: false}});
                compare(findChild(controls, "btPairingMessage").text, text);
            }
            scene.btPairing = btState({nearby: [btKeyboard], result: {address: btKeyboard.address, name: "키보드", ok: false, error: "timeout", connected: false}});
            verify(findChild(controls, "btPairingMessage").text.includes("제때 응답하지"));
            verify(button("btNearby_" + btKeyboard.address).enabled, "a failure waits for another tap");
            scene.btPairingReplied("discover-start", false, "블루투스가 꺼져 있습니다.");
            compare(findChild(controls, "btPairingMessage").text, "블루투스가 꺼져 있습니다.");
            activate("bluetoothSettings");
        }
        function test_bluetooth_close_before_discovery_state_releases_the_session() {
            openBluetooth(true);
            activate("btDiscover");
            compare(scene.btRequests, [{verb: "discover-start", arg: null}]);
            const releases = scene.btReleases;
            activate("bluetoothSettings");
            compare(scene.btReleases, releases + 1);
        }
        function test_bluetooth_hiding_the_sheet_releases_the_pairing_prompt() {
            openBluetooth(true);
            scene.btPairing = btState({pairing: {address: btKeyboard.address, name: "키보드", phase: "confirm", passkey: "123456"}});
            const releases = scene.btReleases;
            controls.visible = false;
            compare(scene.btReleases, releases + 1);
            controls.visible = true;
            verify(findChild(controls, "btNearby_" + btKeyboard.address) === null);
        }
        function test_bluetooth_destroying_an_open_sheet_releases_pending_discovery_data() {
            return [{tag: "destroy", removeDevice: false},
                    {tag: "device disappears during deferred deletion", removeDevice: true}];
        }
        function test_bluetooth_destroying_an_open_sheet_releases_pending_discovery(data) {
            scene.device = {bluetooth: {enabled: true}, btDevices: []};
            scene.btPairingAvailable = true;
            const name = "closingBluetoothSheet";
            const sheet = createTemporaryObject(freshControlsFactory, root, {objectName: name});
            verify(sheet);
            findChild(sheet, "bluetoothSettings").clicked();
            sheet.toggleBtDiscovery();
            compare(scene.btRequests, [{verb: "discover-start", arg: null}]);
            const releases = scene.btReleases;
            sheet.destroy();
            if (data.removeDevice) scene.device = null;
            tryVerify(() => findChild(root, name) === null);
            compare(scene.btReleases, releases + 1);
        }
        function test_forgetting_a_paired_device_asks_first() {
            openBluetooth(true);
            const forget = button("btForget_" + btHeadphones);
            compare(forget.label, "헤드폰 기기 지우기");
            activate("btForget_" + btHeadphones);
            verify(findChild(controls, "btForgetConfirm").visible);
            tryVerify(() => findChild(controls, "btForgetCancel").activeFocus, 1000);
            activate("btForgetCancel");
            verify(!findChild(controls, "btForgetConfirm").visible);
            compare(scene.btRequests.length, 0);
            activate("btForget_" + btHeadphones);
            activate("btForgetAccept");
            compare(scene.btRequests, [{verb: "remove", arg: btHeadphones}]);
            verify(!findChild(controls, "btForgetConfirm").visible);
            scene.btPairingReplied("remove", true, "");
            compare(findChild(controls, "btPairingMessage").text, "기기를 지웠습니다. 다시 쓰려면 새 기기 찾기로 페어링하세요.");
            activate("bluetoothSettings");
        }
        function test_radio_drawer_bounds_long_lists_and_follows_focus() {
            const profiles = Array.from({length: 25}, (_, i) => ({name: "Network " + i, active: i === 0}));
            scene.device = {wifi: {enabled: true}, wifiList: profiles};
            scene.modules = ["kcm_networkmanagement"];
            activate("wifiSettings");
            const drawer = findChild(controls, "radioDrawer");
            const list = findChild(controls, "radioDrawerList");
            const settings = button("radioDrawerSettings");
            tryCompare(list, "height", 240);
            verify(drawer.height < list.contentHeight, "the drawer stays smaller than its scrolling content");
            verify(settings.visible);
            const listBottom = list.mapToItem(drawer, 0, list.height).y;
            const settingsTop = settings.mapToItem(drawer, 0, 0).y;
            verify(Math.abs(settingsTop - listBottom) <= 1, "settings follows the list");
            const last = button("wifiProfile_Network 24");
            last.forceActiveFocus(Qt.TabFocusReason);
            tryVerify(() => list.contentY > 0, 1000, "keyboard focus scrolls the list");
            verify(last.mapToItem(list, 0, last.height).y <= list.height + 1);
            settings.forceActiveFocus(Qt.TabFocusReason);
            verify(settings.activeFocus);
        }
        function test_disclosures_rotate_and_finish_when_reduced_motion_changes() {
            config.applyOptions(config.normalized({animationsEnabled: true, motionDistance: 12}));
            scene.device = {wifi: {enabled: true, name: "우리 집"}, wifiList: [{name: "우리 집", active: true}]};
            wait(20);
            const disclosure = button("wifiSettings");
            const glyph = disclosure.contentItem.children[0];
            const drawer = findChild(controls, "radioDrawer");
            compare(glyph.rotation, 0);
            mouseClick(disclosure);
            tryCompare(glyph, "rotation", 90);
            tryCompare(drawer, "reveal", 1);
            tryCompare(drawer, "effectProgress", 1);
            mouseClick(disclosure);
            config.applyOptions(config.normalized({animationsEnabled: true, reducedMotion: true}));
            compare(glyph.rotation, 0);
            compare(drawer.reveal, 0);
            compare(drawer.effectProgress, 0);
            mouseClick(disclosure);
            compare(glyph.rotation, 90);
            compare(drawer.reveal, 1);
        }
        function test_display_layout_uses_logical_geometry_even_without_native_details() {
            scene.standaloneMode=true;
            scene.standaloneScreens=[{name:"DP-1",x:0,y:0,width:1280,height:720},
                {name:"HDMI-A-1",x:-1080,y:-100,width:1080,height:1920}];
            const map=findChild(controls,"standaloneDisplayLayout");
            verify(!map.visible, "display details wait in the closed device section");
            controls.infoExpanded=true;
            verify(map.visible);
            // Qt Quick lays out the newly visible group and creates delegates
            // on a later polish pass, rather than synchronously on assignment.
            tryVerify(()=>findChild(controls,"displayLayout-HDMI-A-1")!==null
                && findChild(controls,"displayLayout-DP-1")!==null);
            const left=findChild(controls,"displayLayout-HDMI-A-1");
            const right=findChild(controls,"displayLayout-DP-1");
            tryVerify(()=>left.x<right.x && left.height>right.height);
            verify(findChild(controls,"standaloneDisplayFallback-HDMI-A-1")!==null);
            scene.standaloneDisplays=[{name:"DP-1",width:2560,height:1440,scale:2,refreshHz:60,transform:"normal"}];
            tryVerify(()=>findChild(controls,"standaloneDisplayFallback-DP-1")===null);
            scene.standaloneScreens=[scene.standaloneScreens[0]];
            tryVerify(()=>findChild(controls,"displayLayout-HDMI-A-1")===null);
            compare(scene.actions.length,0);
        }
        function test_pointer_settings_open_only_in_the_native_session() {
            const backend=controls.pointerBackend;
            try {
                activate("deviceInfoToggle");
                tryVerify(()=>findChild(controls,"pointerSettingsToggle")!==null);
                const toggle=findChild(controls,"pointerSettingsToggle");
                // Another desktop keeps its own mouse and touchpad settings.
                verify(!toggle.visible);
                scene.standaloneMode=true;
                verify(!toggle.visible);
                controls.pointerBackend="marshmallow";
                tryVerify(()=>toggle.visible && toggle.height>=48);
                activate("pointerSettingsToggle");
                verify(controls.pointerSettingsExpanded);
                tryVerify(()=>findChild(controls,"pointerSettingsCard")!==null);
                const card=findChild(controls,"pointerSettingsCard");
                const reader=findChild(card,"bridgeWorker");
                tryVerify(()=>card.active && reader.running);
                compare(reader.command.slice(0,2),["python3","-B"]);
                verify(reader.command[2].endsWith("/standalone/pointer_settings.py"),reader.command[2]);
                compare(reader.command.slice(3),["get"]);
                reader.stdout.text=JSON.stringify({ok:false,error:"no-config-home"});
                reader.stdout.streamFinished();
                reader.running=false;
                reader.exited(1,0);
                tryVerify(()=>!card.busy);
                // Closing the section above closes this one with it.
                activate("deviceInfoToggle");
                verify(!controls.pointerSettingsExpanded && !card.requested);
            } finally {
                controls.pointerSettingsExpanded=false;
                controls.pointerBackend=backend;
            }
        }
        function test_local_input_check_is_explicit_focus_bounded_and_cleared_on_close() {
            controls.width=260;
            activate("deviceInfoToggle");
            activate("inputCheckToggle");
            const card=findChild(controls,"inputCheckCard");
            const pad=findChild(controls,"inputCheckPad");
            verify(!card.testing && !pad.visible);
            const before=scene.actions.length;
            activate("inputCheckStart");
            tryVerify(()=>card.testing && pad.activeFocus && pad.width>=48 && pad.height>=48);
            keyPress(Qt.Key_A);
            compare(card.observation.held,["a"]);
            compare(card.observation.seen,["a"]);
            fuzzyCompare(findChild(card,"inputCheckKeyboardCoverage").fraction,1/16,0.0001);
            keyRelease(Qt.Key_A);
            compare(card.observation.held,[]);
            keyClick(Qt.Key_B);
            // QtTest may synthesize a separate modifier key press for a chord.
            // Check the modified event itself without relying on that sequence.
            const chord={key:Qt.Key_Right,modifiers:Qt.ControlModifier,isAutoRepeat:false,accepted:true};
            card.handleKey(chord,true);
            verify(!chord.accepted);
            compare(card.observation.seen,["a"]);
            keyPress(Qt.Key_Left);
            compare(card.observation.held,["left"]);
            const start=button("inputCheckStart");
            start.forceActiveFocus(Qt.TabFocusReason);
            tryVerify(()=>card.observation.held.length===0);
            keyRelease(Qt.Key_Left);
            keyClick(Qt.Key_A);
            compare(card.observation.seen,["a","left"]);
            pad.forceActiveFocus(Qt.TabFocusReason);
            controls.revealItem(pad);
            waitForRendering(controls);
            mouseClick(pad,pad.width/2,pad.height/2,Qt.LeftButton);
            mouseClick(pad,pad.width/2,pad.height/2,Qt.RightButton);
            mouseClick(pad,pad.width/2,pad.height/2,Qt.MiddleButton);
            mouseWheel(pad,pad.width/2,pad.height/2,0,120);
            compare(card.observation.pointer,["left-click","right-click","middle-click","wheel-up"]);
            fuzzyCompare(findChild(card,"inputCheckPointerCoverage").fraction,4/10,0.0001);
            // A pointer contact from the old test cannot confirm a target in
            // the new test when the reset occurs before release.
            mousePress(pad,pad.width/2,pad.height/2,Qt.LeftButton);
            const oldGeneration=card.sessionGeneration;
            verify(card.start());
            verify(card.sessionGeneration!==oldGeneration);
            mouseRelease(pad,pad.width/2,pad.height/2,Qt.LeftButton);
            compare(card.observation.pointer,[]);
            compare(findChild(card,"inputCheckPointerCoverage").fraction,0);
            keyClick(Qt.Key_A); keyClick(Qt.Key_Left);
            mouseClick(pad,pad.width/2,pad.height/2,Qt.LeftButton);
            mouseClick(pad,pad.width/2,pad.height/2,Qt.RightButton);
            mouseClick(pad,pad.width/2,pad.height/2,Qt.MiddleButton);
            mouseWheel(pad,pad.width/2,pad.height/2,0,120);
            for (const key of [Qt.Key_Delete,Qt.Key_Home,Qt.Key_End,Qt.Key_PageUp,Qt.Key_PageDown]) keyClick(key);
            compare(card.observation.seen,["a","left","delete","home","end","page-up","page-down"]);
            for (const key of [Qt.Key_Tab,Qt.Key_Escape]) {
                const navigation={key,modifiers:Qt.NoModifier,isAutoRepeat:false,accepted:true};
                card.handleKey(navigation,true);
                verify(!navigation.accepted);
            }
            mouseClick(pad,pad.width/2,pad.height/2,Qt.BackButton);
            mouseClick(pad,pad.width/2,pad.height/2,Qt.ForwardButton);
            compare(card.observation.pointer,["left-click","right-click","middle-click","wheel-up","back-click","forward-click"]);
            verify(findChild(card,"inputCheckKey-delete").seen);
            verify(findChild(card,"inputCheckPointer-back-click").text.includes("확인"));
            activate("inputCheckReset");
            tryVerify(()=>pad.activeFocus);
            compare(card.observation.seen,[]);
            compare(card.observation.pointer,[]);
            keyClick(Qt.Key_A);
            controls.infoExpanded=false;
            tryCompare(card,"testing",false);
            compare(card.observation.seen,[]);
            compare(card.observation.pointer,[]);
            verify(!controls.inputCheckExpanded);
            compare(scene.actions.length,before,"test never dispatches device actions");
        }

        function test_input_check_extended_groups_preserve_progress_without_capturing_shortcuts() {
            controls.width=260;
            activate("deviceInfoToggle");
            activate("inputCheckToggle");
            const card=findChild(controls,"inputCheckCard");
            const pad=findChild(controls,"inputCheckPad");
            const choice=findChild(controls,"inputCheckGroup");
            verify(!card.selectGroup("letters"));
            activate("inputCheckStart");
            tryVerify(()=>card.testing && pad.activeFocus && choice.visible);
            verify(choice.width>=48 && choice.height>=48);
            compare(card.keyGroup,"basic");
            keyClick(Qt.Key_Z);
            compare(card.observation.seen,[]);
            verify(card.selectGroup("letters"));
            tryVerify(()=>pad.activeFocus);
            keyPress(Qt.Key_Z);
            compare(card.observation.held,["z"]);
            verify(card.selectGroup("numbers"));
            compare(card.observation.held,[]);
            compare(card.observation.seen,["z"]);
            keyRelease(Qt.Key_Z);
            keyClick(Qt.Key_0);
            const num={key:Qt.Key_0,modifiers:Qt.KeypadModifier,isAutoRepeat:false,accepted:false};
            card.handleKey(num,true);
            verify(num.accepted);
            card.handleKey(num,false);
            compare(card.observation.seen,["z","0","num-0"]);
            verify(card.selectGroup("functions"));
            tryVerify(()=>pad.activeFocus);
            keyClick(Qt.Key_F12);
            compare(card.observation.seen,["z","0","num-0","f12"]);
            const coverage = findChild(card,"inputCheckKeyboardCoverage");
            fuzzyCompare(coverage.fraction,1/12,0.0001);
            compare(coverage.Accessible.name,"키보드 확인 1/12");
            verify(card.selectGroup("basic"));
            compare(coverage.fraction,0);
            compare(coverage.Accessible.name,"키보드 확인 0/16");
            verify(card.selectGroup("functions"));
            const shortcut={key:Qt.Key_F4,modifiers:Qt.AltModifier,isAutoRepeat:false,accepted:true};
            card.handleKey(shortcut,true);
            verify(!shortcut.accepted);
            verify(card.selectGroup("letters"));
            tryVerify(()=>findChild(card,"inputCheckKey-z") !== null && findChild(card,"inputCheckKey-z").seen);
            fuzzyCompare(coverage.fraction,1/26,0.0001);
            compare(coverage.Accessible.name,"키보드 확인 1/26");
            verify(!card.selectGroup("unknown"));
            card.recordDoubleClick(Qt.LeftButton);
            compare(card.observation.pointer,["left-click","double-click"]);
            card.recordDoubleClick(Qt.RightButton);
            compare(card.observation.pointer,["left-click","double-click"]);
            const summary=findChild(card,"inputCheckCopySummary");
            tryVerify(()=>summary.visible && summary.enabled && summary.height>=48);
            Quickshell.clipboardText="기존";
            activate("inputCheckCopySummary");
            const report=Quickshell.clipboardText;
            verify(report.includes("전체 키 4/73"));
            verify(report.includes("포인터 2/10"));
            verify(report.includes("영문 A–Z 1/26"));
            for (const secret of ["num-0","double-click","f12"]) verify(!report.includes(secret));
            activate("inputCheckReset");
            verify(!card.copySummary());
            compare(Quickshell.clipboardText,report);
            compare(card.observation.seen,[]);
            compare(card.observation.pointer,[]);
            compare(card.keyGroup,"letters");
            controls.infoExpanded=false;
            tryVerify(()=>!card.testing);
            compare(card.keyGroup,"basic");
        }

        function test_identify_publication_retires_transient_topology_loss() {
            const a={name:"DP-1",x:0,y:0,width:1280,height:720};
            const b={name:"HDMI-A-1",x:1280,y:0,width:1280,height:720};
            scene.standaloneMode=true;
            scene.standaloneScreens=[a,b];
            let nested=null;
            const revoke=()=>{
                if (identifyFixture.request) {
                    nested=identifyFixture.begin(b.name,b);
                    scene.standaloneScreens=[Object.assign({},a),b];
                    scene.standaloneScreens=[a,b];
                }
            };
            identifyFixture.requestChanged.connect(revoke);
            try {
                verify(!identifyFixture.begin(a.name,a));
                compare(nested,false);
                verify(!identifyFixture.active);
                compare(identifyFixture.request,null);
                verify(!identifyFixture.expiry.running);
            } finally { identifyFixture.requestChanged.disconnect(revoke); }
            verify(identifyFixture.begin(b.name,b));
            verify(identifyFixture.active);
            identifyFixture.cancel();
        }
        function test_display_identify_is_explicit_shared_and_stops_on_topology_change() {
            scene.standaloneMode=true;
            const a={name:"DP-1",x:0,y:0,width:1280,height:720};
            const b={name:"HDMI-A-1",x:-1080,y:0,width:1080,height:1920};
            scene.standaloneScreens=[a,b];
            controls.infoExpanded=true;
            const trigger=findChild(controls,"displayIdentify");
            tryVerify(()=>trigger.visible && trigger.enabled && trigger.height>=48);
            compare(controls.displayIdentityName(b.name),"1 · "+b.name);
            compare(controls.displayIdentityName(a.name),"2 · "+a.name);
            verify(!identifyFixture.active);
            activate("displayIdentify");
            verify(identifyFixture.active);
            compare(identifyFixture.rowFor(b.name).number,1);
            compare(identifyFixture.rowFor(a.name).number,2);
            verify(findChild(controls,"displayIdentifyStatus").visible);
            scene.standaloneScreens=[b,a];
            verify(identifyFixture.active,"provider enumeration alone does not change identity");
            activate("displayIdentify");
            verify(!identifyFixture.active);
            activate("displayIdentify");
            scene.standaloneScreens=[a,Object.assign({},b,{x:-1200})];
            tryCompare(identifyFixture,"active",false);
            activate("displayIdentify");
            controls.infoExpanded=false;
            tryCompare(identifyFixture,"active",false);
            controls.infoExpanded=true;
            activate("displayIdentify");
            scene.standaloneScreens=[a];
            tryCompare(identifyFixture,"active",false);
            verify(!trigger.visible);
            compare(scene.actions.length,0,"identification never dispatches a device action");
        }
        function test_display_identify_same_name_replacement_retires_old_owner() {
            scene.standaloneMode=true;
            const a={name:"DP-1",x:0,y:0,width:1280,height:720};
            const b={name:"HDMI-A-1",x:1280,y:0,width:1280,height:720};
            scene.standaloneScreens=[a,b];
            verify(identifyFixture.begin(a.name,a));
            scene.standaloneScreens=[b,a];
            verify(identifyFixture.active);
            const replacement=Object.assign({},a);
            scene.standaloneScreens=[replacement,b];
            verify(!identifyFixture.active);
            compare(identifyFixture.rowFor(a.name),null);
            verify(!identifyFixture.begin(a.name,a));
            verify(identifyFixture.begin(replacement.name,replacement));
            verify(!identifyFixture.cancel(a.name,a));
            verify(identifyFixture.active);
            verify(identifyFixture.cancel(replacement.name,replacement));
        }
        function test_display_identify_timeout_and_owner_boundary() {
            scene.standaloneMode=true;
            scene.standaloneScreens=[{name:"DP-1",x:0,y:0,width:1280,height:720},
                {name:"HDMI-A-1",x:1280,y:0,width:1080,height:1920}];
            verify(identifyFixture.begin("DP-1"));
            verify(identifyFixture.begin("HDMI-A-1"));
            verify(!identifyFixture.cancel("DP-1"),"old owner cannot cancel newer request");
            verify(identifyFixture.active);
            tryCompare(identifyFixture,"active",false,6500);
            compare(identifyFixture.rowFor("DP-1"),null);
            verify(identifyFixture.begin("DP-1"));
            scene.standaloneMode=false;
            tryCompare(identifyFixture,"active",false);
        }
        function test_standalone_display_information_is_read_only_and_hides_kde_routes() {
            scene.standaloneMode = true;
            scene.modules = ["kcm_kscreen"];
            scene.standaloneDisplays = [{name:"DP-1",width:2560,height:1440,refreshHz:119.88,scale:1.5,transform:"normal"}];
            const group=findChild(controls,"standaloneDisplayGroup");
            verify(!group.visible);
            controls.infoExpanded=true;
            verify(group.visible);
            compare(controls.modules.length,0);
            const mode=findChild(controls,"standaloneDisplayMode-DP-1");
            verify(mode!==null);
            verify(mode.text.includes("2560 × 1440"));
            verify(mode.text.includes("119.88 Hz"));
            verify(mode.text.includes("150%"));
            compare(scene.actions.length,0);
            scene.standaloneDisplays=[{name:"DP-1",width:2560,height:1440,refreshHz:119.88,scale:2,scaleKind:"integer-buffer",transform:"90"}];
            tryVerify(()=>findChild(controls,"standaloneDisplayMode-DP-1").text.includes("버퍼 배율 2×"));
            verify(findChild(controls,"standaloneDisplayMode-DP-1").text.includes("변환 90"));
            verify(!findChild(controls,"standaloneDisplayMode-DP-1").text.includes("200%"));
            scene.standaloneDisplays=[];
            tryVerify(()=>findChild(controls,"standaloneDisplayMode-DP-1")===null);
            scene.standaloneMode=false;
            tryCompare(group,"visible",false);
            compare(controls.modules.length,1);
        }
        function logoutShortcut() {
            scene.standaloneMode = true;
            scene.sessionActions = ["logout", "suspend"];
            output.page = "";
            output.sheetOperationBusy = false;
            return createTemporaryObject(shortcutFixture, root);
        }
        function test_logout_shortcut_only_offers_cancel_first() {
            const gate = logoutShortcut();
            let serial = 1;
            for (const key of [Qt.Key_Escape, Qt.Key_Space, Qt.Key_Return]) {
                verify(gate.request(output, "wayland-private", "mm-session-test", String(serial++)));
                tryCompare(gate, "status", "cancel");
                verify(findChild(controls, "sessionConfirmBar").Accessible.name.includes("저장"));
                verify(button("cancelStandaloneLogout").Accessible.name.includes("취소"));
                keyClick(key);
                tryCompare(gate, "status", "closed");
                tryCompare(output, "page", "");
                compare(scene.actions, []);
            }
            verify(gate.request(output, "wayland-private", "mm-session-test", String(serial)));
            tryCompare(gate, "status", "cancel");
            keyClick(Qt.Key_Tab);
            tryCompare(gate, "status", "confirm");
            keyClick(Qt.Key_Return);
            tryCompare(scene, "actions", [{action:"session", value:"logout"}]);
            compare(gate.status, "closed");
            verify(!gate.request(output, "wayland-private", "mm-session-test", String(serial)));
            compare(scene.actions.length, 1);
        }
        function test_logout_shortcut_scope_and_revoke() {
            const gate = logoutShortcut();
            const offer = s => gate.request(output, "wayland-private", "mm-session-test", s);
            for (const serial of ["", "-1", "0", "01", "2e1", "1.1", "9007199254740992"]) verify(!offer(serial));
            verify(!gate.request(output, "other", "mm-session-test", "42"));
            verify(!gate.request(output, "wayland-private", "mm-session-other", "42"));
            output.sheetOperationBusy = true;
            verify(!offer("1"));
            output.sheetOperationBusy = false;
            scene.sessionActions = [];
            verify(!offer("2"));
            scene.sessionActions = ["logout"];
            compare(output.page, "");
            verify(offer("3"));
            tryCompare(gate, "status", "cancel");
            verify(!offer("3"));
            verify(!offer("4"));
            verify(!gate.cancel("other", "mm-session-test", "3"));
            verify(!gate.cancel("wayland-private", "mm-session-old", "3"));
            verify(!gate.cancel("wayland-private", "mm-session-test", "2"));
            verify(controls.logoutConfirmation);
            verify(gate.cancel("wayland-private", "mm-session-test", "3"));
            tryCompare(controls, "logoutConfirmation", false);
            verify(!offer("4"));
            verify(offer("5"));
            tryCompare(gate, "status", "cancel");
            gate.allowed = false;
            compare(gate.status, "unavailable");
            verify(!controls.logoutConfirmation);
            gate.allowed = true;
            verify(!offer("5"));
            verify(offer("6"));
            tryCompare(gate, "status", "cancel");
            output.page = "settings";
            compare(gate.status, "closed");
            verify(!controls.logoutConfirmation);
            compare(output.page, "settings");
            compare(scene.actions, []);
        }
        function test_logout_shortcut_keeps_manual_and_ignores_late_messages() {
            const gate = logoutShortcut();
            output.page = "controls";
            const offer = s => gate.request(output, "wayland-private", "mm-session-test", s);
            const cancel = s => gate.cancel("wayland-private", "mm-session-test", s);
            verify(!cancel("30"));
            verify(!offer("30"));
            verify(offer("31"));
            tryCompare(gate, "status", "cancel");
            keyClick(Qt.Key_Escape);
            compare(gate.status, "closed");
            compare(output.page, "controls");
            activate("session_logout");
            verify(!cancel("31"));
            verify(!offer("32"));
            verify(controls.logoutConfirmation);
            keyClick(Qt.Key_Escape);
            activate("session_suspend");
            verify(!offer("33"));
            verify(controls.suspendConfirmation);
            keyClick(Qt.Key_Escape);
            compare(scene.actions, []);
        }
        function test_logout_shortcut_newer_revocation_and_expiry() {
            const gate = logoutShortcut();
            const offer = s => gate.request(output, "wayland-private", "mm-session-test", s);
            const cancel = s => gate.cancel("wayland-private", "mm-session-test", s);
            verify(offer("1"));
            tryCompare(gate, "status", "cancel");
            verify(!offer("2"));
            verify(cancel("2"));
            verify(!controls.logoutConfirmation);
            verify(offer("3"));
            tryCompare(gate, "status", "cancel");
            verify(!cancel("1"));
            const deadline = findChild(controls, "logoutDeadline");
            verify(deadline.running);
            compare(deadline.interval, 15000);
            deadline.triggered();
            tryCompare(gate, "status", "closed");
            keyClick(Qt.Key_Return);
            compare(scene.actions, []);
        }
        function test_logout_shortcut_loaded_surface() {
            const gate = logoutShortcut();
            const sheet = createTemporaryObject(liveSheet, root);
            verify(!!sheet);
            verify(gate.request(sheet, "wayland-private", "mm-session-test", "1"));
            tryCompare(gate, "status", "cancel");
            const page = sheet.item.sessionControls;
            verify(page.compact);
            const cancel = findChild(page, "cancelStandaloneLogout");
            tryVerify(() => cancel.width >= 48 && cancel.height >= 48);
            const origin = cancel.mapToItem(sheet, 0, 0);
            verify(origin.y >= 0 && origin.y + cancel.height <= sheet.height);
            keyClick(Qt.Key_Tab);
            tryCompare(gate, "status", "confirm");
            keyClick(Qt.Key_Escape);
            tryCompare(sheet, "page", "");
            compare(scene.actions, []);
            verify(gate.request(sheet, "wayland-private", "mm-session-test", "2"));
            tryCompare(gate, "status", "cancel");
            keyClick(Qt.Key_Tab);
            tryCompare(gate, "status", "confirm");
            keyClick(Qt.Key_Return);
            tryCompare(scene, "actions", [{action:"session", value:"logout"}]);
            tryCompare(sheet, "page", "");
        }
        function test_logout_shortcut_remapped_window_data() {
            return [{tag:"instant", motion:false}, {tag:"animated", motion:true}];
        }
        function test_logout_shortcut_remapped_window(data) {
            config.applyOptions(config.normalized({animationsEnabled:data.motion, reducedMotion:false, fades:true}));
            const gate = logoutShortcut();
            const win = createTemporaryObject(sheetWindow, root);
            verify(!!win);
            const sheet = createTemporaryObject(liveSheet, win.contentItem);
            verify(!!sheet);
            win.width = sheet.width;
            win.height = sheet.height;
            // A hidden overlay can retain Qt keyboard focus across the
            // Escape -> reopen -> Return sequence on a new Loader item.
            for (const key of [Qt.Key_Escape, Qt.Key_Return]) {
                verify(gate.request(sheet, "wayland-private", "mm-session-test", String(gate.lastSeen + 1)));
                tryVerify(() => !!gate.panel);
                const cancel = findChild(gate.panel, "cancelStandaloneLogout");
                verify(!!cancel && cancel.focus);
                compare(gate.status, "open", "a hidden window is not ready");
                const before = win.frames;
                win.visible = true;
                win.requestActivate();
                if (win.frames === before) compare(gate.status, "open", "no frame after remapping");
                tryCompare(gate, "status", "cancel");
                verify(win.frames > before);
                verify(win.active && win.activeFocusItem === cancel);
                verify(findChild(gate.panel, "sessionConfirmBar").opacity > 0);
                keyClick(key);
                tryCompare(gate, "status", "closed");
                tryCompare(sheet, "page", "");
                win.visible = false;
                compare(scene.actions, []);
            }
            root.Window.window.requestActivate();
            tryVerify(() => root.Window.active);
        }
        function test_standalone_logout_requires_explicit_confirmation() {
            scene.standaloneMode = true;
            scene.sessionActions = ["logout"];
            activate("session_logout");
            compare(scene.actions.length, 0);
            verify(controls.logoutConfirmation);
            const confirmation = findChild(controls, "confirmStandaloneLogout");
            verify(confirmation && confirmation.visible);
            confirmation.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Space);
            tryCompare(scene, "actions", [{action:"session",value:"logout"}]);
            verify(!controls.logoutConfirmation);
        }
        function test_closed_confirmation_and_unavailable_idle_controls_wait_for_use() {
            scene.standaloneMode = true;
            scene.sessionActions = ["lock", "logout", "suspend"];
            const fresh = createTemporaryObject(freshControlsFactory, root);
            verify(!!fresh, "Component exists");
            compare(findChild(fresh, "cancelStandaloneLogout"), null);
            compare(findChild(fresh, "keepAwake-15"), null);
            scene.idleInhibit = idleLease;
            verify(fresh.focusControl("keepAwakeCurrent"));
            verify(findChild(fresh, "keepAwake-15").activeFocus);
            const logout = findChild(fresh, "session_logout");
            verify(!!logout, "Object exists");
            fresh.openSessionConfirmation("logout", true, logout);
            const cancel = findChild(fresh, "cancelStandaloneLogout");
            verify(!!cancel, "Object exists");
            verify(cancel.activeFocus);
            keyClick(Qt.Key_Space);
            tryCompare(logout, "activeFocus", true);
            verify(!cancel.enabled);
            fresh.openSessionConfirmation("suspend", true, findChild(fresh, "session_suspend"));
            compare(findChild(fresh, "cancelStandaloneSuspend"), cancel);
            verify(cancel.activeFocus);
            compare(scene.actions.length, 0);
        }
        function test_session_confirmations_take_keyboard_focus() {
            scene.standaloneMode = true;
            scene.sessionActions = ["logout", "suspend"];
            activate("session_logout");
            const cancelLogout = findChild(controls, "cancelStandaloneLogout");
            verify(cancelLogout.activeFocus, "logout confirmation focuses Cancel");
            keyClick(Qt.Key_Tab);
            verify(findChild(controls, "confirmStandaloneLogout").activeFocus);
            keyClick(Qt.Key_Backtab);
            keyClick(Qt.Key_Space);
            verify(!controls.logoutConfirmation);
            activate("session_suspend");
            const cancelSuspend = findChild(controls, "cancelStandaloneSuspend");
            verify(cancelSuspend.activeFocus, "suspend confirmation focuses Cancel");
            tryVerify(() => {
                const y = cancelSuspend.mapToItem(controls, 0, 0).y;
                return y >= 0 && y + cancelSuspend.height <= controls.height + 1;
            }, 1000, "the confirmation is scrolled into view");
            keyClick(Qt.Key_Space);
            verify(!controls.suspendConfirmation);
            compare(scene.actions.length, 0);
        }
        function test_screen_idle_request_is_independent_bounded_and_revocable() {
            scene.standaloneMode=true;
            scene.idleInhibit=idleLease;
            verify(!idleLease.startScreen(15));
            idleLease.screenAvailable=true;
            scene.screenIdleReady=true;
            activate("keepAwake-15");
            verify(idleLease.screenRequested);
            compare(idleLease.mode,"screen");
            verify(!idleLease.start(30));
            verify(!findChild(idleLease,"idleInhibitWorker").running);
            compare(idleLease.remainingMinutes,15);
            verify(findChild(controls,"keepAwakeStatus").text.includes("화면 유휴 억제"));
            idleLease.tickScreen(idleLease.screenDeadline-60001);
            compare(idleLease.remainingMinutes,2);
            idleLease.tickScreen(idleLease.screenDeadline-60000);
            compare(idleLease.remainingMinutes,1);
            verify(findChild(controls,"keepAwakeStatus").text.includes("약 1분 남음"));
            const previousTick=idleLease.lastScreenTick;
            idleLease.tickScreen(previousTick-120000);
            compare(idleLease.remainingMinutes,1,"invalid backward elapsed sample preserves remaining time");
            idleLease.tickScreen(idleLease.screenDeadline);
            verify(!idleLease.screenRequested);
            compare(idleLease.phase,"idle");
            compare(idleLease.remainingMinutes,0);
            verify(idleLease.startScreen(30));
            idleLease.screenAvailable=false;
            compare(idleLease.phase,"idle");
            idleLease.screenAvailable=true;
            verify(!idleLease.screenRequested,"no replay after recovery");
            verify(idleLease.startScreen(60));
            activate("keepAwakeOff");
            verify(!idleLease.screenRequested);
        }
        function test_keep_awake_revokes_on_session_change_and_never_replays() {
            scene.standaloneMode=true;
            scene.idleInhibit=idleLease;
            idleLease.screenAvailable=true;
            scene.screenIdleReady=true;
            verify(idleLease.startScreen(15));
            idleLease.sessionAllowed=false;
            verify(!idleLease.screenRequested);
            compare(idleLease.phase,"idle");
            verify(!controls.startKeepAwake(30));
            verify(!findChild(controls,"keepAwake-30").enabled);
            idleLease.sessionAllowed=true;
            verify(!idleLease.screenRequested);
            verify(idleLease.start(15));
            const worker=findChild(idleLease,"idleInhibitWorker");
            idleLease.sessionAllowed=false;
            compare(idleLease.phase,"stopping");
            verify(worker.sentSignals.includes(15));
            worker.stdout.read(JSON.stringify({version:1,kind:"idle-inhibit",state:"active",minutes:15}));
            compare(idleLease.phase,"stopping");
            worker.running=false;
            tryCompare(idleLease,"phase","idle");
            idleLease.sessionAllowed=true;
            verify(!idleLease.busy);
            verify(!worker.running);
        }
        function test_idle_inhibit_pre_pid_revocation_never_signals_process_group() {
            const worker=findChild(idleLease,"idleInhibitWorker");
            worker.pidReady=false;
            const before=worker.sentSignals.length;
            verify(idleLease.start(15));
            compare(worker.processId,0);
            idleLease.sessionAllowed=false;
            compare(worker.sentSignals.length,before);
            verify(!worker.running);
            tryCompare(idleLease,"phase","idle");
            idleLease.sessionAllowed=true;
            worker.pidReady=true;
            verify(idleLease.start(15));
            compare(worker.processId,1234);
            idleLease.sessionAllowed=false;
            compare(worker.sentSignals.length,before+1);
            compare(worker.sentSignals.slice(-1)[0],15);
            compare(idleLease.phase,"stopping");
            worker.running=false;
            tryCompare(idleLease,"phase","idle");
        }
        function test_idle_inhibit_revocation_during_start_reasserts_stop() {
            const worker=findChild(idleLease,"idleInhibitWorker");
            verify(idleLease.start(15));
            idleLease.sessionAllowed=false;
            compare(idleLease.phase,"stopping");
            const watchdog=findChild(idleLease,"idleInhibitShutdown");
            const count=worker.sentSignals.length;
            watchdog.stop();
            worker.started();
            compare(worker.sentSignals.length,count+1);
            compare(worker.sentSignals.slice(-1)[0],15);
            verify(watchdog.running);
            worker.stdout.read(JSON.stringify({version:1,kind:"idle-inhibit",state:"active",minutes:15}));
            compare(idleLease.phase,"stopping");
            worker.running=false;
            tryCompare(idleLease,"phase","idle");
            verify(idleLease.message.endsWith("해제했습니다."));
            idleLease.sessionAllowed=true;
            verify(idleLease.start(15));
            worker.running=false;
            idleLease.sessionAllowed=false;
            compare(idleLease.phase,"idle");
            verify(idleLease.message.endsWith("해제했습니다."));
        }
        function test_idle_inhibit_is_shared_bounded_and_requires_active_ack() {
            scene.standaloneMode=true;
            scene.idleInhibit=idleLease;
            const worker=findChild(idleLease,"idleInhibitWorker");
            verify(!idleLease.start(61));
            activate("keepAwake-15");
            compare(worker.command,["fixture-daemon","--idle-inhibit","15"]);
            compare(idleLease.phase,"starting");
            verify(!idleLease.start(30));
            worker.stdout.read(JSON.stringify({version:1,kind:"idle-inhibit",state:"active",minutes:30}));
            compare(idleLease.phase,"starting");
            worker.stdout.read(JSON.stringify({version:1,kind:"idle-inhibit",state:"active",minutes:15}));
            compare(idleLease.phase,"active");
            compare(idleLease.remainingMinutes,15);
            verify(findChild(controls,"keepAwakeStatus").text.includes("시스템 유휴 억제"));
            idleLease.tickSystem(idleLease.systemDeadline-60000);
            compare(idleLease.remainingMinutes,1);
            idleLease.tickSystem(idleLease.lastSystemTick-120000);
            compare(idleLease.remainingMinutes,1);
            idleLease.tickSystem(idleLease.systemDeadline);
            compare(idleLease.remainingMinutes,0);
            compare(idleLease.phase,"active","local estimate cannot assert the helper released its FD");
            verify(findChild(controls,"keepAwakeStatus").text.includes("해제 확인 중"));
            verify(worker.running);
            activate("keepAwakeOff");
            compare(idleLease.phase,"stopping");
            verify(worker.sentSignals.includes(15));
            const watchdog=findChild(idleLease,"idleInhibitShutdown");
            verify(watchdog.running);
            watchdog.triggered();
            verify(worker.sentSignals.includes(9));
            worker.stdout.read(JSON.stringify({version:1,kind:"idle-inhibit",state:"active",minutes:15}));
            compare(idleLease.phase,"stopping");
            worker.running=false;
            tryCompare(idleLease,"phase","idle");
            verify(!worker.running);
            activate("keepAwake-30");
            worker.stdout.read(JSON.stringify({version:1,kind:"idle-inhibit",state:"unavailable"}));
            worker.running=false;
            tryCompare(idleLease,"phase","idle");
            verify(idleLease.message.includes("사용할 수 없습니다"));
        }
        function test_battery_information_uses_shared_reading_and_hides_unknown_time() {
            controls.width = 240;
            verify(!controls.infoExpanded);
            const power = findChild(controls, "powerAndAwake");
            const group = findChild(controls,"batteryInfoGroup");
            const status = findChild(controls,"batteryInfoStatus");
            const estimate = findChild(controls,"batteryInfoEstimate");
            verify(!group.visible);
            scene.batteryState = {reading:{present:true,plugged:false,percent:50,state:"discharging",remainingSeconds:3661}};
            verify(group.visible);
            verify(power.visible);
            verify(!controls.infoExpanded, "battery needs no disclosure");
            compare(status.text,"50% · 배터리 사용");
            compare(estimate.text,"약 1시간 2분 사용 가능");
            verify(estimate.visible);
            verify(controls.focusControl("batteryInfoStatus"));
            verify(status.activeFocus);
            verify(!status.activeFocusOnTab);
            verify(findChild(status, "batteryInfoFocusRing").visible);
            verify(!controls.infoExpanded);
            scene.batteryState = {reading:{present:true,plugged:false,percent:80,state:"discharging",remainingSeconds:180}};
            compare(status.color, config.berry);
            compare(estimate.text, "약 3분 사용 가능");
            scene.batteryState = {reading:{present:true,plugged:true,percent:51,state:"charging",remainingSeconds:60}};
            compare(status.text,"51% · 충전 중");
            compare(estimate.text,"완충까지 약 1분");
            scene.batteryState = {reading:{present:true,plugged:true,percent:100,state:"full"}};
            compare(status.text,"100% · 충전 완료");
            verify(!estimate.visible);
            scene.batteryState = {reading:{present:true,plugged:false,percent:5,state:"discharging",remainingSeconds:0}};
            compare(status.color, config.berry);
            verify(!estimate.visible);
            scene.batteryState = {reading:{present:true,plugged:false,percent:101}};
            verify(!group.visible);
            scene.batteryState = {reading:null};
            verify(!group.visible);
            verify(!controls.infoExpanded);
            scene.device = {powerProfile:"balanced",powerProfiles:["power-saver","balanced","performance"]};
            verify(power.visible);
            verify(!group.visible, "desktops still have their available power controls");
            const track = findChild(controls, "powerModeControl");
            const modeRow = findChild(controls, "powerModeRow");
            tryCompare(modeRow, "columns", 1);
            tryVerify(() => track.width >= 3 * 48 && track.mapToItem(controls, track.width, 0).x <= controls.width);
            controls.width = 420;
            tryCompare(modeRow, "columns", 2);
        }
        function test_home_storage_is_on_demand_and_clears_late_results() {
            controls.width = 240;
            controls.height = 320;
            const request = findChild(controls, "storageRequest");
            verify(findChild(controls, "deviceInfoToggle").visible);
            verify(!findChild(controls, "homeStorageRefresh")?.visible);
            verify(!request.running);
            activate("deviceInfoToggle");
            tryVerify(() => findChild(controls, "homeStorageRefresh")?.visible === true);
            const refresh = button("homeStorageRefresh");
            const capacity = findChild(controls, "homeStorageCapacity");
            const message = findChild(controls, "homeStorageMessage");
            verify(!request.running, "opening the section does not probe");
            activate("homeStorageRefresh");
            verify(request.running);
            verify(!refresh.enabled);
            compare(findChild(request, "bridgeWorker").command.slice(-1), ["storage"]);
            finishRequest(request, {total:100000000000,available:0});
            compare(capacity.text, "0 B 사용 가능 / 전체 100.0 GB");
            verify(capacity.visible);
            const track = findChild(controls, "homeStorageTrack");
            const percent = findChild(controls, "homeStoragePercent");
            verify(track.visible && percent.visible);
            verify(percent.text.includes("0%"));
            tryVerify(() => findChild(controls,"homeStorageUnavailableFill").width > 0);
            verify(message.text.includes("1 GB 미만"));
            verify(refresh.width >= 48 && refresh.height >= 48);
            tryVerify(() => refresh.mapToItem(controls, refresh.width, 0).x <= controls.width);
            activate("homeStorageRefresh");
            finishRequest(request, {total:10,available:11});
            verify(!capacity.visible);
            verify(!track.visible && !percent.visible);
            verify(message.text.includes("확인하지 못했습니다"));
            activate("homeStorageRefresh");
            controls.infoExpanded = false;
            controls.infoExpanded = true;
            finishRequest(request, {total:10000000000,available:5000000000});
            verify(!capacity.visible, "a previous disclosure's late reply is ignored");
            activate("homeStorageRefresh");
            finishRequest(request, {total:10000000000,available:5000000000});
            compare(capacity.text, "5.0 GB 사용 가능 / 전체 10.0 GB");
            verify(percent.text.includes("50.0%"));
            compare(message.text, "");
            activate("homeStorageRefresh");
            finishRequest(request,{total:1000000000000,available:50000000000});
            verify(message.text.includes("5% 이하"));
            controls.infoExpanded = false;
            verify(!capacity.visible);
            compare(controls.storageSpace, null);
        }
        function answerPrinters(request, value) {
            const worker = findChild(request, "bridgeWorker");
            worker.stdout.text = JSON.stringify({ok:true, value:value});
            worker.stdout.streamFinished();
            worker.running = false;
            worker.exited(0,0);
            wait(50);
        }
        function test_printer_card_follows_cups_tools() {
            scene.standaloneMode = true;
            activate("deviceInfoToggle");
            const card = findChild(controls, "printerCard");
            const request = findChild(card, "printerRequest");
            const toggle = findChild(controls, "printersToggle");
            const missing = {available:false, canCancel:false, managerApp:false};
            tryVerify(() => request.running);
            // A probe queued by an earlier visit is answered first.
            for (let i = 0; i < 4 && request.running; ++i) {
                compare(findChild(request, "bridgeWorker").command.slice(-2), ["printers", "tools"]);
                answerPrinters(request, missing);
            }
            verify(!request.running && !card.available);
            verify(!toggle.visible, "hidden without lpstat");
            controls.infoExpanded = false;
            activate("deviceInfoToggle");
            tryVerify(() => request.running);
            answerPrinters(request, {available:true, canCancel:true, managerApp:false});
            tryVerify(() => toggle.visible);
            verify(!request.running, "the queues are read only once the card is opened");
            activate("printersToggle");
            verify(controls.printersExpanded);
            tryVerify(() => request.running);
            compare(findChild(request, "bridgeWorker").command.slice(-2), ["printers", "list"]);
            controls.infoExpanded = false;
            verify(!controls.printersExpanded && !card.requested);
            answerPrinters(request, {scheduler:"stopped", printers:[], printersTruncated:false, skippedPrinters:0,
                jobs:[], jobsTruncated:false, otherJobs:0, canCancel:true});
            verify(card.list === null, "a closed card keeps no list");
        }
        function test_external_storage_mount_is_explicit_and_verified() {
            scene.standaloneMode = true;
            controls.width = 240;
            controls.height = 320;
            activate("deviceInfoToggle");
            const request = findChild(controls,"externalStorageRequest");
            const worker = findChild(request,"bridgeWorker");
            const token = "b".repeat(64);
            const row = {device:"sdb1",label:"USB",mounted:false,url:"",mountToken:token};
            const listing = {rows:[row],truncated:false};
            activate("externalStorageRefresh");
            finishRequest(request,listing);
            const mount = findChild(controls,"externalStorageMount-0");
            verify(mount.visible && mount.width>=48 && mount.height>=48);
            verify(!request.running);
            controls.mountExternalStorage(Object.assign({}, row, {mountToken: "a".repeat(64)}));
            verify(!request.running);
            activate("externalStorageMount-0");
            compare(worker.command.slice(-3),["mount-external-storage","sdb1",token]);
            verify(request.running && !mount.enabled);
            const mounted = {rows:[{device:"sdb1",label:"USB",mounted:true,
                url:"file:///run/media/test/USB",openToken:"d".repeat(64),unmountToken:"c".repeat(64)}],truncated:false};
            finishRequest(request,mounted);
            verify(controls.externalStorageMessage.includes("연결을 확인"));
            verify(findChild(controls,"externalStorageOpen-0").visible);
            verify(!findChild(controls,"externalStorageMount-0").visible);
            activate("externalStorageRefresh");
            finishRequest(request,listing);
            activate("externalStorageMount-0");
            finishRequest(request,listing);
            compare(controls.externalStorage,null);
            verify(controls.externalStorageMessage.includes("확인하지 못했습니다"));
            activate("externalStorageRefresh");
            finishRequest(request,listing);
            activate("externalStorageMount-0");
            controls.infoExpanded=false;
            finishRequest(request,mounted);
            compare(controls.externalStorage,null);
        }
        function test_external_storage_unmount_requires_explicit_confirmation() {
            scene.standaloneMode = true;
            controls.width = 240;
            controls.height = 320;
            activate("deviceInfoToggle");
            const request = findChild(controls,"externalStorageRequest");
            const worker = findChild(request,"bridgeWorker");
            const token = "a".repeat(64);
            const row = {device:"sdb1",label:"USB",mounted:true,url:"file:///run/media/test/USB",unmountToken:token};
            const listing = {rows:[row],truncated:false};
            activate("externalStorageRefresh");
            finishRequest(request,listing);
            activate("externalStorageUnmount-0");
            verify(!request.running);
            compare(controls.externalUnmountToken,token);
            activate("externalStorageCancel-0");
            compare(controls.externalUnmountToken,"");
            verify(!request.running);
            activate("externalStorageUnmount-0");
            controls.infoExpanded = false;
            compare(controls.externalUnmountToken,"");
            controls.infoExpanded = true;
            activate("externalStorageRefresh");
            finishRequest(request,listing);
            activate("externalStorageUnmount-0");
            activate("externalStorageConfirm-0");
            compare(worker.command.slice(-3),["unmount-external-storage","sdb1",token]);
            verify(request.running);
            finishRequest(request,{rows:[{device:"sdb1",label:"USB",mounted:false,url:""}],truncated:false});
            compare(findChild(controls,"externalStorageState-0").text,"마운트되지 않음");
            verify(controls.externalStorageMessage.includes("마운트 해제를 확인"));
            verify(!findChild(controls,"externalStorageUnmount-0").visible);
            activate("externalStorageRefresh");
            finishRequest(request,listing);
            activate("externalStorageUnmount-0");
            activate("externalStorageConfirm-0");
            finishRequest(request,{rows:[],truncated:false});
            compare(controls.externalStorage,null);
            verify(controls.externalStorageMessage.includes("확인하지 못했습니다"));
            controls.infoExpanded = false;
        }
        function test_encrypted_storage_unlocks_in_its_own_form_and_power_off_needs_confirmation() {
            scene.standaloneMode = true;
            controls.width = 240;
            controls.height = 320;
            activate("deviceInfoToggle");
            const request = findChild(controls,"externalStorageRequest");
            const worker = findChild(request,"bridgeWorker");
            const power = "4".repeat(64);
            const locked = {device:"sdc1",label:"sdc1",mounted:false,url:"",encrypted:true,encryption:"luks",locked:true,
                driveKey:"e".repeat(64),canPowerOff:true,readyToRemove:true,unlockToken:"1".repeat(64),powerOffToken:power};
            activate("externalStorageRefresh");
            finishRequest(request,{rows:[locked],truncated:false});
            compare(findChild(controls,"externalStorageState-0").text,"암호화됨 · 잠김");
            verify(!findChild(controls,"externalStorageMount-0").visible);
            activate("externalStorageUnlock-0");
            const form = findChild(controls,"externalStorageUnlockForm");
            verify(form.visible);
            tryVerify(() => findChild(form,"externalUnlockPassphrase").activeFocus);
            // The passphrase goes only to the form's own helper, never this panel's request.
            verify(!request.running);
            keyClick(Qt.Key_Escape);
            verify(!form.visible);
            verify(controls.infoExpanded, "Escape closes the form, not the panel");
            // Power off is offered once nothing of the drive is in use, and only a
            // confirmed reply says that it may be unplugged.
            activate("externalStoragePowerOff-0");
            compare(worker.command.slice(-3),["power-off-external-storage","sdc1",power]);
            verify(controls.externalStorageMessage.indexOf("뽑아도") < 0);
            finishRequest(request,{rows:[],truncated:false});
            verify(controls.externalStorageMessage.indexOf("뽑아도") < 0, "an unconfirmed reply promises nothing");
            compare(controls.externalStorage,null);
            activate("externalStorageRefresh");
            finishRequest(request,{rows:[locked],truncated:false});
            activate("externalStoragePowerOff-0");
            finishRequest(request,{rows:[],truncated:false,poweredOff:true});
            compare(controls.externalStorageMessage,"이제 뽑아도 됩니다.");
            controls.infoExpanded = false;
        }
        function test_storage_breakdown_is_explicit_bounded_and_discards_late_results() {
            controls.width = 260;
            controls.height = 380;
            const request = findChild(controls,"storageBreakdownRequest");
            verify(!request.running);
            activate("deviceInfoToggle");
            verify(!request.running);
            const button = findChild(controls,"homeStorageBreakdownRefresh");
            verify(button !== null && button.visible);
            verify(button.width >= 48 && button.height >= 48);
            activate("homeStorageBreakdownRefresh");
            compare(findChild(request,"bridgeWorker").command.slice(-1),["storage-breakdown"]);
            verify(!button.enabled);
            const result = {rows:[{kind:"folder",name:"Work",bytes:3000000000}],partial:true,scanned:42};
            finishRequest(request,result);
            tryVerify(()=>findChild(controls,"homeStorageBreakdownRow-0") !== null);
            verify(findChild(controls,"homeStorageBreakdownMessage").text.includes("일부"));
            activate("homeStorageBreakdownRefresh");
            controls.infoExpanded = false;
            controls.infoExpanded = true;
            finishRequest(request,result);
            compare(controls.storageBreakdown,null);
            compare(controls.breakdownMessage,"");
            activate("homeStorageBreakdownRefresh");
            finishRequest(request,{rows:[{kind:"folder",name:"bad",bytes:-1}],partial:false,scanned:1});
            compare(controls.storageBreakdown,null);
            verify(controls.breakdownMessage.includes("확인하지 못했습니다"));
        }
        function test_storage_group_open_is_explicit_and_rejects_stale_targets() {
            controls.width=260;
            controls.height=380;
            activate("deviceInfoToggle");
            const list=findChild(controls,"storageBreakdownRequest");
            const opener=findChild(controls,"storageGroupRequest");
            const row={kind:"folder",name:"작업 #1",bytes:4096,openToken:"a".repeat(64)};
            activate("homeStorageBreakdownRefresh");
            finishRequest(list,{rows:[row],partial:false,scanned:2});
            const button=findChild(controls,"homeStorageGroupOpen-0");
            tryVerify(()=>button.visible && button.width>=48 && button.height>=48);
            verify(!opener.running);
            verify(!controls.openStorageGroup(Object.assign({},row,{openToken:"b".repeat(64)})));
            activate("homeStorageGroupOpen-0");
            compare(findChild(opener,"bridgeWorker").command.slice(-4),["open-storage-group","folder",row.name,row.openToken]);
            verify(!findChild(controls,"homeStorageBreakdownRefresh").enabled);
            finishRequest(opener,{requested:true});
            verify(controls.breakdownMessage.includes("전달했습니다"));
            activate("homeStorageGroupOpen-0");
            controls.infoExpanded=false;
            controls.infoExpanded=true;
            finishRequest(opener,{requested:true});
            compare(controls.breakdownMessage,"");
            compare(controls.storageBreakdown,null);
            verify(!controls.openStorageGroup(row));
        }
        function test_external_storage_is_read_only_and_rejects_late_replies() {
            controls.width = 240;
            controls.height = 320;
            const request = findChild(controls,"externalStorageRequest");
            // Real bridge replies come back on a later event-loop turn.
            // Do not remove the focused device delegate inside the same key
            // dispatch that launched its request.
            function reply(value, failed = false) {
                const worker = findChild(request, "bridgeWorker");
                verify(worker.running);
                Qt.callLater(() => {
                    worker.stdout.text = JSON.stringify(failed ? value : {ok: true, value: value});
                    worker.stdout.streamFinished();
                    worker.running = false;
                    worker.exited(failed ? 1 : 0, 0);
                });
                tryVerify(() => !request.running);
            }
            verify(findChild(controls,"deviceInfoToggle").visible);
            verify(!findChild(controls,"externalStorageRefresh")?.visible);
            verify(!request.running);
            activate("deviceInfoToggle");
            tryVerify(() => findChild(controls,"externalStorageRefresh")?.visible === true);
            const refresh = button("externalStorageRefresh");
            verify(!request.running);
            activate("externalStorageRefresh");
            compare(findChild(request,"bridgeWorker").command.slice(-1),["external-storage"]);
            verify(!refresh.enabled);
            const value = {rows:[
                {device:"sdb1",label:"USB <b>fixture</b>",mounted:true,url:"file:///run/media/test/USB",openToken:"a".repeat(64)},
                {device:"sdb2",label:"Other",mounted:false,url:""}],truncated:false};
            reply(value);
            compare(controls.externalStorage.rows.length,2);
            compare(findChild(controls,"externalStorageLabel-0").text,"USB <b>fixture</b> · sdb1");
            compare(findChild(controls,"externalStorageState-0").text,"마운트됨");
            compare(findChild(controls,"externalStorageState-1").text,"마운트되지 않음");
            verify(!findChild(controls,"externalStorageOpen-1").visible);
            verify(refresh.width >= 48 && refresh.height >= 48);
            // Opening goes through the bridge, which re-checks the mount and
            // hands it to the file manager; the shell never opens the URL itself.
            controls.openExternalStorage(Object.assign({},value.rows[0],{openToken:"b".repeat(64)}));
            verify(!request.running);
            activate("externalStorageOpen-0");
            compare(findChild(request,"bridgeWorker").command.slice(-3),["open-external-storage","sdb1","a".repeat(64)]);
            verify(!findChild(controls,"externalStorageManager").enabled);
            reply({requested:true});
            compare(controls.externalStorage.rows.length,2);
            compare(controls.externalStorageMessage,"");
            activate("externalStorageOpen-0");
            reply({ok:false,error:"storage-changed",message:"x"}, true);
            compare(controls.externalStorage,null);
            verify(controls.externalStorageMessage.includes("상태가 바뀌었습니다"));
            activate("externalStorageManager");
            compare(findChild(request,"bridgeWorker").command.slice(-1),["open-file-manager"]);
            reply({requested:true});
            compare(controls.externalStorageMessage,"");
            activate("externalStorageRefresh");
            controls.infoExpanded = false;
            controls.infoExpanded = true;
            reply(value);
            compare(controls.externalStorage,null);
            activate("externalStorageRefresh");
            reply({rows:[{device:"sdb1",label:"bad",mounted:true,url:"https://example.com"}],truncated:false});
            compare(controls.externalStorage,null);
            verify(controls.externalStorageMessage.includes("확인하지 못했습니다"));
            controls.infoExpanded = false;
            compare(scene.actions.length,0);
        }
        // LazyReveal creates these objects on demand. An isolated test has
        // no earlier cases to build the page; acquire references after open.
        function loadedDisclosure(cardName, requestName) {
            tryVerify(() => findChild(controls, cardName) !== null);
            const card = findChild(controls, cardName);
            const request = findChild(card, requestName);
            verify(request !== null, requestName + " exists after opening");
            const worker = findChild(request, "bridgeWorker");
            verify(worker !== null, "bridge worker exists after opening");
            return {card: card, request: request, worker: worker};
        }
        function test_startup_apps_explicit_add_remove_and_stale_reply() {
            const a = {id:"a.desktop",label:"A"};
            const b = {id:"b.desktop",label:"B"};
            verify(!controls.focusControl("startupAppsToggle"));
            scene.standaloneMode = true;
            scene.startupAppsAvailable = true;
            verify(controls.focusControl("startupAppsToggle"));
            verify(controls.infoExpanded);
            verify(!controls.startupAppsExpanded);
            const dormant = findChild(controls, "startupAppsRequest");
            verify(dormant === null || !dormant.running, "settings focus never loads or changes the list");
            activate("startupAppsToggle");
            const {card, request, worker} = loadedDisclosure("startupAppsCard", "startupAppsRequest");
            tryVerify(() => request.running);
            compare(worker.command.slice(-1), ["startup-apps"]);
            finishRequest(request, {selected:[],apps:[a,b],truncated:false});
            verify(!button("startupAppAdd").enabled);
            card.choice = a.id;
            verify(!request.running);
            activate("startupAppAdd");
            compare(worker.command.slice(-4), ["startup-apps","add",a.id,"[]"]);
            verify(!button("startupAppAdd").enabled);
            const selected = [{id:a.id,label:a.label,available:true}];
            finishRequest(request, {selected:selected,apps:[b],truncated:false});
            compare(card.snapshot.selected[0].id,a.id);
            verify(card.message.includes("다음 로그인"));
            activate("startupRemove_a.desktop");
            compare(worker.command.slice(-4), ["startup-apps","remove",a.id,JSON.stringify([a.id])]);
            finishRequest(request, {selected:[],apps:[a,b],truncated:false});
            compare(card.snapshot.selected.length,0);
            activate("startupAppsRefresh");
            controls.startupAppsExpanded = false;
            controls.startupAppsExpanded = true;
            worker.stdout.text = JSON.stringify({ok:true,value:{selected:selected,apps:[b],truncated:false}});
            worker.stdout.streamFinished();
            worker.running = false;
            worker.exited(0,0);
            tryVerify(() => request.running && request.generation === card.generation);
            compare(card.snapshot,null);
            finishRequest(request,{selected:[],apps:[a,a],truncated:false});
            compare(card.snapshot,null,"duplicate app IDs cannot be used");
            controls.startupAppsExpanded = false;
        }
        function test_default_apps_requires_explicit_selection_and_confirmed_result() {
            const a = {id:"browser.a.desktop",label:"A"};
            const b = {id:"browser.b.desktop",label:"B"};
            const mime = "x-scheme-handler/https";
            verify(!findChild(controls, "defaultAppsToggle").visible);
            scene.standaloneMode = true;
            verify(controls.focusControl("defaultAppsToggle"));
            verify(!controls.defaultAppsExpanded);
            const dormant = findChild(controls, "defaultAppsRequest");
            verify(dormant === null || !dormant.running, "search focus does not read or change the setting");
            activate("defaultAppsToggle");
            const {card, request, worker} = loadedDisclosure("defaultAppsCard", "defaultAppsRequest");
            tryVerify(() => request.running);
            verify(!card.types.some(row => row.id === "web" || row.id === "image"), "no group writes on the Python bridge");
            compare(worker.command.slice(-2), ["default-app", mime]);
            finishRequest(request, {mime:mime,current:a,apps:[a,b]});
            verify(!button("defaultAppApply").enabled);
            card.chosen = b.id;
            verify(!request.running, "choosing an app does not write");
            activate("defaultAppApply");
            compare(worker.command.slice(-4), ["set-default-app", mime, b.id, a.id]);
            verify(!button("defaultAppApply").enabled);
            finishRequest(request, {mime:mime,current:b,apps:[a,b]});
            compare(card.snapshot.current.id,b.id);
            compare(card.chosen,"");
            verify(card.message.includes("변경했습니다"));
            card.chosen = a.id;
            activate("defaultAppApply");
            finishRequest(request, {mime:mime,current:b,apps:[a,b]});
            compare(card.snapshot,null,"a different observed default is not success");
            activate("defaultAppRefresh");
            controls.defaultAppsExpanded = false;
            controls.defaultAppsExpanded = true;
            worker.stdout.text = JSON.stringify({ok:true,value:{mime:mime,current:b,apps:[a,b]}});
            worker.stdout.streamFinished();
            worker.running = false;
            worker.exited(0,0);
            tryVerify(() => request.running && request.generation === card.generation);
            compare(card.snapshot,null, "the previous opening's response is ignored");
            finishRequest(request, {mime:mime,current:b,apps:[a,b]});
            card.selectType("application/pdf");
            compare(worker.command.slice(-2), ["default-app", "application/pdf"]);
            finishRequest(request, {mime:"application/pdf",current:null,apps:[a,a]});
            compare(card.snapshot,null,"duplicate ids are not accepted");
            controls.defaultAppsExpanded = false;
        }
        function fileBackupPage(width) {
            Quickshell.testDaemon = "fixture-daemon";
            const sheet = controlPage(true, width);
            const get = name => findChild(sheet, "fileBackup" + name);
            verify(sheet.focusControl("fileBackupToggle"));
            verify(!sheet.fileBackupExpanded && !get("Request")?.running);
            keyClick(Qt.Key_Return);
            tryVerify(() => !!get("Request"));
            return {sheet, get};
        }
        function openFileBackup(width) {
            const {sheet, get} = fileBackupPage(width);
            tryVerify(() => get("Request").running);
            const request = get("Request");
            const worker = findChild(request, "bridgeWorker");
            compare(worker.command, ["fixture-daemon", "--helper", "file-backup-status"]);
            return {sheet, get, request, worker};
        }
        function backupStatus(state, result) {
            return {configured: true, schedule: "daily", lastResult: result,
                historyScope: result === null ? "none" : result === "unknown" ? "unknown" : "current",
                lastSuccess: "2024-05-16T14:00:00Z",
                timer: {state: state, nextTrigger: state === "scheduled" ? "2098-06-18T13:00:00Z" : null}};
        }
        function test_file_backup_history_requires_current_settings_data() {
            return [{tag:"older helper"}, {tag:"prior settings", scope:"prior"},
                    {tag:"empty scope with time", scope:"none"}, {tag:"unrecognized scope", scope:"other"},
                    {tag:"not configured", scope:"current", configured:false}];
        }
        function test_file_backup_history_requires_current_settings(data) {
            const {get, request} = openFileBackup(320);
            // Even a well-formed receipt from an old helper, or one with
            // contradictory scope, cannot prove that today's roots were copied.
            const reply = backupStatus("scheduled", "partial");
            if (data.scope) reply.historyScope = data.scope;
            else delete reply.historyScope;
            reply.configured = data.configured !== false;
            finishRequest(request, reply);
            compare(get("NextTrigger").visible, reply.configured);
            verify(get("LastSuccess").text.includes("확인 불가"));
            verify(!get("LastSuccess").Accessible.name.includes("2024"));
            verify(!get("LastResult").Accessible.name.includes("불완전"));
        }
        function test_file_backup_keyboard_and_readable_status_data() {
            return [{tag:"failure", result:"failure", warning:"실패"},
                    {tag:"partial", result:"partial", warning:"불완전"},
                    {tag:"prior", result:null, warning:"이전 기록"}];
        }
        function test_file_backup_keyboard_and_readable_status(data) {
            const {sheet, get, request, worker} = openFileBackup(240);
            sheet.height = 380;
            config.textScale = 1.3;
            const receipt = backupStatus("scheduled", data.result);
            if (data.tag === "prior") {
                receipt.historyScope = "prior";
                receipt.lastSuccess = null;
            }
            finishRequest(request, receipt);
            const refresh = get("Refresh");
            tryVerify(() => refresh.visible && refresh.enabled && refresh.width >= 48 && refresh.height >= 48);
            verify(get("State").text.includes("예약됨"));
            verify(get("NextTrigger").text.includes("2098"));
            verify(get("LastSuccess").text.includes(data.tag === "prior" ? "확인 불가" : "2024"));
            verify(get("LastResult").visible && get("LastResult").text.includes(data.warning),
                   "scheduled does not imply the last attempt succeeded");
            for (const name of ["State", "NextTrigger", "LastSuccess", "LastResult"]) {
                const label = get(name);
                verify(label.visible && label.text.length > 0, name);
                compare(label.Accessible.name, label.text);
                verify(!label.truncated && label.paintedHeight <= label.height + 1, name + " wraps at 130%");
                const x = label.mapToItem(sheet, 0, 0).x;
                verify(x >= -1 && x + label.paintedWidth <= sheet.width + 1, name + " fits on a narrow sheet");
            }
            verify(refresh.Accessible.name.includes("백업"));
            keyClick(Qt.Key_Tab);
            const scroll = findChild(sheet, "controlsScroller");
            tryVerify(() => {
                const y = refresh.mapToItem(scroll, 0, 0).y;
                return refresh.activeFocus && y >= -1 && y + refresh.height <= scroll.height + 1;
            }, 1000, "Tab reaches a fully visible refresh button");
            keyClick(Qt.Key_Return);
            tryVerify(() => request.running);
            compare(worker.command, ["fixture-daemon", "--helper", "file-backup-status"]);
            finishRequest(request, backupStatus("unknown", "success"));
            verify(get("State").text.includes("확인 불가"));
            verify(!get("NextTrigger").visible);
            verify(get("LastSuccess").text.includes("2024"));
            verify(!get("LastResult").visible && !get("LastResult").text);
            compare(scene.actions, []);
        }
        function test_file_backup_expiry_refreshes_once_data() {
            return [{tag:"next appointment", future:true}, {tag:"still overdue", future:false}];
        }
        function test_file_backup_expiry_refreshes_once(data) {
            const {get, request, worker} = openFileBackup(320);
            const serial = request.serial;
            const due = backupStatus("scheduled", "failure");
            due.timer.nextTrigger = new Date(Date.now() + 2000).toISOString().replace(/\.\d{3}Z$/, "Z");
            finishRequest(request, due);
            verify(get("NextTrigger").visible && get("LastResult").text.includes("실패"));
            tryVerify(() => request.running && request.serial === serial + 1, 5000,
                      "leaving the page open through the trigger must read the status once");
            verify(Date.now() >= Date.parse(due.timer.nextTrigger));
            compare(worker.command, ["fixture-daemon", "--helper", "file-backup-status"]);
            verify(!get("NextTrigger").visible && !get("Refresh").enabled);
            finishRequest(request, data.future ? backupStatus("scheduled", "failure") : due);
            compare(get("NextTrigger").visible, data.future);
            verify(get("State").text.includes(data.future ? "예약됨" : "확인 불가"));
            if (data.future) verify(get("NextTrigger").text.includes("2098"));
            verify(get("LastSuccess").text.includes("2024") && get("LastResult").text.includes("실패"),
                   "a trigger is not proof of a successful backup");
            compare(get("Expiry").running, data.future);
            verify(!request.running && get("Refresh").enabled);
            compare(request.serial, serial + 1, "a stale response must not spin up more queries");
            compare(scene.actions, []);
        }
        function test_file_backup_early_timer_and_hide_do_not_read() {
            const {sheet, get, request} = openFileBackup(320);
            const serial = request.serial;
            finishRequest(request, backupStatus("scheduled", "failure"));
            const expiry = get("Expiry");
            compare(expiry.interval, 2147483647);
            expiry.interval = 1; // Simulate the end of one clamped wait, still before the appointment.
            tryVerify(() => expiry.running && expiry.interval === 2147483647);
            verify(get("NextTrigger").visible);
            compare(request.serial, serial);
            sheet.visible = false;
            verify(!expiry.running && !request.running);
            compare(request.serial, serial);
            sheet.visible = true;
            verify(!sheet.fileBackupExpanded && sheet.focusControl("fileBackupToggle"));
            keyClick(Qt.Key_Return);
            tryVerify(() => get("Request")?.running);
            const reopened = get("Request");
            const openingSerial = reopened.serial;
            verify(!get("NextTrigger").visible, "do not briefly restore an old appointment on re-open");
            finishRequest(reopened, backupStatus("unknown", "missing"));
            verify(!get("Expiry").running && get("Refresh").enabled && !get("NextTrigger").visible);
            compare(reopened.serial, openingSerial);
            compare(scene.actions, []);
        }
        function test_file_backup_wall_deadline_data() {
            return [{tag:"minute"}, {tag:"reactivate"}, {tag:"wake"}];
        }
        function test_file_backup_wall_deadline(data) {
            const {get, request, worker} = openFileBackup(320);
            const serial = request.serial;
            const original = clock.date;
            const expiry = get("Expiry");
            const other = data.tag === "reactivate" ? createTemporaryObject(sheetWindow, null,
                {width:root.width, height:root.height, transientParent:null}) : null;
            try {
                if (data.tag === "reactivate") {
                    verify(!!other);
                    other.visible = true;
                    other.requestActivate();
                    tryVerify(() => other.active && !root.Window.active);
                }
                const due = backupStatus("scheduled", "failure");
                due.timer.nextTrigger = new Date(Date.now() + 2000).toISOString().replace(/\.\d{3}Z$/, "Z");
                finishRequest(request, due);
                verify(expiry.running && get("NextTrigger").visible);
                // Simulate elapsed wall time without touching system time or
                // waiting for a real suspend. No expiry callback can rescue us.
                expiry.interval = 2147483647;
                if (data.tag === "wake") {
                    scene.taskMonitor = {sessionLifecycle:{active:true, preparingForSleep:true, lockedHint:false}};
                    verify(!expiry.running);
                }
                tryVerify(() => Date.now() >= Date.parse(due.timer.nextTrigger), 5000);
                if (data.tag === "wake") {
                    clock.date = new Date();
                    scene.lockRouter = {lockState:"secure", pending:""};
                    scene.taskMonitor = {sessionLifecycle:{active:true, preparingForSleep:false, lockedHint:false}};
                    verify(!expiry.running && !get("Refresh").enabled);
                }
                verify(!request.running && request.serial === serial);
                if (other) root.Window.window.requestActivate();
                else if (data.tag === "wake") scene.lockRouter = null;
                else clock.date = new Date(2000, 0, 1); // A stale minute is a cue, not time authority.
                tryVerify(() => request.running && request.serial === serial + 1, 1000,
                          "overdue appointments need a new observation before the old timer fires");
                compare(worker.command, ["fixture-daemon", "--helper", "file-backup-status"]);
                verify(!get("NextTrigger").visible && !expiry.running && !get("Refresh").enabled);
                clock.date = new Date(2100, 0, 1);
                finishRequest(request, due);
                clock.date = original;
                wait(0);
                compare(request.serial, serial + 1, "neither a duplicate cue nor an overdue reply may cause a read loop");
                verify(get("State").text.includes("확인 불가") && !get("NextTrigger").visible && !expiry.running);
                verify(get("LastResult").text.includes("실패") && get("LastSuccess").text.includes("2024"));
                compare(scene.actions, []);
            } finally {
                scene.taskMonitor = null;
                scene.lockRouter = null;
                clock.date = original;
                if (other) {
                    other.visible = false;
                    root.Window.window.requestActivate();
                    tryVerify(() => root.Window.active);
                }
            }
        }
        function test_file_backup_recheck_guards() {
            const {sheet, get, request} = openFileBackup(320);
            const serial = request.serial;
            const original = clock.date;
            try {
                const future = backupStatus("scheduled", "missing");
                future.timer.nextTrigger = new Date(Date.now() + 60000).toISOString().replace(/\.\d{3}Z$/, "Z");
                finishRequest(request, future);
                const expiry = get("Expiry");
                expiry.interval = 2147483647;
                clock.date = new Date(2100, 0, 1);
                verify(expiry.running && expiry.interval <= 60000 && expiry.interval > 0,
                       "an early cue corrects the wait against current wall time, not a stale clock sample");
                scene.lockRouter = {lockState:"pending", pending:"lock"};
                verify(!expiry.running && !get("Refresh").enabled);
                for (const name of ["NextTrigger", "LastSuccess", "LastResult"]) {
                    verify(!get(name).visible);
                    compare(get(name).Accessible.name, "", name + " is not exposed while locked");
                }
                scene.lockRouter = null;
                verify(expiry.running && get("Refresh").enabled && get("NextTrigger").visible);
                compare(request.serial, serial, "do not poll the helper on wake before the deadline");
                sheet.enabled = false;
                clock.date = original;
                scene.taskMonitor = {sessionLifecycle:{active:false, preparingForSleep:false, lockedHint:false}};
                scene.taskMonitor = null;
                wait(0);
                verify(!request.running && !expiry.running);
                compare(request.serial, serial, "disabled controls must not query or rearm");
                compare(scene.actions, []);
            } finally {
                scene.taskMonitor = null;
                scene.lockRouter = null;
                clock.date = original;
            }
        }
        function test_file_backup_read_straddles_lock_data() {
            return [{tag:"reply while locked", late:false}, {tag:"reply after unlock", late:true}];
        }
        function test_file_backup_read_straddles_lock(data) {
            const {get, request, worker} = openFileBackup(320);
            const serial = request.serial;
            try {
                scene.taskMonitor = {sessionLifecycle:{active:true, preparingForSleep:false, lockedHint:true}};
                verify(!get("Refresh").enabled && !get("Expiry").running);
                if (data.late) scene.taskMonitor = null;
                worker.stdout.text = JSON.stringify({ok:true, value:backupStatus("scheduled", "success")});
                worker.stdout.streamFinished();
                worker.running = false;
                worker.exited(0, 0);
                if (!data.late) {
                    wait(0);
                    compare(request.serial, serial, "do not replace the obsolete request while locked");
                    verify(!request.running && !get("NextTrigger").visible && !get("Expiry").running);
                    scene.taskMonitor = null;
                }
                tryVerify(() => request.running && request.serial === serial + 1);
                verify(!get("NextTrigger").visible && !get("Expiry").running);
                compare(worker.command, ["fixture-daemon", "--helper", "file-backup-status"]);
                finishRequest(request, backupStatus("disabled", "missing"));
                verify(get("State").text.includes("예약 꺼짐") && get("LastResult").text.includes("찾지 못했습니다"));
                compare(request.serial, serial + 1);
                compare(scene.actions, []);
            } finally {
                scene.taskMonitor = null;
            }
        }
        function test_file_backup_open_while_asleep() {
            scene.taskMonitor = {sessionLifecycle:{active:false, preparingForSleep:true, lockedHint:false}};
            try {
                const {get} = fileBackupPage(320);
                const request = get("Request");
                wait(0);
                compare(request.serial, 0);
                verify(!get("Refresh").enabled && get("State").text.includes("일시 중지"));
                scene.taskMonitor = {sessionLifecycle:{active:false, preparingForSleep:false, lockedHint:false}};
                compare(request.serial, 0, "still inactive after waking");
                scene.taskMonitor = {sessionLifecycle:{active:true, preparingForSleep:false, lockedHint:false}};
                tryVerify(() => request.running && request.serial === 1);
                compare(findChild(request, "bridgeWorker").command, ["fixture-daemon", "--helper", "file-backup-status"]);
                finishRequest(request, backupStatus("scheduled", "missing"));
                verify(get("Expiry").running && get("NextTrigger").visible);
                compare(scene.actions, []);
            } finally {
                scene.taskMonitor = null;
            }
        }
        function test_file_backup_two_resumes() {
            const {get, request, worker} = openFileBackup(320);
            const serial = request.serial;
            function resume() {
                scene.lockRouter = {lockState:"secure", pending:""};
                scene.lockRouter = null;
            }
            function completeNow(state) {
                verify(worker.running);
                worker.stdout.text = JSON.stringify({ok:true, value:backupStatus(state, "failure")});
                worker.stdout.streamFinished();
                worker.running = false;
                worker.exited(0, 0);
                // Deliver both completions before the first deferred retry.
                request.complete(worker.ticket, 0, 0);
            }
            resume();
            completeNow("scheduled");
            resume();
            compare(request.serial, serial + 1);
            completeNow("disabled");
            wait(0);
            compare(request.serial, serial + 1, "an obsolete retry must not launch a third read");
            verify(!request.running && !get("Expiry").running && !get("NextTrigger").visible);
            verify(get("State").text.includes("예약 꺼짐"));
            compare(scene.actions, []);
        }
        function test_file_backup_history_and_timer_are_independent_data() {
            return [
                {tag:"manual", state:"manual", expected:"수동 백업", last:null},
                {tag:"stale service", state:"service-mismatch", expected:"재설치 필요", last:"missing"},
                {tag:"no history", state:"unknown", expected:"확인 불가", last:null},
                {tag:"unreadable history", state:"scheduled", expected:"예약됨", last:"unknown"}
            ];
        }
        function test_file_backup_history_and_timer_are_independent(data) {
            const {get, request} = openFileBackup(320);
            const reply = backupStatus(data.state, data.last);
            reply.lastSuccess = null;
            if (data.state === "manual") reply.schedule = "manual";
            finishRequest(request, reply);
            verify(get("State").text.includes(data.expected));
            compare(get("NextTrigger").visible, data.state === "scheduled");
            verify(get("LastSuccess").text.includes(data.last === "unknown" ? "확인 불가" : "기록 없음"));
            compare(get("LastResult").visible, data.last === "missing");
        }
        function test_file_backup_new_opening_ignores_old_timer_and_untrusted_reply() {
            const {sheet, get, request, worker} = openFileBackup(320);
            sheet.fileBackupExpanded = false;
            sheet.fileBackupExpanded = true;
            worker.stdout.text = JSON.stringify({ok:true, value:backupStatus("scheduled", "success")});
            worker.stdout.streamFinished();
            worker.running = false;
            worker.exited(0, 0);
            tryVerify(() => get("Request")?.running && get("Request").generation === get("Card").generation
                      && findChild(get("Request"), "bridgeWorker").running);
            verify(!get("State").text.includes("예약됨") && !get("NextTrigger").visible);
            finishRequest(get("Request"), backupStatus("disabled", "missing"));
            verify(get("State").text.includes("예약 꺼짐") && !get("NextTrigger").visible);
            const refresh = get("Refresh");
            refresh.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            tryVerify(() => get("Request").running);
            const broken = backupStatus("scheduled", "success");
            broken.timer.nextTrigger = "not-a-timestamp";
            finishRequest(get("Request"), broken);
            verify(!get("NextTrigger").visible && !get("State").text.includes("예약됨"),
                "invalid receipt must not promise the next backup");
            compare(scene.actions, []);
        }
        // Only Quickshell's process is a double. Exercise the real settings
        // disclosure, focus traversal, request envelope and rendered labels.
        function openDiskCard(prefix, width = 320) {
            Quickshell.testDaemon = "fixture-daemon";
            const sheet = controlPage(true, width);
            const get = name => findChild(sheet, prefix + name);
            verify(sheet.focusControl(prefix + "Toggle"));
            verify(!sheet[prefix + "Expanded"] && !get("Request"));
            keyClick(Qt.Key_Return);
            tryVerify(() => get("Refresh")?.enabled);
            const request = get("Request");
            compare(request.serial, 0, "opening the card must not query disks");
            return {sheet, get, request, worker: findChild(request, "bridgeWorker")};
        }
        function diskVolume(mountPoint, level, available) {
            const total = 10000000000, reserved = 1000000000, used = total - reserved - available;
            return {mountPoint, level, readOnly: level === "read-only", available, total, used, reserved,
                    usedPercent: Math.ceil(100 * used / (total - reserved))};
        }
        function diskReport(filesystems, unmeasured = []) {
            return {filesystems, unmeasured, partial: unmeasured.length > 0};
        }
        function startDiskCheck(prefix, helper, label) {
            const card = openDiskCard(prefix, 240);
            const {sheet, get, request, worker} = card;
            sheet.height = 380;
            config.textScale = 1.3;
            const refresh = get("Refresh"), scroll = findChild(sheet, "controlsScroller");
            keyClick(Qt.Key_Tab);
            tryVerify(() => {
                const y = refresh.mapToItem(scroll, 0, 0).y;
                return refresh.activeFocus && y >= -1 && y + refresh.height <= scroll.height + 1;
            }, 1000, "Tab reaches a fully visible disk check");
            verify(refresh.width >= 48 && refresh.height >= 48 && refresh.Accessible.name.includes(label));
            keyClick(Qt.Key_Return);
            tryVerify(() => request.running && !refresh.enabled);
            compare(worker.command, ["fixture-daemon", "--helper", helper]);
            verify(get("State").text.includes("확인 중"));
            return card;
        }
        function checkDiskLabels(sheet, get, labels) {
            for (const name of labels) {
                const label = get(name);
                compare(label.Accessible.name, label.text);
                verify(!label.text.includes("PRIVATE"), name);
                verify(label.visible && !label.truncated && label.paintedHeight <= label.height + 1, name);
                const x = label.mapToItem(sheet, 0, 0).x;
                verify(x >= -1 && x + label.paintedWidth <= sheet.width + 1, name + " fits at 130%");
            }
        }
        function test_disk_space_readable_shortage_order_and_keyboard() {
            const {sheet, get, request} = startDiskCheck("diskSpace", "disk-space", "공간");
            const path = "/media/한글 폴더/<b>사진</b>/a-very-long-mount-name-with-no-spaces";
            finishRequest(request, diskReport([diskVolume("/", "ok", 4000000000),
                diskVolume(path, "critical", 0), diskVolume("/사진", "read-only", 3000000000),
                diskVolume("/백업", "low", 1000000000)], ["/unavailable"]));
            tryVerify(() => get("Row-3")?.visible);
            verify(get("State").text.includes("공간 부족 2개"));
            verify(get("Partial").visible && get("Partial").text.includes("일부"));
            const labels = ["State", "Partial"];
            for (const [i, mount, level] of [[0, path, "공간 매우 부족"], [1, "/백업", "공간 부족"],
                                            [2, "/", "여유 있음"], [3, "/사진", "읽기 전용"]]) {
                compare(get("Mount-" + i).text, mount);
                compare(get("Mount-" + i).textFormat, Text.PlainText);
                compare(get("Level-" + i).text, level);
                labels.push("Mount-" + i, "Level-" + i, "Usage-" + i);
            }
            compare(get("Usage-0").text, "여유 0\u00a0B · 총 10.0\u00a0GB");
            compare(get("Usage-1").text, "여유 1.0\u00a0GB · 총 10.0\u00a0GB", "never include reserved bytes");
            compare(get("Usage-3").text, "3.0\u00a0GB 남음 · 총 10.0\u00a0GB", "read-only is not writable");
            verify(!get("Track-3").visible);
            for (const [i, fraction] of [[0, 1], [1, 0.9], [2, 0.6]]) {
                const track = get("Track-" + i), fill = get("UnavailableFill-" + i);
                verify(track.visible && track.width > 0);
                fuzzyCompare(fill.width, (track.width - 2 * track.border.width) * fraction, 0.01);
            }
            checkDiskLabels(sheet, get, labels);
            compare(request.serial, 1);
            compare(scene.actions, []);
        }
        function test_disk_space_empty_and_malformed_data() {
            return [{tag:"empty", value:diskReport([]), message:"표시할 디스크"},
                    {tag:"unmeasured", value:diskReport([], ["/other"]), message:"확인된 디스크", partial:true},
                    {tag:"missing", value:null, message:"확인 불가"},
                    {tag:"wrong type", value:{filesystems:[], partial:"false", unmeasured:[]}, message:"확인 불가"},
                    {tag:"too many", value:diskReport([], Array(65).fill("/other")), message:"확인 불가"}];
        }
        function test_disk_space_empty_and_malformed(data) {
            const {get, request} = openDiskCard("diskSpace");
            get("Refresh").click();
            finishRequest(request, data.value);
            verify(get("State").text.includes(data.message));
            compare(get("Partial").visible, data.partial === true);
            verify(!get("Row-0") && get("Refresh").enabled);
        }
        function test_disk_space_invalid_rows_do_not_hide_good_rows_or_report_success() {
            const {get, request} = openDiskCard("diskSpace");
            get("Refresh").click();
            const good = diskVolume("/보관함", "low", 1000000000);
            finishRequest(request, diskReport([good, null, good,
                Object.assign({}, good, {mountPoint:"/wrong", readOnly:true}),
                Object.assign({}, good, {mountPoint:"/bad", reserved:-1}),
                diskVolume("/empty", "ok", 0),
                Object.assign({}, good, {mountPoint:"/spoof\u202e"}),
                Object.assign({}, good, {mountPoint:"/other", level:"unknown"})]));
            tryVerify(() => get("Row-0")?.visible);
            compare(get("Mount-0").text, good.mountPoint);
            verify(get("Partial").visible && !get("Row-1"));
            // Even a valid-looking response must not survive a failed exit.
            get("Refresh").click();
            verify(!get("Row-0")?.visible);
            const worker = findChild(request, "bridgeWorker");
            worker.stdout.text = JSON.stringify({ok:true, value:diskReport([good])});
            worker.stdout.streamFinished();
            worker.running = false;
            worker.exited(1, 0);
            tryVerify(() => !request.running);
            verify(get("State").text.includes("확인 불가") && !get("Row-0")?.visible);
            compare(request.serial, 2);
        }
        function test_disk_space_late_reply_data() {
            return [{tag:"reopen"}, {tag:"unlock", lock:true}];
        }
        function test_disk_space_late_reply(data) {
            checkDiskLateReply("diskSpace", diskReport([diskVolume("/private", "ok", 4000000000)]), data.lock);
        }
        function checkDiskLateReply(prefix, report, lock) {
            const {sheet, get, request} = openDiskCard(prefix);
            get("Refresh").click();
            try {
                if (lock) {
                    scene.taskMonitor = {sessionLifecycle:{active:true, preparingForSleep:false, lockedHint:true}};
                    verify(!get("Card").presented);
                    scene.taskMonitor = null;
                } else {
                    sheet[prefix + "Expanded"] = false;
                    sheet[prefix + "Expanded"] = true;
                }
                tryVerify(() => get("Card").presented);
                finishRequest(request, report);
                verify(!get("Row-0") && get("Refresh").enabled);
                compare(request.serial, 1, "returning does not repeat a scan");
                get("Refresh").click();
                finishRequest(request, report);
                tryVerify(() => get("Row-0")?.visible);
                scene.taskMonitor = {sessionLifecycle:{active:false, preparingForSleep:true, lockedHint:false}};
                tryVerify(() => !get("Row-0") && !get("Refresh").enabled);
                scene.taskMonitor = null;
                wait(0);
                verify(!get("Row-0") && get("Refresh").enabled);
                compare(request.serial, 2);
            } finally {
                scene.taskMonitor = null;
            }
        }
        function healthReport() {
            // One denied NVMe log must not bury an actionable ATA warning.
            return {partial:true, truncated:false, drives:[
                {devices:["nvme0n1"], vendor:"ACME", model:"Fast NVMe", size:2000000, bus:"", removable:false,
                 smart:{source:"nvme", state:"unknown", log:"denied", updatedAt:1700000000,
                        temperatureC:40, powerOnHours:50, criticalWarnings:[]}},
                {devices:["sda"], vendor:"ACME", model:"HDD 1TB", size:1000000, bus:"", removable:false,
                 smart:{source:"ata", state:"warning", updatedAt:1700000000, temperatureC:35, powerOnHours:2000,
                        failingAttributes:0, attributesFailedInPast:1, badSectors:3, selfTest:"success"}}
            ]};
        }
        function test_disk_health_cached_warning_first_and_keyboard() {
            const {sheet, get, request} = startDiskCheck("diskHealth", "disk-health", "기록");
            const report = healthReport();
            report.drives[1].serial = "PRIVATE";
            finishRequest(request, report);
            tryVerify(() => get("Row-1")?.visible);
            verify(get("State").text.includes("경고 1개") && get("State").text.includes("백업"));
            verify(get("Partial").text.includes("일부"));
            verify(get("Level-0").text.includes("주의") && get("Name-0").text.includes("sda"));
            verify(get("Detail-0").text.includes("불량 섹터 3개"));
            verify(get("Level-1").text.includes("판단 불가") && get("Name-1").text.includes("nvme0n1"));
            verify(get("Log-1").text.includes("권한"));
            const cached = Qt.formatDateTime(new Date(1700000000000), "yyyy-MM-dd HH:mm");
            const labels = ["State", "Partial", "Log-1"];
            for (const i of [0, 1]) {
                verify(get("Updated-" + i).text.includes(cached), "show when the evidence was collected, not now");
                labels.push("Name-" + i, "Level-" + i, "Updated-" + i, "Detail-" + i);
            }
            checkDiskLabels(sheet, get, labels);
            compare(request.serial, 1);
            compare(scene.actions, []);
        }
        function test_disk_health_empty_and_refused_data() {
            return [{tag:"no drives", reply:{ok:true, value:{drives:[], partial:false, truncated:false}}, text:"표시할 디스크"},
                    {tag:"malformed", reply:{ok:true, value:{drives:[], truncated:false}}, text:"확인 불가"},
                    {tag:"denied", reply:{ok:false, error:"disk-health-denied", message:"PRIVATE"}, code:1, text:"권한"},
                    {tag:"no service", reply:{ok:false, error:"disk-health-no-service"}, code:1, text:"서비스"},
                    {tag:"failed exit", reply:{ok:true, value:healthReport()}, code:1, text:"확인 불가"}];
        }
        function test_disk_health_empty_and_refused(data) {
            const {get, request, worker} = openDiskCard("diskHealth");
            get("Refresh").click();
            finishRequest(request, healthReport());
            tryVerify(() => get("Row-0")?.visible);
            get("Refresh").click();
            verify(worker.running && !get("Row-0")?.visible, "clear stale health while rechecking");
            worker.stdout.text = JSON.stringify(data.reply);
            worker.stdout.streamFinished();
            worker.running = false;
            worker.exited(data.code || 0, 0);
            tryVerify(() => !request.running);
            verify(get("State").text.includes(data.text) && !get("State").text.includes("PRIVATE"));
            verify(!get("Row-0") && !get("Partial").visible && get("Refresh").enabled);
            compare(request.serial, 2);
        }
        function test_disk_health_late_reply_data() {
            return [{tag:"reopen"}, {tag:"unlock", lock:true}];
        }
        function test_disk_health_late_reply(data) {
            checkDiskLateReply("diskHealth", healthReport(), data.lock);
        }
        function openDefaultGroups() {
            Quickshell.testDaemon = "fixture-daemon";
            const sheet = controlPage(true, 300);
            verify(sheet.focusControl("defaultAppsToggle"));
            verify(!sheet.defaultAppsExpanded);
            keyClick(Qt.Key_Space);
            tryVerify(() => findChild(sheet, "defaultAppsRequest")?.running);
            const card = findChild(sheet, "defaultAppsCard");
            const get = name => findChild(card, "defaultApp" + name);
            const request = findChild(card, "defaultAppsRequest");
            const worker = findChild(request, "bridgeWorker");
            compare(worker.command, ["fixture-daemon","--helper","default-apps","web"]);
            return {sheet, request, worker, get, card};
        }
        // The native row mirrors the first format in current, even for a split pair.
        function defaultPair(category, a, b, apps) {
            const web = category === "web";
            const types = web ? ["x-scheme-handler/http","x-scheme-handler/https"] : ["image/jpeg","image/png"];
            const byType = [a,b].map((app, index) => {
                const fallback = app?.source === "fallback";
                const current = app ? Object.assign({source:"default",file:fallback ? null : "/test/mimeapps.list"}, app) : null;
                return {mime:types[index],current,configured:app && !fallback ? app.id : null};
            });
            return {category,label:web ? "웹 브라우저" : "이미지",types,byType,current:byType[0].current,
                mismatch:a?.id !== b?.id,apps,truncated:false};
        }
        function test_default_groups_mixed_web_keyboard_pick_and_touch_confirm() {
            const {sheet,card,get,request,worker} = openDefaultGroups();
            const a = {id:"a.desktop",label:"브라우저"};
            const b = {id:"b.desktop",label:"브라우저"};
            finishRequest(request, defaultPair("web",a,b,[a,b]));
            const current = get("Current");
            verify(/\bHTTP\b/.test(current.text) && /\bHTTPS\b/.test(current.text));
            for (const id of [a.id,b.id])
                verify(current.text.includes(id), "distinguish same-name browsers: " + id);
            verify(!get("Apply").enabled && !get("Confirmation").visible);
            verify(sheet.focusControl("defaultAppChoice"));
            keyClick(Qt.Key_Down);
            compare(card.chosen,a.id);
            verify(!request.running, "the first browser is still a change for HTTPS, not an immediate write");
            const summary = get("Confirmation");
            tryVerify(() => summary.visible && summary.text.includes(a.id)
                && /\bHTTP\b/.test(summary.text) && /\bHTTPS\b/.test(summary.text));
            verify(summary.textFormat === Text.PlainText && current.textFormat === Text.PlainText);
            verify(sheet.focusControl("defaultAppApply"));
            const apply = get("Apply");
            verify(apply.width >= 48 && apply.height >= 48);
            tryVerify(() => apply.mapToItem(sheet,0,0).y >= 0 && apply.mapToItem(sheet,0,apply.height).y <= sheet.height);
            const tap = touchEvent(apply);
            tap.press(0,apply,apply.width / 2,apply.height / 2).commit();
            tap.release(0,apply,apply.width / 2,apply.height / 2).commit();
            tryVerify(() => request.running);
            compare(worker.command, ["fixture-daemon","--helper","set-default-app","web",a.id,"--confirm",a.id,b.id]);
            verify(!apply.enabled && !get("Type").enabled && !get("Refresh").enabled);
            finishRequest(request, defaultPair("web",a,a,[a,b]));
            compare(card.chosen,"");
            verify(card.message.includes("변경했습니다"));
            verify(!summary.visible && !apply.enabled);
            card.chosen = a.id;
            verify(!apply.enabled && !card.apply(), "no-op for two explicit defaults");
        }
        function test_default_groups_image_fallback_pin_and_individual_exception() {
            const {sheet,card,get,request,worker} = openDefaultGroups();
            finishRequest(request, defaultPair("web",null,null,[]));
            verify(!get("Choice").enabled && !get("Apply").enabled && get("Message").visible);
            verify(sheet.focusControl("defaultAppType"));
            keyClick(Qt.Key_Down);
            compare(worker.command, ["fixture-daemon","--helper","default-apps","image"]);
            const a = {id:"photo.desktop",label:"사진"};
            const b = {id:"edit.desktop",label:"편집기"};
            const automatic = Object.assign({source:"fallback"}, a);
            finishRequest(request, defaultPair("image",automatic,a,[a,b]));
            const current = get("Current");
            for (const text of ["JPEG","PNG","자동 선택"])
                verify(current.text.includes(text), text);
            keyClick(Qt.Key_Tab);
            verify(get("Choice").activeFocus, "after changing group, Tab reaches the app picker");
            keyClick(Qt.Key_Down);
            verify(get("Apply").enabled, "pin an automatic fallback even if IDs match");
            keyClick(Qt.Key_Tab);
            verify(get("Apply").activeFocus);
            keyClick(Qt.Key_Return);
            compare(worker.command, ["fixture-daemon","--helper","set-default-app","image",a.id,"--confirm",a.id,a.id]);
            finishRequest(request, defaultPair("image",a,a,[a,b]));
            card.selectType("image/png");
            compare(worker.command, ["fixture-daemon","--helper","default-app","image/png"]);
            finishRequest(request, {mime:"image/png",current:a,apps:[a,b]});
            card.chosen = b.id;
            verify(!get("Confirmation").visible);
            verify(card.apply());
            compare(worker.command, ["fixture-daemon","--helper","set-default-app","image/png",b.id,a.id]);
            finishRequest(request, {mime:"image/png",current:b,apps:[a,b]});
            compare(card.snapshot.current.id,b.id);
        }
        function test_default_groups_stale_partial_failed_and_reloaded() {
            const {sheet,card,get,request,worker} = openDefaultGroups();
            const a = {id:"first.desktop",label:"A"};
            const b = {id:"other.desktop",label:"B"};
            const ready = defaultPair("web",a,null,[a,b]);
            finishRequest(request, ready);
            verify(get("Current").text.includes("지정되지 않음"));
            card.chosen = b.id;
            verify(card.apply());
            compare(worker.command.slice(-6), ["set-default-app","web",b.id,"--confirm",a.id,""]);
            // A stale success after reopening must not enable a second write.
            sheet.defaultAppsExpanded = false;
            sheet.defaultAppsExpanded = true;
            worker.stdout.text = JSON.stringify({ok:true,value:defaultPair("web",b,b,[a,b])});
            worker.stdout.streamFinished();
            worker.running = false;
            worker.exited(0,0);
            tryVerify(() => request.running && request.generation === card.generation);
            compare(worker.command.slice(-2), ["default-apps","web"]);
            compare(card.snapshot,null);
            for (const result of [defaultPair("web",b,a,[a,b]),
                    defaultPair("web",b,Object.assign({source:"fallback"},b),[a,b])]) {
                finishRequest(request, ready);
                card.chosen = b.id;
                verify(card.apply());
                finishRequest(request, result);
                compare(card.snapshot,null,"one explicit result or a fallback does not confirm a group write");
                verify(!get("Apply").enabled && !card.message.includes("변경했습니다"));
                verify(card.refresh());
            }
            finishRequest(request, ready);
            card.chosen = b.id;
            verify(card.apply());
            const changed = "기본 앱 설정이 바뀌었습니다. 새로 고침한 뒤 다시 선택하세요.";
            worker.stdout.text = JSON.stringify({ok:false,error:"association-changed",message:changed});
            worker.stdout.streamFinished();
            worker.running = false;
            worker.exited(1,0);
            tryVerify(() => !request.running);
            compare(get("Message").text,changed);
            compare(card.snapshot,null);
            verify(!get("Apply").enabled && !card.apply());
            verify(sheet.focusControl("defaultAppRefresh"));
            keyClick(Qt.Key_Space);
            finishRequest(request, defaultPair("web",a,a,[a,b]));
            compare(card.chosen,"");
            compare(card.snapshot.current.id,a.id);
        }
        function test_default_groups_reject_malformed_or_unrelated_snapshots() {
            const {card,get,request} = openDefaultGroups();
            const a = {id:"a.desktop",label:"A"};
            const row = defaultPair("web",a,null,[a]);
            for (const change of [{category:"image"}, {byType:row.byType.slice(0,1)},
                    {byType:row.byType.slice().reverse()}, {byType:[row.byType[0],row.byType[0]]},
                    {mismatch:false}, {apps:[a,a]}]) {
                finishRequest(request, Object.assign({},row,change));
                compare(card.snapshot,null, JSON.stringify(change));
                verify(!get("Choice").enabled && !get("Apply").enabled);
                verify(card.refresh());
            }
            finishRequest(request, row);
            compare(card.chosen,"");
            verify(get("Choice").enabled && !get("Apply").enabled);
        }
        function test_magnifier_explicit_apply_reset_and_stale_response() {
            verify(!findChild(controls,"magnifierToggle").visible);
            scene.standaloneMode = true;
            scene.magnifierAvailable = true;
            verify(controls.focusControl("magnifierToggle"));
            verify(!controls.magnifierExpanded);
            const dormant = findChild(controls, "magnifierRequest");
            verify(dormant === null || !dormant.running);
            activate("magnifierToggle");
            const {card, request, worker} = loadedDisclosure("magnifierCard", "magnifierRequest");
            tryVerify(() => request.running);
            compare(worker.command.slice(-1),["magnifier"]);
            finishRequest(request,{factor:1});
            verify(!button("magnifierApply").enabled);
            verify(!button("magnifierReset").enabled);
            card.choice = "2";
            verify(!request.running);
            activate("magnifierApply");
            compare(worker.command.slice(-3),["magnifier","2","1"]);
            verify(!button("magnifierApply").enabled);
            finishRequest(request,{factor:1});
            verify(!card.message.includes("변경했습니다"));
            card.choice = "2";
            activate("magnifierApply");
            finishRequest(request,{factor:2});
            compare(card.snapshot.factor,2);
            verify(card.message.includes("변경했습니다"));
            activate("magnifierReset");
            compare(worker.command.slice(-3),["magnifier","1","2"]);
            finishRequest(request,{factor:1});
            verify(!button("magnifierReset").enabled);
            activate("magnifierRefresh");
            controls.magnifierExpanded = false;
            controls.magnifierExpanded = true;
            worker.stdout.text = JSON.stringify({ok:true,value:{factor:3}});
            worker.stdout.streamFinished();
            worker.running = false;
            worker.exited(0,0);
            tryVerify(() => request.running && request.generation === card.generation);
            compare(card.snapshot,null);
            finishRequest(request,{factor:"2"});
            compare(card.snapshot,null);
            verify(!button("magnifierApply").enabled);
            controls.magnifierExpanded = false;
        }
        function test_system_setting_held_action_never_follows_new_choice() {
            scene.standaloneMode = true;
            scene.magnifierAvailable = true;
            activate("magnifierToggle");
            const magnifier = findChild(controls,"magnifierCard");
            const mr = findChild(magnifier,"magnifierRequest");
            tryVerify(() => mr.running);
            finishRequest(mr,{factor:1});
            magnifier.choice="2";
            const apply=button("magnifierApply");
            apply.forceActiveFocus(Qt.TabFocusReason);
            keyPress(Qt.Key_Space);
            verify(apply.pressed);
            magnifier.choice="3";
            magnifier.choice="2";
            keyRelease(Qt.Key_Space);
            verify(!mr.running);
            activate("magnifierApply");
            finishRequest(mr,{factor:2});
            controls.magnifierExpanded=false;
            verify(!magnifier.start("1"));
            activate("systemTimeToggle");
            const clock=findChild(controls,"systemTimeCard");
            const cr=findChild(clock,"systemTimeRequest");
            tryVerify(() => cr.running);
            const observed={zone:"UTC",canNtp:true,ntp:true,synchronized:false,zones:["UTC","Asia/Seoul","Asia/Tokyo"]};
            finishRequest(cr,observed);
            const search=findChild(clock,"systemTimeZoneSearch");
            search.text="Asia Seoul";
            compare(clock.visibleZones,["Asia/Seoul"]);
            const ntp=button("systemTimeNtp");
            ntp.forceActiveFocus(Qt.TabFocusReason);
            keyPress(Qt.Key_Space);
            verify(ntp.pressed);
            clock.snapshot=Object.assign({},observed,{ntp:false});
            keyRelease(Qt.Key_Space);
            verify(!cr.running);
            activate("systemTimeNtp");
            finishRequest(cr,observed);
            controls.systemTimeExpanded=false;
            verify(clock.snapshot===null);
            verify(!clock.start("ntp","off"));
        }
        function test_system_time_localized_search_preserves_exact_zone_and_explicit_apply() {
            scene.standaloneMode = true;
            const state = {zone:"UTC",canNtp:true,ntp:true,synchronized:true,
                zones:["UTC","Asia/Seoul","America/New_York","Asia/Tokyo"]};
            activate("systemTimeToggle");
            const {card, request, worker} = loadedDisclosure("systemTimeCard", "systemTimeRequest");
            tryVerify(() => request.running);
            finishRequest(request,state);
            const field = findChild(controls,"systemTimeZoneSearch");
            const choice = findChild(controls,"systemTimeZoneChoice");
            field.text = "뉴욕";
            compare(card.visibleZones,["America/New_York"]);
            compare(choice.model[1].label,"뉴욕 · America/New_York");
            compare(findChild(controls,"systemTimeZoneSearchCount").text,"검색 결과 1개 / 4개");
            choice.activated(1);
            compare(card.chosen,"America/New_York");
            verify(findChild(controls,"systemTimeZoneSelected").text.includes("America/New_York"));
            verify(!request.running,"search and selection never apply");
            field.text = "";
            card.chosen = "Asia/Tokyo";
            verify(!card.start("zone","America/New_York"),"a visible but unselected target cannot be applied");
            field.text = "서울";
            compare(card.chosen,"");
            verify(!button("systemTimeApply").enabled);
            verify(!card.start("zone","America/New_York"),"hidden target cannot be applied");
            field.text = " ＳＥＯＵＬ ";
            compare(card.visibleZones,["Asia/Seoul"]);
            choice.activated(1);
            compare(card.chosen,"Asia/Seoul");
            activate("systemTimeApply");
            compare(worker.command.slice(-4),["time-settings","zone","Asia/Seoul","UTC"]);
            finishRequest(request,Object.assign({},state,{zone:"Asia/Seoul"}));
            field.text = "없는 도시";
            verify(findChild(controls,"systemTimeZoneSearchCount").text.includes("없습니다"));
            field.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Escape);
            compare(field.text,"");
            verify(controls.systemTimeExpanded);
            field.text = "한국";
            activate("systemTimeClearSearch");
            compare(field.text,"");
            verify(field.activeFocus);
            controls.systemTimeExpanded = false;
        }
        function test_system_updates_disclosure_reads_status_only_when_opened() {
            verify(!controls.focusControl("systemUpdatesToggle"), "standalone sessions only");
            scene.standaloneMode = true;
            const dormant = findChild(controls, "systemUpdatesRequest");
            verify(dormant === null || !dormant.running, "nothing is read before the disclosure opens");
            activate("systemUpdatesToggle");
            verify(controls.systemUpdatesExpanded);
            const {card, request, worker} = loadedDisclosure("systemUpdatesCard", "systemUpdatesRequest");
            tryVerify(() => request.running);
            compare(worker.command.slice(1), ["--helper", "system-updates"]);
            finishRequest(request, {packages:{state:"ok",count:12,security:3,refreshedAgo:60},
                                    firmware:{state:"absent"}});
            compare(findChild(card, "systemUpdatesPackages").text, "시스템 업데이트 12개(보안 3개)");
            verify(findChild(card, "systemUpdatesFirmware").text.includes("fwupd"));
            controls.systemUpdatesExpanded = false;
        }
        function test_system_time_only_writes_on_explicit_apply_and_checks_observed_state() {
            const state = {zone:"UTC",canNtp:true,ntp:true,synchronized:false,zones:["UTC","Asia/Seoul"]};
            verify(!controls.focusControl("systemTimeToggle"));
            scene.standaloneMode = true;
            verify(controls.focusControl("systemTimeToggle"));
            verify(!controls.systemTimeExpanded);
            const dormant = findChild(controls, "systemTimeRequest");
            verify(dormant === null || !dormant.running);
            activate("systemTimeToggle");
            const {card, request, worker} = loadedDisclosure("systemTimeCard", "systemTimeRequest");
            tryVerify(() => request.running);
            compare(worker.command.slice(-1), ["time-settings"]);
            finishRequest(request, state);
            compare(card.snapshot.zone,"UTC");
            compare(findChild(controls,"systemTimeNtpStatus").text,"켜짐");
            verify(!button("systemTimeApply").enabled);
            const search = findChild(controls,"systemTimeZoneSearch");
            search.text = "Seoul";
            compare(card.visibleZones,["Asia/Seoul"]);
            card.chosen = "Asia/Seoul";
            verify(!request.running);
            activate("systemTimeApply");
            compare(worker.command.slice(-4),["time-settings","zone","Asia/Seoul","UTC"]);
            verify(!button("systemTimeApply").enabled);
            finishRequest(request,state);
            compare(card.snapshot.zone,"UTC");
            verify(!card.message.includes("변경했습니다"));
            card.chosen = "Asia/Seoul";
            activate("systemTimeApply");
            const changed = Object.assign({},state,{zone:"Asia/Seoul"});
            finishRequest(request,changed);
            compare(card.snapshot.zone,"Asia/Seoul");
            verify(card.message.includes("변경했습니다"));
            activate("systemTimeNtp");
            compare(worker.command.slice(-4),["time-settings","ntp","off","on"]);
            finishRequest(request,Object.assign({},changed,{ntp:false}));
            compare(findChild(controls,"systemTimeNtpStatus").text,"꺼짐");
            activate("systemTimeRefresh");
            controls.systemTimeExpanded = false;
            controls.systemTimeExpanded = true;
            worker.stdout.text = JSON.stringify({ok:true,value:state});
            worker.stdout.streamFinished();
            worker.running = false;
            worker.exited(0,0);
            tryVerify(() => request.running && request.generation === card.generation);
            compare(card.snapshot,null);
            finishRequest(request,Object.assign({},changed,{canNtp:false,ntp:false}));
            const unusableNtp = findChild(controls,"systemTimeNtp");
            verify(!unusableNtp.enabled);
            verify(!unusableNtp.visible, "a control this system cannot use is hidden");
            verify(findChild(controls,"systemTimeNtpStatus").text.includes("쓸 수 없습니다"));
            activate("systemTimeRefresh");
            finishRequest(request,Object.assign({},changed,{zones:["UTC","UTC"]}));
            compare(card.snapshot,null);
            controls.systemTimeExpanded = false;
        }
        function test_system_time_reports_authentication_rtc_locale_and_missing_service() {
            scene.standaloneMode = true;
            const state = {zone:"UTC",canNtp:true,ntp:false,synchronized:false,localRtc:true,
                locale:{lang:"ko_KR.UTF-8",time:"en_GB.UTF-8"},zones:["UTC","Asia/Seoul"]};
            activate("systemTimeToggle");
            const {card, request, worker} = loadedDisclosure("systemTimeCard", "systemTimeRequest");
            tryVerify(() => request.running);
            finishRequest(request, state);
            const warning = findChild(controls,"systemTimeRtcWarning");
            verify(warning.visible);
            verify(warning.text.includes("현지 시간"));
            const locale = findChild(controls,"systemTimeLocale");
            verify(locale.visible);
            verify(locale.text.includes("ko_KR.UTF-8") && locale.text.includes("en_GB.UTF-8"));
            verify(locale.text.includes("바꿀 수 없습니다"));
            compare(findChild(controls,"systemTimeSyncStatus").text,"시계 동기화: 안 됨");
            // A refused authentication keeps the observed state and is never retried.
            activate("systemTimeNtp");
            compare(worker.command.slice(-4),["time-settings","ntp","on","off"]);
            verify(card.message.includes("관리자 인증"));
            const refuse = (code, message, value) => {
                worker.stdout.text = JSON.stringify(value ? {ok:false,error:code,message:message,value:value}
                    : {ok:false,error:code,message:message});
                worker.stdout.streamFinished();
                worker.running = false;
                worker.exited(1,0);
                tryVerify(() => !request.running);
                wait(0);
            };
            refuse("time-auth-denied","관리자 인증이 거부되었거나 취소되어 변경하지 않았습니다.",state);
            compare(card.snapshot.ntp,false);
            verify(findChild(controls,"systemTimeMessage").text.includes("거부"));
            wait(50);
            verify(!request.running, "no automatic retry");
            activate("systemTimeNtp");
            refuse("time-auth-required","관리자 인증이 필요합니다. 인증 창을 열 수 없어 변경하지 않았습니다.",state);
            verify(card.message.includes("관리자 인증이 필요합니다"));
            verify(!card.serviceMissing);
            // Without timedate1 every control is hidden and only the reason stays.
            activate("systemTimeRefresh");
            refuse("time-missing","이 시스템에는 날짜·시간 서비스(systemd-timedated)가 없어 여기서 바꿀 수 없습니다.");
            verify(card.serviceMissing);
            verify(!findChild(controls,"systemTimeControls").visible);
            verify(!findChild(controls,"systemTimeApply").visible);
            const reason = findChild(controls,"systemTimeUnavailable");
            verify(reason.visible);
            verify(reason.text.includes("systemd-timedated"));
            compare(card.message,"");
            verify(button("systemTimeRefresh").enabled, "the person can check again");
            activate("systemTimeRefresh");
            finishRequest(request, Object.assign({},state,{localRtc:false,locale:null,ntp:true,synchronized:false}));
            verify(!card.serviceMissing);
            verify(findChild(controls,"systemTimeControls").visible);
            verify(!findChild(controls,"systemTimeRtcWarning").visible);
            verify(!findChild(controls,"systemTimeLocale").visible);
            verify(findChild(controls,"systemTimeSyncStatus").text.includes("대기"));
            activate("systemTimeRefresh");
            finishRequest(request, Object.assign({},state,{locale:{lang:"<b>",time:null}}));
            compare(card.snapshot,null);
            activate("systemTimeRefresh");
            finishRequest(request, Object.assign({},state,{localRtc:"yes"}));
            compare(card.snapshot,null);
            controls.systemTimeExpanded = false;
        }
        function test_session_diagnostics_is_on_demand_and_rejects_invalid_reply() {
            scene.standaloneMode=true;
            const request=findChild(controls,"standaloneDiagnosticRequest");
            const worker=findChild(request,"bridgeWorker");
            verify(!request.running);
            activate("standaloneDiagnosticsToggle");
            verify(request.running);
            compare(worker.command[worker.command.length-1],"--bridge");
            verify(!findChild(controls,"standaloneDiagnosticsRefresh").enabled);
            worker.stdout.text=JSON.stringify({ok:true,value:{schema:1,backend:"<b>private</b>"}});
            worker.stdout.streamFinished();
            worker.running=false;
            worker.exited(0,0);
            tryVerify(()=>!request.running);
            compare(controls.diagnosticRows.length,0);
            verify(controls.diagnosticMessage.includes("실패"));
            activate("standaloneDiagnosticsRefresh");
            verify(request.running);
            const value={schema:1,backend:"niri",waylandSocket:true,pipewireSocket:true,managedSession:"ready",
                ownership:{notifications:"ready",tray:"external-owner",impanel:"unavailable",fcitx5:"unknown"},
                services:{portal:"running",fcitx5:"not-running",screensaver:"unknown"},
                portalVersions:{ScreenCast:5,Screenshot:2,FileChooser:3,GlobalShortcuts:null},
                imeEnvironment:{GTK_IM_MODULE:"fcitx",QT_IM_MODULE:"unset",XMODIFIERS:"other"},
                tools:{swaylock:true,grim:true,slurp:false,spectacle:false},
                inputMethods:{current:"hangul",configured:["keyboard-us","hangul"]}};
            worker.stdout.text=JSON.stringify({ok:true,value:value});
            worker.stdout.streamFinished();
            worker.running=false;
            worker.exited(0,0);
            tryVerify(()=>!request.running);
            compare(controls.diagnosticRows.length,27);
            verify(controls.diagnosticRows.some(row=>row.label==="사용자 전환" && row.value==="숨김 · 확인하지 못했습니다"));
            verify(controls.diagnosticRows.some(row=>row.label==="시스템 트레이" && row.value==="외부 서비스 사용 중"));
            verify(controls.diagnosticRows.some(row=>row.label==="Fcitx5 현재 입력기" && row.value==="hangul"));
            verify(controls.diagnosticMessage.includes("관측"));
            const copy=findChild(controls,"standaloneDiagnosticsCopy");
            tryVerify(()=>copy.enabled && copy.width>=48 && copy.height>=48);
            Quickshell.clipboardText="기존 클립보드";
            activate("standaloneDiagnosticsCopy");
            verify(Quickshell.clipboardText.includes("컴포지터: niri"));
            verify(!Quickshell.clipboardText.includes("hangul"));
            verify(!Quickshell.clipboardText.includes("keyboard-us"));
            verify(controls.diagnosticMessage.includes("복사"));
            activate("standaloneDiagnosticsRefresh");
            verify(!copy.enabled);
            verify(!controls.copyDiagnostics());
            controls.infoExpanded=false;
            compare(controls.diagnosticReport,"");
            controls.infoExpanded=true;
            activate("standaloneDiagnosticsToggle");
            // The old request cannot become the new opening's report.
            finishRequest(request,value);
            compare(controls.diagnosticReport,"");
            verify(!copy.enabled);
            activate("standaloneDiagnosticsRefresh");
            finishRequest(request,value);
            verify(copy.enabled);
            activate("standaloneDiagnosticsToggle");
            verify(!controls.diagnosticsExpanded);
            compare(scene.actions.length,0);
        }
        function finishRequest(request, value) {
            const worker = findChild(request, "bridgeWorker");
            verify(worker.running);
            worker.stdout.text = JSON.stringify({ok:true, value:value});
            worker.stdout.streamFinished();
            worker.running = false;
            worker.exited(0,0);
            tryVerify(() => !request.running);
            // Real process replies arrive on a queued turn; settle Qt's posted
            // animation stops before the synchronous stand-in accepts new input.
            wait(0);
        }
        function test_auto_lock_probe_retries_only_while_enabled_and_recovers_fresh_grace() {
            const policy = createTemporaryObject(autoLockFixture, root);
            verify(policy !== null);
            policy.minutes = 5;
            policy.lifecycle = {active:true,preparingForSleep:false,lockedHint:false};
            policy.protocolAvailable = true;
            const probe = findChild(policy,"autoLockProbe");
            const retry = findChild(policy,"autoLockProbeRetry");
            const lock = findChild(policy,"autoLockRequest");
            const grace = findChild(policy,"autoLockGrace");
            tryVerify(() => probe.running);
            finishRequest(probe,{available:false});
            verify(!policy.watching && retry.running && !lock.running);
            compare(retry.interval,2000);
            retry.triggered();
            tryVerify(() => probe.running);
            finishRequest(probe,{available:false});
            compare(retry.interval,5000);
            retry.triggered();
            tryVerify(() => probe.running);
            finishRequest(probe,{available:true});
            verify(policy.watching && grace.running && !policy.gracePassed);
            verify(!retry.running && !lock.running);
            verify(policy.refresh());
            finishRequest(probe,{available:false});
            verify(retry.running);
            policy.minutes = 0;
            verify(!retry.running);
            retry.triggered();
            verify(!probe.running && !lock.running);
        }
        function test_auto_lock_reentrant_idle_revocation_prevents_dispatch() {
            const policy = createTemporaryObject(autoLockFixture, root);
            policy.minutes = 5;
            policy.lifecycle = {active:true,preparingForSleep:false,lockedHint:false};
            policy.protocolAvailable = true;
            const probe = findChild(policy,"autoLockProbe");
            const request = findChild(policy,"autoLockRequest");
            const grace = findChild(policy,"autoLockGrace");
            tryVerify(() => probe.running);
            finishRequest(probe,{available:true});
            tryVerify(() => policy.watching && grace.running);
            const monitor = findChild(policy,"autoLockMonitorFixture");
            monitor.isIdle = true;
            const revoke = () => {
                if (policy.message === "화면 잠금 요청 중…") {
                    monitor.isIdle = false;
                    monitor.isIdle = true;
                }
            };
            policy.messageChanged.connect(revoke);
            try {
                grace.triggered();
                verify(!request.running);
            } finally { policy.messageChanged.disconnect(revoke); }
            monitor.isIdle = false;
            monitor.isIdle = true;
            tryVerify(() => request.running);
            finishRequest(request,{requested:true,alreadyLocked:false});
        }
        function test_auto_lock_only_attempts_once_per_fresh_idle_period() {
            const policy = createTemporaryObject(autoLockFixture, root);
            verify(policy !== null);
            const local = {active:true,preparingForSleep:false,lockedHint:false};
            policy.lifecycle = local;
            policy.protocolAvailable = true;
            const probe = findChild(policy,"autoLockProbe");
            const request = findChild(policy,"autoLockRequest");
            const grace = findChild(policy,"autoLockGrace");
            tryVerify(() => probe.running);
            finishRequest(probe,{available:true});
            verify(policy.available);
            verify(!policy.watching,"default off");
            scene.standaloneMode = true;
            scene.autoLockState = policy;
            verify(controls.focusControl("autoLockToggle"));
            verify(!request.running);
            policy.minutes = 5;
            tryVerify(() => policy.watching && grace.running);
            const monitor = findChild(policy,"autoLockMonitorFixture");
            verify(monitor !== null);
            compare(monitor.timeout,300);
            monitor.isIdle = true;
            verify(!request.running,"old idle cannot immediately lock");
            grace.triggered();
            tryVerify(() => request.running);
            const lockCommand = findChild(request,"bridgeWorker").command;
            compare(lockCommand.length,5);
            compare(lockCommand.slice(0,3),["fixture-daemon","--auto-lock","lock"]);
            verify(lockCommand[3].startsWith("auto-"));
            finishRequest(request,{requested:true,alreadyLocked:false});
            verify(!policy.considerLock(),"same idle period never retries");
            monitor.isIdle = false;
            monitor.isIdle = true;
            tryVerify(() => request.running);
            finishRequest(request,{requested:false,alreadyLocked:true});
            policy.inhibited = true;
            verify(!policy.watching);
            verify(!monitor.enabled);
            policy.inhibited = false;
            verify(policy.watching);
            verify(!policy.gracePassed);
            verify(!request.running);
            policy.lifecycle = {active:false,preparingForSleep:false,lockedHint:false};
            verify(!policy.watching);
            grace.triggered();
            verify(!request.running);
            policy.lifecycle = local;
            tryVerify(() => probe.running);
            policy.protocolAvailable = false;
            finishRequest(probe,{available:true});
            verify(!policy.available);
            verify(!request.running);
            scene.autoLockState = null;
        }
        function test_native_power_observations_fail_closed() {
            scene.standaloneMode = true;
            compare(controls.powerActions, []);
            scene.device = {powerCapabilities:{available:true,reboot:true,powerOff:true}};
            compare(controls.powerActions, []);
            scene.device = {powerCapabilities:{sessionVerified:true,available:true,suspend:false,reboot:true,powerOff:false}};
            compare(controls.powerActions, ["reboot"]);
            activate("session_reboot");
            verify(controls.confirming);
            scene.device = {powerCapabilities:{sessionVerified:false,available:false,suspend:false,reboot:false,powerOff:false}};
            tryVerify(()=>!controls.confirming);
            compare(controls.powerActions, []);
            scene.device = null;
            compare(controls.powerActions, []);
            verify(!findChild(controls, "standaloneSessionRequest").running);
        }
        // The runner imports Quickshell's in-memory Process double. Exercise
        // the actual Controls footer, including native argv and async results;
        // neither a login manager nor a power command is ever invoked.
        function nativePowerSheet(inspectOnly = false, width = 300) {
            Quickshell.testDaemon = "fixture-daemon";
            const sheet = controlPage(false, width);
            scene.device = {powerCapabilities:{sessionVerified:true, available:true, suspend:false,
                reboot:!inspectOnly, powerOff:!inspectOnly, sessionBlocked:inspectOnly ? ["reboot","poweroff"] : []}};
            const get = name => findChild(sheet, name);
            const read = get("standalonePowerPreview");
            const write = get("standaloneSessionRequest");
            verify(!!read && !!write, "separate preview and checked submission");
            const open = kind => {
                const item = get("session_" + kind);
                tryVerify(() => item.visible && item.enabled, 1000, "power action remains inspectable");
                item.forceActiveFocus(Qt.TabFocusReason);
                keyClick(Qt.Key_Space);
                tryVerify(() => sheet.confirming && sheet.confirmKind === kind);
            };
            return {sheet,get,open,read,write};
        }
        function powerReport(action, mode = "") {
            const blocked = mode === "block" || mode === "block-weak";
            return {action, enforced:true, allowed:!blocked, blocked, delayed:mode === "delay", truncated:false,
                    inhibitors:mode ? [{who:"문서 편집기",why:"저장 중",holder:"self",mode,origin:"app",
                                        uid:124531,pid:875421}] : []};
        }
        function test_standalone_power_confirms_selected_operation() {
            const {sheet,get,open,read,write} = nativePowerSheet();
            for (const [kind, suffix] of [["reboot","Reboot"],["poweroff","Poweroff"]]) {
                const before = write.serial;
                open(kind);
                tryCompare(read, "running", true);
                compare(findChild(read,"bridgeWorker").command, ["fixture-daemon","--helper","session-inhibitors",kind]);
                verify(get("cancelStandalone" + suffix).activeFocus);
                const submit = get("confirmStandalone" + suffix);
                verify(!submit.enabled);
                compare(write.serial,before);
                finishRequest(read, powerReport(kind));
                verify(submit.enabled && get("sessionPowerStatus").text.includes("저장"));
                submit.forceActiveFocus(Qt.TabFocusReason);
                keyClick(Qt.Key_Space);
                tryCompare(write, "running", true);
                compare(findChild(write,"bridgeWorker").command, ["fixture-daemon","--helper","session",kind,"--check"]);
                verify(!submit.enabled);
                mouseClick(submit);
                compare(write.serial,before + 1, "one checked request only");
                finishRequest(write,powerReport(kind));
                tryCompare(sheet,"confirming",false);
                compare(scene.actions.length,0, "no fallback session action");
            }
        }
        function test_standalone_power_already_blocked_can_explain_but_never_request() {
            config.textScale = 1.3;
            const {sheet,get,open,read,write} = nativePowerSheet(true,240);
            function completeLabel(item, text) {
                if (!item.visible) return false;
                if ("truncated" in item && item.text === text && item.width > 0) return !item.truncated;
                for (const child of item.children)
                    if (completeLabel(child,text)) return true;
                return false;
            }
            for (const [kind,suffix] of [["reboot","Reboot"],["poweroff","Poweroff"]]) {
                open(kind);
                const value = powerReport(kind,"block-weak");
                value.inhibitors.push({holder:"other-user",origin:"app",mode:"block",who:"비공개 이름",why:"비공개 사유"});
                finishRequest(read,value);
                const status = get("sessionPowerStatus");
                const details = get("sessionPowerDetails");
                const submit = get("confirmStandalone" + suffix);
                const cancel = get("cancelStandalone" + suffix);
                const refresh = get("refreshStandalonePower");
                verify(status.visible && status.text.includes("막고"));
                verify(details.visible && details.text.includes("문서 편집기") && details.text.includes("저장 중"));
                compare(details.textFormat,Text.PlainText);
                const announcement = get("sessionConfirmBar").Accessible.name;
                verify(announcement.includes(status.text) && announcement.includes(details.text));
                verify(!/비공개|124531|875421/.test(announcement));
                compare(refresh.Accessible.name,"다시 확인");
                compare(refresh.text,"다시 확인");
                compare(submit.Accessible.description,status.text);
                tryVerify(() => [submit,cancel,refresh].every(item => {
                    const pt = item.mapToItem(sheet,0,0);
                    return completeLabel(item,item.text) && item.width >= 48 && item.height >= 48 && pt.x >= -1 && pt.y >= -1
                        && pt.x + item.width <= sheet.width + 1 && pt.y + item.height <= sheet.height + 1;
                }), 1000, "all confirmation controls fit at large type");
                verify(!submit.enabled);
                mouseClick(submit);
                // An empty inhibitor list without authorization is not consent.
                mouseClick(refresh);
                tryCompare(read,"running",true);
                finishRequest(read,Object.assign(powerReport(kind),{allowed:false}));
                verify(!submit.enabled);
                mouseClick(cancel);
                tryCompare(sheet,"confirming",false);
                compare(write.serial,0);
                compare(scene.actions.length,0);
            }
        }
        function test_standalone_power_clear_refresh_can_supersede_old_inhibition_not_newer_revocation() {
            const {sheet,get,open,read,write} = nativePowerSheet(true);
            open("reboot");
            finishRequest(read,powerReport("reboot","block"));
            const submit = get("confirmStandaloneReboot");
            const refresh = get("refreshStandalonePower");
            verify(!submit.enabled);
            // The periodic capability snapshot can outlive the dialog. A
            // current reply from a manual check can clear that old blocker.
            mouseClick(refresh);
            finishRequest(read,powerReport("reboot"));
            verify(submit.enabled);
            scene.device = {powerCapabilities:{sessionVerified:true,available:true,suspend:false,
                reboot:false,powerOff:false,sessionBlocked:["reboot"],revision:2}};
            tryVerify(() => !submit.enabled);
            compare(write.serial,0);
            mouseClick(refresh);
            finishRequest(read,powerReport("reboot"));
            verify(submit.enabled);
            mouseClick(submit);
            tryCompare(write,"running",true);
            const worker = findChild(write,"bridgeWorker");
            compare(worker.command,["fixture-daemon","--helper","session","reboot","--check"]);
            write.expire(worker.ticket);
            finishRequest(write,powerReport("reboot"));
            verify(sheet.confirming && !submit.enabled);
            verify(get("sessionPowerStatus").text.includes("결과"),"unknown outcome must not invite an automatic retry");
            scene.device = {powerCapabilities:{sessionVerified:false,available:false,suspend:false,reboot:false,powerOff:false}};
            tryCompare(sheet,"confirming",false);
            compare(write.serial,1);
            compare(scene.actions.length,0);
        }
        function test_standalone_power_unknown_timeout_delay_and_late_refusal() {
            const {sheet,get,open,read,write} = nativePowerSheet();
            open("poweroff");
            const status = get("sessionPowerStatus");
            const submit = get("confirmStandalonePoweroff");
            const refresh = get("refreshStandalonePower");
            const worker = findChild(read,"bridgeWorker");
            read.expire(worker.ticket);
            finishRequest(read,powerReport("poweroff"));
            verify(!submit.enabled && status.text.includes("확인하지 못"),"late success after timeout is unknown");
            for (const bad of [powerReport("reboot"),null,
                    Object.assign(powerReport("poweroff"),{allowed:"yes"}),
                    Object.assign(powerReport("poweroff"),{enforced:false})]) {
                mouseClick(refresh);
                tryCompare(read,"running",true);
                finishRequest(read,bad);
                verify(!submit.enabled,"missing or invalid observation cannot authorize power");
            }
            compare(write.serial,0);
            mouseClick(refresh);
            finishRequest(read,powerReport("poweroff","delay"));
            verify(submit.enabled && status.text.includes("마무리"),"temporary delay is not a hard block");
            mouseClick(submit);
            tryCompare(write,"running",true);
            const checking = findChild(write,"bridgeWorker");
            checking.stdout.text = JSON.stringify({ok:false,error:"power-inhibited",value:powerReport("poweroff","block")});
            checking.stdout.streamFinished();
            checking.running = false;
            checking.exited(1,0);
            tryVerify(() => !write.running && status.text.includes("막고"));
            verify(sheet.confirming && !submit.enabled && refresh.enabled);
            verify(get("sessionPowerDetails").text.includes("저장 중"));
            mouseClick(submit);
            keyClick(Qt.Key_Escape);
            tryCompare(sheet,"confirming",false);
            compare(write.serial,1,"no retry or unchecked fallback after a new inhibitor");
            compare(scene.actions.length,0);
        }
        function test_standalone_power_canceled_inspection_cannot_enable_another_action() {
            const {sheet,get,open,read,write} = nativePowerSheet();
            open("reboot");
            tryCompare(read,"running",true);
            keyClick(Qt.Key_Escape);
            tryCompare(sheet,"confirming",false);
            tryCompare(get("session_reboot"),"activeFocus",true);
            open("poweroff");
            const worker = findChild(read,"bridgeWorker");
            worker.stdout.text = JSON.stringify({ok:true,value:powerReport("reboot")});
            worker.stdout.streamFinished();
            worker.running = false;
            worker.exited(0,0);
            tryVerify(() => read.running && read.serial === 2);
            compare(worker.command,["fixture-daemon","--helper","session-inhibitors","poweroff"]);
            verify(!get("confirmStandalonePoweroff").enabled);
            mouseClick(get("cancelStandalonePoweroff"));
            finishRequest(read,powerReport("poweroff"));
            verify(!sheet.confirming && !write.running);
            compare(write.serial,0);
            compare(scene.actions.length,0);
        }
        function test_display_draft_is_explicit_and_combined() {
            scene.standaloneMode = true;
            controls.infoExpanded = true;
            const preview = findChild(controls,"displayPreview");
            const ready = {canApply:true, expectedState:"a".repeat(64), outputs:[{name:"DP-1",rotation:"normal",scale:1}]};
            finishRequest(preview,ready);
            const worker = findChild(controls,"displayApply");
            const apply = findChild(controls,"displayDraftApply");
            verify(!apply.enabled);
            verify(controls.stageDisplay("--rotation","90"));
            verify(controls.stageDisplay("--scale",1.5));
            verify(apply.enabled);
            verify(!worker.running);
            verify(controls.displayRequest === null);
            controls.resetDisplayDraft();
            verify(!apply.enabled);
            verify(!worker.running);
            verify(controls.stageDisplay("--rotation","90"));
            verify(controls.stageDisplay("--scale",1.5));
            verify(controls.applyDisplayDraft());
            compare(worker.command.slice(-10),["--expected-state",ready.expectedState,"--apply","--gui-confirm","--output","DP-1","--scale","1.5","--rotation","90"]);
            compare(controls.displayRequest.scale,1.5);
            compare(controls.displayRequest.rotation,"90");
            verify(!controls.applyDisplayDraft());
            verify(!controls.stageDisplay("--scale",2));
            worker.stdout.read(JSON.stringify({event:"pending",seconds:15,output:"DP-1",transform:"90",scale:1.5}));
            compare(controls.remainingSeconds,15);
            verify(controls.answerDisplay(false));
            compare(worker.writes[worker.writes.length-1],"REVERT\n");
            worker.running=false;
            worker.exited(0,0);
            tryVerify(()=>preview.running);
            finishRequest(preview,ready);
            compare(controls.draftDisplayScale,1);
            compare(controls.draftDisplayRotation,"normal");
            verify(!apply.enabled);
            verify(controls.stageDisplay("--scale",2));
            controls.infoExpanded=false;
            verify(!controls.applyDisplayDraft());
            controls.infoExpanded=true;
            tryVerify(()=>preview.running);
            finishRequest(preview,ready);
            compare(controls.draftDisplayScale,1);
            verify(!apply.enabled);
        }
        function test_display_confirmation_keep_and_close() {
            scene.standaloneMode = true;
            controls.infoExpanded = true;
            const preview = findChild(controls,"displayPreview");
            const ready = {canApply:true, expectedState:"a".repeat(64), outputs:[{name:"DP-1", rotation:"normal", scale:1}]};
            finishRequest(preview, ready);
            const worker = findChild(controls,"displayApply");
            for (const keep of [true,false]) {
                controls.changeDisplay("--rotation", "90");
                compare(worker.command.slice(-8), ["--expected-state",ready.expectedState,"--apply","--gui-confirm","--output","DP-1","--rotation","90"]);
                worker.stdout.read(JSON.stringify({event:"pending",seconds:15,output:"DP-1",transform:"90",scale:1}));
                compare(controls.remainingSeconds,15);
                if (keep) controls.answerDisplay(true);
                else controls.infoExpanded = false;
                compare(worker.writes[worker.writes.length-1], keep ? "KEEP\n" : "REVERT\n");
                compare(controls.remainingSeconds,0);
                worker.running = false;
                worker.exited(0,0);
                if (keep) {
                    tryVerify(() => preview.running);
                    finishRequest(preview, ready);
                }
            }
        }
        function test_display_confirmation_keyboard_defaults_to_revert_and_restores_focus() {
            scene.standaloneMode = true;
            controls.infoExpanded = true;
            const preview = findChild(controls, "displayPreview");
            const ready = {canApply:true, expectedState:"a".repeat(64), outputs:[{name:"DP-1", rotation:"normal", scale:1}]};
            finishRequest(preview, ready);
            const worker = findChild(controls, "displayApply");
            for (const key of [Qt.Key_Return, Qt.Key_Escape, Qt.Key_Space]) {
                verify(controls.stageDisplay("--rotation", "90"));
                activate("displayDraftApply");
                verify(worker.running);
                const before = worker.writes.length;
                worker.stdout.read(JSON.stringify({event:"pending", seconds:15, output:"DP-1", transform:"90", scale:1}));
                const revert = findChild(controls, "displayRevert");
                const keep = findChild(controls, "displayKeep");
                verify(revert !== null && keep !== null);
                tryVerify(() => revert.activeFocus && revert.visible && revert.enabled);
                verify(revert.width >= 48 && revert.height >= 48);
                verify(keep.width >= 48 && keep.height >= 48);
                verify(!keep.activeFocus);
                keyClick(Qt.Key_Tab);
                verify(keep.activeFocus);
                keyClick(Qt.Key_Tab);
                verify(revert.activeFocus);
                if (key === Qt.Key_Escape) keep.forceActiveFocus(Qt.TabFocusReason);
                keyClick(key);
                compare(worker.writes.slice(before), ["REVERT\n"]);
                compare(controls.remainingSeconds, 0);
                verify(controls.infoExpanded);
                verify(!controls.answerDisplay(true));
                worker.stdout.read(JSON.stringify({event:"reverted"}));
                worker.running = false;
                worker.exited(0, 0);
                tryVerify(() => preview.running);
                finishRequest(preview, ready);
                const scale = findChild(controls, "displayDraftScale");
                tryVerify(() => scale.activeFocus);
            }
        }
        function test_display_closed_request_cannot_reopen_confirmation() {
            scene.standaloneMode = true;
            controls.infoExpanded = true;
            const preview = findChild(controls,"displayPreview");
            const ready = {canApply:true, expectedState:"b".repeat(64), outputs:[{name:"DP-1",rotation:"normal",scale:1}]};
            finishRequest(preview, ready);
            const worker = findChild(controls,"displayApply");
            const before = worker.writes.length;
            verify(controls.changeDisplay("--rotation","90"));
            controls.infoExpanded = false;
            controls.infoExpanded = true;
            worker.stdout.read(JSON.stringify({event:"pending",seconds:15,output:"DP-1",transform:"90",scale:1}));
            compare(controls.remainingSeconds,0);
            verify(!controls.answerDisplay(true));
            compare(worker.writes.slice(before),["REVERT\n"]);
            worker.stdout.read(JSON.stringify({event:"reverted"}));
            worker.running = false;
            worker.exited(0,0);
            tryVerify(() => preview.running);
            finishRequest(preview, ready);
            verify(controls.changeDisplay("--scale",1.25));
            worker.stdout.read(JSON.stringify({event:"pending",seconds:15,output:"OTHER",transform:"normal",scale:1.25}));
            compare(controls.remainingSeconds,0);
            compare(worker.writes[worker.writes.length-1],"REVERT\n");
            worker.running = false;
            worker.exited(1,0);
            tryVerify(() => preview.running);
            finishRequest(preview,ready);
        }
        function test_display_preview_from_closed_panel_is_discarded() {
            scene.standaloneMode = true;
            controls.infoExpanded = true;
            const preview = findChild(controls,"displayPreview");
            controls.infoExpanded = false;
            controls.infoExpanded = true;
            const row = {name:"DP-1",rotation:"normal",scale:1};
            const serial = preview.serial;
            const previewWorker = findChild(preview,"bridgeWorker");
            verify(previewWorker.running);
            previewWorker.stdout.text = JSON.stringify({ok:true,value:{canApply:true,expectedState:"a".repeat(64),outputs:[row]}});
            previewWorker.stdout.streamFinished();
            previewWorker.running = false;
            previewWorker.exited(0,0);
            tryVerify(() => preview.running && preview.serial > serial);
            compare(controls.editableOutput,null);
            finishRequest(preview,{canApply:true,expectedState:"b".repeat(64),outputs:[row]});
            compare(controls.displayExpectedState,"b".repeat(64));
            verify(controls.changeDisplay("--rotation","90"));
            const worker = findChild(controls,"displayApply");
            worker.stdout.read(JSON.stringify({event:"stale"}));
            worker.running = false;
            worker.exited(1,0);
            verify(controls.displayMessage.includes("바뀌었습니다"));
            tryVerify(() => preview.running);
            finishRequest(preview,{canApply:true,expectedState:"c".repeat(64),outputs:[row]});
        }
        function test_display_settings_choose_one_of_several_screens_and_mode() {
            scene.standaloneMode = true;
            controls.infoExpanded = true;
            const preview = findChild(controls,"displayPreview");
            const modes = ["3840x2160@59.997002","1920x1080@60.000000","1920x1080@50.000000"];
            const ready = {canApply:true, canChangeMode:true, expectedState:"d".repeat(64), outputs:[
                {name:"DP-1",rotation:"normal",scale:1},
                {name:"DP-2",rotation:"90",scale:1,make:"Dell Inc.",model:"DELL U2720Q",mode:modes[1],modes:modes}]};
            finishRequest(preview, ready);
            compare(controls.displayOutputs.length, 2);
            // The panel's own screen is edited first.
            compare(controls.editableOutput.name, "DP-1");
            const mode = findChild(controls, "displayDraftMode");
            verify(mode !== null && !mode.visible);
            const first = button("displaySelect-DP-1");
            verify(first.text.includes("이 화면"));
            verify(first.Accessible.checked);
            const second = activate("displaySelect-DP-2");
            verify(second.text.includes("DELL U2720Q"));
            compare(controls.selectedDisplayName, "DP-2");
            compare(controls.editableOutput.name, "DP-2");
            verify(second.Accessible.checked);
            verify(!first.Accessible.checked);
            compare(controls.draftDisplayRotation, "90");
            compare(controls.draftDisplayMode, modes[1]);
            tryVerify(() => mode.visible);
            verify(mode.height >= 48);
            compare(mode.count, 3);
            compare(mode.displayText, "1920 × 1080 · 60 Hz");
            verify(!controls.stageDisplay("--mode", "1280x720@60.000000"));
            verify(controls.stageDisplay("--mode", modes[2]));
            verify(findChild(controls,"displayDraftSummary").text.includes("1920 × 1080 · 50 Hz"));
            const worker = findChild(controls,"displayApply");
            activate("displayDraftApply");
            verify(worker.running);
            compare(worker.command.slice(-8), ["--expected-state",ready.expectedState,"--apply","--gui-confirm","--output","DP-2","--mode",modes[2]]);
            compare(controls.displayRequest.mode, modes[2]);
            // A pending change without the requested mode is not this change.
            const before = worker.writes.length;
            worker.stdout.read(JSON.stringify({event:"pending",seconds:15,output:"DP-2",transform:"90",scale:1}));
            compare(controls.remainingSeconds, 0);
            compare(worker.writes.slice(before), ["REVERT\n"]);
            worker.stdout.read(JSON.stringify({event:"reverted"}));
            worker.running = false;
            worker.exited(0,0);
            // The chosen screen survives the refresh that follows.
            tryVerify(() => preview.running);
            finishRequest(preview, ready);
            compare(controls.editableOutput.name, "DP-2");
            compare(controls.draftDisplayMode, modes[1]);
            verify(controls.stageDisplay("--mode", modes[0]));
            verify(controls.stageDisplay("--scale", 1.5));
            verify(controls.applyDisplayDraft());
            compare(worker.command.slice(-5), ["DP-2","--mode",modes[0],"--scale","1.5"]);
            worker.stdout.read(JSON.stringify({event:"pending",seconds:15,output:"DP-2",transform:"90",scale:1.5,mode:modes[0]}));
            compare(controls.remainingSeconds, 15);
            verify(!controls.selectDisplay("DP-1"));
            verify(controls.answerDisplay(true));
            compare(worker.writes[worker.writes.length-1], "KEEP\n");
            worker.stdout.read(JSON.stringify({event:"kept"}));
            worker.running = false;
            worker.exited(0,0);
            tryVerify(() => preview.running);
            // Without the capability no mode is offered; one screen needs no picker.
            finishRequest(preview, {canApply:true, canChangeMode:false, expectedState:"e".repeat(64), outputs:[ready.outputs[1]]});
            compare(controls.editableOutput.name, "DP-2");
            verify(!mode.visible);
            tryVerify(() => findChild(controls, "displaySelect-DP-2") === null);
            verify(!controls.stageDisplay("--mode", modes[0]));
            // One unusable row withholds every change: its token covers all rows.
            controls.refreshDisplay();
            tryVerify(() => preview.running);
            finishRequest(preview, Object.assign({}, ready, {outputs:[ready.outputs[0], {name:"DP 2", rotation:"normal", scale:1}]}));
            compare(controls.editableOutput, null);
            compare(controls.displayExpectedState, "");
            controls.selectedDisplayName = "";
        }
        function test_display_settings_place_one_screen_beside_another() {
            scene.standaloneMode = true;
            controls.infoExpanded = true;
            const preview = findChild(controls,"displayPreview");
            const ready = {canApply:true, canChangeMode:true, canArrange:true, expectedState:"f".repeat(64), outputs:[
                {name:"eDP-1",rotation:"normal",scale:1.5,mode:"2256x1504@59.999001",modes:["2256x1504@59.999001"],position:"0x0"},
                {name:"DP-2",rotation:"90",scale:1,mode:"1920x1080@60.000000",modes:["1920x1080@60.000000"],position:"1504x0"}]};
            finishRequest(preview, ready);
            activate("displaySelect-DP-2");
            compare(controls.editableOutput.name, "DP-2");
            const arrange = findChild(controls, "displayArrange");
            tryVerify(() => arrange.visible);
            // The current place is shown as chosen; every choice is a 48 px target.
            const right = button("displayPlace-right:eDP-1");
            verify(right.accent);
            verify(right.Accessible.checked);
            verify(right.Accessible.name.includes("eDP-1"));
            verify(!controls.displayDraftChange);
            const map = findChild(controls, "displayArrangePreview");
            verify(!map.visible);
            const left = activate("displayPlace-left:eDP-1");
            compare(controls.draftDisplayPlace, "left:eDP-1");
            verify(left.accent);
            verify(!right.accent);
            tryVerify(() => map.visible);
            verify(findChild(controls,"displayDraftSummary").text.includes("eDP-1의 왼쪽"));
            // Only a place beside another screen of this preview.
            verify(!controls.stageDisplay("--place", "left:DP-2"));
            verify(!controls.stageDisplay("--place", "middle:eDP-1"));
            verify(!controls.stageDisplay("--place", "left:HDMI-A-1"));
            const worker = findChild(controls,"displayApply");
            activate("displayDraftApply");
            verify(worker.running);
            compare(worker.command.slice(-6), ["--apply","--gui-confirm","--output","DP-2","--place","left:eDP-1"]);
            compare(controls.displayRequest.place, "left:eDP-1");
            // A pending change that does not name the placement is not this change.
            const before = worker.writes.length;
            worker.stdout.read(JSON.stringify({event:"pending",seconds:15,output:"DP-2",transform:"90",scale:1}));
            compare(controls.remainingSeconds, 0);
            compare(worker.writes.slice(before), ["REVERT\n"]);
            worker.stdout.read(JSON.stringify({event:"reverted"}));
            worker.running = false;
            worker.exited(0,0);
            tryVerify(() => preview.running);
            finishRequest(preview, ready);
            compare(controls.editableOutput.name, "DP-2");
            compare(controls.draftDisplayPlace, null);
            verify(controls.stageDisplay("--place", "above:eDP-1"));
            verify(controls.applyDisplayDraft());
            worker.stdout.read(JSON.stringify({event:"pending",seconds:15,output:"DP-2",transform:"90",scale:1,place:"above:eDP-1"}));
            compare(controls.remainingSeconds, 15);
            verify(controls.answerDisplay(true));
            compare(worker.writes[worker.writes.length-1], "KEEP\n");
            worker.stdout.read(JSON.stringify({event:"kept"}));
            worker.running = false;
            worker.exited(0,0);
            tryVerify(() => preview.running);
            // Without the helper's word no placement is offered.
            finishRequest(preview, Object.assign({}, ready, {canArrange:false}));
            compare(controls.editableOutput.name, "DP-2");
            verify(!arrange.visible);
            verify(!controls.stageDisplay("--place", "left:eDP-1"));
            controls.selectedDisplayName = "";
        }
        function answerSwitchUserCheck(value) {
            const check = findChild(controls, "standaloneSwitchUserCheck");
            tryVerify(() => check.running);
            const worker = findChild(check, "bridgeWorker");
            compare(worker.command, ["/test/marshmallow-daemon", "--helper", "session", "switch-user", "--check"]);
            finishRequest(check, value);
        }
        function finishSessionReply(request, reply, code) {
            const worker = findChild(request, "bridgeWorker");
            worker.stdout.text = JSON.stringify(reply);
            worker.stdout.streamFinished();
            worker.running = false;
            worker.exited(code, 0);
            tryVerify(() => !request.running);
        }
        function test_switch_user_is_offered_only_after_the_check_and_asks_the_daemon_once() {
            const request = findChild(controls, "standaloneSessionRequest");
            const daemon = request.daemon;
            request.daemon = "/test/marshmallow-daemon";
            // The capability list never offers it by itself.
            scene.sessionActions = ["lock", "switch-user", "logout"];
            try {
                // Every opening of the standalone sheet asks --check once.
                scene.standaloneMode = true;
                wait(20);
                const button = findChild(controls, "session_switch-user");
                verify(button !== null);
                verify(!button.visible, "hidden without the daemon's --check");
                // No display manager route: hidden, with the reason kept for 점검.
                answerSwitchUserCheck({available:false, manager:null, localSession:true, locker:true});
                verify(!button.visible);
                compare(controls.sessionActions.indexOf("switch-user"), -1);
                // Without swaylock and without the Marshmallow lock there is nothing to lock with.
                controls.checkSwitchUser();
                answerSwitchUserCheck({available:true, manager:"gdm", localSession:true, locker:false});
                verify(!button.visible);
                controls.checkSwitchUser();
                answerSwitchUserCheck({available:true, manager:"gdm", localSession:true, locker:true});
                tryVerify(() => button.visible);
                verify(button.width >= 48 && button.height >= 48);
                compare(button.label, "사용자 전환");
                activate("session_switch-user");
                verify(controls.switchUserConfirmation);
                compare(findChild(controls, "sessionConfirmMessage").text,
                    "화면을 잠근 뒤 로그인 화면을 엽니다. 열린 앱은 이 세션에 그대로 남습니다.");
                compare(findChild(controls, "confirmStandaloneSwitchUser").text, "사용자 전환");
                verify(findChild(controls, "cancelStandaloneSwitchUser").activeFocus, "keyboard users land on 취소");
                verify(!request.running, "nothing is sent before the confirmation");
                keyClick(Qt.Key_Space);
                verify(!controls.switchUserConfirmation);
                verify(!request.running);
                activate("session_switch-user");
                activate("confirmStandaloneSwitchUser");
                verify(!controls.switchUserConfirmation);
                verify(request.running);
                compare(findChild(request, "bridgeWorker").command,
                    ["/test/marshmallow-daemon", "--helper", "session", "switch-user", "--confirm"]);
                compare(scene.actions.length, 0, "never the generic session route");
                // A refusal is shown as the daemon wrote it. Only --check is read again.
                finishSessionReply(request, {ok:false, error:"switch-user-unsupported",
                    message:"이 시스템의 로그인 관리자에서 사용자 전환 경로를 찾지 못해 잠그거나 전환하지 않았습니다."}, 1);
                compare(scene.actionMessage, "이 시스템의 로그인 관리자에서 사용자 전환 경로를 찾지 못해 잠그거나 전환하지 않았습니다.");
                tryVerify(() => !button.visible);
                answerSwitchUserCheck({available:false, manager:null, localSession:true, locker:true});
                wait(50);
                verify(!request.running, "no automatic retry");
                verify(!button.visible);
            } finally {
                request.daemon = daemon;
            }
        }
        function test_switch_user_with_the_marshmallow_lock_waits_for_a_secure_lock() {
            scene.sessionActions = ["lock", "logout"];
            const router = {nativeEffective:true, lockState:"unlocked", locks:0,
                            lockForSleep() { this.locks++; if (this.lockState === "unlocked") this.lockState = "pending"; return this.lockState; }};
            scene.lockRouter = router;
            const request = findChild(controls, "standaloneSessionRequest");
            const daemon = request.daemon;
            request.daemon = "/test/marshmallow-daemon";
            try {
                scene.standaloneMode = true;
                const button = findChild(controls, "session_switch-user");
                // swaylock is not needed when the shell locks itself.
                answerSwitchUserCheck({available:true, manager:"display-manager", localSession:true, locker:false});
                tryVerify(() => button.visible);
                activate("session_switch-user");
                activate("confirmStandaloneSwitchUser");
                compare(router.locks, 1);
                verify(controls.switchUserLocking);
                wait(250);
                verify(!request.running, "the daemon is asked only after the compositor confirmed the lock");
                router.lockState = "secure";
                tryVerify(() => request.running);
                verify(!controls.switchUserLocking);
                const command = findChild(request, "bridgeWorker").command;
                compare(command.slice(0, 4), ["/test/marshmallow-daemon", "--helper", "session", "switch-user-locked"]);
                verify(command[4].endsWith("/companion-shell/shell.qml"), command[4]);
                compare(command[5], "--confirm");
                compare(command.length, 6);
                finishSessionReply(request, {ok:true, value:{requested:true, manager:"display-manager", locked:true}}, 0);
                compare(router.locks, 1, "locked once, never unlocked or retried");
                // A lock that cannot be taken asks nothing.
                router.lockState = "unavailable";
                activate("session_switch-user");
                activate("confirmStandaloneSwitchUser");
                verify(!request.running);
                verify(!controls.switchUserLocking);
                compare(scene.actionMessage, "화면 잠금을 확인하지 못해 사용자를 전환하지 않았습니다.");
            } finally {
                request.daemon = daemon;
                scene.lockRouter = null;
            }
        }
        function test_suspend_requires_fresh_confirmation_and_capability() {
            scene.standaloneMode=true;
            scene.sessionActions=["lock","logout","suspend"];
            activate("session_suspend");
            verify(controls.suspendConfirmation);
            compare(scene.actions.length,0);
            activate("cancelStandaloneSuspend");
            verify(!controls.suspendConfirmation);
            activate("session_suspend");
            scene.sessionActions=["lock","logout"];
            verify(!controls.suspendConfirmation);
            scene.sessionActions=["lock","logout","suspend"];
            activate("session_suspend");
            activate("confirmStandaloneSuspend");
            const request = findChild(controls, "standaloneSessionRequest");
            const worker = findChild(request, "bridgeWorker");
            compare(worker.command.slice(-4), ["session","suspend",String(config.paper),String(config.berry)]);
            finishRequest(request, null);
            verify(!controls.suspendConfirmation);
        }
        function radioNamed(item, name) {
            if (!item) return null;
            if (item.Accessible && item.Accessible.role === Accessible.RadioButton && item.Accessible.name === name) return item;
            for (const child of item.children) {
                const match = radioNamed(child, name);
                if (match) return match;
            }
            return null;
        }
        function test_power_profile_buttons_follow_supported_values() {
            scene.device = {powerProfile:"balanced",powerProfiles:["power-saver","balanced"]};
            wait(20);
            const track = findChild(controls, "powerModeControl");
            verify(track && track.visible);
            compare(track.options.map(option => option[1]), ["절전", "균형"], "only supported profiles, in a fixed order");
            const saver = radioNamed(track, "절전");
            const balanced = radioNamed(track, "균형");
            verify(saver !== null && balanced !== null);
            verify(radioNamed(track, "성능") === null);
            verify(balanced.Accessible.checked);
            verify(!saver.Accessible.checked);
            saver.forceActiveFocus(Qt.TabFocusReason);
            verify(saver.activeFocus, "focus " + saver);
            keyClick(Qt.Key_Space);
            compare(scene.actions[0],{action:"power-profile",value:"power-saver"});
            scene.device = {powerProfile:"power-saver",powerProfiles:["power-saver","balanced"]};
            verify(saver.Accessible.checked);
            verify(!balanced.Accessible.checked);
            scene.device = {powerProfile:"balanced",powerProfiles:["power-saver","balanced","performance"]};
            compare(track.options.map(option => option[0]), ["power-saver", "balanced", "performance"]);
        }
        function test_power_profile_blocks_busy_and_shows_verified_feedback() {
            scene.device = {powerProfile:"balanced",powerProfiles:["power-saver","balanced"]};
            const track = findChild(controls,"powerModeControl");
            const status = findChild(controls,"powerModeStatus");
            verify(track.enabled);
            scene.powerProfileBusy = true;
            verify(!track.enabled);
            verify(status.visible);
            verify(status.text.includes("앞선 작업"));
            verify(!controls.choosePower("power-saver"));
            compare(scene.actions.length,0);
            scene.powerProfileBusy = false;
            scene.deviceState.powerProfileMessage = "전원 모드를 변경하지 못했습니다. 다시 시도하세요.";
            verify(status.text.includes("변경하지 못했습니다"));
            compare(track.current,"balanced");
            controls.choosePower("power-saver");
            compare(scene.actions.length,1);
            compare(track.current,"balanced");
            scene.device = {powerProfile:"power-saver",powerProfiles:["power-saver","balanced"]};
            scene.deviceState.powerProfileMessage = "전원 모드를 변경했습니다.";
            compare(track.current,"power-saver");
            compare(status.text,"전원 모드를 변경했습니다.");
        }
        // Power mode and keep-awake appear once even when the session helper
        // also offers them: the clipboard card no longer repeats them.
        function test_clipboard_keyboard_route_focuses_without_recording() {
            controls.height = 320;
            const extras = createTemporaryObject(extrasComponent, root);
            verify(extras !== null);
            scene.sessionExtras = extras;
            verify(findChild(controls, "sessionExtrasLoader").item === null, "closed card is not constructed");
            scene.sessionExtrasFocusRequested = true;
            scene.sessionExtrasRequest++;
            tryVerify(() => findChild(controls, "sessionExtrasLoader").item !== null);
            const start = findChild(controls, "clipboardRecordingToggle");
            tryVerify(() => controls.moreExpanded && start.activeFocus);
            verify(!extras.recording);
            verify(!findChild(extras, "clipboardWatcher").running);
            verify(start.width >= 48 && start.height >= 48);

            // Supply session-local observations without starting wl-paste.
            extras.recording = true;
            extras.recordingReady = true;
            extras.clipboardHistory = {pinned: [], recent: ["한글 기록"]};
            scene.sessionExtrasRequest++;
            const search = findChild(controls, "clipboardHistorySearch");
            verify(search !== null);
            tryVerify(() => search.activeFocus);
            verify(search.width >= 48 && search.height >= 48);
            tryVerify(() => {
                const y = search.mapToItem(controls, 0, 0).y;
                return y >= -1 && y + search.height <= controls.height + 1;
            });
            search.text = "없는 기록";
            tryCompare(findChild(controls, "clipboardEmptyState"), "visible", true);
            compare(findChild(controls, "clipboardEmptyState").text, "일치하는 기록이 없습니다.");
            search.text = "";
            tryCompare(findChild(controls, "clipboardEmptyState"), "visible", false);
            extras.clipboardHistory = {pinned: [], recent: []};
            tryCompare(findChild(controls, "clipboardEmptyState"), "visible", true);
            compare(findChild(controls, "clipboardEmptyState").text, "복사한 텍스트가 여기에 표시됩니다.");
            verify(!findChild(extras, "clipboardWatcher").running);
            extras.recordingReady = false;
            extras.recording = false;
            // Leave focus on a persistent control before removing the fixture.
            button("moreShortcutsToggle").forceActiveFocus(Qt.TabFocusReason);
            scene.sessionExtrasFocusRequested = false;
            scene.sessionExtrasRequest = 0;
            scene.sessionExtras = null;
            controls.moreExpanded = false;
            tryCompare(findChild(controls, "sessionExtrasLoader"), "item", null);
        }

        function test_session_helper_power_and_keep_awake_are_not_duplicated() {
            const extras = createTemporaryObject(extrasComponent, root);
            verify(extras !== null);
            scene.sessionExtras = extras;
            controls.moreExpanded = true;
            tryVerify(() => findChild(controls, "sessionExtrasLoader").item !== null);
            const card = findChild(controls, "sessionExtrasLoader").item;
            verify(extras.powerViewers.includes(controls), "the control center watches the helper's profiles");
            verify(!extras.powerViewers.includes(card));
            verify(findChild(card, "keepAwakeToggle") === null, "no second keep-awake switch");
            extras.power = {profiles: ["power-saver", "balanced", "performance"], active: "balanced"};
            const track = findChild(controls, "powerModeControl");
            compare(track.options.length, 3);
            compare(track.current, "balanced");
            // The bridge's own reading wins and the helper stops polling.
            scene.device = {powerProfile: "performance", powerProfiles: ["balanced", "performance"]};
            compare(track.current, "performance");
            verify(!extras.powerViewers.includes(controls));
            scene.device = null;
            verify(extras.powerViewers.includes(controls));

            const lease = findChild(extras, "awakeLease");
            compare(findChild(controls, "keepAwakeOff").Accessible.checked, true);
            activate("keepAwake-30");
            verify(extras.awakeRequested);
            compare(lease.command[lease.command.length - 1], "30");
            verify(findChild(controls, "keepAwake-30").Accessible.checked);
            verify(!findChild(controls, "keepAwake-15").enabled, "one request at a time");
            lease.stdout.read(JSON.stringify({ready: true}));
            verify(findChild(controls, "keepAwakeStatus").text.indexOf("분 뒤 꺼집니다") >= 0);
            activate("keepAwakeOff");
            verify(!extras.awakeRequested);
            lease.running = false;
            scene.sessionExtras = null;
            verify(!extras.powerViewers.includes(controls));
        }
        function test_compact_shortcuts_keep_their_keyboard_routes_and_session_actions() {
            scene.captureReady = true;
            scene.pairingVerified = true;
            scene.notify = {count: 2};
            scene.sessionActions = ["lock", "logout", "reboot", "shutdown"];
            controls.width = 240;
            wait(20);
            const grid = findChild(controls, "shellPageShortcuts");
            compare(grid.columns, 2);
            const footer = findChild(controls, "sessionFooter");
            for (const [index, action] of scene.sessionActions.entries()) {
                const session = activate("session_" + action);
                verify(session.mapToItem(controls, session.width, session.height).x <= controls.width);
                let owner = session.parent;
                while (owner && owner !== footer) owner = owner.parent;
                verify(owner === footer, action + " lives in the pinned footer");
                compare(scene.actions[index], {action: "session", value: action});
            }
            const primary = [
                ["notificationCenter", "알림", "notifications"], ["openMemo", "메모", "memo"],
                ["openTasks", "할 일", "tasks"], ["captureScreen", "화면 캡처", "capture"],
                ["appearanceTab", "모양 바꾸기", "appearance"], ["openTips", "쓰는 법", "tips"]
            ];
            button(primary[0][0]).forceActiveFocus(Qt.TabFocusReason);
            for (const [name, text, destination] of primary) {
                const shortcut = button(name);
                compare(shortcut.text, text);
                verify(shortcut.activeFocus, name + " receives Tab focus");
                verify(shortcut.mapToItem(controls, shortcut.width, 0).x <= controls.width);
                keyClick(Qt.Key_Return);
                compare(scene.page, destination);
                keyClick(Qt.Key_Tab);
            }
            const more = button("moreShortcutsToggle");
            verify(more.activeFocus, "더 보기 follows the primary tiles");
            const hasExpandedState = typeof more.Accessible.expanded === "boolean";
            verify(hasExpandedState ? more.Accessible.expandable : more.Accessible.checkable);
            compare(hasExpandedState ? more.Accessible.expanded : more.Accessible.checked, false);
            keyClick(Qt.Key_Return);
            verify(controls.moreExpanded);
            compare(hasExpandedState ? more.Accessible.expanded : more.Accessible.checked, true);
            keyClick(Qt.Key_Tab);
            const secondary = [
                ["openTools", "빠른 도구", "tools"], ["openWeather", "날씨와 배경", "weather"],
                ["openAppLab", "앱 꾸미기", "app-lab"], ["openPairing", "두 창 나란히", "windows"]
            ];
            for (const [name, text, destination] of secondary) {
                const shortcut = button(name);
                compare(shortcut.text, text);
                verify(shortcut.activeFocus, name + " receives Tab focus");
                // The newly visible layout may finish on a later polish pass.
                // Still require the entire target to fit, without relaxing the bound.
                tryVerify(() => shortcut.mapToItem(controls, shortcut.width, 0).x <= controls.width,
                          1000, name + " fits the compact control centre");
                keyClick(Qt.Key_Return);
                compare(scene.page, destination);
                keyClick(Qt.Key_Tab);
            }
            verify(scene.pairingRequested);
            verify(findChild(controls, "openDock") === null, "the app bar has its own gesture and key");
            compare(scene.actions.length, 4);
        }
        function test_shortcuts_show_two_rows_at_normal_width_and_reflow_for_large_type() {
            scene.notify = {count: 2};
            controls.width = 368;
            const grid = findChild(controls, "shellPageShortcuts");
            tryCompare(grid, "columns", 3);
            const notifications = button("notificationCenter");
            const capture = button("captureScreen");
            compare(button("openTasks").y, notifications.y);
            verify(capture.y > notifications.y);
            compare(button("openTips").y, capture.y);
            verify(notifications.stacked);
            for (const id of ["notificationCenter", "openMemo", "openTasks", "captureScreen", "appearanceTab", "openTips"]) {
                const tile = button(id);
                verify(tile.width >= 48 && tile.height >= 48);
                verify(tile.mapToItem(controls, tile.width, 0).x <= controls.width);
            }
            config.textScale = 1.3;
            tryCompare(grid, "columns", 2);
            verify(!notifications.stacked);
            verify(button("openTips").mapToItem(controls, button("openTips").width, 0).x <= controls.width);
        }
        function verifyShortcutCue(sheet, id, after, pointer) {
            const view = findChild(sheet, "controlsScroller");
            const cue = findChild(sheet, "dropLine_" + id);
            const carry = findChild(sheet, "shortcutCarry");
            compare(sheet.dropShortcutId, id);
            compare(sheet.dropShortcutAfter, after);
            compare(carry.visible, pointer);
            for (const item of pointer ? [cue, carry] : [cue]) {
                verify(item.visible && item.width > 0 && item.height > 0);
                const pos = item.mapToItem(view, 0, 0);
                verify(pos.x >= 0 && pos.x + item.width <= view.width, item.objectName);
                verify(pos.y >= 0 && pos.y + item.height <= view.height, item.objectName);
            }
            const row = findChild(sheet, "editRow_" + id);
            const mid = row.mapToItem(view, 0, row.height / 2).y;
            const y = cue.mapToItem(view, 0, 0).y;
            verify(after ? y > mid : y + cue.height < mid, id);
        }
        function test_shortcut_editor_keyboard_drop_preserves_pending_edits() {
            controls.height = 340; // Force Home and End to reveal opposite viewport edges.
            controls.width = 232; // 280px sheet with large text
            config.textScale = 1.3;
            activate("editShortcuts");
            const initial = controls.shortcutOrder.slice();
            verify(!button("drag_pairing").enabled);
            verify(!button("drag_remote").enabled);
            compare(findChild(controls, "slot_pairing").text, "현재 사용 불가");
            for (const id of initial) {
                const handle = button("drag_" + id);
                const visibility = button("visibility_" + id);
                const left = handle.mapToItem(controls, 0, 0).x;
                const right = visibility.mapToItem(controls, 0, 0).x;
                verify(left >= 0 && left + handle.width <= right && right + visibility.width <= controls.width, id);
                verify(!findChild(controls, "slot_" + id).truncated, id);
                for (const prefix of ["first_", "earlier_", "later_"])
                    compare(findChild(controls, prefix + id), null, "no directional reorder buttons");
            }

            // Hide the leading item, then pick up weather before storage replies.
            activate("visibility_notifications");
            tryVerify(() => controls.hiddenShortcuts.includes("notifications"));
            verify(!button("drag_notifications").enabled);
            compare(findChild(controls, "slot_notifications").text, "숨김");
            compare(findChild(controls, "slot_memo").text, "바로 가기 1");
            verify(controls.focusControl("drag_weather"));
            keyClick(Qt.Key_Return, Qt.ControlModifier);
            compare(controls.dragShortcutId, "");
            keyClick(Qt.Key_Space);
            compare(controls.dragShortcutId, "weather");
            keyClick(Qt.Key_End);
            verifyShortcutCue(controls, controls.visibleShortcuts[controls.visibleShortcuts.length - 1], true, false);
            keyClick(Qt.Key_Home);
            verifyShortcutCue(controls, "memo", false, false);
            compare(controls.shortcutOrder, initial, "preview must not commit a reorder");
            keyClick(Qt.Key_Escape);
            compare(controls.dragShortcutId, "");
            compare(controls.shortcutOrder, initial);
            const weather = button("drag_weather");
            const view = findChild(controls, "controlsScroller");
            tryVerify(() => weather.activeFocus && weather.mapToItem(view, 0, 0).y >= 0
                && weather.mapToItem(view, 0, weather.height).y <= view.height);

            // A remote's Select key lifts once; it must not also drop at once.
            keyClick(Qt.Key_Select);
            compare(controls.dragShortcutId, "weather");
            keyClick(Qt.Key_Escape);
            compare(controls.dragShortcutId, "");
            tryVerify(() => weather.activeFocus);

            keyClick(Qt.Key_Return);
            keyClick(Qt.Key_Home);
            keyClick(Qt.Key_Space);
            tryVerify(() => button("drag_weather").activeFocus);
            compare(controls.shortcutOrder.slice(0, 3), ["notifications", "weather", "memo"]);
            compare(controls.hiddenShortcuts, ["notifications"]);
            compare(controls.visibleShortcuts[0], "weather");
            compare(findChild(controls, "slot_weather").text, "바로 가기 1");
            compare(visibleTiles(findChild(controls, "shellPageShortcuts"))[0].objectName, "openWeather");
            const store = findChild(config, "settingsStore");
            store.finishSave();
            tryVerify(() => config.pendingOptions !== null);
            store.finishSave();
            tryVerify(() => !config.savingSettings);
            compare(config.controlCenterHidden, ["notifications"]);
            compare(config.controlCenterShortcuts.slice(0, 3), ["notifications", "weather", "memo"]);
            activate("resetShortcuts");
            store.finishSave();
            tryVerify(() => !config.savingSettings);
            compare(controls.shortcutOrder, initial);
            compare(controls.hiddenShortcuts, []);
        }
        function test_shortcut_editor_moves_hides_and_restores() {
            activate("editShortcuts");
            const editor = findChild(controls, "shortcutEditor");
            compare(editor.reveal, 1);
            verify(!button("visibility_appearance").enabled);
            verify(!button("visibility_tips").enabled);
            verify(button("drag_appearance").enabled && button("drag_tips").enabled);

            verify(controls.focusControl("drag_tools"));
            const handle = button("drag_tools");
            const target = button("editRow_tips");
            const view = findChild(controls, "controlsScroller");
            tryVerify(() => handle.mapToItem(view, 0, handle.height).y <= view.height);
            const drop = target.mapToItem(root, target.width / 2, target.height / 4);
            mousePress(handle);
            mouseMove(root, drop.x, drop.y, 20);
            tryCompare(controls, "dropShortcutId", "tips");
            verifyShortcutCue(controls, "tips", false, true);
            compare(controls.visibleShortcuts[5], "tips");
            mouseRelease(root, drop.x, drop.y);
            tryCompare(controls, "dragShortcutId", "");
            compare(view.interactionLocks, 0);
            tryVerify(() => button("drag_tools").activeFocus);
            keyClick(Qt.Key_Tab);
            verify(button("visibility_tools").activeFocus, "Tab continues from the moved row");
            const grid = findChild(controls, "shellPageShortcuts");
            compare(visibleTiles(grid).map(tile => tile.objectName),
                ["notificationCenter", "openMemo", "openTasks", "captureScreen", "appearanceTab", "openTools"]);
            verify(controls.focusControl("openTips"));
            verify(controls.moreExpanded);

            activate("visibility_memo");
            verify(!controls.focusControl("openMemo"));
            compare(visibleTiles(grid)[5].objectName, "openTips");
            verify(!button("drag_memo").enabled);
            activate("drag_tasks");
            keyClick(Qt.Key_Up);
            keyClick(Qt.Key_Return);
            tryVerify(() => button("drag_tasks").activeFocus);
            compare(controls.visibleShortcuts[0], "tasks");
            keyClick(Qt.Key_Space);
            keyClick(Qt.Key_Down);
            keyClick(Qt.Key_Return);
            tryVerify(() => button("drag_tasks").activeFocus);
            compare(controls.visibleShortcuts[1], "tasks");

            activate("resetShortcuts");
            const store = findChild(config, "settingsStore");
            store.finishSave();
            tryVerify(() => config.pendingOptions !== null);
            store.finishSave();
            verify(!config.savingSettings);
            compare(config.controlCenterHidden, []);
            compare(config.controlCenterShortcuts, ["notifications", "memo", "tasks", "capture", "appearance", "tips"]);
            compare(visibleTiles(grid)[1].objectName, "openMemo");
            compare(visibleTiles(grid)[5].objectName, "openTips");
            activate("editShortcuts");
            compare(editor.reveal, 0);
        }
        function test_shortcut_editor_drag_rejects_unavailable_rows_and_stops_edge_scroll() {
            controls.height = 340;
            activate("editShortcuts");
            verify(controls.focusControl("drag_weather"));
            const handle = button("drag_weather");
            const unavailable = button("editRow_remote");
            const view = findChild(controls, "controlsScroller");
            tryVerify(() => handle.mapToItem(view, 0, handle.height).y <= view.height);
            const initial = controls.shortcutOrder.slice();
            const invalid = unavailable.mapToItem(root, unavailable.width / 2, unavailable.height / 2);
            mousePress(handle);
            mouseMove(root, invalid.x, invalid.y, 20);
            compare(controls.dragShortcutId, "weather");
            compare(controls.dropShortcutId, "");
            mouseRelease(root, invalid.x, invalid.y);
            compare(controls.dragShortcutId, "");
            compare(controls.shortcutOrder, initial);

            const edge = view.mapToItem(root, view.width / 2, view.height - 8);
            const start = view.contentY;
            mousePress(handle);
            mouseMove(root, edge.x, edge.y, 20);
            tryVerify(() => view.contentY > start);
            mouseRelease(root, controls.width + 10, edge.y);
            compare(controls.dragShortcutId, "");
            compare(view.interactionLocks, 0);
            verify(view.interactive && !config.savingSettings);
            compare(controls.shortcutOrder, initial);
        }
        function test_shortcut_editor_touch_drop_and_outside_cancel() {
            const sheet = controlPage(false, 320);
            const get = name => findChild(sheet, name);
            verify(sheet.focusControl("editShortcuts"));
            keyClick(Qt.Key_Return);
            tryVerify(() => get("drag_notifications") !== null);
            compare(get("slot_notifications").text, "상단");
            const view = get("controlsScroller");
            const first = get("drag_notifications");
            const target = get("editRow_tasks");
            verify(sheet.focusControl("drag_tasks"));
            tryVerify(() => target.mapToItem(view, 0, target.height).y <= view.height);
            const initial = sheet.shortcutOrder.slice();
            const drop = target.mapToItem(root, target.width / 2, target.height * 3 / 4);
            mouseClick(first);
            compare(sheet.dragShortcutId, "");
            mousePress(first);
            mouseMove(root, drop.x, drop.y, 20);
            tryCompare(sheet, "dropShortcutId", "tasks");
            mouseRelease(root, sheet.width + 10, drop.y);
            tryCompare(sheet, "dragShortcutId", "");
            compare(sheet.shortcutOrder, initial);
            verify(!config.savingSettings);

            const finger = touchEvent(root);
            finger.press(0, first, first.width / 2, first.height / 2).commit();
            finger.move(0, root, drop.x, drop.y).commit();
            tryCompare(sheet, "dropShortcutId", "tasks");
            verifyShortcutCue(sheet, "tasks", true, true);
            compare(sheet.shortcutOrder, initial);
            finger.release(0, root, drop.x, drop.y).commit();
            tryCompare(sheet, "dragShortcutId", "");
            compare(sheet.visibleShortcuts.slice(0, 3), ["memo", "tasks", "notifications"]);
            tryVerify(() => get("drag_notifications").activeFocus);
            keyClick(Qt.Key_Tab);
            verify(get("visibility_notifications").activeFocus, "Tab continues after a finger drop");
            verify(!sheet.foldedShortcuts && view.interactive);
            compare(view.interactionLocks, 0);
            findChild(config, "settingsStore").finishSave();
            tryVerify(() => !config.savingSettings);
            compare(config.controlCenterShortcuts.slice(0, 3), ["memo", "tasks", "notifications"]);
        }
        function test_held_controls_follow_palette_changes() {
            scene.device = {wifi: {enabled: true, name: "우리 집"}, wifiList: [{name: "우리 집", active: true}]};
            activate("wifiSettings");
            for (const [name, token] of [["wifiToggle", "pressedStrong"], ["wifiProfile_우리 집", "pressed"], ["openMemo", "pressed"]]) {
                verify(controls.focusControl(name));
                const item = button(name);
                keyPress(Qt.Key_Space);
                verify(item.down);
                compare(item.background.color, config[token]);
                const previous = config[token].toString();
                config.pressColorMode = "custom";
                config.customPressColor = config.customPressColor === "#238566" ? "#764180" : "#238566";
                verify(config[token].toString() !== previous);
                compare(item.background.color, config[token]);
                keyRelease(Qt.Key_Space);
            }
        }
        function visibleTiles(grid) {
            return grid.children.filter(item => item.visible && item.objectName !== "" && item.symbol !== undefined);
        }
        function test_three_short_tiers_with_six_primary_tiles_and_distinct_icons() {
            // Check hidden controls as well as visible ones, even in isolation.
            controls.buildDisclosures();
            scene.notify = {count: 0};
            scene.pairingVerified = true;
            scene.device = {wifi: {enabled: true, name: "우리 집"}, sound: {value: 40, muted: false}};
            scene.modules = ["kcm_kscreen"];
            wait(20);
            const headers = ["connectionHeader", "nowHeader", "shortcutsHeader"].map(name => findChild(controls, name));
            compare(headers.map(header => header.text), ["연결과 소리", "지금", "바로 가기"]);
            for (const header of headers) {
                verify(header.visible);
                compare(header.Accessible.role, Accessible.Heading);
            }
            verify(headers[0].mapToItem(controls, 0, 0).y < headers[1].mapToItem(controls, 0, 0).y);
            verify(headers[1].mapToItem(controls, 0, 0).y < headers[2].mapToItem(controls, 0, 0).y);
            const primary = visibleTiles(findChild(controls, "shellPageShortcuts"));
            verify(primary.length <= 6, "at most six primary tiles: " + primary.length);
            for (const name of ["openTools", "openWeather", "openAppLab", "openPairing"]) {
                const tile = findChild(controls, name);
                verify(!tile.visible, name + " waits behind 더 보기");
            }
            controls.moreExpanded = true;
            const tiles = primary.concat(visibleTiles(findChild(controls, "secondaryShortcuts")));
            const symbols = tiles.map(tile => tile.symbol);
            compare(new Set(symbols).size, symbols.length, "no two tiles share an icon: " + symbols.join(", "));
            // Idle, with no media, the timer is a single slim row.
            const timer = findChild(controls, "timerCard");
            verify(timer.height <= 64, "idle timer row stays slim: " + timer.height);
            verify(!findChild(controls, "focusStart").visible);
            verify(!findChild(controls, "kcm_kscreen").visible, "device information starts closed");
            compare(findChild(controls, "deviceInfoToggle").text, "기기 정보와 문제 해결");
        }
        function test_focus_control_opens_the_section_that_holds_the_target() {
            controls.height = 260;
            scene.modules = ["kcm_kscreen"];
            wait(20);
            verify(!controls.moreExpanded && !controls.infoExpanded);
            verify(controls.focusControl("openWeather"));
            verify(controls.moreExpanded, "더 보기 opens for a target inside it");
            verify(findChild(controls, "openWeather").activeFocus);
            verify(controls.focusControl("kcm_kscreen"));
            verify(controls.infoExpanded, "기기 정보와 문제 해결 opens for a target inside it");
            const target = findChild(controls, "kcm_kscreen");
            tryVerify(() => {
                const y = target.mapToItem(controls, 0, 0).y;
                return y >= -1 && y + target.height <= controls.height + 1;
            }, 1000, "the target is scrolled into view");
            verify(controls.focusControl("focusStart"));
            verify(findChild(controls, "timerCard").optionsOpen, "the timer's choices open too");
            compare(scene.actions.length, 0, "focusing never activates");
        }
        function test_sections_open_with_scale_and_slide_motion() {
            config.applyOptions(config.normalized({animationsEnabled: true, motionDistance: 12}));
            const section = findChild(controls, "moreShortcuts");
            compare(section.reveal, 0);
            verify(!section.visible);
            controls.moreExpanded = true;
            verify(section.visible);
            const body = findChild(section, "controlsDisclosureBody");
            const pose = section.transition;
            verify(pose.running && pose.plannedDuration > 0, "opening starts a real transition");
            const startScale = body.transform[0].xScale;
            const startY = body.transform[1].y;
            verify(startScale < 1 && startY < 0, "content starts smaller and raised");

            // The animation clock can advance before ColumnLayout polishes the
            // previous frame. Hold one pose through layout, then let it settle.
            pose.tracking = true;
            try {
                pose.trackProgress = 0.5;
                compare(section.reveal, 0.5);
                tryVerify(() => body.implicitHeight > 0
                    && Math.abs(section.height - body.implicitHeight / 2) <= 1,
                    2000, "layout follows half reveal to the nearest pixel");
                verify(startScale < body.transform[0].xScale && body.transform[0].xScale < 1,
                    "content grows from a smaller pose");
                verify(startY < body.transform[1].y && body.transform[1].y < 0,
                    "content slides into place");
            } finally {
                pose.tracking = false;
            }
            tryCompare(pose, "running", false, 3000);
            compare(section.reveal, 1);
            tryVerify(() => Math.abs(section.height - body.implicitHeight) <= 1);
            compare(body.transform[0].xScale, 1);
            compare(body.transform[1].y, 0);
            controls.moreExpanded = false;
            config.applyOptions(config.normalized({animationsEnabled: true, reducedMotion: true}));
            compare(section.reveal, 0, "reduced motion finishes at once");
            compare(body.transform[0].xScale, 1);
            compare(body.transform[1].y, 0);
            controls.moreExpanded = true;
            compare(section.reveal, 1);
            compare(body.transform[0].xScale, 1);
            compare(body.transform[1].y, 0);
            config.applyOptions(config.normalized({animationsEnabled: false}));
            controls.moreExpanded = false;
            compare(section.reveal, 0);
        }
        function test_disclosure_reversal_and_hidden_host_settle() {
            config.applyOptions(config.normalized({animationsEnabled: true,
                motionDistance: 12, fades: true, speed: 0.5}));
            const section = findChild(controls, "moreShortcuts");
            const pose = section.transition;
            const body = findChild(section, "controlsDisclosureBody");
            controls.moreExpanded = true;
            tryVerify(() => pose.running && section.reveal > 0);
            controls.moreExpanded = false;
            verify(!body.enabled);
            const scale = pose.poseScale;
            const y = pose.poseY;
            controls.moreExpanded = true;
            fuzzyCompare(pose.poseScale, scale, 0.001);
            fuzzyCompare(pose.poseY, y, 0.001);
            controls.visible = false;
            compare(pose.running, false);
            controls.moreExpanded = false;
            compare(pose.running, false);
            controls.visible = true;
            compare(section.reveal, 0);
        }
        function test_session_footer_stays_pinned_and_confirms_in_place() {
            scene.standaloneMode = true;
            scene.sessionActions = ["lock", "suspend", "logout"];
            scene.modules = [];
            controls.height = 320;
            controls.moreExpanded = true;
            wait(20);
            const footer = findChild(controls, "sessionFooter");
            const row = findChild(controls, "sessionRow");
            const lock = button("session_lock");
            let flick = findChild(controls, "shellPageShortcuts");
            while (flick && flick.contentY === undefined) flick = flick.parent;
            verify(flick.contentHeight > flick.height, "the sheet scrolls");
            for (const y of [0, flick.contentHeight - flick.height]) {
                flick.contentY = y;
                wait(20);
                const top = lock.mapToItem(controls, 0, 0).y;
                verify(top >= 0 && top + lock.height <= controls.height + 1, "session row always reachable");
            }
            verify(footer.mapToItem(controls, 0, 0).y >= flick.mapToItem(controls, 0, flick.height).y,
                   "footer sits outside the scrolling area");
            const rowY = row.mapToItem(controls, 0, 0).y;
            activate("session_logout");
            verify(!row.visible, "the row is replaced");
            const bar = findChild(controls, "sessionConfirmBar");
            verify(bar.visible);
            compare(bar.mapToItem(controls, 0, 0).y, footer.mapToItem(controls, 0, 0).y, "in place, in the footer");
            compare(findChild(controls, "sessionConfirmMessage").text,
                    "로그아웃하면 열린 창이 모두 닫힙니다. 저장하지 않은 작업을 먼저 저장하세요.");
            const cancel = findChild(controls, "cancelStandaloneLogout");
            const confirm = findChild(controls, "confirmStandaloneLogout");
            verify(cancel.activeFocus);
            compare(cancel.text, "취소");
            verify(cancel.plain && !cancel.strong);
            verify(confirm.strong);
            compare(confirm.text, "로그아웃");
            keyClick(Qt.Key_Space);
            verify(row.visible);
            verify(button("session_logout").activeFocus, "focus returns to the session button");
            verify(Math.abs(row.mapToItem(controls, 0, 0).y - rowY) <= 1);
            activate("session_suspend");
            compare(findChild(controls, "sessionConfirmMessage").text, "화면을 잠그고 절전합니다.");
            compare(findChild(controls, "confirmStandaloneSuspend").text, "절전");
            verify(findChild(controls, "cancelStandaloneSuspend").activeFocus);
            compare(scene.actions.length, 0);
        }
        function test_session_confirmation_reverses_without_restarting_or_enabling_stale_action() {
            scene.standaloneMode = true;
            scene.sessionActions = ["lock", "logout", "suspend"];
            config.applyOptions(config.normalized({animationsEnabled: true, motionDistance: 12, fades: true, speed: 0.5}));
            const footer = findChild(controls, "sessionFooter");
            const pose = footer.transition;
            const bar = findChild(controls, "sessionConfirmBar");
            activate("session_logout");
            tryVerify(() => pose.running && footer.confirmReveal > 0 && footer.confirmReveal < 1);
            controls.closeSessionConfirmation(true);
            verify(!bar.enabled);
            const old = footer.confirmReveal;
            controls.openSessionConfirmation("logout", true, button("session_logout"));
            fuzzyCompare(footer.confirmReveal, old, 0.001);
            verify(bar.enabled);
            tryCompare(pose, "running", false, 3000);
            compare(footer.confirmReveal, 1);
            compare(footer.confirmEffect, 1);
            compare(scene.actions.length, 0);
        }
        function test_session_confirmation_reduced_motion_keeps_identity_geometry() {
            scene.standaloneMode = true;
            scene.sessionActions = ["lock", "logout", "suspend"];
            config.applyOptions(config.normalized({animationsEnabled: true, reducedMotion: true, fades: true}));
            const footer = findChild(controls, "sessionFooter");
            const row = findChild(controls, "sessionRow");
            const bar = findChild(controls, "sessionConfirmBar");
            activate("session_logout");
            compare(footer.confirmReveal, 1);
            verify(!row.enabled);
            fuzzyCompare(row.mapToItem(footer, 0, 0).y, 0, 0.001);
            fuzzyCompare(bar.mapToItem(footer, 0, 0).y, 0, 0.001);
            // A fuzzy real-valued comparison can succeed during the last
            // fade frame. Wait for the actual animation to finish, not just
            // a value close to one/zero, before asserting face visibility.
            tryCompare(footer.transition, "running", false, 500);
            compare(footer.confirmEffect, 1);
            tryCompare(row, "visible", false, 500);
            activate("cancelStandaloneLogout");
            compare(footer.confirmReveal, 0);
            tryCompare(footer.transition, "running", false, 500);
            compare(footer.confirmEffect, 0);
            tryCompare(bar, "visible", false, 500);
            verify(row.visible && row.enabled);
        }
        function test_suspend_asks_first_even_outside_the_managed_session() {
            scene.sessionActions = ["lock", "suspend", "logout"];
            activate("session_suspend");
            verify(controls.suspendConfirmation);
            compare(scene.actions.length, 0);
            activate("confirmStandaloneSuspend");
            compare(scene.actions, [{action: "session", value: "suspend"}]);
            activate("session_logout");
            compare(scene.actions[1], {action: "session", value: "logout"}, "Plasma shows its own logout dialog");
            verify(!controls.logoutConfirmation);
        }
        function nightLight(found) {
            const state = createTemporaryObject(nightLightComponent, root);
            const prober = findChild(state, "nightLightProbe");
            prober.stdout.text = JSON.stringify(found) + "\n";
            prober.stdout.streamFinished();
            prober.exited(0, 0);
            prober.running = false;
            wait(0);
            return state;
        }
        function test_night_light_tile_switches_the_shared_state_by_keyboard_and_pointer() {
            verify(!findChild(controls, "nightLightRow").visible, "Plasma has its own night colour");
            scene.standaloneMode = true;
            const state = nightLight([false, false, true, false]);
            scene.nightLight = state;
            const tile = button("nightLightToggle");
            verify(tile.visible);
            verify(!tile.on);
            compare(tile.status, "꺼짐");
            const store = findChild(config, "settingsStore");
            activate("nightLightToggle");
            verify(config.editingOptions.nightLightEnabled === true);
            store.finishSave();
            tryCompare(config, "nightLightEnabled", true);
            verify(tile.on);
            compare(tile.status, "켜짐 · 4000K");
            mouseClick(tile);
            verify(config.editingOptions.nightLightEnabled === false);
            store.finishSave();
            tryCompare(config, "nightLightEnabled", false);
            verify(!tile.on);
            mouseClick(button("nightLightSettings"));
            compare(scene.page, "nightlight");
            // KWin and Plasma: the shared state hides itself and so does the tile.
            state.compositor = "kwin";
            verify(!findChild(controls, "nightLightRow").visible);
        }
        function test_night_light_tile_explains_a_missing_helper() {
            scene.standaloneMode = true;
            scene.nightLight = nightLight([false, false, false, false]);
            const tile = button("nightLightToggle");
            compare(tile.status, "도우미 없음");
            activate("nightLightToggle");
            compare(scene.page, "nightlight", "the settings page says which helper to install");
            compare(config.nightLightEnabled, false, "nothing was switched on");
        }
        function test_capture_tile_stays_visible_and_says_when_tools_are_missing() {
            const tile = button("captureScreen");
            verify(tile.visible);
            compare(tile.note, "설치 필요");
            activate("captureScreen");
            compare(scene.page, "capture");
            scene.captureReady = true;
            compare(tile.note, "");
        }
        function test_focus_control_reaches_named_controls_without_activating_them() {
            controls.height = 220;
            scene.device = {wifi: {enabled: true, name: "우리 집", state: "connected"}, bluetooth: {enabled: false},
                            sound: {value: 40, muted: false}, brightness: 60};
            wait(20);
            for (const name of ["brightnessSlider", "wifiToggle", "volumeSlider", "bluetoothToggle"]) {
                verify(controls.focusControl(name), name);
                const item = findChild(controls, name);
                verify(item.activeFocus, name + " has focus");
                tryVerify(() => {
                    const y = item.mapToItem(controls, 0, 0).y;
                    return y >= -1 && y + item.height <= controls.height + 1;
                }, 1000, name + " is scrolled into view");
            }
            compare(scene.actions.length, 0, "focusing never activates");
            compare(findChild(controls, "volumeSlider").value, 40);
            verify(!controls.focusControl("noSuchControl"));
            verify(!controls.focusControl(""));
            scene.device = {wifi: null};
            verify(!controls.focusControl("brightnessSlider"), "hidden controls are not focused");
        }
        function test_microphone_gain_live_snapshot_keyboard_and_reflow() {
            const bar = findChild(controls, "micVolumeSlider");
            verify(!bar.visible);
            scene.device = {mic: {available: true, muted: true, value: 30}};
            tryCompare(bar, "visible", true);
            compare(bar.value, 30);
            verify(bar.stackedLabel);
            tryVerify(() => bar.height >= 48 + bar.headerHeight, 1000, "stacked slider settles after its row becomes visible");
            const fill = findChild(bar, "levelFill");
            verify(fill.height >= 48);
            mouseClick(bar, Math.round(bar.width * 0.8), bar.headerHeight / 2);
            compare(bar.value, 30, "touching the stacked heading does not change gain");
            compare(scene.actions.length, 0);
            bar.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Right);
            compare(scene.actions[0], {action: "mic-volume", value: "35"});
            scene.device = {mic: {available: true, muted: true, value: 35}};
            tryCompare(bar, "value", 35);
            verify(controls.micMuted, "changing gain must not unmute the input");
            scene.audioState = pipewire;
            pipewire.sourceReady = true;
            compare(bar.value, 45, "a live microphone works without a live speaker");
            pipewire.micPercent = 70;
            compare(bar.value, 70);
            controls.width = 620;
            tryCompare(bar, "stackedLabel", false);
            pipewire.sourceReady = false;
            scene.device = {mic: {available: false, muted: false}};
            tryCompare(bar, "visible", false);
            scene.device = {mic: {available: true, muted: false}};
            verify(!bar.visible, "an older helper with no level must not invent a reading");
        }
        function test_microphone_gain_does_not_follow_an_old_gesture_to_a_new_source() {
            controls.width = 620;
            scene.audioState = pipewire;
            // Different nodes may even have the same numeric id after unplug.
            const first = {id: 10};
            const second = {id: 10};
            pipewire.source = first;
            pipewire.sourceReady = true;
            pipewire.micPercent = 45;
            const bar = findChild(controls, "micVolumeSlider");
            tryVerify(() => bar.visible && bar.enabled);
            bar.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Right);
            compare(bar.value, 50);
            verify(bar.awaitingEcho);
            const count = scene.actions.length;
            pipewire.source = second;
            compare(bar.value, 45, "same reading on a different source discards the old optimistic value");
            verify(!bar.awaitingEcho);
            const y = bar.height - 24;
            mousePress(bar, bar.width - 20, y);
            verify(bar.held);
            pipewire.source = first;
            pipewire.micPercent = 25;
            compare(bar.held, false);
            mouseRelease(bar, bar.width - 20, y);
            compare(scene.actions.length, count, "the old release must not change the new microphone");
            compare(bar.value, 25);
            bar.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Right);
            compare(scene.actions.length, count + 1);
            compare(scene.actions[count], {action: "mic-volume", value: "30"});
        }
        function test_microphone_and_outputs_use_live_controls_then_snapshot_fallback() {
            scene.liveVolume = pipewire;
            scene.device = {mic: {available: true, muted: true},
                sinks: [{id: 3, name: "스피커"}, {id: 4, name: "헤드폰"}], defaultSink: 3};
            wait(20);
            const mic = button("micToggle");
            const picker = button("audioOutputPicker");
            compare(mic.text, "마이크 음소거");
            compare(picker.text, "소리 출력");
            compare(picker.note, "스피커");
            mouseClick(mic);
            compare(scene.actions[0], {action: "mic", value: "toggle"});
            mouseClick(picker);
            compare(scene.actions[1], {action: "sinks", value: ""});
            wait(20);
            const headphones = button("audioOutput_4");
            mouseClick(headphones);
            compare(scene.actions[2], {action: "set-sink", value: "4"});
            verify(!headphones.visible);

            pipewire.outputs = [{id: 5, name: "내장 출력"}, {id: 6, name: "HDMI"}];
            pipewire.defaultSink = 5;
            pipewire.sinkReady = true;
            pipewire.sourceReady = true;
            compare(mic.text, "마이크 켜짐");
            compare(picker.note, "내장 출력");
            activate("micToggle");
            compare(pipewire.micMuted, true);
            compare(mic.text, "마이크 음소거");
            activate("audioOutputPicker");
            wait(20);
            activate("audioOutput_6");
            compare(pipewire.defaultSink, 6);
            compare(picker.note, "HDMI");
            verify(picker.activeFocus, "keyboard focus returns to the collapsed picker");
            compare(scene.actions.length, 3, "live operations did not use the bridge");

            scene.liveVolume = null;
            scene.device = {sinks: [{id: 3, name: "스피커"}], defaultSink: 3};
            verify(!mic.visible);
            verify(picker.visible);
            compare(picker.note, "스피커");
            scene.device = {sinks: [{id: 3}], defaultSink: 3};
            verify(picker.visible);
            compare(picker.note, "기본 출력");
        }
        function test_audio_device_section_loads_only_while_open() {
            const toggle = findChild(controls, "audioDevicesToggle");
            const loader = findChild(controls, "audioDevicesLoader");
            verify(!toggle.visible, "no sound at all hides the section");
            scene.device = {sound: {value: 42, muted: false}};
            verify(toggle.visible);
            verify(!loader.active, "nothing is bound while the section is closed");
            const opened = activate("audioDevicesToggle");
            verify(controls.audioDevicesExpanded);
            tryCompare(loader, "status", Loader.Ready);
            verify(loader.item.fallbackFocus === opened);
            verify(findChild(loader.item, "audioDevicesUnavailable").visible, "the PipeWire double is not ready");
            compare(scene.actions.length, 0, "opening the section asks the bridge for nothing");
            keyClick(Qt.Key_Space);
            verify(!controls.audioDevicesExpanded);
            tryCompare(loader, "active", false);
            verify(controls.focusControl("audioDevicesToggle"));
        }
        function test_input_picker_observes_default_and_keeps_keyboard_focus() {
            scene.standaloneMode = true;
            scene.audioState = pipewire;
            const internal = {id: 51, description: "내장 마이크"};
            const usb = {id: 52, description: "USB 마이크"};
            pipewire.sourceNodes = [internal, usb];
            pipewire.source = internal;
            pipewire.sourceReady = true;
            const picker = button("audioInputPicker");
            tryCompare(picker, "visible", true);
            compare(picker.note, "내장 마이크");
            activate("audioInputPicker");
            wait(20);
            const row = button("audioInput_52");
            verify(row.mapToItem(controls, 0, row.height).y <= button("audioDevicesToggle").mapToItem(controls, 0, 0).y);
            verify(row.visible);
            verify(!row.current);
            activate("audioInput_52");
            compare(pipewire.requestedSource, usb);
            verify(picker.activeFocus);
            compare(picker.note, "내장 마이크");
            verify(!row.enabled);
            verify(!findChild(controls, "micVolumeSlider").enabled);
            pipewire.source = usb;
            pipewire.sourceSelectionBusy = false;
            pipewire.sourceSelectionMessage = "";
            tryCompare(row, "current", true);
            compare(picker.note, "USB 마이크");
            verify(row.enabled);
            compare(scene.actions.length, 0, "no bridge or implicit gain/mute write");
            row.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Escape);
            verify(picker.activeFocus);
            verify(!picker.expanded);
            const stale = controls.sourceChoiceRows[1];
            const replacement = {id:52, description:"새 USB 마이크"};
            pipewire.sourceNodes = [internal, replacement];
            compare(controls.sourceChoiceNode(stale), null, "old delegate must not target reused device ID");
            compare(controls.sourceChoiceNode(controls.sourceChoiceRows[1]), replacement);
            pipewire.sourceNodes = [];
            tryCompare(picker, "visible", false);
        }
        function test_native_output_picker_waits_for_observed_default() {
            scene.liveVolume = pipewire;
            scene.audioState = pipewire;
            const internal = {id:61, description:"내장 스피커"};
            const usb = {id:62, description:"USB 헤드폰"};
            pipewire.outputSelectionAvailable = true;
            pipewire.outputNodes = [internal, usb];
            pipewire.sink = internal;
            pipewire.sinkReady = true;
            pipewire.defaultSink = 61;
            const picker = activate("audioOutputPicker");
            wait(20);
            const row = button("audioOutput_62");
            verify(!row.current);
            activate("audioOutput_62");
            compare(pipewire.requestedSink, usb);
            verify(picker.expanded);
            verify(picker.activeFocus);
            compare(picker.note, "내장 스피커");
            compare(row.status, "전환 중…");
            verify(!row.enabled);
            verify(!findChild(controls, "volumeSlider").enabled);
            verify(!button("muteToggle").enabled);
            const status = findChild(controls, "audioOutputSelectionStatus");
            verify(status.visible);
            compare(status.text, "출력 전환 중…");
            pipewire.sink = null;
            pipewire.defaultSink = null;
            scene.liveVolume = null;
            verify(status.visible);
            verify(!row.enabled);
            compare(picker.note, "기본 출력 미확인");
            pipewire.sink = usb;
            pipewire.defaultSink = 62;
            scene.liveVolume = pipewire;
            pipewire.sinkSelectionBusy = false;
            pipewire.sinkSelectionMessage = "";
            tryCompare(row, "current", true);
            compare(picker.note, "USB 헤드폰");
            verify(row.enabled);
            compare(scene.actions.length, 0);
            const stale = controls.outputChoiceRows[1];
            pipewire.outputNodes = [internal, {id:62, description:"새 USB 헤드폰"}];
            compare(controls.outputChoiceNode(stale), null);
            pipewire.sinkSelectionMessage = "출력 전환을 확인하지 못했어요.";
            verify(status.visible);
            compare(status.text, pipewire.sinkSelectionMessage);
            const replacement = pipewire.outputNodes[1];
            activate("audioOutput_62");
            compare(pipewire.requestedSink, replacement);
            verify(picker.expanded);
            verify(!button("audioOutput_62").enabled);
        }
        function test_audio_picker_can_load_outputs_from_a_basic_status() {
            scene.device = {sound: {value: 42, muted: false}};
            const picker = activate("audioOutputPicker");
            compare(picker.note, "기본 출력");
            compare(scene.actions[0], {action: "sinks", value: ""});
            scene.device = Object.assign({}, scene.device, {sinks: [{id: 4, name: "헤드폰"}], defaultSink: 4});
            tryCompare(picker, "note", "헤드폰");
            verify(button("audioOutput_4").visible);
        }
        function test_cards_follow_the_roundness_setting() {
            controls.buildDisclosures();
            scene.device = {wifi: {enabled: true, name: "연결됨"}};
            scene.calendarOpen = true;
            for (const roundness of [8, 24, 40]) {
                config.applyOptions(config.normalized({surfaceRoundness: roundness, animationsEnabled: false}));
                wait(20);
                const wifi = button("wifiToggle").background;
                compare(wifi.radius, 12, "compact rounded rectangle at " + roundness);
                const welcome = findChild(controls, "beginnerWelcome");
                compare(welcome.radius, Math.min(roundness, welcome.height / 2), "group at " + roundness);
                const timer = findChild(controls, "focusStart");
                let card = timer.parent;
                while (card && card.color === undefined) card = card.parent;
                compare(card.radius, Math.min(roundness, card.height / 2), "timer card at " + roundness);
                const calendar = findChild(controls, "controlCalendar").parent;
                compare(calendar.radius, Math.min(roundness, calendar.height / 2), "calendar at " + roundness);
            }
        }
        function test_control_and_panel_radii_follow_independent_overrides() {
            scene.standaloneMode = true;
            scene.sessionActions = ["lock", "logout"];
            scene.device = {wifi: {enabled: true}, sound: {value: 42, muted: false}};
            config.applyOptions(config.normalized({animationsEnabled: false, surfaceRoundness: 8}));
            compare(button("deviceInfoToggle").curve, 8);
            compare(button("editShortcuts").curve, 8);
            compare(button("wifiSettings").curve, 12);
            compare(button("muteToggle").background.radius, 8);
            config.applyOptions(config.normalized({animationsEnabled: false, surfaceRoundness: 24,
                surfaceRadii: {panel: 19, control: 10, dock: -1, widget: -1}}));
            verify(waitForPolish(controls.Window.window));
            compare(button("editShortcuts").curve, 10);
            compare(button("wifiToggle").background.radius, 10);
            compare(findChild(controls, "sessionFooter").radius, 19);
            compare(findChild(controls, "sessionConfirmBar").radius, 19);
            compare(findChild(controls, "timerCard").radius, 19);
            compare(button("session_lock").curve, 24);
        }
        function test_toggle_focus_ring_survives_motion_changes_and_keyboard_activation() {
            config.applyOptions(config.normalized({animationsEnabled: true, motionDistance: 12,
                motionBase: "oneui", motionDessert: "mochi"}));
            scene.device = {wifi: {enabled: true, name: "연결됨"}};
            const wifi = button("wifiToggle");
            wifi.forceActiveFocus(Qt.TabFocusReason);
            wait(20);
            compare(wifi.background.border.width, 2);
            compare(wifi.background.border.color, config.berry);
            keyPress(Qt.Key_Space);
            config.setOption("reducedMotion", true);
            // This suite deliberately controls FileView completion: the new
            // preference becomes visible only after the real save handler runs.
            const store = findChild(config, "settingsStore");
            verify(store !== null);
            store.finishSave();
            compare(config.reducedMotion, true);
            compare(wifi.background.scale, 1);
            compare(wifi.background.border.width, 2);
            keyRelease(Qt.Key_Space);
            compare(scene.actions.length, 1);
            compare(scene.actions[0].action, "wifi");
        }
        function volumeActions() { return scene.actions.filter(item => item.action === "volume"); }
        function test_mouse_click_and_wheel_apply_slider_levels_data() {
            return [
                {tag: "volume", objectName: "volumeSlider", action: "volume"},
                {tag: "brightness", objectName: "brightnessSlider", action: "brightness"}
            ];
        }
        function test_mouse_click_and_wheel_apply_slider_levels(row) {
            controls.height = 300;
            scene.device = {sound: {value: 30, muted: false}, brightness: 30};
            wait(20);
            const bar = button(row.objectName);
            bar.forceActiveFocus(Qt.TabFocusReason);
            wait(20);
            const x = Math.round(bar.width * 0.7);
            const y = bar.height / 2;
            compare(bar.value, 30);
            mouseClick(bar, 20, y);
            compare(bar.value, 30, "the label stays a safe click target");
            compare(scene.actions.length, 0);
            mouseClick(bar, x, y);
            compare(bar.value, 70);
            compare(scene.actions[0], {action: row.action, value: "70"});
            mouseWheel(bar, x, y, 0, 120);
            compare(bar.value, 75);
            compare(scene.actions[1], {action: row.action, value: "75"});
            mouseWheel(bar, x, y, 0, -240);
            compare(bar.value, 65);
            compare(scene.actions[2], {action: row.action, value: "65"});
            compare(scene.actions.length, 3);
        }
        function test_wheel_endpoint_reversal_has_no_outward_debt() {
            controls.height = 300;
            scene.device = {sound: {value: 100, muted: false}, brightness: 100};
            wait(20);
            const bar = button("volumeSlider");
            const x = Math.round(bar.width * 0.7), y = bar.height / 2;
            compare(bar.value,100);
            mouseWheel(bar,x,y,0,90);
            compare(bar.wheelRemainder,0);
            compare(scene.actions.length,0);
            mouseWheel(bar,x,y,0,-60);
            compare(bar.value,100);
            mouseWheel(bar,x,y,0,-60);
            compare(bar.value,95);
            compare(scene.actions.length,1);
            mouseWheel(bar,x,y,0,150);
            compare(bar.value,100);
            compare(bar.wheelRemainder,0);
            mouseWheel(bar,x,y,0,-120);
            compare(bar.value,95);
            compare(scene.actions.length,3);
        }
        // C11: hardware keys and output changes show in the open control center at once.
        function test_volume_follows_the_live_output() {
            scene.device = {sound: {value: 10, muted: false}};
            scene.liveVolume = pipewire;
            const bar = findChild(controls, "volumeSlider");
            compare(bar.value, 30, "the live reading wins over the polled snapshot");
            pipewire.percent = 55;
            compare(bar.value, 55, "same turn, no poll");
            pipewire.muted = true;
            compare(findChild(controls, "muteToggle").on, true);
            scene.liveVolume = null;
            compare(bar.value, 10, "the snapshot remains the fallback");
        }
        // C10: readings of writes sent mid-drag must not pull the bar back after release.
        function test_released_level_ignores_stale_readings() {
            scene.liveVolume = pipewire;
            wait(20);
            const bar = findChild(controls, "volumeSlider");
            compare(bar.value, 30);
            const y = bar.height / 2;
            // Settle the test window's pointer state on the icon before sending touch.
            mouseClick(bar, 20, y);
            compare(bar.value, 30, "clicking the icon does not change the level");
            const finger = touchEvent(bar);
            finger.press(0, bar, 60, y).commit();
            wait(20);
            for (let step = 1; step <= 10; ++step) {
                finger.move(0, bar, 60 + step * bar.width / 20, y).commit();
                wait(40);
            }
            finger.release(0, bar, 60 + bar.width / 2, y).commit();
            compare(bar.value, 80);
            verify(volumeActions().length >= 2, "levels were sent while dragging");
            compare(volumeActions()[volumeActions().length - 1].value, "80");
            const stale = Number(volumeActions()[0].value);
            verify(stale > 30 && stale < 80);
            pipewire.percent = stale;
            compare(bar.value, 80, "an older write's reading does not move the bar");
            pipewire.percent = 80;
            compare(bar.value, 80);
            pipewire.percent = 60;
            compare(bar.value, 60, "later changes, such as hardware keys, show again");
        }
        function test_output_change_cancels_held_volume_and_old_echoes() {
            pipewire.defaultSink = 3;
            scene.liveVolume = pipewire;
            const bar = findChild(controls, "volumeSlider");
            wait(20);
            const y = bar.height / 2;
            mouseClick(bar, 20, y);
            const finger = touchEvent(bar);
            finger.press(0, bar, 60, y).commit();
            finger.move(0, bar, 60 + bar.width / 4, y).commit();
            tryVerify(() => bar.held);
            tryVerify(() => volumeActions().length > 0, 1000);
            const sent = volumeActions().length;
            // Even if the new output reports an earlier queued value, the
            // old gesture and its echo suppression no longer own this slider.
            pipewire.defaultSink = 4;
            pipewire.percent = 15;
            compare(bar.held, false);
            compare(bar.awaitingEcho, false);
            compare(bar.value, 15);
            finger.move(0, bar, 60 + bar.width / 2, y).commit();
            wait(200);
            finger.release(0, bar, 60 + bar.width / 2, y).commit();
            compare(volumeActions().length, sent);
            compare(bar.value, 15);
            bar.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Right);
            compare(volumeActions().length, sent + 1);
            compare(volumeActions()[sent].value, "20");
        }
        function test_output_change_cancels_mouse_press_and_same_level_echo() {
            pipewire.defaultSink = 3;
            scene.liveVolume = pipewire;
            const bar = findChild(controls, "volumeSlider");
            wait(20);
            bar.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Right);
            verify(bar.awaitingEcho);
            compare(bar.value, 35);
            // The next output has the same reported volume. It must still
            // discard the previous device's optimistic value and echo timer.
            pipewire.defaultSink = 4;
            compare(bar.value, 30);
            verify(!bar.awaitingEcho);
            const count = volumeActions().length;
            mousePress(bar, bar.width - 20, bar.height / 2);
            verify(bar.held);
            pipewire.defaultSink = 5;
            pipewire.percent = 10;
            mouseRelease(bar, bar.width - 20, bar.height / 2);
            compare(volumeActions().length, count);
            compare(bar.value, 10);
        }
        function test_recycled_output_id_cancels_old_gesture_and_echo() {
            pipewire.defaultSink = 3;
            pipewire.sinkReady = true;
            pipewire.sink = {id: 3};
            scene.liveVolume = pipewire;
            const bar = findChild(controls, "volumeSlider");
            wait(20);
            bar.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Right);
            verify(bar.awaitingEcho);
            compare(bar.value, 35);
            pipewire.sink = {id: 3};
            compare(bar.value, 30);
            verify(!bar.awaitingEcho);
            const count = volumeActions().length;
            mousePress(bar, bar.width - 20, bar.height / 2);
            verify(bar.held);
            pipewire.sink = {id: 3};
            pipewire.percent = 10;
            mouseRelease(bar, bar.width - 20, bar.height / 2);
            compare(volumeActions().length, count);
            compare(bar.value, 10);
            bar.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Right);
            compare(volumeActions().length, count + 1);
            compare(volumeActions()[count].value, "15");
        }
        function test_failed_write_shows_the_actual_level_after_waiting() {
            scene.liveVolume = pipewire;
            const bar = findChild(controls, "volumeSlider");
            bar.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Right);
            compare(bar.value, 35);
            // The write fails: the device never reports 35.
            wait(1000);
            compare(bar.value, 35, "the bar waits for the device's answer");
            tryCompare(bar, "value", 30, 4000, "the device's own level returns when no echo arrives");
        }
        // A held bar owns the finger: a vertical drag neither scrolls the sheet nor
        // changes the level, and the sheet is free again after release.
        function test_vertical_drag_on_a_held_bar_neither_scrolls_nor_changes_volume() {
            controls.height = 220;
            scene.liveVolume = pipewire;
            const bar = findChild(controls, "volumeSlider");
            let flick = bar;
            while (flick && flick.contentY === undefined) flick = flick.parent;
            verify(flick !== null);
            flick.contentY = 0;
            wait(20);
            verify(bar.mapToItem(controls, 0, 0).y + bar.height <= controls.height, "the bar starts in view");
            const y = bar.height / 2;
            mouseClick(bar, 20, y);
            compare(bar.value, 30, "clicking the icon leaves the initial level in place");
            const before = flick.contentY;
            const finger = touchEvent(bar);
            finger.press(0, bar, 100, y).commit();
            // A thumb starts diagonally before the scroll becomes clearly vertical.
            const path = [[9, -9], [12, -30], [14, -50], [16, -70], [18, -90]];
            compare(flick.interactive, false, "the sheet is locked from the first contact");
            for (const [dx, dy] of path) {
                finger.move(0, bar, 100 + dx, y + dy).commit();
                wait(20);
            }
            finger.release(0, bar, 118, y - 90).commit();
            wait(50);
            compare(bar.value, 30, "the level is unchanged");
            compare(volumeActions().length, 0);
            compare(flick.contentY, before, "the sheet stayed still");
            compare(flick.interactionLocks, 0);
            compare(flick.interactive, true);
        }
        function test_quick_toggle_drag_outside_keeps_press_and_stacking() {
            config.applyOptions(config.normalized({animationsEnabled: true, motionDistance: 12}));
            scene.device = {wifi: {enabled: true, name: "연결됨"}, dnd: {}};
            wait(20);
            const tile = button("wifiToggle");
            const sibling = button("dndToggle");
            const pull = findChild(tile, "tilePointerPull");
            // The whole split card, not just its inner row, must rise in the grid.
            const wrapper = findChild(controls, "wifiRadioTile");
            verify(wrapper !== null);
            mousePress(tile, 30, 30);
            compare(tile.visualPressed, true);
            mouseMove(tile, tile.width + 35, 30, 30);
            tryCompare(pull, "tracking", true);
            compare(tile.visualPressed, true, "the press remains visible outside the tile");
            verify(pull.offset.x > 0, "the face follows the drag");
            verify(tile.z > sibling.z, "the tile is raised above its siblings");
            verify(wrapper.z > sibling.z, "the radio wrapper is raised above the grid siblings");
            compare(tile.background.targetScale < 1, true, "the face stays pressed");
            mouseRelease(tile, tile.width + 35, 30);
            compare(tile.visualPressed, false);
            if (pull.activeMotion) {
                verify(tile.z > sibling.z, "the tile stays raised during rebound");
                verify(wrapper.z > sibling.z, "the wrapper stays raised during rebound");
            }
            tryCompare(pull, "activeMotion", false);
            compare(tile.z, 0);
            compare(wrapper.z, 0);
        }
        function test_keyboard_shortcut_guide_opens_from_device_info() {
            controls.infoExpanded = false;
            wait(20);
            controls.infoExpanded = true;
            const row = button("openShortcutGuide");
            tryVerify(() => row.visible);
            compare(row.Accessible.name, "키보드 단축키");
            row.forceActiveFocus(Qt.TabFocusReason);
            wait(20);
            keyClick(Qt.Key_Return);
            compare(scene.page, "shortcuts");
            controls.infoExpanded = false;
        }
        function test_held_quick_toggle_locks_the_sheet_and_its_content_follows() {
            config.applyOptions(config.normalized({animationsEnabled: true, motionDistance: 12}));
            scene.device = {wifi: {enabled: true, name: "연결됨"}};
            wait(20);
            const tile = button("wifiToggle");
            const flick = findChild(controls, "controlsScroller");
            const pull = findChild(tile, "tilePointerPull");
            verify(pull !== null);
            mousePress(tile, 30, 30);
            try {
                compare(flick.interactionLocks, 1);
                mouseMove(tile, 60, 40, 20);
                tryVerify(() => pull.offset.x > 0);
                compare(tile.background.mapToItem(tile, 0, 0).x > 0, true);
            } finally {
                mouseRelease(tile, 60, 40);
            }
            compare(flick.interactionLocks, 0);
            tryVerify(() => pull.offset.x === 0);
        }
    }
}
