// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Quickshell
import "CaptureHistory.js" as History
import "Format.js" as Format
import "ListSync.js" as ListSync

Item {
    id: panel
    required property var theme
    required property var captureState
    property string requestingOutput: captureState.outputName || ""
    // Optional owner (ScreenShell); when it offers refreshCapabilities() the
    // whole shell re-probes as well as this panel's own quick check.
    property var stateModel: null
    property string recheckMessage: ""
    property bool historyExpanded: false
    property string selectedPath: ""
    property string resultNotice: ""
    property var markOwner: null
    property var markPreview: null
    property string markKind: "redact"
    property var markDrag: null
    // Expose the semantic decode state, not a private QQuickImageBase enum.
    // All edit paths use the same live preview readiness.
    readonly property bool markPreviewReady: !!markPreview && !!markImage
        && markImage.status === Image.Ready
    readonly property bool markContact: markArea ? markArea.pressed : false
    onMarkKindChanged: cancelMarkDrag()
    onEnabledChanged: if (!enabled) cancelMarkDrag()
    readonly property var markValues: markLeft && markTop && markRight && markBottom
        ? [markLeft.text, markTop.text, markRight.text, markBottom.text] : []
    readonly property var markedRect: History.markRect(markValues, markPreview)
    function clearMark() {
        markDrag = null;
        markOwner = null;
        markPreview = null;
        markKind = "redact";
        if (markLeft && markTop && markRight && markBottom) {
            markLeft.text = ""; markTop.text = "";
            markRight.text = ""; markBottom.text = "";
        }
    }
    function requestMark(target) {
        if (!visible || captureState.busy || captureState.opening
                || !History.sameTarget(captureState.recentCaptures, selectedCapture, target)) return false;
        clearMark();
        markOwner = {};
        if (captureState.previewMark(target.path, markOwner)) return true;
        clearMark();
        return false;
    }
    function saveMark() {
        const target = resultTarget();
        return !markDrag && !markContact && !!markOwner && !!markPreview && !!markedRect && !!target
            && markPreviewReady
            && captureState.saveMark(target.path, markKind, markValues, markPreview, markOwner);
    }
    function markPlane() {
        const a=markImage.mapToItem(null,0,0);
        const b=markImage.mapToItem(null,markImage.width,0);
        const c=markImage.mapToItem(null,0,markImage.height);
        return [markImage.width,markImage.height,a.x,a.y,b.x,b.y,c.x,c.y];
    }
    function clearMarkCoordinates() {
        if (!markLeft || !markTop || !markRight || !markBottom) return;
        markLeft.text=""; markTop.text=""; markRight.text=""; markBottom.text="";
    }
    function cancelMarkDrag() {
        const prior=markDrag;
        markDrag=null;
        if (prior && prior.owner === markOwner && prior.preview === markPreview)
            clearMarkCoordinates();
    }
    function beginMarkDrag(x,y) {
        if (!visible || !enabled || !markOwner || !markPreview || !resultTarget()
                || !markPreviewReady || markImage.width <= 0 || markImage.height <= 0
                || !Number.isFinite(x) || !Number.isFinite(y)) return false;
        markDrag={owner:markOwner,preview:markPreview,kind:markKind,plane:markPlane(),x:x,y:y};
        clearMarkCoordinates();
        return true;
    }
    function moveMarkDrag(x,y) {
        const prior=markDrag;
        if (!prior) return false;
        if (!visible || !enabled || !resultTarget() || !markPreviewReady
                || !History.sameMarkDrag(prior,markOwner,markPreview,markKind,markPlane())) {
            cancelMarkDrag();
            return false;
        }
        updateMark(prior.x,prior.y,x,y);
        return !!markedRect;
    }
    function endMarkDrag(x,y) {
        const valid=moveMarkDrag(x,y);
        markDrag=null;
        return valid;
    }
    function updateMark(x1,y1,x2,y2) {
        const coords = History.dragMark(x1,y1,x2,y2,markImage.width,markImage.height,markPreview);
        if (!coords) {
            markLeft.text=""; markTop.text=""; markRight.text=""; markBottom.text="";
            return;
        }
        markLeft.text=coords[0]; markTop.text=coords[1];
        markRight.text=coords[2]; markBottom.text=coords[3];
    }
    function resultTarget() {
        return visible && !captureState.busy && !captureState.opening ? selectedCapture : null;
    }
    function applyResultAction(kind, target) {
        if (!visible || captureState.busy || captureState.opening
                || !History.sameTarget(captureState.recentCaptures,selectedCapture,target)) {
            if (visible) resultNotice = "선택한 캡처가 바뀌었습니다. 다시 누르세요.";
            return false;
        }
        resultNotice = "";
        if (kind === "image") return captureState.copyCaptureImage(target.path);
        if (kind === "file" || kind === "folder") return captureState.openCapture(kind,target.path);
        if (kind === "copy") return captureState.copyCapturePath(target.path);
        if (["rotate-left", "rotate-right", "crop-square"].includes(kind))
            return captureState.editCapture(target.path, kind);
        if (kind !== "forget") return false;
        // Move focus before removal hides or disables the source button.
        const fallback = captureState.recentCaptures.length > 1 ? historyToggle
            : captureState.available ? startButton : recheckButton;
        if (fallback.visible && fallback.enabled) fallback.forceActiveFocus(Qt.TabFocusReason);
        if (!captureState.forgetRecent(target.path)) return false;
        // Keep an explicit invalid selection when other captures remain. A
        // new target requires a deliberate list choice or Latest action.
        if (captureState.recentCaptures.length) selectedPath = target.path;
        return true;
    }
    readonly property var historyRows: historyExpanded ? captureState.recentCaptures : []
    property bool historyReady: false
    ListModel { id: historyModel }
    // Keep a row (and its focus/press state) tied to the full file path, not
    // its changing index in the shared, bounded history.
    function syncHistory() {
        const keys = historyRows.map(entry => entry.path);
        const values = {};
        for (const entry of historyRows) values[entry.path] = {entryFile: entry.file};
        if (visible) {
            for (let i = 0; i < historyRepeater.count; ++i) {
                const row = historyRepeater.itemAt(i);
                if (row && row.activeFocus && !keys.includes(row.entryPath)) {
                    const target = historyToggle.visible ? historyToggle
                        : captureState.available ? startButton : recheckButton;
                    if (target.visible && target.enabled) target.forceActiveFocus(Qt.TabFocusReason);
                    break;
                }
            }
        }
        ListSync.syncKeyed(historyModel, "entryPath", keys, values);
    }
    onHistoryRowsChanged: if (historyReady) syncHistory()
    Component.onCompleted: {
        historyReady = true;
        syncHistory();
    }
    // The shell's shared minute clock (SystemClock); relative capture times
    // follow it without a timer of their own. Absent: absolute times only.
    property var clock: null
    readonly property var now: clock ? clock.date : null
    // Spoken countdown: changes only at the points countdownNotice() names.
    property string countdownNotice: ""
    // The shared failure survives closing/reopening this panel. Only the
    // same settings and (for an explicit output) the same screen can retry.
    readonly property bool canRetry: typeof captureState.canRetry === "function"
        && captureState.canRetry(captureState.mode, requestedDelay, captureState.includePointer, requestingOutput)
    function startCapture() {
        return captureState.startForOutput(captureState.mode, requestedDelay, captureState.includePointer, requestingOutput);
    }
    readonly property var requestedDelay: Format.captureDelay(delayField.text)
    function chooseDelay(seconds) {
        if (captureState.busy || captureState.opening || !Format.validCaptureDelay(seconds)) return;
        captureState.delaySeconds = seconds;
        delayField.text = String(seconds);
    }
    readonly property var selectedCapture: selectedPath === "" ? captureState.lastCapture
        : captureState.lookupCapture(selectedPath)
    onSelectedCaptureChanged: {
        resultNotice = "";
        clearMark();
    }
    onVisibleChanged: if (!visible) {
        clearMark();
        if (!captureProbe.running) recheckMessage = "";
        historyExpanded = false;
        selectedPath = "";
        resultNotice = "";
        if (delayField) delayField.text = String(captureState.delaySeconds);
    }
    Connections {
        target: panel.captureState
        function onDelaySecondsChanged() {
            // Keep a valid edit (including full-width digits) intact. A change
            // on another screen supersedes the local value.
            if (panel.requestedDelay !== panel.captureState.delaySeconds)
                delayField.text = String(panel.captureState.delaySeconds);
        }
        function onRemainingSecondsChanged() {
            const notice = History.countdownNotice(panel.captureState.remainingSeconds, panel.captureState.delaySeconds);
            if (notice !== "") panel.countdownNotice = notice;
        }
        function onPhaseChanged() {
            if (panel.captureState.phase !== "waiting") panel.countdownNotice = "";
            if (panel.captureState.phase !== "idle") panel.clearMark();
        }
        function onMarkPreviewFinished(owner, source, value) {
            if (!panel.visible || owner !== panel.markOwner
                    || !History.sameTarget(panel.captureState.recentCaptures, panel.selectedCapture, source)) return;
            if (value) panel.markPreview = value;
            else panel.clearMark();
        }
        function onMarkSaved(owner, source, value) {
            if (panel.visible && owner === panel.markOwner
                    && History.sameTarget(panel.captureState.recentCaptures, panel.selectedCapture, source)) {
                panel.selectedPath = value.path;
                panel.clearMark();
            }
        }
        function onForgetUndoAboutToDisappear() {
            if (panel.visible && (undoForgetButton.activeFocus || dismissUndoButton.activeFocus)) {
                const target = historyToggle.visible ? historyToggle
                    : panel.captureState.available ? startButton : recheckButton;
                if (target.enabled) target.forceActiveFocus(Qt.TabFocusReason);
            }
        }
        function onRecentCapturesChanged() {
            if (panel.captureState.recentCaptures.length === 0) {
                panel.selectedPath = "";
                panel.historyExpanded = false;
            }
        }
    }
    function historyLabel(file) {
        // Keep the distinguishing timestamp and suffix even in a narrow row.
        return file.replace(/^marshmallow-/, "").replace(/\.png$/, "");
    }
    // Up/Down move focus and the selection together, like a radio group.
    function stepHistory(from, delta) {
        const to = from + delta;
        const item = historyRepeater.itemAt(to);
        if (!item || !item.enabled || to >= captureState.recentCaptures.length) return;
        selectedPath = item.entryPath;
        item.forceActiveFocus(Qt.TabFocusReason);
    }
    function recheck() {
        if (captureProbe.running) return false;
        recheckMessage = "설치 확인 중…";
        const owner = stateModel;
        if (owner && typeof owner.refreshCapabilities === "function") owner.refreshCapabilities();
        else if (typeof captureState.refreshCapabilities === "function") captureState.refreshCapabilities();
        // The standalone session's daemon answers without Python; Plasma keeps the bridge.
        const command = captureState.daemon ? [captureState.daemon, "--capture", "capture-check"]
            : ["python3", "-B", Quickshell.shellPath("bridge.py"), "capture-check"];
        if (!captureProbe.start(command)) {
            recheckMessage = "확인을 시작하지 못했습니다. 다시 시도하세요.";
            return false;
        }
        return true;
    }
    BridgeProcess {
        id: captureProbe
        objectName: "captureRecheckProbe"
        timeoutMs: 10000
        onFinished: result => {
            const found = result.ok === true && result.value !== null && typeof result.value === "object"
                && result.value.capture === true;
            if (found) panel.captureState.available = true;
            panel.recheckMessage = found ? "캡처 도구를 찾았습니다."
                : result.ok === true ? "아직 찾지 못했습니다. 설치를 마친 뒤 다시 확인하세요."
                : "확인하지 못했습니다. 다시 시도하세요.";
        }
    }
    implicitHeight: Math.min(580, content.implicitHeight)

    component Caption: Text {
        Layout.fillWidth: true
        wrapMode: Text.Wrap
        textFormat: Text.PlainText
        color: panel.theme.secondary
        font.family: panel.theme.fontFamily
        font.pixelSize: panel.theme.typeScale.caption + 1
    }
    // Caveats stay folded; assistive technology still gets them from the button.
    component Details: ColumnLayout {
        id: details
        required property string name
        required property string body
        property string about: ""
        property bool open: false
        Layout.fillWidth: true
        spacing: 4
        TouchButton {
            objectName: details.name + "Toggle"
            theme: panel.theme
            plain: true
            text: details.open ? "자세히 닫기" : "자세히"
            label: details.about + " " + text
            Accessible.description: details.body
            Accessible.checkable: true
            Accessible.checked: details.open
            onClicked: details.open = !details.open
        }
        Caption {
            objectName: details.name
            visible: details.open
            text: details.body
        }
    }
    component Heading: Text {
        Layout.fillWidth: true
        textFormat: Text.PlainText
        color: panel.theme.ink
        font.family: panel.theme.fontFamily
        font.pixelSize: panel.theme.typeScale.body
        font.weight: Font.Bold
    }

    Flickable {
        id: scroller
        objectName: "captureScroller"
        anchors.fill: parent
        contentWidth: width
        contentHeight: content.implicitHeight
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        flickableDirection: Flickable.VerticalFlick
        ScrollIndicator.vertical: ScrollIndicator {}
        Connections {
            target: panel.Window.window
            function onActiveFocusItemChanged() {
                const focused = panel.Window.window.activeFocusItem;
                if (!focused) return;
                let ancestor = focused;
                while (ancestor && ancestor !== content) ancestor = ancestor.parent;
                if (!ancestor) return;
                const pos = focused.mapToItem(content, 0, 0);
                if (pos.y < scroller.contentY) scroller.contentY = Math.max(0, pos.y - 4);
                else if (pos.y + focused.height > scroller.contentY + scroller.height)
                    scroller.contentY = Math.min(Math.max(0, scroller.contentHeight - scroller.height),
                                                pos.y + focused.height - scroller.height + 4);
            }
        }
        ColumnLayout {
            id: content
            width: scroller.width
            spacing: 12
            Caption {
                objectName: "captureUnavailable"
                visible: !panel.captureState.available
                text: "캡처 도구 설치 후 ‘다시 확인’"
                color: panel.theme.ink
            }
            Details {
                visible: !panel.captureState.available
                name: "captureToolDetails"
                about: "캡처 도구"
                body: panel.captureState.portalMode ? "실행 중인 XDG Screenshot Portal(version 2 이상)과 PyGObject가 필요합니다."
                    : panel.captureState.standaloneMode ? "화면 캡처에는 grim과 slurp가 필요합니다."
                    : "화면 캡처에는 Spectacle이 필요합니다."
            }
            TouchButton {
                id: recheckButton
                objectName: "captureRecheck"
                theme: panel.theme
                Layout.fillWidth: true
                baseHeight: 50
                visible: !panel.captureState.available
                enabled: !captureProbe.running
                plain: true
                text: captureProbe.running ? "확인 중…" : "다시 확인"
                label: "캡처 도구 설치 다시 확인"
                onClicked: panel.recheck()
            }
            Caption {
                objectName: "captureRecheckStatus"
                visible: text !== ""
                text: panel.recheckMessage
                Accessible.role: Accessible.StaticText
                Accessible.name: text
            }
            Caption { text: "범위" }
            GridLayout {
                Layout.fillWidth: true
                columns: 2
                columnSpacing: 8
                rowSpacing: 8
                Repeater {
                    model: panel.captureState.portalMode ? [["portal", "시스템 캡처 창"]]
                        : [["full", "전체 화면"], ["current", panel.captureState.standaloneMode ? "이 화면" : "현재 화면"], ["region", "영역 선택"], ["window", "활성 창"]].filter(row => !panel.captureState.standaloneMode || row[0] !== "window")
                    TouchButton {
                        required property var modelData
                        objectName: "captureMode_" + modelData[0]
                        theme: panel.theme
                        text: modelData[1]
                        label: modelData[1] + " 캡처"
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        Layout.minimumWidth: 48
                        baseHeight: 50
                        accent: panel.captureState.mode === modelData[0]
                        enabled: !panel.captureState.busy && !panel.captureState.opening
                        Accessible.role: Accessible.RadioButton
                        Accessible.checkable: true
                        Accessible.checked: accent
                        onClicked: panel.captureState.mode = modelData[0]
                    }
                }
            }
            Caption {
                objectName: "captureOutputHint"
                visible: panel.captureState.standaloneMode === true && panel.captureState.mode === "current"
                text: {
                    const output = panel.captureState.busy && panel.captureState.captureOutput
                        ? panel.captureState.captureOutput : panel.requestingOutput;
                    return output ? "캡처할 화면: " + output : "화면을 확인할 수 없습니다.";
                }
            }
            Caption {
                objectName: "captureModeHint"
                visible: panel.captureState.mode === "region"
                text: "끌어서 선택 · Enter 확정 · Esc 취소"
            }
            Caption {
                visible: panel.captureState.portalMode === true
                text: "캡처 범위와 포인터는 시스템 창의 제공 옵션을 따릅니다."
            }
            Caption { text: "지연" }
            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                Repeater {
                    model: [[0, "바로"], [3, "3초"], [5, "5초"]]
                    TouchButton {
                        required property var modelData
                        objectName: "captureDelay_" + modelData[0]
                        theme: panel.theme
                        text: modelData[1]
                        label: modelData[0] ? modelData[1] + " 뒤 캡처" : "바로 캡처"
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        Layout.minimumWidth: 48
                        baseHeight: 50
                        accent: panel.requestedDelay === modelData[0]
                        enabled: !panel.captureState.busy && !panel.captureState.opening
                        Accessible.role: Accessible.RadioButton
                        Accessible.checkable: true
                        Accessible.checked: accent
                        onClicked: panel.chooseDelay(modelData[0])
                    }
                }
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                ToolField {
                    id: delayField
                    objectName: "captureCustomDelay"
                    theme: panel.theme
                    label: "캡처 지연 시간, 0~60초"
                    text: String(panel.captureState.delaySeconds)
                    placeholderText: "0~60"
                    inputMethodHints: Qt.ImhDigitsOnly
                    maximumLength: 16
                    Layout.minimumWidth: 48
                    enabled: !panel.captureState.busy && !panel.captureState.opening
                    // Commit a whole valid edit on Enter/focus loss, never
                    // broadcast an intermediate digit to the other screens.
                    onEditingFinished: {
                        if (panel.requestedDelay !== null && !inputMethodComposing)
                            panel.chooseDelay(panel.requestedDelay);
                    }
                }
                Caption { Layout.fillWidth: false; text: "초" }
            }
            Caption {
                objectName: "captureDelayError"
                visible: panel.requestedDelay === null
                text: "0~60 사이의 정수를 입력하세요. 0은 즉시 캡처합니다."
                color: panel.theme.berry
                Accessible.role: Accessible.AlertMessage
            }
            // A switch, so "off" is visible and not just a quiet label.
            Group {
                visible: !panel.captureState.portalMode
                theme: panel.theme
                ListRow {
                    objectName: "capturePointer"
                    theme: panel.theme
                    divider: false
                    toggle: true
                    text: "마우스 포인터 포함"
                    current: panel.captureState.includePointer
                    enabled: !panel.captureState.busy && !panel.captureState.opening
                    onClicked: panel.captureState.includePointer = !panel.captureState.includePointer
                }
            }
            TouchButton {
                id: startButton
                objectName: "captureStart"
                theme: panel.theme
                Layout.fillWidth: true
                baseHeight: 56
                symbol: "camera"
                text: panel.captureState.busy ? (panel.captureState.remainingSeconds > 0
                      ? panel.captureState.remainingSeconds + "초 뒤 캡처" : "캡처 중") : "캡처"
                label: panel.captureState.busy ? text : "캡처 시작"
                strong: true
                enabled: panel.captureState.available && !panel.captureState.busy && !panel.captureState.opening
                    && panel.requestedDelay !== null && !delayField.inputMethodComposing
                onClicked: panel.startCapture()
            }
            TouchButton {
                objectName: "captureCancel"
                theme: panel.theme
                Layout.fillWidth: true
                baseHeight: 50
                visible: panel.captureState.busy
                enabled: panel.captureState.phase !== "cancelling"
                text: "캡처 취소"
                onClicked: panel.captureState.cancel()
            }
            Caption {
                objectName: "captureCountdownNotice"
                visible: text !== "" && panel.captureState.phase === "waiting"
                text: panel.countdownNotice
                color: panel.theme.ink
                Accessible.role: Accessible.AlertMessage
                Accessible.name: text
            }
            Caption {
                objectName: "captureStatus"
                // The countdown notice replaces the frozen "N초 뒤에" status.
                visible: text !== "" && !(panel.captureState.phase === "waiting" && panel.countdownNotice !== "")
                text: panel.captureState.statusText
                Accessible.role: Accessible.StaticText
                Accessible.name: text
            }
            Caption {
                objectName: "captureError"
                visible: text !== ""
                text: panel.captureState.errorMessage
                color: panel.theme.berry
                Accessible.role: Accessible.AlertMessage
                Accessible.name: text
            }
            TouchButton {
                objectName: "captureRetry"
                theme: panel.theme
                Layout.fillWidth: true
                baseHeight: 50
                visible: panel.canRetry
                enabled: startButton.enabled
                symbol: "camera"
                text: "다시 시도"
                label: "같은 설정으로 다시 캡처"
                onClicked: panel.captureState.retryFailed(panel.captureState.mode, panel.requestedDelay,
                    panel.captureState.includePointer, panel.requestingOutput)
            }
            ColumnLayout {
                Layout.fillWidth: true
                visible: !!panel.captureState.forgetUndo
                spacing: 4
                Caption {
                    text: "제외한 기록은 30초 동안 되돌릴 수 있습니다. 파일은 변경하지 않았습니다."
                }
                TouchButton {
                    id: undoForgetButton
                    objectName: "captureUndoForget"
                    property var pressedSnapshot
                    theme: panel.theme
                    Layout.fillWidth: true
                    Layout.minimumWidth: 48
                    enabled: panel.captureState.canUndoForget
                    text: "기록 제외 되돌리기"
                    label: "제외한 캡처 기록 복원"
                    onPressed: pressedSnapshot = panel.captureState.forgetUndo
                    onCanceled: pressedSnapshot = undefined
                    onClicked: {
                        const expected = pressedSnapshot === undefined ? panel.captureState.forgetUndo : pressedSnapshot;
                        pressedSnapshot = undefined;
                        if (!expected || !panel.captureState.undoForget(expected)) return;
                        panel.historyExpanded = true;
                        panel.selectedPath = expected.path;
                        historyToggle.forceActiveFocus(Qt.TabFocusReason);
                    }
                }
                TouchButton {
                    id: dismissUndoButton
                    objectName: "captureDismissUndo"
                    theme: panel.theme
                    Layout.fillWidth: true
                    plain: true
                    text: "되돌리기 닫기"
                    label: "제외한 캡처 기록 복구 기회 지우기"
                    onClicked: {
                        const target = historyToggle.visible ? historyToggle
                            : panel.captureState.available ? startButton : recheckButton;
                        if (target.enabled) target.forceActiveFocus(Qt.TabFocusReason);
                        panel.captureState.discardForgetUndo();
                    }
                }
            }
            Caption {
                objectName: "captureHistoryEmpty"
                visible: panel.captureState.recentCaptures.length === 0
                text: "표시할 캡처 기록이 없습니다. 이 세션에서 캡처하면 최근 8개까지 여기에 모입니다."
            }
            Rectangle {
                Layout.fillWidth: true
                implicitHeight: recent.implicitHeight + 24
                radius: panel.theme.radius
                color: panel.theme.card
                visible: !!panel.captureState.lastCapture
                ColumnLayout {
                    id: recent
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.top: parent.top
                    anchors.margins: 12
                    spacing: 8
                    Heading { text: "최근 캡처" }
                    TouchButton {
                        id: historyToggle
                        objectName: "captureHistoryToggle"
                        theme: panel.theme
                        Layout.fillWidth: true
                        Layout.minimumWidth: 48
                        text: (panel.historyExpanded ? "목록 접기" : "목록 보기") + " · " + panel.captureState.recentCaptures.length + "개"
                        Accessible.description: "현재 세션에서 저장한 최근 캡처"
                        onClicked: panel.historyExpanded = !panel.historyExpanded
                    }
                    ColumnLayout {
                        Layout.fillWidth: true
                        visible: panel.historyExpanded
                        spacing: 4
                        Repeater {
                            id: historyRepeater
                            model: historyModel
                            TouchButton {
                                id: historyItem
                                required property string entryPath
                                required property string entryFile
                                required property int index
                                readonly property string age: History.relativeTime(entryFile, panel.now)
                                objectName: "captureHistory_" + index
                                theme: panel.theme
                                Layout.fillWidth: true
                                Layout.minimumWidth: 48
                                // Time first: an elided end only loses the file suffix.
                                text: (index + 1) + ". " + (age ? age + " · " : "") + panel.historyLabel(entryFile)
                                label: (age ? age + " 캡처, " : "") + entryPath
                                Accessible.description: "위아래 화살표로 이동, Enter로 열기"
                                Keys.onUpPressed: event => { event.accepted = true; panel.stepHistory(index, -1); }
                                Keys.onDownPressed: event => { event.accepted = true; panel.stepHistory(index, 1); }
                                // Space selects (button click); Enter opens the row's capture.
                                function openOnEnter(event) {
                                    if ((event.modifiers & ~Qt.KeypadModifier) !== Qt.NoModifier) { event.accepted = false; return; }
                                    event.accepted = true;
                                    if (event.isAutoRepeat || !enabled) return;
                                    if (!panel.captureState.lookupCapture(entryPath)) return;
                                    panel.selectedPath = entryPath;
                                    panel.captureState.openCapture("file", entryPath);
                                }
                                Keys.onReturnPressed: event => historyItem.openOnEnter(event)
                                Keys.onEnterPressed: event => historyItem.openOnEnter(event)
                                accent: !!panel.selectedCapture && panel.selectedCapture.path === entryPath
                                Accessible.role: Accessible.RadioButton
                                Accessible.checkable: true
                                Accessible.checked: accent
                                enabled: !panel.captureState.busy && !panel.captureState.opening
                                onClicked: if (panel.captureState.lookupCapture(entryPath)) panel.selectedPath = entryPath
                            }
                        }
                    }
                    TouchButton {
                        objectName: "captureLatest"
                        theme: panel.theme
                        Layout.fillWidth: true
                        visible: !!panel.captureState.lastCapture && panel.selectedPath !== ""
                            && panel.selectedPath !== panel.captureState.lastCapture.path
                        enabled: !panel.captureState.busy && !panel.captureState.opening
                        plain: true
                        text: "최신 캡처 보기"
                        label: "가장 최근에 저장한 캡처 선택"
                        onClicked: {
                            if (activeFocus) historyToggle.forceActiveFocus(Qt.TabFocusReason);
                            panel.selectedPath = "";
                        }
                    }
                    Caption {
                        objectName: "captureSelectedTime"
                        readonly property string age: panel.selectedCapture
                            ? History.relativeTime(panel.selectedCapture.file, panel.now) : ""
                        visible: age !== ""
                        text: age + " 촬영"
                        color: panel.theme.ink
                    }
                    Caption {
                        objectName: "captureSelectedName"
                        text: panel.selectedCapture ? panel.selectedCapture.file
                            : "선택한 캡처가 목록에서 사라졌습니다. 다시 선택하세요."
                        wrapMode: Text.WrapAnywhere
                    }
                    Caption {
                        visible: !!panel.selectedCapture
                        text: panel.selectedCapture ? panel.selectedCapture.folder : ""
                        wrapMode: Text.WrapAnywhere
                    }
                    GridLayout {
                        Layout.fillWidth: true
                        columns: recent.width >= 400 ? 4 : 2
                        columnSpacing: 8
                        rowSpacing: 8
                        Repeater {
                            model: [["image", "이미지 복사", "선택한 캡처 이미지 복사"],
                                    ["file", "열기", "선택한 캡처 열기"],
                                    ["folder", "폴더", "저장 폴더 열기"],
                                    ["copy", "경로 복사", "파일 경로 복사"]]
                            TouchButton {
                                required property var modelData
                                property var pressedTarget
                                objectName: "captureResult_" + modelData[0]
                                theme: panel.theme
                                text: modelData[1]
                                label: modelData[2]
                                strong: modelData[0] === "image"
                                Layout.fillWidth: true
                                Layout.preferredWidth: 1
                                Layout.minimumWidth: 48
                                baseHeight: 50
                                enabled: !!panel.selectedCapture && !panel.captureState.busy && !panel.captureState.opening
                                onPressed: pressedTarget = panel.resultTarget()
                                onCanceled: pressedTarget = undefined
                                onClicked: {
                                    const target = pressedTarget === undefined ? panel.resultTarget() : pressedTarget;
                                    pressedTarget = undefined;
                                    panel.applyResultAction(modelData[0],target);
                                }
                            }
                        }
                    }
                    ToolLabel {
                        theme: panel.theme
                        visible: !!panel.selectedCapture
                        text: "편집본 만들기 · 원본 유지"
                    }
                    GridLayout {
                        Layout.fillWidth: true
                        columns: recent.width >= 400 && panel.theme.typeScale.control <= 18 ? 3
                            : recent.width >= 240 && panel.theme.typeScale.control <= 18 ? 2 : 1
                        uniformCellWidths: true
                        Repeater {
                            model: [["rotate-left", "왼쪽 90°"], ["rotate-right", "오른쪽 90°"],
                                    ["crop-square", "정사각형 자르기"]]
                            TouchButton {
                                required property var modelData
                                property var pressedTarget
                                objectName: "captureEdit_" + modelData[0]
                                theme: panel.theme
                                Layout.fillWidth: true
                                visible: !!panel.selectedCapture
                                enabled: !!panel.selectedCapture && !panel.captureState.busy && !panel.captureState.opening
                                text: modelData[1]
                                label: "편집본 저장 · " + text
                                onPressed: pressedTarget = panel.resultTarget()
                                onCanceled: pressedTarget = undefined
                                onClicked: {
                                    const target = pressedTarget === undefined ? panel.resultTarget() : pressedTarget;
                                    pressedTarget = undefined;
                                    panel.applyResultAction(modelData[0], target);
                                }
                            }
                        }
                    }
                    TouchButton {
                        objectName: "captureMarkOpen"
                        theme: panel.theme
                        Layout.fillWidth: true
                        visible: !!panel.selectedCapture
                        enabled: !!panel.selectedCapture && !panel.captureState.busy && !panel.captureState.opening
                        text: panel.markOwner ? "영역 편집 닫기" : "가리기·강조"
                        property var pressedTarget
                        onPressed: pressedTarget = panel.resultTarget()
                        onCanceled: pressedTarget = undefined
                        onClicked: {
                            const target = pressedTarget === undefined ? panel.resultTarget() : pressedTarget;
                            pressedTarget = undefined;
                            if (panel.markOwner) panel.clearMark();
                            else panel.requestMark(target);
                        }
                    }
                    ColumnLayout {
                        Layout.fillWidth: true
                        visible: !!panel.markPreview
                        enabled: !panel.captureState.busy && !panel.captureState.opening
                        ToolLabel {
                            theme: panel.theme
                            text: "드래그하거나 원본 픽셀 좌표를 입력하세요."
                        }
                        ToolChoice {
                            theme: panel.theme
                            label: "영역 편집 방법"
                            model: [{id:"redact",label:"검정으로 가리기"},{id:"outline",label:"노란 테두리 강조"}]
                            currentIndex: panel.markKind === "redact" ? 0 : 1
                            onActivated: index => panel.markKind = index === 0 ? "redact" : "outline"
                        }
                        Item {
                            Layout.alignment: Qt.AlignHCenter
                            Layout.preferredWidth: panel.markPreview
                                ? Math.max(1, Math.min(320, recent.width - 16, 280 * panel.markPreview.width / panel.markPreview.height)) : 0
                            Layout.preferredHeight: panel.markPreview && width > 0
                                ? width * panel.markPreview.height / panel.markPreview.width : 0
                            clip: true
                            Image {
                                id: markImage
                                objectName: "captureMarkImage"
                                onWidthChanged: panel.cancelMarkDrag()
                                onHeightChanged: panel.cancelMarkDrag()
                                onStatusChanged: if (status !== Image.Ready) panel.cancelMarkDrag()
                                anchors.fill: parent
                                source: panel.markPreview ? "data:image/png;base64," + panel.markPreview.png : ""
                                cache: false
                                fillMode: Image.Stretch
                                sourceSize.width: 320
                                sourceSize.height: 320
                                Accessible.name: "선택한 캡처 미리보기"
                            }
                            Rectangle {
                                visible: !!panel.markedRect && panel.markPreviewReady
                                x: visible ? panel.markedRect.left / panel.markPreview.width * parent.width : 0
                                y: visible ? panel.markedRect.top / panel.markPreview.height * parent.height : 0
                                width: visible ? (panel.markedRect.right-panel.markedRect.left) / panel.markPreview.width * parent.width : 0
                                height: visible ? (panel.markedRect.bottom-panel.markedRect.top) / panel.markPreview.height * parent.height : 0
                                color: panel.markKind === "redact" ? "#000000" : "transparent"
                                border.color: panel.markKind === "redact" ? "#ffffff" : "#ffd500"
                                border.width: 2
                                Accessible.ignored: true
                            }
                            MouseArea {
                                id: markArea
                                objectName: "captureMarkDrag"
                                anchors.fill: parent
                                enabled: panel.markPreviewReady
                                preventStealing: true
                                onPressed: mouse => { if (!panel.beginMarkDrag(mouse.x,mouse.y)) mouse.accepted=false; }
                                onPositionChanged: mouse => { if (pressed) panel.moveMarkDrag(mouse.x,mouse.y); }
                                onReleased: mouse => panel.endMarkDrag(mouse.x,mouse.y)
                                onCanceled: panel.cancelMarkDrag()

                            }
                        }
                        ToolLabel {
                            theme: panel.theme
                            text: panel.markPreview ? panel.markPreview.width + " × " + panel.markPreview.height + " px" : ""
                        }
                        ToolLabel {
                            theme: panel.theme
                            visible: markImage.status === Image.Error
                            text: "미리보기를 표시하지 못했습니다. 영역 편집을 닫고 다시 여세요."
                        }
                        GridLayout {
                            Layout.fillWidth: true
                            columns: recent.width >= 240 ? 2 : 1
                            uniformCellWidths: true
                            ToolField {
                                id: markLeft
                                theme: panel.theme
                                objectName: "captureMarkLeft"
                                label: "왼쪽 픽셀"
                                placeholderText: label
                                maximumLength: 8
                                inputMethodHints: Qt.ImhDigitsOnly
                            }
                            ToolField {
                                id: markTop
                                theme: panel.theme
                                objectName: "captureMarkTop"
                                label: "위쪽 픽셀"
                                placeholderText: label
                                maximumLength: 8
                                inputMethodHints: Qt.ImhDigitsOnly
                            }
                            ToolField {
                                id: markRight
                                theme: panel.theme
                                objectName: "captureMarkRight"
                                label: "오른쪽 경계 (미포함)"
                                placeholderText: label
                                maximumLength: 8
                                inputMethodHints: Qt.ImhDigitsOnly
                            }
                            ToolField {
                                id: markBottom
                                theme: panel.theme
                                objectName: "captureMarkBottom"
                                label: "아래쪽 경계 (미포함)"
                                placeholderText: label
                                maximumLength: 8
                                inputMethodHints: Qt.ImhDigitsOnly
                            }
                        }
                        ToolLabel {
                            theme: panel.theme
                            text: panel.markKind === "redact"
                                ? "가린 편집본만 공유하세요. 원본과 다른 영역은 그대로 남습니다."
                                : "강조는 정보를 숨기지 않습니다."
                        }
                        TouchButton {
                            objectName: "captureMarkSave"
                            theme: panel.theme
                            Layout.fillWidth: true
                            enabled: !panel.markDrag && !panel.markContact && !!panel.markedRect && panel.markPreviewReady
                            text: "편집본 저장"
                            property var pressedOwner
                            property string pressedSelection: ""
                            onPressed: {
                                pressedOwner = panel.markOwner;
                                pressedSelection = panel.markKind + ":" + panel.markValues.join(",");
                            }
                            onCanceled: pressedOwner = undefined
                            onClicked: {
                                const same = pressedOwner === undefined || (pressedOwner === panel.markOwner
                                    && pressedSelection === panel.markKind + ":" + panel.markValues.join(","));
                                pressedOwner = undefined;
                                if (same) panel.saveMark();
                            }
                        }
                    }
                    TouchButton {
                        id: forgetButton
                        objectName: "captureForgetSelected"
                        property var pressedTarget
                        theme: panel.theme
                        Layout.fillWidth: true
                        visible: panel.historyExpanded
                        enabled: !!panel.selectedCapture && !panel.captureState.busy && !panel.captureState.opening
                        plain: true
                        text: "선택 기록 제외"
                        label: "선택한 캡처만 기록에서 제외, 파일은 유지"
                        onPressed: pressedTarget = panel.resultTarget()
                        onCanceled: pressedTarget = undefined
                        onClicked: {
                            const target = pressedTarget === undefined ? panel.resultTarget() : pressedTarget;
                            pressedTarget = undefined;
                            panel.applyResultAction("forget",target);
                        }
                    }
                    Caption {
                        visible: panel.resultNotice !== ""
                        text: panel.resultNotice
                        Accessible.role: Accessible.AlertMessage
                    }
                    TouchButton {
                        objectName: "captureClearHistory"
                        theme: panel.theme
                        Layout.fillWidth: true
                        visible: panel.historyExpanded
                        enabled: !panel.captureState.busy && !panel.captureState.opening
                        text: "캡처 기록 지우기"
                        label: "캡처 목록만 지우기, 파일은 유지"
                        onClicked: {
                            if (panel.captureState.clearRecent()) {
                                panel.selectedPath = "";
                                panel.historyExpanded = false;
                                const target = panel.captureState.available ? startButton : recheckButton;
                                if (target.enabled) target.forceActiveFocus(Qt.TabFocusReason);
                            }
                        }
                    }
                    Caption {
                        visible: panel.historyExpanded
                        text: "선택 기록 제외 또는 전체 기록 지우기는 목록만 바꿉니다. 저장한 파일은 남습니다."
                    }
                }
            }
        }
    }
}
