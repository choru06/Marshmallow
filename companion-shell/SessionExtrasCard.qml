// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "SessionExtrasLogic.js" as Logic
import "ListSync.js" as ListSync
import "templates" as Templates

// Clipboard history, the input candidate window and live window previews.
// Power mode and "화면 켜 두기" live once, in the control center's 지금 tier.
Group {
    id: card
    required property var extras
    property string artwork: ""
    property var stateModel: null
    property bool pinnedOnly: false
    property bool literalSearch: false
    // Independent of responsive button columns; this changes list density.
    property bool compactHistory: false
    property string actionsValue: ""
    property var clearSnapshot: null
    property bool keepPins: true
    // Only one exact recorded value may be expanded. The view is destroyed
    // and the reference cleared when it no longer belongs to this history.
    property string previewValue: ""
    function closePreview() { previewValue = ""; }
    function closeActions() {
        actionsValue = "";
        closePreview();
    }
    function validateActions() {
        if (actionsValue && (!visible || !compactHistory
                || !Logic.previewTarget(visibleHistory, actionsValue, extras.recordingReady)))
            closeActions();
    }
    function toggleActions(value) {
        if (!visible || !compactHistory || !extras.recordingUsable() || !extras.recordingReady) {
            closeActions();
            return;
        }
        const next = Logic.toggleActionsTarget(visibleHistory, actionsValue, value, true);
        if (next !== actionsValue) {
            closePreview();
            actionsValue = next;
        }
    }
    function rowActionsAvailable(value) {
        return visible && extras.recordingReady && visibleHistory.includes(value)
            && (!compactHistory || actionsValue === value);
    }
    onCompactHistoryChanged: closeActions()
    function focusAdjacent(value, direction) {
        if (!visible || !extras.recordingReady || !extras.recordingUsable()) return false;
        if (value && !visibleHistory.includes(value)) return false;
        const next = Logic.adjacentRecord(visibleHistory, value, direction);
        const row = next ? records.itemAt(visibleHistory.indexOf(next)) : null;
        if (row && row.copyButton.enabled) {
            row.copyButton.forceActiveFocus(Qt.TabFocusReason);
            return true;
        }
        if (direction === -1 && value && filter.visible) {
            filter.forceActiveFocus(Qt.TabFocusReason);
            return true;
        }
        return false;
    }
    function togglePreview(value) {
        if (!visible || !extras.recordingUsable() || !extras.recordingReady) {
            closePreview();
            return;
        }
        if (!rowActionsAvailable(value)) return;
        previewValue = previewValue === value ? "" : Logic.previewTarget(visibleHistory, value, true);
    }
    function validatePreview() {
        if (previewValue && (!visible || !extras.recording
                || Logic.previewTarget(visibleHistory, previewValue, extras.recordingReady) === ""))
            closePreview();
    }
    function askClear(preserve, opener) {
        if (!extras.recordingReady || !(preserve ? extras.clipboardHistory.recent.length : extras.history.length)) return;
        keepPins = preserve;
        clearSnapshot = extras.clipboardHistory;
        clearBar.ask(opener);
    }
    function confirmClear() {
        const snapshot = clearSnapshot;
        clearSnapshot = null;
        if (extras.clearConfirmedHistory(snapshot, keepPins))
            filter.forceActiveFocus(Qt.TabFocusReason);
    }
    function cancelClear() {
        if (clearBar && clearBar.confirming) clearBar.cancelConfirmation(false);
        clearSnapshot = null;
    }
    onVisibleChanged: if (!visible) { releaseSearchIndex(); cancelClear(); closeActions(); }
    readonly property bool compact: width < 360 || theme.typeScale.control > 18
    // Reuse only entries from the previous live projection of this card.
    // Retire the index when hidden, idle, stopped or using literal search.
    readonly property bool searchActive: literalSearch ? filter.text !== "" : filter.text.trim() !== ""
    readonly property var historyIndexer: Logic.createHistoryIndexer()
    function releaseSearchIndex() {
        if (typeof historyIndexer === "function") historyIndexer(null);
    }
    onSearchActiveChanged: if (!searchActive) releaseSearchIndex()
    onLiteralSearchChanged: if (literalSearch) releaseSearchIndex()
    readonly property var searchIndex: historyIndexer(extras.recording && visible && searchActive && !literalSearch
        ? extras.clipboardHistory : null)
    readonly property var visibleHistory: !extras.recording ? []
        : searchIndex ? Logic.filterIndexedHistory(searchIndex, filter.text, pinnedOnly)
            : Logic.filterHistory(extras.clipboardHistory, filter.text, pinnedOnly, literalSearch)
    // A JS array model recreates every delegate on history/filter changes.
    // Keep the existing record buttons alive for surviving clipboard values.
    ListModel { id: recordModel }
    function syncRecords() {
        ListSync.syncKeyed(recordModel, "entryText", visibleHistory);
    }
    onVisibleHistoryChanged: { validateActions(); validatePreview(); syncRecords(); }
    Component.onCompleted: syncRecords()
    function focusEntry(value, action) {
        Qt.callLater(() => {
            const index = card.visibleHistory.indexOf(value);
            const row = index < 0 ? null : records.itemAt(index);
            if (row) {
                if (action === "pin") row.pinButton.forceActiveFocus(Qt.TabFocusReason);
                else row.copyButton.forceActiveFocus(Qt.TabFocusReason);
            } else if (filter.visible) filter.forceActiveFocus(Qt.TabFocusReason);
            else recordingToggle.forceActiveFocus(Qt.TabFocusReason);
        });
    }
    function togglePin(value, keyboardFocus) {
        const next = Logic.nextAfterRemoval(visibleHistory, value);
        extras.togglePin(value);
        if (keyboardFocus) focusEntry(visibleHistory.includes(value) ? value : next,
                                      visibleHistory.includes(value) ? "pin" : "copy");
    }
    function removeEntry(value, keyboardFocus) {
        const next = Logic.nextAfterRemoval(visibleHistory, value);
        extras.forgetText(value);
        if (keyboardFocus) focusEntry(next, "copy");
    }
    function resetFilter() {
        filter.clear();
        pinnedOnly = false;
        literalSearch = false;
    }
    Connections {
        target: card.extras
        function onRecordingChanged() {
            if (!card.extras.recording) {
                card.releaseSearchIndex();
                card.cancelClear();
                card.closeActions();
                card.resetFilter();
            }
        }
        function onClipboardHistoryChanged() {
            if (clearBar.confirming && card.clearSnapshot !== card.extras.clipboardHistory) card.cancelClear();
            card.validateActions();
            card.validatePreview();
        }
        function onRecordingReadyChanged() { card.validateActions(); card.validatePreview(); }
        function onRecordingDeadlineChanged() {
            if (card.extras.recordingDeadline > 0 && card.extras.recordingDeadline <= Date.now())
                card.closeActions();
        }
    }
    ColumnLayout {
        Layout.fillWidth: true
        Layout.margins: 12
        spacing: 8
        ToolLabel { theme: card.theme; heading: true; text: "클립보드 기록"; Layout.fillWidth: true }
        ToolLabel {
            theme: card.theme
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            text: "켜 둔 동안 최근 텍스트 " + card.extras.historyLimit + "개까지 메모리에만 보관하고, "
                + card.extras.pinLimit + "개까지 고정할 수 있습니다. 비밀번호를 복사하기 전에는 기록을 끄세요."
        }
        GridLayout {
            Layout.fillWidth: true
            visible: !card.extras.recording
            columns: card.compact ? 2 : 4
            columnSpacing: 4
            rowSpacing: 4
            Repeater {
                model: [[15, "15분"], [30, "30분"], [60, "1시간"], [0, "계속"]]
                TouchButton {
                    required property var modelData
                    theme: card.theme
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    curve: 24
                    plain: card.extras.recordingMinutes !== modelData[0]
                    text: modelData[1]
                    label: "클립보드 기록 " + (modelData[0] ? text : "직접 끌 때까지")
                    accent: card.extras.recordingMinutes === modelData[0]
                    Accessible.role: Accessible.RadioButton
                    Accessible.checkable: true
                    Accessible.checked: accent
                    enabled: !card.extras.recordingStopping
                    onClicked: card.extras.recordingMinutes = modelData[0]
                }
            }
        }
        ToolLabel {
            theme: card.theme
            visible: card.extras.recording && card.extras.recordingDeadline > 0
            text: "약 " + card.extras.recordingRemaining + "분 뒤 기록을 멈추고 지웁니다."
        }
        TouchButton {
            id: recordingToggle
            objectName: "clipboardRecordingToggle"
            theme: card.theme
            Layout.fillWidth: true
            text: card.extras.recordingStopping ? "기록 종료 중…" : card.extras.recording ? "기록 멈추고 지우기" : "기록 시작"
            enabled: !card.extras.recordingStopping && card.extras.recordingAllowed !== false
            disabledReason: card.extras.recordingAllowed === false ? "활성 세션 상태를 확인한 후 다시 기록할 수 있습니다." : "이전 클립보드 감시가 끝나면 다시 기록할 수 있습니다."
            // Paper on the card, so the action reads as a button and not as a label.
            filled: false
            accent: card.extras.recordingReady
            onClicked: card.extras.setRecording(!card.extras.recording)
        }
        ToolLabel {
            theme: card.theme
            Layout.fillWidth: true
            visible: card.extras.recordingAllowed === false
            text: "활성 세션을 확인할 수 없거나 잠금·절전 중에는 기록을 시작할 수 없습니다."
            wrapMode: Text.Wrap
        }
        RowLayout {
            Layout.fillWidth: true
            visible: card.extras.recording
            spacing: 4
            ToolField {
                id: filter
                objectName: "clipboardHistorySearch"
                theme: card.theme
                Layout.fillWidth: true
                Layout.minimumWidth: 48
                Layout.minimumHeight: 48
                placeholderText: card.literalSearch ? "원문 검색" : "기록 검색"
                label: "클립보드 기록 검색"
                Accessible.description: card.literalSearch ? "대소문자와 공백까지 원문 그대로 일치" : "모든 단어 포함, 대소문자 구분 없음"
                maximumLength: 128
                onVisibleChanged: if (!visible) card.resetFilter()
                Keys.onDownPressed: event => {
                    if (inputMethodComposing) { event.accepted = false; return; }
                    event.accepted = card.focusAdjacent("", 1);
                }
                Keys.onEscapePressed: event => {
                    if (inputMethodComposing) { event.accepted = false; return; }
                    if (!text.length && !card.pinnedOnly && !card.literalSearch) { event.accepted = false; return; }
                    card.resetFilter();
                    event.accepted = true;
                }
            }
            TouchButton {
                objectName: "clipboardClearSearch"
                theme: card.theme
                Layout.preferredWidth: 48
                symbol: "window-close"
                label: "검색어 지우기"
                visible: filter.text.length > 0
                onClicked: { filter.clear(); filter.forceActiveFocus(Qt.OtherFocusReason); }
            }
        }
        GridLayout {
            Layout.fillWidth: true
            visible: card.extras.recording
            columns: card.compact ? 1 : 2
            columnSpacing: 4
            rowSpacing: 4
            TouchButton {
                objectName: "clipboardPinnedOnly"
                visible: card.extras.recording
                theme: card.theme
                Layout.fillWidth: true
                Layout.preferredWidth: 1
                text: card.pinnedOnly ? "전체 기록 보기" : "고정한 기록만"
                accent: card.pinnedOnly
                Accessible.role: Accessible.CheckBox
                Accessible.checkable: true
                Accessible.checked: card.pinnedOnly
                onClicked: card.pinnedOnly = !card.pinnedOnly
            }
            TouchButton {
                objectName: "clipboardLiteralSearch"
                theme: card.theme
                Layout.fillWidth: true
                Layout.preferredWidth: 1
                text: "원문 일치"
                label: "원문 그대로 검색, 대소문자와 공백 구분"
                accent: card.literalSearch
                Accessible.role: Accessible.CheckBox
                Accessible.checkable: true
                Accessible.checked: card.literalSearch
                onClicked: card.literalSearch = !card.literalSearch
            }
        }
        Templates.InlineConfirmBar {
            id: clearBar
            objectName: "clipboardClearConfirmation"
            theme: card.theme
            focusFallback: card.extras.recording && filter.visible && filter.enabled ? filter : recordingToggle
            visible: card.extras.recording
            confirmText: "지우기"
            message: !card.clearSnapshot ? "" : card.keepPins
                ? "고정하지 않은 기록 " + card.clearSnapshot.recent.length + "개를 지웁니다. 고정 기록과 현재 클립보드는 유지합니다."
                : "고정한 기록을 포함해 " + (card.clearSnapshot.pinned.length + card.clearSnapshot.recent.length)
                    + "개를 지웁니다. 현재 클립보드는 유지합니다."
            onConfirmed: card.confirmClear()
            onCanceled: card.clearSnapshot = null
            GridLayout {
                Layout.fillWidth: true
                columns: card.compact ? 1 : 2
                columnSpacing: 4
                rowSpacing: 4
                TouchButton {
                    id: clearRecent
                    objectName: "clipboardClearUnpinned"
                    theme: card.theme
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    text: "고정 외 지우기"
                    label: "고정하지 않은 모든 기록 지우기"
                    enabled: card.extras.recordingReady && card.extras.clipboardHistory.recent.length > 0
                    disabledReason: card.extras.recordingReady ? "고정하지 않은 기록이 없습니다." : "기록을 준비하는 중입니다."
                    onClicked: card.askClear(true, clearRecent)
                }
                TouchButton {
                    id: clearAll
                    objectName: "clipboardClearHistory"
                    theme: card.theme
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    text: "모든 기록 지우기"
                    enabled: card.extras.recordingReady && card.extras.history.length > 0
                    disabledReason: card.extras.recordingReady ? "지울 기록이 없습니다." : "기록을 준비하는 중입니다."
                    onClicked: card.askClear(false, clearAll)
                }
            }
        }
        TouchButton {
            objectName: "clipboardDensityToggle"
            theme: card.theme
            Layout.fillWidth: true
            visible: card.extras.recordingReady
            text: card.compactHistory ? "상세 보기" : "간결하게 보기"
            label: card.compactHistory ? "모든 클립보드 기록 상세 보기" : "클립보드 기록 간결하게 보기"
            accent: card.compactHistory
            Accessible.checkable: true
            Accessible.checked: card.compactHistory
            onClicked: card.compactHistory = !card.compactHistory
        }
        ToolLabel {
            objectName: "clipboardResultCount"
            theme: card.theme
            visible: card.extras.recordingReady
            text: card.visibleHistory.length + "개 / 전체 " + card.extras.history.length + "개"
        }
        ToolLabel {
            objectName: "clipboardEmptyState"
            theme: card.theme
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            visible: card.extras.recordingReady && card.visibleHistory.length === 0
            text: card.extras.history.length === 0 ? "복사한 텍스트가 여기에 표시됩니다."
                : card.pinnedOnly && !card.searchActive ? "고정한 기록이 없습니다." : "일치하는 기록이 없습니다."
        }
        TouchButton {
            objectName: "clipboardResetFilter"
            theme: card.theme
            Layout.fillWidth: true
            visible: card.extras.recordingReady && card.visibleHistory.length === 0
                && (filter.text.length > 0 || card.pinnedOnly || card.literalSearch)
            text: "전체 기록 보기"
            onClicked: { card.resetFilter(); filter.forceActiveFocus(Qt.OtherFocusReason); }
        }
        ToolLabel {
            theme: card.theme
            Layout.fillWidth: true
            text: card.extras.clipboardMessage
            visible: text !== ""
            wrapMode: Text.Wrap
            Accessible.role: Accessible.AlertMessage
        }
        TouchButton {
            objectName: "automaticPasteToggle"
            theme: card.theme
            Layout.fillWidth: true
            visible: card.extras.recording && !!card.stateModel
            text: card.extras.automaticPaste ? "자동 붙여넣기 끄기" : "자동 붙여넣기 켜기"
            accent: card.extras.automaticPaste
            onClicked: card.extras.automaticPaste = !card.extras.automaticPaste
        }
        ToolLabel {
            theme: card.theme
            visible: card.extras.automaticPaste
            text: "이전 창으로 돌아간 것이 확인될 때만 붙여넣습니다."
        }
        Repeater {
            id: records
            model: recordModel
            ColumnLayout {
                id: record
                objectName: "clipboardRecord"
                required property string entryText
                readonly property string preview: entryText.replace(/\s+/g, " ").slice(0, 100)
                readonly property bool pinned: card.extras.pinnedHistory.includes(entryText)
                property alias pinButton: pin
                property alias copyButton: copyEntry
                readonly property bool detailsVisible: !card.compactHistory || card.actionsValue === entryText
                readonly property bool expanded: detailsVisible && card.previewValue === entryText && card.extras.recordingReady
                Layout.fillWidth: true
                spacing: 4
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 4
                    TouchButton {
                        id: copyEntry
                        objectName: "clipboardCopyEntry"
                        theme: card.theme
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        enabled: card.extras.recordingReady
                        text: card.compactHistory && record.pinned ? "★ " + record.preview : record.preview
                        label: (record.pinned ? "고정한 " : "") + "클립보드 항목 복사: " + record.preview
                        onClicked: if (card.visible && card.visibleHistory.includes(record.entryText)) card.extras.copy(record.entryText)
                        Keys.onDownPressed: event => { event.accepted = card.focusAdjacent(record.entryText, 1); }
                        Keys.onUpPressed: event => { event.accepted = card.focusAdjacent(record.entryText, -1); }
                    }
                    TouchButton {
                        id: actionsButton
                        objectName: "clipboardEntryActions"
                        theme: card.theme
                        Layout.preferredWidth: 48
                        baseHeight: 48
                        visible: card.compactHistory
                        enabled: card.extras.recordingReady
                        text: record.detailsVisible ? "▾" : "⋯"
                        label: (record.detailsVisible ? "기록 작업 접기: " : "기록 작업 펼치기: ") + record.preview
                        accent: record.detailsVisible
                        Accessible.checkable: true
                        Accessible.checked: record.detailsVisible
                        onClicked: card.toggleActions(record.entryText)
                        Keys.onEscapePressed: event => {
                            if (!record.detailsVisible) { event.accepted = false; return; }
                            card.closeActions();
                            event.accepted = true;
                        }
                    }
                }
                GridLayout {
                    Layout.fillWidth: true
                    visible: record.detailsVisible
                    enabled: visible && card.extras.recordingReady
                    columns: card.compact ? 2 : 3
                    columnSpacing: 4
                    rowSpacing: 4
                    TouchButton {
                        id: pin
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        objectName: "clipboardPinEntry"
                        theme: card.theme
                        text: record.pinned ? "고정 해제" : "고정"
                        label: text + ": " + record.preview
                        accent: record.pinned
                        enabled: record.pinned || card.extras.pinnedHistory.length < card.extras.pinLimit
                        disabledReason: "고정은 " + card.extras.pinLimit + "개까지 할 수 있습니다. 다른 기록의 고정을 먼저 해제하세요."
                        Accessible.role: Accessible.CheckBox
                        Accessible.checkable: true
                        Accessible.checked: record.pinned
                        onClicked: if (card.rowActionsAvailable(record.entryText)) card.togglePin(record.entryText, visualFocus)
                    }
                    TouchButton {
                        objectName: "clipboardPasteEntry"
                        theme: card.theme
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        visible: card.extras.automaticPaste && !!card.stateModel && typeof card.stateModel.pastePrevious === "function"
                        text: "붙여넣기"
                        label: "이전 창에 붙여넣기"
                        onClicked: if (card.rowActionsAvailable(record.entryText)) card.stateModel.pastePrevious(record.entryText)
                    }
                    TouchButton {
                        objectName: "clipboardDeleteEntry"
                        theme: card.theme
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        symbol: "window-close"
                        label: "이 기록만 지우기: " + record.preview
                        onClicked: if (card.rowActionsAvailable(record.entryText)) card.removeEntry(record.entryText, visualFocus)
                    }
                    TouchButton {
                        id: previewButton
                        objectName: "clipboardPreviewEntry"
                        theme: card.theme
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        text: record.expanded ? "미리보기 닫기" : "미리보기"
                        label: text + ": " + record.preview
                        enabled: card.extras.recordingReady
                        accent: record.expanded
                        Accessible.checkable: true
                        Accessible.checked: record.expanded
                        onClicked: card.togglePreview(record.entryText)
                        Keys.onEscapePressed: event => {
                            if (!record.expanded) { event.accepted = false; return; }
                            card.closePreview();
                            event.accepted = true;
                        }
                    }
                }
                Loader {
                    Layout.fillWidth: true
                    Layout.minimumHeight: active ? 176 : 0
                    visible: active
                    active: record.expanded && card.visible
                    sourceComponent: Rectangle {
                        radius: Math.min(14, card.theme.radius)
                        color: card.theme.paper
                        border.color: viewport.activeFocus ? card.theme.berry : card.theme.stroke
                        border.width: viewport.activeFocus ? 2 : 1
                        Flickable {
                            id: viewport
                            objectName: "clipboardPreviewViewport"
                            anchors.fill: parent
                            anchors.margins: 8
                            clip: true
                            contentWidth: width
                            contentHeight: fullText.height
                            boundsBehavior: Flickable.StopAtBounds
                            flickableDirection: Flickable.VerticalFlick
                            activeFocusOnTab: true
                            Accessible.name: "클립보드 원문 미리보기"
                            function step(delta) {
                                contentY = Math.max(0, Math.min(Math.max(0, contentHeight - height), contentY + delta));
                            }
                            Keys.onUpPressed: step(-32)
                            Keys.onDownPressed: step(32)
                            Keys.onPressed: event => {
                                if (event.key === Qt.Key_PageUp) step(-height);
                                else if (event.key === Qt.Key_PageDown) step(height);
                                else if (event.key === Qt.Key_Home) contentY = 0;
                                else if (event.key === Qt.Key_End) contentY = Math.max(0, contentHeight - height);
                                else { event.accepted = false; return; }
                                event.accepted = true;
                            }
                            Keys.onEscapePressed: event => {
                                previewButton.forceActiveFocus(Qt.TabFocusReason);
                                card.closePreview();
                                event.accepted = true;
                            }
                            ScrollBar.vertical: ScrollBar {}
                            Text {
                                id: fullText
                                objectName: "clipboardPreviewText"
                                width: Math.max(1, viewport.width - 12)
                                text: record.expanded ? record.entryText : ""
                                textFormat: Text.PlainText
                                wrapMode: Text.Wrap
                                color: card.theme.ink
                                font.family: card.theme.fontFamily
                                font.pixelSize: card.theme.typeScale.control
                                Accessible.role: Accessible.StaticText
                            }
                        }
                    }
                }
            }
        }

        ToolLabel { theme: card.theme; heading: true; text: "입력과 창 미리보기"; Layout.fillWidth: true; Layout.topMargin: 6 }
        // On/off settings are switches, so their state shows even when off.
        ListRow {
            objectName: "imeCandidateToggle"
            theme: card.theme
            leftPadding: 0
            rightPadding: 0
            divider: false
            toggle: true
            text: "입력 후보창"
            note: card.extras.ime.requested && !card.extras.ime.ready ? "연결하는 중 · 다시 누르면 취소" : ""
            current: card.extras.ime.requested
            enabled: !card.extras.ime.stopping
            onClicked: card.extras.ime.setEnabled(!card.extras.ime.requested)
        }
        ToolLabel {
            theme: card.theme
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            text: card.extras.ime.message || "Fcitx5의 한글 후보와 입력 언어를 셸 모양으로 보여 줍니다."
        }
        ListRow {
            objectName: "liveThumbnailsToggle"
            theme: card.theme
            leftPadding: 0
            rightPadding: 0
            divider: false
            toggle: true
            text: "창 미리보기"
            current: card.extras.liveThumbnails
            onClicked: card.extras.liveThumbnails = !card.extras.liveThumbnails
        }
        ToolLabel {
            theme: card.theme
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            text: "앱 바에서 열린 창을 작게 보여 줍니다. 보호된 창은 보이지 않습니다."
        }
        PalettePicker {
            theme: card.theme
            artwork: card.artwork
            Layout.fillWidth: true
            visible: artwork !== ""
        }
    }
}
