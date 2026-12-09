// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import "app-icons" as Artwork
import "icons/Fluent.js" as Fluent
import "AudioDeviceLogic.js" as Logic

// The control center's sound-device section: output and input device lists,
// the chosen microphone's level, and the volume of each app that is playing.
// Controls.qml loads it only while the section is open, so PipeWire devices
// and app streams are bound for exactly that time.
ColumnLayout {
    id: panel
    required property var theme
    // Where keyboard focus goes when the focused row disappears (hot-unplug)
    // and no neighbouring row is left.
    property Item fallbackFocus: null
    property bool microphoneTestRequested: visible
    readonly property alias audio: audio
    spacing: 6
    Layout.fillWidth: true

    AudioDeviceState { id: audio }

    readonly property var micNode: audio.defaultSource && audio.defaultSource.audio ? audio.defaultSource : null
    readonly property var streamLabels: Logic.streamDisplayLabels(audio.streams)
    readonly property int micPercent: Logic.percent(micNode)
    readonly property bool micMuted: !!micNode && micNode.audio.muted === true
    readonly property var shownStreams: Logic.filterStreams(audio.streams, streamSearch.text)
    function streamShown(node) { return Logic.liveNode(shownStreams, node); }
    function setStreamVolume(node, amount) {
        if (!visible || !enabled || streamSearch.inputMethodComposing || !streamShown(node)) return false;
        return audio.setNodeVolume(node, amount);
    }

    // Arrow keys walk a device list; focus that would be lost stays in the list.
    function focusRow(repeater, index) {
        for (const at of [index, index - 1]) {
            const item = at >= 0 && at < repeater.count ? repeater.itemAt(at) : null;
            if (item && item.visible) { item.forceActiveFocus(Qt.TabFocusReason); return true; }
        }
        return false;
    }
    function holdsFocus(item) {
        for (let node = panel.Window.activeFocusItem; node; node = node.parent)
            if (node === item) return true;
        return false;
    }
    function rescueFocus(repeater, index) {
        Qt.callLater(() => {
            if (focusRow(repeater, index)) return;
            if (panel.fallbackFocus && panel.fallbackFocus.visible) panel.fallbackFocus.forceActiveFocus(Qt.TabFocusReason);
        });
    }
    function iconFor(node) {
        const entries = Artwork.AppIcons.entries || {};
        const exact = Artwork.AppIcons.exactEntries || {};
        const keys = Logic.streamIconKeys(node);
        for (const key of keys) {
            const entry = exact[key] || entries[key];
            if (entry) return Artwork.AppIcons.source(entry, "", "application-x-executable");
        }
        return "";
    }

    component Heading: Text {
        required property string title
        Layout.fillWidth: true
        Layout.topMargin: 4
        leftPadding: 4
        text: title
        textFormat: Text.PlainText
        elide: Text.ElideRight
        font.family: panel.theme.fontFamily
        font.variableAxes: panel.theme.fontAxes(Font.Bold)
        font.weight: Font.Bold
        font.pixelSize: panel.theme.typeScale.caption
        color: panel.theme.secondary
        Accessible.role: Accessible.Heading
        Accessible.name: title
    }
    component Note: Text {
        property bool alert: false
        Layout.fillWidth: true
        Layout.minimumHeight: 48
        leftPadding: 12
        rightPadding: 12
        verticalAlignment: Text.AlignVCenter
        textFormat: Text.PlainText
        wrapMode: Text.Wrap
        font.family: panel.theme.fontFamily
        font.variableAxes: panel.theme.fontAxes(Font.Normal)
        font.pixelSize: panel.theme.typeScale.control
        color: alert ? panel.theme.berry : panel.theme.secondary
        Accessible.role: alert ? Accessible.AlertMessage : Accessible.StaticText
        Accessible.name: text
    }

    // One device. Choosing it asks PipeWire for a new default, then waits for
    // PipeWire to report it before the row is shown as current.
    component DeviceRow: TouchButton {
        id: row
        required property var modelData
        required property int index
        required property bool sink
        required property Repeater list
        readonly property string kind: Logic.deviceKind(modelData, sink)
        readonly property bool current: modelData === (sink ? audio.defaultSink : audio.defaultSource)
        readonly property var pending: audio.pendingFor(sink)
        readonly property bool waiting: !!pending && pending.node === modelData
        readonly property string status: current ? "사용 중" : waiting ? "바꾸는 중…" : ""
        readonly property var selectionIntent: visible && enabled && audio.ready
            ? {node: modelData, sink: sink, current: sink ? audio.defaultSink : audio.defaultSource,
               pending: pending, label: text, kind: kind} : null
        property double intentGeneration: 0
        property var heldIntent: null
        property double heldGeneration: -1
        property bool holdingIntent: false
        onSelectionIntentChanged: intentGeneration += 1
        function beginIntent() {
            heldIntent = selectionIntent;
            heldGeneration = intentGeneration;
            holdingIntent = true;
        }
        function clearIntent() {
            holdingIntent = false;
            heldIntent = null;
            heldGeneration = -1;
        }
        function finishIntent() {
            const expected = holdingIntent ? heldIntent : selectionIntent;
            const generation = holdingIntent ? heldGeneration : intentGeneration;
            clearIntent();
            if (generation !== intentGeneration || !Logic.sameDeviceIntent(expected, selectionIntent)) return false;
            return audio.select(expected.sink, expected.node);
        }
        readonly property var statusSlot: {
            // FontMetrics method calls alone need not invalidate on font
            // changes. The explicit font dependency also covers scaling.
            const font = statusMetrics.font;
            const labelWidth = font.pixelSize > 0
                ? Math.ceil(Math.max(statusMetrics.advanceWidth("사용 중"), statusMetrics.advanceWidth("바꾸는 중…"))) + 2 : 0;
            return Logic.deviceStatusSlot(Math.max(0, availableWidth - 20 - 20),
                labelWidth, 16, 6, Math.max(88, 5 * panel.theme.typeScale.control));
        }
        FontMetrics {
            id: statusMetrics
            font.family: panel.theme.fontFamily
            font.pixelSize: panel.theme.typeScale.caption
            font.variableAxes: panel.theme.fontAxes(Font.Normal)
        }
        objectName: (sink ? "audioDeviceOutput_" : "audioDeviceInput_") + modelData.id
        theme: panel.theme
        plain: !current
        accent: current
        baseHeight: Math.max(56, Math.ceil(panel.theme.typeScale.control + panel.theme.typeScale.caption + 18))
        Layout.fillWidth: true
        leftPadding: 12
        rightPadding: 12
        curve: 14
        text: Logic.deviceLabel(modelData)
        label: text + ", " + Logic.kindText(kind, sink)
        Accessible.role: Accessible.RadioButton
        Accessible.checkable: true
        Accessible.checked: current
        Accessible.description: status
        onPressed: beginIntent()
        onCanceled: clearIntent()
        onClicked: finishIntent()
        Keys.onUpPressed: event => { event.accepted = index > 0 && panel.focusRow(list, index - 1); }
        Keys.onDownPressed: event => { event.accepted = index + 1 < list.count && panel.focusRow(list, index + 1); }
        contentItem: RowLayout {
            spacing: 10
            transform: Translate { x: row.background.contentOffsetX; y: row.background.contentOffset }
            ShellGlyph {
                theme: panel.theme
                tone: row.background.foreground
                source: Fluent.urlFor(Logic.kindSymbol(row.kind, row.sink))
                Layout.preferredWidth: 20
                Layout.preferredHeight: 20
            }
            ColumnLayout {
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                spacing: 1
                Text {
                    objectName: "audioDeviceName"
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    text: row.text
                    textFormat: Text.PlainText
                    elide: Text.ElideRight
                    font.family: panel.theme.fontFamily
                    font.variableAxes: panel.theme.fontAxes(row.current ? Font.DemiBold : Font.Normal)
                    font.weight: row.current ? Font.DemiBold : Font.Normal
                    font.pixelSize: panel.theme.typeScale.control
                    color: row.background.foreground
                }
                Text {
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    text: Logic.kindText(row.kind, row.sink)
                    textFormat: Text.PlainText
                    elide: Text.ElideRight
                    font.family: panel.theme.fontFamily
                    font.variableAxes: panel.theme.fontAxes(Font.Normal)
                    font.pixelSize: panel.theme.typeScale.caption
                    color: row.current ? row.background.foreground : panel.theme.secondary
                }
            }
            Item {
                objectName: "audioDeviceStatusSlot"
                Layout.preferredWidth: row.statusSlot.width
                Layout.minimumWidth: row.statusSlot.width
                Layout.maximumWidth: row.statusSlot.width
                Layout.preferredHeight: Math.max(16, statusText.implicitHeight)
                Accessible.ignored: true
                RowLayout {
                    anchors.fill: parent
                    spacing: 6
                    Text {
                        id: statusText
                        visible: row.statusSlot.showText
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        text: row.status
                        textFormat: Text.PlainText
                        elide: Text.ElideRight
                        horizontalAlignment: Text.AlignRight
                        font: statusMetrics.font
                        color: row.current ? row.background.foreground : panel.theme.secondary
                        Accessible.ignored: true
                    }
                    Rectangle {
                        objectName: "audioDeviceStatusSeal"
                        Layout.preferredWidth: Math.min(16, row.statusSlot.width)
                        Layout.preferredHeight: 16
                        radius: 8
                        visible: row.current || row.waiting
                        color: row.current ? row.background.foreground : "transparent"
                        border.width: 1
                        border.color: row.current ? row.background.foreground : panel.theme.secondary
                        Accessible.ignored: true
                        Text {
                            anchors.centerIn: parent
                            text: row.current ? "✓" : "…"
                            font.family: panel.theme.fontFamily
                            font.pixelSize: 11
                            font.weight: Font.Bold
                            // Use the stable contrasting paper token, not the
                            // background's animated (possibly transparent) fill.
                            color: row.current ? panel.theme.paper : panel.theme.secondary
                            Accessible.ignored: true
                        }
                    }
                }
            }
        }
    }

    // A square 48 px mute switch shared by the microphone and the app rows.
    component MuteButton: TouchButton {
        required property bool muted
        required property string target
        required property var targetNode
        property var pressedNode: null
        property bool held: false
        property bool invalidated: false
        property bool pressedMuted: false
        onTargetNodeChanged: if (held) invalidated = true
        onMutedChanged: if (held) invalidated = true
        onEnabledChanged: if (held && !enabled) invalidated = true
        onVisibleChanged: if (held && !visible) invalidated = true
        onPressed: {
            pressedNode = targetNode;
            pressedMuted = muted;
            invalidated = false;
            held = true;
        }
        function clearPress() {
            held = false;
            invalidated = false;
            pressedNode = null;
        }
        onCanceled: clearPress()
        onClicked: {
            const valid = enabled && visible && (!held || (!invalidated && pressedNode === targetNode && pressedMuted === muted));
            clearPress();
            if (valid) audio.toggleNodeMute(targetNode);
        }
        theme: panel.theme
        plain: !muted
        accent: muted
        symbol: muted ? "volume-mute" : "speaker"
        baseHeight: 48
        Layout.preferredWidth: 48
        Layout.preferredHeight: 48
        Layout.alignment: Qt.AlignVCenter
        label: target + (muted ? " 음소거 해제" : " 음소거")
        Accessible.role: Accessible.CheckBox
        Accessible.checkable: true
        Accessible.checked: muted
    }

    Note {
        objectName: "audioDevicesUnavailable"
        visible: !audio.ready
        text: "PipeWire에 연결되지 않아 소리 장치를 바꿀 수 없습니다."
    }

    // ── 소리 출력 ──
    Heading { visible: audio.ready; title: "소리 출력" }
    Note {
        objectName: "audioOutputsEmpty"
        visible: audio.ready && audio.outputs.length === 0
        text: "소리 출력 장치가 없습니다."
    }
    Repeater {
        id: outputList
        model: audio.outputs
        DeviceRow {
            sink: true
            list: outputList
        }
        onItemRemoved: (index, item) => { if (panel.holdsFocus(item)) panel.rescueFocus(outputList, index); }
    }
    Note {
        objectName: "audioOutputOther"
        visible: audio.ready && !!audio.defaultSink && !Logic.liveNode(audio.outputs, audio.defaultSink)
        text: visible ? "지금 기본 출력: " + Logic.deviceLabel(audio.defaultSink) + " (목록 밖의 가상 장치)" : ""
    }
    Note {
        objectName: "audioOutputMessage"
        visible: audio.outputMessage !== ""
        alert: true
        text: audio.outputMessage
    }

    SpeakerTestCard {
        objectName: "speakerTestCard"
        theme: panel.theme
        audio: audio
        requested: panel.visible && panel.enabled
        visible: audio.ready && !!audio.defaultSink
    }

    // ── 마이크 ──
    Heading { visible: audio.ready; title: "마이크" }
    Note {
        objectName: "audioInputsEmpty"
        visible: audio.ready && audio.inputs.length === 0
        text: "마이크가 없습니다."
    }
    Repeater {
        id: inputList
        model: audio.inputs
        DeviceRow {
            sink: false
            list: inputList
        }
        onItemRemoved: (index, item) => { if (panel.holdsFocus(item)) panel.rescueFocus(inputList, index); }
    }
    Note {
        objectName: "audioInputMessage"
        visible: audio.inputMessage !== ""
        alert: true
        text: audio.inputMessage
    }
    RowLayout {
        objectName: "selectedMicrophone"
        visible: audio.ready && panel.micPercent >= 0
        Layout.fillWidth: true
        spacing: 6
        LevelBar {
            objectName: "selectedMicrophoneLevel"
            theme: panel.theme
            Layout.fillWidth: true
            adaptiveLabel: true
            label: "선택한 마이크"
            symbol: "audio-input-microphone"
            enabled: audio.canAdjustNode(panel.micNode)
            targetKey: panel.micNode
            level: Math.max(0, Math.min(100, panel.micPercent))
            onSettled: amount => audio.setNodeVolume(panel.micNode, amount)
        }
        MuteButton {
            objectName: "selectedMicrophoneMute"
            muted: panel.micMuted
            target: "선택한 마이크"
            targetNode: panel.micNode
            enabled: audio.canAdjustNode(targetNode)
        }
    }

    MicrophoneTestCard {
        objectName: "microphoneTestCard"
        theme: panel.theme
        audio: audio
        requested: panel.microphoneTestRequested
        visible: audio.ready && !!panel.micNode
    }

    // ── 앱 음량 ──
    Heading { visible: audio.ready; title: "앱 음량" }
    Note {
        objectName: "appVolumesEmpty"
        visible: audio.ready && audio.streams.length === 0
        text: "지금 소리를 내는 앱이 없습니다."
    }
    RowLayout {
        Layout.fillWidth: true
        visible: audio.ready && (audio.streams.length > 1 || streamSearch.text.length > 0 || streamSearch.activeFocus)
        spacing: 6
        ToolField {
            id: streamSearch
            objectName: "appVolumeSearch"
            theme: panel.theme
            Layout.minimumWidth: 48
            maximumLength: 120
            label: qsTr("앱 또는 미디어 이름 검색")
            placeholderText: qsTr("앱 음량 검색")
            Keys.onEscapePressed: event => {
                if (inputMethodComposing || !text.length) { event.accepted = false; return; }
                clear();
                event.accepted = true;
            }
        }
        TouchButton {
            objectName: "appVolumeSearchClear"
            theme: panel.theme
            Layout.preferredWidth: 48
            baseHeight: 48
            plain: true
            symbol: "dismiss"
            label: qsTr("앱 음량 검색 지우기")
            visible: streamSearch.text.length > 0
            onClicked: {
                streamSearch.forceActiveFocus(Qt.TabFocusReason);
                if (streamSearch.inputMethodComposing) Qt.inputMethod.reset();
                streamSearch.clear();
            }
        }
    }
    ToolLabel {
        objectName: "appVolumeSearchCount"
        theme: panel.theme
        Layout.fillWidth: true
        visible: audio.ready && streamSearch.text.trim() !== "" && audio.streams.length > 0
        text: panel.shownStreams.length ? qsTr("검색 결과 %1개 / %2개").arg(panel.shownStreams.length).arg(audio.streams.length)
            : qsTr("조건에 맞는 앱이 없습니다.")
        Accessible.role: Accessible.AlertMessage
    }
    Repeater {
        id: streamList
        // Filtering hides rows without replacing the surviving sliders or
        // their pending level echoes. PipeWire object identity stays intact.
        model: audio.streams
        RowLayout {
            id: stream
            required property var modelData
            required property int index
            readonly property int percent: Logic.percent(modelData)
            readonly property string name: panel.streamLabels.get(modelData) || Logic.streamLabel(modelData)
            readonly property string icon: panel.iconFor(modelData)
            readonly property Item levelBar: appLevel
            objectName: "appVolume_" + modelData.id
            visible: panel.streamShown(modelData)
            Layout.fillWidth: true
            spacing: 6
            Item {
                Layout.preferredWidth: 32
                Layout.preferredHeight: 32
                Layout.alignment: Qt.AlignVCenter
                Accessible.ignored: true
                Image {
                    anchors.fill: parent
                    visible: stream.icon !== "" && status === Image.Ready
                    source: stream.icon
                    sourceSize: Qt.size(64, 64)
                    fillMode: Image.PreserveAspectFit
                    asynchronous: true
                }
                ShellGlyph {
                    anchors.centerIn: parent
                    width: 22
                    height: 22
                    visible: stream.icon === ""
                    theme: panel.theme
                    tone: panel.theme.secondary
                    source: Fluent.urlFor("apps")
                }
            }
            LevelBar {
                id: appLevel
                objectName: "appVolumeLevel_" + stream.modelData.id
                theme: panel.theme
                Layout.fillWidth: true
                adaptiveLabel: true
                elideLabel: true
                enabled: stream.visible && !streamSearch.inputMethodComposing && stream.percent >= 0 && audio.canAdjustNode(stream.modelData)
                targetKey: stream.modelData
                label: stream.name
                symbol: ""
                level: Math.max(0, stream.percent)
                Accessible.name: stream.name + " 음량"
                onSettled: amount => panel.setStreamVolume(stream.modelData, amount)
            }
            MuteButton {
                objectName: "appVolumeMute_" + stream.modelData.id
                enabled: stream.visible && !streamSearch.inputMethodComposing && stream.percent >= 0 && audio.canAdjustNode(targetNode)
                muted: !!stream.modelData.audio && stream.modelData.audio.muted === true
                target: stream.name
                targetNode: stream.modelData
            }
        }
        // A closed app takes its row with it; focus moves to a neighbour's slider.
        onItemRemoved: (index, item) => {
            if (!panel.holdsFocus(item)) return;
            Qt.callLater(() => {
                const next = streamList.itemAt(Math.min(index, streamList.count - 1));
                const bar = next ? next.levelBar : null;
                if (bar && bar.visible && bar.enabled) bar.forceActiveFocus(Qt.TabFocusReason);
                else if (streamSearch.visible) streamSearch.forceActiveFocus(Qt.TabFocusReason);
                else if (panel.fallbackFocus && panel.fallbackFocus.visible) panel.fallbackFocus.forceActiveFocus(Qt.TabFocusReason);
            });
        }
    }
}
