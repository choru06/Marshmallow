// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import Quickshell
import "shell" as Shell

Item {
    id: root
    width: 900
    height: 900

    EverydayTheme { id: sampleTheme }

    QtObject {
        id: mockRemote
        property bool available: true
        property bool keyringAvailable: true
        property bool brightnessAvailable: true
        property bool loading: false
        property bool saving: false
        property bool probedOnce: true
        property string phase: "idle"
        readonly property bool active: phase !== "idle"
        readonly property bool clientRunning: phase === "client-running"
        property string activeServer: ""
        property string activeMonitor: ""
        property int activeDpi: 0
        property string activeCodec: ""
        property int activeBrightness: -1
        property string statusText: ""
        property string errorMessage: ""
        property string probeError: ""
        signal profileSaved(string savedId)
        property var monitors: [
            {output: "eDP-2", label: "내장 화면", primary: true, width: 1920, height: 1200,
             logicalWidth: 1600, logicalHeight: 1000, scale: 1.2, hdr: "incapable",
             brightness: 100, sdlId: "3", recommendedDpi: 125},
            {output: "DP-1", label: "LG FHD", primary: false, width: 1920, height: 1080,
             logicalWidth: 1920, logicalHeight: 1080, scale: 1.0, hdr: "incapable",
             brightness: 100, sdlId: "4", recommendedDpi: 100}
        ]
        readonly property var initialProfiles: [
            {id: "rdp-home", name: "집 윈도우", server: "192.168.0.10:3389", username: "tester",
             monitor: "eDP-2", fullscreen: true, dpiScale: 0, codec: "rfx",
             hdrCompensate: true, hdrBrightness: 65, grabKeyboard: true,
             clipboard: true, audio: true, hasSecret: true}
        ]
        property var profiles: initialProfiles
        property var calls: []
        function refresh() { calls.push({fn: "refresh"}); }
        function saveProfile(profile, password, savePassword) {
            calls.push({fn: "save", profile: profile, password: password, savePassword: savePassword});
            saving = true;
            return true;
        }
        function deleteProfile(id) { calls.push({fn: "delete", id: id}); }
        function clearSecret(server) { calls.push({fn: "clearSecret", server: server}); }
        function connect(profile, password, savePassword) {
            calls.push({fn: "connect", profile: profile, password: password, savePassword: savePassword});
            phase = "client-running";
            activeServer = profile.server;
            activeMonitor = "내장 화면";
            activeDpi = profile.dpiScale || 125;
            activeCodec = profile.codec;
            activeBrightness = profile.hdrCompensate ? profile.hdrBrightness : -1;
        }
        function disconnect() {
            calls.push({fn: "disconnect"});
            phase = "idle";
            activeBrightness = -1;
        }
    }

    EverydayState {
        id: sampleState
        theme: sampleTheme
        property var remoteTool: mockRemote
    }

    Component { id: panelComponent; Shell.RemotePanel { theme: sampleTheme; remoteState: mockRemote; width: 740; height: 640 } }
    Component { id: surfaceComponent; Shell.Surface { stateModel: sampleState; width: 840; height: 800 } }
    Component { id: remoteComponent; Shell.RemoteState {} }

    TestCase {
        id: suite
        name: "RemoteDesktop"
        when: windowShown
        property var widget: null

        function init() {
            mockRemote.phase = "idle";
            mockRemote.activeBrightness = -1;
            mockRemote.saving = false;
            mockRemote.profiles = mockRemote.initialProfiles;
            mockRemote.errorMessage = "";
            mockRemote.statusText = "";
            mockRemote.calls = [];
            sampleTheme.isDark = false;
            sampleTheme.motionEnabled = false;
            sampleTheme.reducedMotion = true;
            sampleTheme.fades = false;
            sampleTheme.travel = 0;
            sampleState.page = "remote";
        }

        function create(component, options) {
            widget = createTemporaryObject(component, root, options || {});
            verify(widget !== null);
            waitForRendering(widget);
        }

        function child(name) {
            const item = findChild(widget, name);
            verify(item !== null, "Missing " + name);
            return item;
        }

        function finish(request, reply, code) {
            const worker = findChild(request, "bridgeWorker");
            verify(worker !== null);
            worker.stdout.text = JSON.stringify(reply);
            worker.stdout.streamFinished();
            worker.running = false;
            worker.exited(code || 0, 0);
            tryCompare(request, "running", false);
        }

        function probeResult(profiles) {
            return {available: true, keyringAvailable: true, brightnessAvailable: true,
                    monitors: mockRemote.monitors, profiles: profiles};
        }

        function createRemote() {
            const state = createTemporaryObject(remoteComponent, root);
            verify(state !== null);
            return state;
        }

        function verifyErrorVisible(reason) {
            const scroller = child("remoteScroller");
            const error = child("remoteError");
            // Before ColumnLayout places a newly visible banner, its default
            // origin can make it appear to be in the viewport.
            tryVerify(() => error.y >= scroller.height, 5000, "the error has a position in the form");
            tryVerify(() => {
                const top = error.mapToItem(scroller, 0, 0).y;
                return error.visible && top >= 0 && top + error.height <= scroller.height + 1;
            }, 5000, reason + " · " + error.text);
        }

        function test_connection_phase_motion_does_not_change_protocol_or_form() {
            sampleTheme.motionEnabled = true;
            sampleTheme.reducedMotion = false;
            sampleTheme.fades = true;
            sampleTheme.travel = 12;
            create(panelComponent);
            const pose = child("remoteHeroTransition");
            const strip = child("remoteShortcutReveal");
            const field = child("remoteServerField");
            const server = field.text;
            verify(child("remoteRefresh").height >= 48);
            mockRemote.phase = "client-running";
            tryVerify(() => pose.running && strip.visible);
            verify(child("remoteHeroDisconnect").height >= 48);
            compare(field.text, server);
            compare(mockRemote.calls.filter(c => c.fn === "connect").length, 0);
            mockRemote.phase = "idle";
            verify(!strip.enabled);
            mockRemote.phase = "client-running";
            sampleTheme.reducedMotion = true;
            tryCompare(pose, "running", false);
            compare(pose.poseScale, 1);
            compare(pose.poseY, 0);
            compare(strip.progress, 1);
            mockRemote.phase = "idle";
            compare(strip.progress, 0);
            compare(field.text, server);
            compare(mockRemote.calls.filter(c => c.fn === "disconnect").length, 0);
        }

        function test_loads_profile_adjusts_hdr_brightness_and_connects() {
            create(panelComponent);
            compare(child("remoteServerField").text, "192.168.0.10:3389");
            compare(child("remoteUserField").text, "tester");
            compare(widget.codec, "rfx");
            compare(widget.hdrCompensate, true);
            compare(widget.hdrBrightness, 65);

            // Switch to 50% HDR compensation preset
            child("remoteBrightness_50").clicked();
            compare(widget.hdrBrightness, 50);

            // Switch monitor to DP-1 -> auto DPI resolves to 100%
            child("remoteMonitor_DP-1").clicked();
            compare(widget.resolvedDpi, 100);

            // Switch back to eDP-2 -> auto DPI resolves to 125%
            child("remoteMonitor_eDP-2").clicked();
            compare(widget.resolvedDpi, 125);

            // Connect using saved secret
            child("remoteConnectButton").clicked();
            verify(mockRemote.clientRunning);
            const connectCall = mockRemote.calls.find(c => c.fn === "connect");
            verify(!!connectCall);
            compare(connectCall.profile.hdrBrightness, 50);
            compare(connectCall.profile.codec, "rfx");
            compare(connectCall.profile.multitouch, true);
            compare(connectCall.profile.grabKeyboard, true);

            // Disconnect from hero card
            child("remoteHeroDisconnect").clicked();
            verify(!mockRemote.active);
        }

        function test_changed_account_requires_a_password_but_keeps_clear_action() {
            create(panelComponent);
            verify(widget.hasSavedSecret);
            widget.usernameText = "other-user";
            verify(!widget.hasSavedSecret);
            verify(child("remoteClearSecret").visible);
            widget.submitConnect();
            verify(!mockRemote.active);
            compare(mockRemote.calls.length, 0);
            verify(mockRemote.errorMessage.includes("비밀번호"));
            widget.usernameText = "tester";
            verify(widget.hasSavedSecret);
            widget.usernameText = "other-user";
            widget.passwordText = "new password";
            widget.submitConnect();
            verify(mockRemote.active);
            const call = mockRemote.calls.find(c => c.fn === "connect");
            compare(call.profile.username, "other-user");
            compare(call.password, "new password");
        }

        function test_surface_opens_remote_page_with_title_and_dark_theme() {
            sampleTheme.isDark = true;
            create(surfaceComponent);
            compare(child("sheetTitle").text, "원격 데스크톱");
            verify(findChild(widget, "remoteConnectButton") !== null);
        }

        function test_narrow_single_column_layout_renders_cleanly() {
            create(panelComponent, {width: 360, height: 560});
            compare(widget.twoColumns, false);
            verify(child("remoteConnectButton").visible);
        }

        function test_save_failure_keeps_password_and_success_selects_new_target() {
            create(panelComponent);
            widget.serverText = "new-pc.local";
            widget.passwordText = "typed password";
            verify(!widget.hasSavedSecret);
            child("remoteSaveButton").clicked();
            compare(mockRemote.calls[0].profile.id, "");
            compare(child("remotePasswordField").text, "typed password");
            mockRemote.errorMessage = "저장 실패";
            mockRemote.saving = false;
            compare(child("remotePasswordField").text, "typed password");

            child("remoteSaveButton").clicked();
            const reopened = createTemporaryObject(panelComponent, root);
            verify(reopened !== null);
            const saved = Object.assign({}, mockRemote.profiles[0], {
                server: "new-pc.local", id: "rdp-new-pc", hasSecret: true
            });
            mockRemote.profiles = [mockRemote.profiles[0], saved];
            mockRemote.profileSaved(saved.id);
            mockRemote.saving = false;
            compare(widget.selectedProfileId, saved.id);
            compare(child("remotePasswordField").text, "");
            compare(widget.hasSavedSecret, true);
            compare(reopened.selectedProfileId, saved.id);
            compare(reopened.hasSavedSecret, true);
            child("remoteConnectButton").clicked();
            const payload = mockRemote.calls.find(call => call.fn === "connect");
            verify(!!payload);
            compare(payload.profile.id, saved.id);
            compare(payload.password, "");
        }

        function test_delete_requires_second_tap_for_each_action() {
            create(panelComponent);
            const profile = child("remoteDeleteProfile");
            const password = child("remoteClearSecret");
            profile.clicked();
            compare(mockRemote.calls.length, 0);
            verify(child("remoteDeleteProfileWarning").visible);
            verify(child("remoteDeleteProfileWarning").text.includes("저장된 비밀번호도 함께 지워요"));
            password.clicked();
            compare(mockRemote.calls.length, 0);
            verify(!child("remoteDeleteProfileWarning").visible);
            password.clicked();
            compare(mockRemote.calls[0].fn, "clearSecret");
            compare(mockRemote.calls[0].server, "192.168.0.10:3389");

            profile.clicked();
            widget.serverText = "other-pc.local";
            verify(!password.visible);
            widget.serverText = "192.168.0.10:3389";
            profile.clicked();
            compare(mockRemote.calls.length, 1);
            profile.clicked();
            compare(mockRemote.calls[1].fn, "delete");
            compare(mockRemote.calls[1].id, "rdp-home");
        }

        function test_delete_confirmation_changes_when_server_is_shared() {
            create(panelComponent);
            const button = child("remoteDeleteProfile");
            const warning = child("remoteDeleteProfileWarning");
            button.clicked();
            verify(warning.visible);
            verify(warning.text.includes("함께 지워요"));
            mockRemote.profiles = mockRemote.initialProfiles.concat([
                Object.assign({}, mockRemote.initialProfiles[0], {id: "rdp-other", name: "다른 프로필"})
            ]);
            compare(widget.pendingDelete, "");
            button.clicked();
            verify(warning.visible);
            verify(warning.text.includes("비밀번호는 유지해요"));
            compare(mockRemote.calls.length, 0);
            button.clicked();
            compare(mockRemote.calls[0].fn, "delete");
            compare(mockRemote.calls[0].id, "rdp-home");
        }

        function test_shell_remote_probe_waits_for_first_panel() {
            const state = createTemporaryObject(remoteComponent, root, {preloadProbe: false});
            verify(state !== null);
            const probe = findChild(state, "remoteProbeProcess");
            verify(probe !== null);
            wait(20);
            verify(!probe.running && !state.loading && !state.probedOnce);
            create(panelComponent, {remoteState: state});
            verify(state.loading && probe.running);
            const another = createTemporaryObject(panelComponent, root, {remoteState: state});
            verify(another !== null);
            verify(probe.running);
            finish(probe, {ok: true, value: probeResult(mockRemote.profiles)});
            verify(state.probedOnce && state.available);
            const reopened = createTemporaryObject(panelComponent, root, {remoteState: state});
            verify(reopened !== null);
            verify(!probe.running && !state.loading);
            verify(state.refresh(), "an explicit refresh still works");
            finish(probe, {ok: true, value: probeResult(mockRemote.profiles)});
        }

        function test_cancel_while_remote_launch_is_published_never_starts_process() {
            const state = createRemote();
            finish(findChild(state, "remoteProbeProcess"), {ok: true, value: probeResult(mockRemote.profiles)});
            const worker = findChild(state, "remoteSessionProcess");
            const cancel = () => { if (state.phase === "connecting") state.disconnect(); };
            state.phaseChanged.connect(cancel);
            verify(!state.connect(mockRemote.profiles[0], "secret", true));
            state.phaseChanged.disconnect(cancel);
            compare(state.phase, "idle");
            verify(!worker.running);
            compare(Object.keys(worker.environment).length, 0);
            verify(state.connect(mockRemote.profiles[0], "", false));
            verify(worker.running);
            state.disconnect();
        }

        function test_cancel_ignores_late_connect_events_and_finishes_once() {
            const state = createRemote();
            const worker = findChild(state, "remoteSessionProcess");
            finish(findChild(state, "remoteProbeProcess"), {ok: true, value: probeResult(mockRemote.profiles)});
            create(panelComponent, {remoteState: state});
            verify(state.connect(mockRemote.profiles[0], "", false));
            compare(child("remoteConnectButton").text, "연결 취소");
            child("remoteConnectButton").clicked();
            compare(state.phase, "disconnecting");
            compare(child("remoteConnectButton").text, "종료 중…");
            compare(child("remoteConnectButton").enabled, false);
            compare(worker.sentSignals, [15]);
            state.handleSessionLine(JSON.stringify({event: "connecting", server: "late.local"}));
            state.handleSessionLine(JSON.stringify({event: "connected", server: "late.local"}));
            compare(state.phase, "disconnecting");
            verify(!state.statusText.includes("연결됨"));
            verify(!state.connect(mockRemote.profiles[0], "", false));
            state.handleSessionLine(JSON.stringify({event: "finished", ok: true, message: "취소 완료"}));
            compare(state.phase, "disconnecting");
            worker.running = false;
            worker.exited(0, 0);
            compare(state.phase, "idle");
            compare(state.statusText, "취소 완료");
            state.handleSessionLine(JSON.stringify({event: "connected", server: "late.local"}));
            state.handleSessionLine(JSON.stringify({event: "finished", ok: false, message: "중복"}));
            compare(state.phase, "idle");
            compare(state.statusText, "취소 완료");
            compare(state.errorMessage, "");
            worker.running = false;
            worker.exited(0, 0);
            verify(state.connect(mockRemote.profiles[0], "", false));
        }
        function test_running_client_does_not_claim_connected_and_reports_late_failure() {
            const state = createRemote();
            finish(findChild(state, "remoteProbeProcess"), {ok: true, value: probeResult(mockRemote.profiles)});
            create(panelComponent, {remoteState: state, width: 360});
            const notices = [];
            state.notified.connect(message => notices.push(message));
            verify(state.connect(mockRemote.profiles[0], "", false));
            state.handleSessionLine(JSON.stringify({event: "client-running", server: "pc.local", dpi: 125}));
            compare(state.phase, "client-running");
            verify(state.active && state.clientRunning);
            verify(child("remoteReadinessNotice").visible);
            verify(child("remoteHeroTitle").text.includes("클라이언트 실행 중"));
            compare(child("remoteConnectButton").text, "클라이언트 종료");
            compare(notices.length, 0);
            state.handleSessionLine(JSON.stringify({event: "connected", server: "stale.local"}));
            compare(state.activeServer, "pc.local");
            compare(notices.length, 0);
            verify(!state.connect(mockRemote.profiles[0], "", false));
            state.handleSessionLine(JSON.stringify({event: "finished", ok: false, message: "로그인 실패"}));
            const worker = findChild(state, "remoteSessionProcess");
            compare(state.phase, "disconnecting");
            worker.running = false;
            worker.exited(1, 0);
            compare(state.phase, "idle");
            compare(state.errorMessage, "로그인 실패");
            compare(notices.join(","), "로그인 실패");
            verify(!child("remoteReadinessNotice").visible);
        }
        function test_legacy_running_event_and_cancel_remain_unverified() {
            const state = createRemote();
            finish(findChild(state, "remoteProbeProcess"), {ok: true, value: probeResult(mockRemote.profiles)});
            verify(state.connect(mockRemote.profiles[0], "", false));
            state.handleSessionLine(JSON.stringify({event: "connected", server: "pc.local"}));
            compare(state.phase, "client-running");
            verify(!state.statusText.includes("연결됨"));
            verify(state.disconnect());
            state.handleSessionLine(JSON.stringify({event: "client-running", server: "late.local"}));
            compare(state.phase, "disconnecting");
            state.handleSessionLine(JSON.stringify({event: "finished", ok: true, message: "종료 완료"}));
            compare(state.phase, "disconnecting");
            const worker = findChild(state, "remoteSessionProcess");
            worker.running = false;
            worker.exited(0, 0);
            compare(state.phase, "idle");
        }
        function test_cancel_before_session_pid_is_allocated() {
            const state=createRemote();
            finish(findChild(state,"remoteProbeProcess"),{ok:true,value:probeResult(mockRemote.profiles)});
            const worker=findChild(state,"remoteSessionProcess");
            // Override the fixture's process ID until executable startup.
            worker.processId=0;
            verify(state.connect(mockRemote.profiles[0],"fixture-only",false));
            verify(state.disconnect());
            compare(worker.sentSignals,[]);
            compare(state.phase,"disconnecting");
            worker.running=true;
            worker.processId=1234;
            worker.started();
            compare(worker.sentSignals,[15]);
            compare(Object.keys(worker.environment).length,0);
            state.handleSessionLine(JSON.stringify({event:"finished",ok:true,message:"취소 완료"}));
            worker.running=false;
            worker.exited(0,0);
            compare(state.phase,"idle");
        }
        function test_session_launch_payload_is_released_on_start_and_failure() {
            const state = createRemote();
            finish(findChild(state, "remoteProbeProcess"), {ok: true, value: probeResult(mockRemote.profiles)});
            const worker = findChild(state, "remoteSessionProcess");
            verify(state.connect(mockRemote.profiles[0], "fixture-only", false));
            verify(!!worker.environment.MARSHMALLOW_RDP_PAYLOAD);
            worker.started();
            compare(Object.keys(worker.environment).length, 0);
            compare(state.phase, "connecting");
            verify(state.disconnect());
            worker.started();
            compare(worker.sentSignals, [15, 15]);
            state.handleSessionLine(JSON.stringify({event: "finished", ok: true}));
            worker.running = false;
            worker.exited(0, 0);
            verify(state.connect(mockRemote.profiles[0], "new-fixture-only", false));
            verify(!!worker.environment.MARSHMALLOW_RDP_PAYLOAD);
            worker.running = false;
            tryCompare(state, "phase", "idle", 2000);
            compare(Object.keys(worker.environment).length, 0);
        }
        function test_terminal_success_requires_exit_and_first_evidence() {
            const state = createRemote();
            finish(findChild(state, "remoteProbeProcess"), {ok:true,value:probeResult(mockRemote.profiles)});
            const worker=findChild(state,"remoteSessionProcess");
            const notices=[];
            state.notified.connect(message=>notices.push(message));
            verify(state.connect(mockRemote.profiles[0],"",false));
            state.handleSessionLine(JSON.stringify({event:"finished",ok:true,message:"fixture-success"}));
            compare(state.phase,"disconnecting");
            compare(notices.length,0);
            state.handleSessionLine(JSON.stringify({event:"finished",ok:false,message:"duplicate"}));
            worker.exited(9,1);
            worker.exited(0,0);
            verify(state.active);
            worker.running=false;
            compare(state.phase,"idle");
            verify(state.errorMessage.includes("확인"));
            verify(!notices.includes("fixture-success"));
            compare(notices.length,1);
            verify(state.connect(mockRemote.profiles[0],"",false));
            worker.running=false;
            worker.exited(0,0);
            tryCompare(state,"phase","idle",2000);
            verify(state.errorMessage.includes("확인"));
            compare(notices.length,2);
        }
        function test_drain_expiry_before_running_false_remains_bounded() {
            const state=createRemote();
            finish(findChild(state,"remoteProbeProcess"),{ok:true,value:probeResult(mockRemote.profiles)});
            const worker=findChild(state,"remoteSessionProcess");
            const drain=findChild(state,"remoteSessionDrain");
            verify(state.connect(mockRemote.profiles[0],"",false));
            worker.exited(0,0);
            verify(drain.running);
            drain.stop();
            drain.triggered();
            verify(state.active);
            worker.running=false;
            verify(drain.running);
            tryCompare(state,"phase","idle",2000);
            verify(state.errorMessage.includes("확인"));
        }
        function test_session_failed_start_recovers_and_can_retry() {
            const state = createRemote();
            finish(findChild(state, "remoteProbeProcess"), {ok: true, value: probeResult(mockRemote.profiles)});
            const worker = findChild(state, "remoteSessionProcess");
            verify(state.connect(mockRemote.profiles[0], "", false));
            worker.running = false; // FailedToStart: no exited or final line.
            tryCompare(state, "phase", "idle", 2000);
            verify(state.errorMessage.includes("다시"));
            verify(state.connect(mockRemote.profiles[0], "", false));
            compare(state.phase, "connecting");
        }
        function test_session_exit_waits_for_terminal_line_before_fallback() {
            const state = createRemote();
            finish(findChild(state, "remoteProbeProcess"), {ok: true, value: probeResult(mockRemote.profiles)});
            const worker = findChild(state, "remoteSessionProcess");
            verify(state.connect(mockRemote.profiles[0], "", false));
            worker.exited(1, 0);
            worker.running = false;
            compare(state.phase, "connecting");
            verify(!state.connect(mockRemote.profiles[0], "", false));
            state.handleSessionLine(JSON.stringify({event: "finished", ok: false, message: "인증을 확인하세요."}));
            compare(state.phase, "idle");
            compare(state.errorMessage, "인증을 확인하세요.");
            verify(state.connect(mockRemote.profiles[0], "", false));
            worker.exited(1, 0);
            worker.running = false;
            tryCompare(state, "phase", "idle", 2000);
            verify(state.errorMessage.includes("다시"));
        }
        function test_probe_and_management_failed_start_release_busy_and_can_retry() {
            const state = createRemote();
            const probe = findChild(state, "remoteProbeProcess");
            const probeWorker = findChild(probe, "bridgeWorker");
            probeWorker.running = false; // FailedToStart: no exit or EOF
            tryCompare(state, "loading", false, 2000);
            verify(state.probeError.includes("다시 시도"));
            verify(state.refresh());
            finish(probe, {ok:true,value:probeResult(mockRemote.profiles)});
            verify(state.available);
            const manage = findChild(state, "remoteManageProcess");
            const worker = findChild(manage, "bridgeWorker");
            verify(state.saveProfile(mockRemote.profiles[0], "fixture-only", true));
            verify(!state.deleteProfile(mockRemote.profiles[0].id));
            worker.running = false;
            tryCompare(state, "saving", false, 2000);
            verify(state.errorMessage.includes("다시 시도"));
            compare(Object.keys(worker.environment).length, 0);
            verify(state.deleteProfile(mockRemote.profiles[0].id));
            compare(Object.keys(worker.environment).length, 0);
            finish(manage, {ok:true,value:probeResult([])});
            compare(state.profiles.length, 0);
            verify(!state.saving);
        }
        function test_probe_and_management_wait_for_delayed_stdout() {
            const state = createRemote();
            const probe = findChild(state, "remoteProbeProcess");
            const worker = findChild(probe, "bridgeWorker");
            worker.running = false;
            worker.exited(0, 0);
            wait(30);
            verify(state.loading);
            verify(!state.refresh());
            worker.stdout.text = JSON.stringify({ok:true,value:probeResult(mockRemote.profiles)});
            worker.stdout.streamFinished();
            tryCompare(state, "loading", false);
            verify(state.available);
            verify(state.saveProfile(mockRemote.profiles[0], "fixture-only", true));
            const manage = findChild(state, "remoteManageProcess");
            const manager = findChild(manage, "bridgeWorker");
            manager.running = false;
            manager.exited(0, 0);
            wait(30);
            verify(state.saving);
            verify(!state.clearSecret(mockRemote.profiles[0].server));
            const saved = probeResult(mockRemote.profiles);
            saved.savedId = mockRemote.profiles[0].id;
            manager.stdout.text = JSON.stringify({ok:true,value:saved});
            manager.stdout.streamFinished();
            tryCompare(state, "saving", false);
            compare(state.statusText, "프로필을 저장했습니다.");
            compare(Object.keys(manager.environment).length, 0);
        }
        function test_superseded_probe_cannot_publish_after_reentrant_refresh() {
            const state=createRemote();
            const probe=findChild(state,"remoteProbeProcess");
            const manage=findChild(state,"remoteManageProcess");
            verify(state.deleteProfile(mockRemote.profiles[0].id));
            finish(manage,{ok:true,value:probeResult([])});
            compare(state.profiles.length,0);
            let nested=null;
            const refresh=()=>{if(!state.loading) nested=state.refresh();};
            state.loadingChanged.connect(refresh);
            try {
                finish(probe,{ok:true,value:probeResult(mockRemote.profiles)});
                compare(nested,false);
                compare(state.profiles.length,0);
                verify(!probe.running);
            } finally {state.loadingChanged.disconnect(refresh);}
            verify(state.refresh());
            finish(probe,{ok:true,value:probeResult([])});
            compare(state.profiles.length,0);
        }

        function test_probe_failure_shows_retry_until_a_successful_probe() {
            const state = createRemote();
            create(panelComponent, {remoteState: state});
            const probe = findChild(state, "remoteProbeProcess");
            finish(probe, {ok: false}, 1);
            compare(state.probedOnce, true);
            verify(state.probeError.includes("다시 시도"));
            verify(!child("remoteUnavailable").visible);
            verify(!child("remoteConnectButton").enabled);
            const retry = child("remoteRetryProbe");
            verify(retry.visible);
            retry.clicked();
            verify(probe.running);
            verify(!retry.enabled);
            finish(probe, {ok: true, value: {}});
            verify(retry.visible && retry.enabled);
            retry.clicked();
            finish(probe, {ok: true, value: probeResult(mockRemote.profiles)});
            verify(!retry.visible);
            verify(child("remoteConnectButton").enabled);
        }

        function test_validation_and_connection_errors_scroll_into_view() {
            const state = createRemote();
            const probe = findChild(state, "remoteProbeProcess");
            const initial = probeResult(mockRemote.profiles);
            finish(probe, {ok: true, value: initial});
            create(panelComponent, {remoteState: state, width: 360, height: 320});
            widget.serverText = "";
            widget.submitConnect();
            verifyErrorVisible("first validation error appears");
            child("remoteScroller").contentY = 0;
            widget.submitConnect();
            verifyErrorVisible("repeated validation error appears again after scrolling");

            state.errorMessage = "";
            child("remoteScroller").contentY = 0;
            const manage = findChild(state, "remoteManageProcess");
            verify(state.saveProfile(mockRemote.profiles[0], "", false));
            state.phase = "connecting";
            state.handleSessionLine(JSON.stringify({event: "finished", ok: false, message: "연결 실패"}));
            findChild(state,"remoteSessionProcess").exited(1,0);
            verify(probe.running);
            const saved = Object.assign({}, mockRemote.profiles[0], {id: "new-id"});
            const result = probeResult([saved]);
            result.savedId = saved.id;
            finish(manage, {ok: true, value: result});
            finish(probe, {ok: true, value: initial});
            compare(state.profiles[0].id, saved.id);
            compare(state.errorMessage, "연결 실패");
            verifyErrorVisible("connection error remains visible after profile refresh");

            const scroller = child("remoteScroller");
            const error = child("remoteError");
            const errorScroll = scroller.contentY;
            mouseWheel(scroller, scroller.width - 3, scroller.height / 2, 0, 720);
            tryVerify(() => scroller.contentY < errorScroll && !scroller.moving);
            widget.width = 320;
            tryCompare(scroller, "width", 320);
            verify(waitForRendering(widget));
            verify(error.mapToItem(scroller, 0, 0).y >= scroller.height,
                   "layout changes respect the scroll position the user chose");
        }
    }
}
