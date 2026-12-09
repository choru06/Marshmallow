// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import Quickshell.Services.Pipewire
import "../../companion-shell" as Shell

Item {
    Shell.VolumeState { id: state }
    QtObject {
        id: inputAudio
        property real volume: 0.4
        property bool muted: true
    }
    QtObject {
        id: outputAudio
        property real volume: 0.7
        property bool muted: false
    }

    property var inputOne: ({id: 51, isSink: false, isStream: false,
        name: "internal", description: "내장 마이크", audio: inputAudio, ready: true})
    property var inputTwo: ({id: 52, isSink: false, isStream: false,
        name: "usb", description: "USB 마이크", audio: outputAudio, ready: true})

    TestCase {
        name: "VolumeStateInput"
        function init() {
            state.snapshot = null;
            Pipewire.ready = false;
            Pipewire.nodes = {values: []};
            Pipewire.preferredDefaultAudioSource = null;
            Pipewire.preferredDefaultAudioSink = null;
            state.sourceSelectionDeadline.interval = 5000;
            state.sinkSelectionDeadline.interval = 5000;
            Pipewire.defaultAudioSink = null;
            Pipewire.defaultAudioSource = null;
            inputAudio.volume = 0.4;
            inputAudio.muted = true;
            outputAudio.volume = 0.7;
            outputAudio.muted = false;
        }
        function cleanup() {
            Pipewire.ready = false;
            Pipewire.nodes = {values: []};
            Pipewire.preferredDefaultAudioSource = null;
            Pipewire.preferredDefaultAudioSink = null;
            Pipewire.defaultAudioSink = null;
            Pipewire.defaultAudioSource = null;
            state.snapshot = null;
        }
        function test_select_source_waits_for_observed_default_and_filters_nodes() {
            Pipewire.nodes = {values: [inputOne, inputTwo,
                {id: 53, isSink: true, isStream: false, audio: outputAudio},
                {id: 54, isSink: false, isStream: true, audio: inputAudio},
                {id: 55, isSink: false, isStream: false, audio: null}]};
            compare(state.sourceNodes.length, 0);
            verify(!state.selectSource(inputTwo));
            Pipewire.ready = true;
            Pipewire.defaultAudioSource = inputOne;
            compare(state.sourceNodes.length, 2);
            verify(state.selectSource(inputTwo));
            compare(Pipewire.preferredDefaultAudioSource, inputTwo);
            verify(state.sourceSelectionBusy);
            compare(state.source, inputOne, "preference is not the actual default");
            verify(!state.selectSource(inputOne), "do not replace a pending request");
            Pipewire.defaultAudioSource = null;
            verify(state.sourceSelectionBusy, "temporary null is not failure");
            Pipewire.defaultAudioSource = inputTwo;
            tryCompare(state, "sourceSelectionBusy", false);
            compare(state.sourceSelectionMessage, "");
            verify(inputAudio.muted);
            compare(outputAudio.volume, 0.7);
        }
        function test_source_removed_and_id_reused_is_not_selected() {
            Pipewire.ready = true;
            Pipewire.nodes = {values: [inputOne, inputTwo]};
            Pipewire.defaultAudioSource = inputOne;
            verify(state.selectSource(inputTwo));
            const replacement = {id: 52, isSink: false, isStream: false, audio: outputAudio};
            Pipewire.nodes = {values: [inputOne, replacement]};
            tryCompare(state, "sourceSelectionBusy", false);
            verify(state.sourceSelectionMessage !== "");
            Pipewire.preferredDefaultAudioSource = null;
            Pipewire.preferredDefaultAudioSink = null;
            verify(!state.selectSource(inputTwo));
            compare(Pipewire.preferredDefaultAudioSource, null);
            verify(state.selectSource(inputOne));
            compare(Pipewire.preferredDefaultAudioSource, null, "current input needs no write");
        }
        function test_source_selection_timeout_and_provider_loss() {
            Pipewire.ready = true;
            Pipewire.nodes = {values: [inputOne, inputTwo]};
            Pipewire.defaultAudioSource = inputOne;
            state.sourceSelectionDeadline.interval = 30;
            verify(state.selectSource(inputTwo));
            tryCompare(state, "sourceSelectionBusy", false);
            verify(state.sourceSelectionMessage !== "");
            compare(state.source, inputOne);
            state.sourceSelectionDeadline.interval = 5000;
            verify(state.selectSource(inputTwo));
            Pipewire.ready = false;
            tryCompare(state, "sourceSelectionBusy", false);
            compare(state.sourceNodes.length, 0);
            verify(state.sourceSelectionMessage !== "");
        }
        function test_output_selection_waits_for_observed_default() {
            const first = {id:61, isSink:true, isStream:false, audio:outputAudio, ready:true};
            const second = {id:62, isSink:true, isStream:false, audio:inputAudio, ready:true};
            Pipewire.ready = true;
            Pipewire.nodes = {values:[first, second]};
            Pipewire.defaultAudioSink = first;
            verify(state.selectSink(62));
            compare(Pipewire.preferredDefaultAudioSink, second);
            verify(state.sinkSelectionBusy);
            compare(state.sink, first);
            verify(!state.selectSink(61));
            compare(state.requestSound("volume", "80"), null);
            compare(state.requestSound("sound", "mute"), null);
            compare(outputAudio.volume, 0.7);
            compare(outputAudio.muted, false);
            Pipewire.defaultAudioSink = null;
            verify(state.sinkSelectionBusy);
            Pipewire.defaultAudioSink = second;
            tryCompare(state, "sinkSelectionBusy", false);
            compare(state.sinkSelectionMessage, "");
            compare(outputAudio.volume, 0.7);
            verify(inputAudio.muted);
        }
        function test_output_selection_recycled_id_timeout_and_provider_loss() {
            const first = {id:61, isSink:true, isStream:false, audio:outputAudio, ready:true};
            const second = {id:62, isSink:true, isStream:false, audio:inputAudio, ready:true};
            Pipewire.ready = true;
            Pipewire.nodes = {values:[first, second]};
            Pipewire.defaultAudioSink = first;
            verify(state.selectSink(62));
            const replacement = {id:62, isSink:true, isStream:false, audio:inputAudio, ready:true};
            Pipewire.nodes = {values:[first, replacement]};
            tryCompare(state, "sinkSelectionBusy", false);
            verify(state.sinkSelectionMessage !== "");
            compare(state.sink, first);
            state.sinkSelectionDeadline.interval = 30;
            verify(state.selectSink(62));
            tryCompare(state, "sinkSelectionBusy", false);
            verify(state.sinkSelectionMessage !== "");
            state.sinkSelectionDeadline.interval = 5000;
            verify(state.selectSink(62));
            Pipewire.ready = false;
            tryCompare(state, "sinkSelectionBusy", false);
            verify(state.sinkSelectionMessage !== "");
        }
        function test_selection_retires_removed_target_during_publication() {
            for (const kind of ["source","sink"]) {
                const isSource=kind==="source";
                const first=isSource ? inputOne : {id:61,isSink:true,isStream:false,audio:outputAudio,ready:true};
                const second=isSource ? inputTwo : {id:62,isSink:true,isStream:false,audio:inputAudio,ready:true};
                const busy=kind+"SelectionBusy";
                const preference=isSource?"preferredDefaultAudioSource":"preferredDefaultAudioSink";
                Pipewire.ready=true;
                Pipewire.nodes={values:[first,second]};
                Pipewire[isSource?"defaultAudioSource":"defaultAudioSink"]=first;
                Pipewire[preference]=null;
                const changed=() => {
                    if (state[busy]) {
                        Pipewire.nodes={values:[first]};
                        Pipewire.nodes={values:[first,second]};
                    }
                };
                state[busy+"Changed"].connect(changed);
                try {
                    verify(!(isSource?state.selectSource(second):state.selectOutputNode(second)));
                    compare(Pipewire[preference],null);
                    verify(!state[busy]);
                    verify(state[kind+"SelectionMessage"]!=="");
                } finally { state[busy+"Changed"].disconnect(changed); }
                verify(isSource?state.selectSource(second):state.selectOutputNode(second));
                compare(Pipewire[preference],second);
                Pipewire[isSource?"defaultAudioSource":"defaultAudioSink"]=second;
                verify(!state[busy]);
            }
        }
        function test_pending_input_rejects_gain_and_mute_writes() {
            Pipewire.ready = true;
            Pipewire.nodes = {values: [inputOne, inputTwo]};
            Pipewire.defaultAudioSource = inputOne;
            const expected = state.requestSound("mic-volume", "40");
            verify(state.selectSource(inputTwo));
            compare(state.requestSound("mic-volume", "90"), null);
            verify(!state.setMicMuted(false));
            compare(state.soundObservation(expected), null);
            compare(inputAudio.volume, 0.4);
            verify(inputAudio.muted);
            Pipewire.defaultAudioSource = inputTwo;
            verify(!state.sourceSelectionBusy);
            verify(state.setMicMuted(true));
            verify(outputAudio.muted);
        }
        function bindDefaults(sink, source) {
            Pipewire.nodes = {values: [sink, source].filter(node => !!node)};
            Pipewire.ready = true;
            Pipewire.defaultAudioSink = sink;
            Pipewire.defaultAudioSource = source;
        }
        function test_default_lifetime_retires_receipts_and_stale_writes() {
            const out = {id:61, isSink:true, isStream:false, audio:outputAudio, ready:true};
            const other = {id:62, isSink:true, isStream:false, audio:inputAudio, ready:true};
            bindDefaults(out, inputOne);
            const gain = state.requestSound("volume", "70");
            const mic = state.requestSound("mic-volume", "40");
            verify(state.soundObservation(gain).matches);
            Pipewire.nodes = {values:[inputOne]};
            verify(!state.sinkReady);
            compare(state.requestSound("volume", "90"), null);
            compare(outputAudio.volume, 0.7);
            Pipewire.nodes = {values:[out,inputOne,other]};
            compare(state.soundObservation(gain), null);
            verify(state.soundObservation(mic).matches);
            const fresh = state.requestSound("volume", "70");
            Pipewire.defaultAudioSink = other;
            Pipewire.defaultAudioSink = out;
            compare(state.soundObservation(fresh), null);
            Pipewire.ready = false;
            compare(state.requestSound("mic-volume", "90"), null);
            verify(!state.setMicMuted(false));
            compare(inputAudio.volume, 0.4);
            verify(inputAudio.muted);
            Pipewire.ready = true;
            compare(state.soundObservation(mic), null);
            verify(state.soundObservation(state.requestSound("volume", "80")).matches);
        }
        function test_unknown_gain_does_not_present_zero_or_previous_device() {
            const out = {id:42, isSink:true, isStream:false, ready:true, audio:outputAudio};
            bindDefaults(out,inputOne);
            state.snapshot = {sound:{value:75,muted:false},mic:{available:true,value:60,muted:true}};
            for (const invalid of [NaN, Infinity, -0.01, 21474836.48]) {
                outputAudio.volume = invalid;
                inputAudio.volume = invalid;
                compare(state.percent,-1);
                compare(state.ready,false);
                compare(state.micPercent,-1);
                compare(state.requestSound("sound","up"),null);
                const mute = state.requestSound("sound","mute");
                verify(state.soundObservation(mute).matches);
                compare(state.soundObservation(mute).value.sound,null);
                const gain = state.requestSound("volume","30");
                verify(state.soundObservation(gain).matches);
                compare(state.percent,30);
            }
        }
        function test_output_acknowledges_only_the_written_field() {
            bindDefaults({id:42, isSink:true, isStream:false, ready:true, audio:outputAudio}, null);
            const gain = state.requestSound("volume", "80");
            outputAudio.muted = true;
            verify(state.soundObservation(gain).matches);
            const mute = state.requestSound("sound", "mute");
            outputAudio.volume = 0.3;
            verify(state.soundObservation(mute).matches);
            outputAudio.volume = 0.5;
            verify(!state.soundObservation(gain).matches);
        }
        function test_source_only_and_muted_gain() {
            bindDefaults(null, {id:41, isSink:false, isStream:false, ready:true, audio:inputAudio});
            compare(state.sinkReady, false);
            compare(state.sourceReady, true);
            compare(state.micPercent, 40);
            const expected = state.requestSound("mic-volume", "65");
            compare(expected.id, 41);
            compare(inputAudio.volume, 0.65);
            verify(inputAudio.muted);
            const observed = state.soundObservation(expected);
            verify(observed.matches);
            compare(observed.value.mic, {available: true, value: 65, muted: true});
            compare(state.requestSound("mic-volume", "101"), null);
            compare(state.requestSound("mic-volume", "-1"), null);
            compare(state.requestSound("mic-volume", "NaN"), null);
            compare(inputAudio.volume, 0.65);
        }
        function test_source_change_does_not_confirm_another_device() {
            bindDefaults({id:42, isSink:true, isStream:false, ready:true, audio:outputAudio},
                {id:41, isSink:false, isStream:false, ready:true, audio:inputAudio});
            const expected = state.requestSound("mic-volume", "25");
            compare(outputAudio.volume, 0.7);
            inputAudio.volume = 0.30;
            verify(!state.soundObservation(expected).matches);
            const replacement = {id:43, isSink:false, isStream:false, ready:true, audio:outputAudio};
            Pipewire.nodes = {values:[Pipewire.defaultAudioSink,replacement]};
            Pipewire.defaultAudioSource = replacement;
            compare(state.soundObservation(expected), null);
            compare(outputAudio.volume, 0.7);
            Pipewire.defaultAudioSource = null;
            compare(state.soundObservation(expected), null);
            compare(state.requestSound("mic-volume", "70"), null);
        }
        function test_recycled_default_id_never_confirms_a_previous_write() {
            const oldSink = {id:42, isSink:true, isStream:false, ready:true, audio:outputAudio};
            const newSink = {id:42, isSink:true, isStream:false, ready:true, audio:inputAudio};
            bindDefaults(oldSink, null);
            const output = state.requestSound("volume", "40");
            verify(state.soundObservation(output).matches);
            inputAudio.volume = 0.4;
            inputAudio.muted = false;
            Pipewire.nodes = {values:[newSink]};
            Pipewire.defaultAudioSink = newSink;
            compare(state.soundObservation(output), null, "same ID and level are not the same output");
            const newOutput = state.requestSound("volume", "65");
            verify(state.soundObservation(newOutput).matches);
            compare(outputAudio.volume, 0.4);
            compare(inputAudio.volume, 0.65);

            const oldSource = {id:51, isSink:false, isStream:false, ready:true, audio:inputAudio};
            const newSource = {id:51, isSink:false, isStream:false, ready:true, audio:outputAudio};
            Pipewire.nodes = {values:[newSink,oldSource]};
            Pipewire.defaultAudioSource = oldSource;
            const mic = state.requestSound("mic-volume", "40");
            verify(state.soundObservation(mic).matches);
            Pipewire.nodes = {values:[newSink,newSource]};
            Pipewire.defaultAudioSource = newSource;
            compare(state.soundObservation(mic), null, "same ID and gain are not the same input");
            const newMic = state.requestSound("mic-volume", "55");
            verify(state.soundObservation(newMic).matches);
            compare(inputAudio.volume, 0.4);
        }
        function test_legacy_fallback_does_not_invent_gain() {
            state.snapshot = {mic: {available: true, muted: true}};
            verify(state.micAvailable);
            compare(state.micPercent, -1);
            state.snapshot = {mic: {available: true, muted: false, value: 80}};
            compare(state.micPercent, 80);
            compare(state.requestSound("mic-volume", "70"), null, "fallback is read-only in VolumeState");
            state.snapshot = {mic: {available: false, muted: false}};
            compare(state.micPercent, -1);
        }
    }
}
