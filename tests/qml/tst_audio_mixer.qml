// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import Quickshell.Services.Pipewire
import "shell" as Shell

Item {
    id: root
    width: 420
    height: 780
    Shell.Config { id: config }
    QtObject { id: audioA; property real volume: 0.4; property bool muted: false }
    QtObject { id: audioB; property real volume: 0.7; property bool muted: true }
    QtObject { id: audioReplacement; property real volume: 0.55; property bool muted: false }
    property var a: ({id:11, isSink:false, isStream:true, ready:true,
        properties:{"application.name":"Browser"}, audio:audioA})
    property var b: ({id:12, isSink:false, isStream:true, ready:true,
        properties:{"application.name":"Music"}, audio:audioB})
    property var replacement: ({id:12, isSink:false, isStream:true, ready:true,
        properties:{"application.name":"Game"}, audio:audioReplacement})
    Component {
        id: component
        Shell.AudioMixer { width: 280; height: implicitHeight; theme: config }
    }
    TestCase {
        name: "AudioMixer"
        when: windowShown
        property var mixer
        function init() {
            Pipewire.ready = false;
            Pipewire.nodes = {values: []};
            audioA.volume = 0.4; audioA.muted = false;
            audioB.volume = 0.7; audioB.muted = true;
            audioReplacement.volume = 0.55; audioReplacement.muted = false;
            config.applyOptions(config.normalized({animationsEnabled:false}));
            mixer = createTemporaryObject(component, root);
            verify(mixer !== null);
        }
        function cleanup() {
            mixer.requested = false;
            Pipewire.nodes = {values: []};
            Pipewire.ready = false;
        }
        function openMixer() {
            Pipewire.nodes = {values: [root.a,root.b,
                {id:13,isSink:true,isStream:true,ready:true,audio:audioA},
                {id:14,isSink:false,isStream:false,ready:true,audio:audioA}]};
            Pipewire.ready = true;
            mixer.requested = true;
            tryCompare(mixer,"streamCount",2);
        }
        function test_keyboard_adjustment_isolated_and_mute_preserved() {
            openMixer();
            const bar = findChild(mixer,"appVolume_2");
            const mute = findChild(mixer,"appMute_2");
            verify(bar && mute);
            tryVerify(() => bar.width >= 48 && bar.height >= 48 && mute.width >= 48 && mute.height >= 48);
            tryCompare(bar,"value",70);
            bar.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Left);
            tryCompare(audioB,"volume",0.65);
            verify(audioB.muted);
            compare(audioA.volume,0.4);
            mute.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            tryCompare(audioB,"muted",false);
            compare(audioB.volume,0.65);
            verify(!audioA.muted);
            audioB.volume = 0.35;
            tryCompare(bar,"value",35);
        }
        function test_graph_changes_keep_live_delegate_and_reject_reused_id() {
            openMixer();
            const bar = findChild(mixer,"appVolume_1");
            verify(bar);
            const oldToken = mixer.streamEntries[1].token;
            Pipewire.nodes = {values:[root.replacement,root.a]};
            tryCompare(mixer,"streamCount",2);
            compare(findChild(mixer,"appVolume_1"),bar,"unrelated stream must not rebuild the surviving row");
            verify(!mixer.write(oldToken,"volume",90));
            compare(audioReplacement.volume,0.55);
            const token = mixer.streamEntries[1].token;
            verify(token !== oldToken);
            verify(mixer.write(token,"volume",20));
            compare(audioReplacement.volume,0.2);
            compare(audioA.volume,0.4);
            Pipewire.ready = false;
            tryCompare(mixer,"streamCount",0);
            verify(!mixer.write(token,"mute",true));
            verify(!audioReplacement.muted);
        }
        function test_close_reopen_rejects_older_tokens_and_unavailable_state() {
            verify(!mixer.write(1,"volume",90));
            openMixer();
            const token = mixer.streamEntries[0].token;
            mixer.requested = false;
            verify(!mixer.write(token,"volume",90));
            mixer.requested = true;
            tryCompare(mixer,"streamCount",2);
            verify(mixer.streamEntries[0].token !== token);
            verify(!mixer.write(token,"volume",90));
            compare(audioA.volume,0.4);
        }
    }
}
