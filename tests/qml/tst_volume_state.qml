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

    TestCase {
        name: "VolumeStateInput"
        function init() {
            state.snapshot = null;
            Pipewire.defaultAudioSink = null;
            Pipewire.defaultAudioSource = null;
            inputAudio.volume = 0.4;
            inputAudio.muted = true;
            outputAudio.volume = 0.7;
            outputAudio.muted = false;
        }
        function cleanup() {
            Pipewire.defaultAudioSink = null;
            Pipewire.defaultAudioSource = null;
            state.snapshot = null;
        }
        function test_source_only_and_muted_gain() {
            Pipewire.defaultAudioSource = {id: 41, ready: true, audio: inputAudio};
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
            Pipewire.defaultAudioSource = {id: 41, ready: true, audio: inputAudio};
            Pipewire.defaultAudioSink = {id: 42, ready: true, audio: outputAudio};
            const expected = state.requestSound("mic-volume", "25");
            compare(outputAudio.volume, 0.7);
            inputAudio.volume = 0.30;
            verify(!state.soundObservation(expected).matches);
            Pipewire.defaultAudioSource = {id: 43, ready: true, audio: outputAudio};
            compare(state.soundObservation(expected), null);
            compare(outputAudio.volume, 0.7);
            Pipewire.defaultAudioSource = null;
            compare(state.soundObservation(expected), null);
            compare(state.requestSound("mic-volume", "70"), null);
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
