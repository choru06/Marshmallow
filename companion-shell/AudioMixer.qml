// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import Quickshell.Services.Pipewire
import "AudioMixerLogic.js" as Logic

// Loaded only while the independent control center's mixer is disclosed.
// Bind playback nodes, not the whole graph or capture streams.
Group {
    id: mixer
    property bool requested: false
    signal returnFocusRequested()
    signal closeRequested()
    readonly property bool ready: Pipewire.ready === true
    readonly property var candidates: Logic.playbackNodes(ready, Pipewire.nodes.values)
    property var streamEntries: []
    property int nextToken: 1
    property bool initialized: false
    property string message: ""
    readonly property int streamCount: streamEntries.length
    property PwObjectTracker tracker: PwObjectTracker { objects: mixer.candidates }
    ListModel { id: streamModel }
    function nodeFor(token) { return Logic.resolve(streamEntries, candidates, token); }
    function labelFor(token) { return Logic.label(streamEntries, token); }
    function sync() {
        if (!initialized || !requested) return;
        const result = Logic.reconcile(streamEntries, candidates, nextToken);
        // Update by token instead of resetting the Repeater. An unrelated app
        // appearing must not destroy the slider a user is currently dragging.
        const keep = new Set(result.entries.map(entry => entry.token));
        for (let i = streamModel.count - 1; i >= 0; --i) {
            if (keep.has(streamModel.get(i).streamToken)) continue;
            const item = streamRepeater.itemAt(i);
            if (item && item.hasFocus) returnFocusRequested();
            streamModel.remove(i);
        }
        const existing = new Set();
        for (let i = 0; i < streamModel.count; ++i) existing.add(streamModel.get(i).streamToken);
        streamEntries = result.entries;
        nextToken = result.nextToken;
        for (const entry of streamEntries)
            if (!existing.has(entry.token)) streamModel.append({streamToken:entry.token});
    }
    function write(token, verb, argument) {
        // Re-read the live graph at dispatch; a delegate can outlive a node
        // or a disclosure during a release/cancel callback.
        if (Logic.apply(requested && visible, Pipewire.ready, Pipewire.nodes.values,
                        streamEntries, token, verb, argument)) {
            message = "";
            return true;
        }
        if (requested && visible) message = "앱의 소리를 바꾸지 못했어요. 다시 시도하세요.";
        return false;
    }
    onCandidatesChanged: sync()
    onRequestedChanged: {
        if (!requested || !initialized) return;
        // A new disclosure session never accepts a callback from an older row.
        streamEntries = [];
        streamModel.clear();
        message = "";
        sync();
    }
    Component.onCompleted: { initialized = true; sync(); }
    Keys.onEscapePressed: event => {
        event.accepted = true;
        closeRequested();
    }

    ColumnLayout {
        Layout.fillWidth: true
        Layout.margins: 10
        spacing: 8
        ToolLabel {
            theme: mixer.theme
            visible: !mixer.ready || mixer.streamCount === 0
            text: mixer.ready ? "재생 앱이 없습니다." : "소리 상태를 확인하는 중…"
            Accessible.role: Accessible.StaticText
        }
        ToolLabel {
            theme: mixer.theme
            visible: mixer.message !== ""
            text: mixer.message
            Accessible.role: Accessible.AlertMessage
        }
        Repeater {
            id: streamRepeater
            model: streamModel
            ColumnLayout {
                id: entry
                required property int streamToken
                readonly property var node: mixer.nodeFor(streamToken)
                readonly property string appName: mixer.labelFor(streamToken)
                readonly property int observedLevel: Logic.level(node)
                readonly property bool muteKnown: !!node && node.ready === true && !!node.audio
                    && typeof node.audio.muted === "boolean"
                readonly property bool muted: muteKnown && node.audio.muted
                readonly property bool hasFocus: slider.activeFocus || muteButton.activeFocus
                objectName: "appVolumeEntry_" + streamToken
                Layout.fillWidth: true
                spacing: 4
                RowLayout {
                    id: headingRow
                    Layout.fillWidth: true
                    spacing: 6
                    ToolLabel {
                        theme: mixer.theme
                        heading: true
                        Layout.minimumWidth: 0
                        text: entry.appName
                        maximumLineCount: 1
                        wrapMode: Text.NoWrap
                        Accessible.name: entry.appName
                        elide: Text.ElideRight
                        Accessible.role: Accessible.StaticText
                    }
                    TouchButton {
                        id: muteButton
                        objectName: "appMute_" + entry.streamToken
                        theme: mixer.theme
                        Layout.minimumWidth: 48
                        Layout.preferredWidth: 112
                        Layout.maximumWidth: 112
                        baseHeight: 48
                        plain: !entry.muted
                        accent: entry.muted
                        text: entry.muted ? "음소거 해제" : "음소거"
                        label: entry.appName + " " + text
                        enabled: mixer.requested && entry.muteKnown
                        Accessible.role: Accessible.CheckBox
                        Accessible.checkable: true
                        Accessible.checked: entry.muted
                        Accessible.onToggleAction: if (enabled) click()
                        onClicked: mixer.write(entry.streamToken, "mute", !entry.muted)
                    }
                }
                LevelBar {
                    id: slider
                    objectName: "appVolume_" + entry.streamToken
                    theme: mixer.theme
                    Layout.fillWidth: true
                    adaptiveLabel: true
                    enabled: mixer.requested && entry.observedLevel >= 0
                    visible: entry.observedLevel >= 0
                    label: "음량"
                    symbol: "audio-volume-high"
                    Accessible.name: entry.appName + " 음량"
                    level: Math.max(0, Math.min(100, entry.observedLevel))
                    onSettled: amount => mixer.write(entry.streamToken, "volume", amount)
                }
                ToolLabel {
                    theme: mixer.theme
                    visible: entry.observedLevel < 0 || entry.observedLevel > 100
                    text: entry.observedLevel > 100 ? "현재 " + entry.observedLevel + "%" : "음량 확인 중…"
                    Accessible.role: Accessible.StaticText
                }
            }
        }
    }
}
