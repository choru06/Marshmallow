// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "Format.js" as Format
import "ListSync.js" as ListSync
import "MediaPickerLogic.js" as Picker
import "icons/Fluent.js" as Fluent

// The control center and island can share one selected player. A standalone
// card still works when its host cannot provide a MediaState.
Rectangle {
    id: card
    required property var theme
    property var media: null
    readonly property var playback: media || ownMedia.item || ({})
    readonly property var player: playback.player || null
    readonly property bool present: playback.present === true
    readonly property int seekStep: Format.seekStep(theme)
    readonly property var pickerPlayers: Array.isArray(playback.players) ? playback.players : []
    readonly property bool canPick: pickerPlayers.length > 1 && typeof playback.selectPlayerInstance === "function"
    property bool pickerOpen: false
    property int pickerEpoch: 0
    readonly property bool pickerAvailable: visible && enabled && canPick
        && Window.visibility !== Window.Hidden && Window.visibility !== Window.Minimized
    function choiceSnapshot(candidate) {
        return {epoch:pickerEpoch, source:playback, candidate:candidate};
    }
    function focusPicker(index, command) {
        if (!pickerOpen || !pickerAvailable) return false;
        const next = Picker.navigationIndex(index, pickerRows.count, command);
        const row = next < 0 ? null : pickerRows.itemAt(next);
        if (!row || !row.enabled || !row.visible) return false;
        row.forceActiveFocus(Qt.TabFocusReason);
        return true;
    }
    readonly property bool pickerRetaining: canPick && (pickerOpen || (pickerPose && pickerPose.retained))
    property var pickerRecords: []
    property int nextPickerKey: 0
    ListModel { id: pickerModel }
    function pickerPlayer(key) {
        const record = pickerRecords.find(value => value.key === key);
        return record ? record.player : null;
    }
    function syncPicker() {
        if (!pickerRows || !pickerPose) return;
        const next = [];
        for (const candidate of pickerOpen || pickerRetaining ? pickerPlayers : []) {
            if (!candidate || next.some(value => value.player === candidate)) continue;
            next.push(pickerRecords.find(value => value.player === candidate)
                || {key: String(++nextPickerKey), player: candidate});
        }
        const keys = next.map(value => value.key);
        for (let i = 0; i < pickerRows.count; ++i) {
            const row = pickerRows.itemAt(i);
            if (row && row.activeFocus && !keys.includes(row.entryKey)) {
                if (canPick) pickerToggle.forceActiveFocus(Qt.TabFocusReason);
                else if (card.present) selectionMode.forceActiveFocus(Qt.TabFocusReason);
                break;
            }
        }
        pickerRecords = next;
        ListSync.syncKeyed(pickerModel, "entryKey", keys);
    }
    function closePicker(restoreFocus) {
        if (!pickerOpen) return;
        if (restoreFocus && visible && enabled) {
            if (canPick && pickerToggle.visible) pickerToggle.forceActiveFocus(Qt.TabFocusReason);
            else if (selectionMode.visible && selectionMode.enabled) selectionMode.forceActiveFocus(Qt.TabFocusReason);
        }
        pickerOpen = false;
    }
    function choosePlayer(candidate, expected) {
        const current = choiceSnapshot(candidate);
        if (!Picker.validChoice(expected || current, current, pickerPlayers, pickerOpen && pickerAvailable)) return false;
        if (!playback.selectPlayerInstance(candidate)) return false;
        closePicker(true);
        return true;
    }
    onPickerOpenChanged: {
        if (pickerOpen) {
            pickerEpoch = pickerEpoch === 2147483647 ? 0 : pickerEpoch + 1;
            if (!pickerAvailable) { closePicker(false); return; }
            syncPicker();
        } else if (pickerCleanup) pickerCleanup.restart();
    }
    onPickerPlayersChanged: {
        if (pickerOpen && !canPick) closePicker(pickerClip && pickerClip.containsPickerFocus());
        syncPicker();
    }
    // A retarget stops and restarts the animation in one turn. Do not
    // discard surviving rows on a transient running=false edge.
    onPickerRetainingChanged: if (!pickerRetaining && pickerCleanup) pickerCleanup.restart()
    Timer {
        id: pickerCleanup
        interval: 0
        onTriggered: if (!card.pickerRetaining) card.syncPicker()
    }
    MotionStyle { id: pickerMotion; theme: card.theme; channel: "controls" }
    DisclosureMotion {
        id: pickerPose
        objectName: "mediaPickerTransition"
        style: pickerMotion
        shown: card.pickerOpen && card.canPick
        presentationActive: card.pickerAvailable
    }
    onPickerAvailableChanged: if (!pickerAvailable) closePicker(pickerClip && pickerClip.containsPickerFocus())
    onPlaybackChanged: closePicker(false)
    Keys.onEscapePressed: event => {
        if (!pickerOpen) { event.accepted = false; return; }
        closePicker(true);
        event.accepted = true;
    }
    implicitHeight: content.implicitHeight + 28
    radius: Math.min(typeof theme.surfaceRoundness === "number" ? theme.surfaceRoundness : 20, height / 2)
    color: theme.card

    // Capture the player revision and observed setting at press, so a
    // player switch/restart or external change cannot redirect a tap.
    component QueueButton: TouchButton {
        required property var observed
        required property bool queueAvailable
        visible: queueAvailable
        enabled: queueAvailable
        property int pressedRevision: -1
        property var pressedValue: null
        property var pressedPlayback: null
        property bool invalidatedPress: false
        theme: card.theme
        Layout.fillWidth: true
        Layout.preferredWidth: 1
        baseHeight: 48
        onPressed: {
            pressedRevision = card.playback.playerRevision;
            pressedValue = observed;
            pressedPlayback = card.playback;
            invalidatedPress = false;
        }
        onObservedChanged: if (pressedRevision !== -1 && observed !== pressedValue) invalidatedPress = true
        onCanceled: resetPress()
        function resetPress() {
            pressedRevision = -1;
            pressedValue = null;
            pressedPlayback = null;
            invalidatedPress = false;
        }
        function applyChange(method) {
            const hasPress = pressedRevision !== -1;
            const revision = hasPress ? pressedRevision : card.playback.playerRevision;
            const value = hasPress ? pressedValue : observed;
            const same = !hasPress || (pressedPlayback === card.playback && !invalidatedPress);
            resetPress();
            if (same && typeof card.playback[method] === "function")
                card.playback[method](revision, value);
        }
    }

    component TransportButton: TouchButton {
        id: transport
        required property string transportCommand
        property real seconds: 0
        MediaActionGuard {
            control: transport
            media: card.playback
            transportCommand: transport.transportCommand
            seconds: transport.seconds
        }
    }

    // Only a card without a host's MediaState watches MPRIS itself.
    Loader {
        id: ownMedia
        objectName: "ownMediaState"
        active: card.media === null
        sourceComponent: MediaState { trackProgress: card.visible }
    }
    ColumnLayout {
        id: content
        anchors.top: parent.top
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.margins: 14
        spacing: 10
        RowLayout {
            Layout.fillWidth: true
            spacing: 12
            MediaArtwork {
                objectName: "mediaCardArtwork"
                theme: card.theme
                artworkUrl: card.playback.artworkUrl || ""
                title: card.playback.title || ""
                active: card.visible && card.present
                visible: mode !== "off"
                Layout.preferredWidth: content.width < 280 ? 56 : 64
                Layout.preferredHeight: Layout.preferredWidth
                Layout.alignment: Qt.AlignTop
            }
            ColumnLayout {
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                spacing: 4
                Text {
                    objectName: "mediaCardTitle"
                    Layout.fillWidth: true
                    text: card.playback.title || "재생 중인 미디어 없음"
                    textFormat: Text.PlainText
                    elide: Text.ElideRight
                    wrapMode: Text.Wrap
                    maximumLineCount: 2
                    font.family: card.theme.fontFamily
                    font.variableAxes: card.theme.fontAxes(Font.Bold)
                    font.weight: Font.Bold
                    font.pixelSize: card.theme.typeScale.control
                    color: card.theme.ink
                    Accessible.role: Accessible.StaticText
                    // The elided line is for the eye; the whole title is read out.
                    Accessible.name: text
                    ToolTip.visible: titlePointer.hovered && truncated
                    ToolTip.text: text
                    ToolTip.delay: 600
                    HoverHandler { id: titlePointer }
                }
                Text {
                    objectName: "mediaCardArtist"
                    Layout.fillWidth: true
                    Accessible.role: Accessible.StaticText
                    Accessible.name: text
                    text: card.playback.artist || "아티스트 정보 없음"
                    textFormat: Text.PlainText
                    elide: Text.ElideRight
                    font.family: card.theme.fontFamily
                    font.variableAxes: card.theme.fontAxes(Font.Normal)
                    font.pixelSize: card.theme.typeScale.caption
                    color: card.theme.secondary
                }
                Text {
                    objectName: "mediaCardAlbum"
                    Layout.fillWidth: true
                    visible: text !== ""
                    text: card.playback.album || ""
                    textFormat: Text.PlainText
                    elide: Text.ElideRight
                    font.family: card.theme.fontFamily
                    font.variableAxes: card.theme.fontAxes(Font.Normal)
                    font.pixelSize: card.theme.typeScale.caption
                    color: card.theme.secondary
                }
            }
        }
        RowLayout {
            Layout.fillWidth: true
            spacing: 8
            ShellGlyph {
                objectName: "mediaCardPlaybackMark"
                visible: card.present && content.width >= 216
                Layout.preferredWidth: 14
                Layout.preferredHeight: 14
                theme: card.theme
                tone: card.theme.secondary
                source: Fluent.urlFor(card.playback.playing ? "play" : "pause")
                Accessible.ignored: true
            }
            Text {
                objectName: "mediaCardStatus"
                Layout.fillWidth: true
                // With several players, the position says there are others to switch to.
                text: card.present ? (card.playback.playing ? "재생 중 · " : "일시 정지 · ")
                    + card.playback.identity
                    + (card.playback.playerCount > 1 && card.playback.playerIndex > 0
                       ? " · " + card.playback.playerIndex + "/" + card.playback.playerCount : "")
                    : "미디어를 재생하면 여기에 표시됩니다"
                textFormat: Text.PlainText
                elide: Text.ElideRight
                font.family: card.theme.fontFamily
                font.variableAxes: card.theme.fontAxes(Font.Normal)
                font.pixelSize: card.theme.typeScale.caption
                color: card.theme.secondary
            }
            TransportButton {
                objectName: "mediaCardPlayerNext"
                visible: card.playback.playerCount > 1
                theme: card.theme
                Layout.preferredWidth: 48
                baseHeight: 48
                curve: 24
                plain: true
                symbol: "swap"
                label: card.playback.nextPlayerIdentity ? card.playback.nextPlayerIdentity + "(으)로 전환" : "다른 플레이어 선택"
                ToolTip.visible: hovered
                ToolTip.text: label
                ToolTip.delay: 600
                transportCommand: "cyclePlayer"
            }
            TransportButton {
                objectName: "mediaCardPlayerOpen"
                visible: card.playback.canRaise === true
                theme: card.theme
                Layout.preferredWidth: 48
                baseHeight: 48
                curve: 24
                plain: true
                symbol: "apps"
                label: card.playback.identity + " 열기"
                transportCommand: "raisePlayer"
            }
        }
        // Keep the mode action in its own row: the existing player name and
        // two 48px action targets still fit on narrow cards and large text.
        TouchButton {
            id: pickerToggle
            objectName: "mediaCardPickerToggle"
            theme: card.theme
            Layout.fillWidth: true
            baseHeight: 48
            visible: card.canPick
            plain: true
            text: card.pickerOpen ? "재생기 목록 닫기" : "재생기 선택 · " + card.pickerPlayers.length + "개"
            Accessible.description: "원하는 재생기를 직접 선택하고 고정합니다."
            Accessible.checkable: true
            Accessible.checked: card.pickerOpen
            onClicked: if (card.pickerAvailable) card.pickerOpen = !card.pickerOpen
        }
        Item {
            id: pickerClip
            objectName: "mediaPickerBody"
            readonly property real progress: pickerPose.progress
            visible: card.canPick && pickerPose.paintVisible
            enabled: card.pickerOpen && card.pickerAvailable
            Accessible.ignored: !enabled
            function containsPickerFocus() {
                const window = card.Window.window;
                for (let item = window ? window.activeFocusItem : null; item; item = item.parent)
                    if (item === pickerClip) return true;
                return false;
            }
            Layout.fillWidth: true
            implicitHeight: pickerContent.implicitHeight * progress
            clip: progress < 1
            ColumnLayout {
                id: pickerContent
                width: pickerClip.width
                spacing: 6
                opacity: pickerPose.paintOpacity
                transformOrigin: Item.Top
                scale: pickerPose.paintScale
                transform: Translate { y: pickerPose.paintY }
                Repeater {
                    id: pickerRows
                    model: pickerModel
                    TouchButton {
                        id: choice
                        required property string entryKey
                        required property int index
                        property var pressedChoice: null
                        readonly property var candidate: card.pickerPlayer(entryKey)
                        readonly property string playerName: candidate ? candidate.identity || "미디어 플레이어" : ""
                        readonly property string trackName: candidate ? candidate.trackTitle || "" : ""
                        readonly property string playbackLabel: candidate && candidate.isPlaying ? "재생 중" : "일시 정지"
                        objectName: "mediaPicker_" + (candidate ? candidate.dbusName : "")
                        theme: card.theme
                        Layout.fillWidth: true
                        Layout.minimumWidth: 48
                        baseHeight: Math.max(48, card.theme.typeScale.control + card.theme.typeScale.caption + 20)
                        enabled: !!candidate
                        accent: !!candidate && candidate === card.player
                        text: playerName
                        label: [playerName, trackName, playbackLabel, accent ? "현재 표시" : ""].filter(value => value).join(", ")
                        Accessible.role: Accessible.RadioButton
                        Accessible.checkable: true
                        Accessible.checked: accent
                        contentItem: ColumnLayout {
                            spacing: 2
                            transform: Translate { x: choice.background.contentOffsetX; y: choice.background.contentOffset }
                            Text {
                                Layout.fillWidth: true
                                text: choice.playerName + (choice.accent ? " · 현재" : "")
                                textFormat: Text.PlainText
                                elide: Text.ElideRight
                                font.family: card.theme.fontFamily
                                font.pixelSize: card.theme.typeScale.control
                                color: choice.background.foreground
                            }
                            Text {
                                Layout.fillWidth: true
                                text: choice.playbackLabel + (choice.trackName ? " · " + choice.trackName : "")
                                textFormat: Text.PlainText
                                elide: Text.ElideRight
                                font.family: card.theme.fontFamily
                                font.pixelSize: card.theme.typeScale.caption
                                color: choice.background.foreground
                            }
                        }
                        ToolTip.visible: hovered || visualFocus
                        ToolTip.text: label
                        ToolTip.delay: 600
                        onPressed: pressedChoice = card.choiceSnapshot(candidate)
                        onCanceled: pressedChoice = null
                        onClicked: {
                            const expected = pressedChoice;
                            pressedChoice = null;
                            card.choosePlayer(candidate, expected);
                        }
                        Keys.onPressed: event => {
                            if ((event.modifiers & ~Qt.KeypadModifier) !== Qt.NoModifier) return;
                            const command = event.key === Qt.Key_Up ? "up" : event.key === Qt.Key_Down ? "down"
                                : event.key === Qt.Key_Home ? "home" : event.key === Qt.Key_End ? "end" : "";
                            if (command) event.accepted = card.focusPicker(index, command);
                        }
                    }
                }
            }
        }
        TransportButton {
            id: selectionMode
            objectName: "mediaCardSelectionMode"
            theme: card.theme
            Layout.fillWidth: true
            baseHeight: 48
            visible: card.present && typeof card.playback.togglePlayerSelection === "function"
            text: card.playback.pinned === true ? "고정 해제 · 자동 선택" : "현재 재생기 고정"
            label: text
            accent: card.playback.pinned === true
            Accessible.description: card.playback.pinned === true
                ? "선택한 재생기를 계속 표시하고 있습니다." : "재생 중인 앱을 자동으로 선택합니다."
            transportCommand: "togglePlayerSelection"
        }
        GridLayout {
            id: queueControls
            Layout.fillWidth: true
            visible: shuffleButton.queueAvailable || repeatButton.queueAvailable
            columns: !shuffleButton.queueAvailable || !repeatButton.queueAvailable
                || content.width < 300 || card.theme.typeScale.control > 18 ? 1 : 2
            columnSpacing: 8
            rowSpacing: 4
            QueueButton {
                id: shuffleButton
                objectName: "mediaCardShuffle"
                observed: card.playback.shuffleValue
                queueAvailable: card.present && typeof observed === "boolean"
                    && typeof card.playback.changeShuffle === "function"
                accent: observed === true
                text: observed === true ? "셔플 켜짐" : "셔플 꺼짐"
                label: "셔플"
                Accessible.role: Accessible.CheckBox
                Accessible.checkable: true
                Accessible.checked: observed === true
                Accessible.description: text
                onClicked: applyChange("changeShuffle")
            }
            QueueButton {
                id: repeatButton
                objectName: "mediaCardRepeat"
                observed: card.playback.loopMode
                queueAvailable: card.present && ["none", "playlist", "track"].includes(observed)
                    && typeof card.playback.changeLoop === "function"
                accent: observed === "playlist" || observed === "track"
                text: observed === "playlist" ? "전체 반복" : observed === "track" ? "한 곡 반복" : "반복 꺼짐"
                label: "반복 재생: " + text
                Accessible.description: observed === "none" ? "전체 반복으로 변경" : observed === "playlist"
                    ? "한 곡 반복으로 변경" : "반복 끄기"
                onClicked: applyChange("changeLoop")
            }
        }
        MediaSeekBar {
            objectName: "mediaCardSeek"
            theme: card.theme
            media: card.playback
            Layout.fillWidth: true
            // A live stream has no length but still shows how long it has played.
            visible: card.playback.positionSupported === true
        }
        GridLayout {
            readonly property bool narrow: content.width < 272
            Layout.alignment: Qt.AlignHCenter
            columns: narrow ? 3 : 5
            columnSpacing: 8
            rowSpacing: 8
            TransportButton {
                objectName: "mediaCardPrevious"
                theme: card.theme
                Layout.row: 0
                Layout.column: parent.narrow ? 0 : 1
                Layout.preferredWidth: 48
                baseHeight: 48
                curve: 24
                plain: true
                symbol: "skip-back"
                label: "이전 곡"
                enabled: card.playback.canPrevious === true
                transportCommand: "previous"
            }
            TransportButton {
                objectName: "mediaCardToggle"
                theme: card.theme
                Layout.row: 0
                Layout.column: parent.narrow ? 1 : 2
                Layout.preferredWidth: 48
                baseHeight: 48
                curve: 24
                strong: true
                symbol: card.playback.playing ? "pause" : "play"
                label: card.playback.playing ? "일시 정지" : "재생"
                enabled: card.playback.canToggle === true
                transportCommand: "toggle"
            }
            TransportButton {
                objectName: "mediaCardNext"
                theme: card.theme
                Layout.row: 0
                Layout.column: parent.narrow ? 2 : 3
                Layout.preferredWidth: 48
                baseHeight: 48
                curve: 24
                plain: true
                symbol: "skip-next"
                label: "다음 곡"
                enabled: card.playback.canNext === true
                transportCommand: "next"
            }
            TransportButton {
                objectName: "mediaCardSeekBack"
                theme: card.theme
                Layout.row: parent.narrow ? 1 : 0
                Layout.column: 0
                Layout.preferredWidth: 48
                baseHeight: 48
                leftPadding: 0
                rightPadding: 0
                curve: 24
                plain: true
                text: "−" + card.seekStep + "초"
                label: card.seekStep + "초 뒤로 이동"
                enabled: card.playback.canSeek === true
                transportCommand: "seekBy"
                seconds: -card.seekStep
            }
            TransportButton {
                objectName: "mediaCardSeekForward"
                theme: card.theme
                Layout.row: parent.narrow ? 1 : 0
                Layout.column: parent.narrow ? 2 : 4
                Layout.preferredWidth: 48
                baseHeight: 48
                leftPadding: 0
                rightPadding: 0
                curve: 24
                plain: true
                text: "+" + card.seekStep + "초"
                label: card.seekStep + "초 앞으로 이동"
                enabled: card.playback.canSeek === true
                transportCommand: "seekBy"
                seconds: card.seekStep
            }
        }
    }
}
