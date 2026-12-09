pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Quickshell
import "app-icons" as Artwork
import "icons/Fluent.js" as Fluent
import "LauncherLogic.js" as Logic
import "ListSync.js" as ListSync
import "standalone/StandaloneLogic.js" as Standalone

Item {
    id: page
    required property var stateModel
    readonly property var theme: stateModel.theme
    property bool snappingMotion: false
    property bool motionReady: false
    signal settleCards()
    MotionStyle {
        id: motion
        theme: page.theme
        channel: "sheet"
        onSignatureChanged: if (page.motionReady) page.finishMotion()
    }
    readonly property var layoutCapabilities: stateModel.standaloneWindowCapabilities || []
    readonly property bool canArrange: layoutCapabilities.some(cap => ["window-minimize","window-maximize","window-fullscreen","window-snap-left","window-snap-right","window-move-workspace","window-move-workspace-ref"].includes(cap))
    readonly property bool canActivateWindows: stateModel.standaloneMode !== true || layoutCapabilities.includes("window-focus")
    readonly property bool readOnlyList: stateModel.standaloneMode === true && layoutCapabilities.includes("window-list")
        && !canActivateWindows && !layoutCapabilities.includes("window-close") && !canArrange
    readonly property var selectedWindow: {
        const card = list.currentItem;
        if (!card) return null;
        const id = card.windowId;
        return (stateModel.windows || []).find(row => String(row.id) === id) || null;
    }
    readonly property var availableLayouts: Standalone.layoutActions(selectedWindow, layoutCapabilities)
    readonly property var workspacePreset: stateModel.standaloneMode === true
        && typeof stateModel.standaloneWorkspacePreset !== "undefined" ? stateModel.standaloneWorkspacePreset : null
    function captureLayoutTarget(verb) {
        if (stateModel.standaloneWindowBusy === true) return null;
        const target = Standalone.layoutTarget(selectedWindow, verb, layoutCapabilities);
        if (!target) return null;
        const monitor = stateModel.taskMonitor || null;
        return {target:target, monitor:monitor, epoch:monitor ? monitor.observedEpoch : 0};
    }
    function dispatchLayoutTarget(captured) {
        if (!captured || stateModel.standaloneWindowBusy === true) return false;
        const monitor = stateModel.taskMonitor || null;
        if (monitor !== captured.monitor || (monitor && monitor.observedEpoch !== captured.epoch)
                || !Standalone.layoutTargetMatches(captured.target, selectedWindow, layoutCapabilities)) {
            stateModel.actionMessage = qsTr("선택한 창이나 상태가 바뀌었습니다. 다시 선택하세요.");
            if (typeof stateModel.showNotice === "function") stateModel.showNotice(stateModel.actionMessage);
            return false;
        }
        stateModel.actionMessage = "";
        stateModel.runAction(captured.target.verb, captured.target.id);
        return true;
    }
    readonly property var workspaceRows: Standalone.orderedWorkspaces(stateModel.standaloneWorkspaces || [],
        stateModel.targetScreen ? String(stateModel.targetScreen.name) : "")
    readonly property bool hasWorkspaces: stateModel.standaloneMode === true
        && layoutCapabilities.includes("workspace-list") && workspaceRows.length > 0
    readonly property string currentOutput: stateModel.targetScreen ? String(stateModel.targetScreen.name) : ""
    readonly property var outputNames: stateModel.standaloneMode === true
        ? Standalone.windowOutputNames(stateModel.standaloneScreens || [], stateModel.windows || [], currentOutput) : []
    readonly property var outputOptions: [{id:"",label:qsTr("모든 화면")}].concat(
        outputNames.map(name => ({id:name,label:name === currentOutput ? qsTr("이 화면 · %1").arg(name) : name})))
    property string outputFilter: ""
    onOutputNamesChanged: {
        if (outputFilter && !outputNames.includes(outputFilter)) outputFilter = "";
        else if (motionReady) syncWindows();
    }
    onOutputFilterChanged: if (motionReady) syncWindows()
    function selectOutputFilter(id) {
        if (id === "" || outputNames.includes(id)) {
            autoFocusPending = false;
            outputFilter = id;
        }
    }
    property string workspaceFilter: ""
    readonly property var workspaceFilterOptions: [{id:"",label:qsTr("모든 작업 공간")}].concat(
        workspaceRows.map(row=>({id:row.id,label:(row.name || String(row.index)) + (row.output ? " · " + row.output : "")})))
    readonly property bool canFilterWorkspaces: hasWorkspaces
        && (!workspaceRows.some(row=>row.id.startsWith("marshmallow:"))
            || layoutCapabilities.includes("window-workspace-membership"))
    onCanFilterWorkspacesChanged: if (!canFilterWorkspaces) workspaceFilter = ""
    onWorkspaceRowsChanged: {
        if (workspaceFilter && (!workspaceRows.some(row=>row.id===workspaceFilter) || !canFilterWorkspaces)) workspaceFilter = "";
        else if (motionReady) syncWindows();
    }
    onHasWorkspacesChanged: if (!hasWorkspaces) workspaceFilter = ""
    onWorkspaceFilterChanged: if (motionReady) syncWindows()
    function selectWorkspaceFilter(id) {
        if (id === "" || (canFilterWorkspaces && workspaceRows.some(row=>row.id===id))) workspaceFilter = id;
    }
    function focusWorkspace(id) {
        if (stateModel.standaloneWindowBusy === true || !Standalone.canFocusWorkspace(workspaceRows,id,layoutCapabilities)) return;
        stateModel.runAction("focus-workspace",id);
    }
    readonly property bool canUndoWorkspaceMove: stateModel.standaloneMode === true
        && stateModel.workspaceUndoAvailable === true
    readonly property bool canMoveWorkspace: stateModel.standaloneMode === true && layoutCapabilities.includes("window-move-workspace")
    readonly property bool canMoveWorkspaceRef: stateModel.standaloneMode === true
        && layoutCapabilities.includes("window-move-workspace-ref") && workspaceRows.length > 0
    readonly property var workspaceDestinations: Standalone.workspaceDestinationRows(
        selectedWindow,workspaceRows,layoutCapabilities)
    readonly property int outputMoveEpoch: Number(stateModel.standaloneWindowSessionEpoch || 0)
    readonly property var outputMoveChoices: stateModel.standaloneMode === true
        ? Standalone.outputMoveChoices(selectedWindow,workspaceRows,stateModel.standaloneScreens || [],layoutCapabilities,outputMoveEpoch) : []
    property var chosenOutputMove: null
    readonly property bool outputMoveValid: Standalone.validOutputMove(selectedWindow,chosenOutputMove,
        workspaceRows,stateModel.standaloneScreens || [],layoutCapabilities,outputMoveEpoch)
    onOutputMoveChoicesChanged: {
        if (!Standalone.validOutputMove(selectedWindow,chosenOutputMove,workspaceRows,
                stateModel.standaloneScreens || [],layoutCapabilities,outputMoveEpoch)) chosenOutputMove=null;
    }
    property string chosenWorkspaceRef: ""
    readonly property string workspaceSelection: selectedWindow
        ? JSON.stringify([selectedWindow.id,selectedWindow.appId,selectedWindow.workspaceRef||null,
            selectedWindow.workspace||null,outputMoveEpoch]) : ""
    onWorkspaceSelectionChanged: {
        if (workspaceField) workspaceField.text = "";
        chosenWorkspaceRef = "";
        chosenOutputMove = null;
    }
    onWorkspaceDestinationsChanged: if (!workspaceDestinations.some(row=>row.id===chosenWorkspaceRef)) chosenWorkspaceRef = ""
    function captureWorkspaceMove(kind) {
        if (stateModel.standaloneMode!==true || stateModel.standaloneWindowBusy===true) return null;
        const target=kind==="move-output" ? chosenOutputMove
            : kind==="move-workspace-ref" ? chosenWorkspaceRef
            : workspaceField ? Standalone.workspaceTarget(workspaceField.text) : null;
        return Standalone.workspaceMoveIntent(kind,selectedWindow,target,workspaceRows,
            stateModel.standaloneScreens||[],layoutCapabilities,outputMoveEpoch);
    }
    function dispatchWorkspaceMove(intent) {
        if (!intent || !Standalone.sameWorkspaceMove(intent,captureWorkspaceMove(intent.verb))) return false;
        if (stateModel.runAction(intent.verb,intent.argument)!==true) return false;
        if (intent.verb==="move-output") chosenOutputMove=null;
        else if (intent.verb==="move-workspace-ref") chosenWorkspaceRef="";
        else if (workspaceField) workspaceField.text="";
        return true;
    }
    // Explicit keyboard submission uses the current intent; pointer and
    // button keyboard activation use the captured press below.
    function moveSelectedOutput() { return dispatchWorkspaceMove(captureWorkspaceMove("move-output")); }
    function moveToExistingWorkspace() { return dispatchWorkspaceMove(captureWorkspaceMove("move-workspace-ref")); }
    function moveSelectedWorkspace() { return dispatchWorkspaceMove(captureWorkspaceMove("move-workspace")); }
    property bool choosingPair: false
    readonly property bool operationBusy: !!(choosingPair && pairPanel.item && pairPanel.item.busy)
    readonly property real slideDistance: motion.spatial ? Math.min(width / 5, motion.travel * 4) : 0
    property real slide: choosingPair ? 1 : 0
    property real pairFade: choosingPair ? 1 : 0
    readonly property real boundedPairFade: Math.max(0, Math.min(1, pairFade))
    function finishMotion() {
        snappingMotion = true;
        filterBar.reveal = Qt.binding(() => page.filterShown ? 1 : 0);
        filterBar.effectProgress = Qt.binding(() => page.filterShown ? 1 : 0);
        slide = Qt.binding(() => page.choosingPair ? 1 : 0);
        pairFade = Qt.binding(() => page.choosingPair ? 1 : 0);
        snappingMotion = false;
        settleCards();
    }
    function releasePairPanel() {
        if (!choosingPair && slide === 0 && pairFade === 0 && pairPanel)
            pairPanel.source = "";
    }
    onSlideChanged: releasePairPanel()
    onPairFadeChanged: releasePairPanel()
    onVisibleChanged: if (motionReady && !visible) finishMotion()
    onWidthChanged: if (motionReady) finishMotion()
    onChoosingPairChanged: {
        settleCards();
        Qt.callLater(releasePairPanel);
    }
    clip: true
    // Tall enough for the open windows, and a fixed working height while pairing.
    // While a filter narrows the list the sheet keeps the height it had, so
    // typing never makes it jump.
    implicitHeight: choosingPair || slide !== 0 || pairFade !== 0 ? 500
                  : Math.max(168, Math.min(420, narrowing ? heldListHeight : list.contentHeight))
                    + (actions.visible ? actions.implicitHeight : 0) + (layoutBar.visible ? layoutBar.implicitHeight + 10 : 0)
                    + (readOnlyHint.visible ? readOnlyHint.implicitHeight + 10 : 0) + filterHeader.implicitHeight + 10
                    + (workspaceStrip.visible ? workspaceStrip.implicitHeight + 10 : 0)
                    + (presetBar.visible ? presetBar.implicitHeight + 10 : 0)
                    + (outputStrip.visible ? outputStrip.implicitHeight + 10 : 0)
                    + (extraFilterStrip.visible ? extraFilterStrip.implicitHeight + 10 : 0)
    Behavior on slide {
        id: pairSlideBehavior
        enabled: page.slideDistance > 0 && !page.snappingMotion
        NumberAnimation {
            id: pairSlideMotion
            duration: motion.duration(pairSlideBehavior.targetValue > 0 ? "enter" : "exit")
            easing.type: motion.easing(pairSlideBehavior.targetValue > 0 ? "enter" : "exit")
            easing.bezierCurve: motion.bezierCurve(pairSlideBehavior.targetValue > 0 ? "enter" : "exit")
            easing.overshoot: motion.overshoot
        }
    }
    Behavior on pairFade {
        enabled: motion.fade && !page.snappingMotion
        NumberAnimation {
            duration: motion.duration("fade")
            easing.type: motion.easing("fade")
            easing.bezierCurve: motion.bezierCurve("fade")
        }
    }

    // Resolve identity before filtering so a remaining sibling cannot
    // become the current window just because its sibling is hidden.
    readonly property string currentWindowId: Standalone.currentWindowId(stateModel.windows || [],
        stateModel.focusReturnKey || "", stateModel.activeAppId || "")
    // Opening the sheet puts the keyboard on the first window that is not the
    // current one, so Enter switches back like Alt+Tab. It happens once, and
    // never after the user has moved the focus themselves.
    property bool autoFocusPending: true
    // Whether the focused card shows its ring, so the card that takes over after
    // a close looks the same.
    property bool focusShown: false
    function isCurrent(row) { return currentWindowId !== "" && row.windowId === currentWindowId; }
    function cardAt(index) { return index >= 0 && index < list.count ? list.itemAtIndex(index) : null; }
    function focusCard(index, reason) {
        if (list.count === 0) return false;
        const next = Math.max(0, Math.min(list.count - 1, index));
        list.currentIndex = next;
        list.positionViewAtIndex(next, GridView.Contain);
        // A card added a moment ago is created by the next layout pass.
        list.forceLayout();
        const card = cardAt(next);
        if (card) card.focusRow(reason);
        return !!card;
    }
    function autoFocus() {
        if (!autoFocusPending || choosingPair || !visible || list.count === 0) return;
        let target = 0;
        while (target < windowModel.count && isCurrent(windowModel.get(target))) target++;
        if (focusCard(target < list.count ? target : 0, Qt.OtherFocusReason)) autoFocusPending = false;
    }
    function canCloseWindow(windowId) {
        if (stateModel.standaloneMode !== true) return true;
        const target = (stateModel.windows || []).find(row => String(row.id) === windowId);
        return Standalone.canWindowAction(target, "close", layoutCapabilities);
    }
    function closeWindow(windowId) { if (canCloseWindow(windowId)) stateModel.runAction("close", windowId); }
    function activateWindow(windowId) {
        if (!canActivateWindows) return;
        stateModel.runAction("activate", windowId);
    }

    // Type to filter. Nothing shows until a letter is typed; then a small pill
    // at the top holds the text. Esc clears it before it closes the sheet.
    // Without a keyboard, the search button opens the same pill.
    property string filterText: ""
    readonly property bool filtering: filterText !== ""
    property bool filterOpen: false
    property string windowAppFilter: ""
    property string windowStateFilter: ""
    readonly property bool extraFiltering: windowAppFilter !== "" || windowStateFilter !== ""
    readonly property bool narrowing: filtering || extraFiltering
    readonly property bool filterShown: narrowing || filterOpen
    readonly property var appGroups: Standalone.windowAppGroups(stateModel.windows || [], windowAppFilter)
    readonly property var appFilterOptions: [{id:"",label:qsTr("모든 앱")}].concat(
        appGroups.map(group => ({id:group.id,label:qsTr("%1 · %2개").arg(group.id).arg(group.count)})))
    readonly property var stateFilterOptions: [
        {id:"",label:qsTr("모든 창 상태")},
        {id:"minimized",label:qsTr("최소화된 창")},
        {id:"not-minimized",label:qsTr("최소화 안 됨")},
        {id:"unknown",label:qsTr("상태 미확인")}
    ]
    readonly property bool showAppFilter: stateModel.standaloneMode === true
        && (windowAppFilter !== "" || appGroups.length > 1
            || (appGroups.length === 1 && (stateModel.windows || []).some(row => !row.appId)))
    readonly property bool showStateFilter: stateModel.standaloneMode === true
        && (windowStateFilter !== "" || Standalone.windowHasMinimizedState(stateModel.windows || []))
    onWindowAppFilterChanged: if (motionReady) syncWindows()
    onWindowStateFilterChanged: if (motionReady) syncWindows()
    function selectWindowAppFilter(id) {
        if (showAppFilter && appFilterOptions.some(option => option.id === id)) {
            autoFocusPending = false;
            windowAppFilter = id;
        }
    }
    function selectWindowStateFilter(id) {
        if (showStateFilter && stateFilterOptions.some(option => option.id === id)) {
            autoFocusPending = false;
            windowStateFilter = id;
        }
    }
    property real heldListHeight: 0
    function matchesFilter(row) { return Logic.matchesWindow(row, filterText); }
    onNarrowingChanged: if (narrowing) heldListHeight = list.contentHeight
    onFilterTextChanged: {
        if (filterField.text !== filterText) filterField.text = filterText;
        syncWindows();
        // The first match is what Enter opens.
        if (filtering && list.count > 0) list.currentIndex = 0;
        if (!filterShown && filterField.activeFocus) Qt.callLater(() => focusCard(list.currentIndex, Qt.OtherFocusReason));
    }
    function openFilter() {
        autoFocusPending = false;
        filterOpen = true;
        filterField.forceActiveFocus(Qt.OtherFocusReason);
        filterField.cursorPosition = filterField.text.length;
        Qt.inputMethod.show();
    }
    // The clear button empties the text but keeps the pill and its keyboard.
    function clearFilterText() {
        filterOpen = true;
        filterText = "";
        filterField.forceActiveFocus(Qt.OtherFocusReason);
    }
    function typeFilter(text) {
        autoFocusPending = false;
        // The field takes the keyboard first, so the input method composes
        // Hangul from the next key on and no card holds focus as rows go.
        filterField.forceActiveFocus(Qt.OtherFocusReason);
        filterText = filterText + text;
        filterField.cursorPosition = filterField.text.length;
    }
    function clearFilter() {
        if (!filterShown) return false;
        const fromField = filterField.activeFocus || filterToggle.activeFocus || filterClear.activeFocus
            || appChoice.activeFocus || stateChoice.activeFocus;
        filterOpen = false;
        filterText = "";
        windowAppFilter = "";
        windowStateFilter = "";
        if (fromField && !focusCard(list.currentIndex, Qt.OtherFocusReason))
            filterToggle.forceActiveFocus(Qt.OtherFocusReason);
        return true;
    }
    function activateCurrent() {
        if (list.currentIndex < 0 || list.currentIndex >= windowModel.count) return;
        activateWindow(windowModel.get(list.currentIndex).windowId);
    }
    // Back from 두 창 나란히 to the open windows, unless its operation is running.
    function leavePairing() {
        if (!choosingPair || operationBusy) return false;
        choosingPair = false;
        pairEntry.forceActiveFocus(Qt.BacktabFocusReason);
        return true;
    }
    Keys.onPressed: event => {
        if (choosingPair) {
            // A busy operation leaves Esc to the sheet, which explains the wait.
            if (event.key === Qt.Key_Escape && leavePairing()) event.accepted = true;
            return;
        }
        if ((filterField.activeFocus && filterField.inputMethodComposing) || presetNameField.activeFocus) return;
        const command = event.modifiers & (Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier);
        if (event.key === Qt.Key_Escape) {
            if (clearFilter()) event.accepted = true;
            else if (workspaceFilter) { workspaceFilter = ""; event.accepted = true; }
            else if (outputFilter) { selectOutputFilter(""); event.accepted = true; }
        } else if (event.key === Qt.Key_Backspace && !command) {
            if (filtering) {
                filterText = filterText.slice(0, -1);
                event.accepted = true;
            }
        } else if (!command && event.text.length > 0 && !/[\u0000-\u001f\u007f]/.test(event.text)
                   && (filtering || event.text.trim() !== "")) {
            typeFilter(event.text);
            event.accepted = true;
        }
    }

    // Update rows in place. Replacing the whole model would reset scrolling and focus
    // whenever one caption changes.
    ListModel { id: windowModel }
    function syncWindows() {
        const scoped = Standalone.windowOutputFilterRows(
            Standalone.workspaceFilterRows(stateModel.windows || [],workspaceFilter), outputFilter, outputNames);
        const rows = Standalone.windowAppStateFilterRows(scoped, windowAppFilter, windowStateFilter)
            .filter(row => matchesFilter(row));
        const selectedId = list.currentIndex >= 0 && list.currentIndex < windowModel.count
            ? windowModel.get(list.currentIndex).windowId : "";
        const selectedCard = cardAt(list.currentIndex);
        const keyboardControl = selectedCard ? selectedCard.keyboardControl : null;
        const keys = [];
        const values = Object.create(null);
        // One snapshot-local index for a large batch, no retained topology.
        const labels = rows.length >= 4 && workspaceRows.length >= 16
            ? Standalone.workspaceLabels(workspaceRows) : null;
        for (const item of rows) {
            const id = String(item.id);
            if (Object.prototype.hasOwnProperty.call(values, id)) continue;
            keys.push(id);
            values[id] = {caption: String(item.title || ""),
                iconName: String(item.icon || ""), appId: String(item.appId || ""),
                minimized: item.minimized === true, workspaceName: labels ? Standalone.indexedWorkspaceLabel(item,labels) : Standalone.workspaceLabel(item,workspaceRows),
                outputName: Standalone.windowOutputName(item,outputNames)};
        }
        let lostFocusAt = -1;
        const wanted = new Set(keys);
        for (let i = windowModel.count - 1; i >= 0; --i) {
            if (wanted.has(windowModel.get(i).windowId)) continue;
            const card = cardAt(i);
            if (card && card.hasKeyboard) lostFocusAt = i;
        }
        // The shared keyed patch minimizes moves and writes only changed roles.
        // A surviving selection belongs to its window, not its old grid index.
        ListSync.syncKeyed(windowModel, "windowId", keys, values);
        const selectedIndex = selectedId ? keys.indexOf(selectedId) : -1;
        if (selectedIndex >= 0) {
            if (list.currentIndex !== selectedIndex) list.currentIndex = selectedIndex;
            // GridView can temporarily move focus to its own item during an
            // index change. Restore the exact control from the surviving card.
            if (keyboardControl) Qt.callLater(() => {
                if (page.visible && list.activeFocus && list.currentIndex >= 0
                        && cardAt(list.currentIndex) === selectedCard && !keyboardControl.activeFocus)
                    keyboardControl.forceActiveFocus(Qt.TabFocusReason);
            });
        }
        // The focused window closed: the keyboard moves to the one that took its place.
        if (lostFocusAt >= 0 && windowModel.count > 0) {
            const reason = focusShown ? Qt.TabFocusReason : Qt.OtherFocusReason;
            Qt.callLater(() => { if (!filterField.activeFocus) focusCard(lostFocusAt, reason); });
        }
        Qt.callLater(autoFocus);
    }
    Connections {
        target: page.stateModel
        function onWindowsChanged() { page.syncWindows(); }
    }
    Component.onCompleted: {
        motionReady = true;
        syncWindows();
        if (stateModel.pairingRequested === true) {
            stateModel.pairingRequested = false;
            openPairing();
        }
    }

    function openPairing() {
        if (stateModel.pairingVerified !== true || choosingPair) return;
        choosingPair = true;
        if (pairPanel.item) {
            pairPanel.item.refresh();
            back.forceActiveFocus(Qt.TabFocusReason);
            return;
        }
        pairPanel.setSource(Qt.resolvedUrl("PairingPanel.qml"), {
            theme: theme,
            capability: true,
            // The panel lists the windows of the screen it is shown on.
            outputName: page.stateModel.targetScreen ? String(page.stateModel.targetScreen.name) : ""
        });
    }

    ColumnLayout {
        objectName: "windowListScene"
        anchors.fill: parent
        spacing: 10
        // With fades disabled, show only the incoming scene. Two opaque
        // layouts must not overlap while their spatial movement completes.
        visible: !page.choosingPair || (motion.fade && page.pairFade < 1)
        enabled: !page.choosingPair
        opacity: motion.fade ? 1 - page.boundedPairFade * (1 - motion.exitOpacity) : 1
        transform: Translate { x: -page.slideDistance * page.slide }
        ColumnLayout {
            id: workspaceStrip
            objectName: "windowWorkspaceStrip"
            visible: page.hasWorkspaces
            Layout.fillWidth: true
            spacing: 4
            RowLayout {
                Layout.fillWidth: true
                Text {
                    text: qsTr("작업 공간")
                    font.family: page.theme.fontFamily
                    font.pixelSize: 13
                    color: page.theme.secondary
                }
                Item { Layout.fillWidth: true }
                ComboBox {
                    id: workspaceFilterControl
                    objectName: "windowWorkspaceFilter"
                    visible: page.canFilterWorkspaces
                    Layout.maximumWidth: 240
                    model: page.workspaceFilterOptions
                    textRole: "label"
                    valueRole: "id"
                    currentIndex: Math.max(0,page.workspaceFilterOptions.findIndex(row=>row.id===page.workspaceFilter))
                    Accessible.name: qsTr("보여 줄 작업 공간 고르기")
                    onActivated: index => page.selectWorkspaceFilter(page.workspaceFilterOptions[index].id)
                }
            }
            ListView {
                id: workspaceList
                objectName: "windowWorkspaceList"
                Layout.fillWidth: true
                Layout.preferredHeight: 58
                orientation: ListView.Horizontal
                spacing: 6
                clip: true
                boundsBehavior: Flickable.StopAtBounds
                model: page.workspaceRows
                delegate: TouchButton {
                    required property var modelData
                    objectName: "workspaceFocus-" + modelData.id
                    theme: page.theme
                    width: 116
                    height: 54
                    text: (modelData.focused ? "● " : modelData.active ? "◉ " : "") + (modelData.name || String(modelData.index))
                        + (modelData.output ? " · " + modelData.output : "")
                    Accessible.name: qsTr("작업 공간 %1").arg(modelData.name || modelData.index)
                    Accessible.description: modelData.focused ? qsTr("현재 작업 공간") : modelData.active ? qsTr("다른 화면에서 보고 있는 작업 공간") : qsTr("작업 공간 전환")
                    enabled: page.stateModel.standaloneWindowBusy !== true
                        && Standalone.canFocusWorkspace(page.workspaceRows,modelData.id,page.layoutCapabilities)
                    plain: true
                    onClicked: page.focusWorkspace(modelData.id)
                }
            }
            TouchButton {
                id: undoWorkspaceButton
                objectName: "windowWorkspaceUndo"
                theme: page.theme
                Layout.fillWidth: true
                visible: page.canUndoWorkspaceMove
                enabled: visible && page.stateModel.standaloneWindowBusy !== true
                text: qsTr("이동 되돌리기")
                symbol: "back"
                label: qsTr("%1 창을 작업 공간 %2로 되돌리기").arg(page.stateModel.workspaceUndoWindow || "").arg(page.stateModel.workspaceUndoLabel || "")
                Accessible.description: label
                onClicked: if (enabled) {
                    // Keep focus on the sheet when the single-use action disappears.
                    const index = list.currentIndex;
                    if (page.stateModel.runAction("undo-workspace-move", "") === true) {
                        if (index >= 0) page.focusCard(index, Qt.TabFocusReason);
                        else workspaceFilterControl.forceActiveFocus(Qt.TabFocusReason);
                    }
                }
            }
            Text {
                Layout.fillWidth: true
                visible: undoWorkspaceButton.visible
                text: visible ? qsTr("%1 · 원래 작업 공간 %2").arg(page.stateModel.workspaceUndoWindow || "").arg(page.stateModel.workspaceUndoLabel || "") : ""
                textFormat: Text.PlainText
                elide: Text.ElideRight
                color: page.theme.secondary
                font.family: page.theme.fontFamily
                font.pixelSize: page.theme.typeScale.caption
            }
        }
        RowLayout {
            id: outputStrip
            objectName: "windowOutputStrip"
            visible: page.outputNames.length > 1
            Layout.fillWidth: true
            spacing: 8
            Text {
                text: qsTr("화면")
                font.family: page.theme.fontFamily
                font.pixelSize: page.theme.typeScale.caption
                color: page.theme.secondary
            }
            ComboBox {
                objectName: "windowOutputFilter"
                Layout.fillWidth: true
                Layout.minimumHeight: 48
                Layout.preferredHeight: 48
                model: page.outputOptions
                textRole: "label"
                valueRole: "id"
                currentIndex: Math.max(0,page.outputOptions.findIndex(row=>row.id===page.outputFilter))
                Accessible.name: qsTr("보여 줄 화면 고르기")
                onActivated: index => page.selectOutputFilter(page.outputOptions[index].id)
            }
        }
        RowLayout {
            id: filterHeader
            objectName: "windowFilterHeader"
            Layout.fillWidth: true
            spacing: 8
            Item {
                id: filterBar
                objectName: "windowFilter"
                property real reveal: page.filterShown ? 1 : 0
                property real effectProgress: page.filterShown ? 1 : 0
                // The pill grows from 0.94 while sliding down, on the recipe's
                // spring; without spatial motion it holds its place and fades.
                readonly property bool popping: motion.spatial
                readonly property string role: !popping ? "fade" : page.filterShown ? "enter" : "exit"
                readonly property real shownAmount: Math.max(0, Math.min(1, reveal))
                Behavior on reveal {
                    enabled: (motion.fade || filterBar.popping) && !page.snappingMotion
                    NumberAnimation {
                        duration: motion.duration(filterBar.role)
                        easing.type: motion.easing(filterBar.role)
                        easing.bezierCurve: motion.bezierCurve(filterBar.role)
                    }
                }
                Behavior on effectProgress {
                    enabled: motion.fade && !page.snappingMotion
                    NumberAnimation {
                        duration: motion.duration("fade")
                        easing.bezierCurve: motion.fadeCurve(page.filterShown)
                    }
                }
                visible: page.filterShown || reveal > 0 || (motion.fade && effectProgress > 0)
                clip: true
                Layout.fillWidth: true
                // The pill opens downward from the sheet's title, pushing the grid.
                Layout.preferredHeight: Math.round(48 * (popping ? shownAmount : page.filterShown || reveal > 0 ? 1 : 0))
                Layout.alignment: Qt.AlignTop
                Rectangle {
                    id: pill
                    anchors.horizontalCenter: parent.horizontalCenter
                    y: filterBar.popping ? -8 * (1 - filterBar.reveal) : 0
                    scale: filterBar.popping ? 0.94 + 0.06 * filterBar.reveal : 1
                    width: Math.min(parent.width, Math.max(200, filterRow.implicitWidth + filterRow.anchors.leftMargin + filterRow.anchors.rightMargin))
                    height: 48
                    radius: 24
                    opacity: motion.fade ? filterBar.effectProgress : filterBar.reveal > 0 ? 1 : 0
                    color: page.theme.card
                    border.width: filterField.activeFocus ? 2 : 1
                    border.color: filterField.activeFocus ? page.theme.berry : page.theme.tint
                    RowLayout {
                        id: filterRow
                        anchors.fill: parent
                        anchors.leftMargin: 16
                        anchors.rightMargin: filterClear.visible ? 0 : 16
                        spacing: 8
                        ShellGlyph {
                            theme: page.theme
                            tone: page.theme.secondary
                            source: Fluent.urlFor("search")
                            Layout.preferredWidth: 16
                            Layout.preferredHeight: 16
                        }
                        TextInput {
                            id: filterField
                            objectName: "windowFilterField"
                            Layout.fillWidth: true
                            Layout.preferredWidth: Math.max(40, contentWidth + 2)
                            clip: true
                            color: page.theme.ink
                            selectionColor: page.theme.tint
                            selectedTextColor: page.theme.ink
                            font.family: page.theme.fontFamily
                            font.variableAxes: page.theme.fontAxes(Font.Normal)
                            font.pixelSize: page.theme.typeScale.control
                            activeFocusOnTab: page.filterShown || activeFocus
                            Accessible.role: Accessible.EditableText
                            Accessible.name: "창 찾기"
                            Accessible.description: "Enter로 맨 앞 창으로 전환, Esc로 지우기"
                            onTextChanged: if (page.filterText !== text) page.filterText = text
                            function activateMatch(event) {
                                if (inputMethodComposing) { event.accepted = false; return; }
                                page.activateCurrent();
                            }
                            function focusMatch(event) {
                                if (inputMethodComposing) { event.accepted = false; return; }
                                page.focusCard(list.currentIndex, Qt.TabFocusReason);
                            }
                            Keys.onReturnPressed: event => activateMatch(event)
                            Keys.onEnterPressed: event => activateMatch(event)
                            Keys.onDownPressed: event => focusMatch(event)
                            Keys.onUpPressed: event => focusMatch(event)
                        }
                        Text {
                            objectName: "windowFilterCount"
                            text: list.count + "개"
                            textFormat: Text.PlainText
                            color: page.theme.secondary
                            font.family: page.theme.fontFamily
                            font.variableAxes: page.theme.fontAxes(Font.Normal)
                            font.pixelSize: page.theme.typeScale.caption
                            Accessible.ignored: true
                        }
                        TouchButton {
                            id: filterClear
                            objectName: "windowFilterClear"
                            visible: page.filtering
                            theme: page.theme
                            Layout.preferredWidth: 48
                            Layout.preferredHeight: 48
                            curve: 24
                            plain: true
                            iconSize: 16
                            symbol: "window-close"
                            label: qsTr("찾는 말 지우기")
                            onClicked: page.clearFilterText()
                        }
                    }
                }
            }
            // Touch screens have no letters to type: this opens the same filter.
            TouchButton {
                id: filterToggle
                objectName: "windowFilterToggle"
                theme: page.theme
                Layout.preferredWidth: 48
                Layout.preferredHeight: 48
                Layout.alignment: Qt.AlignTop | Qt.AlignRight
                curve: 24
                plain: !page.filterShown
                accent: page.filterShown
                iconSize: 20
                symbol: "search"
                label: page.filterShown ? qsTr("창 찾기 닫기") : qsTr("창 찾기")
                Accessible.description: page.filterShown ? qsTr("검색어와 앱·창 상태 필터를 지웁니다.")
                    : qsTr("이름으로 창을 찾습니다. 키보드로 바로 입력해도 됩니다.")
                onClicked: page.filterShown ? page.clearFilter() : page.openFilter()
            }
        }
        GridLayout {
            id: extraFilterStrip
            objectName: "windowExtraFilters"
            visible: page.filterShown && (page.showAppFilter || page.showStateFilter)
            Layout.fillWidth: true
            columns: width >= 440 && page.theme.typeScale.control <= 18 ? 2 : 1
            columnSpacing: 6
            rowSpacing: 6
            ToolChoice {
                id: appChoice
                objectName: "windowAppFilter"
                theme: page.theme
                label: qsTr("앱으로 창 필터링 · 전체 창 개수")
                visible: page.showAppFilter
                Layout.minimumWidth: 48
                Layout.preferredWidth: 1
                model: page.appFilterOptions
                currentIndex: page.appFilterOptions.findIndex(option => option.id === page.windowAppFilter)
                onModelChanged: currentIndex = Qt.binding(() => page.appFilterOptions.findIndex(option => option.id === page.windowAppFilter))
                onActivated: index => {
                    if (index >= 0 && index < page.appFilterOptions.length)
                        page.selectWindowAppFilter(page.appFilterOptions[index].id);
                    currentIndex = Qt.binding(() => page.appFilterOptions.findIndex(option => option.id === page.windowAppFilter));
                }
            }
            ToolChoice {
                id: stateChoice
                objectName: "windowStateFilter"
                theme: page.theme
                label: qsTr("최소화 상태로 창 필터링")
                visible: page.showStateFilter
                Layout.minimumWidth: 48
                Layout.preferredWidth: 1
                model: page.stateFilterOptions
                currentIndex: page.stateFilterOptions.findIndex(option => option.id === page.windowStateFilter)
                onActivated: index => {
                    if (index >= 0 && index < page.stateFilterOptions.length)
                        page.selectWindowStateFilter(page.stateFilterOptions[index].id);
                    currentIndex = Qt.binding(() => page.stateFilterOptions.findIndex(option => option.id === page.windowStateFilter));
                }
            }
        }
        // Windows are cards in a grid: an icon to recognise the app and room for a long title.
        GridView {
            id: list
            objectName: "windowGrid"
            readonly property int columns: width >= 520 ? 2 : 1
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.leftMargin: -4
            Layout.rightMargin: -4
            clip: true
            cellWidth: Math.floor(width / columns)
            cellHeight: 84
            boundsBehavior: Flickable.StopAtBounds
            model: windowModel
            onCountChanged: Qt.callLater(page.autoFocus)
            ScrollBar.vertical: ScrollBar {}
            delegate: Item {
                id: card
                required property int index
                required property string windowId
                required property string caption
                required property string iconName
                required property string appId
                required property bool minimized
                required property string workspaceName
                required property string outputName
                objectName: "windowCard-" + windowId
                // The window in front right now, drawn selected.
                readonly property bool current: page.currentWindowId !== "" && windowId === page.currentWindowId
                readonly property string statusText: [outputName, workspaceName ? qsTr("작업 공간 %1").arg(workspaceName) : "",
                    minimized ? qsTr("최소화됨") : ""].filter(Boolean).join(" · ")
                // While the filter field has the keyboard, Enter opens this card.
                readonly property bool enterTarget: filterField.activeFocus && list.currentIndex === index
                readonly property bool hasKeyboard: row.activeFocus || closeButton.activeFocus
                readonly property Item keyboardControl: row.activeFocus ? row : closeButton.activeFocus ? closeButton : null
                function focusRow(reason) { row.forceActiveFocus(reason); }
                width: list.cellWidth
                height: list.cellHeight
                property bool motionReady: false
                property bool layoutReady: false
                property bool entrancePending: false
                property real layoutX: 0
                property real layoutY: 0
                property real offsetX: 0
                property real offsetY: 0
                property real entranceProgress: 1
                property real entranceOpacity: 1
                readonly property bool animating: arrivalMove.running || arrivalFade.running || reflow.running
                readonly property bool interacting: contact.active || row.down || closeButton.down || row.activeFocus || closeButton.activeFocus
                readonly property real visualX: offsetX + motion.entryX * (1 - entranceProgress)
                readonly property real visualY: offsetY + motion.entryY * (1 - entranceProgress)
                readonly property real visualScale: motion.spatial ? 1 + (motion.entryScale - 1) * (1 - entranceProgress) : 1
                function finishMotion() {
                    entrancePending = false;
                    arrivalMove.stop();
                    arrivalFade.stop();
                    reflow.stop();
                    entranceProgress = 1;
                    entranceOpacity = 1;
                    offsetX = 0;
                    offsetY = 0;
                }
                function startEntrance() {
                    finishMotion();
                    if (!visible || interacting || page.choosingPair) return;
                    if (motion.spatial && (motion.entryX !== 0 || motion.entryY !== 0 || motion.entryScale !== 1)) {
                        entranceProgress = 0;
                        arrivalMove.restart();
                    }
                    if (motion.fade) {
                        entranceOpacity = motion.entryOpacity;
                        arrivalFade.restart();
                    }
                }
                function followLayout() {
                    if (motionReady && layoutReady) {
                        reflow.stop();
                        if (motion.spatial && visible && !interacting && !page.choosingPair && !list.moving) {
                            const limit = Math.min(32, motion.travel * 2);
                            offsetX = Math.max(-limit, Math.min(limit, offsetX + layoutX - x));
                            offsetY = Math.max(-limit, Math.min(limit, offsetY + layoutY - y));
                            if (offsetX !== 0 || offsetY !== 0) reflow.restart();
                        } else { offsetX = 0; offsetY = 0; }
                    }
                    layoutX = x;
                    layoutY = y;
                }
                onXChanged: followLayout()
                onYChanged: followLayout()
                // Method references, not closures: a card removed by a refresh or
                // a filter before the call runs is skipped instead of throwing.
                function captureLayout() {
                    layoutX = x;
                    layoutY = y;
                    layoutReady = true;
                }
                function settleArrival() {
                    captureLayout();
                    if (entrancePending) startEntrance();
                }
                onWidthChanged: if (motionReady) {
                    finishMotion();
                    layoutReady = false;
                    Qt.callLater(card.captureLayout);
                }
                onVisibleChanged: if (motionReady && !visible) finishMotion()
                onInteractingChanged: if (motionReady && interacting) finishMotion()
                Component.onCompleted: {
                    motionReady = true;
                    entrancePending = true;
                    Qt.callLater(card.settleArrival);
                }
                Connections { target: page; function onSettleCards() { if (card.motionReady) card.finishMotion(); } }
                PointHandler { id: contact; target: null; acceptedButtons: Qt.LeftButton }
                NumberAnimation {
                    id: arrivalMove
                    target: card
                    property: "entranceProgress"
                    to: 1
                    duration: motion.duration("enter")
                    easing.type: motion.easing("enter")
                    easing.bezierCurve: motion.bezierCurve("enter")
                }
                NumberAnimation {
                    id: arrivalFade
                    target: card
                    property: "entranceOpacity"
                    to: 1
                    duration: motion.duration("fade")
                    easing.type: motion.easing("fade")
                    easing.bezierCurve: motion.bezierCurve("fade")
                }
                ParallelAnimation {
                    id: reflow
                    NumberAnimation { target: card; property: "offsetX"; to: 0; duration: motion.duration("settle"); easing.type: motion.easing("settle"); easing.bezierCurve: motion.bezierCurve("settle") }
                    NumberAnimation { target: card; property: "offsetY"; to: 0; duration: motion.duration("settle"); easing.type: motion.easing("settle"); easing.bezierCurve: motion.bezierCurve("settle") }
                }
                Button {
                    id: row
                    objectName: "windowActivate-" + card.windowId
                    anchors.fill: parent
                    anchors.margins: 4
                    leftPadding: 16
                    rightPadding: 16
                    property string windowTitle: card.caption || qsTr("제목 없는 창")
                    focusPolicy: Qt.StrongFocus
                    Accessible.name: windowTitle
                    Accessible.description: (card.current ? "현재 창. " : "")
                        + (card.minimized ? qsTr("최소화됨. ") : "")
                        + (card.outputName ? qsTr("%1 화면. ").arg(card.outputName) : "")
                        + (page.canActivateWindows ? qsTr("이 창으로 전환. ") : qsTr("창 정보 보기. "))
                        + (page.canCloseWindow(card.windowId) ? qsTr("Delete 또는 Ctrl+W로 닫기") : "")
                    onClicked: {
                        list.currentIndex = card.index;
                        page.activateWindow(card.windowId);
                    }
                    onActiveFocusChanged: if (activeFocus) {
                        list.positionViewAtIndex(card.index, GridView.Contain);
                        list.currentIndex = card.index;
                        page.focusShown = row.visualFocus;
                        page.autoFocusPending = false;
                    }
                    Keys.onReturnPressed: page.activateWindow(card.windowId)
                    Keys.onEnterPressed: page.activateWindow(card.windowId)
                    // Arrows walk the grid in reading order; Delete or Ctrl+W closes.
                    Keys.onPressed: event => {
                        const plain = event.modifiers === Qt.NoModifier || event.modifiers === Qt.KeypadModifier;
                        let next = -1;
                        if (plain && event.key === Qt.Key_Left) next = card.index - 1;
                        else if (plain && event.key === Qt.Key_Right) next = card.index + 1;
                        else if (plain && event.key === Qt.Key_Up) next = card.index - list.columns;
                        else if (plain && event.key === Qt.Key_Down) next = card.index + list.columns;
                        else if ((plain && event.key === Qt.Key_Delete)
                                 || (event.key === Qt.Key_W && event.modifiers === Qt.ControlModifier)) {
                            page.closeWindow(card.windowId);
                            event.accepted = true;
                            return;
                        } else return;
                        event.accepted = true;
                        if (next >= 0 && next < list.count) page.focusCard(next, Qt.TabFocusReason);
                    }
                    // A middle click closes, as on a taskbar; the close button stays for touch.
                    TapHandler {
                        objectName: "windowMiddleClose"
                        acceptedButtons: Qt.MiddleButton
                        acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
                        onTapped: page.closeWindow(card.windowId)
                    }
                    background: Item {
                        opacity: card.entranceOpacity
                        transform: Translate { x: card.visualX; y: card.visualY }
                        scale: card.visualScale
                        PressSurface {
                            id: rowFace
                            anchors.fill: parent
                            theme: page.theme
                            pressed: row.down
                            hovered: row.hovered
                            selected: card.current || card.enterTarget
                            keyboardFocus: row.visualFocus
                            curve: 20
                        }
                        Rectangle {
                            objectName: "windowEnterRing"
                            anchors.fill: rowFace
                            visible: card.enterTarget
                            radius: rowFace.radius
                            color: "transparent"
                            border.width: 2
                            border.color: page.theme.berry
                            antialiasing: true
                        }
                    }
                    contentItem: RowLayout {
                        spacing: 14
                        opacity: card.entranceOpacity
                        // Text moves without stretching; the buttons keep their
                        // final grid positions throughout the visual transition.
                        transform: Translate { x: card.visualX + rowFace.contentOffsetX; y: card.visualY + rowFace.contentOffset }
                        Image {
                            source: Artwork.AppIcons.windowSource({icon: card.iconName, appId: card.appId})
                            sourceSize: Qt.size(48, 48)
                            Layout.preferredWidth: 40
                            Layout.preferredHeight: 40
                            fillMode: Image.PreserveAspectFit
                        }
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 2
                            Text {
                                Layout.fillWidth: true
                                text: row.windowTitle
                                textFormat: Text.PlainText
                                font.family: page.theme.fontFamily
                                font.variableAxes: page.theme.fontAxes(Font.Normal)
                                font.pixelSize: 16
                                color: rowFace.foreground
                                maximumLineCount: card.current || card.statusText !== "" ? 1 : 2
                                wrapMode: Text.Wrap
                                elide: Text.ElideRight
                            }
                            Text {
                                objectName: "windowStatus-" + card.windowId
                                visible: card.statusText !== "" && !card.current
                                text: card.statusText
                                Layout.fillWidth: true
                                textFormat: Text.PlainText
                                font.family: page.theme.fontFamily
                                font.pixelSize: 12
                                elide: Text.ElideRight
                                color: page.theme.secondary
                            }
                            Text {
                                objectName: "windowCurrent-" + card.windowId
                                visible: card.current
                                text: card.outputName ? qsTr("현재 창 · %1").arg(card.outputName) : "현재 창"
                                textFormat: Text.PlainText
                                elide: Text.ElideRight
                                Layout.fillWidth: true
                                font.family: page.theme.fontFamily
                                font.variableAxes: page.theme.fontAxes(Font.Normal)
                                font.pixelSize: 12
                                color: page.theme.secondary
                                Accessible.ignored: true
                            }
                        }
                        Item { Layout.preferredWidth: 40 }
                    }
                    TouchButton {
                        id: closeButton
                        objectName: "windowClose-" + card.windowId
                        visible: !page.readOnlyList
                        enabled: page.canCloseWindow(card.windowId)
                        theme: page.theme
                        anchors.right: parent.right
                        anchors.rightMargin: 8
                        anchors.verticalCenter: parent.verticalCenter
                        width: 48
                        height: 50
                        opacity: card.entranceOpacity
                        curve: 24
                        plain: true
                        iconSize: 18
                        symbol: "window-close"
                        label: qsTr("%1 닫기").arg(row.windowTitle)
                        onClicked: page.closeWindow(card.windowId)
                    }
                }
            }
            // The mascot and its message are centred as one block. When the
            // sheet is too short for both, only the message stays.
            Mascot {
                id: emptyMascot
                objectName: "windowEmptyMascot"
                readonly property int gap: 12
                readonly property bool fits: parent.height >= height + gap + emptyMessage.height
                visible: fits && list.count === 0 && page.stateModel.windowMessage !== "" && !page.narrowing
                anchors.horizontalCenter: parent.horizontalCenter
                y: Math.round((parent.height - height - gap - emptyMessage.height) / 2)
                theme: page.theme
            }
            Text {
                id: emptyMessage
                objectName: "windowEmptyMessage"
                anchors.horizontalCenter: parent.horizontalCenter
                y: emptyMascot.visible ? emptyMascot.y + emptyMascot.height + emptyMascot.gap
                                       : Math.max(0, Math.round((parent.height - height) / 2))
                width: Math.max(0, parent.width - 20)
                horizontalAlignment: Text.AlignHCenter
                visible: list.count === 0
                text: page.narrowing ? "맞는 창이 없습니다." : page.workspaceFilter ? qsTr("이 작업 공간에 열린 창이 없습니다.")
                    : page.outputFilter ? qsTr("이 화면에 열린 창이 없습니다.") : page.stateModel.windowMessage || qsTr("창 목록을 읽는 중…")
                color: page.theme.secondary
                font.family: page.theme.fontFamily
                font.variableAxes: page.theme.fontAxes(Font.Normal)
                font.pixelSize: 16
                wrapMode: Text.Wrap
            }
        }

        // Use the actual compositor actions, not a shell-side illusion of
        // switching workspaces. Unsupported actions never dispatch.
        RowLayout {
            objectName: "windowWorkspaceActions"
            Layout.fillWidth: true
            visible: page.stateModel.shortcuts.includes("Switch to Previous Desktop")
                || page.stateModel.shortcuts.includes("Switch to Next Desktop")
            spacing: 8
            Repeater {
                model: [["Switch to Previous Desktop","이전 작업 공간","back"],["Switch to Next Desktop","다음 작업 공간","next"]]
                TouchButton {
                    required property var modelData
                    required property int index
                    objectName: index===0 ? "windowWorkspacePrevious" : "windowWorkspaceNext"
                    theme: page.theme
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    enabled: page.stateModel.shortcuts.includes(modelData[0])
                    text: modelData[1]
                    symbol: modelData[2]
                    plain: true
                    Accessible.description: enabled ? "" : qsTr("지금 환경에서는 이 창 배치를 사용할 수 없습니다.")
                    onClicked: page.stateModel.runAction("shortcut",modelData[0])
                }
            }
        }

        Text {
            id: readOnlyHint
            objectName: "windowReadOnlyHint"
            visible: page.readOnlyList
            Layout.fillWidth: true
            text: qsTr("이 화면에서는 창을 보기만 할 수 있습니다.")
            textFormat: Text.PlainText
            wrapMode: Text.Wrap
            font.family: page.theme.fontFamily
            font.pixelSize: 13
            color: page.theme.secondary
            Accessible.role: Accessible.StaticText
        }

        ColumnLayout {
            id: presetBar
            objectName: "windowWorkspacePreset"
            Layout.fillWidth: true
            visible: !!page.workspacePreset && page.workspacePreset.supported
            spacing: 4
            property var editTarget: null
            readonly property bool editingName: page.visible && visible && !!page.workspacePreset && !!editTarget
                && page.workspacePreset.canRename === true
                && page.workspacePreset.selectedSlot === editTarget.slot
                && page.workspacePreset.preset === editTarget.preset
            onEditingNameChanged: if (!editingName && editTarget) {
                const expired = editTarget;
                expired.invalidated = true;
                Qt.callLater(() => {
                    if (editTarget === expired) editTarget = null;
                });
            }
            function beginNameEdit() {
                if (!page.workspacePreset || page.workspacePreset.canRename !== true) return;
                presetNameField.text = page.workspacePreset.presetName;
                editTarget = {slot:page.workspacePreset.selectedSlot, preset:page.workspacePreset.preset};
                presetNameField.forceActiveFocus(Qt.TabFocusReason);
                presetNameField.selectAll();
            }
            function cancelNameEdit() {
                if (presetNameField.inputMethodComposing) Qt.inputMethod.reset();
                editTarget = null;
                presetChoice.forceActiveFocus(Qt.OtherFocusReason);
            }
            function commitNameEdit() {
                const target = editTarget;
                if (!editingName || target.invalidated || presetNameField.inputMethodComposing) return;
                if (page.workspacePreset.rename(target.slot, target.preset, presetNameField.text))
                    cancelNameEdit();
            }
            ToolChoice {
                id: presetChoice
                objectName: "workspacePresetChoice"
                theme: page.theme
                label: qsTr("기억할 작업 공간 배치")
                model: page.workspacePreset ? page.workspacePreset.slotChoices : []
                currentIndex: page.workspacePreset ? page.workspacePreset.selectedSlot : -1
                enabled: !!page.workspacePreset && !page.workspacePreset.busy
                onModelChanged: currentIndex = Qt.binding(() => page.workspacePreset ? page.workspacePreset.selectedSlot : -1)
                onActivated: index => {
                    if (page.workspacePreset) page.workspacePreset.selectSlot(index);
                    currentIndex = Qt.binding(() => page.workspacePreset ? page.workspacePreset.selectedSlot : -1);
                }
            }
            TouchButton {
                objectName: "workspacePresetRename"
                theme: page.theme
                Layout.fillWidth: true
                visible: !!page.workspacePreset && page.workspacePreset.savedCount > 0 && !presetBar.editingName
                enabled: !!page.workspacePreset && page.workspacePreset.canRename === true
                text: qsTr("배치 이름 바꾸기")
                onClicked: presetBar.beginNameEdit()
            }
            ColumnLayout {
                Layout.fillWidth: true
                visible: presetBar.editingName
                ToolField {
                    id: presetNameField
                    objectName: "workspacePresetName"
                    theme: page.theme
                    label: qsTr("작업 공간 배치 이름")
                    placeholderText: qsTr("예: 3D 작업 (비우면 기본 이름)")
                    maximumLength: 32
                    Keys.onEscapePressed: event => {
                        if (inputMethodComposing) { event.accepted = false; return; }
                        presetBar.cancelNameEdit();
                        event.accepted = true;
                    }
                    onAccepted: presetBar.commitNameEdit()
                }
                ToolLabel {
                    theme: page.theme
                    visible: presetBar.editingName && !page.workspacePreset.validName(presetNameField.text)
                    text: qsTr("이름은 줄바꿈이나 제어 문자 없이 32자 이내로 입력하세요.")
                }
                GridLayout {
                    Layout.fillWidth: true
                    columns: width >= 240 ? 2 : 1
                    uniformCellWidths: true
                    TouchButton {
                        objectName: "workspacePresetNameSave"
                        theme: page.theme
                        Layout.fillWidth: true
                        text: qsTr("이름 적용")
                        enabled: presetBar.editingName && !presetNameField.inputMethodComposing
                            && page.workspacePreset.validName(presetNameField.text)
                        onClicked: presetBar.commitNameEdit()
                    }
                    TouchButton {
                        objectName: "workspacePresetNameCancel"
                        theme: page.theme
                        Layout.fillWidth: true
                        text: qsTr("취소")
                        onClicked: presetBar.cancelNameEdit()
                    }
                }
            }
            ToolLabel {
                objectName: "workspacePresetSummary"
                theme: page.theme
                visible: !!page.workspacePreset && page.workspacePreset.savedCount > 0 && !page.workspacePreset.busy
                text: visible && page.workspacePreset.summary.changed !== null
                    ? qsTr("기억한 창 %1개 · 이동할 창 %2개").arg(page.workspacePreset.savedCount).arg(page.workspacePreset.summary.changed)
                    : ""
            }
            GridLayout {
                Layout.fillWidth: true
                columns: width >= 320 && page.theme.typeScale.control <= 18 ? 3
                    : width >= 240 && page.theme.typeScale.control <= 18 ? 2 : 1
                uniformCellWidths: true
                TouchButton {
                    objectName: "workspacePresetSave"
                    theme: page.theme
                    Layout.fillWidth: true
                    text: page.workspacePreset && page.workspacePreset.savedCount > 0 ? qsTr("다시 기억") : qsTr("배치 기억")
                    label: qsTr("현재 창의 작업 공간 배치 %1에 %2").arg(page.workspacePreset ? page.workspacePreset.selectedSlot + 1 : 1).arg(text)
                    enabled: !!page.workspacePreset && page.workspacePreset.canSave
                    property int pressedSlot: -1
                    onPressed: pressedSlot = page.workspacePreset ? page.workspacePreset.selectedSlot : -1
                    onCanceled: pressedSlot = -1
                    onClicked: {
                        if (page.workspacePreset && pressedSlot === page.workspacePreset.selectedSlot) page.workspacePreset.save();
                        pressedSlot = -1;
                    }
                }
                TouchButton {
                    objectName: "workspacePresetRestore"
                    theme: page.theme
                    Layout.fillWidth: true
                    text: page.workspacePreset && page.workspacePreset.busy ? qsTr("복원 중단") : qsTr("배치 복원")
                    label: page.workspacePreset && page.workspacePreset.busy ? text : qsTr("기억한 작업 공간 배치 복원")
                    enabled: !!page.workspacePreset && (page.workspacePreset.busy || page.workspacePreset.canRestore)
                    property int pressedSlot: -1
                    onPressed: pressedSlot = page.workspacePreset ? page.workspacePreset.selectedSlot : -1
                    onCanceled: pressedSlot = -1
                    onClicked: {
                        if (page.workspacePreset && pressedSlot === page.workspacePreset.selectedSlot) {
                            if (page.workspacePreset.busy) page.workspacePreset.stop();
                            else page.workspacePreset.restore();
                        }
                        pressedSlot = -1;
                    }
                }
                TouchButton {
                    objectName: "workspacePresetForget"
                    theme: page.theme
                    Layout.fillWidth: true
                    text: qsTr("기억 지우기")
                    label: qsTr("선택한 작업 공간 배치 기억 지우기")
                    enabled: !!page.workspacePreset && page.workspacePreset.canForget
                    property int pressedSlot: -1
                    onPressed: pressedSlot = page.workspacePreset ? page.workspacePreset.selectedSlot : -1
                    onCanceled: pressedSlot = -1
                    onClicked: {
                        if (page.workspacePreset && pressedSlot === page.workspacePreset.selectedSlot) page.workspacePreset.forget();
                        pressedSlot = -1;
                    }
                }
            }
            ToolLabel {
                theme: page.theme
                text: page.workspacePreset ? page.workspacePreset.message : ""
                visible: text !== ""
                Accessible.role: Accessible.StaticText
            }
        }
        ColumnLayout {
            id: layoutBar
            Layout.fillWidth: true
            objectName: "windowLayoutBar"
            visible: page.canArrange && list.count > 0
            RowLayout {
                Layout.fillWidth: true
                TouchButton {
                    objectName: "windowLayoutPrevious"
                    theme: page.theme
                    text: qsTr("이전 창")
                    plain: true
                    enabled: list.currentIndex > 0
                    onClicked: page.focusCard(list.currentIndex - 1, Qt.OtherFocusReason)
                }
                Item { Layout.fillWidth: true }
                TouchButton {
                    objectName: "windowLayoutNext"
                    theme: page.theme
                    text: qsTr("다음 창")
                    plain: true
                    enabled: list.currentIndex >= 0 && list.currentIndex < list.count - 1
                    onClicked: page.focusCard(list.currentIndex + 1, Qt.OtherFocusReason)
                }
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: 10
                // A schematic, not a window screenshot. Only observed flags
                // can change it; sending a request never pretends it succeeded.
                Item {
                    id: statePreview
                    objectName: "windowStatePreview"
                    Layout.preferredWidth: 72
                    Layout.preferredHeight: 48
                    readonly property var windowRow: page.selectedWindow
                    readonly property string kind: stateKind(windowRow)
                    readonly property bool active: page.visible && !page.choosingPair && visible
                    visible: kind !== ""
                    Accessible.ignored: true
                    function stateKind(row) {
                        if (!row) return "";
                        if (row.minimized === true) return "minimized";
                        if (row.fullscreen === true) return "fullscreen";
                        if (row.maximized === true) return "maximized";
                        if (row.minimized === false) return "visible";
                        return "";
                    }
                    // Normalized illustrative poses inside the 64×36 display.
                    // Unknown geometry is not described as a floating/snap state.
                    function statePose(kind) {
                        if (kind === "minimized") return [0.33, 0.78, 0.34, 0.16];
                        if (kind === "fullscreen") return [0, 0, 1, 1];
                        if (kind === "maximized") return [0.04, 0.06, 0.92, 0.88];
                        return [0.16, 0.14, 0.68, 0.66];
                    }
                    property bool initialized: false
                    property string lastIdentity: ""
                    property string lastKind: ""
                    property real paintX: 0.16
                    property real paintY: 0.14
                    property real paintWidth: 0.68
                    property real paintHeight: 0.66
                    function syncPose(snap) {
                        if (!initialized) return;
                        const nextIdentity = windowRow ? JSON.stringify([windowRow.id, windowRow.appId]) : "";
                        const nextKind = stateKind(windowRow);
                        const sameWindow = nextIdentity === lastIdentity && nextIdentity !== "";
                        const sameKind = nextKind === lastKind;
                        if (!snap && sameWindow && sameKind) return;
                        poseMotion.stop();
                        const target = statePose(nextKind);
                        const animate = !snap && sameWindow && lastKind !== "" && nextKind !== ""
                            && active && motion.spatial && page.theme.highContrast !== true
                            && motion.duration("settle") > 0;
                        lastIdentity = nextIdentity;
                        lastKind = nextKind;
                        if (animate) {
                            moveX.to = target[0]; moveY.to = target[1];
                            resizeW.to = target[2]; resizeH.to = target[3];
                            poseMotion.start();
                        } else {
                            paintX = target[0]; paintY = target[1];
                            paintWidth = target[2]; paintHeight = target[3];
                        }
                    }
                    // One row notification updates identity and state together.
                    onWindowRowChanged: syncPose(false)
                    onActiveChanged: syncPose(true)
                    Component.onCompleted: { initialized = true; syncPose(true); }
                    Connections {
                        target: page
                        function onSettleCards() { statePreview.syncPose(true); }
                    }
                    Connections {
                        target: page.theme
                        ignoreUnknownSignals: true
                        function onHighContrastChanged() { statePreview.syncPose(true); }
                    }
                    ParallelAnimation {
                        id: poseMotion
                        objectName: "windowStatePreviewMotion"
                        // A shared monotone interpolation preserves containment
                        // throughout even interrupted shrink/expand transitions.
                        NumberAnimation { id: moveX; target: statePreview; property: "paintX"; duration: motion.duration("settle"); easing.type: Easing.OutCubic }
                        NumberAnimation { id: moveY; target: statePreview; property: "paintY"; duration: motion.duration("settle"); easing.type: Easing.OutCubic }
                        NumberAnimation { id: resizeW; target: statePreview; property: "paintWidth"; duration: motion.duration("settle"); easing.type: Easing.OutCubic }
                        NumberAnimation { id: resizeH; target: statePreview; property: "paintHeight"; duration: motion.duration("settle"); easing.type: Easing.OutCubic }
                    }
                    Rectangle {
                        anchors.fill: parent
                        radius: 9
                        color: page.theme.card
                        border.width: page.theme.highContrast ? 2 : 1
                        border.color: page.theme.secondary
                        Rectangle {
                            id: displayArea
                            anchors.fill: parent
                            anchors.margins: 4
                            radius: 5
                            color: page.theme.tint
                            clip: true
                            Rectangle {
                                objectName: "windowStatePreviewShape"
                                x: statePreview.paintX * parent.width
                                y: statePreview.paintY * parent.height
                                width: statePreview.paintWidth * parent.width
                                height: statePreview.paintHeight * parent.height
                                radius: Math.min(4, width / 2, height / 2)
                                color: page.theme.berry
                                Rectangle {
                                    anchors.top: parent.top
                                    anchors.left: parent.left
                                    anchors.right: parent.right
                                    anchors.margins: 2
                                    height: 2
                                    radius: 1
                                    color: page.theme.paper
                                    visible: parent.height >= 10
                                }
                            }
                        }
                    }
                }
                ColumnLayout {
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    spacing: 2
                    Text {
                        Layout.fillWidth: true
                        text: page.selectedWindow ? qsTr("선택한 창: %1").arg(page.selectedWindow.title || page.selectedWindow.appId)
                            + (page.canMoveWorkspace && Standalone.validWorkspace(page.selectedWindow.workspace)
                                ? qsTr(" · 작업 공간 %1").arg(page.selectedWindow.workspace) : "") : ""
                        textFormat: Text.PlainText
                        font.family: page.theme.fontFamily
                        font.pixelSize: 13
                        color: page.theme.secondary
                        elide: Text.ElideRight
                    }
                    Text {
                        objectName: "windowStatePreviewLabel"
                        Layout.fillWidth: true
                        visible: statePreview.visible
                        text: statePreview.kind === "minimized" ? qsTr("최소화됨")
                            : statePreview.kind === "fullscreen" ? qsTr("전체화면")
                            : statePreview.kind === "maximized" ? qsTr("최대화됨")
                            : statePreview.kind === "visible" ? qsTr("창이 열려 있습니다") : ""
                        textFormat: Text.PlainText
                        font.family: page.theme.fontFamily
                        font.pixelSize: page.theme.typeScale.caption
                        font.weight: Font.DemiBold
                        color: page.theme.ink
                        elide: Text.ElideRight
                        Accessible.role: Accessible.StaticText
                        Accessible.name: text
                    }
                }
            }
            GridLayout {
                Layout.fillWidth: true
                columns: width >= 520 ? 4 : 2
                uniformCellWidths: true
                visible: page.availableLayouts.length > 0
                Repeater {
                    model: page.availableLayouts
                    TouchButton {
                        required property var modelData
                        Layout.fillWidth: true
                        theme: page.theme
                        objectName: "windowLayout-" + modelData[0]
                        text: modelData[1]
                        plain: true
                        enabled: page.stateModel.standaloneWindowBusy !== true && page.selectedWindow !== null
                        label: text + (page.selectedWindow ? " · " + (page.selectedWindow.title || page.selectedWindow.appId) : "")
                        property var pressedTarget: null
                        onPressed: pressedTarget = page.captureLayoutTarget(modelData[0])
                        onCanceled: pressedTarget = null
                        onClicked: {
                            const captured = pressedTarget;
                            pressedTarget = null;
                            if (activeFocus && captured) page.focusCard(list.currentIndex, Qt.TabFocusReason);
                            page.dispatchLayoutTarget(captured);
                        }
                    }
                }
            }
            RowLayout {
                objectName: "windowOutputMoveRow"
                Layout.fillWidth: true
                visible: page.outputMoveChoices.length > 0
                ComboBox {
                    id: outputDestination
                    objectName: "windowOutputDestination"
                    Layout.fillWidth: true
                    Layout.minimumWidth: 48
                    Layout.minimumHeight: 48
                    model: page.outputMoveChoices
                    textRole: "label"
                    valueRole: "output"
                    currentIndex: page.chosenOutputMove
                        ? page.outputMoveChoices.findIndex(row=>row.output===page.chosenOutputMove.output
                            && row.workspaceRef===page.chosenOutputMove.workspaceRef) : -1
                    displayText: page.chosenOutputMove ? page.chosenOutputMove.label : qsTr("다른 화면 선택")
                    enabled: page.stateModel.standaloneWindowBusy !== true
                    Accessible.name: qsTr("이동할 화면 및 현재 작업 공간")
                    onActivated: index => {
                        if (index>=0 && index<page.outputMoveChoices.length)
                            page.chosenOutputMove=page.outputMoveChoices[index];
                    }
                }
                TouchButton {
                    objectName: "windowOutputMove"
                    theme: page.theme
                    text: qsTr("화면 이동")
                    plain: true
                    enabled: page.outputMoveValid && page.stateModel.standaloneWindowBusy !== true
                    readonly property var moveIntent: page.captureWorkspaceMove("move-output")
                    property var pressedIntent: null
                    onMoveIntentChanged: if (!Standalone.sameWorkspaceMove(pressedIntent,moveIntent)) pressedIntent=null
                    onPressed: pressedIntent=moveIntent
                    onCanceled: pressedIntent=null
                    onClicked: {
                        const captured=pressedIntent;
                        pressedIntent=null;
                        page.dispatchWorkspaceMove(captured);
                    }
                }
            }
            RowLayout {
                objectName: "windowWorkspaceDestinationRow"
                Layout.fillWidth: true
                visible: page.canMoveWorkspaceRef && page.selectedWindow !== null && page.workspaceDestinations.length > 0
                ComboBox {
                    id: workspaceDestination
                    objectName: "windowWorkspaceDestination"
                    Layout.fillWidth: true
                    model: page.workspaceDestinations
                    textRole: "label"
                    valueRole: "id"
                    currentIndex: page.workspaceDestinations.findIndex(row=>row.id===page.chosenWorkspaceRef)
                    displayText: page.chosenWorkspaceRef ? currentText : qsTr("기존 작업 공간 선택")
                    enabled: page.stateModel.standaloneWindowBusy !== true
                    Accessible.name: qsTr("이동할 기존 작업 공간")
                    onActivated: index => {
                        page.chosenWorkspaceRef = page.workspaceDestinations[index].id;
                    }
                }
                TouchButton {
                    objectName: "windowWorkspaceMoveExisting"
                    theme: page.theme
                    text: qsTr("이동")
                    plain: true
                    enabled: page.stateModel.standaloneWindowBusy !== true
                        && Standalone.canMoveToWorkspace(page.selectedWindow,page.workspaceRows,page.chosenWorkspaceRef,page.layoutCapabilities)
                    readonly property var moveIntent: page.captureWorkspaceMove("move-workspace-ref")
                    property var pressedIntent: null
                    onMoveIntentChanged: if (!Standalone.sameWorkspaceMove(pressedIntent,moveIntent)) pressedIntent=null
                    onPressed: pressedIntent=moveIntent
                    onCanceled: pressedIntent=null
                    onClicked: {
                        const captured=pressedIntent;
                        pressedIntent=null;
                        page.dispatchWorkspaceMove(captured);
                    }
                }
            }
            RowLayout {
                objectName: "windowWorkspaceRow"
                Layout.fillWidth: true
                visible: page.canMoveWorkspace && page.selectedWindow !== null
                TextField {
                    id: workspaceField
                    objectName: "windowWorkspaceField"
                    Layout.fillWidth: true
                    enabled: page.stateModel.standaloneWindowBusy !== true
                    placeholderText: qsTr("작업 공간 번호")
                    maximumLength: 4
                    validator: IntValidator { bottom: 1; top: 9999 }
                    inputMethodHints: Qt.ImhDigitsOnly
                    color: page.theme.ink
                    placeholderTextColor: page.theme.secondary
                    font.family: page.theme.fontFamily
                    font.pixelSize: page.theme.typeScale.control
                    Accessible.name: qsTr("이동할 작업 공간 번호")
                    onAccepted: page.moveSelectedWorkspace()
                    background: Rectangle {
                        radius: 12
                        color: "transparent"
                        border.color: workspaceField.activeFocus ? page.theme.berry : page.theme.stroke
                    }
                }
                TouchButton {
                    objectName: "windowWorkspaceMove"
                    theme: page.theme
                    text: qsTr("이동")
                    plain: true
                    enabled: page.canMoveWorkspace && page.stateModel.standaloneWindowBusy !== true
                        && Standalone.canMoveWorkspace(page.selectedWindow,
                        Standalone.workspaceTarget(workspaceField.text), page.layoutCapabilities)
                    readonly property var moveIntent: page.captureWorkspaceMove("move-workspace")
                    property var pressedIntent: null
                    onMoveIntentChanged: if (!Standalone.sameWorkspaceMove(pressedIntent,moveIntent)) pressedIntent=null
                    onPressed: pressedIntent=moveIntent
                    onCanceled: pressedIntent=null
                    onClicked: {
                        const captured=pressedIntent;
                        pressedIntent=null;
                        page.dispatchWorkspaceMove(captured);
                    }
                }
            }
        }
        GridLayout {
            id: actions
            Layout.fillWidth: true
            visible: page.stateModel.standaloneMode !== true || page.stateModel.pairingVerified === true
            readonly property int count: page.stateModel.standaloneMode === true ? 1 : page.stateModel.pairingVerified === true ? 4 : 3
            columns: width >= count * 138 + (count - 1) * 8 ? count : width >= 288 ? 2 : 1
            uniformCellWidths: true
            rowSpacing: 8
            columnSpacing: 8
            Repeater {
                model: page.stateModel.standaloneMode === true ? [] : [["Overview", qsTr("한눈에 보기"), "windows"], ["Grid View", qsTr("작업 공간 격자"), "grid"], ["Edit Tiles", qsTr("창 배치 편집"), "columns"]]
                TouchButton {
                    required property var modelData
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    theme: page.theme
                    enabled: page.stateModel.shortcuts.includes(modelData[0])
                    text: modelData[1]
                    symbol: modelData[2]
                    Accessible.description: enabled ? "" : qsTr("지금 환경에서는 이 창 배치를 사용할 수 없습니다.")
                    plain: true
                    onClicked: page.stateModel.runAction("shortcut", modelData[0])
                }
            }
            TouchButton {
                Layout.fillWidth: true
                Layout.preferredWidth: 1
                theme: page.theme
                id: pairEntry
                objectName: "windowPairEntry"
                text: qsTr("두 창 나란히")
                symbol: "columns"
                strong: true
                visible: page.stateModel.pairingVerified === true
                onClicked: page.openPairing()
            }
        }
    }

    ColumnLayout {
        objectName: "windowPairScene"
        anchors.fill: parent
        spacing: 10
        visible: page.choosingPair || (motion.fade && page.pairFade > 0)
        enabled: page.choosingPair
        opacity: motion.fade ? motion.entryOpacity + page.boundedPairFade * (1 - motion.entryOpacity) : 1
        transform: Translate { x: page.slideDistance * (1 - page.slide) }
        TouchButton {
            id: back
            objectName: "windowPairBack"
            enabled: !page.operationBusy
            theme: page.theme
            text: qsTr("열린 창 목록으로")
            symbol: "go-previous"
            onClicked: page.leavePairing()
        }
        Loader {
            id: pairPanel
            objectName: "windowPairPanel"
            Layout.fillWidth: true
            Layout.fillHeight: true
            onLoaded: {
                back.forceActiveFocus(Qt.TabFocusReason);
                item.refresh();
            }
            onStatusChanged: {
                if (status === Loader.Error) {
                    page.choosingPair = false;
                    page.stateModel.actionMessage = qsTr("두 창 나란히를 열 수 없습니다. 창 목록에서 다시 시도하세요.");
                }
            }
        }
    }
}
