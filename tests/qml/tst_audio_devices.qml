// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import Quickshell
import Quickshell.Services.Pipewire
import "../../companion-shell" as Shell

// Every node here is a stand-in; the PipeWire module is the test double, so no
// real default device or volume can change.
Item {
    id: root
    width: 360
    height: 900
    Shell.Config { id: config }

    component Audio: QtObject {
        property real volume: 0.5
        property bool muted: false
    }
    // Use QObjects so delegates observe the same identity as the live graph.
    Component {
        id: nodeFixture
        QtObject {
            property int id: 0
            property string name: ""
            property string description: ""
            property string nickname: ""
            property bool isSink: true
            property bool isStream: false
            property bool ready: true
            property var properties: ({})
            property var audio: speakerAudio
        }
    }
    Audio { id: speakerAudio }
    Audio { id: hdmiAudio }
    Audio { id: budsAudio }
    Audio { id: micAudio; volume: 0.4; muted: true }
    Audio { id: headsetAudio }
    Audio { id: playerAudio; volume: 0.8 }
    Audio { id: mpvAudio; volume: 0.3 }
    function node(fields) {
        return nodeFixture.createObject(root, fields);
    }
    readonly property var speaker: node({id: 40, name: "alsa_output.pci-0000_00_1f.3.analog-stereo", description: "내장 오디오 아날로그 스테레오",
        properties: {"media.class": "Audio/Sink", "device.api": "alsa", "device.bus": "pci", "object.serial":"140",
            "audio.position":"[ FL, FR ]", "audio.channels":"2"}})
    readonly property var hdmi: node({id: 41, name: "alsa_output.pci-0000_01_00.1.hdmi-stereo", description: "HDMI / DisplayPort 1 출력",
        properties: {"media.class": "Audio/Sink", "device.api": "alsa", "object.serial":"141"}, audio: hdmiAudio})
    readonly property var buds: node({id: 42, name: "bluez_output.AA_BB_CC_DD_EE_FF.1", description: "무선 이어폰", audio: budsAudio})
    readonly property var nullSink: node({id: 43, name: "easyeffects_sink", description: "Easy Effects Sink",
        properties: {"media.class": "Audio/Sink", "factory.name": "support.null-audio-sink"}})
    readonly property var monitor: node({id: 44, name: "alsa_output.pci-0000_00_1f.3.analog-stereo.monitor", isSink: false})
    readonly property var mic: node({id: 50, name: "alsa_input.usb-Mic-00.mono-fallback", description: "USB 마이크", isSink: false,
        properties: {"media.class": "Audio/Source", "device.api": "alsa", "device.bus": "usb", "object.serial":"150"}, audio: micAudio})
    readonly property var headset: node({id: 51, name: "alsa_input.pci.headset-mono", description: "헤드셋 마이크", isSink: false,
        properties: {"media.class": "Audio/Source", "device.api": "alsa", "device.form-factor": "headset"}, audio: headsetAudio})
    readonly property var virtualSource: node({id: 52, name: "rnnoise_source", description: "Noise Canceling source", isSink: false,
        properties: {"media.class": "Audio/Source/Virtual"}})
    readonly property var player: node({id: 60, name: "Firefox", isSink: false, isStream: true, audio: playerAudio,
        properties: {"media.class": "Stream/Output/Audio", "application.name": "Firefox", "application.process.binary": "firefox", "media.name": "노래"}})
    readonly property var unboundPlayer: node({id: 61, name: "mpv", isSink: false, isStream: true, ready: false, audio: mpvAudio})
    readonly property var boundPlayer: node({id: 61, name: "mpv", isSink: false, isStream: true, audio: mpvAudio,
        properties: {"media.class": "Stream/Output/Audio"}})
    readonly property var recorder: node({id: 62, name: "OBS", isSink: true, isStream: true, properties: {"media.class": "Stream/Input/Audio"}})
    readonly property var camera: node({id: 70, name: "v4l2_input", isSink: false, audio: null})

    readonly property var everything: [speaker, hdmi, buds, nullSink, monitor, mic, headset, virtualSource,
                                       player, unboundPlayer, recorder, camera]

    Shell.AudioDeviceState { id: state }
    Component { id: panelComponent; Shell.AudioDevicePanel { theme: config; width: root.width } }
    Component { id: fallbackComponent; Rectangle { width: 48; height: 48; activeFocusOnTab: true; focus: false } }

    TestCase {
        name: "AudioDevices"
        when: windowShown
        function reset() {
            Pipewire.ready = false;
            Pipewire.nodes = {values: []};
            Pipewire.defaultAudioSink = null;
            Pipewire.defaultAudioSource = null;
            Pipewire.preferredDefaultAudioSink = null;
            Pipewire.preferredDefaultAudioSource = null;
            state.verifyTimeout = 4000;
            state.clear(true);
            state.clear(false);
            state.outputMessage = "";
            state.inputMessage = "";
            speakerAudio.muted = false;
            speakerAudio.volume = 0.5;
            playerAudio.volume = 0.8;
            playerAudio.muted = false;
            micAudio.volume = 0.4;
            micAudio.muted = true;
            mpvAudio.volume = 0.3;
            mpvAudio.muted = false;
        }
        function init() { reset(); }
        function cleanup() { reset(); }
        function live() {
            Pipewire.nodes = {values: root.everything};
            Pipewire.defaultAudioSink = root.speaker;
            Pipewire.defaultAudioSource = root.mic;
            Pipewire.ready = true;
        }
        function ids(list) { return list.map(node => node.id); }

        function test_lists_only_hardware_devices_and_playback_streams() {
            Pipewire.nodes = {values: root.everything};
            compare(state.outputs.length, 0, "nothing is listed before PipeWire is ready");
            compare(state.tracker.objects.length, 0);
            live();
            compare(ids(state.outputs), [40, 41, 42], "monitor and null sink are left out");
            compare(ids(state.inputs), [50, 51], "monitor and virtual source are left out");
            compare(ids(state.streams), [60, 61], "capture streams are not app volumes");
            verify(state.tracker.objects.includes(root.nullSink), "a candidate stays bound so it cannot flap");
            verify(state.tracker.objects.includes(root.player));
            verify(!state.tracker.objects.includes(root.recorder));
            verify(!state.tracker.objects.includes(root.camera));
            Pipewire.ready = false;
            compare(state.tracker.objects.length, 0);
        }

        function test_choice_is_confirmed_only_by_the_observed_default() {
            live();
            verify(state.select(true, root.hdmi));
            compare(Pipewire.preferredDefaultAudioSink, root.hdmi);
            compare(state.outputRequest.id, 41);
            compare(state.defaultSinkId, 40, "nothing claims success before PipeWire reports it");
            Pipewire.defaultAudioSink = root.hdmi;
            compare(state.outputRequest, null);
            compare(state.outputMessage, "");
            verify(!state.select(true, root.hdmi), "the current device is not chosen again");
            verify(!state.select(true, root.nullSink), "a virtual node cannot be chosen from here");
            verify(!state.select(false, root.speaker), "an output is not a microphone");
            verify(state.select(false, root.headset));
            compare(Pipewire.preferredDefaultAudioSource, root.headset);
            Pipewire.defaultAudioSource = root.headset;
            compare(state.inputRequest, null);
        }

        function test_device_selection_retires_during_publication() {
            live();
            function removeAndReturn() {
                if (!state.outputRequest) return;
                Pipewire.nodes = {values: root.everything.filter(node => node !== root.hdmi)};
                // Force the observation at the same synchronous boundary.
                state.check(true);
                Pipewire.nodes = {values: root.everything};
                state.check(true);
            }
            state.outputRequestChanged.connect(removeAndReturn);
            try {
                verify(!state.select(true, root.hdmi));
                compare(Pipewire.preferredDefaultAudioSink, null);
                compare(state.outputRequest, null);
                verify(!state.outputVerify.running);
            } finally { state.outputRequestChanged.disconnect(removeAndReturn); }
            verify(state.select(true, root.hdmi));
            compare(Pipewire.preferredDefaultAudioSink, root.hdmi);
        }

        function test_detailed_selection_cannot_write_reconnected_node_during_publication() {
            live();
            let nested=null;
            const revoke=()=>{
                if (!state.outputRequest) return;
                nested=state.select(true,root.hdmi);
                Pipewire.nodes={values:root.everything.filter(node=>node!==root.hdmi)};
                Pipewire.nodes={values:root.everything};
            };
            state.outputRequestChanged.connect(revoke);
            try {
                verify(!state.select(true,root.hdmi));
                compare(nested,false);
                compare(Pipewire.preferredDefaultAudioSink,null);
                compare(state.outputRequest,null);
                verify(!state.outputVerify.running);
            } finally { state.outputRequestChanged.disconnect(revoke); }
            verify(state.select(true,root.hdmi));
            compare(Pipewire.preferredDefaultAudioSink,root.hdmi);
        }

        function test_cancelled_audio_helpers_revoke_late_start_acknowledgement() {
            live();
            micAudio.muted = false;
            const panel = createTemporaryObject(panelComponent,root);
            const mic = findChild(panel,"microphoneTestCard");
            const speaker = findChild(panel,"speakerTestCard");
            const micWorker = findChild(mic,"microphoneTestWorker");
            const speakerWorker = findChild(speaker,"speakerTestWorker");
            tryVerify(() => mic.eligible && speaker.eligible);
            verify(mic.start());
            micWorker.running = false; // launch pending, no child to signal
            mic.stop("cancel");
            verify(!mic.accepting && mic.awaitingExit);
            compare(micWorker.sentSignals.length,0);
            micWorker.running = true;
            micWorker.started();
            compare(micWorker.sentSignals,[15]);
            verify(micWorker.writes.includes("STOP\n"));
            verify(!mic.start());
            micWorker.stdout.read(JSON.stringify({run:String(mic.runId),event:"level",peak:90}));
            verify(!mic.hasSample);
            micWorker.running = false;
            micWorker.exited(0,0);
            verify(!mic.measurementReady);
            verify(mic.start());
            const run = mic.runId;
            micWorker.started();
            compare(micWorker.sentSignals,[15]);
            compare(mic.runId,run);
            mic.stop("cancel");
            micWorker.running = false;
            micWorker.exited(0,0);

            verify(speaker.start("both"));
            speaker.stop("cancel"); // running was requested before started
            const previous = speakerWorker.sentSignals.length;
            speakerWorker.started();
            compare(speakerWorker.sentSignals.length,previous+1);
            compare(speakerWorker.sentSignals[speakerWorker.sentSignals.length-1],15);
            verify(!speaker.start("both"));
            speakerWorker.running = false;
            speakerWorker.exited(0,0);
            verify(!speaker.feedbackReady);
        }
        function test_microphone_test_is_explicit_bounded_and_never_switches_target() {
            live();
            const panel = createTemporaryObject(panelComponent,root);
            const card = findChild(panel,"microphoneTestCard");
            const toggle = findChild(card,"microphoneTestToggle");
            const worker = findChild(card,"microphoneTestWorker");
            verify(!worker.running);
            verify(!toggle.enabled,"muted microphone must not be enabled automatically");
            micAudio.muted=false;
            tryVerify(()=>toggle.enabled && toggle.height>=48);
            verify(card.start());
            compare(worker.command.slice(-2),["150",String(card.runId)]);
            const firstRun=String(card.runId);
            function report(record, run) {
                worker.stdout.read(JSON.stringify(Object.assign({},record,{run:run || String(card.runId)})));
            }
            verify(!card.hasSample);
            report({event:"level",peak:0});
            verify(card.hasSample);
            report({event:"level",peak:62});
            compare(card.maximum,62);
            report({event:"level",peak:200});
            compare(card.peak,62);
            report({event:"end",reason:"finished"});
            worker.running=false;
            worker.exited(0,0);
            verify(card.message.includes("62%"));
            verify(card.start());
            report({event:"level",peak:99},firstRun);
            verify(!card.hasSample,"late prior-run samples are ignored");
            Pipewire.defaultAudioSource=root.headset;
            tryCompare(card,"accepting",false);
            verify(worker.sentSignals.includes(15));
            report({event:"level",peak:90});
            verify(!card.hasSample);
            worker.running=false;
            worker.exited(0,0);
            Pipewire.defaultAudioSource=root.mic;
            verify(card.start());
            panel.microphoneTestRequested=false;
            tryCompare(card,"accepting",false);
            compare(card.maximum,0);
            compare(card.message,"");
            worker.running=false;
            worker.exited(0,0);
            compare(Pipewire.preferredDefaultAudioSource,null);
            compare(micAudio.volume,0.4);
            verify(!micAudio.muted);
        }
        function test_microphone_meter_peak_marker_and_stale_toggle() {
            live();
            const panel=createTemporaryObject(panelComponent,root,{width:260});
            const card=findChild(panel,"microphoneTestCard");
            const worker=findChild(card,"microphoneTestWorker");
            const toggle=findChild(card,"microphoneTestToggle");
            micAudio.muted=false;
            tryVerify(()=>card.eligible);
            verify(card.start());
            function report(record) {
                worker.stdout.read(JSON.stringify(Object.assign({},record,{run:String(card.runId)})));
            }
            report({event:"level",peak:80});
            report({event:"level",peak:20});
            const track=findChild(card,"microphoneSignalTrack");
            const fill=findChild(card,"microphoneSignalFill");
            const marker=findChild(card,"microphoneSignalMaximum");
            tryVerify(()=>track.width>30 && marker.visible);
            fuzzyCompare(fill.width,fill.parent.width*0.2,0.01);
            verify(marker.x>fill.x+fill.width);
            card.LayoutMirroring.enabled=true;
            tryVerify(()=>fill.x>0 && marker.x<fill.x);
            // A stop contact that outlives completion cannot become Start.
            toggle.forceActiveFocus(Qt.TabFocusReason);
            keyPress(Qt.Key_Space);
            report({event:"end",reason:"finished"});
            worker.running=false;
            worker.exited(0,0);
            const run=card.runId;
            keyRelease(Qt.Key_Space);
            compare(card.runId,run);
            verify(!worker.running);
            verify(card.measurementReady);
            panel.visible=false;
            verify(!card.measurementReady);
            verify(!card.start());
            panel.visible=true;
            verify(card.start());
            panel.visible=false;
            tryCompare(card,"accepting",false);
            verify(worker.sentSignals.includes(15));
            worker.running=false;
            worker.exited(0,0);
            verify(!card.hasSample);
        }
        function test_unanswered_choice_fails_honestly() {
            live();
            state.verifyTimeout = 60;
            verify(state.select(true, root.buds));
            verify(state.outputRequest);
            tryVerify(() => state.outputRequest === null, 1000);
            verify(state.outputMessage.indexOf("바뀌지 않았습니다") >= 0, state.outputMessage);
            verify(state.outputMessage.indexOf("무선 이어폰") >= 0);
            compare(state.defaultSinkId, 40);
            verify(state.select(false, root.headset));
            tryVerify(() => state.inputRequest === null, 1000);
            verify(state.inputMessage.indexOf("마이크가 바뀌지") >= 0, state.inputMessage);
            verify(state.outputMessage.includes("무선 이어폰"), "input failure does not erase output failure");
        }

        function test_speaker_test_requires_observed_target_and_stops_on_change() {
            live();
            const panel=createTemporaryObject(panelComponent,root);
            panel.width=260;
            const card=findChild(panel,"speakerTestCard");
            const left=findChild(card,"speakerTestLeft");
            const worker=findChild(card,"speakerTestWorker");
            verify(!worker.running);
            tryVerify(()=>left.visible && left.enabled && left.height>=48);
            const both=findChild(card,"speakerTestBoth");
            both.forceActiveFocus(Qt.TabFocusReason);
            keyPress(Qt.Key_Space);
            verify(both.held);
            Pipewire.defaultAudioSink=root.hdmi;
            keyRelease(Qt.Key_Space);
            verify(!worker.running,"a held button cannot follow a new output");
            Pipewire.defaultAudioSink=root.speaker;
            verify(card.start("left"));
            compare(worker.command.slice(-2),["140","left"]);
            verify(!card.start("right"));
            speakerAudio.muted=true;
            tryCompare(card,"cancelled",true);
            verify(worker.sentSignals.includes(15));
            worker.running=false;
            worker.exited(0,0);
            verify(!card.message.includes("재생 요청이 끝났습니다"));
            speakerAudio.muted=false;
            verify(card.start("right"));
            Pipewire.defaultAudioSink=root.hdmi;
            tryCompare(card,"cancelled",true);
            worker.running=false;
            worker.exited(0,0);
            verify(!left.visible);
            verify(!card.start("left"));
            both.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Space);
            verify(card.busy);
            tryVerify(()=>findChild(card,"speakerTestStop").activeFocus);
            compare(worker.command.slice(-2),["141","both"]);
            worker.running=false;
            worker.exited(0,0);
            verify(card.message.includes("실제로 소리가 들렸는지"));
            tryVerify(()=>both.activeFocus);
            verify(card.start("both"));
            panel.enabled=false;
            tryCompare(card,"cancelled",true);
            worker.running=false;
            worker.exited(0,0);
            compare(card.message,"");
            compare(Pipewire.preferredDefaultAudioSink,null);
            compare(speakerAudio.volume,0.5);
            verify(!speakerAudio.muted);
        }

        function test_speaker_feedback_is_explicit_per_channel_and_cleared_on_target_change() {
            live();
            const panel=createTemporaryObject(panelComponent,root,{width:260});
            const card=findChild(panel,"speakerTestCard");
            const worker=findChild(card,"speakerTestWorker");
            const heard=findChild(card,"speakerTestHeard");
            const notHeard=findChild(card,"speakerTestNotHeard");
            function finish(code) {
                worker.running=false;
                worker.exited(code,0);
            }
            verify(!card.confirmHearing("heard"));
            verify(card.start("left"));
            verify(!card.confirmHearing("heard"));
            finish(0);
            compare(card.pendingChannel,"left");
            compare(card.results.left,"untested");
            tryVerify(()=>heard.visible && heard.enabled && heard.height>=48 && notHeard.height>=48);
            heard.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(card.results.left,"heard");
            verify(!card.confirmHearing("not-heard"));
            verify(card.start("right"));
            finish(0);
            verify(card.confirmHearing("not-heard"));
            compare(card.results.right,"not-heard");
            compare(card.results.left,"heard");
            Quickshell.clipboardText="기존";
            const copy=findChild(card,"speakerTestCopyResults");
            tryVerify(()=>copy.visible && copy.enabled && copy.height>=48);
            copy.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            const report=Quickshell.clipboardText;
            verify(report.includes("왼쪽: 들림"));
            verify(report.includes("오른쪽: 들리지 않음"));
            verify(!report.includes("140"));
            verify(card.start("left"));
            verify(!card.copyResults());
            compare(Quickshell.clipboardText,report);
            finish(1);
            compare(card.results.left,"untested");
            compare(card.results.right,"not-heard");
            verify(!card.confirmHearing("heard"));
            verify(card.start("both"));
            finish(0);
            Pipewire.defaultAudioSink=root.hdmi;
            tryCompare(card,"pendingChannel","");
            verify(!card.confirmHearing("heard"));
            compare(card.results.right,"untested");
            verify(!card.copyResults());
            verify(card.start("both"));
            finish(0);
            verify(card.confirmHearing("heard"));
            compare(card.results.both,"heard");
            panel.enabled=false;
            tryCompare(card,"eligible",false);
            compare(card.results.both,"untested");
            verify(!card.confirmHearing("heard"));
        }

        function test_microphone_diagnostic_counts_and_feedback_are_bounded_and_ephemeral() {
            live();
            const panel=createTemporaryObject(panelComponent,root,{width:260});
            const card=findChild(panel,"microphoneTestCard");
            const worker=findChild(card,"microphoneTestWorker");
            micAudio.muted=false;
            tryVerify(()=>card.eligible);
            verify(card.start());
            function report(record) {
                worker.stdout.read(JSON.stringify(Object.assign({},record,{run:String(card.runId)})));
            }
            report({event:"level",peak:0});
            report({event:"level",peak:4});
            report({event:"level",peak:95});
            report({event:"level",peak:100});
            report({event:"level",peak:101});
            compare(card.sampleCount,4);
            compare(card.nearFullCount,2);
            compare(card.maximum,100);
            for (let i=0;i<110;i++) report({event:"level",peak:10});
            compare(card.sampleCount,100);
            compare(card.nearFullCount,2);
            report({event:"end",reason:"finished"});
            worker.running=false;
            worker.exited(0,0);
            verify(card.measurementReady);
            verify(card.measurementAdvice().includes("최대치"));
            Quickshell.clipboardText="기존";
            const copy=findChild(card,"microphoneMeasurementCopy");
            tryVerify(()=>copy.visible && copy.enabled && copy.height>=48);
            copy.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            const summary=Quickshell.clipboardText;
            verify(summary.includes("최대 신호: 100%"));
            verify(summary.includes("95% 이상 구간: 2개"));
            verify(!summary.includes("150"));
            verify(card.start());
            verify(!card.copyMeasurement());
            compare(Quickshell.clipboardText,summary);
            compare(card.sampleCount,0);
            compare(card.nearFullCount,0);
            verify(!card.measurementReady);
            report({event:"level",peak:3});
            report({event:"end",reason:"finished"});
            worker.running=false;
            worker.exited(0,0);
            verify(card.measurementAdvice().includes("작"));
            panel.microphoneTestRequested=false;
            tryVerify(()=>!card.measurementReady);
            compare(card.sampleCount,0);
            compare(card.nearFullCount,0);
            verify(!card.copyMeasurement());
        }

        function test_unplug_or_pipewire_loss_while_waiting() {
            live();
            verify(state.select(true, root.buds));
            Pipewire.nodes = {values: root.everything.filter(node => node !== root.buds)};
            compare(state.outputRequest, null);
            verify(state.outputMessage.indexOf("분리") >= 0, state.outputMessage);
            verify(state.select(true, root.hdmi));
            compare(state.outputMessage, "", "a new choice clears the old failure");
            Pipewire.ready = false;
            compare(state.outputRequest, null);
            verify(state.outputMessage.indexOf("PipeWire") >= 0);
        }

        function test_concurrent_output_and_input_have_independent_confirmation() {
            live();
            const panel = createTemporaryObject(panelComponent, root);
            const audio = panel.audio;
            audio.verifyTimeout = 100;
            const out = findChild(panel, "audioDeviceOutput_41");
            const input = findChild(panel, "audioDeviceInput_51");
            verify(audio.select(true, root.hdmi));
            verify(audio.select(false, root.headset));
            compare(out.status, "바꾸는 중…");
            compare(input.status, "바꾸는 중…");
            verify(!audio.select(true, root.speaker), "current output does not cancel an in-flight choice");
            verify(!audio.select(false, root.headset), "repeated request does not restart the deadline");
            Pipewire.defaultAudioSource = root.headset;
            compare(input.status, "사용 중");
            compare(out.status, "바꾸는 중…");
            compare(audio.inputRequest, null);
            tryVerify(() => findChild(panel, "audioOutputMessage").visible, 1000);
            verify(!findChild(panel, "audioInputMessage").visible);
            compare(audio.defaultSinkId, 40);
        }

        function test_concurrent_failures_and_directional_retry() {
            live();
            state.verifyTimeout = 80;
            verify(state.select(true, root.buds));
            verify(state.select(false, root.headset));
            Pipewire.nodes = {values: root.everything.filter(node => node !== root.buds)};
            compare(state.outputRequest, null);
            verify(state.outputMessage.includes("분리"));
            compare(state.inputRequest.id, 51);
            tryVerify(() => state.inputRequest === null, 1000);
            verify(state.inputMessage.includes("마이크가 바뀌지"));
            verify(state.outputMessage.includes("분리"));
            verify(state.select(true, root.hdmi));
            compare(state.outputMessage, "");
            verify(state.inputMessage.includes("마이크가 바뀌지"));
            verify(state.select(false, root.headset));
            Pipewire.ready = false;
            compare(state.outputRequest, null);
            compare(state.inputRequest, null);
            verify(state.outputMessage.includes("PipeWire"));
            verify(state.inputMessage.includes("PipeWire"));
        }

        function test_device_labels_and_kinds() {
            live();
            const panel = createTemporaryObject(panelComponent, root);
            const logic = panel.audio;
            verify(logic !== null);
            const row = id => findChild(panel, "audioDeviceOutput_" + id);
            compare(row(40).label, "내장 오디오 아날로그 스테레오, 스피커");
            compare(row(41).label, "HDMI / DisplayPort 1 출력, 디스플레이");
            compare(row(42).label, "무선 이어폰, 블루투스");
            compare(findChild(panel, "audioDeviceInput_51").label, "헤드셋 마이크, 헤드셋");
            compare(findChild(panel, "audioDeviceInput_50").label, "USB 마이크, 마이크");
            verify(row(40).current);
            compare(row(40).Accessible.description, "사용 중");
            verify(!row(41).current);
        }

        function test_panel_states_selection_and_hot_unplug_focus() {
            const fallback = createTemporaryObject(fallbackComponent, root);
            const panel = createTemporaryObject(panelComponent, root, {fallbackFocus: fallback});
            verify(findChild(panel, "audioDevicesUnavailable").visible);
            verify(!findChild(panel, "audioOutputsEmpty").visible);
            Pipewire.ready = true;
            verify(!findChild(panel, "audioDevicesUnavailable").visible);
            verify(findChild(panel, "audioOutputsEmpty").visible);
            verify(findChild(panel, "audioInputsEmpty").visible);
            verify(findChild(panel, "appVolumesEmpty").visible);
            live();
            waitForRendering(panel);
            verify(!findChild(panel, "audioOutputsEmpty").visible);

            const first = findChild(panel, "audioDeviceOutput_40");
            const second = findChild(panel, "audioDeviceOutput_41");
            const third = findChild(panel, "audioDeviceOutput_42");
            for (const row of [first, second, third]) {
                verify(row.height >= 48, "touch target");
                verify(row.width <= panel.width);
            }
            first.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Down);
            verify(second.activeFocus);
            keyClick(Qt.Key_Down);
            verify(third.activeFocus);
            keyClick(Qt.Key_Up);
            verify(second.activeFocus);
            keyClick(Qt.Key_Return);
            compare(Pipewire.preferredDefaultAudioSink, root.hdmi);
            compare(second.status, "바꾸는 중…");
            Pipewire.defaultAudioSink = root.hdmi;
            verify(second.current);
            compare(second.status, "사용 중");
            verify(!first.current);

            // The focused device is unplugged: focus stays in the list.
            Pipewire.nodes = {values: root.everything.filter(node => node !== root.hdmi)};
            Pipewire.defaultAudioSink = root.speaker;
            tryVerify(() => findChild(panel, "audioDeviceOutput_42") && findChild(panel, "audioDeviceOutput_42").activeFocus);
            // Every output is gone: focus returns to the section's opener.
            Pipewire.nodes = {values: [root.mic, root.player]};
            Pipewire.defaultAudioSink = null;
            tryVerify(() => fallback.activeFocus);
            verify(findChild(panel, "audioOutputsEmpty").visible);
        }

        function test_status_seal_reserves_name_space_and_rejects_stale_selection() {
            live();
            const panel = createTemporaryObject(panelComponent, root);
            const row = findChild(panel, "audioDeviceOutput_41");
            const name = findChild(row, "audioDeviceName");
            const seal = findChild(row, "audioDeviceStatusSeal");
            const slot = findChild(row, "audioDeviceStatusSlot");
            waitForRendering(panel);
            const width = name.width;
            const reserved = slot.width;
            verify(!seal.visible);
            mousePress(row);
            // Same device object, but the observed default changed and
            // returned during the held contact.
            Pipewire.defaultAudioSink = root.buds;
            Pipewire.defaultAudioSink = root.speaker;
            mouseRelease(row);
            compare(Pipewire.preferredDefaultAudioSink, null);
            mouseClick(row);
            compare(Pipewire.preferredDefaultAudioSink, root.hdmi);
            tryVerify(() => row.waiting && seal.visible);
            compare(name.width, width);
            compare(slot.width, reserved);
            Pipewire.defaultAudioSink = root.hdmi;
            tryVerify(() => row.current && seal.visible);
            compare(name.width, width);
            compare(slot.width, reserved);
            panel.width = 180;
            tryVerify(() => !row.statusSlot.showText);
            verify(seal.visible);
            compare(row.Accessible.description, "사용 중");
            verify(row.height >= 48);
        }
        function test_virtual_default_is_named_not_hidden() {
            live();
            Pipewire.defaultAudioSink = root.nullSink;
            const panel = createTemporaryObject(panelComponent, root);
            const note = findChild(panel, "audioOutputOther");
            verify(note.visible);
            verify(note.text.indexOf("Easy Effects Sink") >= 0);
        }

        function test_failure_is_shown_under_the_right_list() {
            live();
            const panel = createTemporaryObject(panelComponent, root);
            panel.audio.verifyTimeout = 50;
            mouseClick(findChild(panel, "audioDeviceInput_51"));
            compare(Pipewire.preferredDefaultAudioSource, root.headset);
            const inputMessage = findChild(panel, "audioInputMessage");
            tryVerify(() => inputMessage.visible, 1000);
            verify(!findChild(panel, "audioOutputMessage").visible);
            compare(inputMessage.Accessible.role, Accessible.AlertMessage);
            compare(micAudio.volume, 0.4, "a failed choice changes no level");
        }

        function test_selected_microphone_level_and_mute() {
            live();
            const panel = createTemporaryObject(panelComponent, root);
            const level = findChild(panel, "selectedMicrophoneLevel");
            verify(level.visible);
            compare(level.value, 40);
            level.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Right);
            fuzzyCompare(micAudio.volume, 0.45, 0.001);
            verify(micAudio.muted, "changing the level does not unmute");
            const mute = findChild(panel, "selectedMicrophoneMute");
            verify(mute.Accessible.checked);
            mouseClick(mute);
            verify(!micAudio.muted);
            compare(mute.label, "선택한 마이크 음소거");
            Pipewire.defaultAudioSource = root.headset;
            compare(level.value, 50, "the controls follow the newly chosen microphone");
            Pipewire.defaultAudioSource = null;
            verify(!findChild(panel, "selectedMicrophone").visible);
        }

        function test_same_app_streams_are_distinct_and_long_labels_do_not_overlap() {
            live();
            const second = root.node({id: 63, name: "Firefox", isSink: false, isStream: true,
                audio: mpvAudio, properties: {"media.class": "Stream/Output/Audio",
                    "application.name": "Firefox", "media.name": "매우 긴 동영상 제목 ".repeat(10)}});
            Pipewire.nodes = {values: root.everything.filter(node => node !== root.unboundPlayer).concat([second])};
            const panel = createTemporaryObject(panelComponent, root);
            const first = findChild(panel, "appVolumeLevel_60");
            const other = findChild(panel, "appVolumeLevel_63");
            verify(first !== null && other !== null);
            compare(first.label, "노래 · Firefox");
            verify(other.label.endsWith(" · Firefox"));
            verify(other.Accessible.name.includes("매우 긴 동영상 제목"));
            const caption = findChild(other, "levelCaption");
            const value = findChild(other, "levelValueLabel");
            verify(caption !== null && value !== null);
            waitForRendering(panel);
            verify(caption.x + caption.width <= value.x - 8,
                "long labels must not overlap the numeric level");
            verify(caption.truncated);
            // A metadata update on the same node must invalidate all peers' labels.
            second.properties = Object.assign({}, second.properties, {"media.name": "노래"});
            tryCompare(first, "label", "스트림 60 · Firefox");
            tryCompare(other, "label", "스트림 63 · Firefox");
            second.properties = Object.assign({}, second.properties, {"media.name": "동영상"});
            tryCompare(first, "label", "노래 · Firefox");
            tryCompare(other, "label", "동영상 · Firefox");
            mouseClick(findChild(panel, "appVolumeMute_63"));
            verify(mpvAudio.muted);
            verify(!playerAudio.muted, "only the intended live stream changes");
            Pipewire.nodes = {values: root.everything};
            compare(findChild(panel, "appVolumeLevel_60").label, "Firefox");
            second.destroy();
        }

        function test_app_volume_search_keeps_live_rows_and_blocks_hidden_edits() {
            live();
            Pipewire.nodes = {values: root.everything.map(node => node === root.unboundPlayer ? root.boundPlayer : node)};
            const panel = createTemporaryObject(panelComponent, root);
            const search = findChild(panel,"appVolumeSearch");
            const firefox = findChild(panel,"appVolumeLevel_60");
            const mpv = findChild(panel,"appVolumeLevel_61");
            const mute = findChild(panel,"appVolumeMute_61");
            tryVerify(() => search.visible && search.height >= 48);
            search.text = "ＦＩＲＥＦＯＸ 노래";
            tryVerify(() => firefox.visible && !mpv.visible);
            compare(findChild(panel,"appVolumeSearchCount").text,"검색 결과 1개 / 2개");
            verify(!mpv.enabled && !mute.enabled);
            mpv.settled(90);
            mute.clicked();
            compare(mpvAudio.volume,0.3);
            verify(!mpvAudio.muted);
            firefox.settled(60);
            compare(playerAudio.volume,0.6);
            search.text = "없는 앱";
            verify(findChild(panel,"appVolumeSearchCount").text.includes("없습니다"));
            search.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Escape);
            compare(search.text,"");
            tryVerify(() => firefox.visible && mpv.visible);
            compare(findChild(panel,"appVolumeLevel_60"),firefox,"filtering retains the slider");
            compare(findChild(panel,"appVolumeLevel_61"),mpv);
            search.text = "mpv";
            tryVerify(() => !firefox.visible && mpv.visible);
            search.text = "";
            tryVerify(() => firefox.visible && mpv.visible);
        }
        function test_app_volume_rows() {
            live();
            const panel = createTemporaryObject(panelComponent, root);
            let firefox = findChild(panel, "appVolumeLevel_60");
            verify(firefox !== null);
            compare(firefox.label, "Firefox");
            compare(firefox.value, 80);
            playerAudio.volume = 1.30;
            compare(firefox.value, 100, "writes stay within the slider range");
            compare(firefox.Accessible.description, "130%");
            compare(playerAudio.volume, 1.30, "showing the stream never changes its gain");
            playerAudio.volume = 0.8;
            firefox.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Left);
            fuzzyCompare(playerAudio.volume, 0.75, 0.001);
            keyClick(Qt.Key_End);
            fuzzyCompare(playerAudio.volume, 1.0, 0.001);
            const mute = findChild(panel, "appVolumeMute_60");
            verify(mute.width >= 48 && mute.height >= 48);
            mouseClick(mute);
            verify(playerAudio.muted);
            compare(mute.label, "Firefox 음소거 해제");

            // A stream that is not bound yet shows no invented level.
            const mpv = findChild(panel, "appVolumeLevel_61");
            verify(!mpv.enabled);
            verify(!findChild(panel, "appVolumeMute_61").enabled);
            compare(mpvAudio.volume, 0.3);
            Pipewire.nodes = {values: root.everything.map(node => node === root.unboundPlayer ? root.boundPlayer : node)};
            const bound = findChild(panel, "appVolumeLevel_61");
            verify(bound.enabled);
            compare(bound.value, 30);
            compare(bound.label, "mpv");

            // The app closes while its slider has focus.
            const again = findChild(panel, "appVolumeLevel_60");
            again.forceActiveFocus(Qt.TabFocusReason);
            Pipewire.nodes = {values: [root.speaker, root.mic, root.boundPlayer]};
            tryVerify(() => findChild(panel, "appVolumeLevel_61").activeFocus);
            compare(findChild(panel, "appVolume_60"), null);
        }


        function test_recycled_device_id_does_not_confirm_or_accept_old_selection() {
            live();
            verify(state.select(true, root.hdmi));
            const replacement = root.node({id: root.hdmi.id, name: "replacement"});
            Pipewire.nodes = {values: root.everything.map(node => node === root.hdmi ? replacement : node)};
            Pipewire.defaultAudioSink = replacement;
            compare(state.outputRequest, null);
            verify(state.outputMessage.includes("분리"));
            Pipewire.preferredDefaultAudioSink = null;
            verify(!state.select(true, root.hdmi));
            compare(Pipewire.preferredDefaultAudioSink, null);
        }

        function test_removed_stream_or_previous_microphone_cannot_be_edited() {
            live();
            Pipewire.defaultAudioSource = root.headset;
            verify(!state.setNodeVolume(root.mic, 90));
            verify(!state.toggleNodeMute(root.mic));
            compare(micAudio.volume, 0.4);
            verify(micAudio.muted);
            Pipewire.nodes = {values: root.everything.filter(node => node !== root.player)};
            verify(!state.setNodeVolume(root.player, 10));
            verify(!state.toggleNodeMute(root.player));
            compare(playerAudio.volume, 0.8);
            verify(!playerAudio.muted);
            verify(!state.toggleNodeMute(root.recorder));
        }

        function test_microphone_change_cancels_unfinished_volume_and_mute_input() {
            live();
            headsetAudio.volume = 0.5;
            headsetAudio.muted = false;
            const panel = createTemporaryObject(panelComponent, root);
            verify(panel !== null);
            waitForRendering(panel);
            const level = findChild(panel, "selectedMicrophoneLevel");
            const mute = findChild(panel, "selectedMicrophoneMute");
            verify(!!level && !!mute);
            mousePress(level, level.width * 0.85, level.height - 8);
            tryCompare(level, "held", true);
            Pipewire.defaultAudioSource = root.headset;
            tryCompare(level, "held", false);
            mouseRelease(level, level.width * 0.85, level.height - 8);
            tryCompare(headsetAudio, "volume", 0.5);
            compare(micAudio.volume, 0.4);

            Pipewire.defaultAudioSource = root.mic;
            mousePress(mute);
            tryCompare(mute, "pressed", true);
            Pipewire.defaultAudioSource = root.headset;
            mouseRelease(mute);
            tryCompare(headsetAudio, "muted", false);
            verify(micAudio.muted);
            mouseClick(mute);
            tryCompare(headsetAudio, "muted", true);
            headsetAudio.muted = false;
        }

        function test_mic_gesture_does_not_move_to_a_new_default() {
            live();
            headsetAudio.volume = 0.5;
            headsetAudio.muted = false;
            const panel = createTemporaryObject(panelComponent, root);
            const level = findChild(panel, "selectedMicrophoneLevel");
            const mute = findChild(panel, "selectedMicrophoneMute");
            mousePress(level, level.width - 10, level.height - 10);
            Pipewire.defaultAudioSource = root.headset;
            mouseRelease(level, level.width - 10, level.height - 10);
            fuzzyCompare(headsetAudio.volume, 0.5, 0.001);
            mousePress(mute);
            Pipewire.defaultAudioSource = root.mic;
            mouseRelease(mute);
            verify(micAudio.muted, "a press on the headset must not unmute the USB mic");
            verify(!headsetAudio.muted);
            verify(panel.audio.select(false, root.headset));
            verify(!level.enabled);
            verify(!mute.enabled);
            verify(!panel.audio.setNodeVolume(root.mic, 90));
            Pipewire.defaultAudioSource = root.headset;
            verify(level.enabled);
            verify(mute.enabled);
            level.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Right);
            fuzzyCompare(headsetAudio.volume, 0.55, 0.001);
        }

        function test_portrait_and_landscape_widths() {
            live();
            for (const width of [300, 760]) {
                const panel = createTemporaryObject(panelComponent, root, {width: width});
                waitForRendering(panel);
                for (const name of ["audioDeviceOutput_40", "audioDeviceInput_50", "appVolumeLevel_60", "selectedMicrophoneLevel"]) {
                    const item = findChild(panel, name);
                    verify(item.height >= 48, name + " at " + width);
                    const right = item.mapToItem(panel, item.width, 0).x;
                    verify(right <= panel.width + 0.5, name + " fits at " + width);
                }
                const bar = findChild(panel, "appVolumeLevel_60");
                compare(bar.stackedLabel, width < 500, "narrow rows stack the app name above the bar");
            }
        }
    }
}
